from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pastor_transcript_extractor import jev_transport
from pastor_transcript_extractor.artifact_namespace import resolve_video_artifact_paths
from pastor_transcript_extractor.caption_normalization import (
    should_normalize_rolling_captions,
)
from pastor_transcript_extractor.config import AppPaths, build_video_artifact_paths_at_root
from pastor_transcript_extractor.disposition import REVIEW_REQUIRED, build_final_disposition
from pastor_transcript_extractor.identity import (
    record_neutral_speaker_evidence,
    record_shadow_identity_assessment,
)
from pastor_transcript_extractor.identity_boundary_review import (
    apply_identity_boundary_review,
)
from pastor_transcript_extractor.local_llm import LocalLlmClient
from pastor_transcript_extractor.media_artifacts import (
    get_registered_normalized_media_artifact,
)
from pastor_transcript_extractor.models import ExtractionResult, TranscriptArtifact, TranscriptSegment, TranscriptSegmentLabel, TranscriptSourceKind, Video, VideoStatus
from pastor_transcript_extractor.recording_verifier import (
    ARTIFACT_SCHEMA_VERSION as RECORDING_VERIFIER_SCHEMA_VERSION,
    OllamaRecordingVerifierRunner,
    POLICY_VERSION as RECORDING_VERIFIER_POLICY_VERSION,
    PROMPT_VERSION as RECORDING_VERIFIER_PROMPT_VERSION,
    RecordingVerifierRunner,
    verify_recording,
)
from pastor_transcript_extractor.recording_verifier_typesafe import (
    TypeSafeProductionRecordingVerifier,
)
from pastor_transcript_extractor.sermon_classifier_typesafe import (
    BLOCK_BUILDER_VERSION as TYPESAFE_BLOCK_BUILDER_VERSION,
    COARSE_DISCOVERY_VERSION as TYPESAFE_COARSE_DISCOVERY_VERSION,
    FINE_COMPONENT_VERSION as TYPESAFE_FINE_COMPONENT_VERSION,
    QUESTION_SET_VERSION as TYPESAFE_CLASSIFIER_PROMPT_VERSION,
    SERMON_ROLES as TYPESAFE_SERMON_ROLES,
    SEARCH_ALGORITHM_VERSION as TYPESAFE_SEARCH_ALGORITHM_VERSION,
)
from pastor_transcript_extractor.sermon_salvation_relationships import (
    refresh_salvation_relationship_projection,
)
from pastor_transcript_extractor.sermon_topics import (
    refresh_topic_analysis_projection,
)
from pastor_transcript_extractor.sermon_detection import GuestSpeakerFlags, SermonWindowResult, detect_guest_speaker_flags, detect_sermon_window
from pastor_transcript_extractor.segmentation import SegmentDraft, segment_transcript
from pastor_transcript_extractor.sermon_classification import (
    BLOCK_BUILDER_VERSION,
    COARSE_DISCOVERY_VERSION,
    CONFIDENCE_POLICY_VERSION,
    FINE_COMPONENT_VERSION,
    HybridSermonResult,
    SEARCH_ALGORITHM_VERSION,
    classify_sermon_content_adaptive,
)
from pastor_transcript_extractor.storage import Database
from pastor_transcript_extractor.transcript_canonicalization import (
    ensure_canonical_transcript_for_video,
)


WINDOW_ARBITRATION_POLICY_VERSION = "verified_semantic_continuity_v6"
MAX_BOUNDED_PRECISION_NUDGE_FRACTION = 0.05
MAX_BOUNDED_PRECISION_NUDGE_SECONDS = 180.0


@dataclass(frozen=True, slots=True)
class ExtractionRunResult:
    extraction_result: ExtractionResult
    segments_path: Path
    proposed_text_path: Path
    proposed_json_path: Path
    segment_count: int


@dataclass(frozen=True, slots=True)
class ReclassificationRunResult:
    proposed_json_path: Path
    classification_path: Path
    confidence_tier: str
    retained_segment_count: int
    reused: bool
    disposition_status: str = "unknown"
    cache_hits: int = 0
    cache_misses: int = 0
    recording_verifier_decision: str | None = None
    recording_verifier_cache_hit: bool = False


def _record_speaker_evidence_safely(
    database: Database,
    app_paths: AppPaths,
    *,
    video: Any,
    pastor: Any,
    extraction_result: ExtractionResult,
    content_disposition: dict[str, Any],
) -> None:
    """Persist neutral speaker evidence without making it a content-path dependency."""
    if (
        not isinstance(getattr(video, "id", None), int)
        or not isinstance(getattr(extraction_result, "id", None), int)
    ):
        return
    try:
        normalized_audio_artifact = get_registered_normalized_media_artifact(
            database,
            video.id,
            require_isolated_sermon=False,
        )
        if isinstance(getattr(pastor, "id", None), int):
            record_shadow_identity_assessment(
                database,
                app_paths,
                video=video,
                pastor=pastor,
                extraction_result=extraction_result,
                content_disposition=content_disposition,
                normalized_audio_artifact=normalized_audio_artifact,
            )
        else:
            record_neutral_speaker_evidence(
                database,
                app_paths,
                video=video,
                extraction_result=extraction_result,
                normalized_audio_artifact=normalized_audio_artifact,
            )
    except Exception as error:  # pragma: no cover - defensive production isolation
        warnings.warn(
            f"Speaker evidence persistence failed for video {video.id}: {error}",
            RuntimeWarning,
            stacklevel=2,
        )


def _typesafe_first_attempt(result: HybridSermonResult) -> dict[str, Any]:
    search = result.search if isinstance(result.search, dict) else {}
    semantic_analysis = search.get("semantic_analysis")
    semantic_analysis = (
        semantic_analysis if isinstance(semantic_analysis, dict) else None
    )
    topic_analysis = search.get("topic_analysis")
    topic_analysis = topic_analysis if isinstance(topic_analysis, dict) else None
    salvation_relationship_analysis = search.get("salvation_relationship_analysis")
    salvation_relationship_analysis = (
        salvation_relationship_analysis
        if isinstance(salvation_relationship_analysis, dict)
        else None
    )
    discovery = search.get("discovery")
    discovery = discovery if isinstance(discovery, dict) else {}
    candidates = search.get("candidates")
    candidates = candidates if isinstance(candidates, list) else []
    selected_rank = search.get("selected_rank")
    selected = next(
        (
            candidate
            for candidate in candidates
            if isinstance(candidate, dict) and candidate.get("rank") == selected_rank
        ),
        None,
    )
    score_components = (
        selected.get("score_components")
        if isinstance(selected, dict)
        and isinstance(selected.get("score_components"), dict)
        else {}
    )
    reason_codes: list[str] = []
    if not result.retained_segment_indexes:
        reason_codes.append("no_supported_principal_sermon_component")
    if float(discovery.get("competing_component_ratio") or 0.0) >= 0.75:
        reason_codes.append("competing_sermon_components")
    if isinstance(selected, dict):
        duration = float(selected.get("end_seconds") or 0.0) - float(
            selected.get("start_seconds") or 0.0
        )
        if duration < 300.0:
            reason_codes.append("candidate_duration_below_medium_minimum")
        if float(score_components.get("mean_sermon_probability") or 0.0) < 0.72:
            reason_codes.append("weak_mean_sermon_probability")
        if float(score_components.get("start_transition_strength") or 0.0) < 0.72:
            reason_codes.append("weak_start_transition")
        if float(score_components.get("end_transition_strength") or 0.0) < 0.72:
            reason_codes.append("weak_end_transition")
    if not reason_codes:
        reason_codes.append("low_composed_confidence")
    return {
        "status": "abstained",
        "reason_codes": reason_codes,
        "confidence_tier": result.confidence_tier,
        "retained_segment_count": len(result.retained_segment_indexes),
        "warnings": list(result.warnings),
        "confidence_reasons": list(result.confidence_reasons or []),
        "semantic_analysis": semantic_analysis,
        "topic_analysis": topic_analysis,
        "salvation_relationship_analysis": salvation_relationship_analysis,
        "discovery": {
            key: discovery[key]
            for key in (
                "selected_mode",
                "coarse_component_count",
                "fine_component_count",
                "competing_component_ratio",
                "provider_usage",
            )
            if key in discovery
        },
        "selected_candidate": (
            {
                "start_seconds": selected.get("start_seconds"),
                "end_seconds": selected.get("end_seconds"),
                "score_components": dict(score_components),
            }
            if isinstance(selected, dict)
            else None
        ),
    }


def _refresh_typesafe_topic_projections(
    classification: dict[str, Any],
    sermon_window: dict[str, Any] | None,
    *,
    final_disposition_status: str | None,
) -> None:
    """Bind raw TypeSafe observations to the final retained sermon envelope."""
    if not isinstance(sermon_window, dict):
        return
    retained = [
        index
        for index in sermon_window.get("included_segment_indexes", [])
        if isinstance(index, int)
    ]
    start = sermon_window.get("start_seconds")
    end = sermon_window.get("end_seconds")
    start_seconds = float(start) if isinstance(start, (int, float)) else None
    end_seconds = float(end) if isinstance(end, (int, float)) else None
    search = classification.get("search")
    if not isinstance(search, dict):
        return
    analyses: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    direct = search.get("topic_analysis")
    if isinstance(direct, dict):
        direct_salvation = search.get("salvation_relationship_analysis")
        analyses.append(
            (
                direct,
                direct_salvation if isinstance(direct_salvation, dict) else None,
            )
        )
    discovery = search.get("discovery")
    attempt = (
        discovery.get("typesafe_first_attempt")
        if isinstance(discovery, dict)
        else None
    )
    fallback = attempt.get("topic_analysis") if isinstance(attempt, dict) else None
    if isinstance(fallback, dict):
        fallback_salvation = attempt.get("salvation_relationship_analysis")
        analyses.append(
            (
                fallback,
                fallback_salvation if isinstance(fallback_salvation, dict) else None,
            )
        )
    for analysis, salvation_analysis in analyses:
        refresh_topic_analysis_projection(
            analysis,
            retained_segment_indexes=retained,
            selected_start_seconds=start_seconds,
            selected_end_seconds=end_seconds,
            eligible_roles=TYPESAFE_SERMON_ROLES,
            final_disposition_status=final_disposition_status,
            window_source=(
                str(sermon_window.get("source"))
                if sermon_window.get("source") is not None
                else None
            ),
        )
        if salvation_analysis is not None:
            refresh_salvation_relationship_projection(
                salvation_analysis,
                analysis,
            )


def _typesafe_first_requires_verification(classification: object) -> bool:
    if not isinstance(classification, dict):
        return False
    search = classification.get("search")
    if not isinstance(search, dict):
        return False
    discovery = search.get("discovery")
    if not isinstance(discovery, dict):
        return False
    attempt = discovery.get("typesafe_first_attempt")
    if isinstance(attempt, dict):
        return attempt.get("status") != "accepted"
    return "typesafe_first_fallback" in discovery


def _recording_verification_required(
    preliminary_disposition: dict[str, Any],
    classification: object,
) -> bool:
    return (
        preliminary_disposition.get("status") == REVIEW_REQUIRED
        or _typesafe_first_requires_verification(classification)
    )


def _classify_with_fallback(
    drafts: list[SegmentDraft],
    detected_window: SermonWindowResult,
    *,
    classifier: str,
    llm_client: LocalLlmClient | None,
    prompt_version: str,
    cache_dir: Path | None = None,
    context_size: int = 4096,
    progress: Any | None = None,
    video_title: str | None = None,
    recording_metadata: dict[str, Any] | None = None,
    normalize_rolling_captions: bool = False,
    semantic_classifier: Any | None = None,
    manual_override_present: bool = False,
    semantic_projection_window: SermonWindowResult | None = None,
) -> tuple[dict[str, Any], HybridSermonResult | None]:
    rule_candidate = (
        {
            "rank": 1,
            "source": "rule_fallback",
            "start_seconds": detected_window.start_seconds,
            "end_seconds": detected_window.end_seconds,
            "included_segment_indexes": list(
                detected_window.included_segment_indexes
            ),
            "score": detected_window.confidence,
            "score_components": {
                "deterministic_confidence": detected_window.confidence,
                "source_note": (
                    "selected deterministic fallback retained for semantic "
                    "abstention or inference failure"
                ),
            },
            "coarse_support_block_ids": [],
            "fine_support_block_ids": [],
            "refinement_reasons": [
                "deterministic detector produced a valid sermon window"
            ],
        }
        if isinstance(detected_window.start_seconds, (int, float))
        and isinstance(detected_window.end_seconds, (int, float))
        and float(detected_window.end_seconds) > float(detected_window.start_seconds)
        else None
    )
    classification: dict[str, Any] = {
        "schema_version": 1,
        "method": "rule_based_v1",
        "model": None,
        "prompt_version": prompt_version,
        "confidence_tier": "medium" if detected_window.suspicious_boundary else "high",
        "retained_segment_indexes": detected_window.included_segment_indexes,
        "excluded_segment_indexes": detected_window.excluded_segment_indexes,
        "uncertain_block_ids": [],
        "warnings": list(detected_window.suspicious_boundary_reasons),
        "window_arbitration_policy_version": WINDOW_ARBITRATION_POLICY_VERSION,
        "blocks": [],
        "classifications": [],
        "search": {
            "schema_version": 1,
            "algorithm_version": "rule_based_v1",
            "candidates": [rule_candidate] if rule_candidate is not None else [],
            "selected_rank": 1 if rule_candidate is not None else None,
            "rule_baseline": {
                "start_seconds": detected_window.start_seconds,
                "end_seconds": detected_window.end_seconds,
                "confidence": detected_window.confidence,
            },
            "rule_baseline_source": "recomputed_rules",
            "rule_baseline_algorithm_version": detected_window.method,
            "manual_override_present": False,
        },
    }
    if classifier not in {"rules", "auto", "llm", "typesafe"}:
        raise ValueError(f"Unknown classifier mode: {classifier}")
    if classifier == "llm" and llm_client is None:
        raise ValueError("LLM classifier requested but no local LLM client is configured")
    typesafe_warning: str | None = None
    typesafe_attempt: dict[str, Any] | None = None
    if classifier == "typesafe" and semantic_classifier is not None:
        classify_sermon = getattr(semantic_classifier, "classify_sermon", None)
        if callable(classify_sermon):
            try:
                typesafe_result = classify_sermon(
                    drafts,
                    detected_window,
                    title=video_title or "",
                    cache_dir=(cache_dir or Path(".typesafe-inference-cache")),
                    projection_window=semantic_projection_window,
                    recording_metadata=recording_metadata,
                    normalize_rolling_captions=normalize_rolling_captions,
                    progress=progress,
                )
                discovery = (
                    typesafe_result.search.get("discovery")
                    if isinstance(typesafe_result, HybridSermonResult)
                    and isinstance(typesafe_result.search, dict)
                    and isinstance(typesafe_result.search.get("discovery"), dict)
                    else {}
                )
                recording_gate = discovery.get("recording_gate")
                gate_bypassed = (
                    isinstance(recording_gate, dict)
                    and recording_gate.get("route") == "bypass_non_target"
                )
                if gate_bypassed and isinstance(typesafe_result, HybridSermonResult):
                    result = typesafe_result.to_dict()
                    result["window_arbitration_policy_version"] = (
                        WINDOW_ARBITRATION_POLICY_VERSION
                    )
                    return result, typesafe_result
                if (
                    isinstance(typesafe_result, HybridSermonResult)
                    and (
                        manual_override_present
                        or (
                            typesafe_result.retained_segment_indexes
                            and typesafe_result.confidence_tier in {"high", "medium"}
                        )
                    )
                ):
                    result = typesafe_result.to_dict()
                    result["window_arbitration_policy_version"] = (
                        WINDOW_ARBITRATION_POLICY_VERSION
                    )
                    return result, typesafe_result
                if isinstance(typesafe_result, HybridSermonResult):
                    typesafe_attempt = _typesafe_first_attempt(typesafe_result)
                    reasons = ", ".join(typesafe_attempt["reason_codes"])
                    typesafe_warning = (
                        f"TypeSafe first pass abstained ({reasons}); "
                        "used the configured fallback"
                    )
                else:
                    typesafe_attempt = {
                        "status": "failed",
                        "reason_codes": ["invalid_first_pass_result"],
                    }
                    typesafe_warning = (
                        "TypeSafe first pass returned an invalid result; "
                        "used the configured fallback"
                    )
            except Exception as error:
                # An unknown model, bad credentials or a refused request (ceiling) stops the run; it must never
                # quietly become a local-LLM or rule classification.
                jev_transport.reraise_if_fatal(error)
                typesafe_attempt = {
                    "status": "failed",
                    "reason_codes": ["first_pass_exception"],
                    "error": str(error),
                }
                typesafe_warning = (
                    f"TypeSafe first pass failed; used the configured fallback: {error}"
                )
        else:
            typesafe_attempt = {
                "status": "unavailable",
                "reason_codes": ["first_pass_unavailable"],
            }
            typesafe_warning = (
                "TypeSafe first pass unavailable; used the configured fallback"
            )
    if classifier == "typesafe" and llm_client is None:
        classification["method"] = "rule_based_fallback"
        classification["confidence_tier"] = "low"
        classification["warnings"].append(
            typesafe_warning or "TypeSafe first pass is not configured"
        )
        if typesafe_attempt is not None:
            classification.setdefault("search", {}).setdefault("discovery", {})[
                "typesafe_first_attempt"
            ] = typesafe_attempt
        return classification, None
    if classifier not in {"auto", "llm", "typesafe"} or llm_client is None:
        return classification, None
    try:
        digest_method = getattr(llm_client, "model_digest", None)
        model_digest = digest_method() if callable(digest_method) else None
        hybrid_result = classify_sermon_content_adaptive(
            drafts,
            detected_window,
            llm_client,
            prompt_version=prompt_version,
            progress=progress,
            cache_dir=cache_dir,
            model_digest=model_digest,
            context_size=context_size,
            rule_baseline_source="recomputed_rules",
            rule_baseline_algorithm_version=detected_window.method,
            manual_override_present=manual_override_present,
            video_title=video_title,
        )
    except Exception as error:
        if classifier == "llm":
            raise
        classification["method"] = "rule_based_fallback"
        classification["confidence_tier"] = "low"
        if typesafe_warning is not None:
            classification["warnings"].append(typesafe_warning)
            discovery = classification.setdefault("search", {}).setdefault(
                "discovery", {}
            )
            discovery["typesafe_first_fallback"] = typesafe_warning
            if typesafe_attempt is not None:
                discovery["typesafe_first_attempt"] = typesafe_attempt
        classification["warnings"].append(f"local LLM classification failed: {error}")
        return classification, None
    result = hybrid_result.to_dict()
    if typesafe_warning is not None:
        result["warnings"] = [typesafe_warning, *result.get("warnings", [])]
        result.setdefault("search", {}).setdefault("discovery", {})[
            "typesafe_first_fallback"
        ] = typesafe_warning
        if typesafe_attempt is not None:
            result["search"]["discovery"]["typesafe_first_attempt"] = (
                typesafe_attempt
            )
    result["window_arbitration_policy_version"] = WINDOW_ARBITRATION_POLICY_VERSION
    return result, hybrid_result


def _classification_is_current(
    classification: object,
    *,
    model: str,
    prompt_version: str,
    method: str = SEARCH_ALGORITHM_VERSION,
    block_builder_version: str = BLOCK_BUILDER_VERSION,
    coarse_discovery_version: str = COARSE_DISCOVERY_VERSION,
    fine_component_version: str = FINE_COMPONENT_VERSION,
    confidence_policy_version: str = CONFIDENCE_POLICY_VERSION,
    recording_verifier_model: str | None = None,
    recording_verifier_prompt_version: str | None = None,
    recording_verifier_policy_version: str | None = None,
    recording_verifier_source: str | None = None,
) -> bool:
    current = (
        isinstance(classification, dict)
        and classification.get("method") == method
        and classification.get("block_builder_version") == block_builder_version
        and classification.get("coarse_discovery_version") == coarse_discovery_version
        and classification.get("fine_component_version") == fine_component_version
        and classification.get("model") == model
        and classification.get("prompt_version") == prompt_version
        and classification.get("confidence_policy_version") == confidence_policy_version
        and classification.get("window_arbitration_policy_version")
        == WINDOW_ARBITRATION_POLICY_VERSION
    )
    if not current or not isinstance(classification, dict):
        return False
    verification = classification.get("recording_verification")
    if not isinstance(verification, dict):
        return False
    if verification.get("source") == "not_required":
        return "verifier_unavailable" not in verification.get("reason_codes", [])
    if verification.get("source") == "deterministic_title_gate":
        return True
    return (
        recording_verifier_model is not None
        and verification.get("model") == recording_verifier_model
        and recording_verifier_prompt_version is not None
        and verification.get("prompt_version") == recording_verifier_prompt_version
        and recording_verifier_policy_version is not None
        and verification.get("policy_version") == recording_verifier_policy_version
        and classification.get("recording_verifier_policy_version")
        == recording_verifier_policy_version
        and recording_verifier_source is not None
        and verification.get("source") == recording_verifier_source
    )


def _recording_verifier_runner(
    runner: RecordingVerifierRunner | None,
    client: LocalLlmClient | None,
    model_digest: str | None,
) -> RecordingVerifierRunner | None:
    if runner is not None:
        return runner
    if client is None or model_digest is None:
        return None
    return OllamaRecordingVerifierRunner(client, model_digest)


def _drafts_from_proposed_json(payload: dict[str, Any]) -> list[SegmentDraft]:
    raw_segments = payload.get("segments")
    if not isinstance(raw_segments, list):
        raise ValueError("Proposed extraction has no reusable transcript segments")
    drafts: list[SegmentDraft] = []
    for raw in raw_segments:
        if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
            raise ValueError("Proposed extraction contains an invalid transcript segment")
        try:
            label = TranscriptSegmentLabel(str(raw.get("label", "unknown")))
        except ValueError:
            label = TranscriptSegmentLabel.UNKNOWN
        drafts.append(
            SegmentDraft(
                start_seconds=float(raw["start_seconds"]) if isinstance(raw.get("start_seconds"), (int, float)) else None,
                end_seconds=float(raw["end_seconds"]) if isinstance(raw.get("end_seconds"), (int, float)) else None,
                text=str(raw["text"]),
                speaker_hint=str(raw["speaker_hint"]) if isinstance(raw.get("speaker_hint"), str) else None,
                label=label,
                confidence=float(raw["confidence"]) if isinstance(raw.get("confidence"), (int, float)) else None,
            )
        )
    return drafts


def _manual_override_window_result(
    drafts: list[SegmentDraft],
    detected_window: SermonWindowResult,
    override: dict[str, Any],
) -> SermonWindowResult:
    start = float(override["start_seconds"])
    end = float(override["end_seconds"])
    included = [
        index
        for index, draft in enumerate(drafts)
        if draft.start_seconds is not None
        and draft.end_seconds is not None
        and draft.end_seconds > start
        and draft.start_seconds < end
    ]
    included_set = set(included)
    timed = [
        index
        for index, draft in enumerate(drafts)
        if draft.start_seconds is not None and draft.end_seconds is not None
    ]
    return SermonWindowResult(
        start_seconds=start,
        end_seconds=end,
        confidence=1.0,
        reasons=["manual review override applied"],
        method="manual_override_v1",
        included_segment_indexes=included,
        excluded_segment_indexes=[index for index in timed if index not in included_set],
        suspicious_boundary=False,
        suspicious_boundary_reasons=[],
    )


def _baseline_window_payload(
    window: SermonWindowResult,
    *,
    manual_override_present: bool,
) -> dict[str, Any]:
    return {
        "start_seconds": window.start_seconds,
        "end_seconds": window.end_seconds,
        "confidence": window.confidence,
        "reasons": list(window.reasons),
        "method": window.method,
        "source": "override" if manual_override_present else "detected",
        "included_segment_indexes": list(window.included_segment_indexes),
        "excluded_segment_indexes": list(window.excluded_segment_indexes),
        "suspicious_boundary": window.suspicious_boundary,
        "suspicious_boundary_reasons": list(window.suspicious_boundary_reasons),
    }


def _not_required_recording_verification(reason: str) -> dict[str, Any]:
    return {
        "schema_version": RECORDING_VERIFIER_SCHEMA_VERSION,
        "prompt_version": RECORDING_VERIFIER_PROMPT_VERSION,
        "policy_version": RECORDING_VERIFIER_POLICY_VERSION,
        "model": None,
        "model_digest": None,
        "source": "not_required",
        "decision": None,
        "confidence": None,
        "reason_codes": [reason],
        "predicted_outcome": None,
        "cache_hit": False,
        "evidence_packet_hash": None,
        "raw_response": None,
        "error": None,
    }


def _recording_single_sustained_message(verification: object) -> bool:
    if not isinstance(verification, dict):
        return False
    reasons = verification.get("reason_codes")
    return (
        verification.get("predicted_outcome") == "sermon"
        and isinstance(reasons, list)
        and "single_sustained_message" in reasons
    )


def _promote_hybrid_window(
    window: dict[str, Any],
    drafts: list[SegmentDraft],
    hybrid: HybridSermonResult,
) -> None:
    retained = [drafts[index] for index in hybrid.retained_segment_indexes]
    starts = [draft.start_seconds for draft in retained if draft.start_seconds is not None]
    ends = [draft.end_seconds for draft in retained if draft.end_seconds is not None]
    window.update(
        {
            "start_seconds": min(starts) if starts else window.get("start_seconds"),
            "end_seconds": max(ends) if ends else window.get("end_seconds"),
            "method": hybrid.method,
            "source": "hybrid_llm",
            "included_segment_indexes": hybrid.retained_segment_indexes,
            "excluded_segment_indexes": hybrid.excluded_segment_indexes,
            "suspicious_boundary": hybrid.confidence_tier != "high",
            "suspicious_boundary_reasons": hybrid.warnings,
        }
    )


def _window_alternative(window: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": window.get("source"),
        "method": window.get("method"),
        "start_seconds": window.get("start_seconds"),
        "end_seconds": window.get("end_seconds"),
        "confidence": window.get("confidence"),
        "included_segment_indexes": list(window.get("included_segment_indexes") or []),
        "suspicious_boundary": window.get("suspicious_boundary") is True,
        "suspicious_boundary_reasons": list(
            window.get("suspicious_boundary_reasons") or []
        ),
    }


_STRUCTURAL_START = re.compile(
    r"\b(?:our |today(?:'s)? )?(?:sermon|message|title) (?:title|text|today|is|entitled)\b|"
    r"\bour title (?:for )?today\b|"
    r"\ba message (?:that )?(?:i(?:'ve| have) )?entitled\b|"
    r"\b(?:open|turn) (?:with me )?(?:in|to )?(?:your )?bibles?\b",
    re.IGNORECASE,
)
_STRUCTURAL_END = re.compile(
    r"\b(?:as we (?:sing|close)|closing (?:song|hymn)|invite you to sing|"
    r"we (?:will )?end|time for questions|any questions|praise team can come)\b",
    re.IGNORECASE,
)
_SERVICE_CONTENT = re.compile(
    r"\b(?:children(?:'s)? (?:story|corner)|special music|praise team|ordination|announcements?|closing (?:song|hymn))\b",
    re.IGNORECASE,
)
_SERMON_EXPOSITION = re.compile(
    r"\b(?:verse|chapter) \d+\b|\b(?:scripture|the (?:passage|text)|jesus|paul) (?:says|teaches|means)\b",
    re.IGNORECASE,
)
_MUSIC_TRANSITION = re.compile(
    r"(?:♪|\[(?:music|singing)[^]]*\])|\b(?:closing (?:song|hymn)|praise team|"
    r"as we sing|invite you to sing)\b",
    re.IGNORECASE,
)
_PRAYER_TRANSITION = re.compile(
    r"\b(?:let us|let's|shall we|would you) pray\b|"
    r"\b(?:loving|heavenly|gracious) father\b|\bheads are bowed\b|"
    r"\bin jesus(?:'|’) name(?:,)? (?:we )?pray\b",
    re.IGNORECASE,
)


def _timed_drafts(
    drafts: list[SegmentDraft], adaptive_indexes: set[int]
) -> list[tuple[int, SegmentDraft]]:
    return sorted(
        (
            (index, drafts[index])
            for index in adaptive_indexes
            if drafts[index].start_seconds is not None
            and drafts[index].end_seconds is not None
            and drafts[index].end_seconds > drafts[index].start_seconds
        ),
        key=lambda item: (float(item[1].start_seconds), float(item[1].end_seconds)),
    )


def _interval_coverage(
    items: list[tuple[int, SegmentDraft]],
    start: float,
    end: float,
    predicate: Any,
) -> float:
    intervals = sorted(
        (
            max(start, float(draft.start_seconds)),
            min(end, float(draft.end_seconds)),
        )
        for _, draft in items
        if float(draft.end_seconds) > start
        and float(draft.start_seconds) < end
        and predicate(draft)
    )
    covered = 0.0
    cursor: float | None = None
    for left, right in intervals:
        if right <= left:
            continue
        if cursor is None or left > cursor:
            covered += right - left
            cursor = right
        elif right > cursor:
            covered += right - cursor
            cursor = right
    return covered


def _music_like(draft: SegmentDraft) -> bool:
    return bool(_MUSIC_TRANSITION.search(draft.text)) or draft.label.value == "music"


def _prayer_like(draft: SegmentDraft) -> bool:
    return bool(_PRAYER_TRANSITION.search(draft.text)) or draft.label.value == "prayer"


def _sermon_like(draft: SegmentDraft) -> bool:
    return (
        draft.label.value in {"sermon", "reading"}
        and not _music_like(draft)
        and not _prayer_like(draft)
    ) or bool(_SERMON_EXPOSITION.search(draft.text))


def _find_internal_edge_transition(
    drafts: list[SegmentDraft],
    adaptive_indexes: set[int],
    *,
    edge: str,
    adaptive_start: float,
    adaptive_end: float,
) -> dict[str, Any] | None:
    """Find a boundary-local transition without using reviewed fixture truth."""
    duration = adaptive_end - adaptive_start
    if duration < 600.0:
        return None
    items = _timed_drafts(drafts, adaptive_indexes)
    candidates: list[dict[str, Any]] = []
    for _, draft in items:
        boundary = float(draft.start_seconds)
        if edge == "start":
            if not adaptive_start + 15.0 <= boundary <= adaptive_start + duration * 0.45:
                continue
            explicit = bool(_STRUCTURAL_START.search(draft.text))
            if not explicit and not _sermon_like(draft):
                continue
            prior_service = _interval_coverage(
                items,
                max(adaptive_start, boundary - 90.0),
                boundary,
                lambda item: _music_like(item)
                or _prayer_like(item)
                or item.label.value in {"announcements", "other"},
            )
            following_sermon = _interval_coverage(
                items,
                boundary,
                min(adaptive_end, boundary + 150.0),
                _sermon_like,
            )
            following_service = _interval_coverage(
                items,
                boundary,
                min(adaptive_end, boundary + 120.0),
                lambda item: _music_like(item)
                or _prayer_like(item)
                or item.label.value in {"announcements", "other"},
            )
            transition = (
                prior_service >= 20.0
                and following_sermon >= 60.0
                and following_service <= 15.0
            )
            if not explicit and not transition:
                continue
            score = 100 if explicit else 85
            kind = "explicit_sermon_anchor" if explicit else "service_to_sermon_transition"
            evidence = {
                "prior_service_seconds": round(prior_service, 3),
                "following_sermon_seconds": round(following_sermon, 3),
                "following_service_seconds": round(following_service, 3),
            }
        else:
            if not adaptive_start + duration * 0.55 <= boundary <= adaptive_end - 15.0:
                continue
            explicit = bool(_STRUCTURAL_END.search(draft.text))
            music = bool(_MUSIC_TRANSITION.search(draft.text))
            prior_sermon = _interval_coverage(
                items,
                max(adaptive_start, boundary - 150.0),
                boundary,
                _sermon_like,
            )
            if prior_sermon < 60.0 or not (explicit or music):
                continue
            score = 100 if explicit else 80
            kind = (
                "explicit_closing_handoff"
                if explicit
                else "sustained_music_transition"
            )
            evidence = {"prior_sermon_seconds": round(prior_sermon, 3)}
        candidates.append({
            "boundary_seconds": boundary,
            "score": score,
            "transition_kind": kind,
            **evidence,
        })
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda candidate: (
            -int(candidate["score"]),
            float(candidate["boundary_seconds"]),
        ),
    )[0]


def _edge_trim_evidence(
    drafts: list[SegmentDraft],
    adaptive_indexes: set[int],
    *,
    edge: str,
    boundary: float,
) -> dict[str, Any]:
    removed = [
        drafts[index]
        for index in sorted(adaptive_indexes)
        if drafts[index].start_seconds is not None
        and drafts[index].end_seconds is not None
        and (
            drafts[index].end_seconds <= boundary
            if edge == "start"
            else drafts[index].start_seconds >= boundary
        )
    ]
    text = " ".join(draft.text for draft in removed)
    service_labels = {"announcements", "music", "other"}
    service_count = sum(draft.label.value in service_labels for draft in removed)
    exposition_count = sum(
        bool(_SERMON_EXPOSITION.search(draft.text) or _STRUCTURAL_START.search(draft.text))
        for draft in removed
    )
    structural_transition = bool(
        (_SERVICE_CONTENT if edge == "start" else _STRUCTURAL_END).search(text)
    )
    strong_service_content = bool(_SERVICE_CONTENT.search(text)) or (
        bool(removed) and service_count / len(removed) >= 0.6
    )
    return {
        "removed_segment_count": len(removed),
        "service_segment_count": service_count,
        "sermon_exposition_segment_count": exposition_count,
        "structural_transition": structural_transition,
        "strong_service_content": strong_service_content,
        "recall_guard_passed": exposition_count == 0,
    }


def _compose_recall_guarded_edges(
    window: dict[str, Any],
    drafts: list[SegmentDraft],
    hybrid: HybridSermonResult,
    rule_alternative: dict[str, Any],
    *,
    allow_bounded_precision_nudge: bool = False,
) -> list[dict[str, Any]]:
    """Use an inward rule edge only when removed content is independently non-sermon."""
    decisions: list[dict[str, Any]] = []
    adaptive_indexes = set(hybrid.retained_segment_indexes)
    if window.get("source") != "hybrid_llm" or not adaptive_indexes:
        return decisions
    adaptive_start = float(window["start_seconds"])
    adaptive_end = float(window["end_seconds"])
    adaptive_duration = adaptive_end - adaptive_start
    nudge_limit = min(
        MAX_BOUNDED_PRECISION_NUDGE_SECONDS,
        adaptive_duration * MAX_BOUNDED_PRECISION_NUDGE_FRACTION,
    )
    bounded_candidates: list[tuple[int, float, str]] = []
    if allow_bounded_precision_nudge and nudge_limit > 0.0:
        for candidate_edge in ("start", "end"):
            rule_boundary = rule_alternative.get(f"{candidate_edge}_seconds")
            adaptive_boundary = window.get(f"{candidate_edge}_seconds")
            inward = (
                isinstance(rule_boundary, (int, float))
                and isinstance(adaptive_boundary, (int, float))
                and (
                    rule_boundary > adaptive_boundary
                    if candidate_edge == "start"
                    else rule_boundary < adaptive_boundary
                )
            )
            if not inward:
                continue
            internal = _find_internal_edge_transition(
                drafts,
                adaptive_indexes,
                edge=candidate_edge,
                adaptive_start=adaptive_start,
                adaptive_end=adaptive_end,
            )
            if internal is None:
                continue
            internal_boundary = float(internal["boundary_seconds"])
            trim_seconds = abs(internal_boundary - float(adaptive_boundary))
            evidence = _edge_trim_evidence(
                drafts,
                adaptive_indexes,
                edge=candidate_edge,
                boundary=internal_boundary,
            )
            if (
                trim_seconds <= nudge_limit
                and evidence["recall_guard_passed"]
                and internal.get("transition_kind")
                in {
                    "explicit_sermon_anchor",
                    "service_to_sermon_transition",
                    "explicit_closing_handoff",
                    "sustained_music_transition",
                }
            ):
                bounded_candidates.append(
                    (int(internal.get("score") or 0), -trim_seconds, candidate_edge)
                )
    bounded_nudge_edge = (
        max(bounded_candidates)[2] if bounded_candidates else None
    )
    for edge in ("start", "end"):
        rule_boundary = rule_alternative.get(f"{edge}_seconds")
        adaptive_boundary = window.get(f"{edge}_seconds")
        inward = (
            isinstance(rule_boundary, (int, float))
            and isinstance(adaptive_boundary, (int, float))
            and (rule_boundary > adaptive_boundary if edge == "start" else rule_boundary < adaptive_boundary)
        )
        internal = _find_internal_edge_transition(
            drafts,
            adaptive_indexes,
            edge=edge,
            adaptive_start=adaptive_start,
            adaptive_end=adaptive_end,
        )
        if inward and internal is not None:
            internal_boundary = float(internal["boundary_seconds"])
            moves_inward = (
                internal_boundary > adaptive_boundary
                if edge == "start"
                else internal_boundary < adaptive_boundary
            )
            if moves_inward:
                trim_evidence = _edge_trim_evidence(
                    drafts,
                    adaptive_indexes,
                    edge=edge,
                    boundary=internal_boundary,
                )
                select_internal = (
                    trim_evidence["recall_guard_passed"]
                    and trim_evidence["strong_service_content"]
                    and trim_evidence["structural_transition"]
                )
                bounded_precision_nudge = (
                    not select_internal and edge == bounded_nudge_edge
                )
                select_internal = select_internal or bounded_precision_nudge
                if select_internal:
                    window[f"{edge}_seconds"] = internal_boundary
                decisions.append({
                    "edge": edge,
                    "decision": (
                        "internal_transition_selected"
                        if select_internal
                        else "adaptive_retained"
                    ),
                    "reason": (
                        "boundary_local_structural_transition_without_sermon_loss"
                        if select_internal and not bounded_precision_nudge
                        else "bounded_precision_nudge_without_exposition_loss"
                        if bounded_precision_nudge
                        else "internal_transition_rejected_by_recall_guard"
                    ),
                    "rule_boundary_seconds": rule_boundary,
                    "adaptive_boundary_seconds": adaptive_boundary,
                    "selected_boundary_seconds": (
                        internal_boundary if select_internal else adaptive_boundary
                    ),
                    "rejected_boundary_seconds": (
                        None if select_internal else internal_boundary
                    ),
                    "evidence": {
                        **internal,
                        **trim_evidence,
                        "bounded_precision_nudge": bounded_precision_nudge,
                        "bounded_precision_nudge_limit_seconds": round(
                            nudge_limit, 3
                        ),
                        "bounded_precision_nudge_fraction": (
                            MAX_BOUNDED_PRECISION_NUDGE_FRACTION
                        ),
                    },
                })
                continue
        if not inward:
            decisions.append({
                "edge": edge,
                "decision": "adaptive_retained",
                "reason": "rule_edge_not_inward_and_no_internal_transition",
                "rule_boundary_seconds": rule_boundary,
                "adaptive_boundary_seconds": adaptive_boundary,
            })
            continue
        evidence = _edge_trim_evidence(
            drafts, adaptive_indexes, edge=edge, boundary=float(rule_boundary)
        )
        choose_rule = (
            evidence["recall_guard_passed"]
            and evidence["strong_service_content"]
            and evidence["structural_transition"]
        )
        if choose_rule:
            window[f"{edge}_seconds"] = float(rule_boundary)
        decisions.append({
            "edge": edge,
            "decision": "rule_edge_selected" if choose_rule else "adaptive_retained",
            "reason": (
                "independent_structural_service_transition_without_exposition"
                if choose_rule
                else "recall_guard_or_structural_evidence_insufficient"
            ),
            "rule_boundary_seconds": rule_boundary,
            "adaptive_boundary_seconds": adaptive_boundary,
            "evidence": evidence,
        })
    if any(
        item["decision"] in {"rule_edge_selected", "internal_transition_selected"}
        for item in decisions
    ):
        start = float(window["start_seconds"])
        end = float(window["end_seconds"])
        included = [
            index for index in sorted(adaptive_indexes)
            if drafts[index].start_seconds is not None
            and drafts[index].end_seconds is not None
            and drafts[index].end_seconds > start
            and drafts[index].start_seconds < end
        ]
        window["included_segment_indexes"] = included
        window["excluded_segment_indexes"] = [
            index for index in range(len(drafts)) if index not in set(included)
        ]
        window["method"] = f"{hybrid.method}+{WINDOW_ARBITRATION_POLICY_VERSION}"
    return decisions


def _arbitrate_hybrid_window(
    window: dict[str, Any],
    drafts: list[SegmentDraft],
    hybrid: HybridSermonResult,
    *,
    recording_sermon_confirmed: bool,
    recording_single_sustained_message: bool = False,
) -> dict[str, Any]:
    """Compare boundary evidence; recording verification never supplies boundaries."""
    if window.get("source") == "override" or not hybrid.retained_segment_indexes:
        return {
            "schema_version": 1,
            "decision": "not_applicable",
            "reason": "manual_override_or_missing_adaptive_window",
            "recording_verifier_role": "sermon_existence_only",
        }
    if window.get("source") == "hybrid_llm" and isinstance(window.get("arbitration"), dict):
        arbitration = dict(window["arbitration"])
        arbitration["recording_sermon_confirmed"] = recording_sermon_confirmed
        arbitration["recording_single_sustained_message"] = (
            recording_single_sustained_message
        )
        continuity_resolves_subset = (
            recording_sermon_confirmed
            and recording_single_sustained_message
            and hybrid.confidence_tier == "high"
            and arbitration.get("rule_is_strict_subset") is True
            and arbitration.get("unresolved_material_edge_disagreement") is True
            and arbitration.get("semantic_strict_subset_continuity_eligible") is True
        )
        if continuity_resolves_subset:
            previous_edges = list(arbitration.get("unresolved_edges") or [])
            arbitration["unresolved_material_edge_disagreement"] = False
            arbitration["unresolved_edges"] = []
            arbitration["reason"] = (
                "verified_single_sustained_message_resolved_strict_subset_rule_disagreement"
            )
            arbitration["recording_verifier_role"] = (
                "sermon_existence_and_continuity_resolution"
            )
            arbitration["continuity_resolution"] = {
                "decision": "resolved",
                "basis": "high_confidence_semantic_window_and_verified_single_sustained_message",
                "resolved_edges": previous_edges,
            }
        window["arbitration"] = arbitration
        return arbitration
    rule_indexes = {
        index for index in window.get("included_segment_indexes", []) if isinstance(index, int)
    }
    adaptive_indexes = set(hybrid.retained_segment_indexes)
    overlap = len(rule_indexes & adaptive_indexes) / max(len(rule_indexes | adaptive_indexes), 1)
    search = hybrid.search if isinstance(hybrid.search, dict) else {}
    candidates = search.get("candidates") if isinstance(search.get("candidates"), list) else []
    selected_rank = search.get("selected_rank")
    selected = next(
        (
            candidate
            for candidate in candidates
            if isinstance(candidate, dict) and candidate.get("rank") == selected_rank
        ),
        {},
    )
    fine_support_count = len(selected.get("fine_support_block_ids") or [])
    recovery = selected.get("boundary_recovery") if isinstance(selected, dict) else None
    boundary_statuses = [
        recovery.get(edge, {}).get("status")
        for edge in ("start", "end")
    ] if isinstance(recovery, dict) else []
    consistency_failed = any(
        "fine labels do not show sustained exposition" in warning
        or "candidate has no timestamped" in warning
        for warning in hybrid.warnings
    )
    adaptive_score = (
        (2.0 if fine_support_count >= 3 else 0.5 if fine_support_count else 0.0)
        + (1.0 if not hybrid.uncertain_block_ids else 0.0)
        + sum(
            0.5
            if status in {
                "semantic_transition",
                "objective_noise",
                "objective_service_boundary",
            }
            else 0.15
            if status == "recording_edge"
            else 0.0
            for status in boundary_statuses
        )
        - (1.0 if consistency_failed else 0.0)
    )
    rule_confidence = window.get("confidence")
    rule_evidence_state = (
        "abstains"
        if not rule_indexes
        else "supports"
        if overlap >= 0.5
        else "advisory_disagreement"
    )
    rule_score = (
        max(0.0, min(float(rule_confidence), 1.0)) * 2.0
        if rule_indexes and isinstance(rule_confidence, (int, float))
        else 0.0
    )
    if rule_indexes:
        rule_score += 0.75 if window.get("suspicious_boundary") is not True else 0.0
        rule_score += 0.25 if window.get("source") == "detected" else 0.0
    rule_duration = (
        float(window["end_seconds"]) - float(window["start_seconds"])
        if isinstance(window.get("start_seconds"), (int, float))
        and isinstance(window.get("end_seconds"), (int, float))
        else 0.0
    )
    retained = [drafts[index] for index in hybrid.retained_segment_indexes]
    starts = [draft.start_seconds for draft in retained if draft.start_seconds is not None]
    ends = [draft.end_seconds for draft in retained if draft.end_seconds is not None]
    adaptive_duration = max(ends) - min(starts) if starts and ends else 0.0
    if rule_duration > 0.0 and adaptive_duration >= rule_duration * 1.5:
        adaptive_score += 0.5
    rule_is_strict_subset = bool(rule_indexes) and rule_indexes < adaptive_indexes
    rule_retention_of_adaptive = (
        len(rule_indexes & adaptive_indexes) / max(len(adaptive_indexes), 1)
    )
    clipped_adaptive_seconds = sum(
        max(0.0, float(drafts[index].end_seconds) - float(drafts[index].start_seconds))
        for index in adaptive_indexes - rule_indexes
        if drafts[index].start_seconds is not None and drafts[index].end_seconds is not None
    )
    objective_separators = (
        recovery.get("objective_separator_block_ids") or []
        if isinstance(recovery, dict)
        else []
    )
    objective_segment_precision = (
        recovery.get("objective_segment_precision") or []
        if isinstance(recovery, dict)
        else []
    )
    discarded_components = (
        recovery.get("discarded_component_block_ids") or []
        if isinstance(recovery, dict)
        else []
    )
    coherent_supported_extension = (
        rule_is_strict_subset
        and rule_retention_of_adaptive < 0.9
        and clipped_adaptive_seconds >= 60.0
        and fine_support_count >= 3
        and not objective_separators
        and not discarded_components
        and any(status == "recording_edge" for status in boundary_statuses)
    )
    semantic_strict_subset_continuity_eligible = (
        hybrid.confidence_tier == "high"
        and rule_is_strict_subset
        and rule_retention_of_adaptive < 0.9
        and clipped_adaptive_seconds >= 60.0
        and fine_support_count >= 3
        and not objective_separators
        and not discarded_components
    )
    verified_continuity_strict_subset = (
        recording_sermon_confirmed
        and recording_single_sustained_message
        and semantic_strict_subset_continuity_eligible
    )
    verified_sermon_only_edge_coverage = (
        recording_sermon_confirmed
        and recording_single_sustained_message
        and not rule_indexes
        and fine_support_count >= 3
        and not hybrid.uncertain_block_ids
        and not consistency_failed
        and boundary_statuses == ["recording_edge", "recording_edge"]
    )
    substantial_disagreement = bool(rule_indexes) and (
        overlap < 0.5
        or coherent_supported_extension
        or verified_continuity_strict_subset
    )
    rule_alternative = _window_alternative(window)
    adaptive_alternative = {
        "source": "hybrid_llm",
        "method": hybrid.method,
        "start_seconds": min(starts) if starts else None,
        "end_seconds": max(ends) if ends else None,
        "included_segment_indexes": list(hybrid.retained_segment_indexes),
        "confidence_tier": hybrid.confidence_tier,
        "fine_support_block_ids": list(selected.get("fine_support_block_ids") or []),
        "boundary_recovery": recovery,
    }
    adaptive_stronger = (
        adaptive_score > rule_score + 0.25
        or coherent_supported_extension
        or verified_continuity_strict_subset
    )
    choose_adaptive = (
        hybrid.confidence_tier != "low"
        or verified_sermon_only_edge_coverage
        or (substantial_disagreement and adaptive_stronger)
    )
    if choose_adaptive:
        _promote_hybrid_window(window, drafts, hybrid)
        edge_decisions = _compose_recall_guarded_edges(
            window,
            drafts,
            hybrid,
            rule_alternative,
            allow_bounded_precision_nudge=substantial_disagreement,
        )
        decision = "adaptive_selected"
        reason = (
            "verified_single_sustained_message_resolved_sermon_only_edge_coverage"
            if verified_sermon_only_edge_coverage
            else "verified_single_sustained_message_resolved_strict_subset_rule_disagreement"
            if verified_continuity_strict_subset
            else "coherent_refined_evidence_stronger_than_short_rule_window"
            if coherent_supported_extension
            else "deterministic_rule_disagreement_is_advisory"
            if substantial_disagreement
            else "deterministic_rules_abstained_semantic_window_selected"
            if rule_evidence_state == "abstains"
            else "rule_and_adaptive_windows_are_compatible"
        )
        rejected = rule_alternative
    else:
        edge_decisions = []
        decision = "review_required" if substantial_disagreement else "rule_retained"
        reason = (
            "substantial_boundary_disagreement_without_stronger_refined_evidence"
            if substantial_disagreement
            else "low_confidence_adaptive_window_not_promoted"
        )
        rejected = adaptive_alternative
    selected_start = window.get("start_seconds")
    selected_end = window.get("end_seconds")
    selected_duration = (
        float(selected_end) - float(selected_start)
        if isinstance(selected_start, (int, float))
        and isinstance(selected_end, (int, float))
        else 0.0
    )
    unresolved_edges: list[dict[str, Any]] = []
    for edge_decision in edge_decisions:
        if edge_decision.get("decision") != "adaptive_retained":
            continue
        rule_boundary = edge_decision.get("rule_boundary_seconds")
        adaptive_boundary = edge_decision.get("adaptive_boundary_seconds")
        if not isinstance(rule_boundary, (int, float)) or not isinstance(
            adaptive_boundary, (int, float)
        ):
            continue
        disagreement = abs(float(rule_boundary) - float(adaptive_boundary))
        evidence = edge_decision.get("evidence")
        adaptive_has_recall_support = (
            isinstance(evidence, dict)
            and int(evidence.get("sermon_exposition_segment_count") or 0) >= 3
        )
        adaptive_has_objective_boundary = any(
            isinstance(item, dict)
            and item.get("edge") == edge_decision.get("edge")
            and item.get("decision") == "retained_pre_transition_segments"
            and isinstance(item.get("boundary_seconds"), (int, float))
            and abs(float(item["boundary_seconds"]) - float(adaptive_boundary))
            <= 1.0
            for item in objective_segment_precision
        )
        typesafe_edge = (
            recovery.get(str(edge_decision.get("edge")), {})
            if hybrid.method == TYPESAFE_SEARCH_ALGORITHM_VERSION
            and isinstance(recovery, dict)
            else {}
        )
        adaptive_has_typesafe_boundary = (
            isinstance(typesafe_edge, dict)
            and float(typesafe_edge.get("transition_strength") or 0.0) >= 0.72
            and typesafe_edge.get("status")
            in {"semantic_transition", "recording_edge"}
        )
        if adaptive_has_objective_boundary:
            edge_decision["resolution"] = (
                "adaptive_boundary_has_objective_segment_transition"
            )
        elif adaptive_has_typesafe_boundary:
            edge_decision["resolution"] = (
                "adaptive_boundary_has_typesafe_local_transition"
            )
            edge_decision["typesafe_boundary_evidence"] = typesafe_edge
        if (
            disagreement >= max(180.0, selected_duration * 0.08)
            and not adaptive_has_recall_support
            and not adaptive_has_objective_boundary
            and not adaptive_has_typesafe_boundary
        ):
            unresolved_edges.append({
                "edge": edge_decision.get("edge"),
                "disagreement_seconds": round(disagreement, 3),
                "reason": "material_edge_disagreement_without_boundary_local_resolution",
            })
    arbitration = {
        "schema_version": 3,
        "decision": decision,
        "reason": reason,
        "substantial_disagreement": substantial_disagreement,
        "segment_iou": round(overlap, 6),
        "rule_is_strict_subset": rule_is_strict_subset,
        "rule_retention_of_adaptive": round(rule_retention_of_adaptive, 6),
        "clipped_adaptive_seconds": round(clipped_adaptive_seconds, 3),
        "coherent_supported_extension": coherent_supported_extension,
        "semantic_strict_subset_continuity_eligible": (
            semantic_strict_subset_continuity_eligible
        ),
        "verified_continuity_strict_subset": verified_continuity_strict_subset,
        "verified_sermon_only_edge_coverage": verified_sermon_only_edge_coverage,
        "adaptive_evidence_score": round(adaptive_score, 3),
        "rule_evidence_score": round(rule_score, 3),
        "rule_evidence_state": rule_evidence_state,
        "recording_verifier_role": (
            "typesafe_first_boundary_localization"
            if hybrid.method == TYPESAFE_SEARCH_ALGORITHM_VERSION
            else "sermon_existence_only"
        ),
        "recording_sermon_confirmed": recording_sermon_confirmed,
        "recording_single_sustained_message": recording_single_sustained_message,
        "rejected_alternative": rejected,
        "edge_decisions": edge_decisions,
        "unresolved_material_edge_disagreement": bool(unresolved_edges),
        "unresolved_edges": unresolved_edges,
        "selected_window": _window_alternative(window),
    }
    window["arbitration"] = arbitration
    return arbitration


def reclassify_video(
    database: Database,
    app_paths: AppPaths,
    video_id: int,
    *,
    llm_client: LocalLlmClient,
    prompt_version: str = "sermon-content-v1",
    force: bool = False,
    progress: Any | None = None,
    model_digest: str | None = None,
    context_size: int = 4096,
    inference_cache_dir: Path | None = None,
    recording_verifier_client: LocalLlmClient | None = None,
    recording_verifier_model_digest: str | None = None,
    recording_verifier_cache_dir: Path | None = None,
    recording_verifier: RecordingVerifierRunner | None = None,
) -> ReclassificationRunResult:
    video = database.get_video_by_id(video_id)
    if video is None:
        raise ValueError(f"Unknown video id: {video_id}")
    pastor = database.get_pastor_by_id(video.pastor_id) if video.pastor_id is not None else None
    latest_extraction = database.get_latest_extraction_result_for_video(video.id)
    if latest_extraction is None or not latest_extraction.proposed_json_path:
        raise ValueError(f"Video {video_id} has no proposed extraction to reclassify")
    proposed_json_path = Path(latest_extraction.proposed_json_path)
    payload = _load_json(proposed_json_path)
    if payload is None:
        raise ValueError(f"Video {video_id} has an invalid proposed JSON artifact")
    # The stored extraction artifact is the authoritative immutable namespace
    # for reclassification. This also keeps follow-on artifacts colocated when
    # callers provide a database double that only implements extraction reads.
    video_paths = build_video_artifact_paths_at_root(proposed_json_path.parent.parent)
    classification_path = video_paths.extracted / "llm-classification-v1.json"
    existing = payload.get("classification")
    previous_recording_verification = (
        existing.get("recording_verification") if isinstance(existing, dict) else None
    )
    verifier = _recording_verifier_runner(
        recording_verifier,
        recording_verifier_client,
        recording_verifier_model_digest,
    )
    typesafe_first = (
        isinstance(verifier, TypeSafeProductionRecordingVerifier)
        and verifier.first_pass is not None
    )
    if not force and _classification_is_current(
        existing,
        model=verifier.model if typesafe_first else llm_client.model,
        prompt_version=(
            TYPESAFE_CLASSIFIER_PROMPT_VERSION if typesafe_first else prompt_version
        ),
        method=TYPESAFE_SEARCH_ALGORITHM_VERSION if typesafe_first else SEARCH_ALGORITHM_VERSION,
        block_builder_version=(
            TYPESAFE_BLOCK_BUILDER_VERSION if typesafe_first else BLOCK_BUILDER_VERSION
        ),
        coarse_discovery_version=(
            TYPESAFE_COARSE_DISCOVERY_VERSION
            if typesafe_first
            else COARSE_DISCOVERY_VERSION
        ),
        fine_component_version=(
            TYPESAFE_FINE_COMPONENT_VERSION if typesafe_first else FINE_COMPONENT_VERSION
        ),
        confidence_policy_version=(
            "typesafe-boundary-confidence-v1"
            if typesafe_first
            else CONFIDENCE_POLICY_VERSION
        ),
        recording_verifier_model=verifier.model if verifier is not None else None,
        recording_verifier_prompt_version=(
            verifier.prompt_version if verifier is not None else None
        ),
        recording_verifier_policy_version=(
            verifier.policy_version if verifier is not None else None
        ),
        recording_verifier_source=verifier.source if verifier is not None else None,
    ):
        assert isinstance(existing, dict)
        stored_payload = json.dumps(payload, sort_keys=True, default=str)
        payload = apply_identity_boundary_review(payload)
        recording_verification = existing.get("recording_verification")
        disposition = build_final_disposition(
            existing,
            payload.get("sermon_window"),
            guest_speaker_suspected=payload.get("guest_speaker_suspected") is True,
            recording_verification=recording_verification,
            identity_boundary_review=payload.get("identity_boundary_review"),
        )
        _refresh_typesafe_topic_projections(
            existing,
            payload.get("sermon_window"),
            final_disposition_status=str(disposition.get("status")),
        )
        payload_changed = json.dumps(payload, sort_keys=True, default=str) != stored_payload
        if (
            payload_changed
            or payload.get("final_disposition") != disposition
            or existing.get("final_disposition") != disposition
        ):
            payload["final_disposition"] = disposition
            existing["final_disposition"] = disposition
            proposed_json_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            classification_path.write_text(json.dumps(existing, indent=2, sort_keys=True), encoding="utf-8")
        _record_speaker_evidence_safely(
            database,
            app_paths,
            video=video,
            pastor=pastor,
            extraction_result=latest_extraction,
            content_disposition=disposition,
        )
        return ReclassificationRunResult(
            proposed_json_path,
            classification_path,
            str(existing.get("confidence_tier", "unknown")),
            len(existing.get("retained_segment_indexes", [])),
            True,
            str(disposition["status"]),
            recording_verifier_decision=(
                str(recording_verification.get("decision"))
                if isinstance(recording_verification, dict)
                and recording_verification.get("decision") is not None
                else None
            ),
            recording_verifier_cache_hit=(
                recording_verification.get("cache_hit") is True
                if isinstance(recording_verification, dict)
                else False
            ),
        )

    drafts = _drafts_from_proposed_json(payload)
    try:
        transcript_source = TranscriptSourceKind(str(payload.get("transcript_source")))
    except ValueError:
        transcript_source = None
    recomputed_window = detect_sermon_window(drafts, transcript_source=transcript_source)
    override_path = video_paths.review / "window_override.json"
    override, _ = _load_window_override(override_path)
    detected_window = (
        _manual_override_window_result(drafts, recomputed_window, override)
        if override is not None
        else recomputed_window
    )
    classification, hybrid = _classify_with_fallback(
        drafts,
        # Manual review establishes the final content envelope only. Candidate
        # discovery must retain an independently recomputed rule comparator.
        recomputed_window,
        classifier="typesafe" if typesafe_first else "llm",
        llm_client=llm_client,
        prompt_version=prompt_version,
        progress=progress,
        cache_dir=inference_cache_dir or video_paths.extracted / "inference-cache",
        context_size=context_size,
        video_title=video.title,
        recording_metadata=_recording_metadata_state(database, video),
        normalize_rolling_captions=should_normalize_rolling_captions(payload),
        semantic_classifier=verifier if typesafe_first else None,
        manual_override_present=override is not None,
        semantic_projection_window=(detected_window if override is not None else None),
    )
    if hybrid is None:
        raise RuntimeError("No semantic classifier produced a sermon candidate")
    payload["classification"] = classification

    existing_window = _baseline_window_payload(
        detected_window,
        manual_override_present=override is not None,
    )
    payload["sermon_window"] = existing_window
    # A forced classifier pass creates a new automatic envelope. Identity
    # evidence was derived from the previous envelope and must not be replayed
    # until the identity stage has synchronized it to this one.
    payload.pop("identity_boundary_evidence", None)
    payload.pop("identity_boundary_review", None)
    if (
        override is None
        and isinstance(existing_window, dict)
        and hybrid.retained_segment_indexes
    ):
        classification["window_arbitration"] = _arbitrate_hybrid_window(
            existing_window,
            drafts,
            hybrid,
            recording_sermon_confirmed=False,
        )
    preliminary_disposition = build_final_disposition(
        classification,
        existing_window,
        guest_speaker_suspected=payload.get("guest_speaker_suspected") is True,
    )
    verifier_required = _recording_verification_required(
        preliminary_disposition,
        classification,
    )
    if verifier_required and verifier is not None:
        recording_verification = (
            verifier.reuse_local_artifact(
                title=video.title,
                proposed=payload,
                artifact=previous_recording_verification,
            )
            if isinstance(verifier, TypeSafeProductionRecordingVerifier)
            else None
        )
        if recording_verification is None:
            recording_verification = verifier.verify(
                title=video.title,
                proposed=payload,
                cache_dir=(
                    recording_verifier_cache_dir
                    or video_paths.extracted / "recording-verifier-cache"
                ),
            )
    else:
        recording_verification = _not_required_recording_verification(
            "guest_speaker_safeguard"
            if payload.get("guest_speaker_suspected") is True
            else "verifier_unavailable"
            if verifier_required
            else "base_classifier_resolved"
        )
    classification["recording_verifier_policy_version"] = (
        recording_verification.get("policy_version")
    )
    classification["recording_verification"] = recording_verification
    payload["recording_verification"] = recording_verification
    if override is None and hybrid.retained_segment_indexes:
        classification["window_arbitration"] = _arbitrate_hybrid_window(
            existing_window,
            drafts,
            hybrid,
            recording_sermon_confirmed=(
                recording_verification.get("predicted_outcome") == "sermon"
            ),
            recording_single_sustained_message=(
                _recording_single_sustained_message(recording_verification)
            ),
        )
    # Observation-derived acoustic boundaries are downstream feedback on the
    # final semantic/rule/verifier arbitration result. Synchronizing earlier
    # would fingerprint and review an intermediate window that this pass can
    # subsequently replace.
    payload = apply_identity_boundary_review(payload)
    existing_window = payload["sermon_window"]
    disposition = build_final_disposition(
        classification,
        existing_window,
        guest_speaker_suspected=payload.get("guest_speaker_suspected") is True,
        recording_verification=recording_verification,
        identity_boundary_review=payload.get("identity_boundary_review"),
    )
    classification["final_disposition"] = disposition
    payload["final_disposition"] = disposition
    _refresh_typesafe_topic_projections(
        classification,
        existing_window,
        final_disposition_status=str(disposition.get("status")),
    )
    proposed_json_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    classification_path.write_text(json.dumps(classification, indent=2, sort_keys=True), encoding="utf-8")
    (video_paths.extracted / "recording-verification-v1.json").write_text(
        json.dumps(recording_verification, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    _record_speaker_evidence_safely(
        database,
        app_paths,
        video=video,
        pastor=pastor,
        extraction_result=latest_extraction,
        content_disposition=disposition,
    )
    return ReclassificationRunResult(
        proposed_json_path,
        classification_path,
        hybrid.confidence_tier,
        len(hybrid.retained_segment_indexes),
        False,
        str(disposition["status"]),
        int(classification.get("cache_stats", {}).get("hits", 0)),
        int(classification.get("cache_stats", {}).get("misses", 0)),
        str(recording_verification.get("decision"))
        if recording_verification.get("decision") is not None
        else None,
        recording_verification.get("cache_hit") is True,
    )


def _load_json(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return loaded if isinstance(loaded, dict) else None


def _read_text(path: Path | None) -> str:
    if path is None or not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _recording_metadata_state(
    database: Database,
    video: Video,
) -> dict[str, Any]:
    """Build bounded, persisted metadata state for the TypeSafe recording gate."""
    published_at = getattr(video, "published_at", None)
    state: dict[str, Any] = {
        "title": video.title,
        "channel_name": getattr(video, "channel_name", None),
        "published_at": (
            published_at.isoformat() if published_at is not None else None
        ),
        "duration_seconds": getattr(video, "duration_seconds", None),
        "source_url": getattr(video, "url", None),
    }
    get_metadata = getattr(database, "get_latest_metadata_artifact_for_video", None)
    artifact = get_metadata(video.id) if callable(get_metadata) else None
    if artifact is None:
        return state
    payload = _load_json(Path(artifact.artifact_path))
    raw = payload.get("raw_metadata") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return state

    for key in ("description", "uploader", "channel", "live_status"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            state[key] = value.strip()[:4000]
    for key, limit in (("categories", 10), ("tags", 30)):
        values = raw.get(key)
        if isinstance(values, list):
            state[key] = [
                str(value).strip()[:240]
                for value in values[:limit]
                if str(value).strip()
            ]
    chapters = raw.get("chapters")
    if isinstance(chapters, list):
        state["chapters"] = [
            {
                "title": str(chapter.get("title") or "")[:240],
                "start_time": chapter.get("start_time"),
                "end_time": chapter.get("end_time"),
            }
            for chapter in chapters[:30]
            if isinstance(chapter, dict) and chapter.get("title")
        ]
    state["metadata_artifact_sha256"] = artifact.content_sha256
    return state


def _load_window_override(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    payload = _load_json(path)
    if payload is None:
        return None, None if not path.exists() else "invalid override ignored: could not parse JSON object"
    start_seconds = payload.get("start_seconds")
    end_seconds = payload.get("end_seconds")
    if not isinstance(start_seconds, (int, float)) or not isinstance(end_seconds, (int, float)):
        return None, "invalid override ignored: start_seconds and end_seconds must be numbers"
    start = float(start_seconds)
    end = float(end_seconds)
    if end <= start:
        return None, "invalid override ignored: end_seconds must be greater than start_seconds"
    notes = payload.get("notes")
    updated_at = payload.get("updated_at")
    updated_by = payload.get("updated_by")
    if notes is not None and not isinstance(notes, str):
        return None, "invalid override ignored: notes must be a string when provided"
    if updated_at is not None and not isinstance(updated_at, str):
        return None, "invalid override ignored: updated_at must be a string when provided"
    if updated_by is not None and not isinstance(updated_by, str):
        return None, "invalid override ignored: updated_by must be a string when provided"
    return {
        "start_seconds": start,
        "end_seconds": end,
        "notes": notes,
        "updated_at": updated_at,
        "updated_by": updated_by,
    }, None


def _segment_to_storage(
    database: Database,
    video_id: int,
    artifact: TranscriptArtifact,
    draft: SegmentDraft,
) -> TranscriptSegment:
    return database.add_transcript_segment(
        video_id=video_id,
        artifact_id=artifact.id,
        start_seconds=draft.start_seconds,
        end_seconds=draft.end_seconds,
        text=draft.text,
        label=draft.label,
        speaker_hint=draft.speaker_hint,
        confidence=draft.confidence,
    )


def _format_timestamp(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    total_seconds = max(0, int(seconds))
    minutes, remaining_seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{remaining_seconds:02d}"
    return f"{minutes:02d}:{remaining_seconds:02d}"


def _transcript_duration(drafts: list[SegmentDraft]) -> float | None:
    timed_ends = [draft.end_seconds for draft in drafts if draft.end_seconds is not None]
    return max(timed_ends) if timed_ends else None


def _effective_sermon_window(
    detected_window: SermonWindowResult,
    override: dict[str, Any] | None,
    override_error: str | None,
) -> dict[str, Any]:
    reasons = list(detected_window.reasons)
    source = "detected"
    start_seconds = detected_window.start_seconds
    end_seconds = detected_window.end_seconds
    if override_error:
        reasons.append(override_error)
    if override is not None:
        source = "override"
        start_seconds = float(override["start_seconds"])
        end_seconds = float(override["end_seconds"])
        reasons = ["manual review override applied"]
        if override.get("notes"):
            reasons.append(str(override["notes"]))
    return {
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
        "confidence": detected_window.confidence,
        "reasons": reasons,
        "method": detected_window.method,
        "source": source,
        "included_segment_indexes": detected_window.included_segment_indexes,
        "excluded_segment_indexes": detected_window.excluded_segment_indexes,
        "suspicious_boundary": detected_window.suspicious_boundary,
        "suspicious_boundary_reasons": detected_window.suspicious_boundary_reasons,
    }


def _build_proposed_markdown(
    title: str,
    url: str,
    pastor_slug: str | None,
    transcript_source: TranscriptSourceKind,
    sermon_window: dict[str, Any],
    final_disposition: dict[str, Any],
    guest_flags: GuestSpeakerFlags,
    drafts: list[SegmentDraft],
) -> str:
    body = "\n\n".join(draft.text for draft in drafts)
    if not body.strip():
        body = "(no transcript text available)"

    duration = _transcript_duration(drafts)
    window_start = _format_timestamp(sermon_window.get("start_seconds"))
    window_end = _format_timestamp(sermon_window.get("end_seconds"))
    window_reasons = "; ".join(sermon_window.get("reasons", [])) or "none"
    lines = [
        f"# {title}",
        "",
        f"- Pastor: {pastor_slug or '(unassigned)'}",
        f"- Source: {url}",
        f"- Transcript Source: {transcript_source.value}",
        f"- Duration: {_format_timestamp(duration)}" if duration is not None else "- Duration: unknown",
        f"- Likely Sermon Window: {window_start} - {window_end}",
        f"- Window Confidence: {sermon_window.get('confidence', 0.0):.2f}",
        f"- Window Source: {sermon_window.get('source', 'detected')}",
        f"- Window Reasons: {window_reasons}",
        f"- Final Disposition: {final_disposition.get('status', 'unknown')}",
        f"- Disposition Reasons: {'; '.join(final_disposition.get('reason_codes', [])) or 'none'}",
        f"- Suspicious Boundary: {'yes' if sermon_window.get('suspicious_boundary') else 'no'}",
        (
            f"- Suspicious Boundary Reasons: {'; '.join(sermon_window.get('suspicious_boundary_reasons', []))}"
            if sermon_window.get("suspicious_boundary_reasons")
            else "- Suspicious Boundary Reasons: none"
        ),
        f"- Guest Speaker Suspected: {'yes' if guest_flags.suspected else 'no'}",
        (
            f"- Guest Speaker Reasons: {'; '.join(guest_flags.reasons)}"
            if guest_flags.reasons
            else "- Guest Speaker Reasons: none"
        ),
        "",
        "## Proposed Transcript",
        "",
        body,
        "",
        "## Segment Notes",
        "",
    ]
    for draft in drafts:
        lines.append(
            f"- [{_format_timestamp(draft.start_seconds)} - {_format_timestamp(draft.end_seconds)}] "
            f"{draft.label.value}: {draft.text}"
        )
    lines.append("")
    return "\n".join(lines)


def extract_video(
    database: Database,
    app_paths: AppPaths,
    video_id: int,
    *,
    classifier: str = "rules",
    llm_client: LocalLlmClient | None = None,
    prompt_version: str = "sermon-content-v1",
    context_size: int = 4096,
    progress: Any | None = None,
    recording_verifier_client: LocalLlmClient | None = None,
    recording_verifier_model_digest: str | None = None,
    recording_verifier: RecordingVerifierRunner | None = None,
) -> ExtractionRunResult:
    video = database.get_video_by_id(video_id)
    if video is None:
        raise ValueError(f"Unknown video id: {video_id}")

    pastor = database.get_pastor_by_id(video.pastor_id) if video.pastor_id is not None else None

    transcript_artifact = ensure_canonical_transcript_for_video(database, video.id)

    video_paths = resolve_video_artifact_paths(database, app_paths, video)
    video_paths.extracted.mkdir(parents=True, exist_ok=True)
    database.delete_transcript_segments_for_video(video.id)

    raw_json = _load_json(Path(transcript_artifact.raw_json_path) if transcript_artifact.raw_json_path else None)
    raw_text = _read_text(Path(transcript_artifact.raw_text_path) if transcript_artifact.raw_text_path else None)
    if not raw_text and raw_json is not None and isinstance(raw_json.get("text"), str):
        raw_text = str(raw_json["text"])

    drafts = segment_transcript(raw_text, raw_json)
    persisted_segments = [_segment_to_storage(database, video.id, transcript_artifact, draft) for draft in drafts]
    detected_window = detect_sermon_window(drafts, transcript_source=transcript_artifact.source_kind)
    override_path = video_paths.review / "window_override.json"
    override, override_error = _load_window_override(override_path)
    semantic_projection_window = (
        _manual_override_window_result(drafts, detected_window, override)
        if override is not None
        else None
    )
    verifier = _recording_verifier_runner(
        recording_verifier,
        recording_verifier_client,
        recording_verifier_model_digest,
    )
    classification, hybrid_result = _classify_with_fallback(
        drafts,
        detected_window,
        classifier=classifier,
        llm_client=llm_client,
        prompt_version=prompt_version,
        cache_dir=video_paths.extracted / "inference-cache",
        context_size=context_size,
        progress=progress,
        video_title=video.title,
        recording_metadata=_recording_metadata_state(database, video),
        semantic_classifier=(
            verifier
            if classifier == "typesafe"
            and isinstance(verifier, TypeSafeProductionRecordingVerifier)
            else None
        ),
        manual_override_present=override is not None,
        semantic_projection_window=semantic_projection_window,
    )
    sermon_window = _effective_sermon_window(detected_window, override, override_error)
    if hybrid_result is not None and override is None and hybrid_result.retained_segment_indexes:
        classification["window_arbitration"] = _arbitrate_hybrid_window(
            sermon_window,
            drafts,
            hybrid_result,
            recording_sermon_confirmed=False,
        )
    guest_flags = (
        detect_guest_speaker_flags(
            video_title=video.title,
            drafts=drafts,
            pastor_name=pastor.display_name,
            sermon_window=detected_window,
        )
        if pastor is not None
        else GuestSpeakerFlags(suspected=False, name_candidates=[], reasons=[])
    )
    serialized_segments = [
        {
            "start_seconds": segment.start_seconds,
            "end_seconds": segment.end_seconds,
            "text": segment.text,
            "speaker_hint": segment.speaker_hint,
            "label": segment.label.value,
            "confidence": segment.confidence,
        }
        for segment in persisted_segments
    ]
    preliminary_disposition = build_final_disposition(
        classification,
        sermon_window,
        guest_speaker_suspected=guest_flags.suspected,
    )
    verifier_required = _recording_verification_required(
        preliminary_disposition,
        classification,
    )
    if verifier_required and verifier is not None:
        recording_verification = verifier.verify(
            title=video.title,
            proposed={
                "video_id": video.id,
                "youtube_video_id": video.youtube_video_id,
                "classification": classification,
                "segments": serialized_segments,
            },
            cache_dir=video_paths.extracted / "recording-verifier-cache",
        )
    else:
        recording_verification = _not_required_recording_verification(
            "guest_speaker_safeguard"
            if guest_flags.suspected
            else "verifier_unavailable"
            if verifier_required
            else "base_classifier_resolved"
        )
    classification["recording_verifier_policy_version"] = (
        recording_verification.get("policy_version")
    )
    classification["recording_verification"] = recording_verification
    if hybrid_result is not None and override is None and hybrid_result.retained_segment_indexes:
        classification["window_arbitration"] = _arbitrate_hybrid_window(
            sermon_window,
            drafts,
            hybrid_result,
            recording_sermon_confirmed=(
                recording_verification.get("predicted_outcome") == "sermon"
            ),
            recording_single_sustained_message=(
                _recording_single_sustained_message(recording_verification)
            ),
        )
    reviewed_payload = apply_identity_boundary_review(
        {
            "sermon_window": sermon_window,
            "segments": serialized_segments,
            "classification": classification,
        }
    )
    sermon_window = reviewed_payload["sermon_window"]
    identity_boundary_review = reviewed_payload["identity_boundary_review"]
    final_disposition = build_final_disposition(
        classification,
        sermon_window,
        guest_speaker_suspected=guest_flags.suspected,
        recording_verification=recording_verification,
        identity_boundary_review=identity_boundary_review,
    )
    classification["final_disposition"] = final_disposition
    _refresh_typesafe_topic_projections(
        classification,
        sermon_window,
        final_disposition_status=str(final_disposition.get("status")),
    )

    proposed_text = _build_proposed_markdown(
        video.title,
        video.url,
        pastor.slug if pastor is not None else None,
        transcript_artifact.source_kind,
        sermon_window,
        final_disposition,
        guest_flags,
        drafts,
    )
    proposed_text_path = video_paths.extracted / "proposed.md"
    proposed_json_path = video_paths.extracted / "proposed.json"
    segments_path = video_paths.extracted / "segments.json"
    classification_path = video_paths.extracted / "llm-classification-v1.json"

    proposed_text_path.write_text(proposed_text, encoding="utf-8")
    proposed_json = {
        "video_id": video.id,
        "youtube_video_id": video.youtube_video_id,
        "pastor_slug": pastor.slug if pastor is not None else None,
        "source_url": video.url,
        "transcript_source": transcript_artifact.source_kind.value,
        "transcript_artifact_id": transcript_artifact.id,
        "transcript_artifact_kind": transcript_artifact.artifact_kind,
        "transcript_transformation_version": transcript_artifact.transformation_version,
        "transcript_content_sha256": transcript_artifact.content_sha256,
        "sermon_window": sermon_window,
        "classification": classification,
        "recording_verification": recording_verification,
        "final_disposition": final_disposition,
        "identity_boundary_review": identity_boundary_review,
        "guest_speaker_suspected": guest_flags.suspected,
        "guest_name_candidates": guest_flags.name_candidates,
        "guest_signal_reasons": guest_flags.reasons,
        "segment_count": len(persisted_segments),
        "segments": serialized_segments,
    }
    proposed_json_path.write_text(json.dumps(proposed_json, indent=2, sort_keys=True), encoding="utf-8")
    segments_path.write_text(json.dumps(proposed_json["segments"], indent=2, sort_keys=True), encoding="utf-8")
    classification_path.write_text(json.dumps(classification, indent=2, sort_keys=True), encoding="utf-8")
    (video_paths.extracted / "recording-verification-v1.json").write_text(
        json.dumps(recording_verification, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    extraction_result = database.add_extraction_result(
        video_id=video.id,
        version=1,
        proposed_text_path=str(proposed_text_path),
        proposed_json_path=str(proposed_json_path),
    )
    database.update_video_status(video.id, VideoStatus.EXTRACTED)
    _record_speaker_evidence_safely(
        database,
        app_paths,
        video=video,
        pastor=pastor,
        extraction_result=extraction_result,
        content_disposition=final_disposition,
    )
    return ExtractionRunResult(
        extraction_result=extraction_result,
        segments_path=segments_path,
        proposed_text_path=proposed_text_path,
        proposed_json_path=proposed_json_path,
        segment_count=len(persisted_segments),
    )
