"""Steps of the benchmark explainer; outputs under `<base>/evaluation/benchmark-explainer-v1/` (spec section 8).

Free steps: census, sermon-check, add-sermons, add-pool, sermon-review, explain, review, rank, report.
Paid steps: score and score-added (Jev).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable

from ..bound_claims.common import ensure_outside_repository, read_json, write_json
from ..config import build_paths, evaluation_root_for
from ..pastor_fit import corpus
from ..pastor_fit.cleaning import tokens
from ..pastor_fit.experiment import Fingerprints, distances, rank_credit
from ..pastor_fit.fingerprints import counts_from_counters
from . import EXPERIMENT, BENCHMARK_PASTORS, data, free, render, score, values

FLAG_RANK = 5


def _paths(base_dir: Path) -> tuple[Path, Path, Path]:
    paths = build_paths(base_dir)
    evaluation = evaluation_root_for(paths, base_dir)
    return ensure_outside_repository(evaluation / EXPERIMENT), evaluation, paths.database


def _need(path: Path, step: str) -> dict:
    if not path.exists():
        raise ValueError(f'{path.name} is missing; run `pte analysis benchmark-explainer {step}` first')
    return read_json(path)


def census(base_dir: Path) -> dict:
    _, _, database = _paths(base_dir)
    excluded: list = []
    sermons = data.load(database, excluded)
    by = Counter(s.pastor for s in sermons)
    return dict(excluded_without_sermon_window=excluded, pool_profiles=sum(1 for p in by if p.startswith('p')), pool_sermons=sum(n for p, n in by.items() if p.startswith('p')),
                benchmarks={BENCHMARK_PASTORS[int(p[1:])]: n for p, n in by.items() if p.startswith('b')})


# ---- step 1 and 2: sermon check and free dimensions -------------------------------------------------------------------

def _measure(sermon: dict) -> dict:
    try:
        return free.measure(Path(sermon['extraction_path']))
    except (ValueError, KeyError, TypeError) as error:   # free dimensions only: the sermon stays in, its values are missing
        return {name: None for name in free.DIMENSIONS} | {'error': f'{type(error).__name__}: {error}'}


def _checks(sermons: list[dict], targets: list[dict], database: Path, echo=print) -> list[dict]:
    """Stylometric sermon check (spec step 1) for `targets`, each against its benchmark's other sermons and the pool."""
    counters = {}
    for number, sermon in enumerate(sermons, 1):
        text, _ = corpus.window_text(Path(sermon['extraction_path']))
        counters[sermon['video_id']] = Counter(tokens(text))
        if number % 50 == 0:
            echo(f'{number}/{len(sermons)} sermons read')
    fp = Fingerprints(counts_from_counters(counters), {}, {})
    by_pastor: dict[str, list[int]] = defaultdict(list)
    for sermon in sermons:
        by_pastor[sermon['pastor']].append(sermon['video_id'])
    pool = sorted(p for p in by_pastor if p.startswith('p'))
    details = data.video_details(database, [s['video_id'] for s in targets])
    checks = []
    for sermon in targets:
        own = sermon['pastor']
        candidates = pool + [own]
        groups = [fp.style([v for v in by_pastor[c] if v != sermon['video_id']]) for c in candidates]
        dist = distances('style', fp.style([sermon['video_id']]), groups, groups)
        credit = rank_credit(dist[-1], dist[:-1], (FLAG_RANK,))
        nearest = [candidates[i] for i in sorted(range(len(candidates)), key=lambda i: dist[i])[:3]]
        checks.append(dict(video_id=sermon['video_id'], pastor=own, title=details[sermon['video_id']]['title'],
                           url=details[sermon['video_id']]['url'], own_rank=credit['expected_rank'],
                           flagged=credit['expected_rank'] > FLAG_RANK, nearest=nearest))
    return checks


def sermon_check(base_dir: Path, echo=print) -> dict:
    out, _, database = _paths(base_dir)
    out.mkdir(parents=True, exist_ok=True)
    if (out / 'sermon_check.json').exists():
        raise ValueError('sermon_check.json already exists; this step runs once (use add-sermons for new recordings)')
    excluded: list = []
    sermons = data.as_dicts(data.load(database, excluded))
    measured = {str(s['video_id']): _measure(s) for s in sermons}
    checks = _checks(sermons, [s for s in sermons if s['pastor'].startswith('b')], database, echo)
    write_json(out / 'sermons.json', sermons)
    write_json(out / 'measured.json', measured)
    write_json(out / 'sermon_check.json', dict(flag_rule=f'own benchmark ranked below {FLAG_RANK} of {len(set(s["pastor"] for s in sermons if s["pastor"].startswith("p"))) + 1}',
                                               checks=checks, excluded_without_sermon_window=excluded))
    return dict(sermons=len(sermons), benchmark_sermons=len(checks), flagged=sum(c['flagged'] for c in checks),
                excluded_without_sermon_window=[e['video_id'] for e in excluded])


def add_sermons(base_dir: Path, echo=print) -> dict:
    """Add benchmark recordings that gained an extraction since sermon-check (free): measure them, run the sermon
    check on them, and append them. The pool is unchanged. New recordings are then reviewed with
    `sermon-review --all` and scored with `score-added`."""
    out, _, database = _paths(base_dir)
    sermons = _need(out / 'sermons.json', 'sermon-check')
    check_file = _need(out / 'sermon_check.json', 'sermon-check')
    known = {s['video_id'] for s in sermons} | {e['video_id'] for e in check_file.get('excluded_without_sermon_window', [])}
    excluded: list = []
    current = data.as_dicts(data.load(database, excluded))
    pool_now = {s['video_id'] for s in current if s['pastor'].startswith('p')}
    pool_before = {s['video_id'] for s in sermons if s['pastor'].startswith('p')}
    if pool_now - pool_before:
        raise ValueError(f'{len(pool_now - pool_before)} analyzed pool sermons are not in the explainer yet; '
                         'run `pte analysis benchmark-explainer add-pool` first')
    added = [s for s in current if s['pastor'].startswith('b') and s['video_id'] not in known]
    new_excluded = [e for e in excluded if e['video_id'] not in known]
    if not added:
        if new_excluded:
            check_file.setdefault('excluded_without_sermon_window', []).extend(new_excluded)
            write_json(out / 'sermon_check.json', check_file)
        return dict(added=[], excluded_without_sermon_window=[e['video_id'] for e in new_excluded])
    measured = read_json(out / 'measured.json')
    for sermon in added:
        measured[str(sermon['video_id'])] = _measure(sermon)
    # Reference groups use the reviewed sets (drops and re-filings applied), so a new recording is compared with him.
    checks = _checks(_active_sermons(out) + added, added, database, echo)
    check_file['checks'].extend(checks)
    check_file.setdefault('excluded_without_sermon_window', []).extend(new_excluded)
    write_json(out / 'measured.json', measured)
    write_json(out / 'sermon_check.json', check_file)
    write_json(out / 'sermons.json', sermons + added)
    return dict(added=[dict(video_id=c['video_id'], benchmark=c['pastor'], title=c['title'], flagged=c['flagged']) for c in checks],
                excluded_without_sermon_window=[e['video_id'] for e in new_excluded],
                next='pte analysis benchmark-explainer sermon-review --all, then score-added')


USD_PER_BLOCK = 8.52 / 12_090   # section 11: the approved score run


def _usd_per_minute(out: Path, sermons: list[dict], measured: dict) -> float:
    """Jev dollars per sermon minute, from the blocks already scored (spec section 11's block price)."""
    blocks = minutes = 0.0
    for sermon in sermons:
        path = out / 'signals' / f"v{sermon['video_id']}.json"
        length = (measured.get(str(sermon['video_id'])) or {}).get('F:sermon_minutes')
        if path.exists() and length:
            blocks += len(read_json(path).get('blocks', []))
            minutes += length
    return USD_PER_BLOCK * blocks / minutes if minutes else USD_PER_BLOCK


def _rejected_no_sermon(extraction_path: str) -> bool:
    """The current classifier rejected the recording as not a sermon (a funeral, a concert). Its file can still carry
    an older rule-based sermon window, which is how profile analysis admitted it; its blocks have no labels."""
    payload = read_json(Path(extraction_path))
    disposition = payload.get('final_disposition') or (payload.get('classification') or {}).get('final_disposition') or {}
    return disposition.get('status') == 'rejected_no_sermon'


def add_pool(base_dir: Path, *, include_unnamed: bool = False, echo=print) -> dict:
    """Free: add pool sermons that profile analysis has and the explainer lacks (after `pte analysis backfill`):
    new sermons of pool pastors, and the sermons of newly analyzed named profiles (unnamed ones only with
    `include_unnamed`). Measures them and appends them; `score-added` then scores them. A sermon already in the
    explainer is never re-filed: if one now resolves to a different pastor, the step refuses."""
    out, _, database = _paths(base_dir)
    sermons = _need(out / 'sermons.json', 'sermon-check')
    known = {s['video_id'] for s in sermons}
    before = {s['video_id']: s['pastor'] for s in data.canonical_pool(database, [s for s in sermons if s['pastor'].startswith('p')])}
    left_out: dict = {}
    current = data.canonical_pool(database, [s for s in data.as_dicts(data.load(database, left_out=left_out)) if s['pastor'].startswith('p')])
    moved = sorted(s['video_id'] for s in current if s['video_id'] in before and before[s['video_id']] != s['pastor'])
    if moved:
        raise ValueError(f'{len(moved)} explainer sermons now belong to a different profile ({moved[:5]}); '
                         'resolve the profile change before adding to the pool')
    in_pool = set(before.values())
    unseen = [s for s in current if s['video_id'] not in known]
    not_sermons = sorted(s['video_id'] for s in unseen if _rejected_no_sermon(s['extraction_path']))
    new = [s for s in unseen if s['video_id'] not in not_sermons]
    names = data.pastor_names(database, sorted({s['pastor'] for s in new}))
    skipped = Counter(s['pastor'] for s in new
                      if s['pastor'] not in in_pool and not include_unnamed and names[s['pastor']].startswith('profile '))
    added = [s for s in new if s['pastor'] not in skipped]
    retired = sorted(set(before) - {s['video_id'] for s in current})
    if added:
        measured = read_json(out / 'measured.json')
        for number, sermon in enumerate(added, 1):
            measured[str(sermon['video_id'])] = _measure(sermon)
            if number % 25 == 0:
                echo(f'{number}/{len(added)} sermons measured')
        write_json(out / 'measured.json', measured)
        write_json(out / 'sermons.json', sermons + added)
    else:
        measured = read_json(out / 'measured.json')
    minutes = sum((measured.get(str(s['video_id'])) or {}).get('F:sermon_minutes') or 0 for s in added)
    by_pastor = Counter(s['pastor'] for s in added)
    return dict(
        added_sermons=len(added),
        new_pastors={names[p]: n for p, n in sorted(by_pastor.items()) if p not in in_pool},
        pool_pastors_with_new_sermons={names[p]: n for p, n in sorted(by_pastor.items()) if p in in_pool},
        skipped_unnamed_profiles={p: n for p, n in sorted(skipped.items())},
        no_longer_in_profile_analysis=len(retired),
        left_out_classifier_rejected_no_sermon=not_sermons,
        benchmark_profiles_left_out=left_out.get('benchmark_profiles', []),
        videos_listed_by_two_profiles=[f"{v['video_id']}: kept p{v['kept']}, also p{v['also_listed_by']}" for v in left_out.get('shared_videos', [])],
        benchmark_sermons_dropped_from_other_profiles=left_out.get('benchmark_sermons_in_other_profiles', []),
        sermon_minutes=round(minutes),
        estimated_jev_usd=round(minutes * _usd_per_minute(out, sermons, measured), 2),
        next='pte analysis benchmark-explainer score-added --ceiling-usd <about 1.5 x the estimate>')


_BRACKET = re.compile(r'\[([^\]]+)\]')


def propose(title: str, benchmark_name: str) -> tuple[str, str]:
    """Proposed keep or drop for a benchmark recording, from the speakers its title names in brackets."""
    surname = benchmark_name.split()[-1].lower()
    match = _BRACKET.search(title or '')
    if not match:
        return 'keep', "the title doesn't name a speaker"
    names = [name.strip() for name in match.group(1).split(',') if name.strip()]
    if len(names) == 1 and surname in names[0].lower():
        return 'keep', 'the title names him alone'
    if any(surname in name.lower() for name in names):
        return 'drop', f'the title names him with others ({match.group(1)})'
    return 'drop', f'the title names someone else ({match.group(1)})'


def sermon_review(base_dir: Path, ask: Callable[[str], str] = input, echo=print, all_recordings: bool = False,
                  open_url: Callable[[str], object] | None = None) -> dict:
    """Keep or drop benchmark recordings: the flagged ones, or with `all_recordings` every one, each with a proposal
    from its title (Enter accepts the proposal). Undecided recordings are kept."""
    out, _, database = _paths(base_dir)
    checks = _need(out / 'sermon_check.json', 'sermon-check')['checks']
    decisions_path = out / 'sermon_decisions.json'
    decisions = read_json(decisions_path) if decisions_path.exists() else {}
    names = data.pastor_names(database, sorted({p for c in checks for p in c['nearest']} | {c['pastor'] for c in checks}))
    for check in checks:
        key = str(check['video_id'])
        if not (check['flagged'] or all_recordings) or key in decisions:
            continue
        proposal, reason = propose(check['title'], names[check['pastor']])
        echo(f"\nVideo {key}: \"{check['title']}\"\n  {check['url']}\n"
             f"  Filed under: {names[check['pastor']]}\n"
             f"  PROPOSED: {proposal.upper()} ({reason})")
        if open_url is not None:
            open_url(check['url'])
        answer = None
        while answer not in ('k', 'd'):
            answer = ask(f"  Is this {names[check['pastor']]} preaching alone? Enter = {proposal}, k = keep, d = drop: ").strip().lower() or proposal[0]
        decisions[key] = 'keep' if answer == 'k' else 'drop'
        write_json(decisions_path, decisions)
    write_json(decisions_path, decisions)
    final = [decisions.get(str(c['video_id']), 'keep') for c in checks]
    return dict(kept=final.count('keep'), dropped=final.count('drop'),
                dropped_videos=sorted(int(k) for k, v in decisions.items() if v == 'drop'))


def _parse_decision(decision: str) -> str:
    if decision in ('keep', 'drop'):
        return decision
    if decision.startswith('file:') and decision[5:].isdigit() and int(decision[5:]) in BENCHMARK_PASTORS:
        return decision
    raise ValueError(f'decision must be keep, drop or file:<benchmark pastor id> ({", ".join(map(str, BENCHMARK_PASTORS))}); got {decision!r}')


def sermon_decide(base_dir: Path, video_ids: list[int], decision: str) -> dict:
    """Record one decision for several benchmark recordings without the interactive review: keep, drop, or
    `file:<pastor id>` to count a recording as the other benchmark's (a sermon filed under the wrong channel).
    A pool recording can only be dropped (for example one the classifier rejected as not a sermon)."""
    out, _, _ = _paths(base_dir)
    decision = _parse_decision(decision)
    checks = {str(c['video_id']): c for c in _need(out / 'sermon_check.json', 'sermon-check')['checks']}
    pool = {str(s['video_id']) for s in _need(out / 'sermons.json', 'sermon-check') if s['pastor'].startswith('p')}
    unknown = [v for v in video_ids if str(v) not in checks and not (decision == 'drop' and str(v) in pool)]
    if unknown:
        raise ValueError(f'not benchmark recordings{" or explainer pool sermons" if decision == "drop" else ""}: {unknown}')
    path = out / 'sermon_decisions.json'
    decisions = read_json(path) if path.exists() else {}
    for video in video_ids:
        decisions[str(video)] = decision
    write_json(path, decisions)
    counts = dict(Counter(decisions.get(key, 'keep') for key in checks))   # benchmark recordings
    return counts | dict(pool_sermons_dropped=sorted(int(k) for k, v in decisions.items() if k in pool and v == 'drop'))


def _active_sermons(out: Path) -> list[dict]:
    """Kept benchmark recordings, with any `file:<pastor id>` decision applied to the recording's benchmark."""
    sermons = _need(out / 'sermons.json', 'sermon-check')
    checks = _need(out / 'sermon_check.json', 'sermon-check')['checks']
    decisions = read_json(out / 'sermon_decisions.json') if (out / 'sermon_decisions.json').exists() else {}
    if any(c['flagged'] and str(c['video_id']) not in decisions for c in checks):
        raise ValueError('Flagged benchmark sermons await your decision: run `pte analysis benchmark-explainer sermon-review`')
    active = []
    for sermon in sermons:
        decision = _parse_decision(decisions.get(str(sermon['video_id']), 'keep'))
        if decision == 'drop':
            continue
        if decision.startswith('file:'):
            sermon = dict(sermon, pastor=data.benchmark_key(int(decision[5:])))
        active.append(sermon)
    return active


# ---- step 3: Jev --------------------------------------------------------------------------------------------------------

def run_score(base_dir: Path, *, check_only: bool, echo=print) -> dict:
    out, evaluation, _ = _paths(base_dir)
    sermons = _active_sermons(out)
    if check_only:
        return score.census(out, evaluation, sermons, seed=False)
    from ..bound_claims.extract import git_state
    return score.run(out, evaluation, sermons, state=git_state, echo=echo)


# ---- steps 4 to 9 -------------------------------------------------------------------------------------------------------

def run_score_added(base_dir: Path, *, ceiling_usd: str, check_only: bool = False, workers: int = 1, echo=print) -> dict:
    """A separately capped Jev round for kept sermons that have no signals yet, or whose signals are stale (their
    blocks changed); stale signals move to `replaced-signals/` first. Unchanged blocks are cache hits."""
    out, evaluation, _ = _paths(base_dir)
    _need(out / 'score.json', 'score')
    active = _active_sermons(out)
    stale = score.stale_video_ids(out, active)
    missing = [s for s in active if s['video_id'] in set(stale) or not (out / 'signals' / f"v{s['video_id']}.json").exists()]
    if not missing:
        raise ValueError('Every kept sermon is already scored; nothing to add')
    if check_only:
        return score.census(out, evaluation, missing, seed=False) | dict(ceiling_usd=ceiling_usd, stale_rescored=stale)
    from decimal import Decimal
    from ..bound_claims.extract import git_state
    if stale and git_state()['dirty']:
        raise ValueError('Uncommitted source changes: commit before the paid step so the run is reproducible')
    replaced = out / 'replaced-signals'
    for video in stale:   # kept, never overwritten: the scores these blocks replace
        target = replaced / f'v{video}.{len(list(replaced.glob(f"v{video}.*.json")))}.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        (out / 'signals' / f'v{video}.json').rename(target)
    return score.run_round(out, evaluation, missing, ceiling_usd=Decimal(ceiling_usd), workers=workers, state=git_state,
                           echo=echo)


# ---- refresh: reclassify legacy sermons (section 18) ----------------------------------------------------------------

def _production_reclassifier(base_dir: Path) -> Callable[[int], object]:
    """The production reclassification (`extraction.reclassify_video`) with the Jev-first classifier and the TypeSafe
    recording verifier, and no local LLM (Brian, 2026-11-26: the legacy LLM is what got the windows wrong). If the Jev
    first pass abstains, production can then only fall back to rules, which `refresh` undoes (`jev_abstained`)."""
    from .. import application, config, extraction
    from ..commands.common import get_database
    database, paths = get_database(base_dir), config.build_paths(base_dir, remember=True)
    llm_config = config.build_llm_config()
    verifier = application.build_recording_verifier_runner(backend='typesafe', model=None, llm_config=llm_config)
    if getattr(verifier, 'first_pass', None) is None:
        raise ValueError('The TypeSafe verifier has no Jev first-pass classifier; refresh would not use Jev')
    return lambda video_id: extraction.reclassify_video(database, paths, video_id, llm_client=None,
                                                        prompt_version=llm_config.prompt_version,
                                                        context_size=llm_config.context_size, recording_verifier=verifier)


def run_refresh(base_dir: Path, *, run: str, profile_ids: list[int], video_ids: list[int], ceiling_usd: str,
                check_only: bool = False, workers: int = 2, reclassify: Callable[[int], object] | None = None,
                echo=print) -> dict:
    from decimal import Decimal
    from . import refresh
    from ..sermon_classifier_typesafe import jev_concurrency
    out, _, database = _paths(base_dir)
    sermons = data.canonical_pool(database, _active_sermons(out))
    state = None
    if not check_only:
        from ..bound_claims.extract import git_state
        state = git_state
        reclassify = reclassify or _production_reclassifier(base_dir)
    with jev_concurrency(workers):
        return refresh.run(out, run, sermons, profile_ids=profile_ids, video_ids=video_ids,
                           ceiling_usd=Decimal(ceiling_usd), check_only=check_only, reclassify=reclassify,
                           measure=_measure, drop=lambda ids: sermon_decide(base_dir, ids, 'drop'), state=state,
                           echo=echo)


def sermon_undrop(base_dir: Path, video_ids: list[int]) -> None:
    """Remove a pool recording's `drop` decision (used by refresh-recheck)."""
    out, _, _ = _paths(base_dir)
    path = out / 'sermon_decisions.json'
    decisions = read_json(path) if path.exists() else {}
    for video in video_ids:
        if decisions.get(str(video)) == 'drop':
            del decisions[str(video)]
    write_json(path, decisions)


def run_refresh_recheck(base_dir: Path, *, run: str, echo=print) -> dict:
    from . import refresh
    out, _, _ = _paths(base_dir)
    return refresh.recheck(out, run, undrop=lambda ids: sermon_undrop(base_dir, ids), echo=echo)


def refresh_report(base_dir: Path, *, run: str, concerns_path: Path) -> Path:
    """Free: church fit before (archived scores) and after (current) for the run's profiles, and its recordings."""
    from ..church_fit import reading
    from . import refresh
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    folder = out / refresh.REFRESH_DIR / run
    rows = _need(folder / 'rows.json', f'refresh --run {run}')
    concerns = read_json(concerns_path)
    after = reading(concerns, sermons, scored, measured, table)
    before_sermons, scored_b, measured_b = refresh.before_inputs(folder, rows, sermons, scored, measured)
    table_b = values.pastor_values(scored_b, measured_b, before_sermons, values.jev_dimensions(scored_b.values()))
    before = reading(concerns, before_sermons, scored_b, measured_b, table_b)
    saved_path = out.parent / 'church-fit' / concerns['version'] / 'fit.json'
    profiles = sorted({r['pastor'] for r in rows.values()})
    comparison = refresh.compare(concerns, before, after, profiles, read_json(saved_path) if saved_path.exists() else None)
    names = data.pastor_names(database, profiles)
    write_json(folder / 'report.json', comparison | dict(run=run, concerns=concerns['version'], names=names))
    titles = {v: d['title'] for v, d in data.video_details(database, [int(k) for k in rows]).items()}
    text = refresh.render(run, rows, comparison, names, titles)
    risk_path = out / refresh.REFRESH_DIR / 'risk.json'
    if risk_path.exists():   # the bound a risk set was chosen with must hold for the profiles it chose
        risk = read_json(risk_path)
        floor_ids = [c['id'] for c in concerns['concerns'] if c['kind'] == 'want' and c.get('floor')]
        chosen = {r['pastor'] for r in risk['at_risk']}
        if 'max_fit_rise' in risk.get('observed', {}):   # risk.json from before rises-only (2026-11-26): skip
            violated = [p for p in refresh.bound_violations(comparison, floor_ids, risk['fit_bound'],
                                                            risk['floor_bound']) if p in chosen]
            text += ('\n## Risk bound\n\n' + (f"VIOLATED by {', '.join(names.get(p, p) for p in violated)}: "
                     'recompute refresh-risk once with the new changes.' if violated else
                     f"Held: no chosen profile rose more than {risk['fit_bound']:.2f} (want fit) or "
                     f"{risk['floor_bound']:.2f} (floor concerns).") + '\n')
    (folder / 'REPORT.md').write_text(text)
    return folder / 'REPORT.md'


# ---- Christian nationalism indicators (section 16) ----------------------------------------------------------------

def run_nationalism_probe(base_dir: Path, *, ceiling_usd: str) -> dict:
    from decimal import Decimal
    from ..bound_claims.extract import git_state
    from . import nationalism
    out, _, _ = _paths(base_dir)
    return nationalism.probe(out, ceiling_usd=Decimal(ceiling_usd), state=git_state)


def run_nationalism_add(base_dir: Path, *, ceiling_usd: str, check_only: bool = False, workers: int = 1, echo=print) -> dict:
    from decimal import Decimal
    from ..bound_claims.extract import git_state
    from . import nationalism
    out, _, _ = _paths(base_dir)
    _need(out / 'score.json', 'score')
    from ..sermon_classifier_typesafe import jev_concurrency
    with jev_concurrency(workers):
        return nationalism.add(out, _active_sermons(out), ceiling_usd=Decimal(ceiling_usd), check_only=check_only,
                               state=git_state, echo=echo)


def nationalism_decide(base_dir: Path, *, decision: str, note: str) -> dict:
    from . import nationalism
    out, _, _ = _paths(base_dir)
    return nationalism.decide(out, decision=decision, note=note)


def _loaded(base_dir: Path):
    out, _, database = _paths(base_dir)
    _need(out / 'score.json', 'score')
    sermons = data.canonical_pool(database, _active_sermons(out))
    unscored = [s['video_id'] for s in sermons if not (out / 'signals' / f"v{s['video_id']}.json").exists()]
    if unscored:
        raise ValueError(f'{len(unscored)} kept sermons are not scored yet ({unscored[:5]}...): run '
                         '`pte analysis benchmark-explainer score-added`, or drop them with sermon-decide')
    stale = score.stale_video_ids(out, sermons)
    if stale:
        raise ValueError(f'{len(stale)} kept sermons have scores from blocks they no longer have (reclassified: '
                         f'{stale[:5]}): run `pte analysis benchmark-explainer refresh --video-id <id>` to archive the '
                         'old scores, then `score-added`')
    scored = {s['video_id']: read_json(out / 'signals' / f"v{s['video_id']}.json") for s in sermons}
    measured = {int(k): v for k, v in read_json(out / 'measured.json').items()}
    dimensions = values.jev_dimensions(scored.values())
    table = values.pastor_values(scored, measured, sermons, dimensions)
    return out, database, sermons, scored, measured, dimensions, table


def explain(base_dir: Path) -> Path:
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    explanations = {b: values.explain(b, sermons, table, scored, measured, dimensions)
                    for b in sorted(p for p in table if p.startswith('b'))}
    details = data.video_details(database, [s['video_id'] for s in sermons])
    names = data.pastor_names(database, sorted(table))
    write_json(out / 'explain.json', dict(explanations=explanations))
    (out / 'EXPLAINER.md').write_text(render.explainer(explanations, names, details))
    return out / 'EXPLAINER.md'


def check_traits(base_dir: Path) -> Path:
    """Free: breadth of each explained dimension across his sermons, plus up to 6 top passages per MORE dimension
    (one per sermon) for the content check. Writes trait_checks.json and TRAIT_CHECKS.md."""
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    explanations = _need(out / 'explain.json', 'explain')['explanations']
    names = data.pastor_names(database, sorted(table))
    by_pastor: dict[str, list[int]] = defaultdict(list)
    for sermon in sermons:
        by_pastor[sermon['pastor']].append(sermon['video_id'])
    result = {}
    for benchmark, explained in explanations.items():
        rows = []
        for row in explained['explained']:
            item = dict(dimension=row['dimension'], z=row['z'], value=row['value'], pool_median=row['pool_median'],
                        **values.breadth(row, by_pastor[benchmark], scored, measured))
            if row['z'] > 0 and row['dimension'] not in free.DIMENSIONS:
                item['passages'] = values.evidence(row['dimension'], by_pastor[benchmark], scored, measured, limit=6)
            rows.append(item)
        result[benchmark] = rows
    details = data.video_details(database, [s['video_id'] for s in sermons if s['pastor'].startswith('b')])
    write_json(out / 'trait_checks.json', dict(breadth_min_share=values.BREADTH_MIN_SHARE,
                                               concentration_max=values.CONCENTRATION_MAX, benchmarks=result))
    (out / 'TRAIT_CHECKS.md').write_text(render.trait_checks(result, names, details))
    return out / 'TRAIT_CHECKS.md'


def review(base_dir: Path, ask: Callable[[str], str] = input, echo=print,
           open_url: Callable[[str], object] | None = None) -> dict:
    """Mark each explained dimension; with `open_url`, each evidence passage opens on YouTube at its start."""
    from ..bound_claims.common import watch_url
    out, _, database = _paths(base_dir)
    explanations = _need(out / 'explain.json', 'explain')['explanations']
    path = out / 'explain_review.json'
    decisions = read_json(path) if path.exists() else {}
    names = data.pastor_names(database, sorted(explanations))
    details = data.video_details(database, sorted({item['video_id'] for result in explanations.values()
                                                   for row in result['explained'] for item in row.get('evidence', [])}))
    for benchmark, result in explanations.items():
        for row in result['explained']:
            key = f"{benchmark}/{row['dimension']}"
            if key in decisions:
                continue
            echo('\n' + render.dimension_card(names[benchmark], row, details))
            if open_url is not None:
                for item in row.get('evidence', []):
                    if 'text' in item and details.get(item['video_id'], {}).get('url'):
                        open_url(watch_url(details[item['video_id']]['url'], item['start_seconds']))
            answer = ''
            while answer not in ('t', 'n', 'c'):
                answer = ask('  True of him? t = true, n = not true, c = can\'t tell: ').strip().lower()
            decisions[key] = {'t': 'true', 'n': 'not_true', 'c': 'cannot_tell'}[answer]
            write_json(path, decisions)
    return dict(Counter(decisions.values()))


def rank(base_dir: Path, ask: Callable[[str], str] = input, echo=print,
         open_url: Callable[[str], object] | None = None) -> dict:
    """Pick dimensions per benchmark, then judge the shortlist; with `open_url`, each shortlist example opens on YouTube."""
    from ..bound_claims.common import watch_url
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    explanations = _need(out / 'explain.json', 'explain')['explanations']
    marks = _need(out / 'explain_review.json', 'review')
    path = out / 'rank_review.json'
    saved = read_json(path) if path.exists() else {}
    by_pastor: dict[str, list[int]] = defaultdict(list)
    for sermon in sermons:
        by_pastor[sermon['pastor']].append(sermon['video_id'])
    names = data.pastor_names(database, sorted(table))
    details = data.video_details(database, [s['video_id'] for s in sermons])
    for benchmark, result in explanations.items():
        if benchmark in saved and saved[benchmark].get('complete'):
            continue
        true_dims = [r['dimension'] for r in result['explained'] if marks.get(f"{benchmark}/{r['dimension']}") == 'true']
        if not true_dims:
            saved[benchmark] = dict(complete=True, chosen=[], shortlist=[], note='no dimension marked true')
            write_json(path, saved)
            continue
        chosen = saved.get(benchmark, {}).get('chosen')
        if not chosen:
            echo(f"\n{names[benchmark]}: dimensions you marked true")
            rows = {r['dimension']: r for r in result['explained']}
            for i, name in enumerate(true_dims, 1):
                echo(f'  {i}. {render.pick_line(rows[name])}')
            while True:
                picked = ask('  Pick 2 to 5 you would want in a pastor (numbers separated by commas): ')
                try:
                    numbers = sorted({int(x) for x in picked.replace(' ', '').split(',') if x})
                except ValueError:
                    continue
                if 2 <= len(numbers) <= 5 and all(1 <= n <= len(true_dims) for n in numbers) or (len(true_dims) == 1 and numbers == [1]):
                    break
            chosen = [true_dims[n - 1] for n in numbers]
            saved[benchmark] = dict(chosen=chosen, judgments={})
            write_json(path, saved)
        shortlist = values.rank(benchmark, chosen, table, by_pastor, scored, measured)[:values.SHORTLIST]
        saved[benchmark]['shortlist'] = [dict(pastor=r['pastor'], distance=r['distance'], values=r['values']) for r in shortlist]
        for row in shortlist:
            if row['pastor'] in saved[benchmark]['judgments']:
                continue
            echo('\n' + render.shortlist_card(names, benchmark, row, table, details))
            if open_url is not None:
                for items in row['evidence'].values():
                    for item in items:
                        if 'text' in item and details.get(item['video_id'], {}).get('url'):
                            open_url(watch_url(details[item['video_id']]['url'], item['start_seconds']))
            answer = ''
            while answer not in ('s', 'n'):
                answer = ask('  Does the evidence support "similar on these dimensions"? s = supported, n = not: ').strip().lower()
            saved[benchmark]['judgments'][row['pastor']] = 'supported' if answer == 's' else 'not_supported'
            write_json(path, saved)
        saved[benchmark]['complete'] = True
        write_json(path, saved)
    return {b: Counter(v.get('judgments', {}).values()) for b, v in saved.items()}


def report(base_dir: Path) -> Path:
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    explanations = _need(out / 'explain.json', 'explain')['explanations']
    marks = _need(out / 'explain_review.json', 'review')
    ranks = _need(out / 'rank_review.json', 'rank')
    stable = sorted({r['dimension'] for e in explanations.values() for r in e['explained']})
    pair = values.pair_distance_percentile('b65', 'b66', stable, table) if stable and {'b65', 'b66'} <= set(table) else None
    result = render.verdicts(explanations, marks, ranks, pair, read_json(out / 'score.json'))
    names = data.pastor_names(database, sorted(table))
    provenance_path = out / 'explain_review_provenance.json'
    provenance = read_json(provenance_path) if provenance_path.exists() else {}
    if provenance:   # marks or judgments delegated to the assistant are never shown as Brian's
        marked = sorted(k for k in provenance if k != 'rank')
        result['delegated'] = dict(explanation_marks=marked, ranking='rank' in provenance)
    write_json(out / 'REPORT.json', result)
    text = render.report(result, names)
    if provenance:
        text += ('\n## Who judged\n\n'
                 f"{len(marked)} explanation mark(s) were made by the assistant at Brian's request, not by Brian: "
                 f"{', '.join(marked) or 'none'}."
                 + (' The ranking picks and shortlist judgments were also made by the assistant.' if 'rank' in provenance else '')
                 + f' Reasons per mark: `{provenance_path.name}`.\n')
    (out / 'REPORT.md').write_text(text)
    return out / 'REPORT.md'


def _replay_locator(database, video_id: int) -> dict:
    """The production Jev-first locator on one recording's saved answers, with a client that refuses every request."""
    import json
    from .. import extraction
    from ..models import TranscriptSourceKind
    from ..recording_verifier_typesafe import TypeSafeProductionRecordingVerifier
    refused: list[str] = []

    class Refusing:
        def __getattr__(self, name):
            def refuse(*args, **kwargs):
                refused.append(name)
                raise RuntimeError(f'replay refused a provider request ({name})')
            return refuse

        def assess_blocks(self, *args, **kwargs):
            refused.append('assess_blocks')
            raise RuntimeError('replay refused a provider request (assess_blocks)')

    video = database.get_video_by_id(video_id)
    path = Path(database.get_latest_extraction_result_for_video(video_id).proposed_json_path)
    payload = json.loads(path.read_text(encoding='utf-8'))
    drafts = extraction._drafts_from_proposed_json(payload)
    try:
        source = TranscriptSourceKind(str(payload.get('transcript_source')))
    except ValueError:
        source = None
    verifier = TypeSafeProductionRecordingVerifier(client=Refusing())
    try:
        result = verifier.classify_sermon(
            drafts, extraction.detect_sermon_window(drafts, transcript_source=source), title=video.title,
            cache_dir=path.parent / 'inference-cache',
            recording_metadata=extraction._recording_metadata_state(database, video),
            normalize_rolling_captions=extraction.should_normalize_rolling_captions(payload))
    except Exception as error:   # a refused block request surfaces here
        return dict(error=f'{type(error).__name__}: {error}', refused=len(refused))
    search = result.search if isinstance(result.search, dict) else {}
    candidate = (search.get('candidates') or [{}])[0]
    return dict(tier=result.confidence_tier, start_seconds=candidate.get('start_seconds'),
                end_seconds=candidate.get('end_seconds'),
                competing_component_ratio=(search.get('discovery') or {}).get('competing_component_ratio'),
                refused=len(refused))


def refresh_replay(base_dir: Path, *, run: str, expect_resolved: list[int], expect_unresolved: list[int],
                   echo=print) -> Path:
    """Free: replay the current Jev-first locator on a refresh run's recordings from saved answers (no requests)."""
    from . import refresh
    from ..commands.common import get_database
    from ..sermon_classifier_typesafe import FINE_COMPONENT_VERSION
    out, _, _ = _paths(base_dir)
    folder = out / refresh.REFRESH_DIR / run
    rows = _need(folder / 'rows.json', f'refresh --run {run}')
    database = get_database(base_dir)
    replayed = {}
    for key, row in sorted(rows.items(), key=lambda kv: int(kv[0])):
        if row['outcome'] in refresh.DROPPED_OUTCOMES or row['outcome'] == 'failed':
            continue
        replayed[int(key)] = _replay_locator(database, int(key))
        echo(f"v{key}: {replayed[int(key)].get('tier') or replayed[int(key)].get('error')}")
    judged = refresh.replay_checks(rows, replayed, expect_resolved=expect_resolved, expect_unresolved=expect_unresolved)
    write_json(folder / 'replay.json', dict(run=run, locator_version=FINE_COMPONENT_VERSION, provider_requests=0,
                                            expect_resolved=expect_resolved, expect_unresolved=expect_unresolved,
                                            replayed={str(k): v for k, v in replayed.items()}, **judged))
    (folder / 'REPLAY.md').write_text(refresh.render_replay(run, rows, replayed, judged, FINE_COMPONENT_VERSION))
    return folder / 'REPLAY.md'


def refresh_risk(base_dir: Path, *, concerns_path: Path, top_n: int = 10, buffer: float | None = None,
                 run: str | None = None) -> Path:
    """Free: from every refresh run's observed rises, the unrefreshed profiles that could still reach the top N."""
    from datetime import date
    from ..church_fit import eligibility, reading
    from . import refresh
    buffer = refresh.RISK_BUFFER if buffer is None else buffer
    out, database, sermons, scored, measured, dimensions, table = _loaded(base_dir)
    concerns = read_json(concerns_path)
    floor_ids = [c['id'] for c in concerns['concerns'] if c['kind'] == 'want' and c.get('floor')]
    folder = out / refresh.REFRESH_DIR
    reports, unresolved_ids = [], set()
    for path in sorted(folder.glob('*/report.json')):
        reports.append(read_json(path))
        unresolved_ids |= {int(k) for k, r in read_json(path.parent / 'rows.json').items()
                           if r['outcome'] == 'jev_unresolved'}
    if not reports:
        raise ValueError('No refresh-report yet: the allowance comes from observed rises')
    seen = refresh.observed_changes(reports, floor_ids)
    fit_bound, floor_bound = buffer * seen['max_fit_rise'], buffer * seen['max_floor_rise']
    legacy: dict[str, int] = {}
    unresolved: dict[str, int] = {}
    for s in sermons:
        if refresh.is_legacy(s['extraction_path']):
            legacy[s['pastor']] = legacy.get(s['pastor'], 0) + 1
            if s['video_id'] in unresolved_ids:
                unresolved[s['pastor']] = unresolved.get(s['pastor'], 0) + 1
    book = eligibility.path_for(out.parent, eligibility.church_slug(concerns['version']))
    pastors = reading(concerns, sermons, scored, measured, table)['pastors']
    excluded = eligibility.ineligible(eligibility.load(book), date.today(), pastors)
    result = refresh.at_risk(pastors, legacy, top_n=top_n,
                             fit_bound=fit_bound, floor_bound=floor_bound, unresolved=unresolved,
                             excluded=excluded)
    names = data.pastor_names(database, [r['pastor'] for r in result['at_risk'] + result['unresolved']])
    estimate = (refresh.RECLASSIFY_USD_PER_SERMON + refresh.RESCORE_USD_PER_SERMON) * result['legacy_sermons']
    write_json(folder / 'risk.json', dict(observed=seen, buffer=buffer, concerns=concerns['version'], names=names,
                                          estimate_usd=str(estimate), **result))
    # benchmark pastors (b…) have no canonical profile: name their local-LLM sermons by video instead
    chosen = [r['pastor'] for r in result['at_risk']]
    ids = ' '.join([f"--profile-id {p[1:]}" for p in chosen if p.startswith('p')]
                   + [f"--video-id {s['video_id']}" for s in sermons
                      if s['pastor'] in chosen and not s['pastor'].startswith('p')
                      and refresh.is_legacy(s['extraction_path']) and s['video_id'] not in unresolved_ids])
    lines = ['# Refresh risk: who could still reach the top', '',
             f"Only a rise can carry a profile into the top {top_n}. Largest rise across {seen['profiles_observed']} "
             f"refreshed profiles: want fit {seen['max_fit_rise']:+.2f}, floor concerns ({', '.join(floor_ids)}) "
             f"{seen['max_floor_rise']:+.2f}; x {buffer:g} = **{fit_bound:.2f}** and **{floor_bound:.2f}**.", '',
             f"Cutoff (want fit of the #{top_n} eligible pastor; {len(excluded)} ineligible for this church, benchmark "
             f"pastors included, are skipped): "
             f"{result['cutoff_want_fit']:+.2f}. A profile with local-LLM sermons is at "
             f"risk if its want fit is within {fit_bound:.2f} of the cutoff and each floor it misses is within "
             f"{floor_bound:.2f} of typical.", '',
             f"**At risk: {len(result['at_risk'])} profiles, {result['legacy_sermons']} local-LLM sermons, about "
             f"${estimate:.2f}.**", '', '| Rank | Profile | Want fit | Below floor | Local-LLM sermons |',
             '| --- | --- | --- | --- | --- |']
    for r in result['at_risk']:
        floors = ', '.join(f'{k} {v:+.2f}' for k, v in r['below_floor'].items()) or 'meets'
        lines.append(f"| {r['rank']} | {names.get(r['pastor'], r['pastor'])} | {r['want_fit']:+.2f} | {floors} | "
                     f"{r['legacy_sermons']} |")
    if result['unresolved']:
        lines += ['', f"**Not settled by refreshing ({len(result['unresolved'])}):** close enough to matter, but their "
                  'remaining local-LLM sermons are ones Jev already abstained on.', '']
        lines += [f"- {names.get(r['pastor'], r['pastor'])} (#{r['rank']}, {r['want_fit']:+.2f}): "
                  f"{r['unresolved_sermons']} unresolved" for r in result['unresolved']]
    if run and result['at_risk']:
        lines += ['', 'Refresh them:', '', '```',
                  f'pte analysis benchmark-explainer refresh --base-dir {base_dir} --run {run} {ids} '
                  f'--ceiling-usd <check-only suggestion> --check-only', '```']
    lines += ['', 'Check after that run: any chosen profile that rose more than these bounds means the bound was '
              'wrong; the report says so and the set is recomputed once, not widened silently.']
    (folder / 'RISK.md').write_text('\n'.join(lines) + '\n')
    return folder / 'RISK.md'
