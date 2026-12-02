"""`pte analysis dossier`: write DOSSIER.md and dossier.json per pastor, plus INDEX.md, under
`<base>/evaluation/dossier/<concerns version>/` (a calibration run writes `<base>/evaluation/dossier/calibration-p<id>/`
with COMPARISON.md beside the reference summaries)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import threading
from decimal import Decimal
import json
import re
from pathlib import Path
from typing import Callable, Collection, Mapping, Sequence

from ..benchmark_explainer import data, render as explainer_render, runner as explainer, values
from ..bound_claims.common import ensure_outside_repository, read_json, watch_url, write_json
from ..church_fit import eligibility, reading
from ..deepinfra_transport import deepinfra_workers
from ..pastor_report import assemble
from . import (NOTES_POLICY, PROFILE_POLICY, SUMMARY_POLICY, VERSION, Caller, check_profile, expected_usd,
               notes_messages, profile_messages,
               summary_messages, verify_quotes)
from . import readable
from .sermon_input import build

DEFAULT_TOP, DEFAULT_MIN_SERMONS = 5, 5
MEASURES = ('F:sermon_minutes', 'F:scripture_references_per_1000_words', 'F:scripture_text_engagement',
            'H:exegetical_exposition', 'H:doctrinal_argument', 'H:narrative_illustration', 'H:practical_application')


def trait_names(report: Mapping) -> list[str]:
    """The dimensions the reader-facing sections rank: the preaching measures and his distinctive traits."""
    return list(MEASURES) + [r['dimension'] for r in report['explained']]


def reference_summaries(markdown_path: Path) -> dict[str, dict]:
    """YouTube id -> {'heading', 'text'} from a summary document laid out like Brian's Henry Johnson file."""
    text = markdown_path.read_text(encoding='utf-8')
    found = {}
    for section in re.split(r'\n(?=#{1,2} )', text):   # a section ends at the next heading of either level
        match = re.search(r'watch\?v=([\w-]{11})', section)
        if not match or not section.startswith('## '):
            continue
        heading = section.split('\n', 1)[0][3:].strip()
        body = [line for line in section.split('\n')[1:] if line.strip() and 'youtube.com' not in line]
        found[match.group(1)] = dict(heading=heading, text=' '.join(line.strip() for line in body))
    return found


def select(fit: Mapping, *, top: int, min_sermons: int, profile_keys: Sequence[str] | None,
           excluded: Collection[str] = ()) -> list[str]:
    """Named profiles as given; otherwise the top eligible pastors (`excluded`: ineligible for this church)
    meeting every floor with enough sermons."""
    if profile_keys:
        missing = [p for p in profile_keys if p not in fit['pastors']]
        if missing:
            raise ValueError(f'Not in the church-fit reading (fewer than 3 sermons or unscored): {missing}')
        return list(profile_keys)
    pastors = fit['pastors']
    return [p for p in fit['ranked'] if p.startswith('p') and p not in excluded and pastors[p]['sermons'] >= min_sermons
            and not pastors[p].get('below_floor')][:top]


def _value_text(name: str, value: float | None) -> str:
    if value is None:
        return 'n/a'
    if name.startswith('F:'):
        return f'{value:.1%}' if name == 'F:scripture_text_engagement' else f'{value:.1f}'
    return f'{value:.0%} of preaching blocks'


def measure_rows(pastor: str, table: Mapping, scales: Mapping) -> list[dict]:
    rows = []
    for name in MEASURES:
        value = table.get(pastor, {}).get(name, {}).get('value')
        median = scales.get(name, (None, None))[0]
        rows.append(dict(name=name, label=explainer_render.label(name), value=_value_text(name, value),
                         typical=_value_text(name, median), z=values.z(value, name, scales)))
    return rows


def tables_text(report: Mapping, measures: Sequence[Mapping], fit_row: Mapping | None = None,
                concerns: Mapping | None = None) -> str:
    lines = ['Distinctive and stable traits (against about 100 other preachers):']
    for row in report['explained']:
        direction = 'more' if row['z'] > 0 else 'less'
        breadth = row.get('breadth') or {}
        lines.append(f"- {direction}: {explainer_render.label(row['dimension'])} (z {row['z']:+.1f}; on his side of "
                     f"typical in {breadth.get('on_his_side', '?')}/{breadth.get('sermons', '?')} sermons)")
    lines.append('Preaching measures (his value; typical):')
    lines += [f"- {m['label']}: {m['value']}; typical {m['typical']}" for m in measures]
    if fit_row is not None and concerns is not None:
        lines.append(f"His scores on the church's concerns ({concerns['church']}). 0 is the typical preacher; a positive "
                     'score is above typical, a negative score below:')
        for c in concerns['concerns']:
            if c['kind'] == 'want' and c['id'] in fit_row['wants']:
                w = fit_row['wants'][c['id']]
                if w['score'] is None:
                    lines.append(f"- {c['name']}: not measured")
                    continue
                side = 'about typical' if abs(w['score']) < 0.05 else 'above typical' if w['score'] > 0 else 'below typical'
                lines.append(f"- {c['name']}: {w['score']:+.1f}, {side}; {w['breadth']['on_want_side']} of "
                             f"{w['breadth']['sermons']} sermons above typical"
                             + ("; below this church's required minimum" if c['id'] in (fit_row.get('below_floor') or []) else ''))
    return '\n'.join(lines)


def run(base_dir: Path, concerns_path: Path, *, top: int = DEFAULT_TOP, min_sermons: int = DEFAULT_MIN_SERMONS,
        profile_ids: Sequence[int] = (), compare: Path | None = None, ceiling_usd: Decimal = Decimal('6.00'),
        check_only: bool = False, transport_for: Callable | None = None, echo=print) -> dict:
    from ..bound_claims.ledger import PilotLedger
    from ..deepinfra_transport import DeepInfraTransport
    concerns = read_json(concerns_path)
    out, database, sermons, scored, measured, dimensions, table = explainer._loaded(base_dir)
    fit = reading(concerns, sermons, scored, measured, table)
    keys = [p['pastor'] for p in data.canonical_pool(database, [dict(pastor=data.pool_key(i)) for i in profile_ids])]
    if compare is not None and len(keys) != 1:
        raise ValueError('--compare needs exactly one --profile-id (the pastor the reference document describes)')
    book = eligibility.path_for(out.parent, eligibility.church_slug(concerns['version']))
    excluded = eligibility.ineligible(eligibility.load(book), date.today(), fit['ranked'])
    chosen = select(fit, top=top, min_sermons=min_sermons, profile_keys=keys or None, excluded=excluded)
    reference = reference_summaries(compare) if compare is not None else None
    names = data.pastor_names(database, chosen)
    pool = sorted({s['pastor'] for s in sermons if s['pastor'].startswith('p')})
    scales = values.reference_scales(table, pool)
    root = ensure_outside_repository(out.parent / 'dossier')
    target = root / (f'calibration-{chosen[0]}' if reference is not None else concerns['version'])

    plans = []
    for pastor in chosen:
        videos = sorted(s['video_id'] for s in sermons if s['pastor'] == pastor)
        details = data.video_details(database, videos)
        if reference is not None:
            by_youtube = {(details[v]['url'] or '').split('v=')[-1][:11]: v for v in videos}
            videos = [by_youtube[y] for y in reference if y in by_youtube]
            missing = [y for y in reference if y not in by_youtube]
            if missing:
                echo(f'Reference sermons not in the analyzed pool (left out): {missing}')
        items = []
        for video in videos:
            built = build(read_json(out / 'signals' / f'v{video}.json'))
            sermon = dict(video_id=video, title=details[video]['title'], url=details[video]['url'], pastor_name=names[pastor])
            items.append(dict(sermon=sermon, built=built, messages=summary_messages(sermon, built)))
        plans.append(dict(pastor=pastor, items=items, details=details))

    transport_for = transport_for or (lambda policy: DeepInfraTransport(policy))
    caller = Caller(root / 'cache', ledger=None, transport_for=transport_for)
    pending = [i for p in plans for i in p['items'] if caller.cached('summary', SUMMARY_POLICY, i['messages']) is None]
    estimate = dict(pastors=[names[p['pastor']] for p in plans], sermons=sum(len(p['items']) for p in plans),
                    summary_requests=len(pending), profile_requests=len(plans), notes_requests=len(plans),
                    expected_usd=str(round(sum(expected_usd(SUMMARY_POLICY, i['messages'], 'summary') for i in pending)
                                           + len(plans) * (PROFILE_POLICY.cost(25000, 30000) + NOTES_POLICY.cost(25000, 8000)), 2)),
                    words_sent_share=round(sum(i['built']['stats']['words_sent'] for p in plans for i in p['items'])
                                           / max(1, sum(i['built']['stats']['words'] for p in plans for i in p['items'])), 2),
                    ceiling_usd=str(ceiling_usd), workers=deepinfra_workers(), output=str(target))
    if check_only:
        return estimate

    in_flight = SUMMARY_POLICY.worst_case(max((i['messages'] for p in plans for i in p['items']), key=lambda m: len(str(m)),
                                              default=[])) * deepinfra_workers()
    phase_two = len(plans) * (PROFILE_POLICY.cost(40000, PROFILE_POLICY.output_cap) + NOTES_POLICY.cost(40000, NOTES_POLICY.output_cap))
    if phase_two > ceiling_usd:
        raise ValueError(f'{len(plans)} pastors\' write-ups and notes can hold ${phase_two:.2f} of worst-case reservations at '
                         f'once, more than the ${ceiling_usd} ceiling; raise --ceiling-usd or select fewer pastors')
    if pending and in_flight > ceiling_usd:
        raise ValueError(f'{deepinfra_workers()} workers can hold ${in_flight:.2f} of worst-case reservations at once, '
                         f'more than the ${ceiling_usd} ceiling; lower --workers or raise --ceiling-usd')
    run_dir = target / 'runs' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run_dir.mkdir(parents=True, exist_ok=True)
    caller.ledger = PilotLedger(run_dir / 'ledger.json', ceiling_usd=ceiling_usd,
                                ceiling_attempts=len(pending) + 2 * len(plans) + 2, journal=True)
    written, progress, done = [], threading.Lock(), [0]
    total = sum(len(p['items']) for p in plans)

    def status() -> str:
        entries = caller.ledger.summary_entries()
        spent = sum((Decimal(e['actual_usd']) for e in entries if e['status'] == 'resolved'), Decimal(0))
        open_ = [e for e in entries if e['status'] == 'reserved']
        held = sum((Decimal(e['reserved_usd']) for e in open_), Decimal(0))
        return f"spent ${spent:.2f}" + (f"; ${held:.2f} held for {len(open_)} in flight" if open_ else '')

    def summarize(job):
        plan, item = job
        record = caller.call('summary', SUMMARY_POLICY, item['messages'], f"v{item['sermon']['video_id']}")
        with progress:
            done[0] += 1
            echo(f"sermon {done[0]}/{total} done ({names[plan['pastor']]}); {status()}")
        return record

    def written_up(job):
        """One pastor's write-up, then his internal notes once it has finished, so the provider's prompt cache holds
        their shared prefix (system message and summaries) when the notes call arrives. Pastors run concurrently."""
        plan, summaries, tables = job
        pastor = plan['pastor']
        record = caller.call('profile', PROFILE_POLICY, profile_messages(names[pastor], summaries), pastor)
        notes = caller.call('notes', NOTES_POLICY, notes_messages(names[pastor], summaries, tables), pastor)
        with progress:
            echo(f"write-up and notes done ({names[pastor]}); {status()}")
        return record, notes

    try:
        # Phase 1: every pastor's sermon summaries share one pool (deepinfra_workers requests in flight).
        jobs = [(plan, item) for plan in plans for item in plan['items']]
        with ThreadPoolExecutor(max_workers=deepinfra_workers()) as pool:
            records = list(pool.map(summarize, jobs))     # results stay in job order
        by_job = iter(records)
        prepared = []
        for plan in plans:
            pastor = plan['pastor']
            summaries, dropped_quotes = [], 0
            for item in plan['items']:
                record = next(by_job)
                if record is None:
                    continue
                answer = record['answer']
                kept, dropped = verify_quotes(answer.get('quotes', []), item['built']['excerpts'])
                dropped_quotes += len(dropped)
                summaries.append(dict(item['sermon'], main_point=answer.get('main_point', ''), summary=answer.get('summary', ''),
                                      key_points=answer.get('key_points', []), uncertain=answer.get('uncertain', ''),
                                      quotes=kept, dropped_quotes=dropped, input_stats=item['built']['stats'],
                                      usd=record.get('usd')))
            report = assemble(pastor, sermons, scored, measured, table, dimensions, fit)
            measures = measure_rows(pastor, table, scales)
            prepared.append(dict(plan=plan, summaries=summaries, dropped_quotes=dropped_quotes, report=report, measures=measures,
                                 tables=tables_text(report, measures, fit['pastors'][pastor], concerns)))
        # Phase 2: every pastor's write-up and notes at once (the per-model worker limit still applies).
        ready = [x for x in prepared if x['summaries']]
        with ThreadPoolExecutor(max_workers=max(1, len(ready))) as pool:
            outcomes = dict(zip((x['plan']['pastor'] for x in ready),
                                pool.map(written_up, [(x['plan'], x['summaries'], x['tables']) for x in ready])))
        for x in prepared:
            plan, pastor, summaries = x['plan'], x['plan']['pastor'], x['summaries']
            record, notes = outcomes.get(pastor, (None, None))
            profile = None
            if record is not None:
                profile, warnings = check_profile(record['answer'], len(summaries))
                profile['warnings'], profile['usd'] = warnings, record.get('usd')
                profile['measure_notes'] = [m for m in ((notes or {}).get('answer') or {}).get('measure_notes', [])
                                            if m.get('measure') and m.get('note')]
                profile['notes_usd'] = (notes or {}).get('usd')
                profile['cache'] = dict(write_up_input=record.get('input_tokens'),
                                        write_up_cached=record.get('cached_tokens'),
                                        notes_input=(notes or {}).get('input_tokens'),
                                        notes_cached=(notes or {}).get('cached_tokens'))
            dossier = dict(version=VERSION, pastor=pastor, name=names[pastor], concerns=concerns['version'],
                           fit=fit['pastors'][pastor], ranked_of=len(fit['ranked']), report=x['report'],
                           context=readable.context(pastor, fit, table, trait_names(x['report'])),
                           measures=x['measures'], summaries=summaries, profile=profile,
                           dropped_quotes=x['dropped_quotes'], interview_only=concerns.get('interview_only', []),
                           concerns_list=concerns['concerns'], model=SUMMARY_POLICY.model,
                           failures=[f for f in caller.failures if f['label'] == pastor
                                     or f['label'] in {f"v{i['sermon']['video_id']}" for i in plan['items']}])
            folder = target / f'profile-{pastor[1:]}'
            folder.mkdir(parents=True, exist_ok=True)
            write_json(folder / 'dossier.json', dossier)
            (folder / 'DOSSIER.md').write_text(markdown(dossier, concerns), encoding='utf-8')
            (folder / 'INTERNAL_NOTES.md').write_text(internal_notes(dossier), encoding='utf-8')
            written.append(folder / 'DOSSIER.md')
            if reference is not None:
                (target / 'COMPARISON.md').write_text(comparison(dossier, reference), encoding='utf-8')
    finally:
        caller.ledger.checkpoint()
        caller.ledger.close()
    spent = caller.ledger.committed_usd()
    if reference is None:
        (target / 'INDEX.md').write_text(index(written, plans, names, fit, concerns), encoding='utf-8')
    return estimate | dict(written=[str(p) for p in written], requests=caller.requests, failures=caller.failures,
                           committed_usd=str(spent), ledger=str(run_dir / 'ledger.json'))


def _link(url: str | None, seconds: float | None) -> str:
    return watch_url(url, seconds) if url and seconds is not None else (url or '')


def markdown(d: Mapping, concerns: Mapping) -> str:
    p = d['profile'] or {}
    church = concerns['church']
    lines = [f"# {d['name']} — Sermon Summaries & Preaching Profile", '',
             f"*A review dossier for {church}. {len(d['summaries'])} sermons. Written by {d['model']} from the sermons' "
             'saved analysis; fit numbers, traits and measures are computed, not written.*', '']
    if p.get('overview'):
        lines += ['# Overview', '', p['overview'], '']
    lines += ['# Sermon Summaries', '']
    for n, s in enumerate(d['summaries'], 1):
        lines += [f"## {n}. {s['title']}", '', f"YouTube: {s['url']}  ", f"**Main point:** {s['main_point']}", '', s['summary'], '']
        for q in s['quotes']:
            lines.append(f"> \"{q['text']}\" — [{q['clock']}]({_link(s['url'], q['start_seconds'])})")
        lines.append('')
    if p.get('preaching_style'):
        lines += ['# What His Preaching Is Like', '', p['preaching_style'], '']
    ctx = d['context']
    traits = ctx['traits']
    lines += readable.how_to_read(ctx)
    # One short item per cell so nothing wraps in Google Docs.
    lines += ['| Measure | His | Typical | Place | Compared with the others |', '| --- | --- | --- | --- | --- |']
    for m in d['measures']:
        t = traits.get(m['name'])
        place = readable.bar(t) if t else '—'
        compared = readable.rank_words(t) if t else '—'
        lines.append(f"| {readable.label(m['name'])} | {readable.value_text(m['name'], t['value']) if t else 'n/a'} | "
                     f"{readable.value_text(m['name'], t['median']) if t else 'n/a'} | {place} | {compared} |")
    lines.append('')
    explained = [r for r in d['report']['explained'] if r['dimension'] in traits]
    if explained:
        lines += ['**What stands out in his preaching (computed).** Traits where he differs most from the other '
                  f"{ctx['ranked'] - 1} preachers, and does so in both halves of his sermons, not just one or two:", '']
        for heading, chosen in (('Much more than most', [r for r in explained if r['z'] > 0]),
                                ('Much less than most', [r for r in explained if r['z'] < 0])):
            if not chosen:
                continue
            lines += [f'*{heading}:*', '']
            for r in sorted(chosen, key=lambda r: -abs(traits[r['dimension']]['place'] - 0.5)):
                t = traits[r['dimension']]
                lines.append(f"- {readable.bar(t)} **{readable.label(r['dimension'])}**: "
                             f"{readable.share_words(r['dimension'], t['value'], t['median'])}; {readable.rank_words(t)}")
            lines.append('')
    def cite(item):
        return f" *(Sermons {', '.join(str(n) for n in item['sermons'])}{'; one sermon only' if item['single_sermon'] else ''}.)*"
    if p.get('arcs'):
        lines += ['# Across His Sermons', '']
        for a in p['arcs']:
            lines += [f"## {a['title']}", '', a['text'] + cite(a), '']
    if p.get('positions'):
        lines += ['# Positions He Takes', '', '| Question | His stance | Sermons |', '| --- | --- | --- |']
        lines += [f"| {x['question'].replace('|', '/')} | {x['stance'].replace('|', '/')} | "
                  f"{', '.join(str(n) for n in x['sermons'])}{' (one sermon)' if x['single_sermon'] else ''} |" for x in p['positions']]
        lines.append('')
    if p.get('outlook'):
        lines += ['# Likely Theological Outlook', '']
        for t in p['outlook']:
            cite = ', '.join(str(n) for n in t['sermons'])
            lines += [f"## {t['theme']}", '', t['text'] + f" *(Sermons {cite}{'; one sermon only' if t['single_sermon'] else ''}.)*", '']
    fit = d['fit']
    lines += fit_section(d, concerns)
    lines += ['', '# To Check in Interviews', '']
    lines += [f'- {x}' for x in p.get('interview_checks', [])]
    lines += [f'- Not measurable in sermons: {x}' for x in d['interview_only']] + ['']
    if p.get('bottom_line'):
        lines += ['# Bottom Line', '', p['bottom_line'], '']
    sent = sum(s['input_stats']['words_sent'] for s in d['summaries'])
    total = sum(s['input_stats']['words'] for s in d['summaries'])
    lines += ['# Method and Limits', '',
              f"- {len(d['summaries'])} sermons summarized from their full text ({total:,} words) in saved blocks, each headed by "
              'the topics, salvation themes, appeals, sources and style the analysis found in it.',
              '- Every quotation is checked word for word against the transcript.',
              '- Fit numbers, distinctive traits and preaching measures are computed from the full corpus, not written by the model.',
              '- The Christian nationalism concern (A2) is measured only for sermons added before 2026-11-25.']
    return '\n'.join(lines) + '\n'


def fit_section(d: Mapping, concerns: Mapping) -> list[str]:
    """The church-fit section in plain words: overall place, each want concern's band and bar, required concerns,
    and what was found for each avoid concern. Raw scores stay in INTERNAL_NOTES.md."""
    church, fit, ctx = concerns['church'], d['fit'], d['context']
    wants = [c for c in d['concerns_list'] if c['kind'] == 'want']
    required = [c for c in wants if c.get('floor')]
    weights = concerns.get('importance_weights', {})
    lines = [f'# Fit for {church} (computed)', '', f"*Bars as above: his place among the other {ctx['ranked'] - 1} preachers.*", '']
    overall = ctx['overall']
    # A percentage, not 'N of M': the rank counts benchmarks, ineligible and thin preachers the dossier set skips,
    # so '11 of 101' read oddly beside dossier #5.
    headline = '**Overall fit:** not ranked.'
    if overall.get('others'):
        word, colour, _ = readable.band(overall)
        headline = (f"**Overall fit: {word}** {readable.bar(overall)} "
                    + ('ranked first' if overall['lower'] == overall['others'] else f"ranked above {readable.percent(overall)}%")
                    + f" of the {ctx['ranked']} preachers scored, on the church's wants combined"
                    + (' (high-importance wants count double).' if set(weights.values()) == {1, 2} else '.'))
    lines.append(headline)
    if fit.get('below_floor'):
        names = ', '.join(c['name'] for c in required if c['id'] in fit['below_floor'])
        lines.append(f"\n❌ **Below average on a required concern ({names}),** so he is listed after every preacher "
                     'who meets the requirements, whatever his other scores.')
    # A table like the measures table: one short item per cell (Google Docs cannot break lines inside an imported cell),
    # most important first (the church's own order within a weight), a required concern marked rather than a column.
    lines += ['', '| What the church wants | Weight | Place | Compared with the others | His sermons above typical |',
              '| --- | --- | --- | --- | --- |']
    for c in sorted(wants, key=lambda c: -weights.get(c['importance'], 0)):
        w, spot = fit['wants'][c['id']], ctx['wants'].get(c['id'])
        weight = readable.weight_words(weights[c['importance']]) if c['importance'] in weights else c['importance']
        mark = (' ✱❌' if c['id'] in (fit.get('below_floor') or []) else ' ✱✅') if c.get('floor') else ''
        place, compared = ('—', 'Not measured') if spot is None else (
            readable.bar(spot), f"{readable.band(spot)[0]}: {readable.rank_words(spot)}")
        lines.append(f"| **{c['name']}**{mark} | {weight} | {place} | {compared} | "
                     f"{w['breadth']['on_want_side']} of {w['breadth']['sermons']} |")
    lines.append('')
    if required:
        lines += [f"✱ *Required:* the church asked that a candidate be at least average (the middle preacher) on "
                      f"this; ✅ met, ❌ below average. {round(100 * ctx['below_floor'] / ctx['ranked'])}% of preachers scored fall short on at least one required "
                      'concern; they are listed after everyone who meets them, not removed.']
    avoids = [c for c in concerns['concerns'] if c['kind'] == 'avoid' and c['id'] in fit['avoids']]
    if avoids:
        lines += ['', '**What the church wants to avoid:**', '']
    for c in avoids:
        m, sermons = fit['avoids'][c['id']], fit['sermons']
        if not m['blocks']:
            found = f'none found in his {sermons} sermons.'
        else:
            found = (f"{m['blocks']} passage{'s' if m['blocks'] != 1 else ''} in {m['sermons']} of his {sermons} sermons. "
                     + ('⚠️ Flagged for review (found in 2 or more sermons).' if m['review']
                        else 'Not flagged: we flag only when it appears in 2 or more sermons.'))
        lines.append(f"- **{c['name']}:** {found}")
    return lines


def internal_notes(d: Mapping) -> str:
    """For us, not the reviewer: where the measures and the sermons differ, check warnings, failures and costs."""
    p = d['profile'] or {}
    lines = [f"# Internal notes: {d['name']} (not part of the dossier)", '',
             f"Dossier {VERSION}; concerns {d['concerns']}; model {d['model']}.", '']
    if p.get('measure_notes'):
        lines += ['## Where the measures and the sermons differ (written by the model)', '']
        lines += [f"- {m['measure']}: {m['note']}" for m in p['measure_notes']] + ['']
    fit = d['fit']
    lines += ['## Raw church-fit scores (robust z against the pool; 0 is the typical preacher)', '',
              f"- Want fit {fit['want_fit']:+.2f}; below floor: {', '.join(fit.get('below_floor') or []) or 'none'}."]
    lines += [f"- {cid}: {w['score']:+.2f}" if w['score'] is not None else f'- {cid}: not measured'
              for cid, w in fit['wants'].items()]
    lines += [f"- Trait {r['dimension']}: z {r['z']:+.1f}" for r in d['report']['explained']] + ['']
    lines += ['## Checks', '', f"- Quotes dropped because they did not match the transcript: {d['dropped_quotes']}."]
    lines += [f'- {w}' for w in p.get('warnings', [])]
    lines += [f"- Failed request: {f['label']} ({f['error'][:200]})" for f in d['failures']]
    spent = ([s.get('usd') for s in d['summaries'] if s.get('usd')] + ([p['usd']] if p.get('usd') else [])
             + ([p['notes_usd']] if p.get('notes_usd') else []))
    cache = p.get('cache') or {}
    if cache.get('notes_input'):
        lines += ['', f"- Provider prompt cache: notes call {cache.get('notes_cached') or 0:,} of {cache['notes_input']:,} "
                      f"input tokens from cache; write-up {cache.get('write_up_cached') or 0:,} of "
                      f"{cache.get('write_up_input') or 0:,}" + (' (no hit reported)' if not cache.get('notes_cached') else '') + '.']
    lines += ['', f"Cost of the requests behind this dossier: ${sum(Decimal(x) for x in spent):.2f} "
              '(cached answers count at their original cost).']
    return '\n'.join(lines) + '\n'


def comparison(d: Mapping, reference: Mapping[str, Mapping]) -> str:
    lines = [f"# Calibration: {d['name']} — dossier vs reference summaries", '',
             'Acceptance (fixed before the run): at least 15 of 17 sermons state the same main point as the reference, '
             'or the difference is justified by a transcript passage; no profile claim without a cited sermon.', '',
             '| # | Sermon | Reference | Dossier main point | Same main point? |', '| --- | --- | --- | --- | --- |']
    by_youtube = {(s['url'] or '').split('v=')[-1][:11]: s for s in d['summaries']}
    for n, (youtube, ref) in enumerate(reference.items(), 1):
        s = by_youtube.get(youtube)
        ours = s['main_point'] if s else '(not summarized)'
        lines.append(f"| {n} | {ref['heading'].replace('|', '/')} | {ref['text'][:400].replace('|', '/')} | {ours.replace('|', '/')} | |")
    return '\n'.join(lines) + '\n'


def index(written: Sequence[Path], plans, names, fit, concerns) -> str:
    lines = [f"# Dossiers for {concerns['church']} ({concerns['version']})", '',
             '| Rank | Pastor | Sermons | Want fit | Dossier |', '| --- | --- | --- | --- | --- |']
    for plan, path in zip(plans, written):
        row = fit['pastors'][plan['pastor']]
        lines.append(f"| {row['rank']} | {names[plan['pastor']]} | {row['sermons']} | {row['want_fit']:+.2f} | "
                     f"[DOSSIER.md]({path.parent.name}/DOSSIER.md) |")
    return '\n'.join(lines) + '\n'


def rerender(base_dir: Path, concerns_path: Path, *, echo=print) -> list[Path]:
    """Free: rewrite DOSSIER.md and INTERNAL_NOTES.md for the latest run's dossiers (the INDEX.md set) from their saved
    dossier.json, adding the rank context the reader-facing sections need. Sends nothing. A dossier whose saved fit no
    longer matches today's fit reading is skipped (its numbers would mix two readings); rerun `pte analysis dossier`."""
    from .export import LINK
    concerns = read_json(concerns_path)
    out, _database, sermons, scored, measured, _dimensions, table = explainer._loaded(base_dir)
    fit = reading(concerns, sermons, scored, measured, table)
    folder = out.parent / 'dossier' / concerns['version']
    index_path = folder / 'INDEX.md'
    if not index_path.exists():
        raise ValueError(f"No dossier run for {concerns['version']} yet ({index_path}): run `pte analysis dossier` first")
    written = []
    for profile in LINK.findall(index_path.read_text(encoding='utf-8')):
        d = read_json(folder / profile / 'dossier.json')
        d['name'] = data.display_pastor_name(d['name'])
        row = fit['pastors'].get(d['pastor'])
        if row is None or row.get('rank') != d['fit'].get('rank') or abs(row['want_fit'] - d['fit']['want_fit']) > 1e-9:
            echo(f"Skipped {d['name']}: the saved fit differs from today's reading; rerun `pte analysis dossier`.")
            continue
        d['context'] = readable.context(d['pastor'], fit, table, trait_names(d['report']))
        write_json(folder / profile / 'dossier.json', d)
        (folder / profile / 'DOSSIER.md').write_text(markdown(d, concerns), encoding='utf-8')
        (folder / profile / 'INTERNAL_NOTES.md').write_text(internal_notes(d), encoding='utf-8')
        written.append(folder / profile / 'DOSSIER.md')
    return written
