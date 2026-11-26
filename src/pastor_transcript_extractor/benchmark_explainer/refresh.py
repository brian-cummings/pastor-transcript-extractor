"""Reclassify chosen explainer sermons that still carry the local-LLM classification, under a dollar ceiling
(spec section 18). Outputs under `<base>/evaluation/benchmark-explainer-v1/refresh/<run>/`.

A run is named and frozen: `--check-only` writes its plan (the sermons, an estimate and the ceiling); the paid run
must match that plan and runs at most twice (one resume). For each sermon, before anything changes, it copies the
saved extraction, the classification audit file, the signals and the free measures into `archive/v<id>/`. It then
reclassifies with the Jev-first classifier (every Jev request reserved in this run's ledger), and afterwards:
- a recording the classifier now rejects, or that has no sermon window or sermon blocks, is dropped from the pool
  (`sermon_decisions.json`) and its signals are removed;
- a sermon whose blocks changed has its stale signals removed, so `score-added` rescores it;
- every sermon's free measures are recomputed from the new window.
Rescoring is the existing `score-added` round with its own ceiling. Nothing here judges the result; `refresh-report`
compares before and after.
"""
from __future__ import annotations

import shutil
import threading
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping

from ..bound_claims.common import read_json, write_json
from ..bound_claims.leaf_pass import (
    JEV_INPUT_USD_PER_MILLION, JEV_OUTPUT_USD_PER_MILLION, JEV_REQUEST_RESERVATION, JEV_REQUEST_TOKEN_LIMIT,
)
from ..bound_claims.ledger import PilotLedger, list_price_usd
from .. import jev_transport
from ..thought_units import public_set
from . import data

REFRESH_DIR = 'refresh'
# Handoff estimates (2026-11-26): median 790k Jev input tokens per LLM-era sermon to reclassify; about $0.025 to
# rescore one sermon's blocks. Estimates only; the ledger enforces the ceiling per request.
RECLASSIFY_USD_PER_SERMON = Decimal('0.033')
RESCORE_USD_PER_SERMON = Decimal('0.025')
ATTEMPTS_PER_SERMON = 400
MAX_INVOCATIONS = 2
KEPT_STATUSES = frozenset({'accepted_sermon', 'review_required'})


def is_legacy(extraction_path: str) -> bool:
    """The saved classification came from the local LLM, not the Jev-first classifier."""
    model = str((read_json(Path(extraction_path)).get('classification') or {}).get('model') or '')
    return not model.startswith('jev')


def select(sermons: list[dict], *, profile_ids: list[int], video_ids: list[int]) -> dict:
    """Kept explainer sermons of the given canonical profiles, plus the given videos; only legacy ones are chosen."""
    if not profile_ids and not video_ids:
        raise ValueError('Name at least one --profile-id or --video-id')
    by_video = {s['video_id']: s for s in sermons}
    unknown = [v for v in video_ids if v not in by_video]
    if unknown:
        raise ValueError(f'not kept explainer sermons: {unknown}')
    wanted = {data.pool_key(p) for p in profile_ids}
    empty = sorted(p for p in profile_ids if not any(s['pastor'] == data.pool_key(p) for s in sermons))
    if empty:
        raise ValueError(f'profiles with no kept explainer sermons (use the canonical id): {empty}')
    named = [s for s in sermons if s['pastor'] in wanted or s['video_id'] in set(video_ids)]
    chosen = [s for s in named if is_legacy(s['extraction_path'])]
    return dict(chosen=chosen, already_jev=sorted(s['video_id'] for s in named if s not in chosen))


def window(payload: Mapping[str, Any]) -> dict | None:
    w = payload.get('sermon_window') or None
    return dict(start_seconds=w.get('start_seconds'), end_seconds=w.get('end_seconds')) if w else None


def status(payload: Mapping[str, Any]) -> str | None:
    disposition = payload.get('final_disposition') or (payload.get('classification') or {}).get('final_disposition') or {}
    return disposition.get('status')


def outside_share(payload: Mapping[str, Any]) -> float | None:
    """Share of the words in the sermon blocks whose midpoint lies outside the saved sermon window."""
    w = window(payload)
    try:
        blocks = public_set.sermon_blocks(payload)
    except (KeyError, ValueError):
        return None
    words = sum(len(b['text'].split()) for b in blocks)
    if not w or not words:
        return None
    out = sum(len(b['text'].split()) for b in blocks
              if not w['start_seconds'] <= (b['start_seconds'] + b['end_seconds']) / 2 <= w['end_seconds'])
    return round(out / words, 4)


def summary_of(payload: Mapping[str, Any]) -> dict:
    try:
        blocks = len(public_set.sermon_blocks(payload))
    except (KeyError, ValueError):
        blocks = 0
    return dict(model=(payload.get('classification') or {}).get('model'), status=status(payload), window=window(payload),
                sermon_blocks=blocks, outside_window_share=outside_share(payload))


class LedgerObserver:
    """Reserves every Jev request of the current sermon in the run's ledger, then records its reported usage."""

    def __init__(self, ledger: PilotLedger):
        self.ledger, self.scope, self._lock = ledger, 'none', threading.Lock()

    def reserve(self, *, model: str, questions: int) -> str:
        with self._lock:
            prefix = f'reclassify/{self.scope}/'
            entry = f'{prefix}{self.ledger.entry_count(prefix)}'
            self.ledger.reserve(entry, 'reclassify', JEV_REQUEST_RESERVATION, model=model, questions=questions)
        return entry

    def resolve(self, ticket: str, *, result: Any, error: BaseException | None) -> None:
        tokens = jev_transport.usage_input_tokens(result) if error is None else None
        if tokens is not None and tokens <= JEV_REQUEST_TOKEN_LIMIT:
            self.ledger.resolve(ticket, actual_usd=list_price_usd(tokens, 0, JEV_INPUT_USD_PER_MILLION, JEV_OUTPUT_USD_PER_MILLION),
                                input_tokens=tokens, output_tokens=0)
        else:
            self.ledger.resolve(ticket, actual_usd=None, error=type(error).__name__ if error else 'usage_missing')


def plan(chosen: list[dict], already_jev: list[int], ceiling_usd: Decimal) -> dict:
    n = len(chosen)
    return dict(video_ids=[s['video_id'] for s in chosen], profiles=sorted({s['pastor'] for s in chosen}),
                sermons=n, already_jev_skipped=already_jev, ceiling_usd=str(ceiling_usd),
                estimated_reclassify_usd=str(RECLASSIFY_USD_PER_SERMON * n),
                estimated_rescore_usd=str(RESCORE_USD_PER_SERMON * n),
                suggested_ceiling_usd=str((RECLASSIFY_USD_PER_SERMON * n * Decimal('1.5')).quantize(Decimal('0.01'))),
                ceiling_attempts=ATTEMPTS_PER_SERMON * max(n, 1), invocations=0)


def archive(folder: Path, out: Path, sermon: Mapping[str, Any], measured: Mapping[str, Any]) -> None:
    """Copy what the reclassification and rescoring will replace; an existing archive is never overwritten."""
    target = folder / 'archive' / f"v{sermon['video_id']}"
    if (target / 'archived.json').exists():
        return
    target.mkdir(parents=True, exist_ok=True)
    proposed = Path(sermon['extraction_path'])
    shutil.copy2(proposed, target / 'proposed.json')
    audit = proposed.parent / 'llm-classification-v1.json'
    if audit.exists():
        shutil.copy2(audit, target / 'llm-classification-v1.json')
    signals = out / 'signals' / f"v{sermon['video_id']}.json"
    if signals.exists():
        shutil.copy2(signals, target / 'signals.json')
    write_json(target / 'measured.json', measured.get(str(sermon['video_id'])))
    write_json(target / 'archived.json', dict(extraction_path=str(proposed), had_audit=audit.exists(),
                                              had_signals=signals.exists()))


def run(out: Path, name: str, sermons: list[dict], *, profile_ids: list[int], video_ids: list[int],
        ceiling_usd: Decimal, check_only: bool, reclassify: Callable[[int], Any], measure: Callable[[dict], dict],
        drop: Callable[[list[int]], None], state: Callable[[], dict] | None = None, echo=print) -> dict:
    """`reclassify(video_id)` runs the production reclassification for one video (Jev requests go through the
    transport, so this run's observer reserves each one); `measure` recomputes the free measures; `drop` records
    pool drops in `sermon_decisions.json`."""
    if not name or '/' in name or name.startswith('.'):
        raise ValueError('--run must be a plain folder name, for example pilot-1')
    folder = out / REFRESH_DIR / name
    selection = select(sermons, profile_ids=profile_ids, video_ids=video_ids)
    plan_path = folder / 'plan.json'
    if check_only:
        if plan_path.exists() and read_json(plan_path)['invocations'] > 0:
            raise ValueError(f'{name} has already run; choose a new --run name')
        result = plan(selection['chosen'], selection['already_jev'], ceiling_usd)
        folder.mkdir(parents=True, exist_ok=True)
        write_json(plan_path, result)
        return result | dict(plan=str(plan_path), next=f'pte analysis benchmark-explainer refresh --run {name} '
                             f'... --ceiling-usd {ceiling_usd} (same selection, without --check-only)')
    if not plan_path.exists():
        raise ValueError(f'No plan for {name}: run the same command with --check-only first')
    frozen = read_json(plan_path)
    if (folder / 'result.json').exists():
        raise ValueError(f'{name} is complete and runs once')
    chosen_ids = [s['video_id'] for s in selection['chosen']]
    if Decimal(frozen['ceiling_usd']) != ceiling_usd or not set(chosen_ids) <= set(frozen['video_ids']):
        raise ValueError(f'The selection or ceiling differs from the plan for {name}; use the planned one '
                         f"(ceiling {frozen['ceiling_usd']}) or a new --run name")
    if frozen['invocations'] >= MAX_INVOCATIONS:
        raise ValueError(f'{name} was already started {MAX_INVOCATIONS} times (bounded retry); unfinished sermons stay as they are')
    if state is not None and frozen['invocations'] == 0 and state()['dirty']:
        raise ValueError('Uncommitted source changes: commit before the paid step so the run is reproducible')
    frozen['invocations'] += 1
    write_json(plan_path, frozen)
    planned = [s for s in sermons if s['video_id'] in set(frozen['video_ids'])]
    rows_path = folder / 'rows.json'
    rows: dict[str, dict] = read_json(rows_path) if rows_path.exists() else {}
    measured_path = out / 'measured.json'
    ledger = PilotLedger(folder / 'ledger.json', ceiling_usd=ceiling_usd, ceiling_attempts=frozen['ceiling_attempts'],
                         journal=True)
    observer = LedgerObserver(ledger)
    try:
        with jev_transport.observed(observer):
            for number, sermon in enumerate(planned, 1):
                key = str(sermon['video_id'])
                if key in rows:
                    continue   # finished in the earlier invocation
                measured = read_json(measured_path)
                archive(folder, out, sermon, measured)
                before = summary_of(read_json(folder / 'archive' / f'v{key}' / 'proposed.json'))
                observer.scope = f'v{key}'
                try:
                    reclassify(sermon['video_id'])
                except jev_transport.JevFatalError:
                    raise   # the ceiling, an unknown model or bad credentials: stop; finished sermons are kept
                except Exception as error:   # recorded, never retried in this run; the sermon keeps its old files
                    rows[key] = dict(video_id=sermon['video_id'], pastor=sermon['pastor'], before=before,
                                     outcome='failed', error=f'{type(error).__name__}: {str(error)[:200]}')
                    write_json(rows_path, rows)
                    echo(f"{number}/{len(planned)} v{key}: failed ({type(error).__name__})")
                    continue
                payload = read_json(Path(sermon['extraction_path']))
                after = summary_of(payload)
                signals = out / 'signals' / f'v{key}.json'
                if after['status'] not in KEPT_STATUSES or not after['window'] or not after['sermon_blocks']:
                    outcome = 'dropped'
                    drop([sermon['video_id']])
                    signals.unlink(missing_ok=True)
                else:
                    from . import score
                    outcome = 'stale' if signals.exists() and score.is_stale(out, sermon) else 'unchanged'
                    if outcome == 'stale':
                        signals.unlink()
                    measured[key] = measure(sermon)
                    write_json(measured_path, measured)
                rows[key] = dict(video_id=sermon['video_id'], pastor=sermon['pastor'], before=before, after=after,
                                 outcome=outcome, ledger_usd=str(ledger.committed_usd()))
                write_json(rows_path, rows)
                echo(f"{number}/{len(planned)} v{key} ({sermon['pastor']}): {outcome}; window "
                     f"{before['window']} -> {after['window']}; ledger ${ledger.committed_usd()}")
    finally:
        ledger.checkpoint()
        ledger.close()
    done = [r for r in rows.values() if r['outcome'] != 'failed']
    result = dict(run=name, planned=len(planned), finished=len(rows), failed=sum(r['outcome'] == 'failed' for r in rows.values()),
                  dropped=sorted(r['video_id'] for r in done if r['outcome'] == 'dropped'),
                  to_rescore=sorted(r['video_id'] for r in done if r['outcome'] == 'stale'),
                  unchanged=sorted(r['video_id'] for r in done if r['outcome'] == 'unchanged'),
                  ledger=dict(committed_usd=str(ledger.committed_usd()), ceiling_usd=str(ceiling_usd)),
                  next='pte analysis benchmark-explainer score-added --ceiling-usd <estimate x 1.5>, then refresh-report')
    if len(rows) == len(planned) and not result['failed']:
        write_json(folder / 'result.json', result)
    return result
