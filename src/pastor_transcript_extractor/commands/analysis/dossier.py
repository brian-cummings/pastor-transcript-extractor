"""Pastor dossier CLI. Paid (DeepInfra) unless every summary is already cached; --check-only sends nothing."""
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path

import typer

from ..apps import analysis_app
from .benchmark_explainer import ERRORS


@analysis_app.command('dossier')
def dossier(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
            concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                          help="The church's concerns JSON; its fit reading selects and frames the pastors."),
            top: int = typer.Option(5, '--top', min=1, help='Top pastors meeting every floor (ignored with --profile-id).'),
            min_sermons: int = typer.Option(5, '--min-sermons', min=1, help='Minimum sermons for automatic selection.'),
            profile_id: list[int] = typer.Option([], '--profile-id', help='Specific speaker profile(s); repeatable.'),
            compare: Path | None = typer.Option(None, '--compare', exists=True, dir_okay=False,
                                                help='Reference summary Markdown: summarize only its sermons and write COMPARISON.md (one --profile-id).'),
            ceiling_usd: str = typer.Option('6.00', '--ceiling-usd', help='Dollar ceiling for this run, reserved per request.'),
            check_only: bool = typer.Option(False, '--check-only', help='Estimate requests and cost; sends nothing.'),
            workers: int = typer.Option(8, '--workers', min=1, max=200,
                                        help='DeepInfra requests in flight at once (1 to 200; your account allows 200 per model). '
                                             'The ceiling must cover workers x one request\'s worst case. Also settable with PTE_DEEPINFRA_WORKERS.')):
    """A reviewer's dossier per pastor: sermon summaries, preaching profile, computed fit and interview checks."""
    from ...deepinfra_transport import deepinfra_concurrency
    from ...dossier import runner
    try:
        ceiling = Decimal(ceiling_usd)
    except InvalidOperation as error:
        raise typer.BadParameter(f'--ceiling-usd must be a dollar amount: {ceiling_usd!r}') from error
    try:
        with deepinfra_concurrency(workers):
            result = runner.run(base_dir, concerns, top=top, min_sermons=min_sermons, profile_ids=profile_id,
                                compare=compare, ceiling_usd=ceiling, check_only=check_only, echo=typer.echo)
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(json.dumps(result, indent=2, default=str))


@analysis_app.command('dossier-rerender')
def dossier_rerender(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                     concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                                   help="The church's concerns JSON whose latest dossier run to rewrite.")):
    """Free: rewrite the latest dossier run's DOSSIER.md files with the current reader-facing layout (no model calls)."""
    from ...dossier import runner
    try:
        written = runner.rerender(base_dir, concerns, echo=typer.echo)
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error
    for path in written:
        typer.echo(f'Written: {path}')


@analysis_app.command('dossier-export')
def dossier_export(base_dir: Path = typer.Option(..., '--base-dir', help='Application base directory.'),
                   concerns: Path = typer.Option(..., '--concerns', exists=True, dir_okay=False,
                                                 help="The church's concerns JSON whose latest dossier run to export."),
                   output: Path = typer.Option(..., '--output', file_okay=False,
                                               help='Folder to copy the dossiers into (created if missing).')):
    """Free: copy the latest dossier run's DOSSIER.md files to a folder under descriptive names, in rank order."""
    from ...benchmark_explainer import runner as explainer
    from ...bound_claims.common import read_json
    from ...dossier import export
    try:
        written = export.export(explainer._paths(base_dir)[1] / 'dossier', read_json(concerns), output)
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error
    for path in written:
        typer.echo(f'Written: {path}')
