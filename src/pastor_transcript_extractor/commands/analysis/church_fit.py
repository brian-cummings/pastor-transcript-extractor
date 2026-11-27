"""Church fit reading CLI (concerns framework). Free: reads saved Jev answers; no provider calls."""
from pathlib import Path

import typer

from ..apps import analysis_app
from .benchmark_explainer import ERRORS


@analysis_app.command('church-fit')
def church_fit(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
               concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                             help="A church's approved concerns JSON (want and avoid concerns with their measures).")):
    """Rank pastors on a church's want concerns and list avoid-concern passages for review (free; writes FIT.md)."""
    from ...church_fit import runner
    try:
        typer.echo(f'Written: {runner.run(base_dir, concerns)}')
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error


eligibility_app = typer.Typer(help="Track which ranked pastors may be considered for a church (free; one JSON per church under <base>/evaluation/eligibility/).")
analysis_app.add_typer(eligibility_app, name='eligibility')
CHURCH = typer.Option('peachtree-hills', '--church', help='Church search: the concerns version without -vN, for example peachtree-hills.')


def _book(base_dir: Path, church: str) -> Path:
    from ...church_fit import eligibility
    return eligibility.path_for(base_dir / 'evaluation', church)


def _run(function, *args, **kwargs):
    import json
    try:
        value = function(*args, **kwargs)
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f'Written: {value}' if isinstance(value, Path) else json.dumps(value, indent=2, ensure_ascii=False))


@eligibility_app.command('prompt')
def eligibility_prompt(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                       concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                                     help="The church's concerns JSON (its ranking picks who to research)."),
                       top: int = typer.Option(15, '--top', help='Research the top N eligible pastors.'),
                       from_risk: bool = typer.Option(False, '--from-risk', help='Research the pastors the latest `benchmark-explainer refresh-risk` listed instead of the top N (check eligibility before paying to refresh them).'),
                       pastor: list[str] = typer.Option([], '--pastor', help='Research exactly these pastor keys (a follow-up), for example p57; repeatable.'),
                       name: str = typer.Option('', '--name', help='Suffix for the prompt file, for example followup-1, so an earlier prompt is kept.')):
    """Write a research prompt (current church and start date) for the top N eligible pastors, or the refresh-risk list."""
    from ...church_fit import runner
    _run(runner.eligibility_prompt, base_dir, concerns, top=top, from_risk=from_risk, pastors=pastor, name=name)


@eligibility_app.command('mark')
def eligibility_mark(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                     pastor: str = typer.Option(..., '--pastor', help='Pastor key, for example p57.'),
                     reason: str = typer.Option(..., '--reason', help='Why, in a sentence.'),
                     permanent: bool = typer.Option(False, '--permanent', help='Never eligible for this church.'),
                     started: str = typer.Option('', '--started', help='Start at the current church (YYYY, YYYY-MM or YYYY-MM-DD); ineligible until two years after (a partial date counts from its end).'),
                     until: str = typer.Option('', '--until', help='Ineligible until this date instead of started + 2 years.'),
                     current_church: str = typer.Option('', '--current-church', help='Where the pastor serves now.'),
                     source: str = typer.Option('', '--source', help='URL or note for the evidence.'),
                     church: str = CHURCH):
    """Mark a pastor ineligible for a church, permanently or until a date (replaces an existing entry)."""
    from ...church_fit import eligibility
    _run(eligibility.mark, _book(base_dir, church), pastor, permanent=permanent, until=until or None,
         started=started or None, reason=reason, current_church=current_church or None, source=source or None)


@eligibility_app.command('clear')
def eligibility_clear(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                      pastor: str = typer.Option(..., '--pastor', help='Pastor key, for example p57.'),
                      church: str = CHURCH):
    """Remove a pastor's entry (eligible again)."""
    from ...church_fit import eligibility
    _run(lambda: dict(removed=eligibility.clear(_book(base_dir, church), pastor)))


@eligibility_app.command('list')
def eligibility_list(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                     concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                                   help="The church's concerns JSON (for ranks and the file).")):
    """Every entry with its status today and the pastor's rank."""
    from ...church_fit import runner
    _run(runner.eligibility_list, base_dir, concerns)
