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
from typing import Any, Callable, Collection, Mapping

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
# Production's message when the Jev first pass produces no sermon window and there is no local LLM to fall back to
# (`extraction.reclassify_video`). It covers two different cases (pilot-1, 2026-11-26): the gate says the recording
# is not a sermon (4190, a mission report), or Jev finds a sermon but cannot settle its boundaries (895, Phil Mills:
# 54 of 83 blocks principal sermon, gate 0.91 sermon). Only the first leaves the pool (`no_jev_sermon`); the second
# keeps its old classification and scores (`jev_unresolved`). Brian: "make sure it's not overly conservative".
NO_JEV_SERMON = 'No semantic classifier produced a sermon candidate'
NON_SERMON_GATE_CHOICES = frozenset({'other_non_sermon_event', 'funeral_or_memorial', 'music_or_concert',
                                     'religious_education_or_bible_class'})
DROPPED_OUTCOMES = frozenset({'dropped', 'no_jev_sermon'})


def gate_says_not_a_sermon(gate: Mapping[str, Any] | None) -> bool:
    return bool(gate) and gate.get('choice') in NON_SERMON_GATE_CHOICES


def is_no_jev_sermon(error: BaseException | str) -> bool:
    return NO_JEV_SERMON in str(error)


def latest_gate(extraction_path: str) -> dict | None:
    """The newest saved Jev recording-gate answer for this recording (choice and probabilities), for the report."""
    cache = Path(extraction_path).parent / 'inference-cache' / 'typesafe-first'
    files = sorted(cache.glob('*/recording-gates/*.json'), key=lambda f: f.stat().st_mtime) if cache.exists() else []
    if not files:
        return None
    answer = read_json(files[-1]).get('answer') or {}
    return dict(choice=answer.get('choice'), probabilities=answer.get('probabilities'))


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
    """None when the payload has no complete window (a rejected recording saves one with empty edges)."""
    w = payload.get('sermon_window') or {}
    if w.get('start_seconds') is None or w.get('end_seconds') is None:
        return None
    return dict(start_seconds=w['start_seconds'], end_seconds=w['end_seconds'])


def status(payload: Mapping[str, Any]) -> str | None:
    disposition = payload.get('final_disposition') or (payload.get('classification') or {}).get('final_disposition') or {}
    return disposition.get('status')


def outside_share(payload: Mapping[str, Any], blocks: list[dict] | None = None) -> float | None:
    """Share of the words in the sermon blocks whose midpoint lies outside the saved sermon window."""
    w = window(payload)
    if blocks is None:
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


def summary_of(payload: Mapping[str, Any], blocks: list[dict] | None = None) -> dict:
    """`blocks`: the explainer's blocks when known (after a refresh); otherwise the labelled sermon blocks."""
    if blocks is None:
        try:
            blocks = public_set.sermon_blocks(payload)
        except (KeyError, ValueError):
            blocks = []
    return dict(model=(payload.get('classification') or {}).get('model'), status=status(payload), window=window(payload),
                sermon_blocks=len(blocks), outside_window_share=outside_share(payload, blocks))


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
    from . import grid
    grid.freeze(out, sermon['video_id'], read_json(target / 'proposed.json'), source=f'refresh {folder.name}')
    write_json(target / 'archived.json', dict(extraction_path=str(proposed), had_audit=audit.exists(),
                                              had_signals=signals.exists()))


def recheck(out: Path, name: str, *, undrop: Callable[[list[int]], None], echo=print) -> dict:
    """Free: re-apply the current no-window rule to a run's saved rows (no Jev request). A recording dropped as
    `no_jev_sermon` whose gate did not say "not a sermon" returns to the pool with its archived scores."""
    folder = out / REFRESH_DIR / name
    rows_path = folder / 'rows.json'
    if not rows_path.exists():
        raise ValueError(f'No rows for {name}')
    rows = read_json(rows_path)
    returned = []
    for key, row in sorted(rows.items(), key=lambda kv: int(kv[0])):
        if row['outcome'] != 'no_jev_sermon' or gate_says_not_a_sermon(row.get('gate')):
            continue
        signals, archived = out / 'signals' / f'v{key}.json', folder / 'archive' / f'v{key}' / 'signals.json'
        if not signals.exists() and archived.exists():
            shutil.copy2(archived, signals)
        undrop([int(key)])
        rows[key] = dict(row, outcome='jev_unresolved', rechecked_from='no_jev_sermon')
        returned.append(int(key))
        echo(f'v{key}: back in the pool with its old classification and scores (gate {(row.get("gate") or {}).get("choice")})')
    write_json(rows_path, rows)
    result_path = folder / 'result.json'
    if result_path.exists():
        result = read_json(result_path)
        result['no_jev_sermon_dropped'] = sorted(int(k) for k, r in rows.items() if r['outcome'] == 'no_jev_sermon')
        result['jev_unresolved_kept'] = sorted(int(k) for k, r in rows.items() if r['outcome'] == 'jev_unresolved')
        write_json(result_path, result)
    return dict(run=name, returned_to_pool=returned,
                still_dropped=sorted(int(k) for k, r in rows.items() if r['outcome'] in DROPPED_OUTCOMES))


def restore(folder: Path, sermon: Mapping[str, Any]) -> None:
    """Put the archived extraction and classification audit file back (the signals and measures were not touched yet)."""
    target = folder / 'archive' / f"v{sermon['video_id']}"
    proposed = Path(sermon['extraction_path'])
    shutil.copy2(target / 'proposed.json', proposed)
    if (target / 'llm-classification-v1.json').exists():
        shutil.copy2(target / 'llm-classification-v1.json', proposed.parent / 'llm-classification-v1.json')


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

    def no_jev_sermon(sermon: Mapping[str, Any], before: dict, error: str) -> dict:
        """No Jev window: drop the recording only when the gate says it is not a sermon; files stay either way."""
        gate = latest_gate(sermon['extraction_path'])
        row = dict(video_id=sermon['video_id'], pastor=sermon['pastor'], before=before, error=error, gate=gate,
                   ledger_usd=str(ledger.committed_usd()))
        if gate_says_not_a_sermon(gate):
            drop([sermon['video_id']])
            (out / 'signals' / f"v{sermon['video_id']}.json").unlink(missing_ok=True)
            return row | dict(outcome='no_jev_sermon')
        return row | dict(outcome='jev_unresolved')

    by_id = {str(s['video_id']): s for s in planned}
    for key, row in list(rows.items()):   # rows recorded as failures before this outcome existed
        if row['outcome'] == 'failed' and is_no_jev_sermon(row.get('error', '')) and key in by_id:
            rows[key] = no_jev_sermon(by_id[key], row['before'], row['error'])
            echo(f"v{key}: no Jev sermon (recorded earlier); dropped from the pool")
    write_json(rows_path, rows)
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
                    if jev_transport.tripped() is not None:   # a caller swallowed the stop: undo what it wrote
                        raise jev_transport.tripped()
                except jev_transport.JevFatalError:
                    restore(folder, sermon)
                    raise   # the ceiling, an unknown model or bad credentials: stop; finished sermons are kept
                except Exception as error:   # recorded, never retried in this run; the sermon keeps its old files
                    if is_no_jev_sermon(error):
                        rows[key] = no_jev_sermon(sermon, before, f'{type(error).__name__}: {error}')
                        write_json(rows_path, rows)
                        echo(f"{number}/{len(planned)} v{key} ({sermon['pastor']}): no Jev window; "
                             f"{rows[key]['outcome']}; ledger ${ledger.committed_usd()}")
                        continue
                    rows[key] = dict(video_id=sermon['video_id'], pastor=sermon['pastor'], before=before,
                                     outcome='failed', error=f'{type(error).__name__}: {str(error)[:200]}')
                    write_json(rows_path, rows)
                    echo(f"{number}/{len(planned)} v{key}: failed ({type(error).__name__})")
                    continue
                payload = read_json(Path(sermon['extraction_path']))
                from . import grid
                after = summary_of(payload, grid.scoring_blocks(out, sermon, payload)[0] if grid.is_jev(payload) else None)
                signals = out / 'signals' / f'v{key}.json'
                if not str(after['model'] or '').startswith('jev'):
                    # The Jev first pass abstained and the production fallback (local LLM or rules) answered: put the
                    # old files back so the classification and its scores still match; the sermon stays local-LLM.
                    restore(folder, sermon)
                    rows[key] = dict(video_id=sermon['video_id'], pastor=sermon['pastor'], before=before, after=after,
                                     outcome='jev_abstained', warnings=list((payload.get('classification') or {}).get('warnings') or [])[:5],
                                     ledger_usd=str(ledger.committed_usd()))
                    write_json(rows_path, rows)
                    echo(f"{number}/{len(planned)} v{key}: Jev first pass abstained; old classification restored")
                    continue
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
                  no_jev_sermon_dropped=sorted(r['video_id'] for r in done if r['outcome'] == 'no_jev_sermon'),
                  jev_unresolved_kept=sorted(r['video_id'] for r in done if r['outcome'] == 'jev_unresolved'),
                  to_rescore=sorted(r['video_id'] for r in done if r['outcome'] == 'stale'),
                  unchanged=sorted(r['video_id'] for r in done if r['outcome'] == 'unchanged'),
                  jev_abstained_restored=sorted(r['video_id'] for r in done if r['outcome'] == 'jev_abstained'),
                  ledger=dict(committed_usd=str(ledger.committed_usd()), ceiling_usd=str(ceiling_usd)),
                  next='pte analysis benchmark-explainer score-added --ceiling-usd <estimate x 1.5>, then refresh-report')
    if len(rows) == len(planned) and not result['failed']:
        write_json(folder / 'result.json', result)
    return result


# ---- refresh-report (free) ------------------------------------------------------------------------------------------

MOVE_THRESHOLD = 0.2   # fixed before any refresh ran (2026-11-26): a want-fit change above this, or a floor change, counts
TOP_RANKS = 10         # the rule decides only on a move among the top-10 profiles (spec §18)


def before_inputs(folder: Path, rows: Mapping[str, Mapping], sermons: list[dict], scored: Mapping[int, Mapping],
                  measured: Mapping[int, Mapping]) -> tuple[list[dict], dict, dict]:
    """The pool as it was before this run: archived signals and measures for refreshed sermons, dropped ones restored."""
    done = {int(k): r for k, r in rows.items() if r['outcome'] != 'failed'}
    before_sermons = list(sermons) + [dict(video_id=v, pastor=r['pastor'],
                                           extraction_path=str(folder / 'archive' / f'v{v}' / 'proposed.json'))
                                      for v, r in sorted(done.items()) if r['outcome'] in DROPPED_OUTCOMES]
    scored_b, measured_b = dict(scored), dict(measured)
    for video in done:
        archived = folder / 'archive' / f'v{video}'
        if (archived / 'signals.json').exists():
            scored_b[video] = read_json(archived / 'signals.json')
        old = read_json(archived / 'measured.json') if (archived / 'measured.json').exists() else None
        if old is not None:
            measured_b[video] = old
    return before_sermons, scored_b, measured_b


def compare(concerns: Mapping, before: Mapping, after: Mapping, profiles: list[str], saved: Mapping | None) -> dict:
    """Per refreshed profile: want fit, rank and floor before and after, and the fixed move rule."""
    rows = []
    for pastor in profiles:
        b, a = before['pastors'].get(pastor), after['pastors'].get(pastor)
        fit_b, fit_a = (b or {}).get('want_fit'), (a or {}).get('want_fit')
        change = None if fit_b is None or fit_a is None else round(fit_a - fit_b, 3)
        floor_b, floor_a = (b or {}).get('below_floor'), (a or {}).get('below_floor')
        moved = (change is None and (b is None) != (a is None)) or (change is not None and abs(change) > MOVE_THRESHOLD) \
            or bool(floor_b) != bool(floor_a)
        rows.append(dict(pastor=pastor, sermons_before=(b or {}).get('sermons'), sermons_after=(a or {}).get('sermons'),
                         want_fit_before=fit_b, want_fit_after=fit_a, change=change,
                         rank_before=(b or {}).get('rank'), rank_after_provisional=(a or {}).get('rank'),
                         below_floor_before=floor_b, below_floor_after=floor_a, moved=moved,
                         concerns={cid: dict(before=(b or {}).get('wants', {}).get(cid, {}).get('score'),
                                             after=(a or {}).get('wants', {}).get(cid, {}).get('score'))
                                   for cid in [c['id'] for c in concerns['concerns'] if c['kind'] == 'want']}))
    reproduces = None
    if saved is not None:
        reproduces = all(before['pastors'].get(p, {}).get('rank') == saved['pastors'].get(p, {}).get('rank')
                         for p in saved['pastors'])
    moved = [r['pastor'] for r in rows if r['moved']]
    in_top = [r for r in rows if (r['rank_before'] or TOP_RANKS + 1) <= TOP_RANKS]
    moved_top = [r['pastor'] for r in in_top if r['moved']]
    if moved_top:
        verdict = 'a top-10 profile moved: the leak drives the ranking and the full reclassification is justified'
    elif len(in_top) < TOP_RANKS:
        verdict = (f'not the decision test: the rule applies to the top-10 profiles and this run refreshed '
                   f'{len(in_top)} of them; {len(moved)} profile(s) moved' + (f" ({', '.join(moved)})" if moved else ''))
    else:
        verdict = 'no top-10 profile moved: the full run can wait for question-level reuse'
    return dict(threshold=MOVE_THRESHOLD, top_ranks=TOP_RANKS, profiles=rows, moved=moved, moved_in_top=moved_top,
                verdict=verdict, before_reproduces_saved_reading=reproduces)


def _fmt(value, digits=2):
    return '—' if value is None else (f'{value:+.{digits}f}' if isinstance(value, float) else str(value))


def _status_cell(row: Mapping) -> str:
    if row['outcome'] in ('no_jev_sermon', 'jev_unresolved'):
        gate = row.get('gate') or {}
        probabilities = gate.get('probabilities') or {}
        top = ', '.join(f'{k} {v:.2f}' for k, v in sorted(probabilities.items(), key=lambda kv: -kv[1])[:2])
        kept = 'kept with old classification' if row['outcome'] == 'jev_unresolved' else 'dropped'
        return f"no Jev window ({kept}); gate {gate.get('choice') or '?'} ({top})"
    return (row.get('after') or {}).get('status') or row.get('error', '')


def render(name: str, rows: Mapping[str, Mapping], comparison: Mapping, names: Mapping[str, str],
           titles: Mapping[int, str] | None = None) -> str:
    lines = [f'# Refresh {name}: before and after', '',
             'Ranks after are provisional: pastors outside this run still have scores from local-LLM classifications. '
             f"Rule fixed in advance: a profile moved if its want fit changed by more than {comparison['threshold']} or it "
             'crossed the floor.', '', f"**Result:** {comparison['verdict']}.", '']
    if comparison['before_reproduces_saved_reading'] is not None:
        lines += [f"Rebuilt 'before' reading reproduces the saved church-fit ranks: "
                  f"{'yes' if comparison['before_reproduces_saved_reading'] else 'NO (other inputs changed since; read with care)'}.", '']
    lines += ['## Profiles', '', '| Profile | Sermons | Want fit before | After | Change | Rank before | After (provisional) | Floor before | After | Moved |',
              '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for r in comparison['profiles']:
        lines.append(f"| {names.get(r['pastor'], r['pastor'])} | {r['sermons_before']} → {r['sermons_after']} | "
                     f"{_fmt(r['want_fit_before'])} | {_fmt(r['want_fit_after'])} | {_fmt(r['change'])} | "
                     f"{_fmt(r['rank_before'])} | {_fmt(r['rank_after_provisional'])} | "
                     f"{', '.join(r['below_floor_before'] or []) or 'meets'} | {', '.join(r['below_floor_after'] or []) or 'meets'} | "
                     f"{'yes' if r['moved'] else 'no'} |")
    dropped = [r for r in rows.values() if r['outcome'] in DROPPED_OUTCOMES]
    if dropped:
        lines += ['', f'**Left the pool ({len(dropped)}):** to keep one, remove its "drop" from `sermon_decisions.json` '
                  'and restore its scores from `archive/v<id>/signals.json`.']
    lines += ['', '## Recordings', '', '| Video | Title | Profile | Outcome | Window before | Window after | Outside before | Outside after | Status after |',
              '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']

    def span(w):
        if not w or w.get('start_seconds') is None or w.get('end_seconds') is None:  # rows saved before window() checked edges
            return '—'
        return f"{w['start_seconds'] / 60:.1f}-{w['end_seconds'] / 60:.1f} min"

    for key in sorted(rows, key=int):
        r = rows[key]
        after = r.get('after') or {}
        share = lambda x: '—' if x is None else f'{x:.0%}'
        title = ((titles or {}).get(int(key)) or '').replace('|', '/')[:60]
        lines.append(f"| {key} | {title} | {names.get(r['pastor'], r['pastor'])} | {r['outcome']} | {span(r['before']['window'])} | "
                     f"{span(after.get('window'))} | {share(r['before']['outside_window_share'])} | "
                     f"{share(after.get('outside_window_share'))} | {_status_cell(r)} |")
    short = short_windows(rows)
    if short:
        lines += ['', f'## Short windows to review ({len(short)})', '',
                  f'New windows under {SHORT_WINDOW_SECONDS / 60:.0f} minutes. Kept, not dropped: a message split by hymns '
                  'can resolve to one piece (pilot-1, 1284). Check each against its recording.', '']
        lines += [f"- {key} ({names.get(rows[key]['pastor'], rows[key]['pastor'])}): {span(rows[key]['after']['window'])}, "
                  f"before {span(rows[key]['before']['window'])}" for key in short]
    return '\n'.join(lines) + '\n'


SHORT_WINDOW_SECONDS = 15 * 60   # fixed 2026-11-26 after pilot-1 (1284): review, never an automatic drop


def short_windows(rows: Mapping[str, Mapping]) -> list[str]:
    """Kept recordings whose new window is under 15 minutes."""
    out = []
    for key in sorted(rows, key=int):
        w = (rows[key].get('after') or {}).get('window')
        if rows[key]['outcome'] == 'stale' and w and w['end_seconds'] - w['start_seconds'] < SHORT_WINDOW_SECONDS:
            out.append(key)
    return out


# ---- refresh-replay (free) ------------------------------------------------------------------------------------------

ACCEPTED_TIERS = frozenset({'high', 'medium'})
WINDOW_TOLERANCE_SECONDS = 1.0


def replay_checks(rows: Mapping[str, Mapping], replayed: Mapping[int, Mapping], *, expect_resolved: list[int],
                  expect_unresolved: list[int]) -> dict:
    """Judge a no-request replay of the current Jev-first locator against a run's saved outcomes.

    Fixed before the replay (pilot-1, 2026-11-26): each expected-resolved recording gets a medium or high window; each
    expected-unresolved one stays low; every recording the run accepted (`stale`) keeps its window within 1 s; and
    no replay needed a provider request (a refused request means the replay is not what production would do)."""
    checks = []
    for video, result in sorted(replayed.items()):
        row = rows[str(video)]
        accepted = result.get('tier') in ACCEPTED_TIERS and not result.get('refused') and not result.get('error')
        if video in expect_resolved:
            checks.append(dict(video_id=video, check='resolves', passed=accepted))
        elif video in expect_unresolved:
            checks.append(dict(video_id=video, check='stays unresolved',
                               passed=result.get('tier') == 'low' and not result.get('refused')))
        elif row['outcome'] == 'stale':
            saved = (row.get('after') or {}).get('window') or {}
            same = accepted and all(
                saved.get(k) is not None and result.get(k) is not None
                and abs(float(saved[k]) - float(result[k])) <= WINDOW_TOLERANCE_SECONDS
                for k in ('start_seconds', 'end_seconds'))
            checks.append(dict(video_id=video, check='window unchanged', passed=same))
        else:
            checks.append(dict(video_id=video, check='reported only', passed=None))
    judged = [c for c in checks if c['passed'] is not None]
    missing = sorted(set(expect_resolved + expect_unresolved) - set(replayed))
    return dict(checks=checks, missing_expected=missing,
                verdict='PASS' if judged and all(c['passed'] for c in judged) and not missing else 'FAIL')


def render_replay(name: str, rows: Mapping[str, Mapping], replayed: Mapping[int, Mapping], judged: Mapping,
                  version: str) -> str:
    minutes = lambda r: ('—' if r.get('start_seconds') is None
                         else f"{float(r['start_seconds']) / 60:.1f}-{float(r['end_seconds']) / 60:.1f} min")
    saved_window = lambda row: minutes(((row.get('after') or row.get('before')) or {}).get('window') or {})
    lines = [f'# Refresh {name}: replay of the current locator', '',
             f'Locator `{version}`, replayed from saved Jev answers only; any request it would send is refused and '
             'reported. Recordings the run dropped are not replayed.', '',
             f"**Verdict: {judged['verdict']}.**" + (f" Expected but not replayed: {judged['missing_expected']}."
                                                     if judged['missing_expected'] else ''), '',
             '| Video | Outcome in run | Window in run | Replay tier | Replay window | Rival ratio | Refused | Check | Result |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    by_video = {c['video_id']: c for c in judged['checks']}
    for video, result in sorted(replayed.items()):
        row, check = rows[str(video)], by_video[video]
        outcome = '—' if check['passed'] is None else ('pass' if check['passed'] else 'FAIL')
        ratio = result.get('competing_component_ratio')
        lines.append(f"| {video} | {row['outcome']} | {saved_window(row)} | {result.get('tier') or result.get('error')} | "
                     f"{minutes(result)} | {'—' if ratio is None else f'{ratio:.2f}'} | {result.get('refused', 0)} | "
                     f"{check['check']} | {outcome} |")
    return '\n'.join(lines) + '\n'


# ---- refresh-risk (free): which unrefreshed profiles could reach the top N --------------------------------------------

RISK_BUFFER = 2.0   # Brian, 2026-11-26: allowance = buffer x the largest rise any refreshed profile has shown
# Only a rise can carry a profile into the top N. Not scaled by the share of a profile refreshed: in the first 40
# refreshed profiles rises did not grow with that share (the largest came at 50-71%), and dividing by small shares
# turned noise into allowances near 2.


def observed_changes(reports: list[Mapping], floor_ids: list[str]) -> dict:
    """Largest want-fit rise and largest floor-concern rise across refreshed profiles' reports."""
    fit, floor, seen = 0.0, 0.0, set()
    for report in reports:
        for row in report['profiles']:
            if row.get('change') is not None:
                fit = max(fit, row['change'])
            for cid in floor_ids:
                c = (row.get('concerns') or {}).get(cid) or {}
                if c.get('before') is not None and c.get('after') is not None:
                    floor = max(floor, c['after'] - c['before'])
            seen.add(row['pastor'])
    return dict(max_fit_rise=fit, max_floor_rise=floor, profiles_observed=len(seen))


def at_risk(pastors: Mapping[str, Mapping], legacy: Mapping[str, int], *, top_n: int, fit_bound: float,
            floor_bound: float, unresolved: Mapping[str, int] | None = None,
            excluded: Collection[str] = ()) -> dict:
    """Profiles with local-LLM sermons that could enter the top N if refreshing raised them by up to the bounds.

    Pastors below a floor rank after everyone who meets it, so a below-floor profile is at risk only if each floor
    it misses is within `floor_bound` of typical (0) and its want fit is within `fit_bound` of the cutoff.
    `unresolved`: local-LLM sermons Jev already abstained on; refreshing cannot settle them, so a profile whose only
    local-LLM sermons are those is listed apart.
    `excluded`: pastors not eligible for this church; they neither hold a top-N place nor need refreshing."""
    unresolved = unresolved or {}
    ranked = [kv for kv in sorted(pastors.items(), key=lambda kv: kv[1]['rank']) if kv[0] not in excluded]
    cutoff = ranked[top_n - 1][1]['want_fit']
    rows, unsettled = [], []
    for pastor, row in ranked[top_n:]:
        total = legacy.get(pastor, 0)
        if not total:
            continue
        refreshable = total - min(unresolved.get(pastor, 0), total)
        fit = row.get('want_fit')
        floors = {cid: (row.get('wants') or {}).get(cid, {}).get('score') for cid in row.get('below_floor') or []}
        if not (fit is not None and fit + fit_bound >= cutoff
                and all(score is not None and score + floor_bound >= 0 for score in floors.values())):
            continue
        if refreshable:
            rows.append(dict(pastor=pastor, rank=row['rank'], want_fit=fit, below_floor=floors,
                             legacy_sermons=refreshable))
        else:
            unsettled.append(dict(pastor=pastor, rank=row['rank'], want_fit=fit, below_floor=floors,
                                  unresolved_sermons=total))
    return dict(top_n=top_n, cutoff_want_fit=cutoff, excluded=sorted(excluded), fit_bound=fit_bound, floor_bound=floor_bound, at_risk=rows,
                unresolved=unsettled, legacy_sermons=sum(r['legacy_sermons'] for r in rows))


def bound_violations(report: Mapping, floor_ids: list[str], fit_bound: float, floor_bound: float) -> list[str]:
    """Refreshed profiles that rose more than the bound the risk set was chosen with (the bound was wrong)."""
    out = []
    for row in report['profiles']:
        floor_rises = [c['after'] - c['before'] for cid, c in (row.get('concerns') or {}).items()
                       if cid in floor_ids and c.get('before') is not None and c.get('after') is not None]
        if (row.get('change') is not None and row['change'] > fit_bound) or any(r > floor_bound for r in floor_rises):
            out.append(row['pastor'])
    return out