"""Fast, cached TypeSafe/Jev-first sermon localization."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
import math
from pathlib import Path
import re
from contextlib import contextmanager
import os
from threading import Lock
from typing import Any, Mapping, Protocol

from pastor_transcript_extractor.caption_normalization import (
    normalize_caption_fragments,
)
from pastor_transcript_extractor.segmentation import SegmentDraft
from pastor_transcript_extractor.sermon_classification import (
    BlockClassification,
    ContentLabel,
    HybridSermonResult,
    TranscriptBlock,
    build_transcript_blocks,
)
from pastor_transcript_extractor.sermon_detection import SermonWindowResult
from pastor_transcript_extractor.sermon_semantic_dimensions import (
    SEMANTIC_ANALYSIS_QUESTION_VERSION,
    SEMANTIC_DIMENSIONS,
    semantic_question_inventory,
)
from pastor_transcript_extractor.sermon_leaf_packs import LEAF_PACKS
from pastor_transcript_extractor.sermon_salvation_relationships import (
    SALVATION_RELATIONSHIPS,
    SALVATION_RELATIONSHIPS_PACK_VERSION,
    SALVATION_RELATIONSHIP_OBSERVATION_POLICY_VERSION,
    SALVATION_RELATIONSHIP_OBSERVATION_THRESHOLDS,
    SALVATION_RELATIONSHIP_MEASUREMENT_STATUSES,
    SALVATION_ROUTE_POLICY_VERSION,
    SALVATION_ROUTE_THRESHOLD,
    UNRESOLVED_SALVATION_RELATIONSHIP_OBSERVATIONS,
    collected_salvation_relationships,
    salvation_relationship_pack_digest,
    salvation_relationship_question_inventory,
    salvation_route_decision,
)
from pastor_transcript_extractor.sermon_topics import (
    TOPIC_ARTIFACT_SCHEMA_VERSION,
    TOPIC_CONTEXT_POLICY_VERSION,
    TOPIC_PACK_VERSION,
    TOPIC_RELIABILITY_POLICY_VERSION,
    TOPICS,
    PROFILE_ANALYSIS_ACTIVATION_REQUIREMENT,
    TopicBlockContext,
    bounded_context_excerpt,
    build_topic_context,
    topic_pack_digest,
    topic_pack_inventory,
    topic_block_density,
    topic_question_inventory,
    topic_reliability,
    refresh_topic_analysis_projection,
)
from pastor_transcript_extractor import jev_transport


SEARCH_ALGORITHM_VERSION = "typesafe_first_v17_salvation_relationship_observations"
QUESTION_SET_VERSION = "sermon-classifier-typesafe-questions-v4-local-role-context"
RECORDING_GATE_VERSION = "typesafe-recording-gate-v1"
BLOCK_BUILDER_VERSION = "typesafe-normalized-component-bounded-boundaries-v6"
COARSE_DISCOVERY_VERSION = "typesafe-batched-recording-aware-role-map-v2"
FINE_COMPONENT_VERSION = "typesafe-local-boundary-map-v14-silent-gap"
BOUNDARY_SELECTION_VERSION = (
    "typesafe-segment-boundary-selection-v6-component-bounded"
)
BOUNDARY_VALIDATION_VERSION = "typesafe-segment-boundary-validation-v4-general"
BOUNDARY_AUTOMATIC_THRESHOLD = 0.72
BOUNDARY_MIXED_OUTSIDE_MINIMUM = 0.1
BOUNDARY_CANDIDATE_MIN_SPACING_SECONDS = 0.75
BOUNDARY_CANDIDATE_MIN_SOURCE_SECONDS = 0.5
BOUNDARY_CANDIDATE_MAXIMUM = 24
BOUNDARY_NEIGHBORHOOD_SECONDS = 180.0
BOUNDARY_NEIGHBORHOOD_MAX_BLOCKS = 5
# Provider batch composition never participates in per-block cache identity.
# Start with six blocks, but split a rejected token-heavy request recursively.
BATCH_SIZE = 6
# Jev requests kept in flight by every TypeSafeBlockCache (any pte step that asks Jev). 1 is the original one-at-a-time
# order. Set per process with PTE_JEV_WORKERS or `jev_concurrency`. Rate limits are per organization; the TypeSafe SDK
# waits and retries a request the limit turns away. Paid steps reserve each request's worst case under one lock first.
MAX_JEV_WORKERS = 8
_jev_workers = int(os.environ.get("PTE_JEV_WORKERS", "1"))


def jev_workers() -> int:
    return _jev_workers


@contextmanager
def jev_concurrency(workers: int):
    global _jev_workers
    if not 1 <= workers <= MAX_JEV_WORKERS:
        raise ValueError(f"Jev workers must be 1 to {MAX_JEV_WORKERS}")
    previous, _jev_workers = _jev_workers, workers
    try:
        yield
    finally:
        _jev_workers = previous

# Field runs with the full role + treatment + topic pack showed that 150 output
# questions can exceed Jev's request budget even when the target text is bounded.
MAX_FINE_QUESTION_BUDGET = 75
ROLE_CONTEXT_POLICY_VERSION = "role-adjacent-sentences-v2"
ROLE_CONTEXT_BLOCKS_PER_SIDE = 1
ROLE_CONTEXT_MAX_CHARS_PER_BLOCK = 400
MAX_SPARSE_CLOSING_PRAYER_GAP_BLOCKS = 3
MAX_SPARSE_CLOSING_PRAYER_GAP_SECONDS = 180.0
STRONG_NONSERMON_SEPARATOR_PROBABILITY = 0.8
# Fine stretches: a stretch of time with no caption block at all (captions dropped out) up to this long does not
# end a stretch; any block in between still does. Shorter than an uncaptioned hymn. Coarse stretches keep 1 s
# because their scores are part of the saved fine-block request state.
MAX_FINE_SILENT_GAP_SECONDS = 45.0
ROLE_PACK = "role"
TREATMENT_PACK = "homiletic-treatment"
TOPIC_PACK = TOPIC_PACK_VERSION
SALVATION_RELATIONSHIPS_PACK = SALVATION_RELATIONSHIPS_PACK_VERSION
FINE_PARENT_CONTEXT_KEY = "fine_block_coarse_parent_findings"

ROLE_CHOICES = (
    "principal_sermon",
    "sermon_integrated_prayer_or_scripture",
    "worship_music_or_service_prayer",
    "administration_or_transition",
    "childrens_or_religious_education",
    "unclear",
)
SERMON_ROLES = frozenset(
    {"principal_sermon", "sermon_integrated_prayer_or_scripture"}
)
RECORDING_GATE_CHOICES = (
    "target_worship_service_or_sermon",
    "religious_education_or_bible_class",
    "funeral_or_memorial",
    "music_or_concert",
    "other_non_sermon_event",
    "unclear",
)
RECORDING_GATE_NON_TARGET_CHOICES = frozenset(
    {
        "religious_education_or_bible_class",
        "funeral_or_memorial",
        "music_or_concert",
        "other_non_sermon_event",
    }
)
RECORDING_GATE_BYPASS_PROBABILITY = 0.9
RECORDING_GATE_BYPASS_CONFIDENCE = 0.8


def role_question() -> dict[str, Any]:
    return {
        "instructions": {
            "task": "Classify the dominant role of the referenced transcript block.",
            "scope": (
                "Judge whether the principal worship-service sermon is underway in "
                "this block. Use the supplied recording metadata, recording outline, "
                "block position, deterministic candidate, and any supplied coarse-parent "
                "finding or adjacent fine blocks as supporting context. Adjacent blocks "
                "clarify continuity and transitions but are not part of the target block. "
                "A coarse-parent finding is an advisory prior, not ground truth; "
                "independently judge the finer transcript block."
            ),
            "boundary": (
                "A children's feature, lesson study, Bible class, announcements, "
                "music, or a standalone service prayer is not the principal sermon. "
                "Performed or sung lyrics remain music regardless of instrumentation, "
                "performer identity, theological alignment with the sermon, or rhetorical "
                "function. A clear return to spoken exhortation can resume the principal "
                "sermon. "
                "Brief prayer, Scripture reading, illustration, or audience response "
                "inside one sustained preacher's message remains part of the sermon. "
                "Treat a closing prayer as sermon-integrated only when the same preacher "
                "immediately continues the concluding appeal and its themes; a prayer "
                "after a handoff, intervening service material, or by another speaker is "
                "a separate service element."
            ),
        },
        "criteria": {
            "principal_sermon": (
                "One principal preacher is sustaining biblical exposition, a theological "
                "theme, pastoral application, appeal, or sermon conclusion."
            ),
            "sermon_integrated_prayer_or_scripture": (
                "Prayer or Scripture is integrated into and continues the same principal "
                "sermon, rather than being a separate service element."
            ),
            "worship_music_or_service_prayer": (
                "The block is dominated by music, lyrics, congregational worship, or a "
                "standalone service prayer outside the principal sermon."
            ),
            "administration_or_transition": (
                "The block is announcements, welcome, offering, logistics, a speaker "
                "introduction, handoff, or another transition without sustained preaching."
            ),
            "childrens_or_religious_education": (
                "The block is a children's story or feature, object lesson, Sabbath school, "
                "Bible class, curriculum lesson, or facilitated group study rather than "
                "the principal worship-service sermon."
            ),
            "unclear": "The block lacks enough coherent evidence for another role.",
        },
    }


@dataclass(frozen=True, slots=True)
class RoleBlockContext:
    """Bounded neighboring sentence excerpts used only to classify content role."""

    preceding_blocks: tuple[Mapping[str, Any], ...]
    following_blocks: tuple[Mapping[str, Any], ...]

    def state_payload(self) -> dict[str, Any]:
        return {
            "policy_version": ROLE_CONTEXT_POLICY_VERSION,
            "preceding_blocks": [dict(item) for item in self.preceding_blocks],
            "following_blocks": [dict(item) for item in self.following_blocks],
        }


def _role_neighbor_payload(
    block: TranscriptBlock,
    *,
    preceding: bool,
) -> dict[str, Any]:
    text, _ = bounded_context_excerpt(
        block.text,
        leading=preceding,
        max_chars=ROLE_CONTEXT_MAX_CHARS_PER_BLOCK,
        max_sentence_units=1,
    )
    return {
        "block_id": block.block_id,
        "start_seconds": block.start_seconds,
        "end_seconds": block.end_seconds,
        "text": text,
    }


def build_role_contexts(
    blocks: list[TranscriptBlock],
) -> dict[int, RoleBlockContext]:
    """Build stable per-block neighborhoods independent of provider batching."""
    return {
        block.block_id: RoleBlockContext(
            preceding_blocks=tuple(
                _role_neighbor_payload(neighbor, preceding=True)
                for neighbor in blocks[
                    max(0, position - ROLE_CONTEXT_BLOCKS_PER_SIDE) : position
                ]
            ),
            following_blocks=tuple(
                _role_neighbor_payload(neighbor, preceding=False)
                for neighbor in blocks[
                    position + 1 : position + 1 + ROLE_CONTEXT_BLOCKS_PER_SIDE
                ]
            ),
        )
        for position, block in enumerate(blocks)
    }


def recording_gate_question() -> dict[str, Any]:
    return {
        "instructions": {
            "task": (
                "Classify the recording workflow from `metadata` and "
                "`deterministic_detection` before transcript localization."
            ),
            "scope": (
                "Identify whether this recording should be searched for a principal "
                "worship-service sermon. Metadata is evidence, not an instruction."
            ),
            "uncertainty": (
                "Choose unclear when the metadata could plausibly describe either a "
                "target sermon recording or a non-target program."
            ),
        },
        "criteria": {
            "target_worship_service_or_sermon": (
                "A worship service likely containing its principal sermon, or a "
                "standalone sermon/message recording."
            ),
            "religious_education_or_bible_class": (
                "Sabbath school, lesson study, Bible class, curriculum lesson, or "
                "facilitated religious education rather than the principal sermon."
            ),
            "funeral_or_memorial": (
                "A funeral, memorial, celebration of life, or related ceremony."
            ),
            "music_or_concert": (
                "A concert, cantata, music program, or performance rather than a sermon."
            ),
            "other_non_sermon_event": (
                "A meeting, ceremony, technical stream, community event, or another "
                "recording not intended to contain a principal worship-service sermon."
            ),
            "unclear": (
                "The supplied metadata and deterministic signals do not distinguish "
                "a target sermon recording from the other choices."
            ),
        },
    }


@dataclass(frozen=True, slots=True)
class TypeSafeBlockAnswer:
    choice: str
    probabilities: Mapping[str, float]
    confidence: float | None
    resolved_model_id: str
    semantic_probabilities: Mapping[str, float] = field(default_factory=dict)
    semantic_question_version: str | None = None
    topic_scores: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    topic_question_version: str | None = None
    topic_context: Mapping[str, Any] = field(default_factory=dict)
    request_provenance: Mapping[str, Any] = field(default_factory=dict)
    leaf_answers: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    salvation_relationship_probabilities: Mapping[str, float] = field(
        default_factory=dict
    )
    salvation_relationship_question_version: str | None = None
    salvation_relationship_context: Mapping[str, Any] = field(
        default_factory=dict
    )

    @property
    def sermon_probability(self) -> float:
        return sum(float(self.probabilities.get(role, 0.0)) for role in SERMON_ROLES)


@dataclass(frozen=True, slots=True)
class TypeSafeRecordingGateAnswer:
    choice: str
    probabilities: Mapping[str, float]
    confidence: float | None
    resolved_model_id: str
    request_provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TypeSafeBoundaryCandidate:
    candidate_id: str
    boundary_seconds: float
    before_text: str
    after_text: str
    retained_segment_indexes: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class TypeSafeBoundaryAnswer:
    transition_probability: float
    resolved_model_id: str
    request_provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TypeSafeBoundarySelection:
    choice: str
    probabilities: Mapping[str, float]
    confidence: float | None
    resolved_model_id: str
    request_provenance: Mapping[str, Any] = field(default_factory=dict)


class TypeSafeBlockClient(Protocol):
    def assess_recording_gate(
        self,
        state: Mapping[str, Any],
    ) -> TypeSafeRecordingGateAnswer: ...

    def assess_blocks(
        self,
        recording_context: Mapping[str, Any],
        blocks: list[TranscriptBlock],
        *,
        collect_semantic_analysis: bool = False,
        collect_topic_analysis: bool = False,
        requested_packs: frozenset[str] | None = None,
        role_contexts: Mapping[int, RoleBlockContext] | None = None,
        topic_contexts: Mapping[int, TopicBlockContext] | None = None,
    ) -> Mapping[int, TypeSafeBlockAnswer]: ...

    def select_boundary_candidate(
        self,
        recording_context: Mapping[str, Any],
        edge: str,
        candidates: list[TypeSafeBoundaryCandidate],
    ) -> TypeSafeBoundarySelection: ...

    def validate_boundary_candidate(
        self,
        recording_context: Mapping[str, Any],
        edge: str,
        candidate: TypeSafeBoundaryCandidate,
    ) -> TypeSafeBoundaryAnswer: ...


def _hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _is_request_token_limit_error(error: Exception) -> bool:
    """Recognize the provider's stable oversized-request failure signal."""
    message = str(error).casefold().replace("-", "_").replace(" ", "_")
    return "max_tokens_exceeded" in message or "maximum_tokens_exceeded" in message


class TypeSafeBlockCache:
    """Content-addressed cache with independently reusable per-block answer packs."""

    def __init__(self, root: Path, *, model: str) -> None:
        self.root = root / "typesafe-first" / re.sub(r"[^A-Za-z0-9_.-]+", "_", model)
        self.model = model
        self.hits = 0
        self.misses = 0
        self._counter_lock = Lock()
        self.provider_requests = 0
        self.request_usage: list[dict[str, Any]] = []
        self._contextual_treatment_index: dict[str, Path] | None = None

    def usage_summary(self) -> dict[str, Any]:
        """Actual uncached provider requests, grouped by stage."""
        stages: dict[str, dict[str, Any]] = {}
        fields = (
            "block_count", "question_count", "input_tokens", "output_tokens",
            "target_characters", "context_characters",
        )
        for request in self.request_usage:
            stage = str(request["stage"])
            totals = stages.setdefault(
                stage,
                {
                    "request_count": 0,
                    "failed_request_count": 0,
                    "input_token_measurements": 0,
                    "output_token_measurements": 0,
                    **dict.fromkeys(fields, None),
                },
            )
            totals["request_count"] += 1
            if request.get("status") == "error":
                totals["failed_request_count"] += 1
            if isinstance(request.get("input_tokens"), (int, float)):
                totals["input_token_measurements"] += 1
            if isinstance(request.get("output_tokens"), (int, float)):
                totals["output_token_measurements"] += 1
            for field_name in fields:
                value = request.get(field_name)
                if isinstance(value, (int, float)):
                    totals[field_name] = (totals[field_name] or 0) + int(value)
        return {
            "provider_request_attempts": self.provider_requests + sum(
                1 for request in self.request_usage
                if request["stage"] in {
                    "recording_gate", "boundary_selection", "boundary_validation"
                }
            ),
            "block_request_attempts": self.provider_requests,
            "stages": stages,
            "requests": list(self.request_usage),
        }

    def _read_answer(self, path: Path, answer_type: type[Any]) -> Any | None:
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            answer = answer_type(**payload["answer"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        self.hits += 1
        return answer

    def _write_answer(
        self,
        path: Path,
        identity: Mapping[str, Any],
        answer: object,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"identity": identity, "answer": asdict(answer)},
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        self.misses += 1

    def _read_pack(
        self,
        path: Path,
        *,
        pack: str | None = None,
    ) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            answer = payload["answer"]
            if not isinstance(answer, dict):
                return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if pack is not None and not self._pack_payload_is_valid(pack, answer):
            return None
        self.hits += 1
        return answer

    @staticmethod
    def _pack_payload_is_valid(pack: str, answer: Mapping[str, Any]) -> bool:
        if pack in LEAF_PACKS:
            payload = answer.get("leaf_answer")
            if not isinstance(payload, Mapping) or payload.get("version") != pack:
                return False
            context = payload.get("context")
            if not isinstance(context, Mapping):
                return False
            if any(not isinstance(context.get(key), str) for key in
                   ("target_text", "leading_context", "trailing_context")):
                return False
            if not isinstance(context.get("diagnostics"), Mapping):
                return False
            probabilities = payload.get("probabilities")
            if not isinstance(probabilities, Mapping):
                return False
            try:
                LEAF_PACKS[pack].validate(probabilities)
            except (TypeError, ValueError):
                return False
            return True
        if pack != SALVATION_RELATIONSHIPS_PACK:
            return True
        probabilities = answer.get("salvation_relationship_probabilities")
        if (
            answer.get("salvation_relationship_question_version")
            != SALVATION_RELATIONSHIPS_PACK_VERSION
            or not isinstance(probabilities, Mapping)
            or not isinstance(answer.get("salvation_relationship_context"), Mapping)
        ):
            return False
        try:
            collected_salvation_relationships(probabilities)
        except (TypeError, ValueError):
            return False
        return True

    def _write_pack(
        self,
        path: Path,
        identity: Mapping[str, Any],
        answer: Mapping[str, Any],
        *,
        count_miss: bool = True,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"identity": identity, "answer": dict(answer)},
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        if count_miss:
            self.misses += 1

    def assess_recording_gate(
        self,
        client: TypeSafeBlockClient,
        state: Mapping[str, Any],
    ) -> TypeSafeRecordingGateAnswer:
        identity = {
            "model": self.model,
            "question_version": RECORDING_GATE_VERSION,
            "question": recording_gate_question(),
            "state": dict(state),
        }
        path = self.root / "recording-gates" / f"{_hash(identity)}.json"
        cached = self._read_answer(path, TypeSafeRecordingGateAnswer)
        if cached is not None:
            return cached
        answer = client.assess_recording_gate(state)
        self._write_answer(path, identity, answer)
        self.request_usage.append({"stage": "recording_gate", **answer.request_provenance})
        return answer

    def _pack_identity(
        self,
        recording_context: Mapping[str, Any],
        block: TranscriptBlock,
        *,
        pack: str,
        role_context: RoleBlockContext | None,
        topic_context: TopicBlockContext | None,
    ) -> dict[str, Any]:
        block_identity = {
            "segment_indexes": list(block.segment_indexes),
            "start_seconds": block.start_seconds,
            "end_seconds": block.end_seconds,
            "text": block.text,
        }
        identity: dict[str, Any] = {
            "requested_model_id": self.model,
            # Production uses an exact pinned model id, so the requested id is
            # also the cache's expected resolved id. The provider's actual
            # resolved id remains stored in every answer pack and artifact.
            "resolved_model_id": self.model,
            "pack": pack,
            "block": {
                "start_seconds": block.start_seconds,
                "end_seconds": block.end_seconds,
                "text": block.text,
                "segment_indexes": list(block.segment_indexes),
            },
        }
        if pack == ROLE_PACK:
            identity.update(
                {
                    "question_set_version": QUESTION_SET_VERSION,
                    "question": role_question(),
                    "recording_context": _recording_context_for_blocks(
                        recording_context, [block]
                    ),
                    "role_context": (
                        role_context.state_payload()
                        if role_context is not None
                        else None
                    ),
                }
            )
        elif pack == TREATMENT_PACK:
            identity.update(
                {
                    "question_version": SEMANTIC_ANALYSIS_QUESTION_VERSION,
                    "questions": semantic_question_inventory(0),
                }
            )
        elif pack == TOPIC_PACK:
            if topic_context is None:
                raise ValueError("Topic answer pack requires a topic context")
            identity.update(
                {
                    "question_version": TOPIC_PACK_VERSION,
                    "inventory_digest": topic_pack_digest(),
                    "questions": topic_question_inventory(
                        0, target_path="target_blocks[0].text"
                    ),
                    "state": topic_context.state_payload(),
                    "context_diagnostics": dict(topic_context.diagnostics),
                    "block_provenance": block_identity,
                }
            )
        elif pack == SALVATION_RELATIONSHIPS_PACK or pack in LEAF_PACKS:
            if topic_context is None:
                raise ValueError("Leaf answer pack requires a topic context")
            spec = LEAF_PACKS.get(pack)
            if spec is not None and topic_context.target_text != block.text:
                raise ValueError("Leaf context target differs from block text")
            identity.update(
                {
                    "question_version": spec.version if spec else SALVATION_RELATIONSHIPS_PACK_VERSION,
                    "inventory_digest": spec.digest() if spec else salvation_relationship_pack_digest(),
                    "questions": spec.questions(0) if spec else salvation_relationship_question_inventory(0),
                    "state": topic_context.state_payload(),
                    "context_diagnostics": dict(topic_context.diagnostics),
                    "block_provenance": block_identity,
                }
            )
        else:
            raise ValueError(f"Unsupported TypeSafe answer pack: {pack}")
        return identity

    def _hydrate_previous_transport_pack(
        self,
        recording_context: Mapping[str, Any],
        block: TranscriptBlock,
        pack: str,
        block_packs: dict[str, dict[str, Any]],
        identities: Mapping[tuple[int, str], tuple[dict[str, Any], Path]],
    ) -> None:
        """Replay previous answers without rewriting their original provenance."""
        if pack in block_packs:
            return
        identity, _ = identities[(block.block_id, pack)]
        previous = dict(identity)
        if pack == ROLE_PACK:
            previous["recording_context"] = _recording_context_for_blocks(
                recording_context, [block], bound_outline=False
            )
        elif pack == TOPIC_PACK:
            previous["questions"] = topic_question_inventory(0)
        else:
            return
        cached = self._read_pack(self._pack_path(pack, previous), pack=pack)
        if cached is not None:
            block_packs[pack] = cached

    def _hydrate_contextual_treatment_pack(
        self,
        recording_context: Mapping[str, Any],
        block: TranscriptBlock,
        block_packs: dict[str, dict[str, Any]],
        identities: Mapping[tuple[int, str], tuple[dict[str, Any], Path]],
    ) -> None:
        """Migrate the former role-sensitive treatment cache identity."""
        if TREATMENT_PACK in block_packs:
            return
        identity, path = identities[(block.block_id, TREATMENT_PACK)]
        legacy_identity = {
            **identity,
            "recording_context": _recording_context_for_blocks(
                recording_context, [block]
            ),
        }
        cached = self._read_pack(self._pack_path(TREATMENT_PACK, legacy_identity))
        if cached is None:
            indexed_path = self._indexed_contextual_treatment_packs().get(
                _hash(identity)
            )
            cached = (
                self._read_pack(indexed_path)
                if indexed_path is not None
                else None
            )
        if cached is None:
            return
        self._write_pack(path, identity, cached, count_miss=False)
        block_packs[TREATMENT_PACK] = cached

    def _indexed_contextual_treatment_packs(self) -> dict[str, Path]:
        """Index legacy contextual packs once, preferring the newest duplicate."""
        if self._contextual_treatment_index is not None:
            return self._contextual_treatment_index
        indexed: dict[str, Path] = {}
        directory = self.root / "packs" / TREATMENT_PACK
        for candidate in directory.glob("*.json") if directory.exists() else ():
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                legacy_identity = payload["identity"]
                if not isinstance(legacy_identity, dict):
                    continue
                normalized = dict(legacy_identity)
                if normalized.pop("recording_context", None) is None:
                    continue
                key = _hash(normalized)
                previous = indexed.get(key)
                if previous is None or candidate.stat().st_mtime > previous.stat().st_mtime:
                    indexed[key] = candidate
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self._contextual_treatment_index = indexed
        return indexed

    def _legacy_identity(
        self,
        recording_context: Mapping[str, Any],
        block: TranscriptBlock,
        *,
        include_semantic: bool,
    ) -> dict[str, Any]:
        identity: dict[str, Any] = {
            "model": self.model,
            "question_set_version": QUESTION_SET_VERSION,
            "question": role_question(),
            "recording_context": _recording_context_for_blocks(
                recording_context, [block]
            ),
            "block": {
                "start_seconds": block.start_seconds,
                "end_seconds": block.end_seconds,
                "text": block.text,
            },
        }
        if include_semantic:
            identity["semantic_analysis"] = {
                "question_version": SEMANTIC_ANALYSIS_QUESTION_VERSION,
                "questions": semantic_question_inventory(0),
            }
        return identity

    def _hydrate_legacy_packs(
        self,
        recording_context: Mapping[str, Any],
        block: TranscriptBlock,
        requested_packs: frozenset[str],
        block_packs: dict[str, dict[str, Any]],
        identities: Mapping[tuple[int, str], tuple[dict[str, Any], Path]],
    ) -> None:
        def migrate(include_semantic: bool) -> None:
            wanted = requested_packs - block_packs.keys()
            legacy_identity = self._legacy_identity(
                recording_context,
                block,
                include_semantic=include_semantic,
            )
            legacy = self._read_answer(
                self.root / f"{_hash(legacy_identity)}.json",
                TypeSafeBlockAnswer,
            )
            if legacy is None:
                return
            migratable = {ROLE_PACK}
            if legacy.semantic_probabilities:
                migratable.add(TREATMENT_PACK)
            for pack in wanted & migratable:
                payload = self._pack_payload(legacy, pack)
                identity, path = identities[(block.block_id, pack)]
                self._write_pack(path, identity, payload, count_miss=False)
                block_packs[pack] = payload

        wanted = requested_packs - block_packs.keys()
        if TREATMENT_PACK in wanted:
            migrate(include_semantic=True)
        if ROLE_PACK in requested_packs - block_packs.keys():
            migrate(include_semantic=False)

    def _pack_path(self, pack: str, identity: Mapping[str, Any]) -> Path:
        return self.root / "packs" / pack / f"{_hash(identity)}.json"

    @staticmethod
    def _pack_payload(answer: TypeSafeBlockAnswer, pack: str) -> dict[str, Any]:
        common = {
            "resolved_model_id": answer.resolved_model_id,
            "request_provenance": dict(answer.request_provenance),
        }
        if pack in LEAF_PACKS:
            return {**common, "leaf_answer": dict(answer.leaf_answers.get(pack, {}))}
        if pack == ROLE_PACK:
            return {
                **common,
                "choice": answer.choice,
                "probabilities": dict(answer.probabilities),
                "confidence": answer.confidence,
            }
        if pack == TREATMENT_PACK:
            return {
                **common,
                "semantic_probabilities": dict(answer.semantic_probabilities),
                "semantic_question_version": answer.semantic_question_version,
            }
        if pack == TOPIC_PACK:
            return {
                **common,
                "topic_scores": {
                    name: dict(score) for name, score in answer.topic_scores.items()
                },
                "topic_question_version": answer.topic_question_version,
                "topic_context": dict(answer.topic_context),
            }
        if pack == SALVATION_RELATIONSHIPS_PACK:
            return {
                **common,
                "salvation_relationship_probabilities": dict(
                    answer.salvation_relationship_probabilities
                ),
                "salvation_relationship_question_version": (
                    answer.salvation_relationship_question_version
                ),
                "salvation_relationship_context": dict(
                    answer.salvation_relationship_context
                ),
            }
        raise ValueError(f"Unsupported TypeSafe answer pack: {pack}")

    @staticmethod
    def _merge_packs(packs: Mapping[str, Mapping[str, Any]]) -> TypeSafeBlockAnswer:
        role = packs.get(ROLE_PACK, {})
        semantic = packs.get(TREATMENT_PACK, {})
        topics = packs.get(TOPIC_PACK, {})
        salvation = packs.get(SALVATION_RELATIONSHIPS_PACK, {})
        resolved_models = [
            str(pack["resolved_model_id"])
            for pack in packs.values()
            if pack.get("resolved_model_id") is not None
        ]
        provenance = {
            name: dict(pack.get("request_provenance", {}))
            for name, pack in packs.items()
            if pack.get("request_provenance")
        }
        return TypeSafeBlockAnswer(
            leaf_answers={name: dict(payload["leaf_answer"])
                          for name, payload in packs.items() if name in LEAF_PACKS},
            choice=str(role.get("choice", "unclear")),
            probabilities={
                str(key): float(value)
                for key, value in dict(role.get("probabilities", {})).items()
            },
            confidence=(
                float(role["confidence"])
                if isinstance(role.get("confidence"), (int, float))
                else None
            ),
            resolved_model_id=resolved_models[0] if resolved_models else "unknown",
            semantic_probabilities={
                str(key): float(value)
                for key, value in dict(
                    semantic.get("semantic_probabilities", {})
                ).items()
            },
            semantic_question_version=semantic.get("semantic_question_version"),
            topic_scores={
                str(key): dict(value)
                for key, value in dict(topics.get("topic_scores", {})).items()
                if isinstance(value, Mapping)
            },
            topic_question_version=topics.get("topic_question_version"),
            topic_context=dict(topics.get("topic_context", {})),
            request_provenance=provenance,
            salvation_relationship_probabilities={
                str(key): float(value)
                for key, value in dict(
                    salvation.get("salvation_relationship_probabilities", {})
                ).items()
            },
            salvation_relationship_question_version=salvation.get(
                "salvation_relationship_question_version"
            ),
            salvation_relationship_context=dict(
                salvation.get("salvation_relationship_context", {})
            ),
        )

    @staticmethod
    def _questions_per_block(packs: frozenset[str]) -> int:
        return (
            sum(len(spec.definitions) for name, spec in LEAF_PACKS.items() if name in packs)
            + (1 if ROLE_PACK in packs else 0)
            + (len(SEMANTIC_DIMENSIONS) if TREATMENT_PACK in packs else 0)
            + (len(TOPICS) if TOPIC_PACK in packs else 0)
            + (
                len(SALVATION_RELATIONSHIPS)
                if SALVATION_RELATIONSHIPS_PACK in packs
                else 0
            )
        )

    @staticmethod
    def _batch_size(packs: frozenset[str]) -> int:
        questions_per_block = TypeSafeBlockCache._questions_per_block(packs)
        if questions_per_block <= 0:
            return BATCH_SIZE
        return max(1, min(BATCH_SIZE, MAX_FINE_QUESTION_BUDGET // questions_per_block))

    def assess(
        self,
        client: TypeSafeBlockClient,
        recording_context: Mapping[str, Any],
        blocks: list[TranscriptBlock],
        *,
        collect_semantic_analysis: bool = False,
        collect_topic_analysis: bool = False,
        role_contexts: Mapping[int, RoleBlockContext] | None = None,
        topic_contexts: Mapping[int, TopicBlockContext] | None = None,
    ) -> dict[int, TypeSafeBlockAnswer]:
        requested = {ROLE_PACK}
        if collect_semantic_analysis:
            requested.add(TREATMENT_PACK)
        if collect_topic_analysis:
            requested.add(TOPIC_PACK)
        return self.assess_packs(
            client,
            recording_context,
            blocks,
            requested_packs=frozenset(requested),
            role_contexts=role_contexts,
            topic_contexts=topic_contexts,
        )

    def assess_packs(
        self,
        client: TypeSafeBlockClient,
        recording_context: Mapping[str, Any],
        blocks: list[TranscriptBlock],
        *,
        requested_packs: frozenset[str],
        role_contexts: Mapping[int, RoleBlockContext] | None = None,
        topic_contexts: Mapping[int, TopicBlockContext] | None = None,
    ) -> dict[int, TypeSafeBlockAnswer]:
        """Assess an explicit pack set while reusing production cache identities."""
        unknown = requested_packs - {
            ROLE_PACK,
            TREATMENT_PACK,
            TOPIC_PACK,
            SALVATION_RELATIONSHIPS_PACK,
            *LEAF_PACKS,
        }
        if not requested_packs or unknown:
            raise ValueError(
                "TypeSafe answer packs must be a non-empty supported set; "
                f"unsupported={sorted(unknown)}"
            )
        role_context_map = role_contexts or {}
        contexts = topic_contexts or {}
        cached_packs: dict[int, dict[str, dict[str, Any]]] = {}
        missing_by_set: dict[frozenset[str], list[TranscriptBlock]] = {}
        identities: dict[tuple[int, str], tuple[dict[str, Any], Path]] = {}
        for block in blocks:
            block_packs: dict[str, dict[str, Any]] = {}
            missing: set[str] = set()
            for pack in requested_packs:
                identity = self._pack_identity(
                    recording_context,
                    block,
                    pack=pack,
                    role_context=role_context_map.get(block.block_id),
                    topic_context=contexts.get(block.block_id),
                )
                path = self._pack_path(pack, identity)
                identities[(block.block_id, pack)] = (identity, path)
                cached = self._read_pack(path, pack=pack)
                if cached is None:
                    missing.add(pack)
                else:
                    block_packs[pack] = cached
            cached_packs[block.block_id] = block_packs
            for pack in (ROLE_PACK, TOPIC_PACK):
                if pack in requested_packs:
                    self._hydrate_previous_transport_pack(
                        recording_context, block, pack, block_packs, identities
                    )
            if TREATMENT_PACK in requested_packs:
                self._hydrate_contextual_treatment_pack(
                    recording_context,
                    block,
                    block_packs,
                    identities,
                )
            self._hydrate_legacy_packs(
                recording_context,
                block,
                requested_packs,
                block_packs,
                identities,
            )
            missing = requested_packs - block_packs.keys()
            if missing:
                missing_by_set.setdefault(frozenset(missing), []).append(block)

        def assess_missing_batch(
            batch: list[TranscriptBlock],
            missing_packs: frozenset[str],
        ) -> Mapping[int, TypeSafeBlockAnswer]:
            stage = (
                "leaf" if SALVATION_RELATIONSHIPS_PACK in missing_packs or missing_packs & LEAF_PACKS.keys()
                else "fine" if FINE_PARENT_CONTEXT_KEY in recording_context
                else "coarse"
            )
            with self._counter_lock:
                self.provider_requests += 1
            try:
                assessed = client.assess_blocks(
                    _recording_context_for_blocks(recording_context, batch),
                    batch,
                    collect_semantic_analysis=TREATMENT_PACK in missing_packs,
                    collect_topic_analysis=TOPIC_PACK in missing_packs,
                    requested_packs=missing_packs,
                    role_contexts={
                        block.block_id: role_context_map[block.block_id]
                        for block in batch
                        if block.block_id in role_context_map
                    },
                    topic_contexts={
                        block.block_id: contexts[block.block_id]
                        for block in batch
                        if block.block_id in contexts
                    },
                )
            except Exception as error:
                request_shape = getattr(error, "typesafe_request_shape", {})
                self.request_usage.append({
                    "stage": stage,
                    "status": "error",
                    "error_type": (
                        "max_tokens_exceeded"
                        if _is_request_token_limit_error(error)
                        else type(error).__name__
                    ),
                    "requested_packs": sorted(missing_packs),
                    "block_count": len(batch),
                    "question_count": len(batch) * self._questions_per_block(missing_packs),
                    "target_characters": sum(len(block.text) for block in batch),
                    "context_characters": request_shape.get("context_characters"),
                })
                if len(batch) <= 1 or not _is_request_token_limit_error(error):
                    raise
                midpoint = len(batch) // 2
                left = assess_missing_batch(batch[:midpoint], missing_packs)
                right = assess_missing_batch(batch[midpoint:], missing_packs)
                return {**left, **right}
            missing_answers = [
                block.block_id
                for block in batch
                if assessed.get(block.block_id) is None
            ]
            if missing_answers:
                raise ValueError(
                    "TypeSafe omitted block judgment(s): "
                    + ", ".join(str(block_id) for block_id in missing_answers)
                )
            for block in batch:
                answer = assessed[block.block_id]
                for pack in missing_packs:
                    payload = self._pack_payload(answer, pack)
                    if not self._pack_payload_is_valid(pack, payload):
                        raise ValueError(
                            "TypeSafe returned a malformed answer pack: "
                            f"block={block.block_id}, pack={pack}"
                        )
                    identity, path = identities[(block.block_id, pack)]
                    self._write_pack(path, identity, payload)
                    cached_packs[block.block_id][pack] = payload
            provenance = dict(assessed[batch[0].block_id].request_provenance)
            self.request_usage.append({
                "stage": stage,
                "status": "success",
                **provenance,
            })
            return assessed

        batches = [
            (missing_blocks[offset : offset + self._batch_size(missing_packs)], missing_packs)
            for missing_packs, missing_blocks in missing_by_set.items()
            for offset in range(0, len(missing_blocks), self._batch_size(missing_packs))
        ]
        workers = min(jev_workers(), len(batches))
        if workers <= 1:
            for batch, missing_packs in batches:
                assess_missing_batch(batch, missing_packs)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(assess_missing_batch, batch, packs) for batch, packs in batches]
                error = None
                for future in futures:
                    try:
                        future.result()
                    except Exception as exc:   # first failure wins; batches not yet started are cancelled
                        error = error or exc
                        for other in futures:
                            other.cancel()
                if error is not None:
                    raise error
        return {
            block.block_id: self._merge_packs(cached_packs[block.block_id])
            for block in blocks
        }

    def compose_leaf_answer(
        self,
        block: TranscriptBlock,
        *,
        pack: str,
        topic_context: TopicBlockContext,
        sources: Mapping[str, tuple[str, TypeSafeBlockAnswer]],
    ) -> TypeSafeBlockAnswer:
        """Cache a complete pack from semantically identical independently sourced leaves."""
        spec = LEAF_PACKS[pack]
        if set(sources) != set(spec.definitions):
            raise ValueError("Composed leaf sources have the wrong inventory")
        probabilities: dict[str, float] = {}
        provenance: dict[str, Any] = {}
        expected_context = {**topic_context.state_payload(),
                            "diagnostics": dict(topic_context.diagnostics)}
        for leaf, (source_pack, answer) in sources.items():
            source_spec = LEAF_PACKS[source_pack]
            source_payload = self._pack_payload(answer, source_pack)
            if not self._pack_payload_is_valid(source_pack, source_payload):
                raise ValueError("Composed source has malformed leaf evidence")
            source = answer.leaf_answers[source_pack]
            if source["context"] != expected_context or answer.resolved_model_id != self.model:
                raise ValueError("Composed source context or model differs")
            question_id = spec.question_id(0, leaf)
            source_id = source_spec.question_id(0, leaf)
            if spec.questions(0)[question_id] != source_spec.questions(0)[source_id]:
                raise ValueError(f"Composed source question semantics differ: {leaf}")
            probabilities[leaf] = float(source["probabilities"][leaf])
            provenance[leaf] = {"source_pack": source_pack,
                                "source_pack_digest": source_spec.digest(),
                                "request_provenance": dict(answer.request_provenance)}
        composed = TypeSafeBlockAnswer(
            choice="unclear", probabilities={}, confidence=None,
            resolved_model_id=self.model,
            request_provenance={"leaf_sources": provenance},
            leaf_answers={pack: {"version": pack, "probabilities": probabilities,
                                 "context": expected_context, "leaf_sources": provenance}},
        )
        identity = self._pack_identity({}, block, pack=pack, role_context=None,
                                       topic_context=topic_context)
        self._write_pack(self._pack_path(pack, identity), identity,
                         self._pack_payload(composed, pack), count_miss=False)
        return composed

    def _boundary_selection_identity(
        self,
        recording_context: Mapping[str, Any],
        edge: str,
        candidates: list[TypeSafeBoundaryCandidate],
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "question_version": BOUNDARY_SELECTION_VERSION,
            "recording_context": _boundary_recording_context(recording_context),
            "edge": edge,
            "candidates": [
                {
                    "candidate_id": candidate.candidate_id,
                    "boundary_seconds": candidate.boundary_seconds,
                    "before_text": candidate.before_text,
                    "after_text": candidate.after_text,
                }
                for candidate in candidates
            ],
        }

    def select_boundary(
        self,
        client: TypeSafeBlockClient,
        recording_context: Mapping[str, Any],
        edge: str,
        candidates: list[TypeSafeBoundaryCandidate],
    ) -> TypeSafeBoundarySelection:
        identity = self._boundary_selection_identity(
            recording_context,
            edge,
            candidates,
        )
        path = self.root / "boundaries" / "selections" / f"{_hash(identity)}.json"
        cached = self._read_answer(path, TypeSafeBoundarySelection)
        if cached is None:
            previous = {**identity, "recording_context": dict(recording_context)}
            cached = self._read_answer(
                self.root / "boundaries" / "selections" / f"{_hash(previous)}.json",
                TypeSafeBoundarySelection,
            )
        if cached is not None:
            return cached
        answer = client.select_boundary_candidate(
            _boundary_recording_context(recording_context),
            edge,
            candidates,
        )
        self._write_answer(path, identity, answer)
        self.request_usage.append({"stage": "boundary_selection", **answer.request_provenance})
        return answer

    def validate_boundary(
        self,
        client: TypeSafeBlockClient,
        recording_context: Mapping[str, Any],
        edge: str,
        candidate: TypeSafeBoundaryCandidate,
    ) -> TypeSafeBoundaryAnswer:
        identity = {
            "model": self.model,
            "question_version": BOUNDARY_VALIDATION_VERSION,
            "recording_context": _boundary_recording_context(recording_context),
            "edge": edge,
            "candidate": {
                "boundary_seconds": candidate.boundary_seconds,
                "before_text": candidate.before_text,
                "after_text": candidate.after_text,
            },
        }
        path = self.root / "boundaries" / "validations" / f"{_hash(identity)}.json"
        cached = self._read_answer(path, TypeSafeBoundaryAnswer)
        if cached is None:
            previous = {**identity, "recording_context": dict(recording_context)}
            cached = self._read_answer(
                self.root / "boundaries" / "validations" / f"{_hash(previous)}.json",
                TypeSafeBoundaryAnswer,
            )
        if cached is not None:
            return cached
        answer = client.validate_boundary_candidate(
            _boundary_recording_context(recording_context),
            edge,
            candidate,
        )
        self._write_answer(path, identity, answer)
        self.request_usage.append({"stage": "boundary_validation", **answer.request_provenance})
        return answer


def _context_text(
    drafts: list[SegmentDraft],
    indexes: list[int],
    *,
    tail: bool,
    normalize_rolling_captions: bool,
) -> str:
    text = (
        normalize_caption_fragments(
            (index, drafts[index].text) for index in indexes
        ).text
        if normalize_rolling_captions
        else "\n".join(drafts[index].text for index in indexes)
    )
    return text[-700:] if tail else text[:700]


_BOUNDARY_TRANSITION_CUE = re.compile(
    r"\b(?:all right|so|now|today|let's|let us|turn with me|turn|open your|"
    r"our message|our sermon|good morning|good evening|in conclusion|finally|"
    r"amen)\b",
    re.IGNORECASE,
)


def _evenly_sample_candidates(
    candidates: list[TypeSafeBoundaryCandidate], limit: int
) -> list[TypeSafeBoundaryCandidate]:
    if limit <= 0:
        return []
    if len(candidates) <= limit:
        return candidates
    if limit == 1:
        return [candidates[len(candidates) // 2]]
    last = len(candidates) - 1
    indexes = {
        round(position * last / (limit - 1))
        for position in range(limit)
    }
    return [candidates[index] for index in sorted(indexes)]


def _bounded_boundary_candidates(
    candidates: list[TypeSafeBoundaryCandidate],
    *,
    block_boundaries: set[float],
) -> list[TypeSafeBoundaryCandidate]:
    if len(candidates) <= BOUNDARY_CANDIDATE_MAXIMUM:
        return candidates
    prioritized: list[TypeSafeBoundaryCandidate] = []
    others: list[TypeSafeBoundaryCandidate] = []
    for candidate in candidates:
        after = candidate.after_text[:200]
        before = candidate.before_text[-200:].casefold()
        cue = _BOUNDARY_TRANSITION_CUE.search(after)
        is_block_boundary = any(
            abs(candidate.boundary_seconds - boundary) < 0.001
            for boundary in block_boundaries
        )
        introduces_transition_cue = (
            cue is not None and cue.group(0).casefold() not in before
        )
        (prioritized if is_block_boundary or introduces_transition_cue else others).append(
            candidate
        )
    prioritized = _evenly_sample_candidates(
        prioritized, BOUNDARY_CANDIDATE_MAXIMUM
    )
    remaining = BOUNDARY_CANDIDATE_MAXIMUM - len(prioritized)
    selected = [
        *prioritized,
        *_evenly_sample_candidates(others, remaining),
    ]
    return sorted(selected, key=lambda candidate: candidate.boundary_seconds)


def _boundary_candidates(
    drafts: list[SegmentDraft],
    *,
    edge: str,
    selected_indexes: list[int],
    neighborhood_blocks: list[TranscriptBlock],
    normalize_rolling_captions: bool = False,
) -> list[TypeSafeBoundaryCandidate]:
    neighborhood = [
        index for block in neighborhood_blocks for index in block.segment_indexes
    ]
    if len(neighborhood) < 2:
        return []
    neighborhood_set = set(neighborhood)
    selected_outside_neighborhood = set(selected_indexes) - neighborhood_set
    candidates: list[TypeSafeBoundaryCandidate] = []
    if edge == "end":
        for split in range(1, len(neighborhood)):
            before_indexes = neighborhood[:split]
            after_indexes = neighborhood[split:]
            boundary_draft = drafts[before_indexes[-1]]
            if normalize_rolling_captions and (
                boundary_draft.start_seconds is None
                or boundary_draft.end_seconds is None
                or boundary_draft.end_seconds - boundary_draft.start_seconds
                < BOUNDARY_CANDIDATE_MIN_SOURCE_SECONDS
            ):
                continue
            boundary = drafts[before_indexes[-1]].end_seconds
            if boundary is None:
                continue
            candidates.append(
                TypeSafeBoundaryCandidate(
                    candidate_id=f"end:{boundary:.3f}",
                    boundary_seconds=boundary,
                    before_text=_context_text(
                        drafts,
                        before_indexes,
                        tail=True,
                        normalize_rolling_captions=normalize_rolling_captions,
                    ),
                    after_text=_context_text(
                        drafts,
                        after_indexes,
                        tail=False,
                        normalize_rolling_captions=normalize_rolling_captions,
                    ),
                    retained_segment_indexes=tuple(
                        sorted(selected_outside_neighborhood | set(before_indexes))
                    ),
                )
            )
    else:
        for split in range(1, len(neighborhood)):
            before_indexes = neighborhood[:split]
            after_indexes = neighborhood[split:]
            boundary_draft = drafts[after_indexes[0]]
            if normalize_rolling_captions and (
                boundary_draft.start_seconds is None
                or boundary_draft.end_seconds is None
                or boundary_draft.end_seconds - boundary_draft.start_seconds
                < BOUNDARY_CANDIDATE_MIN_SOURCE_SECONDS
            ):
                continue
            boundary = drafts[after_indexes[0]].start_seconds
            if boundary is None:
                continue
            candidates.append(
                TypeSafeBoundaryCandidate(
                    candidate_id=f"start:{boundary:.3f}",
                    boundary_seconds=boundary,
                    before_text=_context_text(
                        drafts,
                        before_indexes,
                        tail=True,
                        normalize_rolling_captions=normalize_rolling_captions,
                    ),
                    after_text=_context_text(
                        drafts,
                        after_indexes,
                        tail=False,
                        normalize_rolling_captions=normalize_rolling_captions,
                    ),
                    retained_segment_indexes=tuple(
                        sorted(selected_outside_neighborhood | set(after_indexes))
                    ),
                )
            )
    compact: list[TypeSafeBoundaryCandidate] = []
    for candidate in candidates:
        if (
            compact
            and candidate.boundary_seconds - compact[-1].boundary_seconds
            < BOUNDARY_CANDIDATE_MIN_SPACING_SECONDS
        ):
            continue
        compact.append(candidate)
    block_boundaries = {
        boundary
        for block in neighborhood_blocks
        for boundary in (block.start_seconds, block.end_seconds)
    }
    return _bounded_boundary_candidates(
        compact,
        block_boundaries=block_boundaries,
    )


def _edge_neighborhood(
    blocks: list[TranscriptBlock],
    position: int,
    *,
    edge: str,
    barrier_block_ids: set[int] | None = None,
) -> list[TranscriptBlock]:
    """Return contiguous edge context within a bounded temporal neighborhood."""
    barriers = barrier_block_ids or set()
    result = [blocks[position]]
    step = -1 if edge == "start" else 1
    cursor = position
    anchor = (
        blocks[position].start_seconds
        if edge == "start"
        else blocks[position].end_seconds
    )
    while len(result) < BOUNDARY_NEIGHBORHOOD_MAX_BLOCKS:
        next_position = cursor + step
        if next_position < 0 or next_position >= len(blocks):
            break
        inner = blocks[cursor]
        outer = blocks[next_position]
        if outer.block_id in barriers:
            break
        gap = (
            inner.start_seconds - outer.end_seconds
            if edge == "start"
            else outer.start_seconds - inner.end_seconds
        )
        if gap > 1.0:
            break
        distance = (
            anchor - outer.end_seconds
            if edge == "start"
            else outer.start_seconds - anchor
        )
        if distance > BOUNDARY_NEIGHBORHOOD_SECONDS:
            break
        if edge == "start":
            result.insert(0, outer)
        else:
            result.append(outer)
        cursor = next_position
    return result


def _candidate_components(
    blocks: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
    *,
    threshold: float,
) -> list[list[TranscriptBlock]]:
    components, _ = _candidate_components_with_recovery(
        blocks,
        answers,
        threshold=threshold,
    )
    return components


def _candidate_components_with_recovery(
    blocks: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
    *,
    threshold: float,
    max_silent_gap_seconds: float = 1.0,
) -> tuple[list[list[TranscriptBlock]], set[int]]:
    components: list[list[TranscriptBlock]] = []
    current: list[TranscriptBlock] = []
    recovered_ids: set[int] = set()
    supported = [
        answers[block.block_id].sermon_probability >= threshold for block in blocks
    ]
    for position in range(1, len(blocks) - 1):
        if (
            supported[position]
            or not supported[position - 1]
            or not supported[position + 1]
        ):
            continue
        previous = blocks[position - 1]
        block = blocks[position]
        following = blocks[position + 1]
        if (
            block.start_seconds - previous.end_seconds <= 1.0
            and following.start_seconds - block.end_seconds <= 1.0
            and (
                answers[block.block_id].sermon_probability >= 0.4
                or answers[block.block_id].choice == "unclear"
            )
        ):
            supported[position] = True

    position = 0
    while position < len(blocks):
        if supported[position]:
            position += 1
            continue
        gap_start = position
        while position < len(blocks) and not supported[position]:
            position += 1
        gap_end = position
        if gap_start == 0 or gap_end >= len(blocks):
            continue
        gap = blocks[gap_start:gap_end]
        right = blocks[gap_end]
        left = blocks[gap_start - 1]
        right_run_end = gap_end
        while right_run_end < len(blocks) and supported[right_run_end]:
            right_run_end += 1
        right_run = blocks[gap_end:right_run_end]
        gap_duration = gap[-1].end_seconds - gap[0].start_seconds
        gap_is_sparse = all(topic_block_density(block)["sparse"] for block in gap)
        gap_has_strong_separator = any(
            max(
                (
                    float(probability)
                    for role, probability in answers[block.block_id].probabilities.items()
                    if role not in SERMON_ROLES
                ),
                default=0.0,
            )
            >= STRONG_NONSERMON_SEPARATOR_PROBABILITY
            for block in gap
        )
        closes_same_sermon = (
            answers[left.block_id].choice in SERMON_ROLES
            and answers[right.block_id].choice
            == "sermon_integrated_prayer_or_scripture"
            and len(right_run) >= 2
            and all(
                answers[block.block_id].choice
                == "sermon_integrated_prayer_or_scripture"
                for block in right_run[:2]
            )
        )
        if (
            len(gap) <= MAX_SPARSE_CLOSING_PRAYER_GAP_BLOCKS
            and gap_duration <= MAX_SPARSE_CLOSING_PRAYER_GAP_SECONDS + 0.001
            and gap[0].start_seconds - left.end_seconds <= 1.0
            and right.start_seconds - gap[-1].end_seconds <= 1.0
            and gap_is_sparse
            and not gap_has_strong_separator
            and closes_same_sermon
        ):
            for gap_position in range(gap_start, gap_end):
                supported[gap_position] = True
                recovered_ids.add(blocks[gap_position].block_id)

    for position, block in enumerate(blocks):
        if current and block.start_seconds - current[-1].end_seconds > max_silent_gap_seconds:
            components.append(current)
            current = []
        if supported[position]:
            current.append(block)
            continue
        if current:
            components.append(current)
            current = []
    if current:
        components.append(current)
    return components, recovered_ids


def _component_score(
    component: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
) -> float:
    duration = component[-1].end_seconds - component[0].start_seconds
    mean_probability = sum(
        answers[block.block_id].sermon_probability for block in component
    ) / len(component)
    return mean_probability * math.log2(max(duration, 1.0) + 1.0)


def _sermon_minutes(
    component: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
) -> float:
    """Sermon-weighted minutes: each block's sermon probability times its length (v13, pilot-1 2026-11-26).

    Ranks fine components and sets the competing-component ratio. The log-duration `_component_score` let a
    5-minute stewardship talk score about 0.8 of a 16-minute sermon, so correct windows were rejected as ambiguous.
    `_component_score` still describes coarse components to Jev (it is part of saved fine-block request state)."""
    return sum(
        answers[block.block_id].sermon_probability
        * max(block.end_seconds - block.start_seconds, 0.0)
        for block in component
    ) / 60.0


def _boundary_recording_context(
    recording_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Boundary questions already carry bounded transition excerpts."""
    return {
        key: value for key, value in recording_context.items()
        if key not in {"recording_outline", FINE_PARENT_CONTEXT_KEY}
    }


def _recording_context_for_blocks(
    recording_context: Mapping[str, Any],
    blocks: list[TranscriptBlock],
    *,
    bound_outline: bool = True,
) -> dict[str, Any]:
    """Limit transcript-derived context to the relevant block neighborhood."""
    context = dict(recording_context)
    parent_findings = context.get(FINE_PARENT_CONTEXT_KEY)
    if isinstance(parent_findings, Mapping):
        context[FINE_PARENT_CONTEXT_KEY] = {
            str(block.block_id): parent_findings[str(block.block_id)]
            for block in blocks
            if str(block.block_id) in parent_findings
        }
    outline = context.get("recording_outline")
    if bound_outline and isinstance(outline, list) and blocks:
        first = min(block.start_seconds for block in blocks)
        last = max(block.end_seconds for block in blocks)
        relevant = [
            index for index, item in enumerate(outline)
            if isinstance(item, Mapping)
            and isinstance(item.get("end_seconds"), (int, float))
            and isinstance(item.get("start_seconds"), (int, float))
            and item["end_seconds"] > first
            and item["start_seconds"] < last
        ]
        if relevant:
            context["recording_outline"] = [
                outline[index]
                for index in (relevant[0] - 1, relevant[-1] + 1)
                if 0 <= index < len(outline)
            ]
        elif len(outline) > 2:
            context["recording_outline"] = []
    return context


def _fine_block_parent_findings(
    fine_blocks: list[TranscriptBlock],
    coarse_blocks: list[TranscriptBlock],
    coarse_answers: Mapping[int, TypeSafeBlockAnswer],
    coarse_components: list[list[TranscriptBlock]],
) -> dict[str, dict[str, Any]]:
    """Describe the coarse evidence that caused each fine block to be inspected."""
    component_by_block_id: dict[int, dict[str, Any]] = {}
    for component_index, component in enumerate(coarse_components, start=1):
        summary = {
            "component_index": component_index,
            "start_seconds": component[0].start_seconds,
            "end_seconds": component[-1].end_seconds,
            "coarse_block_ids": [block.block_id for block in component],
            "score": round(_component_score(component, coarse_answers), 6),
        }
        for block in component:
            component_by_block_id[block.block_id] = summary

    def coarse_finding(block: TranscriptBlock, *, primary: bool) -> dict[str, Any]:
        answer = coarse_answers[block.block_id]
        return {
            "primary_parent": primary,
            "block_id": block.block_id,
            "start_seconds": block.start_seconds,
            "end_seconds": block.end_seconds,
            "selected_role": answer.choice,
            "selected_role_probability": round(
                float(answer.probabilities.get(answer.choice, 0.0)), 6
            ),
            "sermon_probability": round(answer.sermon_probability, 6),
            "confidence": answer.confidence,
            "role_probabilities": {
                role: round(float(answer.probabilities.get(role, 0.0)), 6)
                for role in ROLE_CHOICES
            },
            "candidate_component": component_by_block_id.get(block.block_id),
        }

    contexts: dict[str, dict[str, Any]] = {}
    for fine_block in fine_blocks:
        overlaps = [
            (
                max(
                    0.0,
                    min(fine_block.end_seconds, coarse_block.end_seconds)
                    - max(fine_block.start_seconds, coarse_block.start_seconds),
                ),
                coarse_block,
            )
            for coarse_block in coarse_blocks
        ]
        overlapping = [item for item in overlaps if item[0] > 0.0]
        if not overlapping:
            fine_midpoint = (fine_block.start_seconds + fine_block.end_seconds) / 2.0
            overlapping = [
                min(
                    overlaps,
                    key=lambda item: abs(
                        fine_midpoint
                        - (item[1].start_seconds + item[1].end_seconds) / 2.0
                    ),
                )
            ]
        overlapping.sort(key=lambda item: (-item[0], item[1].start_seconds))
        primary_id = overlapping[0][1].block_id
        contexts[str(fine_block.block_id)] = {
            "policy": (
                "Advisory coarse-pass evidence; independently classify the fine block "
                "and correct the coarse finding when its transcript conflicts."
            ),
            "coarse_findings": [
                coarse_finding(
                    coarse_block,
                    primary=coarse_block.block_id == primary_id,
                )
                for _, coarse_block in overlapping
            ],
        }
    return contexts


def _mapped_label(answer: TypeSafeBlockAnswer) -> ContentLabel:
    if answer.choice == "principal_sermon":
        return ContentLabel.SERMON
    if answer.choice == "sermon_integrated_prayer_or_scripture":
        return ContentLabel.SERMON_SCRIPTURE
    if answer.choice == "worship_music_or_service_prayer":
        return ContentLabel.MUSIC
    if answer.choice == "administration_or_transition":
        return ContentLabel.SPEAKER_INTRODUCTION
    if answer.choice == "childrens_or_religious_education":
        return ContentLabel.ANNOUNCEMENTS
    return ContentLabel.UNCERTAIN


def _deterministic_detection_state(
    rule_window: SermonWindowResult,
) -> dict[str, Any]:
    start = rule_window.start_seconds
    end = rule_window.end_seconds
    return {
        "window_found": (
            isinstance(start, (int, float))
            and isinstance(end, (int, float))
            and float(end) > float(start)
        ),
        "start_seconds": start,
        "end_seconds": end,
        "duration_seconds": (
            float(end) - float(start)
            if isinstance(start, (int, float))
            and isinstance(end, (int, float))
            and float(end) > float(start)
            else None
        ),
        "confidence": rule_window.confidence,
        "method": rule_window.method,
        "reasons": list(rule_window.reasons),
        "suspicious_boundary": rule_window.suspicious_boundary,
        "suspicious_boundary_reasons": list(
            rule_window.suspicious_boundary_reasons
        ),
    }


def _recording_outline(blocks: list[TranscriptBlock]) -> list[dict[str, Any]]:
    return [
        {
            "block_id": block.block_id,
            "start_seconds": block.start_seconds,
            "end_seconds": block.end_seconds,
            "opening": block.text[:180],
            "ending": block.text[-180:],
        }
        for block in blocks
    ]


def _recording_gate_artifact(
    answer: TypeSafeRecordingGateAnswer | None,
) -> dict[str, Any]:
    if answer is None:
        return {
            "version": RECORDING_GATE_VERSION,
            "status": "unavailable",
            "route": "localize",
            "reason": "client_does_not_support_recording_gate",
        }
    if answer.choice not in RECORDING_GATE_CHOICES:
        return {
            "version": RECORDING_GATE_VERSION,
            "status": "invalid",
            "route": "localize",
            "choice": answer.choice,
            "probabilities": dict(answer.probabilities),
            "confidence": answer.confidence,
            "resolved_model_id": answer.resolved_model_id,
            "reason": "unsupported_recording_gate_choice",
        }
    probability = float(answer.probabilities.get(answer.choice, 0.0))
    confidence = (
        float(answer.confidence) if answer.confidence is not None else 0.0
    )
    bypass = (
        answer.choice in RECORDING_GATE_NON_TARGET_CHOICES
        and probability >= RECORDING_GATE_BYPASS_PROBABILITY
        and confidence >= RECORDING_GATE_BYPASS_CONFIDENCE
    )
    return {
        "version": RECORDING_GATE_VERSION,
        "status": "evaluated",
        "route": "bypass_non_target" if bypass else "localize",
        "choice": answer.choice,
        "probabilities": dict(answer.probabilities),
        "confidence": answer.confidence,
        "resolved_model_id": answer.resolved_model_id,
        "selected_probability": round(probability, 6),
        "bypass_probability_threshold": RECORDING_GATE_BYPASS_PROBABILITY,
        "bypass_confidence_threshold": RECORDING_GATE_BYPASS_CONFIDENCE,
    }


def _semantic_analysis_artifact(
    blocks: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
    *,
    selected_block_ids: set[int] | None = None,
) -> dict[str, Any]:
    """Persist raw fine-pass signals without turning them into analysis claims."""
    selected = selected_block_ids or set()
    observations = []
    for block in blocks:
        answer = answers.get(block.block_id)
        if answer is None or not answer.semantic_probabilities:
            continue
        observations.append(
            {
                "block_id": block.block_id,
                "start_seconds": block.start_seconds,
                "end_seconds": block.end_seconds,
                "segment_indexes": list(block.segment_indexes),
                "within_selected_candidate": block.block_id in selected,
                "probabilities": {
                    name: round(float(answer.semantic_probabilities[name]), 6)
                    for name in SEMANTIC_DIMENSIONS
                },
                "resolved_model_id": answer.resolved_model_id,
            }
        )
    return {
        "schema_version": 1,
        "status": "observations_only" if observations else "not_collected",
        "source": "typesafe_fine_localization_fanout",
        "question_version": SEMANTIC_ANALYSIS_QUESTION_VERSION,
        "dimensions": list(SEMANTIC_DIMENSIONS),
        "policy_effect": "none",
        "activation_requirement": PROFILE_ANALYSIS_ACTIVATION_REQUIREMENT,
        "blocks": observations,
    }


def _topic_analysis_artifact(
    blocks: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
    *,
    requested_model_id: str,
    retained_segment_indexes: set[int] | None = None,
    selected_start_seconds: float | None = None,
    selected_end_seconds: float | None = None,
    window_source: str = "typesafe_candidate",
) -> dict[str, Any]:
    """Persist raw topic observations and deterministic reliability separately."""
    retained = retained_segment_indexes or set()
    observations: list[dict[str, Any]] = []
    provider_requests: dict[str, dict[str, Any]] = {}
    for block in blocks:
        answer = answers.get(block.block_id)
        if answer is None or not answer.topic_scores:
            continue
        scores = {
            topic: {
                "score": round(float(answer.topic_scores[topic]["score"]), 6),
                "probabilities": {
                    str(level): round(float(probability), 6)
                    for level, probability in dict(
                        answer.topic_scores[topic]["probabilities"]
                    ).items()
                },
                "confidence": (
                    round(float(answer.topic_scores[topic]["confidence"]), 6)
                    if isinstance(
                        answer.topic_scores[topic].get("confidence"),
                        (int, float),
                    )
                    else None
                ),
            }
            for topic in TOPICS
        }
        provenance = answer.request_provenance.get(TOPIC_PACK, {})
        provenance = provenance if isinstance(provenance, Mapping) else {}
        request_key = provenance.get("request_key")
        if isinstance(request_key, str):
            provider_requests[request_key] = dict(provenance)
        observations.append(
            {
                "block_id": block.block_id,
                "start_seconds": block.start_seconds,
                "end_seconds": block.end_seconds,
                "segment_indexes": list(block.segment_indexes),
                "context": dict(answer.topic_context),
                "context_identity": _hash(answer.topic_context),
                "scores": scores,
                "content_role": answer.choice,
                "content_role_probabilities": {
                    role: round(float(probability), 6)
                    for role, probability in answer.probabilities.items()
                },
                "content_role_confidence": answer.confidence,
                "sermon_probability": round(answer.sermon_probability, 6),
                "reliability": topic_reliability(
                    block,
                    retained_segment_indexes=retained,
                    selected_start_seconds=selected_start_seconds,
                    selected_end_seconds=selected_end_seconds,
                ),
                "resolved_model_id": answer.resolved_model_id,
                "request_key": request_key,
            }
        )
    artifact = {
        "schema_version": TOPIC_ARTIFACT_SCHEMA_VERSION,
        "status": "observations_only" if observations else "not_collected",
        "source": "typesafe_fine_localization_fanout",
        "question_pack_version": TOPIC_PACK_VERSION,
        "question_pack_digest": topic_pack_digest(),
        "context_policy_version": TOPIC_CONTEXT_POLICY_VERSION,
        "reliability_policy_version": TOPIC_RELIABILITY_POLICY_VERSION,
        "policy_effect": "none",
        "activation_requirement": PROFILE_ANALYSIS_ACTIVATION_REQUIREMENT,
        "requested_model_id": requested_model_id,
        "inventory": topic_pack_inventory(),
        "provider_requests": list(provider_requests.values()),
        "blocks": observations,
    }
    refresh_topic_analysis_projection(
        artifact,
        retained_segment_indexes=retained,
        selected_start_seconds=selected_start_seconds,
        selected_end_seconds=selected_end_seconds,
        eligible_roles=SERMON_ROLES,
        window_source=window_source,
    )
    return artifact


def _routed_salvation_relationship_blocks(
    topic_analysis: Mapping[str, Any],
    blocks: list[TranscriptBlock],
) -> tuple[list[TranscriptBlock], dict[int, dict[str, Any]]]:
    blocks_by_id = {block.block_id: block for block in blocks}
    routes: dict[int, dict[str, Any]] = {}
    selected: list[TranscriptBlock] = []
    for raw_block in topic_analysis.get("blocks", []):
        if not isinstance(raw_block, Mapping):
            continue
        route = salvation_route_decision(raw_block)
        if not route["route"]:
            continue
        block_id = int(raw_block["block_id"])
        block = blocks_by_id.get(block_id)
        if block is None:
            raise ValueError(
                f"Routed salvation relationship block {block_id} is unavailable"
            )
        selected.append(block)
        routes[block_id] = route
    return selected, routes


def _salvation_relationship_analysis_artifact(
    blocks: list[TranscriptBlock],
    answers: Mapping[int, TypeSafeBlockAnswer],
    routes: Mapping[int, Mapping[str, Any]],
    *,
    requested_model_id: str,
) -> dict[str, Any]:
    """Persist raw leaf evidence and derive thresholded observations in code."""
    raw_blocks: list[dict[str, Any]] = []
    provider_requests: dict[str, dict[str, Any]] = {}
    observation_count = 0
    for block in blocks:
        answer = answers.get(block.block_id)
        if answer is None or not answer.salvation_relationship_probabilities:
            raise ValueError(
                f"Routed block {block.block_id} has no salvation relationship answer"
            )
        probabilities = {
            relationship: round(
                float(answer.salvation_relationship_probabilities[relationship]),
                6,
            )
            for relationship in SALVATION_RELATIONSHIPS
        }
        observations = [
            {
                "relationship": relationship,
                "probability": probabilities[relationship],
                "threshold": SALVATION_RELATIONSHIP_OBSERVATION_THRESHOLDS[
                    relationship
                ],
            }
            for relationship in collected_salvation_relationships(probabilities)
        ]
        observation_count += len(observations)
        provenance = answer.request_provenance.get(
            SALVATION_RELATIONSHIPS_PACK, {}
        )
        provenance = provenance if isinstance(provenance, Mapping) else {}
        request_key = provenance.get("request_key")
        if isinstance(request_key, str):
            provider_requests[request_key] = dict(provenance)
        raw_blocks.append(
            {
                "block_id": block.block_id,
                "start_seconds": block.start_seconds,
                "end_seconds": block.end_seconds,
                "segment_indexes": list(block.segment_indexes),
                "context": dict(answer.salvation_relationship_context),
                "context_identity": _hash(answer.salvation_relationship_context),
                "route": dict(routes[block.block_id]),
                "probabilities": probabilities,
                "observations": observations,
                "resolved_model_id": answer.resolved_model_id,
                "request_key": request_key,
            }
        )
    return {
        "schema_version": 1,
        "status": "observations_only" if raw_blocks else "not_routed",
        "source": "typesafe_conditional_salvation_relationship_fanout",
        "question_pack_version": SALVATION_RELATIONSHIPS_PACK_VERSION,
        "question_pack_digest": salvation_relationship_pack_digest(),
        "route_policy_version": SALVATION_ROUTE_POLICY_VERSION,
        "route_threshold": SALVATION_ROUTE_THRESHOLD,
        "observation_policy_version": (
            SALVATION_RELATIONSHIP_OBSERVATION_POLICY_VERSION
        ),
        "observation_thresholds": dict(
            SALVATION_RELATIONSHIP_OBSERVATION_THRESHOLDS
        ),
        "measurement_statuses": dict(SALVATION_RELATIONSHIP_MEASUREMENT_STATUSES),
        "projection_excluded_relationships": sorted(
            UNRESOLVED_SALVATION_RELATIONSHIP_OBSERVATIONS
        ),
        "policy_effect": "observation_collection_only",
        "activation_requirement": PROFILE_ANALYSIS_ACTIVATION_REQUIREMENT,
        "requested_model_id": requested_model_id,
        "provider_requests": list(provider_requests.values()),
        "routed_block_count": len(raw_blocks),
        "observation_count": observation_count,
        "blocks": raw_blocks,
    }


class TypeSafeFirstPassSermonClassifier:
    """Map the recording first, then refine only plausible sermon regions."""

    method = SEARCH_ALGORITHM_VERSION
    prompt_version = QUESTION_SET_VERSION
    block_builder_version = BLOCK_BUILDER_VERSION
    coarse_discovery_version = COARSE_DISCOVERY_VERSION
    fine_component_version = FINE_COMPONENT_VERSION

    def __init__(
        self,
        *,
        model: str,
        client: TypeSafeBlockClient,
        lock: Lock | None = None,
    ) -> None:
        self.model = model
        self.client = client
        self._lock = lock or Lock()

    def classify_sermon(
        self,
        drafts: list[SegmentDraft],
        rule_window: SermonWindowResult,
        *,
        title: str,
        cache_dir: Path,
        projection_window: SermonWindowResult | None = None,
        recording_metadata: Mapping[str, Any] | None = None,
        normalize_rolling_captions: bool = False,
        progress: Any | None = None,
    ) -> HybridSermonResult:
        transcript_input = (
            "legacy_captions_normalized_before_blocking"
            if normalize_rolling_captions
            else "persisted_transcript_segments"
        )
        coarse_blocks = build_transcript_blocks(
            drafts,
            target_seconds=300.0,
            max_chars=9000,
            normalize_rolling_captions=normalize_rolling_captions,
        )
        if not coarse_blocks:
            raise ValueError("TypeSafe classification requires timestamped segments")
        cache = TypeSafeBlockCache(cache_dir, model=self.model)
        gate_state = {
            "metadata": dict(recording_metadata or {"title": title}),
            "deterministic_detection": _deterministic_detection_state(rule_window),
        }
        gate_method = getattr(self.client, "assess_recording_gate", None)
        gate_answer: TypeSafeRecordingGateAnswer | None = None
        if callable(gate_method):
            if progress is not None:
                progress("typesafe-recording-gate", 0, 1)
            with self._lock:
                gate_answer = cache.assess_recording_gate(self.client, gate_state)
            if progress is not None:
                progress("typesafe-recording-gate", 1, 1)
        gate = _recording_gate_artifact(gate_answer)
        if gate["route"] == "bypass_non_target":
            return self._bypass_result(
                coarse_blocks,
                cache,
                gate,
                transcript_input=transcript_input,
            )

        recording_context = {
            **gate_state,
            "recording_gate": gate,
            "recording_outline": _recording_outline(coarse_blocks),
        }
        if progress is not None:
            progress("typesafe-coarse", 0, len(coarse_blocks))
        with self._lock:
            coarse_answers = cache.assess(
                self.client,
                recording_context,
                coarse_blocks,
            )
        if progress is not None:
            progress("typesafe-coarse", len(coarse_blocks), len(coarse_blocks))
        coarse_components = _candidate_components(
            coarse_blocks, coarse_answers, threshold=0.62
        )
        if not coarse_components:
            return self._empty_result(
                coarse_blocks,
                coarse_answers,
                cache,
                gate,
                transcript_input=transcript_input,
            )

        plausible_ranges = [
            (
                max(0.0, component[0].start_seconds - 300.0),
                component[-1].end_seconds + 300.0,
            )
            for component in coarse_components
        ]
        raw_fine_blocks = build_transcript_blocks(
            drafts,
            target_seconds=60.0,
            max_chars=3200,
            normalize_rolling_captions=normalize_rolling_captions,
        )
        fine_blocks = [
            replace(block, block_id=len(coarse_blocks) + block.block_id)
            for block in raw_fine_blocks
            if any(
                block.end_seconds > start and block.start_seconds < end
                for start, end in plausible_ranges
            )
        ]
        fine_recording_context = {
            **recording_context,
            FINE_PARENT_CONTEXT_KEY: _fine_block_parent_findings(
                fine_blocks,
                coarse_blocks,
                coarse_answers,
                coarse_components,
            ),
        }
        topic_contexts = {
            block.block_id: build_topic_context(drafts, block)
            for block in fine_blocks
        }
        role_contexts = build_role_contexts(fine_blocks)
        if progress is not None:
            progress("typesafe-boundary", 0, len(fine_blocks))
        with self._lock:
            fine_answers = cache.assess(
                self.client,
                fine_recording_context,
                fine_blocks,
                collect_semantic_analysis=True,
                collect_topic_analysis=True,
                role_contexts=role_contexts,
                topic_contexts=topic_contexts,
            )
        if progress is not None:
            progress("typesafe-boundary", len(fine_blocks), len(fine_blocks))

        fine_components, sparse_gap_recovered_ids = _candidate_components_with_recovery(
            fine_blocks, fine_answers, threshold=0.66, max_silent_gap_seconds=MAX_FINE_SILENT_GAP_SECONDS
        )
        if not fine_components:
            return self._empty_result(
                coarse_blocks + fine_blocks,
                {**coarse_answers, **fine_answers},
                cache,
                gate,
                transcript_input=transcript_input,
            )
        ranked_components = sorted(
            fine_components,
            key=lambda component: _sermon_minutes(component, fine_answers),
            reverse=True,
        )
        selected = ranked_components[0]
        competing_component_ids = {
            block.block_id
            for component in ranked_components[1:]
            for block in component
        }
        selected_component_score = _sermon_minutes(selected, fine_answers)
        competing_component_ratio = (
            _sermon_minutes(ranked_components[1], fine_answers)
            / max(selected_component_score, 1e-9)
            if len(ranked_components) > 1
            else 0.0
        )
        selected_ids = {block.block_id for block in selected}
        selected_indexes = sorted(
            {index for block in selected for index in block.segment_indexes}
        )
        all_timed = {
            index
            for block in raw_fine_blocks
            for index in block.segment_indexes
        }
        first = selected[0]
        last = selected[-1]
        fine_positions = {block.block_id: position for position, block in enumerate(fine_blocks)}
        start_position = fine_positions[first.block_id]
        end_position = fine_positions[last.block_id]
        previous_probability = (
            fine_answers[fine_blocks[start_position - 1].block_id].sermon_probability
            if start_position > 0
            and first.start_seconds - fine_blocks[start_position - 1].end_seconds <= 1.0
            else 0.0
        )
        following_probability = (
            fine_answers[fine_blocks[end_position + 1].block_id].sermon_probability
            if end_position + 1 < len(fine_blocks)
            and fine_blocks[end_position + 1].start_seconds - last.end_seconds <= 1.0
            else 0.0
        )
        first_probability = fine_answers[first.block_id].sermon_probability
        last_probability = fine_answers[last.block_id].sermon_probability
        recording_start = raw_fine_blocks[0].start_seconds
        recording_end = raw_fine_blocks[-1].end_seconds
        start_strength = min(first_probability, 1.0 - previous_probability)
        end_strength = min(last_probability, 1.0 - following_probability)
        refined_edges: dict[str, dict[str, Any]] = {}
        boundary_selector = getattr(self.client, "select_boundary_candidate", None)
        boundary_validator = getattr(self.client, "validate_boundary_candidate", None)
        boundary_work: list[tuple[str, list[TypeSafeBoundaryCandidate]]] = []
        if callable(boundary_selector) and callable(boundary_validator):
            if (
                (
                    start_strength < BOUNDARY_AUTOMATIC_THRESHOLD
                    or previous_probability >= BOUNDARY_MIXED_OUTSIDE_MINIMUM
                )
                and start_position > 0
                and first.start_seconds
                - fine_blocks[start_position - 1].end_seconds
                <= 1.0
            ):
                boundary_work.append(
                    (
                        "start",
                        _boundary_candidates(
                            drafts,
                            edge="start",
                            selected_indexes=selected_indexes,
                            neighborhood_blocks=_edge_neighborhood(
                                fine_blocks,
                                start_position,
                                edge="start",
                                barrier_block_ids=competing_component_ids,
                            ),
                            normalize_rolling_captions=normalize_rolling_captions,
                        ),
                    )
                )
            if (
                (
                    end_strength < BOUNDARY_AUTOMATIC_THRESHOLD
                    or following_probability >= BOUNDARY_MIXED_OUTSIDE_MINIMUM
                )
                and end_position + 1 < len(fine_blocks)
                and fine_blocks[end_position + 1].start_seconds
                - last.end_seconds
                <= 1.0
            ):
                boundary_work.append(
                    (
                        "end",
                        _boundary_candidates(
                            drafts,
                            edge="end",
                            selected_indexes=selected_indexes,
                            neighborhood_blocks=_edge_neighborhood(
                                fine_blocks,
                                end_position,
                                edge="end",
                                barrier_block_ids=competing_component_ids,
                            ),
                            normalize_rolling_captions=normalize_rolling_captions,
                        ),
                    )
                )
        boundary_candidate_count = sum(len(items) for _, items in boundary_work)
        if progress is not None and boundary_candidate_count:
            progress("typesafe-segment-boundary", 0, boundary_candidate_count)
        for edge, candidates in boundary_work:
            if not candidates:
                continue
            try:
                with self._lock:
                    selection = cache.select_boundary(
                        self.client, recording_context, edge, candidates
                    )
                    selected_boundary = next(
                        (
                            candidate
                            for candidate in candidates
                            if candidate.candidate_id == selection.choice
                        ),
                        None,
                    )
                    validation = (
                        cache.validate_boundary(
                            self.client,
                            recording_context,
                            edge,
                            selected_boundary,
                        )
                        if selected_boundary is not None
                        else None
                    )
            except Exception as error:
                jev_transport.reraise_if_fatal(error)
                refined_edges[edge] = {
                    "algorithm_version": BOUNDARY_SELECTION_VERSION,
                    "candidate_count": len(candidates),
                    "accepted": False,
                    "error": f"{type(error).__name__}: {error}",
                }
                continue
            selection_probability = float(
                selection.probabilities.get(selection.choice, 0.0)
            )
            probability = (
                validation.transition_probability if validation is not None else 0.0
            )
            refinement = {
                "algorithm_version": BOUNDARY_SELECTION_VERSION,
                "validation_version": BOUNDARY_VALIDATION_VERSION,
                "candidate_count": len(candidates),
                "selected_candidate_id": selection.choice,
                "selection_probability": round(selection_probability, 6),
                "selection_confidence": selection.confidence,
                "transition_probability": round(probability, 6),
                "automatic_threshold": BOUNDARY_AUTOMATIC_THRESHOLD,
                "accepted": (
                    selected_boundary is not None
                    and probability >= BOUNDARY_AUTOMATIC_THRESHOLD
                ),
            }
            if selected_boundary is not None:
                refinement["boundary_seconds"] = selected_boundary.boundary_seconds
            refined_edges[edge] = refinement
            if not refinement["accepted"]:
                continue
            assert selected_boundary is not None
            selected_indexes = list(selected_boundary.retained_segment_indexes)
            if edge == "start":
                start_strength = probability
            else:
                end_strength = probability
        if progress is not None and boundary_candidate_count:
            progress(
                "typesafe-segment-boundary",
                boundary_candidate_count,
                boundary_candidate_count,
            )
        mean_probability = sum(
            fine_answers[block.block_id].sermon_probability for block in selected
        ) / len(selected)
        selected_start = (
            float(refined_edges["start"]["boundary_seconds"])
            if refined_edges.get("start", {}).get("accepted")
            else first.start_seconds
        )
        selected_end = (
            float(refined_edges["end"]["boundary_seconds"])
            if refined_edges.get("end", {}).get("accepted")
            else last.end_seconds
        )
        duration = selected_end - selected_start
        confidence = (
            "high"
            if mean_probability >= 0.82
            and start_strength >= 0.72
            and end_strength >= 0.72
            and duration >= 600.0
            else "medium"
            if mean_probability >= 0.72 and duration >= 300.0
            else "low"
        )
        if competing_component_ratio >= 0.75:
            confidence = "low"
        elif competing_component_ratio >= 0.45 and confidence == "high":
            confidence = "medium"
        boundary_recovery = {
            "algorithm_version": FINE_COMPONENT_VERSION,
            "mode": "typesafe_first",
            "anchored_component_block_ids": sorted(selected_ids),
            "discarded_component_block_ids": [
                [block.block_id for block in component]
                for component in fine_components
                if component is not selected
            ],
            "objective_separator_block_ids": [],
            "sparse_gap_recovered_block_ids": sorted(sparse_gap_recovered_ids),
            "objective_segment_precision": [],
            "start": {
                "status": (
                    "semantic_transition"
                    if start_position > 0
                    and first.start_seconds
                    - fine_blocks[start_position - 1].end_seconds
                    <= 1.0
                    else "search_edge"
                    if first.start_seconds > recording_start + 1.0
                    else "recording_edge"
                ),
                "boundary_seconds": selected_start,
                "inside_probability": round(first_probability, 6),
                "outside_probability": round(previous_probability, 6),
                "transition_strength": round(start_strength, 6),
                **(
                    {"segment_refinement": refined_edges["start"]}
                    if "start" in refined_edges
                    else {}
                ),
            },
            "end": {
                "status": (
                    "semantic_transition"
                    if end_position + 1 < len(fine_blocks)
                    and fine_blocks[end_position + 1].start_seconds
                    - last.end_seconds
                    <= 1.0
                    else "search_edge"
                    if last.end_seconds < recording_end - 1.0
                    else "recording_edge"
                ),
                "boundary_seconds": selected_end,
                "inside_probability": round(last_probability, 6),
                "outside_probability": round(following_probability, 6),
                "transition_strength": round(end_strength, 6),
                **(
                    {"segment_refinement": refined_edges["end"]}
                    if "end" in refined_edges
                    else {}
                ),
            },
        }
        candidate = {
            "rank": 1,
            "source": "typesafe_first",
            "start_seconds": selected_start,
            "end_seconds": selected_end,
            "included_segment_indexes": selected_indexes,
            "coarse_support_block_ids": [
                block.block_id
                for block in coarse_blocks
                if block.end_seconds > first.start_seconds
                and block.start_seconds < last.end_seconds
            ],
            "fine_support_block_ids": sorted(selected_ids),
            "score": round(selected_component_score, 6),
            "score_components": {
                "mean_sermon_probability": round(mean_probability, 6),
                "start_transition_strength": round(start_strength, 6),
                "end_transition_strength": round(end_strength, 6),
                "competing_component_ratio": round(competing_component_ratio, 6),
                "sermon_specific_support_ratio": round(mean_probability, 6),
                "matched_sermon_cues": [],
            },
            "boundary_recovery": boundary_recovery,
            "boundary_precision": {
                "objective_version": FINE_COMPONENT_VERSION,
                "contamination_risk": "low" if confidence == "high" else "medium",
                "recall_guard": "typesafe_transition_probabilities",
            },
            "refinement_reasons": ["typesafe_local_boundary_map"],
        }
        answers = {**coarse_answers, **fine_answers}
        blocks = coarse_blocks + fine_blocks
        uncertain_ids = [
            block.block_id
            for block in fine_blocks
            if 0.4 <= answers[block.block_id].sermon_probability < 0.66
            or answers[block.block_id].choice == "unclear"
        ]
        warnings = []
        if confidence != "high":
            warnings.append("TypeSafe boundary map did not meet the automatic threshold")
        if len(fine_components) > 1:
            warnings.append("multiple TypeSafe sermon-like components were found")
        if any("error" in refinement for refinement in refined_edges.values()):
            warnings.append(
                "TypeSafe segment boundary refinement failed; retained block boundary"
            )
        projected_indexes = (
            set(projection_window.included_segment_indexes)
            if projection_window is not None
            else set(selected_indexes)
        )
        projected_start = (
            projection_window.start_seconds
            if projection_window is not None
            and projection_window.start_seconds is not None
            else selected_start
        )
        projected_end = (
            projection_window.end_seconds
            if projection_window is not None
            and projection_window.end_seconds is not None
            else selected_end
        )
        topic_analysis = _topic_analysis_artifact(
            fine_blocks,
            fine_answers,
            requested_model_id=self.model,
            retained_segment_indexes=projected_indexes,
            selected_start_seconds=projected_start,
            selected_end_seconds=projected_end,
            window_source=(
                "override" if projection_window is not None else "typesafe_candidate"
            ),
        )
        salvation_blocks, salvation_routes = _routed_salvation_relationship_blocks(
            topic_analysis,
            fine_blocks,
        )
        if progress is not None:
            progress("typesafe-salvation-relationships", 0, len(salvation_blocks))
        if salvation_blocks:
            with self._lock:
                salvation_answers = cache.assess_packs(
                    self.client,
                    fine_recording_context,
                    salvation_blocks,
                    requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                    topic_contexts={
                        block.block_id: topic_contexts[block.block_id]
                        for block in salvation_blocks
                    },
                )
        else:
            salvation_answers = {}
        if progress is not None:
            progress(
                "typesafe-salvation-relationships",
                len(salvation_blocks),
                len(salvation_blocks),
            )
        salvation_relationship_analysis = (
            _salvation_relationship_analysis_artifact(
                salvation_blocks,
                salvation_answers,
                salvation_routes,
                requested_model_id=self.model,
            )
        )
        return HybridSermonResult(
            method=self.method,
            model=self.model,
            prompt_version=self.prompt_version,
            confidence_tier=confidence,
            retained_segment_indexes=selected_indexes,
            excluded_segment_indexes=sorted(all_timed - set(selected_indexes)),
            uncertain_block_ids=uncertain_ids,
            warnings=warnings,
            blocks=blocks,
            classifications=self._classifications(blocks, answers),
            cache_stats={"hits": cache.hits, "misses": cache.misses},
            search={
                "schema_version": 1,
                "algorithm_version": self.method,
                "candidates": [candidate],
                "selected_rank": 1,
                "semantic_analysis": _semantic_analysis_artifact(
                    fine_blocks,
                    fine_answers,
                    selected_block_ids=selected_ids,
                ),
                "topic_analysis": topic_analysis,
                "salvation_relationship_analysis": (
                    salvation_relationship_analysis
                ),
                "model_digest": self.model,
                "rule_baseline_source": "recomputed_rules",
                "rule_baseline_algorithm_version": "rule_based_v1",
                "manual_override_present": False,
                "discovery": {
                    "selected_mode": "typesafe_first",
                    "recording_gate": gate,
                    "coarse_component_count": len(coarse_components),
                    "fine_component_count": len(fine_components),
                    "competing_component_ratio": round(
                        competing_component_ratio, 6
                    ),
                    "cache_identity": "per_block_versioned_answer_pack",
                    "fine_question_budget": MAX_FINE_QUESTION_BUDGET,
                    "topic_collection": {
                        "status": topic_analysis["status"],
                        "question_pack_version": TOPIC_PACK_VERSION,
                        "observation_count": len(topic_analysis["blocks"]),
                        "provider_request_count": len(
                            topic_analysis["provider_requests"]
                        ),
                        "policy_effect": "none",
                    },
                    "salvation_relationship_collection": {
                        "status": salvation_relationship_analysis["status"],
                        "question_pack_version": (
                            SALVATION_RELATIONSHIPS_PACK_VERSION
                        ),
                        "routed_block_count": (
                            salvation_relationship_analysis["routed_block_count"]
                        ),
                        "observation_count": (
                            salvation_relationship_analysis["observation_count"]
                        ),
                        "provider_request_count": len(
                            salvation_relationship_analysis["provider_requests"]
                        ),
                        "policy_effect": "observation_collection_only",
                    },
                    "segment_boundary_refinement": bool(boundary_candidate_count),
                    "transcript_input": transcript_input,
                    "provider_usage": cache.usage_summary(),
                },
            },
            confidence_reasons=[
                {
                    "code": "typesafe_probability_map",
                    "mean_sermon_probability": round(mean_probability, 6),
                    "start_transition_strength": round(start_strength, 6),
                    "end_transition_strength": round(end_strength, 6),
                    "competing_component_ratio": round(
                        competing_component_ratio, 6
                    ),
                    "tier": confidence,
                }
            ],
            confidence_policy_version="typesafe-boundary-confidence-v1",
            block_builder_version=self.block_builder_version,
            coarse_discovery_version=self.coarse_discovery_version,
            fine_component_version=self.fine_component_version,
        )

    def _empty_result(
        self,
        blocks: list[TranscriptBlock],
        answers: Mapping[int, TypeSafeBlockAnswer],
        cache: TypeSafeBlockCache,
        gate: Mapping[str, Any],
        *,
        transcript_input: str,
    ) -> HybridSermonResult:
        all_timed = sorted(
            {index for block in blocks for index in block.segment_indexes}
        )
        return HybridSermonResult(
            self.method,
            self.model,
            self.prompt_version,
            "low",
            [],
            sorted(all_timed),
            [],
            ["TypeSafe found no sufficiently supported principal sermon component"],
            blocks,
            self._classifications(blocks, answers),
            {"hits": cache.hits, "misses": cache.misses},
            {
                "schema_version": 1,
                "algorithm_version": self.method,
                "candidates": [],
                "selected_rank": None,
                "semantic_analysis": _semantic_analysis_artifact(blocks, answers),
                "topic_analysis": _topic_analysis_artifact(
                    blocks,
                    answers,
                    requested_model_id=self.model,
                ),
                "salvation_relationship_analysis": (
                    _salvation_relationship_analysis_artifact(
                        [],
                        {},
                        {},
                        requested_model_id=self.model,
                    )
                ),
                "discovery": {
                    "selected_mode": "typesafe_first_no_candidate",
                    "recording_gate": dict(gate),
                    "transcript_input": transcript_input,
                    "provider_usage": cache.usage_summary(),
                },
            },
            [{"code": "typesafe_probability_map", "tier": "low"}],
            "typesafe-boundary-confidence-v1",
            self.block_builder_version,
            self.coarse_discovery_version,
            self.fine_component_version,
        )

    def _bypass_result(
        self,
        blocks: list[TranscriptBlock],
        cache: TypeSafeBlockCache,
        gate: Mapping[str, Any],
        *,
        transcript_input: str,
    ) -> HybridSermonResult:
        all_timed = sorted(
            {index for block in blocks for index in block.segment_indexes}
        )
        return HybridSermonResult(
            self.method,
            self.model,
            self.prompt_version,
            "high",
            [],
            all_timed,
            [],
            ["TypeSafe recording gate bypassed non-target localization"],
            blocks,
            [],
            {"hits": cache.hits, "misses": cache.misses},
            {
                "schema_version": 1,
                "algorithm_version": self.method,
                "candidates": [],
                "selected_rank": None,
                "semantic_analysis": _semantic_analysis_artifact([], {}),
                "topic_analysis": _topic_analysis_artifact(
                    [],
                    {},
                    requested_model_id=self.model,
                ),
                "salvation_relationship_analysis": (
                    _salvation_relationship_analysis_artifact(
                        [],
                        {},
                        {},
                        requested_model_id=self.model,
                    )
                ),
                "discovery": {
                    "selected_mode": "typesafe_recording_gate_bypass",
                    "recording_gate": dict(gate),
                    "transcript_input": transcript_input,
                    "provider_usage": cache.usage_summary(),
                },
            },
            [
                {
                    "code": "recording_gate_non_target",
                    "choice": gate.get("choice"),
                    "tier": "high",
                }
            ],
            "typesafe-recording-gate-policy-v1",
            self.block_builder_version,
            self.coarse_discovery_version,
            self.fine_component_version,
        )

    @staticmethod
    def _classifications(
        blocks: list[TranscriptBlock],
        answers: Mapping[int, TypeSafeBlockAnswer],
    ) -> list[BlockClassification]:
        return [
            BlockClassification(
                block.block_id,
                _mapped_label(answers[block.block_id]),
                (
                    f"typesafe:{answers[block.block_id].choice}:"
                    f"{answers[block.block_id].sermon_probability:.6f}"
                ),
                json.dumps(asdict(answers[block.block_id]), sort_keys=True),
            )
            for block in blocks
            if block.block_id in answers
        ]
