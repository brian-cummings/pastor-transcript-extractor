"""Which ranked pastors may be considered for a church (Brian, 2026-11-26).

One file per church search, `<base>/evaluation/eligibility/<church>.json` (church = the concerns version without its
`-vN`, for example `peachtree-hills`). A pastor with no entry is eligible. An entry is either permanent (something
Brian knows removes the pastor from consideration) or lasts until a date: under two years at the current church
makes a pastor ineligible until two years after they started there. The ranking itself is unchanged; the church-fit report
leaves ineligible pastors out of the list it shows and names them separately.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from ..bound_claims.common import ensure_outside_repository, read_json, write_json

MIN_TENURE_YEARS = 2
PERMANENT, UNTIL = 'permanent', 'until'


def church_slug(concerns_version: str) -> str:
    return re.sub(r'-v\d+$', '', concerns_version)


def path_for(evaluation_dir: Path, church: str) -> Path:
    return evaluation_dir / 'eligibility' / f'{church}.json'


def load(path: Path) -> dict:
    return read_json(path) if path.exists() else dict(entries={})


def parse_day(text: str, *, latest: bool = False) -> date:
    """YYYY, YYYY-MM or YYYY-MM-DD. A partial date is its first day, or with `latest` its last day: a start date
    known only to the month or year counts from the end of that period, so nobody becomes eligible early."""
    parts = [int(p) for p in str(text).split('-')]
    if not 1 <= len(parts) <= 3:
        raise ValueError(f'Not a date: {text!r} (use YYYY, YYYY-MM or YYYY-MM-DD)')
    if len(parts) == 3:
        return date(*parts)
    if len(parts) == 1:
        return date(parts[0], 12, 31) if latest else date(parts[0], 1, 1)
    if not latest:
        return date(parts[0], parts[1], 1)
    following = date(parts[0] + parts[1] // 12, parts[1] % 12 + 1, 1)
    return date.fromordinal(following.toordinal() - 1)


def two_years_after(started: date) -> date:
    try:
        return started.replace(year=started.year + MIN_TENURE_YEARS)
    except ValueError:   # 29 February
        return started.replace(year=started.year + MIN_TENURE_YEARS, day=28)


def status(entry: Mapping | None, today: date) -> str:
    """'eligible', 'permanent' or 'until <date>'."""
    if not entry:
        return 'eligible'
    if entry['kind'] == PERMANENT:
        return PERMANENT
    until = parse_day(entry['until'])
    return 'eligible' if until <= today else f"until {entry['until']}"


BENCHMARK_REASON = 'Benchmark pastor: a reference point, never a candidate (Brian, 2026-11-26).'


def is_benchmark(pastor: str) -> bool:
    return pastor.startswith('b')


def ineligible(book: Mapping, today: date, pastors: Iterable[str] = ()) -> dict[str, dict]:
    """Entries ineligible today, plus every benchmark pastor among `pastors` (automatically ineligible; marked
    `rule: benchmark` so reports can show them as references rather than as removed candidates)."""
    out = {p: e for p, e in book['entries'].items() if status(e, today) != 'eligible'}
    out.update({p: dict(kind=PERMANENT, reason=BENCHMARK_REASON, rule='benchmark')
                for p in pastors if is_benchmark(p) and p not in out})
    return out


def mark(path: Path, pastor: str, *, permanent: bool, until: str | None, started: str | None, reason: str,
         current_church: str | None = None, source: str | None = None) -> dict:
    if not re.fullmatch(r'[pb]\d+', pastor):
        raise ValueError(f'Pastor key like p57 (profile) or b65 (benchmark), not {pastor!r}')
    if not reason.strip():
        raise ValueError('Give a reason')
    if permanent == bool(until or started):
        raise ValueError('Either --permanent, or --started / --until for the two-year rule')
    if not permanent and not until:
        until = two_years_after(parse_day(started, latest=True)).isoformat()
    if until:
        parse_day(until)
    book = load(path)
    entry = dict(kind=PERMANENT if permanent else UNTIL, until=until, started=started, reason=reason.strip(),
                 current_church=current_church, source=source,
                 recorded_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    book['entries'][pastor] = {k: v for k, v in entry.items() if v is not None}
    ensure_outside_repository(path.parent).mkdir(parents=True, exist_ok=True)
    write_json(path, book)
    return book['entries'][pastor]


def clear(path: Path, pastor: str) -> bool:
    book = load(path)
    removed = book['entries'].pop(pastor, None) is not None
    if removed:
        write_json(path, book)
    return removed


def churches(database: Path, sermons: list[Mapping]) -> dict[str, Counter]:
    """Per pastor: the church (source organization) and its YouTube channel URL for each pool sermon, counted."""
    connection = sqlite3.connect(f'file:{database}?mode=ro', uri=True)
    try:
        names = {sid: f'{name}, {url}' if name else url for sid, name, url in connection.execute(
            'SELECT s.id, o.display_name, s.url FROM sources AS s '
            'LEFT JOIN organizations AS o ON o.id = s.organization_id')}
    finally:
        connection.close()
    out: dict[str, Counter] = {}
    for s in sermons:
        out.setdefault(s['pastor'], Counter())[names.get(s['source_id'], f"source {s['source_id']}")] += 1
    return out


def research_prompt(rows: list[Mapping], *, church: str, today: date) -> str:
    """rows: pastor, name, rank, churches (Counter) for the pastors to research."""
    lines = [
        f'I am helping a pastoral search for {church} (Seventh-day Adventist, Georgia-Cumberland Conference). For each '
        'pastor below, find where they serve now and since when. Our only data is YouTube sermon recordings from '
        '2025-2026, listed by the church channel they came from; treat that as a starting guess, not a fact (pastors '
        'move, preach as guests, and many serve multi-church districts).',
        '',
        'For each pastor, search conference and church websites, church directories (adventist.org / the Adventist '
        'Yearbook), Facebook and YouTube pages, conference newsletters and news announcements of pastoral '
        'assignments, ordinations or moves. Look specifically for the date the pastor started at the current church '
        'or district.',
        '',
        'Rules:',
        '- Use only what you find; do not guess a start date. If you cannot find one, say "unknown" and give the '
        'earliest evidence that places the pastor there (for example "listed as pastor in a March 2024 bulletin").',
        '- Give the start date as precisely as the source allows: YYYY-MM-DD, YYYY-MM or YYYY.',
        '- If the pastor has left or changed churches recently, say so and give the new position and its start date.',
        '- If you find two people with the same name, say which one matches the church channel and why.',
        '- Cite a URL for every start date and current position.',
        '',
        f'Today is {today.isoformat()}.',
        '',
        '| Key | Pastor | Rank | Church channel(s) in our data: church, YouTube channel (sermons) |',
        '| --- | --- | --- | --- |',
    ]
    for r in rows:
        seen = '; '.join(f"{name} ({n} sermon{'s' if n != 1 else ''})" for name, n in r['churches'].most_common())
        lines.append(f"| {r['pastor']} | {r['name']} | {r['rank']} | {seen} |")
    lines += [
        '',
        'Answer with exactly this table, one row per pastor, keeping the Key column unchanged, then any notes below it:',
        '',
        '| Key | Pastor | Current church or district (city, state) | Role | Started there | Start date precision '
        '| Confidence (high/medium/low) | Sources (URLs) | Notes |',
        '| --- | --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    return '\n'.join(lines) + '\n'
