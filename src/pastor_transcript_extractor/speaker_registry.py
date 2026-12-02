from __future__ import annotations

import hashlib
import json
import re
import uuid
from difflib import SequenceMatcher
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from pastor_transcript_extractor.artifact_namespace import resolve_video_artifact_paths
from pastor_transcript_extractor.config import AppPaths
from pastor_transcript_extractor.identity_attribution import AttributionResult
from pastor_transcript_extractor.models import (
    ExtractionResult,
    MediaArtifact,
    Pastor,
    SpeakerNameClaim,
    SpeakerObservation,
    SpeakerProfile,
    Video,
    utc_now,
)
from pastor_transcript_extractor.storage import Database


SPEAKER_EVIDENCE_VERSION = "speaker_evidence_v1"
AUDIO_BOUND_SPEAKER_EVIDENCE_VERSION = "speaker_evidence_v2"
SPEAKER_REGISTRY_POLICY_VERSION = "speaker_registry_shadow_v1"
OBSERVATION_REVIEW_ACTIONS = frozenset(
    {
        "qualified_single_speaker",
        "unresolved",
        "multiple_speakers",
        "invalid",
    }
)

_HONORIFICS = {
    "bishop",
    "br",
    "brother",
    "doctor",
    "dr",
    "elder",
    "father",
    "fr",
    "miss",
    "mr",
    "mrs",
    "ms",
    "pastor",
    "pr",
    "prof",
    "professor",
    "rabbi",
    "rev",
    "reverend",
    "sister",
    "sr",
}
_OUTCOME_ORDER = (
    "explicit_guest_attribution",
    "explicit_target_attribution",
    "metadata_target_match",
    "metadata_non_target_match",
    "spoken_introduction_target",
    "spoken_introduction_guest",
    "conflicting_attribution",
    "no_attribution_evidence",
)


@dataclass(frozen=True, slots=True)
class NeutralSpeakerEvidence:
    configured_profile: SpeakerProfile | None
    observation: SpeakerObservation | None
    claims: tuple[SpeakerNameClaim, ...]
    artifact_path: Path
    artifact_content_sha256: str
    compatibility_outcomes: tuple[str, ...]


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def normalize_person_name(value: str) -> str:
    tokens = re.findall(r"[^\W\d_]+", value.lower())
    while tokens and tokens[0] in _HONORIFICS:
        tokens.pop(0)
    return " ".join(tokens)


_KEEP_UPPER_NAME_WORDS = frozenset({"II", "III", "IV", "VI", "VII", "VIII", "IX", "MD", "PHD", "DMIN", "DD"})


def _proper_case_part(part: str) -> str:
    if len(part) > 2 and part.startswith("mc"):
        return "Mc" + part[2].upper() + part[3:]
    return part[:1].upper() + part[1:]


def proper_case_person_name(value: str) -> str:
    """Display form of a person name: a word written in all capitals or all lower case
    ("DANNY WELLS", "danny") becomes proper case; mixed-case words ("McDonald", "DeWitt") and
    roman-numeral suffixes are kept as written."""

    def word(match: re.Match[str]) -> str:
        text = match.group(0)
        if text.upper().strip(".,()") in _KEEP_UPPER_NAME_WORDS or not (text.isupper() or text.islower()):
            return text
        return re.sub(r"[^\W\d_]+", lambda m: _proper_case_part(m.group(0).lower()), text)

    return re.sub(r"\S+", word, value)


def _valid_sermon_window(payload: dict[str, Any]) -> tuple[float, float] | None:
    window = payload.get("sermon_window")
    if not isinstance(window, dict):
        return None
    start = window.get("start_seconds")
    end = window.get("end_seconds")
    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
        return None
    if float(end) <= float(start):
        return None
    return float(start), float(end)


def neutral_claim_payloads(attribution: AttributionResult) -> tuple[dict[str, Any], ...]:
    claims: list[dict[str, Any]] = []
    for observation in attribution.observations:
        explicit = observation.get("explicit_speaker_attribution") is True
        claims.append(
            {
                "display_name": str(observation["person_name"]),
                "normalized_name": str(observation["normalized_person_name"]),
                "claim_kind": "explicit_speaker_attribution" if explicit else "name_mention",
                "channel": str(observation["channel"]),
                "explicit_speaker_attribution": explicit,
                "correlation_group_id": str(observation["correlation_group_id"]),
                "provenance": observation["provenance"],
            }
        )
    return tuple(claims)


def project_target_attribution_outcomes(
    claims: Iterable[dict[str, Any] | SpeakerNameClaim],
    *,
    target_name: str,
) -> tuple[str, ...]:
    """Project identity-neutral claims into the legacy target-centered shadow vocabulary."""
    target = normalize_person_name(target_name)
    normalized: list[dict[str, Any]] = []
    for claim in claims:
        if isinstance(claim, SpeakerNameClaim):
            normalized.append(
                {
                    "normalized_name": claim.normalized_name,
                    "channel": claim.channel,
                    "explicit": claim.explicit_speaker_attribution,
                }
            )
        else:
            normalized.append(
                {
                    "normalized_name": str(claim["normalized_name"]),
                    "channel": str(claim["channel"]),
                    "explicit": claim.get("explicit_speaker_attribution") is True,
                }
            )

    target_claims = [claim for claim in normalized if claim["normalized_name"] == target]
    other_claims = [claim for claim in normalized if claim["normalized_name"] != target]
    outcomes: set[str] = set()
    if any(claim["channel"] == "metadata" for claim in target_claims):
        outcomes.add("metadata_target_match")
    if any(claim["channel"] == "metadata" for claim in other_claims):
        outcomes.add("metadata_non_target_match")
    if any(claim["channel"] == "spoken" for claim in target_claims):
        outcomes.add("spoken_introduction_target")
    if any(claim["channel"] == "spoken" for claim in other_claims):
        outcomes.add("spoken_introduction_guest")
    if any(claim["explicit"] for claim in target_claims):
        outcomes.add("explicit_target_attribution")
    if any(claim["explicit"] for claim in other_claims):
        outcomes.add("explicit_guest_attribution")
    if (
        any(claim["explicit"] for claim in target_claims)
        and any(claim["explicit"] for claim in other_claims)
    ):
        outcomes.add("conflicting_attribution")
    if not normalized:
        outcomes.add("no_attribution_evidence")
    return tuple(outcome for outcome in _OUTCOME_ORDER if outcome in outcomes)


def ensure_configured_pastor_profile(database: Database, pastor: Pastor) -> SpeakerProfile:
    profile = database.ensure_speaker_profile(
        stable_key=f"configured-pastor:{pastor.slug}",
        display_label=pastor.display_name,
        lifecycle_state="unprofiled",
        created_reason="configured_requested_identity",
    )
    bound_profile_id = database.ensure_pastor_speaker_binding(pastor.id, profile.id)
    if bound_profile_id != profile.id:
        raise ValueError(f"Pastor {pastor.id} is already bound to a different speaker profile")
    return profile


def persist_neutral_speaker_evidence(
    database: Database,
    app_paths: AppPaths,
    *,
    video: Video,
    pastor: Pastor | None,
    extraction_result: ExtractionResult,
    proposed_payload: dict[str, Any],
    attribution: AttributionResult,
    normalized_audio_artifact: MediaArtifact | None = None,
) -> NeutralSpeakerEvidence:
    extractor_version = (
        AUDIO_BOUND_SPEAKER_EVIDENCE_VERSION
        if normalized_audio_artifact is not None
        else SPEAKER_EVIDENCE_VERSION
    )
    normalized_audio_provenance = (
        {
            "media_artifact_id": normalized_audio_artifact.id,
            "provenance_kind": normalized_audio_artifact.provenance_kind,
            "content_sha256": normalized_audio_artifact.content_sha256,
            "input_fingerprint": normalized_audio_artifact.input_fingerprint,
            "manifest_path": normalized_audio_artifact.manifest_path,
        }
        if normalized_audio_artifact is not None
        else None
    )
    configured_profile = (
        ensure_configured_pastor_profile(database, pastor)
        if pastor is not None
        else None
    )
    window = _valid_sermon_window(proposed_payload)
    claim_payloads = neutral_claim_payloads(attribution)
    compatibility_outcomes = (
        project_target_attribution_outcomes(
            claim_payloads,
            target_name=pastor.display_name,
        )
        if pastor is not None
        else ()
    )
    content = {
        "schema_version": 1,
        "extractor_version": extractor_version,
        "registry_policy_version": SPEAKER_REGISTRY_POLICY_VERSION,
        "video_id": video.id,
        "youtube_video_id": video.youtube_video_id,
        "extraction_result_id": extraction_result.id,
        "configured_requested_identity": (
            {
                "pastor_id": pastor.id,
                "speaker_profile_stable_key": configured_profile.stable_key,
                "semantics": "query_identity_not_observation_membership",
            }
            if pastor is not None and configured_profile is not None
            else None
        ),
        "observation": (
            {
                "role": "principal_speaker_candidate",
                "multiplicity_state": "unknown",
                "start_seconds": window[0],
                "end_seconds": window[1],
            }
            if window is not None
            else None
        ),
        "name_claims": list(claim_payloads),
        "compatibility_projection": (
            {
                "target_name": pastor.display_name,
                "attribution_outcomes": list(compatibility_outcomes),
            }
            if pastor is not None
            else None
        ),
        "safety_contract": {
            "automatic_profile_creation_from_observation": False,
            "automatic_observation_attachment": False,
            "automatic_name_attachment": False,
            "acoustic_features_present": False,
        },
    }
    if normalized_audio_provenance is not None:
        content["normalized_audio_provenance"] = normalized_audio_provenance
    content_sha256 = _sha256(content)
    video_paths = resolve_video_artifact_paths(database, app_paths, video)
    artifact_path = (
        video_paths.identity
        / f"{extractor_version.replace('_', '-')}-{content_sha256[:12]}.json"
    )
    if not artifact_path.exists():
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact_path.write_text(
            json.dumps({**content, "content_sha256": content_sha256, "created_at": utc_now().isoformat()}, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    observation: SpeakerObservation | None = None
    if window is not None:
        observation_fingerprint_payload = {
            "extractor_version": extractor_version,
            "video_id": video.id,
            "extraction_result_id": extraction_result.id,
            "role": "principal_speaker_candidate",
            "multiplicity_state": "unknown",
            "start_seconds": window[0],
            "end_seconds": window[1],
            "artifact_content_sha256": content_sha256,
        }
        if normalized_audio_artifact is not None:
            observation_fingerprint_payload["normalized_audio_sha256"] = (
                normalized_audio_artifact.content_sha256
            )
        observation_fingerprint = _sha256(observation_fingerprint_payload)
        observation = database.add_speaker_observation(
            video_id=video.id,
            extraction_result_id=extraction_result.id,
            role="principal_speaker_candidate",
            multiplicity_state="unknown",
            start_seconds=window[0],
            end_seconds=window[1],
            artifact_path=str(artifact_path),
            content_sha256=content_sha256,
            extractor_version=extractor_version,
            input_fingerprint=observation_fingerprint,
        )

    persisted_claims: list[SpeakerNameClaim] = []
    for claim in claim_payloads:
        observation_id = observation.id if observation is not None else None
        claim_fingerprint = _sha256(
            {
                "extractor_version": extractor_version,
                "video_id": video.id,
                "observation_fingerprint": observation.input_fingerprint if observation_id is not None else None,
                "claim": claim,
                "artifact_content_sha256": content_sha256,
            }
        )
        persisted_claims.append(
            database.add_speaker_name_claim(
                video_id=video.id,
                observation_id=observation_id,
                display_name=str(claim["display_name"]),
                normalized_name=str(claim["normalized_name"]),
                claim_kind=str(claim["claim_kind"]),
                channel=str(claim["channel"]),
                explicit_speaker_attribution=bool(claim["explicit_speaker_attribution"]),
                correlation_group_id=str(claim["correlation_group_id"]),
                provenance_json=_canonical_json(claim["provenance"]),
                artifact_path=str(artifact_path),
                claim_fingerprint=claim_fingerprint,
                extractor_version=extractor_version,
            )
        )
    return NeutralSpeakerEvidence(
        configured_profile=configured_profile,
        observation=observation,
        claims=tuple(persisted_claims),
        artifact_path=artifact_path,
        artifact_content_sha256=content_sha256,
        compatibility_outcomes=compatibility_outcomes,
    )


def create_profile(
    database: Database,
    *,
    display_label: str | None,
    created_reason: str,
    stable_key: str | None = None,
) -> SpeakerProfile:
    return database.ensure_speaker_profile(
        stable_key=stable_key or f"speaker:{uuid.uuid4()}",
        display_label=display_label,
        lifecycle_state="active",
        created_reason=created_reason,
    )


def create_anonymous_profile(
    database: Database,
    *,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> SpeakerProfile:
    reviewer = reviewer.strip()
    reason = reason.strip()
    review_event_key = review_event_key.strip()
    if not reviewer or not reason or not review_event_key:
        raise ValueError("reviewer, reason, and review event key are required")
    stable_key = f"speaker:anonymous:{_sha256({'review_event_key': review_event_key})[:24]}"
    profile = create_profile(
        database,
        display_label=None,
        stable_key=stable_key,
        created_reason="reviewed_anonymous_speaker",
    )
    fingerprint = _sha256(
        {
            "kind": "anonymous_profile_creation",
            "review_event_key": review_event_key,
            "profile_id": profile.id,
        }
    )
    database.add_speaker_profile_creation_event(
        profile_id=profile.id,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )
    return profile


def record_observation_disposition(
    database: Database,
    *,
    observation_id: int,
    action: str,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    reviewer = reviewer.strip()
    reason = reason.strip()
    review_event_key = review_event_key.strip()
    if not reviewer or not reason or not review_event_key:
        raise ValueError("reviewer, reason, and review event key are required")
    if action not in OBSERVATION_REVIEW_ACTIONS:
        raise ValueError(f"Unsupported observation review action: {action}")
    if database.get_speaker_observation(observation_id) is None:
        raise ValueError(f"Unknown speaker observation: {observation_id}")
    fingerprint = _sha256(
        {
            "kind": "speaker_observation_review",
            "review_event_key": review_event_key,
            "observation_id": observation_id,
            "action": action,
        }
    )
    return database.add_speaker_observation_review_event(
        observation_id=observation_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )


def record_observation_grouping_review(
    database: Database,
    *,
    observation_id: int,
    deferred: bool,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    reviewer = reviewer.strip()
    reason = reason.strip()
    review_event_key = review_event_key.strip()
    if not reviewer or not reason or not review_event_key:
        raise ValueError("reviewer, reason, and review event key are required")
    if database.get_speaker_observation(observation_id) is None:
        raise ValueError(f"Unknown speaker observation: {observation_id}")
    action = "defer" if deferred else "clear"
    fingerprint = _sha256(
        {
            "kind": "speaker_observation_grouping_review",
            "review_event_key": review_event_key,
            "observation_id": observation_id,
            "action": action,
        }
    )
    return database.add_speaker_observation_grouping_event(
        observation_id=observation_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )


def attach_reviewed_observation(
    database: Database,
    *,
    profile_id: int,
    observation_id: int,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> tuple[int, int]:
    attached_profile_ids = database.list_effective_profile_ids_for_observation(
        observation_id
    )
    conflicting_profile_ids = [
        attached_profile_id
        for attached_profile_id in attached_profile_ids
        if attached_profile_id != profile_id
    ]
    if conflicting_profile_ids:
        raise ValueError(
            "Observation is already attached to profile(s) "
            + ", ".join(str(value) for value in conflicting_profile_ids)
            + "; detach it explicitly before reattaching"
        )
    different_pairs = set(database.list_effective_observation_difference_pairs())
    conflicting_members = [
        member_id
        for member_id in database.list_effective_observation_ids_for_profile(
            profile_id
        )
        if tuple(sorted((member_id, observation_id))) in different_pairs
    ]
    if conflicting_members:
        raise ValueError(
            "Observation has an explicit different-speaker constraint against "
            "profile member(s) "
            + ", ".join(str(value) for value in conflicting_members)
            + "; clear the constraint before attaching"
        )
    disposition_event_id = record_observation_disposition(
        database,
        observation_id=observation_id,
        action="qualified_single_speaker",
        reviewer=reviewer,
        reason=reason,
        review_event_key=f"{review_event_key}:qualification",
    )
    membership_event_id = record_observation_review(
        database,
        profile_id=profile_id,
        observation_id=observation_id,
        attach=True,
        reviewer=reviewer,
        reason=reason,
        review_event_key=f"{review_event_key}:membership",
    )
    if (
        database.get_effective_observation_grouping_action(observation_id)
        == "defer"
    ):
        record_observation_grouping_review(
            database,
            observation_id=observation_id,
            deferred=False,
            reviewer=reviewer,
            reason=reason,
            review_event_key=f"{review_event_key}:grouping-clear",
        )
    return disposition_event_id, membership_event_id


def record_observation_difference(
    database: Database,
    *,
    observation_a_id: int,
    observation_b_id: int,
    different: bool,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    reviewer = reviewer.strip()
    reason = reason.strip()
    review_event_key = review_event_key.strip()
    if not reviewer or not reason or not review_event_key:
        raise ValueError("reviewer, reason, and review event key are required")
    if observation_a_id == observation_b_id:
        raise ValueError("A speaker observation cannot differ from itself")
    for observation_id in (observation_a_id, observation_b_id):
        if database.get_speaker_observation(observation_id) is None:
            raise ValueError(f"Unknown speaker observation: {observation_id}")
    if different:
        shared_profile_ids = set(
            database.list_effective_profile_ids_for_observation(observation_a_id)
        ) & set(
            database.list_effective_profile_ids_for_observation(observation_b_id)
        )
        if shared_profile_ids:
            raise ValueError(
                "Observations share effective profile(s) "
                + ", ".join(str(value) for value in sorted(shared_profile_ids))
                + "; detach the incorrect membership before asserting a difference"
            )
    observation_a_id, observation_b_id = sorted(
        (observation_a_id, observation_b_id)
    )
    action = "assert" if different else "clear"
    fingerprint = _sha256(
        {
            "kind": "speaker_observation_difference",
            "review_event_key": review_event_key,
            "observation_a_id": observation_a_id,
            "observation_b_id": observation_b_id,
            "action": action,
        }
    )
    return database.add_speaker_observation_difference_event(
        observation_a_id=observation_a_id,
        observation_b_id=observation_b_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )


def record_observation_review(
    database: Database,
    *,
    profile_id: int,
    observation_id: int,
    attach: bool,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    reviewer = reviewer.strip()
    reason = reason.strip()
    review_event_key = review_event_key.strip()
    if not reviewer or not reason or not review_event_key:
        raise ValueError("reviewer, reason, and review event key are required")
    if database.get_speaker_profile(profile_id) is None:
        raise ValueError(f"Unknown speaker profile: {profile_id}")
    if database.get_speaker_observation(observation_id) is None:
        raise ValueError(f"Unknown speaker observation: {observation_id}")
    action = "attach" if attach else "detach"
    fingerprint = _sha256(
        {
            "kind": "profile_observation",
            "review_event_key": review_event_key,
            "profile_id": profile_id,
            "observation_id": observation_id,
            "action": action,
        }
    )
    return database.add_profile_observation_event(
        profile_id=profile_id,
        observation_id=observation_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )


def record_name_claim_review(
    database: Database,
    *,
    claim_id: int,
    profile_id: int | None,
    attach: bool,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    action = "attach" if attach else "reject"
    if attach and profile_id is None:
        raise ValueError("Attaching a name claim requires a profile")
    if profile_id is not None and database.get_speaker_profile(profile_id) is None:
        raise ValueError(f"Unknown speaker profile: {profile_id}")
    if database.get_speaker_name_claim(claim_id) is None:
        raise ValueError(f"Unknown speaker name claim: {claim_id}")
    fingerprint = _sha256(
        {
            "kind": "profile_name_claim",
            "review_event_key": review_event_key,
            "profile_id": profile_id,
            "claim_id": claim_id,
            "action": action,
        }
    )
    return database.add_profile_name_claim_event(
        profile_id=profile_id,
        claim_id=claim_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )


def names_have_identity_conflict(names, alias_groups=()) -> bool:
    identities = {name: name for name in names}
    for group in alias_groups:
        for name in group:
            identities.setdefault(name, name)
        roots = {identities[name] for name in group}
        if roots:
            representative = min(roots)
            identities = {name: representative if root in roots else root
                          for name, root in identities.items()}
    return len({identities[name] for name in names}) > 1


def profile_names_compatible(candidate_names, profile_names, alias_groups=()) -> bool:
    return not candidate_names or not profile_names or not names_have_identity_conflict(
        set(candidate_names) | set(profile_names), alias_groups,
    )


FUZZY_NAME_REVIEW_MIN_SIMILARITY = 0.8


def fuzzy_name_similarity(names) -> float:
    names = sorted(set(names))
    return min((SequenceMatcher(None, a, b).ratio()
                for i, a in enumerate(names) for b in names[i + 1:]), default=1.0)


NAME_VARIANT_REVIEW_PREFIX = "Approved profile name variants v1: "


def approved_profile_name_variant_reviews(database: Database) -> dict[int, dict[str, Any]]:
    """Read explicit name-only approvals from effective append-only reviews."""
    approved = {}
    with database.connect() as connection:
        rows = connection.execute(
            """SELECT review.* FROM profile_name_claim_events review
               JOIN (SELECT claim_id, MAX(id) AS id FROM profile_name_claim_events
                     GROUP BY claim_id) latest ON latest.id = review.id
               WHERE review.action = 'attach' ORDER BY review.id"""
        ).fetchall()
    for row in rows:
        reason = str(row["reason"])
        reviewer = str(row["reviewer"]).strip().lower()
        if not reason.startswith(NAME_VARIANT_REVIEW_PREFIX) or not reviewer or reviewer.startswith("system"):
            continue
        try:
            payload = json.loads(reason[len(NAME_VARIANT_REVIEW_PREFIX):])
            aliases = payload["normalized_names"]
            if not isinstance(aliases, list) or not aliases or not all(isinstance(n, str) and n for n in aliases):
                continue
            if normalize_person_name(payload["preferred_name"]) not in aliases:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        canonical = database.resolve_speaker_profile_id(int(row["profile_id"]))
        approved[canonical] = payload
    return approved


def reviewed_profile_name_alias_groups(
    database: Database,
) -> dict[int, tuple[tuple[str, ...], ...]]:
    """Project names already accepted by effective human identity merges.

    Only claims attached at approval time participate. Later claims and cleared
    redirects cannot silently acquire alias authority from an older decision.
    """
    groups: dict[int, list[tuple[str, ...]]] = {}
    with database.connect() as connection:
        redirects = connection.execute(
            """
            SELECT event.* FROM speaker_profile_redirect_events event
            JOIN (
                SELECT from_profile_id, MAX(id) AS id
                FROM speaker_profile_redirect_events GROUP BY from_profile_id
            ) latest ON latest.id = event.id
            WHERE event.action = 'redirect'
            """
        ).fetchall()
        for event in redirects:
            reviewer = str(event["reviewer"]).strip().lower()
            if not reviewer or reviewer == "system" or reviewer.startswith("system:"):
                continue
            names = connection.execute(
                """
                SELECT DISTINCT claim.normalized_name
                FROM profile_name_claim_events review
                JOIN speaker_name_claims claim ON claim.id = review.claim_id
                WHERE review.profile_id IN (?, ?) AND review.action = 'attach'
                  AND review.created_at <= ?
                  AND review.id = (
                      SELECT MAX(prior.id) FROM profile_name_claim_events prior
                      WHERE prior.claim_id = review.claim_id
                        AND prior.created_at <= ?
                  )
                """,
                (event["from_profile_id"], event["to_profile_id"],
                 event["created_at"], event["created_at"]),
            ).fetchall()
            aliases = tuple(sorted({str(row[0]).strip() for row in names if str(row[0]).strip()}))
            if len(aliases) > 1:
                canonical = database.resolve_speaker_profile_id(int(event["to_profile_id"]))
                groups.setdefault(canonical, []).append(aliases)
    for profile, approval in approved_profile_name_variant_reviews(database).items():
        groups.setdefault(profile, []).append(tuple(approval["normalized_names"]))
    return {profile: tuple(items) for profile, items in groups.items()}


def record_profile_redirect(
    database: Database,
    *,
    from_profile_id: int,
    to_profile_id: int | None,
    reviewer: str,
    reason: str,
    review_event_key: str,
) -> int:
    action = "redirect" if to_profile_id is not None else "clear"
    if database.get_speaker_profile(from_profile_id) is None:
        raise ValueError(f"Unknown speaker profile: {from_profile_id}")
    if to_profile_id is not None and database.get_speaker_profile(to_profile_id) is None:
        raise ValueError(f"Unknown speaker profile: {to_profile_id}")
    if to_profile_id == from_profile_id:
        raise ValueError("A speaker profile cannot redirect to itself")
    cursor = to_profile_id
    visited = {from_profile_id}
    while cursor is not None:
        if cursor in visited:
            raise ValueError("Speaker profile redirect would create a cycle")
        visited.add(cursor)
        cursor = database.get_effective_profile_redirect(cursor)
    fingerprint = _sha256(
        {
            "kind": "profile_redirect",
            "review_event_key": review_event_key,
            "from_profile_id": from_profile_id,
            "to_profile_id": to_profile_id,
            "action": action,
        }
    )
    return database.add_profile_redirect_event(
        from_profile_id=from_profile_id,
        to_profile_id=to_profile_id,
        action=action,
        reviewer=reviewer,
        reason=reason,
        event_fingerprint=fingerprint,
    )
