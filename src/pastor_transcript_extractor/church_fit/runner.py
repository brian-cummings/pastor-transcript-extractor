"""`pte analysis church-fit`: write FIT.md and fit.json under `<base>/evaluation/church-fit/<concerns version>/`."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from ..benchmark_explainer import data, free as explainer_free, render as explainer_render, runner as explainer
from ..bound_claims.common import ensure_outside_repository, read_json, watch_url, write_json
from . import eligibility, reading

TOP = 10


def run(base_dir: Path, concerns_path: Path) -> Path:
    concerns = read_json(concerns_path)
    out, database, sermons, scored, measured, dimensions, table = explainer._loaded(base_dir)
    unknown = sorted({n for c in concerns['concerns'] for n in [*c['for'], *c.get('against', [])]}
                     - set(dimensions) - set(explainer_free.DIMENSIONS))
    if unknown:
        raise ValueError(f'No scored sermon has {unknown}; a concern would silently read as never found. Score them '
                         'first (Christian nationalism: nationalism-probe, nationalism-add, nationalism-decide --accept)')
    result = reading(concerns, sermons, scored, measured, table)
    book_path = eligibility.path_for(out.parent, eligibility.church_slug(concerns['version']))
    left_out = eligibility.ineligible(eligibility.load(book_path), date.today(), result['ranked'])
    target = ensure_outside_repository(out.parent / 'church-fit' / concerns['version'])
    target.mkdir(parents=True, exist_ok=True)
    names = data.pastor_names(database, sorted(result['pastors']))
    details = data.video_details(database, [s['video_id'] for s in sermons])
    write_json(target / 'fit.json', result | dict(concerns=concerns, names=names, ineligible=left_out,
                                                 eligibility_file=str(book_path)))
    (target / 'FIT.md').write_text(_markdown(result, concerns, names, details, left_out))
    return target / 'FIT.md'


def _link(details, item) -> str:
    detail = details.get(item['video_id'], {})
    return watch_url(detail['url'], item['start_seconds']) if detail.get('url') else ''


def _markdown(result, concerns, names, details, left_out=None) -> str:
    left_out = left_out or {}
    wants = [c for c in concerns['concerns'] if c['kind'] == 'want']
    avoids = [c for c in concerns['concerns'] if c['kind'] == 'avoid']
    pastors = result['pastors']
    lines = [f"# Fit reading: {concerns['church']} ({concerns['version']})", '',
             'Scores are robust z against the pool pastors (0 = typical, clipped to +-3). Breadth is the share of a '
             "pastor's sermons on the want side. Avoid concerns list passages for review; nothing is a verdict or label. "
             'Rules are in `church_fit/__init__.py`.', '',
             '## Ranking on the want concerns', '',
             '| Rank | Pastor | Sermons | Want fit | ' + ' | '.join(c['id'] for c in wants) + ' | Avoid review |',
             '| --- | --- | --- | --- | ' + ' | '.join('---' for _ in wants) + ' | --- |']
    eligible = [p for p in result['ranked'] if p not in left_out]
    shown = eligible[:TOP] + [p for p in result['ranked'] if eligibility.is_benchmark(p)]   # benchmarks: references
    for pastor in shown:
        row = pastors[pastor]
        cells = []
        for c in wants:
            w = row['wants'][c['id']]
            cells.append('—' if w['score'] is None else f"{w['score']:+.1f} ({w['breadth']['on_want_side']}/{w['breadth']['sermons']})")
        flagged = [a for a, m in row['avoids'].items() if m['review']]
        floor_note = f" (below floor: {', '.join(row['below_floor'])})" if row.get('below_floor') else ''
        reference = ' (benchmark, reference only)' if eligibility.is_benchmark(pastor) else ''
        lines.append(f"| {row['rank']} | {names[pastor]}{reference}{floor_note} | {row['sermons']} | {row['want_fit']:+.2f} | "
                     + ' | '.join(cells) + f" | {', '.join(flagged) or '—'} |")
    lines += ['', 'Cells: concern score (sermons on the want side / sermons).', '']
    removed = {p: e for p, e in left_out.items() if e.get('rule') != 'benchmark'}
    if removed:
        lines += [f'Rank is the place in the full ranking; {len(removed)} pastors not eligible for this church are '
                  'left out of the list above (benchmark pastors are never candidates and appear only as references):',
                  '']
        for pastor in sorted(removed, key=lambda p: pastors[p]['rank'] if p in pastors else 10**6):
            e = removed[pastor]
            when = 'permanently' if e['kind'] == eligibility.PERMANENT else f"until {e['until']}"
            rank = f"#{pastors[pastor]['rank']}" if pastor in pastors else 'not ranked'
            lines.append(f"- {names.get(pastor, pastor)} ({rank}): {when}. {e['reason']}")
        lines.append('')
    floors = [c['id'] for c in wants if c.get('floor')]
    if floors:
        below = sorted((p for p in result['ranked'] if pastors[p].get('below_floor')), key=lambda p: -pastors[p]['want_fit'])
        lines += [f"## Below the floor ({', '.join(floors)} must be at least typical)", '',
                  f"{len(below)} pastors score below typical on a floor concern. They are ranked after every pastor who "
                  'meets the floor; the highest by want fit:', '']
        lines += [f"- {names[p]} ({pastors[p]['sermons']} sermons): want fit {pastors[p]['want_fit']:+.2f}, below on "
                  f"{', '.join(pastors[p]['below_floor'])}" for p in below[:10]] + ['']
    if concerns.get('interview_only'):
        lines += ['## Left for interviews and references (not measured in sermons)', '']
        lines += [f"- {item}" for item in concerns['interview_only']] + ['']
    lines += [
              '| Concern | Importance | Measures |', '| --- | --- | --- |']
    for c in concerns['concerns']:
        measures = ', '.join(explainer_render.label(m) for m in c['for']) + (
            '; against: ' + ', '.join(explainer_render.label(m) for m in c['against']) if c.get('against') else '')
        importance = c['importance'] + (', floor' if c.get('floor') else '')
        lines.append(f"| {c['id']} {c['name']} | {importance} | {measures or c.get('not_yet_measured', '')} |")
    lines += ['', '## Evidence for the top 5', '']
    for pastor in eligible[:5]:
        lines += [f"### {pastors[pastor]['rank']}. {names[pastor]} (want fit {pastors[pastor]['want_fit']:+.2f})", '']
        for c in wants:
            for item in pastors[pastor]['wants'][c['id']]['evidence'][:1]:
                lines += [f"- **{c['id']} {c['name']}**: \"{item['text'][:300]}\" — "
                          f"*{details.get(item['video_id'], {}).get('title', '')}* {_link(details, item)}"]
        lines.append('')
    for c in avoids:
        lines += [f"## Avoid {c['id']}: {c['name']}", '']
        if not c['for']:
            lines += [f"Not yet measured: {c.get('not_yet_measured', '')}", '']
            continue
        flagged = [p for p in result['ranked'] if pastors[p]['avoids'][c['id']]['review']]
        lines += [f"Does not count: {c.get('does_not_count', '')}.",
                  f"Pastors with matches in at least 2 sermons ({len(flagged)} of {len(result['ranked'])}); read before any conclusion.", '']
        for pastor in flagged:
            m = pastors[pastor]['avoids'][c['id']]
            lines.append(f"- **{names[pastor]}**: {m['blocks']} blocks in {m['sermons']} sermons")
            for item in m['passages'][:2]:
                lines.append(f"  - \"{item['text'][:250]}\" {_link(details, item)}")
        lines.append('')
    return '\n'.join(lines)


def _ranked(base_dir: Path, concerns_path: Path):
    concerns = read_json(concerns_path)
    out, database, sermons, scored, measured, dimensions, table = explainer._loaded(base_dir)
    result = reading(concerns, sermons, scored, measured, table)
    church = eligibility.church_slug(concerns['version'])
    return concerns, out, database, sermons, result, church, eligibility.path_for(out.parent, church)


def eligibility_prompt(base_dir: Path, concerns_path: Path, *, top: int = 15, from_risk: bool = False,
                       pastors: list[str] | None = None, name: str = '') -> Path:
    """Free: the research prompt for the current top N (eligible ones; already-ineligible pastors are skipped).
    `from_risk`: instead, the pastors the latest refresh-risk listed (at risk, or not settled by refreshing), so
    ineligible ones can be dropped before paying to refresh them. `pastors`: exactly these keys (a follow-up), in
    ranked order. `name`: suffix for the prompt file so an earlier prompt is not overwritten."""
    concerns, out, database, sermons, result, church, book_path = _ranked(base_dir, concerns_path)
    left_out = eligibility.ineligible(eligibility.load(book_path), date.today(), result['ranked'])
    if pastors:
        unknown = sorted(set(pastors) - set(result['ranked']))
        if unknown:
            raise ValueError(f'Not in the ranking: {unknown}')
        chosen = [p for p in result['ranked'] if p in set(pastors)]
    elif from_risk:
        from ..benchmark_explainer import EXPERIMENT
        from ..benchmark_explainer.refresh import REFRESH_DIR
        risk_path = book_path.parent.parent / EXPERIMENT / REFRESH_DIR / 'risk.json'
        if not risk_path.exists():
            raise ValueError(f'No refresh-risk yet ({risk_path}): run `pte analysis benchmark-explainer refresh-risk`')
        risk = read_json(risk_path)
        if risk.get('concerns') != concerns['version']:
            raise ValueError(f"refresh-risk was computed for {risk.get('concerns')}, not {concerns['version']}")
        listed = {r['pastor'] for r in risk['at_risk'] + risk['unresolved']}
        chosen = [p for p in result['ranked'] if p in listed and p not in left_out]
    else:
        chosen = [p for p in result['ranked'] if p not in left_out][:top]
    names = data.pastor_names(database, chosen)
    seen = eligibility.churches(database, sermons)
    rows = [dict(pastor=p, name=names[p].split(' (profile')[0], rank=result['pastors'][p]['rank'], churches=seen[p])
            for p in chosen]
    suffix = f'-{name}' if name else ('-risk' if from_risk else '')
    target = book_path.with_name(f'{church}-research-prompt{suffix}.md')
    ensure_outside_repository(target.parent).mkdir(parents=True, exist_ok=True)
    target.write_text(eligibility.research_prompt(rows, church=concerns['church'], today=date.today()))
    return target


def eligibility_list(base_dir: Path, concerns_path: Path) -> dict:
    """Every entry with its status today and the pastor's rank."""
    concerns, out, database, sermons, result, church, book_path = _ranked(base_dir, concerns_path)
    book = eligibility.load(book_path)
    names = data.pastor_names(database, list(book['entries']))
    today = date.today()
    return dict(file=str(book_path), entries={
        p: dict(name=names.get(p, p), rank=result['pastors'].get(p, {}).get('rank'),
                status=eligibility.status(e, today), **e) for p, e in book['entries'].items()})
