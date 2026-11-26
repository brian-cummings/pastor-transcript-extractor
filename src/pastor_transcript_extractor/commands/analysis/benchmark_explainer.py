"""Benchmark explainer CLI (docs/BENCHMARK_EXPLAINER.md). Only `score`, `score-added`, `refresh`, `nationalism-probe` and `nationalism-add` call a provider (Jev)."""
from pathlib import Path
import json

from httpx import HTTPError
import typer

from ..apps import analysis_app

app = typer.Typer(help='Explain what is distinctive and stable about a benchmark pastor, and rank other pastors on the dimensions you pick.')
analysis_app.add_typer(app, name='benchmark-explainer')
ERRORS = (ValueError, OSError, KeyError, TypeError, RuntimeError, HTTPError)
BASE = typer.Option(..., '--base-dir', help='Application base directory.')


def _call(function, *args, **kwargs) -> None:
    try:
        value = function(*args, **kwargs)
    except ERRORS as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f'Written: {value}' if isinstance(value, Path) else json.dumps(value, indent=2, ensure_ascii=False, default=str))


@app.command('census')
def census(base_dir: Path = BASE):
    """Count the comparison pastors and the benchmarks' sermons; reads only."""
    from ...benchmark_explainer import runner
    _call(runner.census, base_dir)


@app.command('sermon-check')
def sermon_check(base_dir: Path = BASE):
    """Step 1 and 2 (free, local): flag benchmark sermons that may not be him, and measure the free dimensions of every sermon."""
    from ...benchmark_explainer import runner
    _call(runner.sermon_check, base_dir, echo=typer.echo)


@app.command('sermon-review')
def sermon_review(base_dir: Path = BASE,
                  all_recordings: bool = typer.Option(False, '--all', help='Review every benchmark recording, not only flagged ones, each with a proposal from its title.'),
                  open_browser: bool = typer.Option(True, '--open/--no-open', help='Open each recording on YouTube as it comes up.')):
    """Keep or drop each flagged benchmark sermon, or every one with --all (resumable; Enter accepts the proposal)."""
    from ...benchmark_explainer import runner
    import webbrowser
    _call(runner.sermon_review, base_dir, echo=typer.echo, all_recordings=all_recordings,
          open_url=(lambda url: webbrowser.open(url, new=2, autoraise=True)) if open_browser else None)


@app.command('sermon-decide')
def sermon_decide(base_dir: Path = BASE,
                  video: list[int] = typer.Option(..., '--video', help='Benchmark recording, or a pool sermon to drop (video id); repeatable.'),
                  decision: str = typer.Option(..., '--decision', help='keep, drop, or file:<benchmark pastor id> to count it as that benchmark.')):
    """Record one keep/drop/file decision for the given benchmark recordings, without the interactive review. Pool sermons can only be dropped."""
    from ...benchmark_explainer import runner
    _call(runner.sermon_decide, base_dir, video, decision)


@app.command('score')
def score(base_dir: Path = BASE,
          check_only: bool = typer.Option(False, '--check-only', help='Count saved answers and worst-case requests; sends nothing and copies nothing.')):
    """Step 3 (Jev, paid; $15 ceiling): every pack on the blocks of every kept sermon, reusing saved answers."""
    from ...benchmark_explainer import runner
    _call(runner.run_score, base_dir, check_only=check_only, echo=typer.echo)


@app.command('add-sermons')
def add_sermons(base_dir: Path = BASE):
    """Free: add benchmark recordings extracted since sermon-check (e.g. after `pte source add <watch URL> --target-pastor <slug>` and `pte run --source-id <id>`), measure them and run the sermon check."""
    from ...benchmark_explainer import runner
    _call(runner.add_sermons, base_dir, echo=typer.echo)


@app.command('add-pool')
def add_pool(base_dir: Path = BASE,
             include_unnamed: bool = typer.Option(False, '--include-unnamed', help='Also add newly analyzed profiles that have no name yet.')):
    """Free: after `pte analysis backfill`, add new pool sermons (new sermons of pool pastors and newly analyzed named profiles), measure them and estimate the Jev cost of scoring them."""
    from ...benchmark_explainer import runner
    _call(runner.add_pool, base_dir, include_unnamed=include_unnamed, echo=typer.echo)


@app.command('score-added')
def score_added(base_dir: Path = BASE,
                ceiling_usd: str = typer.Option('2.00', '--ceiling-usd', help='Dollar ceiling for this round, enforced per request (its own ledger).'),
                check_only: bool = typer.Option(False, '--check-only', help='Count worst-case requests for the unscored sermons; sends nothing.'),
                workers: int = typer.Option(2, '--workers', help='Jev requests in flight at once (1 to 8). Your org limit is 100k input tokens/s; one stream uses about 75k, so 2 is the useful maximum. Also settable for any pte command with PTE_JEV_WORKERS.')):
    """Jev, paid: score kept sermons that have no signals yet or stale ones (blocks changed), in a separately capped round (one resume allowed)."""
    from ...benchmark_explainer import runner
    _call(runner.run_score_added, base_dir, ceiling_usd=ceiling_usd, check_only=check_only, workers=workers, echo=typer.echo)


@app.command('refresh')
def refresh(base_dir: Path = BASE,
            run: str = typer.Option(..., '--run', help='Name of this frozen run (a folder under refresh/), for example pilot-1.'),
            profile_ids: list[int] = typer.Option([], '--profile-id', help='Canonical profile whose local-LLM sermons to reclassify; repeatable.'),
            video_ids: list[int] = typer.Option([], '--video-id', help='One explainer sermon to reclassify if it is local-LLM; repeatable.'),
            ceiling_usd: str = typer.Option(..., '--ceiling-usd', help='Dollar ceiling for the reclassification, enforced per Jev request (its own ledger).'),
            check_only: bool = typer.Option(False, '--check-only', help='Write the plan (sermons, estimate, suggested ceiling); sends nothing.'),
            workers: int = typer.Option(2, '--workers', help='Jev requests in flight at once (1 to 8); 2 is the useful maximum for your org limit.')):
    """Jev, paid: reclassify chosen local-LLM sermons, archive what they replace, drop rejected recordings and clear stale scores for score-added (spec section 18)."""
    from ...benchmark_explainer import runner
    _call(runner.run_refresh, base_dir, run=run, profile_ids=profile_ids, video_ids=video_ids, ceiling_usd=ceiling_usd,
          check_only=check_only, workers=workers, echo=typer.echo)


@app.command('refresh-recheck')
def refresh_recheck(base_dir: Path = BASE,
                    run: str = typer.Option(..., '--run', help='The refresh run whose saved outcomes to re-check.')):
    """Free: re-apply the no-window rule to a run's saved outcomes; recordings Jev called a sermon return to the pool with their old scores."""
    from ...benchmark_explainer import runner
    _call(runner.run_refresh_recheck, base_dir, run=run, echo=typer.echo)


@app.command('refresh-report')
def refresh_report(base_dir: Path = BASE,
                   run: str = typer.Option(..., '--run', help='The refresh run to report on.'),
                   concerns: Path = typer.Option(..., '--concerns', help='Church concerns JSON, for example <base>/evaluation/church-concerns/peachtree-hills-v4.json.')):
    """Free: after refresh and score-added, church fit before and after for the run's profiles, its recordings' windows, and the fixed move rule."""
    from ...benchmark_explainer import runner
    _call(runner.refresh_report, base_dir, run=run, concerns_path=concerns)


@app.command('refresh-replay')
def refresh_replay(base_dir: Path = BASE,
                   run: str = typer.Option(..., '--run', help='The refresh run whose recordings to replay.'),
                   expect_resolved: list[int] = typer.Option([], '--expect-resolved', help='Video id that must now get a medium or high window; repeatable.'),
                   expect_unresolved: list[int] = typer.Option([], '--expect-unresolved', help='Video id that must stay low (no window); repeatable.')):
    """Free: replay the current Jev-first locator on a run's recordings from saved answers (every request refused); writes REPLAY.md with PASS/FAIL."""
    from ...benchmark_explainer import runner
    _call(runner.refresh_replay, base_dir, run=run, expect_resolved=expect_resolved, expect_unresolved=expect_unresolved,
          echo=typer.echo)


@app.command('refresh-risk')
def refresh_risk(base_dir: Path = BASE,
                 concerns: Path = typer.Option(..., '--concerns', help='Church concerns JSON, for example <base>/evaluation/church-concerns/peachtree-hills-v4.json.'),
                 top_n: int = typer.Option(10, '--top-n', help='The ranking depth to protect.'),
                 buffer: float = typer.Option(2.0, '--buffer', help='Bound = buffer x the largest change any refreshed profile has shown.'),
                 run: str = typer.Option('', '--run', help='Optional name for the next run, to print its refresh command.')):
    """Free: from refreshed profiles' observed changes, the unrefreshed profiles that could still reach the top N; writes refresh/RISK.md."""
    from ...benchmark_explainer import runner
    _call(runner.refresh_risk, base_dir, concerns_path=concerns, top_n=top_n, buffer=buffer, run=run or None)


@app.command('nationalism-probe')
def nationalism_probe(base_dir: Path = BASE,
                      ceiling_usd: str = typer.Option('0.05', '--ceiling-usd', help='Dollar ceiling for the sample-passage check (its own ledger).')):
    """Jev, paid (cents): ask the four Christian nationalism questions on the authored sample passages; writes PROBES.md and pass/fail."""
    from ...benchmark_explainer import runner
    _call(runner.run_nationalism_probe, base_dir, ceiling_usd=ceiling_usd)


@app.command('nationalism-add')
def nationalism_add(base_dir: Path = BASE,
                    ceiling_usd: str = typer.Option('0.50', '--ceiling-usd', help='Dollar ceiling for this round, enforced per request (its own ledger).'),
                    check_only: bool = typer.Option(False, '--check-only', help='Count routed blocks and worst-case requests; sends nothing.'),
                    workers: int = typer.Option(2, '--workers', help='Jev requests in flight at once (1 to 8). Your org limit is 100k input tokens/s; one stream uses about 75k, so 2 is the useful maximum. Also settable for any pte command with PTE_JEV_WORKERS.')):
    """Jev, paid: after a passed probe, ask the Christian nationalism questions on every scored sermon's public-life blocks; writes REVIEW.md (one resume allowed)."""
    from ...benchmark_explainer import runner
    _call(runner.run_nationalism_add, base_dir, ceiling_usd=ceiling_usd, check_only=check_only, workers=workers, echo=typer.echo)


@app.command('nationalism-decide')
def nationalism_decide(base_dir: Path = BASE,
                       accept: bool = typer.Option(..., '--accept/--reject', help='Accept merges the answers into the signals and adds the questions to later rounds; reject changes no reader.'),
                       note: str = typer.Option('', '--note', help='Why, in a sentence.')):
    """Free: record your decision after reading the Christian nationalism REVIEW.md."""
    from ...benchmark_explainer import runner
    _call(runner.nationalism_decide, base_dir, decision='accept' if accept else 'reject', note=note)


@app.command('explain')
def explain(base_dir: Path = BASE):
    """Steps 4 to 6 (free): pastor values, distinctive and stable dimensions with evidence; writes EXPLAINER.md."""
    from ...benchmark_explainer import runner
    _call(runner.explain, base_dir)


@app.command('check-traits')
def check_traits(base_dir: Path = BASE):
    """Free: breadth of each explained trait across his sermons, with passages for the content check (TRAIT_CHECKS.md)."""
    from ...benchmark_explainer import runner
    _call(runner.check_traits, base_dir)


@app.command('review')
def review(base_dir: Path = BASE,
           open_browser: bool = typer.Option(True, '--open/--no-open', help='Open each evidence passage on YouTube at its start.')):
    """Step 7: mark each explained dimension true, not true or can't tell (resumable)."""
    import webbrowser
    from ...benchmark_explainer import runner
    _call(runner.review, base_dir, echo=typer.echo,
          open_url=(lambda url: webbrowser.open(url, new=2, autoraise=True)) if open_browser else None)


@app.command('rank')
def rank(base_dir: Path = BASE,
         open_browser: bool = typer.Option(True, '--open/--no-open', help="Open each shortlisted pastor's examples on YouTube.")):
    """Steps 8 and 9: pick dimensions you'd want, then judge the top 5 pastors' evidence (resumable)."""
    import webbrowser
    from ...benchmark_explainer import runner
    _call(runner.rank, base_dir, echo=typer.echo,
          open_url=(lambda url: webbrowser.open(url, new=2, autoraise=True)) if open_browser else None)


@app.command('report')
def report(base_dir: Path = BASE):
    """Write REPORT.md and REPORT.json with the verdicts against the pre-stated pass marks."""
    from ...benchmark_explainer import runner
    _call(runner.report, base_dir)
