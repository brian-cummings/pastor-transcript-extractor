from __future__ import annotations

import json
from pathlib import Path
import shlex
from typing import Mapping

import typer
from rich.console import Console
from rich.table import Table

from pastor_transcript_extractor.analysis_readiness import (
    ReadinessReport,
    build_readiness_report,
    refresh_profile_analyses,
    run_deterministic_backfill,
)
from pastor_transcript_extractor.commands.analysis.common import (
    _analysis_videos,
    get_database,
)
from pastor_transcript_extractor.commands.apps import analysis_app
from pastor_transcript_extractor.evaluation_storage import review_artifact_option
from pastor_transcript_extractor.config import build_paths
from pastor_transcript_extractor.inference_defaults import DEFAULT_TYPESAFE_MODEL
from pastor_transcript_extractor.population_analysis import (
    POPULATION_ANALYZER_VERSION,
    PopulationPolicy,
    build_population_snapshot,
    load_population_snapshot_report,
)
from pastor_transcript_extractor.profile_analysis import (
    PROFILE_ANALYZER_VERSION,
)
from pastor_transcript_extractor.sermon_analysis import (
    ANALYZER_VERSION as SERMON_ANALYZER_VERSION,
    analyze_sermon,
)
from pastor_transcript_extractor.sermon_salvation_routing import (
    DEFAULT_SALVATION_ROUTING_REVIEW_OUTPUT,
    build_salvation_routing_review_packet,
    write_salvation_routing_review,
)
from pastor_transcript_extractor.sermon_salvation_relationship_review import (
    DEFAULT_SALVATION_OBEDIENCE_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_FINAL_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_RELATIONSHIP_REVIEW_OUTPUT,
    DEFAULT_SALVATION_SEMANTIC_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_V5_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_V5_THRESHOLD_REVIEW_OUTPUT,
    DEFAULT_SALVATION_V6_REPENTANCE_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_V7_REPENTANCE_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_V8_CONVERSION_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_FINAL_BOUNDARY_CALIBRATION_OUTPUT,
    DEFAULT_SALVATION_CONDITION_BOUNDARY_REVIEW_OUTPUT,
    DEFAULT_SALVATION_CONSEQUENCE_BOUNDARY_REVIEW_OUTPUT,
    build_salvation_consequence_boundary_review,
    build_salvation_condition_boundary_review,
    build_salvation_v5_threshold_review,
    evaluate_obedience_consequence_calibration,
    evaluate_salvation_final_calibration,
    evaluate_salvation_relationship_review,
    evaluate_salvation_semantic_calibration,
    evaluate_salvation_v5_calibration,
    evaluate_salvation_v6_repentance_calibration,
    evaluate_salvation_v7_repentance_calibration,
    evaluate_salvation_v8_conversion_calibration,
    evaluate_salvation_final_boundary_calibration,
    load_salvation_v5_calibration,
    load_salvation_v6_repentance_calibration,
    load_salvation_final_boundary_calibration,
    write_obedience_consequence_calibration,
    write_salvation_final_calibration,
    write_salvation_relationship_review,
    write_salvation_semantic_calibration,
    write_salvation_v5_calibration,
    write_salvation_v5_threshold_review,
    write_salvation_v6_repentance_calibration,
    write_salvation_v7_repentance_calibration,
    write_salvation_v8_conversion_calibration,
    write_salvation_final_boundary_calibration,
    write_salvation_condition_boundary_review,
    write_salvation_consequence_boundary_review,
)
from pastor_transcript_extractor.sermon_salvation_observation_threshold import (
    DEFAULT_SALVATION_OBSERVATION_THRESHOLD,
    DEFAULT_SALVATION_OBSERVATION_BOUNDARIES_REVIEW_OUTPUT,
    DEFAULT_SALVATION_OBSERVATION_THRESHOLD_REVIEW_OUTPUT,
    DEFAULT_SALVATION_RELATIONSHIP_REVIEW_INPUTS,
    build_salvation_observation_boundaries_review,
    build_salvation_observation_threshold_review,
    write_salvation_observation_boundaries_review,
    write_salvation_observation_threshold_review,
)
from pastor_transcript_extractor.sermon_salvation_observation_review import (
    DEFAULT_SALVATION_BOUNDARY_RECALIBRATION_OUTPUT,
    DEFAULT_SALVATION_COLLECTION_RECALIBRATION_OUTPUT,
    DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
    DEFAULT_SALVATION_CONVERSION_RECALIBRATION_OUTPUT,
    DEFAULT_SALVATION_FINAL_COLLECTION_CHECK_OUTPUT,
    evaluate_salvation_boundary_recalibration,
    evaluate_salvation_collection_recalibration,
    evaluate_salvation_collected_observations_review,
    evaluate_salvation_conversion_recalibration,
    evaluate_salvation_final_collection_check,
    load_salvation_collected_observations_review,
    write_salvation_boundary_recalibration,
    write_salvation_collection_recalibration,
    write_salvation_collected_observations_review,
    write_salvation_conversion_recalibration,
    write_salvation_final_collection_check,
)
from pastor_transcript_extractor.sermon_salvation_profile_analysis import (
    APPROVED_SALVATION_COLLECTION_REVIEW_FINGERPRINT,
    DEFAULT_SALVATION_PROFILE_REPEATABILITY_OUTPUT,
    evaluate_salvation_profile_repeatability,
    write_salvation_profile_repeatability,
)
from pastor_transcript_extractor.sermon_salvation_repeatability_expansion import (
    DEFAULT_SALVATION_ANALYTICAL_BACKFILL_PLAN_OUTPUT,
    DEFAULT_SALVATION_CANDIDATE_DISCOVERY_AUDIT_OUTPUT,
    DEFAULT_SALVATION_REPEATABILITY_EXPANSION_OUTPUT,
    build_salvation_analytical_backfill_plan,
    evaluate_salvation_candidate_discovery_audit,
    evaluate_salvation_repeatability_expansion_plan,
    load_salvation_candidate_discovery_audit,
    load_salvation_repeatability_expansion_plan,
    write_salvation_analytical_backfill_plan,
    write_salvation_candidate_discovery_audit,
    write_salvation_repeatability_expansion_plan,
)
from pastor_transcript_extractor.sermon_salvation_exact_cohort import (
    DEFAULT_OUTPUT as DEFAULT_SALVATION_EXACT_COHORT_OUTPUT,
    DEFAULT_EVIDENCE_CACHE as DEFAULT_SALVATION_EXACT_COHORT_EVIDENCE_CACHE,
    DEFAULT_INTEGRITY_REVIEW as DEFAULT_SALVATION_EXACT_COHORT_INTEGRITY_REVIEW,
    build_exact_cohort_proposal,
    collect_exact_cohort_evidence,
    write_exact_cohort_proposal,
)
from pastor_transcript_extractor.sermon_salvation_convergence import (
    DEFAULT_OUTPUT as DEFAULT_SALVATION_CONVERGENCE_OUTPUT,
    DEFAULT_MEASUREMENT_CACHE as DEFAULT_SALVATION_MEASUREMENT_CACHE,
    build_convergence,
    collect_cohort_measurements,
    write_convergence,
)
from pastor_transcript_extractor.sermon_salvation_uncertainty import (
    DEFAULT_OUTPUT as DEFAULT_SALVATION_UNCERTAINTY_OUTPUT,
    build_uncertainty,
    write_uncertainty,
)
from pastor_transcript_extractor.sermon_salvation_rollout_inventory import (
    DEFAULT_DECISION as DEFAULT_SALVATION_ROLLOUT_DECISION,
    DEFAULT_OUTPUT as DEFAULT_SALVATION_ROLLOUT_INVENTORY_OUTPUT,
    evaluate_rollout_inventory,
    reusable_inventory,
    write_rollout_inventory,
)
from pastor_transcript_extractor.storage import Database
from pastor_transcript_extractor.sermon_topic_evaluation import (
    DEFAULT_TOPIC_BEHAVIOR_FIXTURE,
    default_topic_behavior_output_path,
    evaluate_topic_behavior_fixture,
    load_topic_behavior_fixture,
    write_topic_behavior_report,
)
from pastor_transcript_extractor.sermon_topic_review import (
    DEFAULT_PROSPECTIVE_REVIEW_CASES,
    KNOWN_TOPIC_REVIEW_CASES,
    KNOWN_REVIEW_POLICY_VERSION,
    PROSPECTIVE_TOPIC_REVIEW_DEFAULT_FILENAME,
    PROSPECTIVE_REVIEW_POLICY_VERSION,
    TOPIC_REVIEW_DEFAULT_FILENAME,
    WHOLE_SERMON_REVIEW_POLICY_VERSION,
    WHOLE_SERMON_TOPIC_REVIEW_DEFAULT_FILENAME,
    build_topic_review_packet,
    build_topic_review_transcript_provenance,
    derive_prospective_topic_review_cases,
    derive_whole_sermon_topic_review_case,
    write_topic_review_packet,
)
from pastor_transcript_extractor.sermon_topic_review_adjudication import (
    create_topic_review_adjudication_draft,
    finalize_topic_review_adjudication,
)
from pastor_transcript_extractor.sermon_topic_projection import (
    assess_topic_profile_projection,
)
from pastor_transcript_extractor.sermon_topic_profile_analysis import (
    TOPIC_PROFILE_ANALYZER_KEY,
    TOPIC_PROFILE_ANALYZER_VERSION,
    build_profile_topic_analysis,
)
from pastor_transcript_extractor.sermon_topic_stage4 import (
    DEFAULT_TOPIC_STAGE4_COHORT,
    assess_topic_stage4_readiness,
    evaluate_topic_stage4,
    load_topic_stage4_cohort,
    write_topic_stage4_report,
)
from pastor_transcript_extractor.recording_verifier_typesafe import (
    TypeSafeSdkAdapter,
)


console = Console()


class _LazyTopicBehaviorClient:
    """Avoid requiring credentials when every fixture answer is already cached."""

    def __init__(self, *, model: str, timeout_seconds: float) -> None:
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._client = None

    def assess_blocks(self, *args, **kwargs):
        if self._client is None:
            self._client = TypeSafeSdkAdapter(
                model=self.model,
                timeout_seconds=self.timeout_seconds,
            )
        return self._client.assess_blocks(*args, **kwargs)


def _print_topic_profile(database, run) -> None:
    values = {
        item.metric_key: json.loads(item.value_json)
        for item in database.list_speaker_profile_analysis_measurements(run.id)
    }
    coverage = Table(
        title=f"TypeSafe Topic Profile — Speaker Profile #{run.profile_id}"
    )
    coverage.add_column("Coverage")
    coverage.add_column("Value", justify="right")
    coverage.add_row(
        "Sermons analyzed",
        f"{values.get('sermons_analyzed', 0)} / {values.get('sermons_attached', 0)}",
    )
    coverage.add_row("Sermons blocked", str(values.get("sermons_blocked", 0)))
    coverage.add_row("Status", str(values.get("analytical_status", "unknown")))
    console.print(coverage)

    topics = Table(title="Equal-sermon Topic Measurements")
    topics.add_column("Topic")
    topics.add_column("Developed emphasis", justify="right")
    topics.add_column("Expected prominence*", justify="right")
    topic_profiles = values.get("topic_profiles", {})
    if isinstance(topic_profiles, dict):
        ordered = sorted(
            topic_profiles.items(),
            key=lambda item: float(
                item[1].get("developed_emphasis_probability", 0.0)
                if isinstance(item[1], dict)
                else 0.0
            ),
            reverse=True,
        )
        for topic, metrics in ordered:
            if not isinstance(metrics, dict):
                continue
            topics.add_row(
                str(topic),
                f"{float(metrics.get('developed_emphasis_probability', 0.0)):.3f}",
                (
                    f"{float(metrics.get('normalized_expected_prominence_sensitivity', 0.0)):.3f}"
                ),
            )
    console.print(topics)
    console.print(
        "* Expected prominence includes incidental level-1 probability and is a "
        "secondary sensitivity measure. Developed emphasis is primary."
    )
    console.print(
        "Exploratory only: Stage 4 cross-sermon repeatability is pending, so this "
        "profile must not be used for pastor comparisons."
    )
    console.print(
        f"Provenance: profile_analysis=#{run.id}; version={run.analyzer_version}; "
        f"membership={run.membership_fingerprint}; input={run.input_fingerprint}"
    )


def _topic_review_command(*, video_id: object, base_dir: Path) -> str:
    return shlex.join(
        [
            "pte",
            "analysis",
            "topic-review",
            "--video-id",
            str(video_id),
            "--whole-sermon",
            "--base-dir",
            str(base_dir),
        ]
    )


def _print_topic_stage4_readiness(
    report: Mapping[str, object],
    *,
    base_dir: Path | None = None,
) -> None:
    table = Table(title="TypeSafe Topic Stage 4 Readiness")
    table.add_column("Pastor")
    table.add_column("Profiles")
    table.add_column("Eligible", justify="right")
    table.add_column("Series", justify="right")
    table.add_column("Periods", justify="right")
    table.add_column("State")
    for pastor in report["pastors"]:
        sermons = pastor["sermons"]
        eligible = sum(bool(item["eligible"]) for item in sermons)
        blockers = pastor["blockers"]
        table.add_row(
            str(pastor.get("display_name") or pastor.get("slug") or "unknown"),
            ",".join(str(value) for value in pastor["effective_profile_ids"])
            or "—",
            f"{eligible}/{len(sermons)}",
            str(len(pastor["series_keys"])),
            str(len(pastor["period_keys"])),
            "ready" if not blockers else ", ".join(str(item) for item in blockers),
        )
    console.print(table)
    console.print(
        f"Overall: {'ready' if report['ready'] else 'blocked'}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…"
    )
    actions = report.get("review_actions")
    if not isinstance(actions, list) or not actions:
        return

    resolved_base_dir = build_paths(base_dir).root
    pair_count = 0
    console.print("\nBounded next actions (no relation or boundary is pre-approved):")
    for index, action in enumerate(actions, start=1):
        if not isinstance(action, Mapping):
            continue
        action_type = action.get("action_type")
        pastor = action.get("pastor")
        pastor_name = (
            pastor.get("display_name")
            if isinstance(pastor, Mapping)
            else "unknown pastor"
        )
        if action_type == "review_speaker_pair":
            video_a = action.get("video_a")
            video_b = action.get("video_b")
            if not isinstance(video_a, Mapping) or not isinstance(video_b, Mapping):
                continue
            pair_count += 1
            command = shlex.join(
                [
                    "pte",
                    "identity",
                    "review-speaker-pair",
                    str(video_a["youtube_video_id"]),
                    str(video_b["youtube_video_id"]),
                    "--base-dir",
                    str(resolved_base_dir),
                ]
            )
            console.print(
                f"{index}. Identity review for {pastor_name}:\n   {command}",
                markup=False,
            )
        elif action_type == "prepare_topic_evidence":
            model = str(report.get("model") or DEFAULT_TYPESAFE_MODEL)
            reclassify = shlex.join(
                [
                    "pte",
                    "reclassify",
                    "--video-id",
                    str(action["video_id"]),
                    "--force",
                    "--jobs",
                    "1",
                    "--recording-verifier-backend",
                    "typesafe",
                    "--recording-verifier-model",
                    model,
                    "--base-dir",
                    str(resolved_base_dir),
                ]
            )
            review = _topic_review_command(
                video_id=action["video_id"], base_dir=resolved_base_dir
            )
            console.print(
                f"{index}. Cached topic evidence for {pastor_name}:\n"
                f"   {reclassify}\n"
                "   If the refreshed disposition is accepted_sermon:\n"
                f"   {review}\n"
                "   If it is review_required, do not create a provisional "
                "packet; rerun readiness for the boundary-first handoff.\n"
                "   Packet creation does not count as review; return an "
                "eligible packet for a fingerprinted decision.",
                markup=False,
            )
        elif action_type == "review_topic_evidence":
            review = _topic_review_command(
                video_id=action["video_id"], base_dir=resolved_base_dir
            )
            packet_path = action.get("packet_path")
            draft = (
                shlex.join(
                    [
                        "pte",
                        "analysis",
                        "topic-review-draft",
                        str(packet_path),
                    ]
                )
                if isinstance(packet_path, str) and packet_path.strip()
                else None
            )
            draft_step = (
                f"\n   Create or reuse its protected review draft:\n   {draft}"
                if draft is not None
                else ""
            )
            console.print(
                f"{index}. Whole-sermon topic review for {pastor_name}:\n"
                "   Cached TypeSafe observations are current; do not "
                "reclassify this sermon.\n"
                "   Reuse or prepare its fingerprint-bound packet:\n"
                f"   {review}{draft_step}\n"
                "   Inspect the draft Markdown and finalize only after the "
                "required whole-sermon checks.",
                markup=False,
            )
        elif action_type == "review_sermon_boundary":
            model = str(report.get("model") or DEFAULT_TYPESAFE_MODEL)
            command = shlex.join(
                [
                    "pte",
                    "review-ground-truth",
                    str(action["youtube_video_id"]),
                    "--base-dir",
                    str(resolved_base_dir),
                ]
            )
            apply_command = shlex.join(
                [
                    "pte",
                    "apply-fixture-correction",
                    str(action["youtube_video_id"]),
                    "--recording-verifier-backend",
                    "typesafe",
                    "--recording-verifier-model",
                    model,
                    "--base-dir",
                    str(resolved_base_dir),
                ]
            )
            pending_topic_reasons = action.get("pending_topic_reason_codes")
            topic_follow_up = ""
            if isinstance(pending_topic_reasons, list) and pending_topic_reasons:
                review_command = _topic_review_command(
                    video_id=action["video_id"], base_dir=resolved_base_dir
                )
                topic_follow_up = (
                    "\n   After the correction succeeds, prepare the final "
                    "fingerprint-bound topic packet:\n"
                    f"   {review_command}\n"
                    "   Packet creation does not count as review; return the "
                    "packet for a fingerprinted decision."
                )
            console.print(
                f"{index}. Sermon-boundary review for {pastor_name}:\n"
                f"   {command}\n"
                "   If that review approves one continuous sermon window:\n"
                f"   {apply_command}{topic_follow_up}",
                markup=False,
            )
        elif action_type == "supply_period_metadata":
            sermons = action.get("sermons")
            identifiers = ", ".join(
                f"#{item['video_id']} ({item['youtube_video_id']})"
                for item in sermons
                if isinstance(item, Mapping)
            ) if isinstance(sermons, list) else ""
            console.print(
                f"{index}. Trusted period metadata for {pastor_name}: "
                f"{identifiers or '—'}. Do not infer missing dates from order "
                "or identity.",
                markup=False,
            )
    if pair_count:
        sync_command = shlex.join(
            [
                "pte",
                "identity",
                "sync-reviewed-speaker-evidence",
                "--base-dir",
                str(resolved_base_dir),
            ]
        )
        console.print(
            "\nAfter adjudicating the pair packets, synchronize their reviewed "
            f"evidence once:\n   {sync_command}",
            markup=False,
        )
    recheck_command = shlex.join(
        [
            "pte",
            "analysis",
            "topic-stability-readiness",
            "--base-dir",
            str(resolved_base_dir),
        ]
    )
    console.print(
        f"\nThen recheck the immutable readiness inputs:\n   {recheck_command}",
        markup=False,
    )


def _print_analysis_readiness(report: ReadinessReport) -> None:
    table = Table(title="Deterministic Scripture Analysis Readiness")
    for heading in (
        "Profile", "State", "Effective", "Eligible", "Current", "Missing",
        "Stale", "Blocked", "Aggregate", "Depth",
    ):
        table.add_column(heading, justify="right" if heading not in {"Profile", "State", "Aggregate", "Depth"} else "left")
    for item in report.profiles:
        depth = (
            "decision (8+)" if item.eligible_sermons >= 8
            else "approaching (5+)" if item.approaching_decision_depth
            else "exploratory (3+)" if item.exploratory_eligible
            else "sparse"
        )
        table.add_row(
            f"#{item.profile_id} {item.display_label or ''}".rstrip(),
            item.lifecycle_state,
            str(item.effective_sermons),
            str(item.eligible_sermons),
            str(item.current_sermons),
            str(item.missing_sermons),
            str(item.stale_sermons),
            str(item.blocked_sermons),
            item.aggregate_state,
            depth,
        )
    console.print(table)
    aggregate_counts = {
        state: sum(item.aggregate_state == state for item in report.profiles)
        for state in ("current", "stale", "missing")
    }
    console.print(
        f"Coverage: eligible={report.eligible_sermons}, current={report.current_sermons}, "
        f"missing={report.missing_sermons}, stale={report.stale_sermons}, "
        f"blocked={report.blocked_sermons}, current={report.coverage_percent:.1f}%"
    )
    console.print(
        "Profile depth: "
        + ", ".join(
            f">={minimum}: {report.depth_count(minimum)}"
            for minimum in (3, 5, 8, 10)
        )
    )
    console.print(
        "Aggregates: "
        + ", ".join(f"{state}={count}" for state, count in aggregate_counts.items())
    )
    gate_profiles = [item for item in report.profiles if item.eligible_sermons >= 3]
    aggregate_gate = all(
        item.aggregate_state == "current" or item.blocked_sermons > 0
        for item in gate_profiles
    )
    console.print(
        "Readiness gate: "
        f"coverage>=90%={'yes' if report.coverage_percent >= 90 else 'no'}, "
        f">=3-sermon aggregates current-or-blocked={'yes' if aggregate_gate else 'no'}."
    )


@analysis_app.command("status", help="Report deterministic analysis readiness by profile.")
def analysis_status(
    all_profiles: bool = typer.Option(
        False, "--all-profiles", help="Include all active and provisional profiles."
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
    analyzer_version: str = typer.Option(
        SERMON_ANALYZER_VERSION, "--analyzer-version", help="Required sermon analyzer version."
    ),
    profile_analyzer_version: str = typer.Option(
        PROFILE_ANALYZER_VERSION,
        "--profile-analyzer-version",
        help="Required profile analyzer version.",
    ),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    if not all_profiles:
        raise typer.BadParameter("Pass --all-profiles to confirm corpus-wide scope.")
    report = build_readiness_report(
        get_database(base_dir),
        analyzer_version=analyzer_version,
        profile_analyzer_version=profile_analyzer_version,
    )
    if as_json:
        console.print_json(data=report.to_dict())
    else:
        _print_analysis_readiness(report)


@analysis_app.command(
    "backfill", help="Run a resumable deterministic sermon-analysis backfill."
)
def analysis_backfill(
    all_attached: bool = typer.Option(
        False, "--all-attached", help="Analyze eligible sermons attached to active/provisional profiles."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the exact plan without writes."),
    minimum_sermons: int = typer.Option(
        3, "--minimum-sermons", min=1, help="Minimum profile depth for aggregate refresh."
    ),
    analyzer_version: str = typer.Option(
        SERMON_ANALYZER_VERSION, "--analyzer-version", help="Sermon analyzer version to run."
    ),
    profile_analyzer_version: str = typer.Option(
        PROFILE_ANALYZER_VERSION,
        "--profile-analyzer-version",
        help="Profile analyzer version to build.",
    ),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    if not all_attached:
        raise typer.BadParameter("Pass --all-attached to confirm corpus-wide scope.")
    database = get_database(base_dir)
    report = build_readiness_report(
        database,
        analyzer_version=analyzer_version,
        profile_analyzer_version=profile_analyzer_version,
    )
    pending = [item for item in report.sermons if item.state != "current"]
    affected = sorted({profile_id for item in pending for profile_id in item.profile_ids})
    refresh_needed = [
        item.profile_id for item in report.profiles
        if item.eligible_sermons >= minimum_sermons
        and item.aggregate_state != "current"
    ]
    refresh_ready = [
        item.profile_id for item in report.profiles
        if item.profile_id in refresh_needed
        and item.current_sermons == item.eligible_sermons - item.no_sermon_window_sermons
    ]
    console.print(
        f"Plan: eligible={report.eligible_sermons}, current={report.current_sermons}, "
        f"missing={report.missing_sermons}, stale={report.stale_sermons}; "
        f"sermons_to_run={len(pending)}, affected_profiles={len(affected)}, "
        f"profiles_needing_refresh={len(refresh_needed)}, "
        f"profiles_already_ready_to_refresh={len(refresh_ready)}."
    )
    if dry_run:
        console.print(
            "Affected profiles: "
            + (", ".join(f"#{profile_id}" for profile_id in affected) or "none")
        )
        for item in pending:
            profiles = ",".join(f"#{profile_id}" for profile_id in item.profile_ids)
            suffix = f"; blocked: {item.blocking_reason}" if item.blocking_reason else ""
            console.print(
                f"Would analyze {item.youtube_video_id} (video #{item.video_id}, "
                f"{item.state}, profiles {profiles}){suffix}",
                markup=False,
            )
        if refresh_needed:
            console.print(
                "Would refresh after required sermon runs succeed: "
                + ", ".join(f"#{profile_id}" for profile_id in refresh_needed)
            )
        console.print("Dry run: no analysis or profile rows were written.")
        return
    result = run_deterministic_backfill(
        database,
        minimum_sermons=minimum_sermons,
        analyzer_version=analyzer_version,
        profile_analyzer_version=profile_analyzer_version,
    )
    for video_id, error in result.failed_sermons:
        console.print(f"Failed video #{video_id}: {error}", markup=False)
    for profile_id, error in result.failed_profiles:
        console.print(f"Failed profile #{profile_id}: {error}", markup=False)
    console.print(
        f"Backfill complete: sermon_created={result.created_sermon_runs}, "
        f"sermon_reused={result.reused_sermon_runs}, "
        f"sermon_skipped_current={result.before.current_sermons}, "
        f"sermon_failed={len(result.failed_sermons)}, "
        f"profile_created={result.created_profile_runs}, "
        f"profile_reused={result.reused_profile_runs}, "
        f"profile_failed={len(result.failed_profiles)}."
    )
    _print_analysis_readiness(result.after)


@analysis_app.command(
    "refresh-profiles", help="Refresh stale deterministic profile aggregates only."
)
def analysis_refresh_profiles(
    minimum_sermons: int = typer.Option(
        3, "--minimum-sermons", min=1, help="Minimum eligible sermons per profile."
    ),
    analyzer_version: str = typer.Option(
        SERMON_ANALYZER_VERSION, "--analyzer-version", help="Required sermon analyzer version."
    ),
    profile_analyzer_version: str = typer.Option(
        PROFILE_ANALYZER_VERSION,
        "--profile-analyzer-version",
        help="Profile analyzer version to build.",
    ),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    database = get_database(base_dir)
    created, reused, failures = refresh_profile_analyses(
        database,
        minimum_sermons=minimum_sermons,
        analyzer_version=analyzer_version,
        profile_analyzer_version=profile_analyzer_version,
    )
    for profile_id, error in failures:
        console.print(f"Failed profile #{profile_id}: {error}", markup=False)
    console.print(
        f"Profile refresh complete: created={created}, reused={reused}, "
        f"failed={len(failures)}."
    )
    _print_analysis_readiness(
        build_readiness_report(
            database,
            analyzer_version=analyzer_version,
            profile_analyzer_version=profile_analyzer_version,
        )
    )


def _print_population_analysis(snapshot: object, report: dict[str, object]) -> None:
    population = report["population"]
    console.print(
        f"Population snapshot #{snapshot.id}: profiles={population['profile_count']}, "
        f"sermons={population['sermon_count']}, "
        f"fingerprint={snapshot.input_fingerprint[:12]}…"
    )
    depth = population["depth_counts"]
    console.print(
        "Depth: "
        + ", ".join(f">={minimum}: {depth[str(minimum)]}" for minimum in (3, 5, 8, 10))
    )
    table = Table(title="Scripture Feature Diagnostics")
    table.add_column("Feature")
    table.add_column("N", justify="right")
    table.add_column("Missing", justify="right")
    table.add_column("Zero", justify="right")
    table.add_column("Deletion sensitivity")
    table.add_column("Size r", justify="right")
    table.add_column("Strong corr.", justify="right")
    table.add_column("Outliers", justify="right")
    table.add_column("Advisory recommendation")
    console.print("LOO measures aggregate deletion sensitivity, not pastor reliability. Depth cohorts are not learning curves.")
    diagnostics = report["feature_diagnostics"]
    for name in report["feature_names"]:
        item = diagnostics[name]
        distribution = item["distribution"]
        correlation = item["corpus_size_pearson"]
        table.add_row(
            name,
            str(distribution["observed_count"]),
            str(distribution["missing_count"]),
            str(distribution["zero_count"]),
            str(item["leave_one_out"].get("deletion_sensitivity",
                "historical stability label: " + str(item["leave_one_out"].get("stability")))),
            f"{correlation:.2f}" if correlation is not None else "—",
            str(len(item["highly_correlated_with"])),
            str(len(item["outliers"])),
            str(item["recommendation"]),
        )
    console.print(table)
    parity_failures = sum(
        (profile["recomputation_parity_max_absolute_delta"] or 0) > 0.000001
        for profile in report["profiles"]
    )
    console.print(
        f"Strong-correlation pairs: {len(report.get('strong_correlations', []))}; "
        f"high-correlation pairs: {len(report['high_correlations'])}; "
        f"profile recomputation parity failures: {parity_failures}."
    )
    metadata = report.get("metadata_coverage", {})
    if metadata:
        console.print(
            f"Metadata diagnostics: dated_sermons={metadata['dated_sermons']}/"
            f"{metadata['total_sermons']}, "
            f"date_split_profiles={metadata['profiles_eligible_for_date_split']}, "
            f"multi_source_profiles={metadata['multi_source_profiles']}."
        )
    console.print(
        "Recommendations are advisory; reviewed schema roles are recorded, but no "
        "similarity weights, rankings, or clusters were created."
    )


@analysis_app.command(
    "population-build",
    help="Freeze current profile runs and build deterministic population diagnostics.",
)
def analysis_population_build(
    minimum_sermons: int = typer.Option(
        3, "--minimum-sermons", min=2, help="Minimum current sermons per profile."
    ),
    bootstrap_samples: int = typer.Option(
        200, "--bootstrap-samples", min=20, help="Deterministic resamples per profile."
    ),
    analyzer_version: str = typer.Option(
        POPULATION_ANALYZER_VERSION,
        "--analyzer-version",
        help="Population diagnostic implementation version.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit the complete report as JSON."),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    try:
        outcome = build_population_snapshot(
            get_database(base_dir),
            policy=PopulationPolicy(
                minimum_sermons=minimum_sermons,
                bootstrap_samples=bootstrap_samples,
            ),
            analyzer_version=analyzer_version,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    if as_json:
        console.print_json(
            data={
                "snapshot": {
                    "id": outcome.snapshot.id,
                    "created": outcome.created,
                    "created_at": outcome.snapshot.created_at.isoformat(),
                    "input_fingerprint": outcome.snapshot.input_fingerprint,
                },
                "report": outcome.report,
            }
        )
        return
    console.print("Created." if outcome.created else "Reused unchanged snapshot.")
    _print_population_analysis(outcome.snapshot, outcome.report)


@analysis_app.command(
    "population-show", help="Inspect a persisted population diagnostic snapshot."
)
def analysis_population_show(
    snapshot_id: int | None = typer.Option(None, "--snapshot-id", help="Default: latest."),
    as_json: bool = typer.Option(False, "--json", help="Emit the complete report as JSON."),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    try:
        snapshot, report = load_population_snapshot_report(
            get_database(base_dir), snapshot_id=snapshot_id
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    if as_json:
        console.print_json(
            data={
                "snapshot": {
                    "id": snapshot.id,
                    "created_at": snapshot.created_at.isoformat(),
                    "input_fingerprint": snapshot.input_fingerprint,
                    "analyzer_version": snapshot.analyzer_version,
                },
                "report": report,
            }
        )
        return
    _print_population_analysis(snapshot, report)


@analysis_app.command(
    "run", help="Analyze one identified sermon or a speaker profile's attached sermons."
)
def analysis_run(
    video_id: int | None = typer.Option(None, "--video-id", help="Database video id."),
    youtube_video_id: str | None = typer.Option(
        None, "--youtube-video-id", help="YouTube video id."
    ),
    profile_id: int | None = typer.Option(
        None,
        "--profile-id",
        help="Canonical speaker profile id; selects effectively attached sermons.",
    ),
    pastor: str | None = typer.Option(
        None,
        "--pastor",
        help="Compatibility alias resolved through the pastor's speaker-profile binding.",
    ),
    analyzer_version: str = typer.Option(
        SERMON_ANALYZER_VERSION,
        "--analyzer-version",
        help="Version recorded in provenance; change this when analyzer behavior changes.",
    ),
    base_dir: Path | None = typer.Option(None, help="Override app data directory."),
) -> None:
    database = get_database(base_dir)
    videos, resolved_profile_id = _analysis_videos(
        database,
        video_id=video_id,
        youtube_video_id=youtube_video_id,
        profile_id=profile_id,
        pastor_slug=pastor,
    )
    if resolved_profile_id is not None:
        console.print(f"Speaker profile #{resolved_profile_id}: {len(videos)} sermon(s).")
    created = reused = skipped = 0
    for video in videos:
        try:
            outcome = analyze_sermon(
                database, video, analyzer_version=analyzer_version
            )
        except ValueError as error:
            if len(videos) == 1:
                raise typer.BadParameter(str(error)) from error
            skipped += 1
            console.print(f"Skipped {video.youtube_video_id}: {error}", markup=False)
            continue
        if outcome.created:
            created += 1
            state = "created"
        else:
            reused += 1
            state = "reused"
        console.print(
            f"{video.youtube_video_id}: analysis #{outcome.run.id} {state} "
            f"({outcome.run.analyzer_key}@{outcome.run.analyzer_version})"
        )
    console.print(
        f"Analysis complete: created={created}, reused={reused}, skipped={skipped}."
    )


@analysis_app.command(
    "topic-review",
    help="Build or reuse a bounded review packet from cached TypeSafe topic observations.",
)
def analysis_topic_review(
    video_id: int | None = typer.Option(None, "--video-id", help="Database video id."),
    youtube_video_id: str | None = typer.Option(
        None, "--youtube-video-id", help="YouTube video id."
    ),
    output_path: Path | None = typer.Option(
        None,
        "--output",
        help="JSON output path; defaults beside the video's extraction artifacts.",
    ),
    prospective: bool = typer.Option(
        False,
        "--prospective",
        help=(
            "Use the deterministic prospective sampler even when named regression "
            "cases exist."
        ),
    ),
    maximum_cases: int = typer.Option(
        DEFAULT_PROSPECTIVE_REVIEW_CASES,
        "--maximum-cases",
        min=1,
        max=20,
        help="Maximum cases selected in prospective mode.",
    ),
    whole_sermon: bool = typer.Option(
        False,
        "--whole-sermon",
        help="Include every cached topic block for whole-sermon analytical review.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    database = get_database(base_dir)
    videos, _ = _analysis_videos(
        database,
        video_id=video_id,
        youtube_video_id=youtube_video_id,
        profile_id=None,
        pastor_slug=None,
    )
    video = videos[0]
    extraction = database.get_latest_extraction_result_for_video(video.id)
    proposed_path = (
        Path(extraction.proposed_json_path)
        if extraction is not None and extraction.proposed_json_path
        else None
    )
    if proposed_path is None:
        raise typer.BadParameter(f"Video #{video.id} has no extraction artifact")
    classification_path = proposed_path.parent / "llm-classification-v1.json"
    try:
        classification = json.loads(classification_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise typer.BadParameter(
            f"Cannot read classification artifact: {classification_path}"
        ) from error
    if not isinstance(classification, dict):
        raise typer.BadParameter(
            f"Classification artifact is not an object: {classification_path}"
        )
    try:
        proposed = json.loads(proposed_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise typer.BadParameter(
            f"Cannot read extraction artifact: {proposed_path}"
        ) from error
    if not isinstance(proposed, dict):
        raise typer.BadParameter(
            f"Extraction artifact is not an object: {proposed_path}"
        )
    try:
        if whole_sermon and prospective:
            raise ValueError("Choose either --whole-sermon or --prospective, not both")
        prepared_cases = KNOWN_TOPIC_REVIEW_CASES.get(video.youtube_video_id)
        if whole_sermon:
            whole_case = derive_whole_sermon_topic_review_case(classification)
            cases = (whole_case,)
            selection = {
                "mode": "whole_sermon",
                "policy_version": WHOLE_SERMON_REVIEW_POLICY_VERSION,
                "maximum_cases": 1,
                "selected_block_count": len(whole_case.block_ids),
            }
            default_filename = WHOLE_SERMON_TOPIC_REVIEW_DEFAULT_FILENAME
        elif prospective or not prepared_cases:
            cases = derive_prospective_topic_review_cases(
                classification,
                maximum_cases=maximum_cases,
            )
            selection = {
                "mode": "prospective",
                "policy_version": PROSPECTIVE_REVIEW_POLICY_VERSION,
                "maximum_cases": maximum_cases,
            }
            default_filename = PROSPECTIVE_TOPIC_REVIEW_DEFAULT_FILENAME
        else:
            cases = prepared_cases
            selection = {
                "mode": "prepared_regression",
                "policy_version": KNOWN_REVIEW_POLICY_VERSION,
                "maximum_cases": len(cases),
            }
            default_filename = TOPIC_REVIEW_DEFAULT_FILENAME
        profile_projection_gate = assess_topic_profile_projection(
            database,
            video,
        )
        packet = build_topic_review_packet(
            classification,
            video_id=video.id,
            youtube_video_id=video.youtube_video_id,
            title=video.title,
            cases=cases,
            source_artifact_path=classification_path,
            profile_projection_gate=profile_projection_gate.to_dict(),
            selection=selection,
            transcript_provenance=build_topic_review_transcript_provenance(proposed),
        )
        result = write_topic_review_packet(
            output_path or proposed_path.parent / default_filename,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    state = "Reused" if result.reused else "Wrote"
    console.print(
        f"{state} topic review packet: {result.json_path} and "
        f"{result.markdown_path} ({result.case_count} cases, "
        f"{result.block_count} blocks, mode={selection['mode']}, "
        f"fingerprint={result.input_fingerprint[:12]}…)",
        markup=False,
    )


@analysis_app.command(
    "topic-review-draft",
    help="Create a protected adjudication draft for a cached topic review packet.",
)
def analysis_topic_review_draft(
    packet: Path = typer.Argument(..., help="Topic review packet JSON file."),
    output_path: Path | None = typer.Option(
        None,
        "--output",
        help="Draft JSON path; defaults beside the source packet.",
    ),
    proposal: Path | None = typer.Option(
        None,
        "--proposal",
        help="Optional fingerprint-bound proposal used to prefill review corrections.",
    ),
) -> None:
    packet = packet.expanduser().resolve()
    output = output_path or packet.with_name(f"{packet.stem}.review-draft.json")
    try:
        result = create_topic_review_adjudication_draft(
            packet,
            output,
            proposal_path=proposal,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    state = "Reused" if result.reused else "Created"
    console.print(
        f"{state} topic review adjudication draft: {result.json_path} "
        f"(instructions: {result.markdown_path}, "
        f"packet={result.source_packet_fingerprint[:12]}…)",
        markup=False,
    )


@analysis_app.command(
    "topic-review-finalize",
    help="Validate and freeze a topic review separately from cached evidence.",
)
def analysis_topic_review_finalize(
    draft: Path = typer.Argument(..., help="Topic review adjudication draft JSON."),
    reviewer: str = typer.Option(..., "--reviewer", help="Reviewer identity."),
    output_path: Path | None = typer.Option(
        None,
        "--output",
        help="Final reviewed JSON path; defaults beside the draft.",
    ),
    accept_as_reviewed: bool = typer.Option(
        False,
        "--accept-as-reviewed",
        help="Confirm all required checks after inspecting the source packet.",
    ),
) -> None:
    draft = draft.expanduser().resolve()
    default_stem = (
        draft.stem[: -len(".review-draft")]
        if draft.stem.endswith(".review-draft")
        else draft.stem
    )
    output = output_path or draft.with_name(f"{default_stem}.reviewed.json")
    try:
        result = finalize_topic_review_adjudication(
            draft,
            output,
            reviewer=reviewer,
            accept_as_reviewed=accept_as_reviewed,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    state = "Reused" if result.reused else "Finalized"
    console.print(
        f"{state} topic review adjudication: {result.json_path} "
        f"(topic_corrections={result.topic_correction_count}, "
        f"projection_corrections={result.projection_correction_count}, "
        f"fingerprint={result.review_fingerprint[:12]}…)",
        markup=False,
    )


@analysis_app.command(
    "topic-summarize-profile",
    help=(
        "Materialize an exploratory equal-sermon profile from cached TypeSafe "
        "topic projections."
    ),
)
def analysis_topic_summarize_profile(
    profile_id: int = typer.Option(..., "--profile-id", help="Speaker profile id."),
    analyzer_version: str = typer.Option(
        TOPIC_PROFILE_ANALYZER_VERSION,
        "--analyzer-version",
        help="Topic profile analyzer version.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    database = get_database(base_dir)
    try:
        outcome = build_profile_topic_analysis(
            database,
            profile_id,
            analyzer_version=analyzer_version,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"TypeSafe topic profile analysis #{outcome.run.id} "
        f"{'created' if outcome.created else 'reused'}."
    )
    _print_topic_profile(database, outcome.run)


@analysis_app.command(
    "topic-show-profile",
    help="Inspect the latest materialized exploratory TypeSafe topic profile.",
)
def analysis_topic_show_profile(
    profile_id: int = typer.Option(..., "--profile-id", help="Speaker profile id."),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    database = get_database(base_dir)
    try:
        resolved_profile_id = database.resolve_speaker_profile_id(profile_id)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    run = database.get_latest_speaker_profile_analysis_run(
        resolved_profile_id, TOPIC_PROFILE_ANALYZER_KEY
    )
    if run is None:
        raise typer.BadParameter(
            "No materialized TypeSafe topic profile. Run "
            "'pte analysis topic-summarize-profile' first."
        )
    _print_topic_profile(database, run)


@analysis_app.command(
    "topic-stability-readiness",
    help=(
        "Audit reviewed identity, cached topic projections, and Stage 4 series/"
        "period strata without inference or writes."
    ),
)
def analysis_topic_stability_readiness(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Frozen topic cohort JSON with series and period metadata.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        report = assess_topic_stage4_readiness(database, cohort)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    _print_topic_stage4_readiness(report, base_dir=base_dir)


@analysis_app.command(
    "evaluate-topic-stability",
    help=(
        "Write cached Stage 4 equal-sermon, series, and period repeatability "
        "diagnostics after readiness passes."
    ),
)
def analysis_evaluate_topic_stability(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Frozen topic cohort JSON with series and period metadata.",
    ),
    output_path: Path = typer.Option(
        Path("evaluation/sermon-topics/stage4-topic-stability-v1.json"),
        "--output",
        help="Fingerprint-bound JSON report path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        report = evaluate_topic_stage4(database, cohort)
        json_path, markdown_path, reused = write_topic_stage4_report(
            output_path,
            report,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} TypeSafe topic stability report: "
        f"{json_path} and {markdown_path}; status={report['status']}; "
        f"fingerprint={report['input_fingerprint'][:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-routing-review",
    help=(
        "Write a provider-free calibration packet for the conditional salvation "
        "leaf route."
    ),
)
def analysis_salvation_routing_review(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying cached broad observations.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_ROUTING_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        packet = build_salvation_routing_review_packet(database, cohort)
        json_path, markdown_path, reused = write_salvation_routing_review(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    route_counts = ",".join(
        f"{threshold}:{count}"
        for threshold, count in packet["route_counts_by_threshold"].items()
    )
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation routing review: "
        f"{json_path} and {markdown_path}; "
        f"eligible_blocks={packet['candidate_count']}; "
        f"projected_routes={route_counts}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-relationships-review",
    help=(
        "Evaluate a bounded, independently cached salvation relationship leaf sample."
    ),
)
def analysis_salvation_relationships_review(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying cached broad observations.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_RELATIONSHIP_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for the leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        packet, execution = evaluate_salvation_relationship_review(
            database,
            cohort,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = write_salvation_relationship_review(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation relationship review: "
        f"{json_path} and {markdown_path}; "
        f"cases={len(packet['cases'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-obedience-calibration",
    help=(
        "Evaluate a final cache-first sample for obedience as consequence or "
        "evidence."
    ),
)
def analysis_salvation_obedience_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying cached broad observations.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_OBEDIENCE_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for the leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        packet, execution = evaluate_obedience_consequence_calibration(
            database,
            cohort,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = (
            write_obedience_consequence_calibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} obedience-consequence calibration: "
        f"{json_path} and {markdown_path}; "
        f"attempted={len(packet['attempted_cases'])}; "
        f"probes={len(packet['probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"status={packet['status']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-semantic-calibration",
    help=(
        "Evaluate revised salvation leaf semantics on regressions and fresh held-out "
        "boundaries, plus a cached assurance search."
    ),
)
def analysis_salvation_semantic_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed blocks and reviewed v2 evidence.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_SEMANTIC_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        packet, execution = evaluate_salvation_semantic_calibration(
            database,
            cohort,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = write_salvation_semantic_calibration(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation semantic calibration: "
        f"{json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_probes'])}; "
        f"held_out={len(packet['heldout_probes'])}; "
        f"assurance_cached={len(packet['assurance_upward_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-final-calibration",
    help=(
        "Run the bounded faith-recall and repentance-ordering acceptance check."
    ),
)
def analysis_salvation_final_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed blocks and reviewed v2 evidence.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_FINAL_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        packet, execution = evaluate_salvation_final_calibration(
            database,
            cohort,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = write_salvation_final_calibration(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation final calibration: "
        f"{json_path} and {markdown_path}; "
        f"faith={len(packet['faith_probes'])}; "
        f"repentance={len(packet['repentance_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-v5-calibration",
    help=(
        "Evaluate four revised salvation questions on reviewed and held-out cases."
    ),
)
def analysis_salvation_v5_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed blocks and v4 evidence.",
    ),
    boundary_review_path: Path = typer.Option(
        Path("evaluation/sermon-topics/salvation-boundary-recalibration-v1.json"),
        "--boundary-review",
        help="Reviewed four-leaf v4 boundary packet.",
    ),
    collection_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--collection-review",
        help="Reviewed ordinary-classification packet used to exclude prior cases.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_V5_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    boundary_review_path = review_artifact_option(boundary_review_path, base_dir=base_dir, for_write=False)
    collection_review_path = review_artifact_option(collection_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        boundary_review = load_salvation_collected_observations_review(
            boundary_review_path
        )
        collection_review = load_salvation_collected_observations_review(
            collection_review_path
        )
        packet, execution = evaluate_salvation_v5_calibration(
            database,
            cohort,
            boundary_review,
            collection_review,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = write_salvation_v5_calibration(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation v5 calibration: "
        f"{json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_probes'])}; "
        f"held_out={len(packet['heldout_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-v5-threshold-review",
    help="Build the provider-free final threshold review from cached v5 judgments.",
)
def analysis_salvation_v5_threshold_review(
    input_path: Path = typer.Option(
        DEFAULT_SALVATION_V5_CALIBRATION_OUTPUT,
        "--input",
        help="Reviewed v5 calibration packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_V5_THRESHOLD_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    input_path = review_artifact_option(input_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    try:
        calibration = load_salvation_v5_calibration(input_path)
        packet = build_salvation_v5_threshold_review(calibration)
        json_path, markdown_path, reused = write_salvation_v5_threshold_review(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation v5 threshold review: "
        f"{json_path} and {markdown_path}; "
        f"probes={len(packet['probes'])}; "
        f"cases={len(packet['cases'])}; "
        "provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-v6-repentance-calibration",
    help="Run the bounded v6 repentance-entry regression and held-out check.",
)
def analysis_salvation_v6_repentance_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed evidence.",
    ),
    final_check_path: Path = typer.Option(
        DEFAULT_SALVATION_FINAL_COLLECTION_CHECK_OUTPUT,
        "--final-check",
        help="Reviewed final collection boundary check.",
    ),
    v5_calibration_path: Path = typer.Option(
        DEFAULT_SALVATION_V5_CALIBRATION_OUTPUT,
        "--v5-calibration",
        help="Reviewed v5 semantic calibration used to exclude prior cases.",
    ),
    collection_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--collection-review",
        help="Reviewed ordinary-classification packet used to exclude prior cases.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_V6_REPENTANCE_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    final_check_path = review_artifact_option(final_check_path, base_dir=base_dir, for_write=False)
    v5_calibration_path = review_artifact_option(v5_calibration_path, base_dir=base_dir, for_write=False)
    collection_review_path = review_artifact_option(collection_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        final_check = load_salvation_collected_observations_review(final_check_path)
        v5_calibration = load_salvation_v5_calibration(v5_calibration_path)
        collection_review = load_salvation_collected_observations_review(
            collection_review_path
        )
        packet, execution = evaluate_salvation_v6_repentance_calibration(
            database,
            cohort,
            final_check,
            v5_calibration,
            collection_review,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = (
            write_salvation_v6_repentance_calibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation v6 repentance calibration: "
        f"{json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_probes'])}; "
        f"held_out={len(packet['heldout_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-v7-repentance-calibration",
    help="Run the final bounded observational repentance calibration.",
)
def analysis_salvation_v7_repentance_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed evidence.",
    ),
    v6_calibration_path: Path = typer.Option(
        DEFAULT_SALVATION_V6_REPENTANCE_CALIBRATION_OUTPUT,
        "--v6-calibration",
        help="Reviewed v6 repentance packet supplying regressions and exclusions.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_V7_REPENTANCE_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    v6_calibration_path = review_artifact_option(v6_calibration_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        v6_calibration = load_salvation_v6_repentance_calibration(
            v6_calibration_path
        )
        packet, execution = evaluate_salvation_v7_repentance_calibration(
            database,
            cohort,
            v6_calibration,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = (
            write_salvation_v7_repentance_calibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation v7 repentance calibration: "
        f"{json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_probes'])}; "
        f"held_out={len(packet['heldout_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-v8-conversion-calibration",
    help="Run the bounded v8 saving-state-transition conversion calibration.",
)
def analysis_salvation_v8_conversion_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed v7 evidence.",
    ),
    conversion_review_path: Path = typer.Option(
        DEFAULT_SALVATION_CONVERSION_RECALIBRATION_OUTPUT,
        "--conversion-review",
        help="Reviewed conversion-only packet supplying regressions and exclusions.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_V8_CONVERSION_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised leaf judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    conversion_review_path = review_artifact_option(conversion_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        conversion_review = load_salvation_collected_observations_review(
            conversion_review_path
        )
        packet, execution = evaluate_salvation_v8_conversion_calibration(
            database,
            cohort,
            conversion_review,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = (
            write_salvation_v8_conversion_calibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation v8 conversion calibration: "
        f"{json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_probes'])}; "
        f"held_out={len(packet['heldout_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-final-boundary-calibration",
    help="Run the final bounded atonement, judgment, consequence, and transcript review.",
)
def analysis_salvation_final_boundary_calibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed V8 evidence.",
    ),
    collection_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--collection-review",
        help="Reviewed V8 ordinary-classification boundary packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_FINAL_BOUNDARY_CALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id used for revised consequence judgments.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Timeout for each uncached TypeSafe request.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    collection_review_path = review_artifact_option(collection_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        collection_review = load_salvation_collected_observations_review(
            collection_review_path
        )
        packet, execution = evaluate_salvation_final_boundary_calibration(
            database,
            cohort,
            collection_review,
            model=model,
            client=_LazyTopicBehaviorClient(
                model=model,
                timeout_seconds=timeout_seconds,
            ),
        )
        json_path, markdown_path, reused = (
            write_salvation_final_boundary_calibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} final salvation boundary calibration: "
        f"{json_path} and {markdown_path}; "
        f"numeric={len(packet['numeric_probes'])}; "
        f"consequence_regressions={len(packet['consequence_regression_probes'])}; "
        f"consequence_held_out={len(packet['consequence_heldout_probes'])}; "
        f"cache_hits={execution['hits']}; "
        f"cache_misses={execution['misses']}; "
        f"provider_requests={execution['provider_requests']}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-condition-boundary-review",
    help="Build the provider-free final condition/means probability-tail review.",
)
def analysis_salvation_condition_boundary_review(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed V8 evidence.",
    ),
    final_boundary_path: Path = typer.Option(
        DEFAULT_SALVATION_FINAL_BOUNDARY_CALIBRATION_OUTPUT,
        "--final-boundary",
        help="Reviewed final boundary packet containing the transcription case.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_CONDITION_BOUNDARY_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    final_boundary_path = review_artifact_option(final_boundary_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        final_boundary = load_salvation_final_boundary_calibration(
            final_boundary_path
        )
        packet = build_salvation_condition_boundary_review(
            database,
            cohort,
            final_boundary,
        )
        json_path, markdown_path, reused = write_salvation_condition_boundary_review(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation condition/means boundary review: "
        f"{json_path} and {markdown_path}; "
        f"probes={len(packet['probes'])}; provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-consequence-boundary-review",
    help="Build the provider-free final V9 consequence/evidence ordering review.",
)
def analysis_salvation_consequence_boundary_review(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying routed V9 evidence.",
    ),
    collection_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--collection-review",
        help="Reviewed V9 collected-observation packet containing the regressions.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_CONSEQUENCE_BOUNDARY_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    collection_review_path = review_artifact_option(collection_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        collection_review = load_salvation_collected_observations_review(
            collection_review_path
        )
        packet = build_salvation_consequence_boundary_review(
            database,
            cohort,
            collection_review,
        )
        json_path, markdown_path, reused = (
            write_salvation_consequence_boundary_review(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation consequence/evidence "
        f"boundary review: {json_path} and {markdown_path}; "
        f"regressions={len(packet['regression_labels'])}; "
        f"fresh={packet['fresh_probe_count']}; provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-observation-threshold-review",
    help=(
        "Build a provider-free boundary review for the salvation leaf collection "
        "threshold."
    ),
)
def analysis_salvation_observation_threshold_review(
    input_paths: list[Path] = typer.Option(
        list(DEFAULT_SALVATION_RELATIONSHIP_REVIEW_INPUTS),
        "--input",
        help="Reviewed salvation relationship packet; repeat for each packet.",
    ),
    candidate_threshold: float = typer.Option(
        DEFAULT_SALVATION_OBSERVATION_THRESHOLD,
        "--candidate-threshold",
        min=0.01,
        max=0.99,
        help="Proposed probability boundary for affirmative leaf observations.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_OBSERVATION_THRESHOLD_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    try:
        packet = build_salvation_observation_threshold_review(
            input_paths,
            candidate_threshold=candidate_threshold,
        )
        json_path, markdown_path, reused = (
            write_salvation_observation_threshold_review(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation observation threshold review: "
        f"{json_path} and {markdown_path}; "
        f"judgments={packet['judgment_count']}; "
        f"probes={len(packet['probes'])}; "
        f"candidate_threshold={float(packet['candidate_threshold']):.2f}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-observation-boundaries-review",
    help=(
        "Build a provider-free focused review for per-relationship salvation leaf "
        "boundaries."
    ),
)
def analysis_salvation_observation_boundaries_review(
    input_paths: list[Path] = typer.Option(
        list(DEFAULT_SALVATION_RELATIONSHIP_REVIEW_INPUTS),
        "--input",
        help="Reviewed salvation relationship packet; repeat for each packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_OBSERVATION_BOUNDARIES_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    try:
        packet = build_salvation_observation_boundaries_review(input_paths)
        json_path, markdown_path, reused = (
            write_salvation_observation_boundaries_review(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation observation boundaries review: "
        f"{json_path} and {markdown_path}; "
        f"settled_leaves={len(packet['settled_thresholds'])}; "
        f"ambiguous_leaves={len(packet['ambiguous_calibration'])}; "
        f"probes={len(packet['probes'])}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-collected-observations-review",
    help=(
        "Build a provider-free boundary review from collected salvation observations."
    ),
)
def analysis_salvation_collected_observations_review(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying ordinary classification artifacts.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        readiness = assess_topic_stage4_readiness(database, cohort)
        if not readiness["ready"]:
            _print_topic_stage4_readiness(readiness, base_dir=base_dir)
        packet = evaluate_salvation_collected_observations_review(
            database,
            cohort,
            readiness=readiness,
        )
        json_path, markdown_path, reused = (
            write_salvation_collected_observations_review(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    collected = sum(
        int(counts["collected"])
        for counts in packet["counts_by_relationship"].values()
    )
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation collected observations review: "
        f"{json_path} and {markdown_path}; "
        f"videos={packet['source_video_count']}; "
        f"routed_blocks={packet['routed_block_count']}; "
        f"collected_observations={collected}; "
        f"probes={len(packet['probes'])}; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-profile-repeatability",
    help=(
        "Build provider-free equal-sermon repeatability diagnostics for the "
        "approved salvation observations."
    ),
)
def analysis_salvation_profile_repeatability(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying current salvation artifacts.",
    ),
    review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--collection-review",
        help=(
            "Approved nine-leaf collection review; its fingerprint must be "
            f"{APPROVED_SALVATION_COLLECTION_REVIEW_FINGERPRINT[:12]}…."
        ),
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_PROFILE_REPEATABILITY_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON report path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    review_path = review_artifact_option(review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        review = load_salvation_collected_observations_review(review_path)
        report = evaluate_salvation_profile_repeatability(database, cohort, review)
        json_path, markdown_path, reused = write_salvation_profile_repeatability(
            output_path,
            report,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation profile repeatability: "
        f"{json_path} and {markdown_path}; "
        f"pastors={len(report['pastors'])}; "
        f"measured_leaves={len(report['measured_relationships'])}; "
        f"unresolved_leaves={len(report['unresolved_relationships'])}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-repeatability-expansion-plan",
    help=(
        "Inventory provider-free eligible candidates for the larger salvation "
        "repeatability cohort."
    ),
)
def analysis_salvation_repeatability_expansion_plan(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen three-sermon baseline cohort.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_REPEATABILITY_EXPANSION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON candidate inventory; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        report = evaluate_salvation_repeatability_expansion_plan(database, cohort)
        json_path, markdown_path, reused = (
            write_salvation_repeatability_expansion_plan(output_path, report)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation repeatability expansion plan: "
        f"{json_path} and {markdown_path}; "
        f"pastors={len(report['pastors'])}; "
        f"eligible_candidates={sum(int(item['eligible_candidate_count']) for item in report['pastors'])}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-exact-cohort-proposal",
    help="Build a cached, provider-free exact-cohort packet with provenance and shortfalls.",
)
def analysis_salvation_exact_cohort_proposal(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT, "--cohort", help="Reviewed baseline cohort."
    ),
    inventory_path: Path = typer.Option(
        DEFAULT_SALVATION_REPEATABILITY_EXPANSION_OUTPUT,
        "--inventory", help="Current candidate inventory.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_EXACT_COHORT_OUTPUT,
        "--output", help="Fingerprint-bound JSON and Markdown proposal.",
    ),
    integrity_review_path: Path = typer.Option(
        DEFAULT_SALVATION_EXACT_COHORT_INTEGRITY_REVIEW,
        "--integrity-review", help="Bounded source-backed cohort integrity evidence.",
    ),
    base_dir: Path | None = typer.Option(
        None, "--base-dir", help="Application data directory containing app.db."
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    inventory_path = review_artifact_option(inventory_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    integrity_review_path = review_artifact_option(integrity_review_path, base_dir=base_dir, for_write=False)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        inventory = load_salvation_repeatability_expansion_plan(inventory_path)
        integrity_review = json.loads(integrity_review_path.read_text(encoding="utf-8"))
        database = Database(build_paths(base_dir).database, readonly=True)
        evidence, cache_hit = collect_exact_cohort_evidence(
            database, inventory, DEFAULT_SALVATION_EXACT_COHORT_EVIDENCE_CACHE
        )
        report = build_exact_cohort_proposal(inventory, cohort, evidence, integrity_review)
        json_path, markdown_path, reused = write_exact_cohort_proposal(output_path, report)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation exact-cohort proposal: "
        f"{json_path} and {markdown_path}; status={report['status']}; "
        f"evidence_cache={'hit' if cache_hit else 'miss'}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-nine-leaf-convergence",
    help="Analyze frozen exact cohorts at every supported provider-free checkpoint.",
)
def analysis_salvation_nine_leaf_convergence(
    proposal_path: Path = typer.Option(
        DEFAULT_SALVATION_EXACT_COHORT_OUTPUT,
        "--proposal",
        help="Frozen v3 independent-sermon proposal.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_CONVERGENCE_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON and Markdown convergence report.",
    ),
    cache_path: Path = typer.Option(
        DEFAULT_SALVATION_MEASUREMENT_CACHE, "--measurement-cache",
        help="Shared frozen-cohort measurement cache, validated against current source evidence.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db.",
    ),
) -> None:
    proposal_path = review_artifact_option(proposal_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    cache_path = review_artifact_option(cache_path, base_dir=base_dir, for_write=True)
    try:
        proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
        database = Database(build_paths(base_dir).database, readonly=True)
        sermons, cache_hit = collect_cohort_measurements(database, proposal, cache_path)
        report = build_convergence(proposal, sermons)
        json_path, markdown_path, reused = write_convergence(output_path, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation nine-leaf convergence: "
        f"{json_path} and {markdown_path}; "
        f"sermons={[pastor['sermon_count'] for pastor in report['pastors']]}; "
        f"measurement_cache={'hit' if cache_hit else 'miss'}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-pastor-uncertainty",
    help="Prepare frozen-cohort omission, checkpoint, strata, and denominator sensitivity without inference.",
)
def analysis_salvation_pastor_uncertainty(
    proposal_path: Path = typer.Option(
        DEFAULT_SALVATION_EXACT_COHORT_OUTPUT, "--proposal", help="Frozen v3 independent-sermon proposal.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_UNCERTAINTY_OUTPUT, "--output", help="Fingerprint-bound JSON and Markdown review packet.",
    ),
    cache_path: Path = typer.Option(
        DEFAULT_SALVATION_MEASUREMENT_CACHE, "--measurement-cache",
        help="Shared frozen-cohort measurement cache, validated against current source evidence.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application-data directory containing app.db."),
) -> None:
    proposal_path = review_artifact_option(proposal_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    cache_path = review_artifact_option(cache_path, base_dir=base_dir, for_write=True)
    try:
        proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
        database = Database(build_paths(base_dir).database, readonly=True)
        sermons, cache_hit = collect_cohort_measurements(database, proposal, cache_path)
        report = build_uncertainty(proposal, sermons)
        json_path, markdown_path, reused = write_uncertainty(output_path, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation pastor uncertainty: {json_path} and {markdown_path}; "
        f"measurement_cache={'hit' if cache_hit else 'miss'}; provider_requests=0; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…", markup=False,
    )


@analysis_app.command(
    "salvation-broader-rollout-inventory",
    help="Inventory frozen nine-leaf cache coverage and bounded missing work without provider calls.",
)
def analysis_salvation_broader_rollout_inventory(
    decision_path: Path = typer.Option(
        DEFAULT_SALVATION_ROLLOUT_DECISION,
        "--decision",
        help="Approved nine-question stage-gate decision.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_ROLLOUT_INVENTORY_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON and Markdown inventory.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db.",
    ),
) -> None:
    decision_path = review_artifact_option(decision_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    try:
        decision = json.loads(decision_path.read_text(encoding="utf-8"))
        database = Database(build_paths(base_dir).database, readonly=True)
        report = reusable_inventory(output_path, database.database_path, decision)
        cache_hit = report is not None
        if report is None:
            report = evaluate_rollout_inventory(database, decision)
        json_path, markdown_path, reused = write_rollout_inventory(output_path, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation broader rollout inventory: "
        f"{json_path} and {markdown_path}; "
        f"cache={'hit' if cache_hit else 'miss'}; "
        f"ready={report['counts']['nine_leaf_ready']}/"
        f"{report['counts']['content_gate_eligible']}; "
        f"missing_blocks={report['work_estimate']['missing_routed_block_count']}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-candidate-discovery-audit",
    help=(
        "Explain whether salvation repeatability candidates are missing at "
        "ingestion, identity, eligibility, analytical, query, or metadata gates."
    ),
)
def analysis_salvation_candidate_discovery_audit(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen three-sermon baseline cohort.",
    ),
    inventory_path: Path = typer.Option(
        DEFAULT_SALVATION_REPEATABILITY_EXPANSION_OUTPUT,
        "--inventory",
        help="Current provider-free expansion candidate inventory.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_CANDIDATE_DISCOVERY_AUDIT_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON audit path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    inventory_path = review_artifact_option(inventory_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        inventory = load_salvation_repeatability_expansion_plan(inventory_path)
        report = evaluate_salvation_candidate_discovery_audit(
            database,
            cohort,
            inventory,
        )
        json_path, markdown_path, reused = write_salvation_candidate_discovery_audit(
            output_path,
            report,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation candidate-discovery audit: "
        f"{json_path} and {markdown_path}; "
        f"associated_videos={sum(int(item['ingested_associated_count']) for item in report['pastors'])}; "
        f"current_candidates={sum(len(item['current_candidate_video_ids']) for item in report['pastors'])}; "
        f"blockers={','.join(report['blockers']) or 'none'}; "
        f"provider_requests={report['provider_requests']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-analytical-backfill-plan",
    help=(
        "Prepare exact cache-aware reclassification commands for linked, "
        "production-eligible topic-analysis-only blockers."
    ),
)
def analysis_salvation_analytical_backfill_plan(
    audit_path: Path = typer.Option(
        DEFAULT_SALVATION_CANDIDATE_DISCOVERY_AUDIT_OUTPUT,
        "--audit",
        help="Reviewed provider-free candidate-discovery audit.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_ANALYTICAL_BACKFILL_PLAN_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON backfill plan; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    audit_path = review_artifact_option(audit_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    try:
        audit = load_salvation_candidate_discovery_audit(audit_path)
        report = build_salvation_analytical_backfill_plan(audit)
        json_path, markdown_path, reused = write_salvation_analytical_backfill_plan(
            output_path,
            report,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation analytical backfill plan: "
        f"{json_path} and {markdown_path}; "
        f"targets={len(report['video_ids'])}; "
        f"profiles={sum(bool(item['backfill_target_count']) for item in report['pastors'])}; "
        f"provider_requests={report['provider_requests_during_planning']}; "
        f"fingerprint={str(report['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-conversion-recalibration",
    help="Build the provider-free conversion-only boundary ordering check.",
)
def analysis_salvation_conversion_recalibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying ordinary classification artifacts.",
    ),
    prior_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--prior-review",
        help="Reviewed current collected-observation packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_CONVERSION_RECALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    prior_review_path = review_artifact_option(prior_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        readiness = assess_topic_stage4_readiness(database, cohort)
        if not readiness["ready"]:
            _print_topic_stage4_readiness(readiness, base_dir=base_dir)
        prior_review = load_salvation_collected_observations_review(
            prior_review_path
        )
        packet = evaluate_salvation_conversion_recalibration(
            database,
            cohort,
            prior_review,
            readiness=readiness,
        )
        json_path, markdown_path, reused = (
            write_salvation_conversion_recalibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    fresh = sum(
        probe["probe_role"] == "fresh_cached_neighbor"
        for probe in packet["probes"]
    )
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation conversion recalibration: "
        f"{json_path} and {markdown_path}; "
        f"fresh_probes={fresh}; "
        f"watch_fixtures={len(packet['frozen_watch_fixtures'])}; "
        "provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-final-collection-check",
    help="Build the provider-free final check for four localized leaf boundaries.",
)
def analysis_salvation_final_collection_check(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying ordinary classification artifacts.",
    ),
    prior_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--prior-review",
        help="Reviewed ordinary-classification boundary packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_FINAL_COLLECTION_CHECK_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    prior_review_path = review_artifact_option(prior_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        readiness = assess_topic_stage4_readiness(database, cohort)
        if not readiness["ready"]:
            _print_topic_stage4_readiness(readiness, base_dir=base_dir)
        prior_review = load_salvation_collected_observations_review(
            prior_review_path
        )
        packet = evaluate_salvation_final_collection_check(
            database,
            cohort,
            prior_review,
            readiness=readiness,
        )
        json_path, markdown_path, reused = write_salvation_final_collection_check(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation final collection check: "
        f"{json_path} and {markdown_path}; "
        f"probes={len(packet['probes'])}; "
        f"cases={len(packet['cases'])}; "
        "provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-collection-recalibration",
    help=(
        "Build a provider-free follow-up for the four unsettled salvation leaves."
    ),
)
def analysis_salvation_collection_recalibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying ordinary classification artifacts.",
    ),
    prior_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--prior-review",
        help="Reviewed ordinary-classification boundary packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTION_RECALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    prior_review_path = review_artifact_option(prior_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        prior_review = load_salvation_collected_observations_review(
            prior_review_path
        )
        readiness = assess_topic_stage4_readiness(database, cohort)
        if not readiness["ready"]:
            _print_topic_stage4_readiness(readiness, base_dir=base_dir)
        packet = evaluate_salvation_collection_recalibration(
            database,
            cohort,
            prior_review,
            readiness=readiness,
        )
        json_path, markdown_path, reused = (
            write_salvation_collection_recalibration(output_path, packet)
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation collection recalibration: "
        f"{json_path} and {markdown_path}; "
        f"leaves={len(packet['current_thresholds'])}; "
        f"probes={len(packet['probes'])}; "
        f"provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "salvation-boundary-recalibration",
    help=(
        "Build a provider-free focused review for four disputed salvation leaves."
    ),
)
def analysis_salvation_boundary_recalibration(
    cohort_path: Path = typer.Option(
        DEFAULT_TOPIC_STAGE4_COHORT,
        "--cohort",
        help="Ready frozen topic cohort supplying ordinary classification artifacts.",
    ),
    prior_review_path: Path = typer.Option(
        DEFAULT_SALVATION_COLLECTED_OBSERVATION_REVIEW_OUTPUT,
        "--prior-review",
        help="Reviewed ordinary-classification boundary packet.",
    ),
    output_path: Path = typer.Option(
        DEFAULT_SALVATION_BOUNDARY_RECALIBRATION_OUTPUT,
        "--output",
        help="Fingerprint-bound JSON packet path; Markdown is written beside it.",
    ),
    base_dir: Path | None = typer.Option(
        None,
        "--base-dir",
        help="Application-data directory containing app.db; pass the directory, not the database file.",
    ),
) -> None:
    cohort_path = review_artifact_option(cohort_path, base_dir=base_dir, for_write=False)
    prior_review_path = review_artifact_option(prior_review_path, base_dir=base_dir, for_write=False)
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    database = get_database(base_dir)
    try:
        cohort = load_topic_stage4_cohort(cohort_path)
        prior_review = load_salvation_collected_observations_review(
            prior_review_path
        )
        readiness = assess_topic_stage4_readiness(database, cohort)
        if not readiness["ready"]:
            _print_topic_stage4_readiness(readiness, base_dir=base_dir)
        packet = evaluate_salvation_boundary_recalibration(
            database,
            cohort,
            prior_review,
            readiness=readiness,
        )
        json_path, markdown_path, reused = write_salvation_boundary_recalibration(
            output_path,
            packet,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    fresh = sum(
        probe["probe_role"] == "fresh_probability_neighbor"
        for probe in packet["probes"]
    )
    console.print(
        f"{'Reused' if reused else 'Wrote'} salvation boundary recalibration: "
        f"{json_path} and {markdown_path}; "
        f"anchors={len(packet['reviewed_boundary_anchors'])}; "
        f"fresh={fresh}; "
        f"watch=1; provider_requests=0; "
        f"fingerprint={str(packet['input_fingerprint'])[:12]}…",
        markup=False,
    )


@analysis_app.command(
    "evaluate-topic-behavior",
    help="Run or validate the bounded synthetic TypeSafe topic behavior contract.",
)
def analysis_evaluate_topic_behavior(
    fixture_path: Path = typer.Option(
        DEFAULT_TOPIC_BEHAVIOR_FIXTURE,
        "--fixture",
        help="Frozen synthetic topic fixture JSON.",
    ),
    model: str = typer.Option(
        DEFAULT_TYPESAFE_MODEL,
        "--model",
        help="Pinned TypeSafe model id.",
    ),
    cache_dir: Path | None = typer.Option(
        None,
        "--cache-dir",
        help="Content-addressed answer cache; defaults under application evaluation data.",
    ),
    output_path: Path | None = typer.Option(
        None,
        "--output",
        help="Result JSON path; Markdown is written beside it.",
    ),
    timeout_seconds: float = typer.Option(
        45.0,
        "--timeout-seconds",
        min=1.0,
        help="Provider timeout for an uncached request.",
    ),
    validate_only: bool = typer.Option(
        False,
        "--validate-only",
        help="Validate frozen coverage without calling TypeSafe or writing results.",
    ),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for results and cache."),
) -> None:
    try:
        fixture = load_topic_behavior_fixture(fixture_path)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--fixture") from error
    expectation_count = sum(
        len(case["expectations"]) for case in fixture["cases"]
    )
    if validate_only:
        console.print(
            "Topic behavior fixture valid: "
            f"cases={len(fixture['cases'])}, expectations={expectation_count}, "
            f"fingerprint={fixture['fixture_sha256'][:12]}…",
            markup=False,
        )
        return

    fixture_path = Path(fixture["fixture_path"])
    paths = build_paths(base_dir)
    resolved_cache_dir = (review_artifact_option(cache_dir, base_dir=base_dir, for_write=True)
                          if cache_dir is not None else paths.evaluation / "sermon-topics/cache")
    resolved_output = (review_artifact_option(output_path, base_dir=base_dir, for_write=True)
                       if output_path is not None else paths.evaluation / "sermon-topics" /
                       default_topic_behavior_output_path(fixture_path, model).name)
    client = _LazyTopicBehaviorClient(
        model=model,
        timeout_seconds=timeout_seconds,
    )
    try:
        report = evaluate_topic_behavior_fixture(
            fixture,
            cache_dir=resolved_cache_dir,
            model=model,
            client=client,
        )
        json_path, markdown_path, reused = write_topic_behavior_report(
            resolved_output,
            report,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    state = "Reused" if reused else "Wrote"
    summary = report["summary"]
    execution = report["execution"]
    console.print(
        f"{state} topic behavior report: {json_path} and {markdown_path}; "
        f"status={report['status']}, cases={summary['passed_cases']}/"
        f"{summary['case_count']}, expectations={summary['passed_expectations']}/"
        f"{summary['expectation_count']}, cache_hits={execution['cache_hits']}, "
        f"cache_misses={execution['cache_misses']}, "
        f"provider_requests={execution['provider_requests']}",
        markup=False,
    )
    if report["status"] != "passed":
        raise typer.Exit(code=1)
    build_salvation_analytical_backfill_plan,
    load_salvation_candidate_discovery_audit,
    write_salvation_analytical_backfill_plan,


@analysis_app.command(
    "listener-directives-review",
    help="Record or reuse the approved listener-directive completion decision without inference.",
)
def analysis_listener_directives_review(
    output_path: Path = typer.Option(Path("evaluation/sermon-topics/listener-directive-stage-gate-v3.json"), "--output"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    from pastor_transcript_extractor.sermon_listener_directive_review import (
        build_listener_completion, write_listener_completion, COMPLETED_REVIEW_INPUT,
    )
    try:
        decision = build_listener_completion(review_artifact_option(COMPLETED_REVIEW_INPUT, base_dir=base_dir))
        json_path, markdown_path, reused = write_listener_completion(output_path, decision)
    except (ValueError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"{'Reused' if reused else 'Wrote'} approved listener decision: "
                  f"{json_path} and {markdown_path}; provider_requests=0", markup=False)


@analysis_app.command(
    "public-life-treatment-review",
    help="Record or reuse approved public-life question readiness without inference.",
)
def analysis_public_life_treatment_review(
    output_path: Path = typer.Option(Path("evaluation/sermon-topics/public-life-treatment-stage-gate-v2.json"), "--output"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    from pastor_transcript_extractor.sermon_public_life_review import build_public_completion, write_public_policy_report, PUBLIC_V2_OUTPUT
    try:
        report = build_public_completion(review_artifact_option(PUBLIC_V2_OUTPUT, base_dir=base_dir))
        json_path, markdown_path, reused = write_public_policy_report(output_path, report)
    except (ValueError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"{'Reused' if reused else 'Wrote'} public-life question decision: "
                  f"{json_path} and {markdown_path}; provider_requests=0", markup=False)


@analysis_app.command(
    "public-life-routing-review",
    help="Compare .55 and eligibility-only routing using saved V2 answers; no inference or database reads.",
)
def analysis_public_life_routing_review(
    output_path: Path = typer.Option(Path("evaluation/sermon-topics/public-life-routing-comparison-v2.json"), "--output"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    from pastor_transcript_extractor.sermon_public_life_review import build_public_routing_comparison, write_public_policy_report, PUBLIC_V2_OUTPUT
    try:
        report = build_public_routing_comparison(review_artifact_option(PUBLIC_V2_OUTPUT, base_dir=base_dir))
        json_path, markdown_path, reused = write_public_policy_report(output_path, report)
    except (ValueError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"{'Reused' if reused else 'Wrote'} public-life routing comparison: "
                  f"{json_path} and {markdown_path}; provider_requests=0", markup=False)


@analysis_app.command(
    "source-material-review",
    help="Prepare or evaluate bounded source/material questions using independent cached answers.",
)
def analysis_source_material_review(
    output_path: Path = typer.Option(Path("evaluation/sermon-topics/source-material-review-v1.json"), "--output"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application-data directory containing app.db."),
    model: str = typer.Option(DEFAULT_TYPESAFE_MODEL, "--model"),
    timeout_seconds: float = typer.Option(45.0, "--timeout-seconds", min=1.0),
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Write proposed cases without provider inference."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    from pastor_transcript_extractor.sermon_leaf_packs import SOURCE_MATERIAL
    from pastor_transcript_extractor.sermon_listener_directive_review import evaluate_review, write_review
    from pastor_transcript_extractor.sermon_source_material_review import prepare_source_review

    try:
        database = Database(build_paths(base_dir).database, readonly=True)
        packet = prepare_source_review(database, model=model,
                                       probe_cache=output_path.parent / "source-material-probe-cache")
        execution = {"hits": 0, "misses": 0, "provider_requests": 0}
        if not prepare_only:
            packet, execution = evaluate_review(packet, pack=SOURCE_MATERIAL,
                client=_LazyTopicBehaviorClient(model=model, timeout_seconds=timeout_seconds))
        json_path, markdown_path, reused = write_review(output_path, packet,
                                                       title="Source/material bounded review V1")
    except (ValueError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"{'Reused' if reused else 'Wrote'} source/material review: "
                  f"{json_path} and {markdown_path}; cases={len(packet['cases'])}; "
                  f"cache_hits={execution['hits']}; cache_misses={execution['misses']}; "
                  f"provider_requests={execution['provider_requests']}", markup=False)


@analysis_app.command(
    "source-material-stage-gate",
    help="Record or reuse the accepted source/material V1 PASS from frozen evidence; no inference or database reads.",
)
def analysis_source_material_stage_gate(
    output_path: Path = typer.Option(Path("evaluation/sermon-topics/source-material-stage-gate-v1.json"), "--output"),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for review artifacts."),
) -> None:
    output_path = review_artifact_option(output_path, base_dir=base_dir, for_write=True)
    from pastor_transcript_extractor.sermon_source_material_review import build_source_completion, write_source_completion, DEFAULT_SOURCE_REVIEW_OUTPUT

    try:
        report = build_source_completion(review_artifact_option(DEFAULT_SOURCE_REVIEW_OUTPUT, base_dir=base_dir))
        json_path, markdown_path, reused = write_source_completion(output_path, report)
    except (ValueError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"{'Reused' if reused else 'Wrote'} source/material PASS: "
                  f"{json_path} and {markdown_path}; provider_requests=0", markup=False)


@analysis_app.command(
    "g1-feasibility-review",
    help="Run the fixed bounded G1 proposition-binding pilot; no expansion, collection or pastor projection.",
)
def analysis_g1_feasibility_review(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Prepare the fixed source packet without provider calls."),
    check_only: bool = typer.Option(False, "--check-only", help="Check packet integrity without provider calls."),
    revision: str = typer.Option("v1", "--revision", help="Frozen G1 revision: v1 or the single focused v2 refinement."),
    replace_lost_response: bool = typer.Option(False, "--replace-lost-response", help="Approve one replacement for the recorded lost V2 response; cumulative ceiling 38, unchanged cases/questions."),
    stage_gate: bool = typer.Option(False, "--stage-gate", help="Verify and show the closed human G1 feasibility decision without provider calls."),
) -> None:
    from pastor_transcript_extractor import sermon_g1_feasibility_stage_gate as acceptance

    if stage_gate:
        if prepare_only or check_only or replace_lost_response:
            raise typer.BadParameter("--stage-gate cannot be combined with execution/preparation flags")
        try:
            acceptance.show()
        except (ValueError, OSError) as error:
            raise typer.BadParameter(str(error)) from error
        return
    if not prepare_only and not check_only and acceptance.is_closed():
        raise typer.BadParameter("Bounded G1 feasibility is closed PASS. No further provider requests or V3; use --stage-gate for the accepted decision.")
    if replace_lost_response and (revision != "v2" or prepare_only or check_only):
        raise typer.BadParameter("--replace-lost-response requires V2 evaluation")
    if revision == "v1":
        from pastor_transcript_extractor.sermon_g1_feasibility_review import run
    elif revision == "v2":
        from pastor_transcript_extractor.sermon_g1_feasibility_revision import run
    else:
        raise typer.BadParameter("--revision must be v1 or v2")

    if prepare_only and check_only:
        raise typer.BadParameter("Choose at most one of --prepare-only and --check-only")
    try:
        mode = "prepare" if prepare_only else "check" if check_only else "evaluate"
        if replace_lost_response:
            run(mode, replace_lost_response=True)
        else:
            run(mode)
    except (ValueError, OSError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "g2-feasibility-review",
    help="Run the fixed bounded G2 semantic-edge pilot; no broader collection or profile projection.",
)
def analysis_g2_feasibility_review(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Prepare fixed inputs without provider inference."),
    check_only: bool = typer.Option(False, "--check-only", help="Check local proposal integrity without provider inference."),
    revision: str = typer.Option("v1", "--revision", help="Frozen pilot revision: v1 or the single adjudicated v2 cycle."),
) -> None:
    if revision == "v1":
        from pastor_transcript_extractor.sermon_g2_feasibility_review import run
    elif revision == "v2":
        from pastor_transcript_extractor.sermon_g2_feasibility_revision import run
    else:
        raise typer.BadParameter("--revision must be v1 or v2")

    if prepare_only and check_only:
        raise typer.BadParameter("Choose at most one of --prepare-only and --check-only")
    try:
        run("prepare" if prepare_only else "check" if check_only else "evaluate")
    except (ValueError, OSError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command("collector-recall-repair", help="Check or run the bounded provider-free Collector V4 development comparison; no semantic inference.")
def analysis_collector_recall_repair(
    revision: str = typer.Option("v4", "--revision", help="Repair packet revision: v4 (historical ceiling failure) or v4.1 (bounded successor)."),
    check_only: bool = typer.Option(False, "--check-only", help="Read-only verification of repair code, authority and frozen diagnostic inputs."),
    run_development: bool = typer.Option(False, "--run-development", help="Run only the three retired Fresh V1 sources as development diagnostics; no providers."),
    approve_input: str | None = typer.Option(None, "--approve-input", help="Exact prepared repair fingerprint required with --run-development."),
    prepare_confirmation: bool = typer.Option(False, "--prepare-confirmation", help="After development review, select a new metadata-only fresh manifest; no confirmation execution."),
    approve_development_result: str | None = typer.Option(None, "--approve-development-result", help="Reviewed development result fingerprint required for fresh source selection."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for source artifacts and runtime results."),
) -> None:
    if revision == "v4.1":
        from pastor_transcript_extractor import collector_recall_repair_v4_1 as repair
    elif revision == "v4":
        from pastor_transcript_extractor import collector_recall_repair as repair
    else:
        raise typer.BadParameter("Revision must be v4 or v4.1")
    if (sum((check_only,run_development,prepare_confirmation))>1
            or bool(approve_input)!=run_development
            or bool(approve_development_result)!=prepare_confirmation):
        raise typer.BadParameter("Choose one mode; execution/selection requires its exact fingerprint")
    try:
        if run_development:
            if revision == "v4":
                raise ValueError("Initial V4 stopped at its source ceiling. Use --revision v4.1 and its new prepared fingerprint; the ceiling is unchanged.")
            result=repair.run_development(base_dir,approve_input)
            console.print(repair.render(result),markup=False)
            result_name = "results-v4.1.json" if revision == "v4.1" else "results-v4.json"
            console.print(f"Results: {repair.directory(base_dir) / result['repair_input_fingerprint'] / result_name}",markup=False)
            console.print(f"Development result fingerprint: {result['content_fingerprint']}",markup=False)
        elif prepare_confirmation:
            manifest=repair.prepare_confirmation(base_dir,approve_development_result)
            console.print(f"Fresh confirmation manifest prepared: {manifest['content_fingerprint']}; no discovery, references or providers.",markup=False)
        else:
            packet,review=repair.verify(base_dir)
            console.print(f"Collector {revision} repair verified: {packet['content_fingerprint']}; development only, provider_requests=0.",markup=False)
            if revision == "v4.1":
                sizes=repair.size_preflight(review)
                for size in sizes:
                    console.print(f"Source {size['video_id']}: {size['sentence_nodes']} nodes; G2/G3 bound {size['G2_G3_upper_bound']} / 12000.",markup=False)
                console.print(f"Aggregate G2/G3 bound: {sum(s['G2_G3_upper_bound'] for s in sizes)} / 20000; no candidate generation.",markup=False)
            review_name = "CEILING-REPAIR-v4.1.md" if revision == "v4.1" else "IMPLEMENTATION-REVIEW.md"
            console.print(f"Review: {repair.HERE / review_name}",markup=False)
    except (ValueError,OSError,KeyError,RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "fresh-discovery-readiness",
    help="Prepare or verify the authorized bounded fresh-source discovery packet; no provider execution.",
)
def analysis_fresh_discovery_readiness(
    revision: str = typer.Option("v1", "--revision", help="Fresh-source packet revision: v1 historical, v2 frozen V4.1, or v3 frozen bounded-source-unit repair."),
    select_sources: bool = typer.Option(False, "--select-sources", help="With V3 only, seal metadata-only primary/reserve selection; existing selection is reused."),
    include_reserve: bool = typer.Option(False, "--include-reserve", help="With V2/V3 --source-preview only, prepare the technical reserve for source validation."),
    check_only: bool = typer.Option(False, "--check-only", help="Verify the prepared proposal only; this workflow has no evaluation execution mode."),
    source_preview: bool = typer.Option(False, "--source-preview", help="Prepare the authorized three normalized source snapshots for boundary validation; no discovery or providers."),
    freeze_inventory: bool = typer.Option(False, "--freeze-inventory", help="Freeze source-only candidates/envelopes/queue before any reference census; no providers."),
    prepare_packet: bool = typer.Option(False, "--prepare-packet", help="Match the frozen census against the sealed natural inventory and materialize exact semantic preflight; no providers."),
    verify_preparation: bool = typer.Option(False, "--verify-preparation", help="Read-only verification of the completed source census, frozen results and exact request packet; no discovery or providers."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application directory containing the source metadata database."),
) -> None:
    from pastor_transcript_extractor import fresh_discovery_readiness as review

    try:
        if revision not in {"v1","v2","v3"}:
            raise ValueError("Revision must be v1, v2 or v3")
        if select_sources and revision!="v3":
            raise ValueError("--select-sources requires --revision v3")
        if include_reserve and (revision not in {"v2","v3"} or not source_preview):
            raise ValueError("--include-reserve requires --revision v2 or v3 --source-preview")
        if sum((select_sources,check_only,source_preview,freeze_inventory,prepare_packet,verify_preparation))>1:
            raise ValueError("Choose one provider-free mode")
        if revision == "v3":
            from pastor_transcript_extractor import fresh_discovery_confirmation_v3 as confirmation
            if select_sources:
                manifest=confirmation.select_sources(base_dir)
                console.print(f"Sealed V3 metadata-only selection: {manifest['content_fingerprint']}; no discovery or providers.",markup=False)
            elif source_preview:
                ids=confirmation.preview(base_dir,include_reserve)
                console.print(f"Prepared V3 source previews: {ids}; no discovery or providers.",markup=False)
            elif freeze_inventory:
                console.print("Freezing V3 source-only candidates, envelopes and request shapes; no providers. Candidate/match counts remain hidden until the independent census is sealed.",markup=False)
                fingerprint=confirmation.freeze(base_dir)
                console.print(f"Frozen V3 source-only inventory: {fingerprint}; provider_requests=0. No candidate/match counts displayed before independent census.",markup=False)
            elif prepare_packet or verify_preparation:
                from pastor_transcript_extractor import fresh_discovery_confirmation_v3_results as results
                value=results.prepare(base_dir) if prepare_packet else results.verify_review(base_dir)
                console.print(f"V3 source-only result: {value.get('recommendation',value.get('verdict'))}; provider_requests=0; no semantic execution authorized.",markup=False)
                console.print(f"Fingerprint: {value['content_fingerprint']}",markup=False)
                console.print(f"Review: {confirmation.HERE / 'SOURCE-REVIEW-v3.md'}",markup=False)
            else:
                manifest,_=confirmation.verify(base_dir)
                console.print(f"V3 preparation verified: {manifest['content_fingerprint']}; provider_requests=0.",markup=False)
                try:
                    sources,_=confirmation.validated_sources(base_dir)
                except FileNotFoundError:
                    console.print("Technical source validation pending; no inventory execution.",markup=False)
                else:
                    sizes=confirmation.size_preflight(sources)
                    console.print(f"Source-unit structural bounds verified for {len(sizes)} sources; no candidate generation.",markup=False)
            return
        if revision == "v2":
            from pastor_transcript_extractor import fresh_discovery_confirmation as confirmation
            if source_preview:
                ids=confirmation.preview(base_dir,include_reserve)
                console.print(f"Prepared V2 source previews: {ids}; provider_requests=0.",markup=False)
            elif freeze_inventory:
                fingerprint=confirmation.freeze(base_dir)
                console.print(f"Frozen V2 natural inventory: {fingerprint}; provider_requests=0. No candidate/match results displayed before census.",markup=False)
            elif prepare_packet or verify_preparation:
                from pastor_transcript_extractor import fresh_discovery_confirmation_results as results
                value=results.prepare(base_dir) if prepare_packet else results.verify_review(base_dir)
                console.print(f"Fresh V2 source-only recommendation: {value.get('verdict',value.get('recommendation'))}; provider_requests=0. No provider execution authorized.",markup=False)
                if prepare_packet:
                    console.print(f"Results fingerprint: {value['content_fingerprint']}",markup=False)
                    console.print(f"Results: {confirmation.directory(base_dir) / 'results-v2.json'}",markup=False)
                else:
                    console.print(f"Review: {confirmation.HERE / 'PREPARATION-REVIEW.md'}",markup=False)
            else:
                manifest,_=confirmation.verify(base_dir)
                console.print(f"Fresh V2 source/collector bindings verified: {manifest['content_fingerprint']}; provider_requests=0.",markup=False)
            return
        if verify_preparation:
            from pastor_transcript_extractor import fresh_discovery_results as results
            report=results.verify_preparation(base_dir)
            console.print(f"Preparation seals verified; recommendation={report['recommendation']}; provider_requests=0. "
                          "Paid execution, collection and projection remain held.", markup=False)
            console.print(f"Review: {results.HERE / 'PREPARATION-REVIEW.md'}", markup=False)
            return
        if prepare_packet:
            from pastor_transcript_extractor import fresh_discovery_results as results
            report=results.prepare(base_dir)
            console.print(f"Provider-free preparation: {report['verdict']}; {report['queue_units']} queued candidate units / "
                          f"{report['requests']} exact requests, provider_requests=0. Raw semantic execution remains unauthorized.", markup=False)
            console.print(f"Semantic input fingerprint: {report['semantic_input_fingerprint']}", markup=False)
            return
        if source_preview or freeze_inventory:
            from pastor_transcript_extractor import fresh_discovery_preparation as preparation
            value=preparation.preview(base_dir) if source_preview else preparation.freeze(base_dir)
            console.print("Prepared source snapshots." if source_preview else f"Frozen natural inventory: {value['content_fingerprint']}", markup=False)
            console.print("provider_requests=0; references and manual rescues are not discovery inputs.", markup=False)
            return
        plan, manifest = review.verify(base_dir)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print("Fresh discovery proposal verified: 3 primary sermons / 1 technical reserve, distinct non-development "
                  "source channels; provider_requests=0; no discovery evaluation executed.", markup=False)
    console.print(f"Proposal fingerprint: {plan['content_fingerprint']}", markup=False)
    console.print(f"Review: {review.HERE / 'PLAN.md'}", markup=False)


@analysis_app.command(
    "g3-atomic-admission-replay",
    help="Check, replay or verify the authorized provider-free A1 policy panel using existing V4 receipts.",
)
def analysis_g3_atomic_admission_replay(
    check_only: bool = typer.Option(False, "--check-only", help="Verify the fingerprint-bound packet and review authorities without A1 execution or writes."),
    execute: bool = typer.Option(False, "--execute", help="Replay only the authorized 24 cases / 37 existing receipts; zero providers."),
    approve_packet: str | None = typer.Option(None, "--approve-packet", help="Exact A1 replay input fingerprint required for execution."),
    verify_audit: bool = typer.Option(False, "--verify-audit", help="Verify the authored A1 source audit against real export/consumer replay."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Authorized application data directory with existing V4 receipts."),
) -> None:
    from pastor_transcript_extractor import g3_atomic_admission_replay as replay
    from pastor_transcript_extractor.g3_atomic_admission_decision import accepted_decision

    if sum((check_only, execute, verify_audit)) > 1 or (approve_packet and not execute):
        raise typer.BadParameter("Choose one mode; --approve-packet requires --execute")
    try:
        closed = accepted_decision()
        if closed:
            if execute:
                raise ValueError("Brian closed the A1 development panel; further replay is unauthorized")
            console.print("Accepted: bounded A1 atomic-local containment PASS. Development panel closed; "
                          "no replay performed. V4 raw FAIL / containment HOLD unchanged. provider_requests=0.", markup=False)
            return
        if verify_audit:
            report = replay.verify_audit(base_dir)
            console.print(f"Source audit verified: bounded A1 containment {report['recommendation']} recommended; "
                          "Brian's decision pending. V4 raw FAIL / containment HOLD unchanged. provider_requests=0.", markup=False)
        elif execute:
            if not approve_packet:
                raise ValueError("--execute requires exact --approve-packet")
            result = replay.execute(approve_packet, base_dir)
            console.print(f"A1 replay: {result['admitted']} admitted / {result['quarantined']} quarantined; "
                          f"{len(result['unsupported_or_unresolved_admissions'])} unsupported/unresolved; "
                          "provider_requests=0; independent source audit required.", markup=False)
            console.print(f"Results: {replay.output_directory(base_dir) / 'results-a1.json'}", markup=False)
        else:
            packet, _, _, _ = replay.context(base_dir)
            console.print(f"A1 replay packet verified: 24 cases / 37 existing sealed receipts; provider_requests=0. "
                          f"Fingerprint: {packet['content_fingerprint']}", markup=False)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "g3-atomic-admission-review",
    help="Verify the provider-free G3 sufficiency proposal against V4 evidence; no new admission policy execution or writes.",
)
def analysis_g3_atomic_admission_review(
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Authorized application data directory holding the existing V4 receipts."),
) -> None:
    from pastor_transcript_extractor import g3_atomic_admission_review as review
    from pastor_transcript_extractor.g3_atomic_admission_decision import accepted_decision

    try:
        if accepted_decision():
            console.print("Accepted: bounded A1 containment PASS; development-panel work closed. "
                          "No replay performed. provider_requests=0.", markup=False)
            return
        proposal = review.verify(base_dir)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"Proposal verified: {len(proposal['records'])} design assessments; "
                  "R018-current / R053-reported are prospective controls only. provider_requests=0.", markup=False)
    console.print("Historical proposal only; V4 remains raw FAIL / containment HOLD. "
                  "See g3-atomic-admission-replay --check-only for the separate current authorization.", markup=False)
    console.print(f"Review: {review.HERE / 'PROPOSAL.md'}", markup=False)


@analysis_app.command(
    "evidence-supply-boundary-v4-audit",
    help="Verify the receipt-bound V4 source audit and replay admission/consumer paths; no providers or writes.",
)
def analysis_evidence_supply_boundary_v4_audit(
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Authorized application data directory holding the completed V4 receipts."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_boundary_v4_audit as audit

    try:
        report = audit.verify(base_dir)
        accepted = audit.accepted_decision(report)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error
    summary = report['admission_summary']
    console.print(f"Audit verified: {report['audited_cases']} cases / {report['audited_fields']} fields; "
                  f"{summary['admitted']} supported local G2 items; {summary['unsupported_admitted']} unsupported admitted; provider_requests=0.", markup=False)
    console.print("Raw-semantic FAIL; containment HOLD. " +
                  ("Brian accepted both decisions. " if accepted else "Brian's final decisions pending. ") +
                  "No current or reported G3 item admitted; discovery remains closed.", markup=False)
    console.print(f"Review: {audit.HERE / 'source-audit-v4.md'}", markup=False)


@analysis_app.command(
    "evidence-supply-boundary-revalidation",
    help="Check or explicitly execute Brian's authorized fixed 37-request V4 semantic panel; no downstream activation.",
)
def analysis_evidence_supply_boundary_revalidation(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Materialize the authorized source-controlled V4 input without inference."),
    check_only: bool = typer.Option(False, "--check-only", help="Reproduce and verify the V4 packet, sources, questions and bounds."),
    paid_run_preflight: bool = typer.Option(False, "--paid-run-preflight", help="Check frozen/live sources and spending proposal without provider calls or authorization."),
    execute_paid: bool = typer.Option(False, "--execute", help="Brian executes only the authorized fixed V4 panel with its exact approval fingerprint."),
    approve_paid_packet: str | None = typer.Option(None, "--approve-paid-packet", help="Exact authorized V4 fingerprint; grants no source-review or downstream acceptance."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="External application base directory for live-source checks and future runtime files."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_boundary_v4 as panel
    from pastor_transcript_extractor import evidence_supply_boundary_execution as runner

    if sum((prepare_only, check_only, paid_run_preflight, execute_paid)) > 1:
        raise typer.BadParameter("Choose one prepare/check/preflight/execute mode")
    if approve_paid_packet and not execute_paid:
        raise typer.BadParameter("--approve-paid-packet requires --execute")
    if execute_paid and approve_paid_packet != runner.FROZEN_FINGERPRINT:
        raise typer.BadParameter("Execution requires the exact --approve-paid-packet fingerprint")
    try:
        packet = panel.write_packet() if prepare_only else json.loads(panel.INPUT.read_text())
        panel.validate_packet(packet, reproduce=True)
        directory = panel.output_directory(base_dir)
        runner.authorization(packet, base_dir)
        if paid_run_preflight:
            _, ledger, reused = runner.preflight(packet, base_dir)
            console.print(f"Technical preflight PASS; valid cached receipts={len(reused)}; charged attempts={len(ledger['attempts'])}; provider_requests=0.", markup=False)
        console.print(f"V4 packet verified: {len(packet['cases'])} geometries; {len(packet['requests'])} maximum attempts; "
                      f"list-price ceiling ${packet['budget']['maximum_list_price_usd']}; provider_requests=0 during checks.", markup=False)
        console.print(f"Fingerprint: {packet['content_fingerprint']}", markup=False)
        console.print(f"Runtime directory: {directory}", markup=False)
        console.print("Brian authorized this fixed run only. Source oracle and future review witnesses are not accepted. "
                      "Automatic attestation, discovery, collection and projection remain held.", markup=False)
        if execute_paid:
            result = runner.execute(packet, approve_paid_packet, base_dir=base_dir)
            console.print(f"Completed {result['usage']['attempts']} attempts; input tokens={result['usage']['input_tokens']}; "
                          f"list price=${result['actual_list_price_usd']}. Codex source audit and Brian decisions pending.", markup=False)
            console.print(f"Results: {directory / 'results-v4.md'} and results-v4.json", markup=False)
        else:
            console.print(f"Run instructions: {panel.HERE / 'EXECUTION-v4.md'}", markup=False)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "evidence-supply-boundary-repair-proposal",
    help="Verify the provider-free V4 boundary/admission proposal and deterministic design assertions; no repairs or inference.",
)
def analysis_evidence_supply_boundary_repair_proposal() -> None:
    from pastor_transcript_extractor import evidence_supply_boundary_repair_proposal as proposal

    try:
        review = proposal.verify()
        authorization = proposal.load_sealed(proposal.HERE / 'implementation-authorization-v4.json') if (proposal.HERE / 'implementation-authorization-v4.json').exists() else None
        execution_authorized = (proposal.HERE / 'execution-authorization-v4.json').exists()
        if authorization and authorization['proposal_fingerprint'] != review['manifest']['content_fingerprint']:
            raise ValueError("Implementation authorization belongs to another proposal")
    except (ValueError, OSError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"V4 proposal verified: {review['context_exhibits']} source-context exhibits; "
                  f"{review['forward_checks']} forward checks; {review['specification_assertions']} design assertions.", markup=False)
    authority_text = "Implementation authorized; Brian separately authorized the exact 37-request V4 panel." if execution_authorized else "Brian authorized narrow implementation and packet preparation; semantic execution remains held." if authorization else "Proposal only; no implementation authorization."
    console.print("Brian accepted V3 boundary-integrity FAIL. " + authority_text +
                  " Automatic attestation, discovery, collection and projection remain held.", markup=False)
    console.print(f"Review: {proposal.HERE / 'PROPOSAL.md'}", markup=False)


@analysis_app.command(
    "evidence-supply-boundary-audit",
    help="Verify the authored V3 source audit against frozen cases and sealed local receipts; no provider calls.",
)
def analysis_evidence_supply_boundary_audit(
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory holding the completed V3 panel receipts."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_boundary_audit as audit

    try:
        report = audit.verify(base_dir)
        accepted = audit.accepted_decision(report)
    except (ValueError, OSError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"Audit verified: {report['audited_cases']} cases; {report['audited_fields']} fields; "
                  f"{report['prepared_differences']} frozen differences; provider_requests=0.", markup=False)
    decision_text = "Brian accepted boundary-integrity FAIL; gate closed." if accepted else "Brian decision pending."
    console.print("FAIL under frozen semantics and the containment standard. " + decision_text +
                  " Discovery, collection and projection remain held.", markup=False)
    console.print(f"Review: {audit.AUDIT.with_suffix('.md')}", markup=False)


@analysis_app.command(
    "evidence-supply-boundary-validation",
    help="Prepare/check or explicitly execute the authorized small V3 semantic boundary panel; no discovery/full-source rerun.",
)
def analysis_evidence_supply_boundary_validation(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Write the source-controlled fixed 21-case input and review packet without inference."),
    check_only: bool = typer.Option(False, "--check-only", help="Verify frozen source, case, question and spending identities without inference."),
    paid_run_preflight: bool = typer.Option(False, "--paid-run-preflight", help="Verify live six-source snapshots and the small-panel receipt ledger without provider calls."),
    execute_paid: bool = typer.Option(False, "--execute", help="Brian executes only the fixed small panel with its exact approval fingerprint."),
    approve_paid_packet: str | None = typer.Option(None, "--approve-paid-packet", help="Exact small-panel fingerprint; no full-source rerun or downstream authorization."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for runtime results, ledger and receipts, outside the repository."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_boundary_validation as panel

    if sum((prepare_only,check_only,paid_run_preflight,execute_paid))>1:
        raise typer.BadParameter("Choose one preparation/check/preflight/execution mode")
    if approve_paid_packet and not execute_paid:
        raise typer.BadParameter("--approve-paid-packet requires --execute")
    if execute_paid and not approve_paid_packet:
        raise typer.BadParameter("Execution requires the exact --approve-paid-packet fingerprint")
    try:
        if prepare_only:
            packet=panel.build_packet();panel.write_packet(packet)
        else:
            packet=json.loads(panel.INPUT.read_text());panel.validate_packet(packet)
        directory=panel.output_directory(base_dir)
        if execute_paid and approve_paid_packet!=packet['content_fingerprint']:
            raise ValueError("Wrong small-panel approval fingerprint; no provider calls")
        if paid_run_preflight or execute_paid:
            original=json.loads((panel.frozen.HERE/'input-v2.json').read_text())
            panel.frozen.live_check(original,build_paths(base_dir).root)
            _,reused=panel.read_cache(packet,directory)
            console.print(f"Technical preflight PASS; valid cached replies={len(reused)}; provider_requests=0 during preflight.",markup=False)
        console.print(f"Boundary panel: {len(packet['cases'])} cases; {len(packet['requests'])} maximum attempts; list-price ceiling ${packet['budget']['maximum_list_price_usd']}; model={packet['model']}.",markup=False)
        console.print(f"Runtime directory: {directory}",markup=False)
        if execute_paid:
            report=panel.execute(packet,approve_paid_packet,base_dir=base_dir)
            console.print(f"Completed {report['usage']['attempts']} panel requests; list-price cost ${report['actual_list_price_usd']}. Source audit and Brian decision pending.",markup=False)
            console.print(f"Results: {directory / 'results-v3.md'} and results-v3.json",markup=False)
        else:
            console.print("No provider calls. Semantic boundary integrity is unestablished; discovery, collection and projection remain held.",markup=False)
    except (ValueError,OSError,KeyError,RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "evidence-supply-collector-design",
    help="Prepare/check the source-only collector geometry revision on the same six frozen sources; no provider execution.",
)
def analysis_evidence_supply_collector_design(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Materialize the authorized provider-free collector design and representation diagnostics."),
    check_only: bool = typer.Option(False, "--check-only", help="Reproduce and verify the frozen source-only proposal without model inference."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_collector_design as design

    if prepare_only and check_only:
        raise typer.BadParameter("Choose --prepare-only or --check-only")
    try:
        if prepare_only:
            packet=design.build_packet();design.write_packet(packet)
        else:
            packet=json.loads((design.HERE/'design-v3.json').read_text());design.validate_packet(packet)
    except (ValueError, OSError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error
    console.print(f"Collector design V3: {packet['candidate_count']} source-only G2/G3 candidates; "
                  f"linear bound {packet['bound']}; six unchanged sources; provider_requests=0.", markup=False)
    console.print("Factory representation is separate from discovery and semantic validation. "
                  "G1/G2/G3 contracts, provider rerun, collection and projection remain held.", markup=False)
    console.print(f"Proposal: {design.HERE / 'PROPOSAL.md'}", markup=False)


@analysis_app.command(
    "evidence-supply-source-audit",
    help="Verify the authored V2 focal source audit and stage-gate recommendation without provider calls.",
)
def analysis_evidence_supply_source_audit(
    write_reports: bool = typer.Option(False, "--write-reports", help="Render Markdown and JSON stage-gate reports from the verified authored audit."),
) -> None:
    from pastor_transcript_extractor import evidence_supply_source_audit as audit

    try:
        report = audit.load_review()
        accepted = audit.accepted_decision(report)
        if write_reports:
            audit.write_reports(report)
    except (ValueError, OSError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error
    economics = report["usable_evidence"]
    console.print(f"Verified V2 source audit: {report['audited_focal_checks']} focal checks; "
                  f"{report['requested_nonmatching_checks']} non-matching checks classified; "
                  f"{economics['audited_focal_subset_unique_items']} audited-subset positive items.", markup=False)
    decision_text = "Brian accepted this FAIL; V2 readiness gate closed." if accepted else "Brian decision pending."
    console.print("Collection readiness FAIL; supplied local evidence PARTIAL; " + decision_text + " "
                  "Verification success is not a readiness PASS. No provider calls or downstream activation.", markup=False)
    console.print(f"Audit: {audit.AUDIT}; whole-run usable count/unit cost remain unestablished.", markup=False)


@analysis_app.command(
    "evidence-supply-review",
    help="Prepare/check the fixed provider-free evidence-supply packet; paid execution remains blocked.",
)
def analysis_evidence_supply_review(
    revision: str = typer.Option("v1", "--revision", help="Frozen supply packet revision: v1 or provider-free prepared v2."),
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Materialize the frozen source/reference packet without inference."),
    check_only: bool = typer.Option(False, "--check-only", help="Check the frozen packet without writing reports or calling providers."),
    paid_run_preflight: bool = typer.Option(False, "--paid-run-preflight", help="Show concrete paid-proposal blockers; exits nonzero while execution is held."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Optionally verify freshness of exactly six live sources/membership decisions read-only."),
    output_dir: Path | None = typer.Option(None, "--output-dir", help="Markdown/JSON packet destination; defaults to the selected revision."),
    execute_paid: bool = typer.Option(False, "--execute", help="Reserved for Brian's separately approved fixed V2 run; requires exact packet approval key."),
    approve_paid_packet: str | None = typer.Option(None, "--approve-paid-packet", help="Explicit approval of this exact V2 diagnostic packet and spending ceiling; not collection activation."),
) -> None:
    if revision not in {"v1", "v2"}:
        raise typer.BadParameter("--revision must be v1 or v2")
    if revision == "v2":
        from pastor_transcript_extractor import evidence_supply_revision as v2

        if sum((prepare_only, check_only, paid_run_preflight, execute_paid)) > 1:
            raise typer.BadParameter("Choose one preparation/check/preflight/execution mode")
        if approve_paid_packet is not None and not execute_paid:
            raise typer.BadParameter("--approve-paid-packet requires --execute")
        if execute_paid and not approve_paid_packet:
            raise typer.BadParameter("Paid execution is held; Brian must separately approve the exact packet with --approve-paid-packet")
        if execute_paid and (v2.RESULTS / "acceptance-decision-v2.json").exists():
            raise typer.BadParameter("Evidence Supply V2 readiness is closed FAIL. No provider rerun is authorized; use pte analysis evidence-supply-collector-design --check-only.")
        destination = output_dir or v2.HERE
        try:
            if prepare_only:
                packet, requests = v2.build_packet()
                v2.write_packet(packet, destination)
            else:
                packet = json.loads((destination / "input-v2.json").read_text())
                requests = v2.validate_packet(packet)
            live_base = base_dir
            if (paid_run_preflight or execute_paid) and live_base is None:
                first = json.loads((v2.ROOT / packet["source_snapshot_paths"][0]).read_text())
                live_base = Path(first["source_path"].split("/pastors/", 1)[0])
            if live_base is not None:
                v2.live_check(packet, live_base)
            console.print(f"V2 supply: 6 sources; {packet['reference_count']} exact focal checks; "
                          f"{len(packet['candidate_manifest'])} candidates; {len(packet['request_manifest'])} maximum attempts; "
                          f"list-price ceiling ${packet['budget']['maximum_list_price_usd']}; provider_requests=0 during preparation", markup=False)
            console.print("No source-level truncation. Exact discovery misses remain disclosed. G1/G2/G3 tuning, collection activation and projection remain held.", markup=False)
            if paid_run_preflight:
                console.print("Technical preflight PASS; this makes no provider requests and grants no paid authorization.", markup=False)
            if execute_paid:
                report = v2.execute(packet, requests, approval_key=approve_paid_packet)
                console.print(f"Wrote bounded results to {v2.RESULTS}; status={report['status']}", markup=False)
        except (ValueError, OSError, RuntimeError, KeyError) as error:
            raise typer.BadParameter(str(error)) from error
        return
    if execute_paid or approve_paid_packet:
        raise typer.BadParameter("V1 execution remains blocked; only a separately approved V2 packet can execute")
    from pastor_transcript_extractor.evidence_supply_review import (
        build_packet, validate_packet, verify_live_sources, write_packet,
    )

    if sum((prepare_only, check_only, paid_run_preflight)) > 1:
        raise typer.BadParameter("Choose only one preparation/check/preflight mode")
    try:
        output_dir = output_dir or Path("docs/review-proposals/evidence-supply-readiness-v1")
        path = output_dir / "input-v1.json"
        if prepare_only:
            packet = build_packet()
        else:
            if not path.is_file():
                raise ValueError("Prepared packet missing; use --prepare-only")
            packet = json.loads(path.read_text())
            validate_packet(packet)
            if packet != build_packet():
                raise ValueError("Frozen packet no longer reproduces; preserve V1 and version changes")
        if base_dir is not None:
            verify_live_sources(packet, base_dir)
        if prepare_only:
            write_packet(packet, output_dir)
        console.print(f"Evidence supply: {len(packet['sources'])} sources; "
                      f"{len(packet['references']['rows'])} reference/control episodes; "
                      f"{len(packet['candidates'])} lexical target candidates; provider_requests=0", markup=False)
        console.print("Packet integrity PASS; semantic/whole-sermon readiness unestablished; paid execution BLOCKED.", markup=False)
        if paid_run_preflight:
            blockers = packet["execution_preflight"]["blockers"]
            for blocker in blockers:
                console.print("- " + blocker.replace("_", " "), markup=False)
            raise ValueError("Paid execution blocked before provider construction; no paid runtime or authorization exists")
    except (ValueError, OSError, RuntimeError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "profile-evidence-check",
    help="Check the shared evidence/field review packet locally; no provider calls or profile projection.",
)
def analysis_profile_evidence_check() -> None:
    import subprocess
    import sys

    packet_dir = Path(__file__).resolve().parents[4] / "docs/review-proposals/profile-evidence-v1"
    checker = packet_dir / "check_packet.py"
    if not checker.is_file():
        raise typer.BadParameter("The profile evidence review packet requires the repository checkout.")
    result = subprocess.run(
        [sys.executable, str(checker)], capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise typer.BadParameter(result.stderr.strip() or result.stdout.strip() or "Packet integrity check failed.")
    console.print(result.stdout.strip(), markup=False)


@analysis_app.command(
    "observed-profile-review",
    help="Render and check the 17 supplied-passage consumer cases; no inference, collection or pastor projection.",
)
def analysis_observed_profile_review(
    case_id: str = typer.Option("A01", "--case", help="Case to preview in the terminal; all 17 are checked and included in the report."),
    output_dir: Path | None = typer.Option(None, "--output-dir", help="Directory for the Markdown partial views and JSON acceptance results."),
    check_only: bool = typer.Option(False, "--check-only", help="Check consumer acceptance without writing reports."),
) -> None:
    from pastor_transcript_extractor.observed_profile_review import (
        DEFAULT_OUTPUT, build_review, console_preview, write_review,
    )

    try:
        report = build_review()
        preview = console_preview(report, case_id)
        console.print(
            f"Consumer invariants: {report['invariant_passes']}/{report['case_count']}; "
            f"exact frozen state/link matches: {report['exact_oracle_matches']}/{report['case_count']}; "
            "provider_requests=0", markup=False,
        )
        for case in report["cases"]:
            outcome = case["acceptance"]
            if outcome["oracle_differences"]:
                console.print(f"{case['case_id']}: frozen expectation differences: " + json.dumps(outcome["oracle_differences"]), markup=False)
        if report["invariant_passes"] != report["case_count"]:
            raise ValueError("Consumer contract invariants failed; no accepted profile report was written.")
        if not check_only:
            json_path, markdown_path = write_review(report, output_dir or DEFAULT_OUTPUT)
            console.print(f"Wrote {markdown_path} and {json_path}", markup=False)
            console.print(preview, markup=False)
        console.print("State/link differences remain disclosed for review. Prose usefulness requires human review; all collection/projection/scoring holds remain.", markup=False)
    except (ValueError, OSError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command(
    "g3-feasibility-review",
    help="Run the fixed bounded G3 address pilot; no collection, projection or scoring.",
)
def analysis_g3_feasibility_review(
    prepare_only: bool = typer.Option(False, "--prepare-only", help="Prepare fixed inputs without provider inference."),
    check_only: bool = typer.Option(False, "--check-only", help="Check proposal integrity without provider inference."),
    revision: str = typer.Option("v1", "--revision", help="Frozen G3 revision: v1 or the narrow binding revision v2."),
) -> None:
    if revision == "v1":
        from pastor_transcript_extractor.sermon_g3_feasibility_review import run
    elif revision == "v2":
        from pastor_transcript_extractor.sermon_g3_feasibility_revision import run
    else:
        raise typer.BadParameter("--revision must be v1 or v2")

    if prepare_only and check_only:
        raise typer.BadParameter("Choose at most one of --prepare-only and --check-only")
    try:
        run("prepare" if prepare_only else "check" if check_only else "evaluate")
    except (ValueError, OSError, RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command("source-unit-repair", help="Verify or run the bounded provider-free source-unit development repair on retired Fresh V2 sources.")
def analysis_source_unit_repair(
    check_only: bool = typer.Option(False, "--check-only", help="Verify fingerprints and cheap source-unit size bounds; no candidate evaluation."),
    verify_review: bool = typer.Option(False, "--verify-review", help="Read-only verification of the authored source audit; no collector replay or source selection."),
    run_development: bool = typer.Option(False, "--run-development", help="Materialize natural candidates and compare unchanged retired Fresh V2 references; no providers."),
    approve_input: str | None = typer.Option(None, "--approve-input", help="Exact prepared input fingerprint required for development execution."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory."),
) -> None:
    from pastor_transcript_extractor import source_unit_repair as repair
    if sum((check_only,run_development,verify_review))>1 or bool(approve_input)!=run_development:
        raise typer.BadParameter("Choose one mode; development requires its exact input fingerprint")
    try:
        if verify_review:
            from pastor_transcript_extractor import source_unit_repair_audit as audit
            review=audit.verify_review(base_dir)
            console.print(f"Source-unit audit verified: {review['content_fingerprint']}; recommendation={review['recommendation']}; no replay or providers.",markup=False)
            console.print(f"Review: {audit.HERE / 'SOURCE-AUDIT-v1.md'}",markup=False)
        elif run_development:
            result=repair.run_development(base_dir,approve_input)
            console.print(repair.render(result),markup=False)
            console.print(f"Results: {repair.directory(base_dir) / result['repair_input_fingerprint'] / 'results-v1.json'}",markup=False)
        else:
            packet,review=repair.verify(base_dir)
            sizes=repair.size_preflight(review)
            console.print(f"Source-unit repair verified: {packet['content_fingerprint']}; provider_requests=0; no discovery executed.",markup=False)
            for size in sizes:
                console.print(f"Source {size['video_id']}: {size['unit_nodes']} units; G2/G3 bound {size['G2_G3_upper_bound']} / 12000.",markup=False)
            console.print(f"Aggregate bound: {sum(r['G2_G3_upper_bound'] for r in sizes)} / 20000.",markup=False)
    except (ValueError,OSError,KeyError,RuntimeError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command("collector-retrieval-design", help="Verify the provider-free G2/G3 retrieval design proposal; no implementation, model loading or evaluation.")
def analysis_collector_retrieval_design(
    check_only: bool = typer.Option(False, "--check-only", help="Read-only verification of proposal authority, hashes, baseline pins and proposed candidate bounds."),
) -> None:
    from pastor_transcript_extractor import collector_retrieval_design as design
    try:
        plan, packet = design.verify()
        console.print(f"Collector retrieval design: PROPOSAL_ONLY; provider_requests=0; implementation/execution unauthorized. Fingerprint: {packet['content_fingerprint']}", markup=False)
        console.print(f"Review: {design.HERE / 'PROPOSAL.md'}", markup=False)
    except (ValueError, OSError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command("collector-retrieval", help="Verify/preflight the bounded G2/G3 implementation; model acquisition and development execution need separate authorization.")
def analysis_collector_retrieval(
    check_only: bool = typer.Option(False, "--check-only", help="Verify implementation authority, artifact manifest and pinned files without model loading."),
    verify_audit: bool = typer.Option(False, "--verify-audit", help="Verify sealed development source-audit bindings; no model loading or evaluation."),
    preflight: bool = typer.Option(False, "--preflight", help="Source identity and structural unit/resource upper bounds only; no candidate generation or model loading."),
    acquire_model: bool = typer.Option(False, "--acquire-model", help="Acquire only locked model artifacts, after separate fingerprint-bound authorization."),
    run_development: bool = typer.Option(False, "--run-development", help="Run only the sealed retired-source development packet, after separate authorization; never providers."),
    approve_input: str | None = typer.Option(None, "--approve-input", help="Exact prepared fingerprint, required for separately authorized acquisition/development."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for future locked artifacts, checkpoints and results."),
) -> None:
    from pastor_transcript_extractor import collector_retrieval_workflow as workflow
    if sum((check_only,verify_audit,preflight,acquire_model,run_development))>1 or bool(approve_input)!=bool(acquire_model or run_development):
        raise typer.BadParameter("Choose one mode; acquisition/development requires its exact fingerprint and separate authorization")
    try:
        packet=workflow.verify()
        if verify_audit:
            from pastor_transcript_extractor import collector_retrieval_audit as audit
            review=audit.verify(base_dir)
            console.print(f"Development source audit: {review['recommendation']}; fingerprint={review['content_fingerprint']}; provider_requests=0.",markup=False)
            console.print(f"Review: {workflow.HERE / 'DEVELOPMENT-SOURCE-AUDIT.md'}",markup=False)
            return
        elif preflight:
            rows=workflow.preflight(packet)
            for row in rows:
                console.print(f"Source {row['video_id']}: {row['unit_count']} frozen units; G2/G3 bound {row['G2_G3_max']}; comparisons <= {row['comparisons_max']}; encoded tokens <= {row['encoded_tokens_max']}.", markup=False)
            console.print("Structural preflight only; no candidates, matching, model load or provider requests.", markup=False)
        elif acquire_model:
            console.print(f"Locked model files verified: {workflow.acquire_model(base_dir,approve_input)}", markup=False)
        elif run_development:
            result=workflow.run_development(base_dir,approve_input)
            console.print(f"Development diagnostic complete: {result['content_fingerprint']}; provider_requests=0. Codex source audit is next.", markup=False)
        else:
            state="separately held"
            if workflow.EXECUTION.exists():
                workflow.require_execution(packet,packet['content_fingerprint'],'development_execution_authorized')
                state="authorized for the exact one-attempt development scope; no execution in this check"
            console.print(f"Bounded implementation verified: {packet['content_fingerprint']}; runtime/model/development: {state}; provider_requests=0.", markup=False)
        console.print(f"Review: {workflow.HERE / 'IMPLEMENTATION-REVIEW.md'}", markup=False)
    except (ValueError,OSError,KeyError,RuntimeError,ImportError) as error:
        raise typer.BadParameter(str(error)) from error


@analysis_app.command("collector-retrieval-repair", help="Verify the prospective V1.1 repair and bounded rerun packet. Execution requires separate authorization.")
def analysis_collector_retrieval_repair(
    check_only: bool = typer.Option(False, "--check-only", help="Verify V1.1 implementation and unchanged baseline pins; no model loading."),
    preflight: bool = typer.Option(False, "--preflight", help="Verify source hashes and structural resource bounds only; no candidates or encoder."),
    run_development: bool = typer.Option(False, "--run-development", help="Execute the exact retired-source V1.1 packet only after separate authorization."),
    approve_input: str | None = typer.Option(None, "--approve-input", help="Exact V1.1 input fingerprint; does not itself grant authorization."),
    base_dir: Path | None = typer.Option(None, "--base-dir", help="Application data directory for sealed V1.1 outputs; reuses the locked V1 model cache."),
) -> None:
    from pastor_transcript_extractor import collector_retrieval_workflow_v1_1 as workflow
    if sum((check_only,preflight,run_development))>1 or bool(approve_input)!=bool(run_development):
        raise typer.BadParameter("Choose one mode; execution requires exact input and separate authorization")
    try:
        packet=workflow.verify()
        if preflight:
            for row in workflow.preflight(packet):
                console.print(f"Source {row['video_id']}: {row['unit_count']} frozen units; G2/G3 <= {row['G2_G3_max']}; comparisons <= {row['comparisons_max']}; tokens <= {row['encoded_tokens_max']}.",markup=False)
        elif run_development:
            result=workflow.run_development(base_dir,approve_input)
            console.print(f"V1.1 developmental diagnostics: {result['content_fingerprint']}; provider_requests=0. Source audit required.",markup=False)
        else:
            console.print(f"V1.1 implementation verified; input={packet['content_fingerprint']}; execution HELD; provider_requests=0.",markup=False)
        console.print(f"Review: {workflow.HERE / 'IMPLEMENTATION-REVIEW.md'}",markup=False)
    except (ValueError,OSError,KeyError,RuntimeError,ImportError) as error:
        raise typer.BadParameter(str(error)) from error
