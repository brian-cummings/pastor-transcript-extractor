"""Reuse an older observation's saved clips when the newest observation needs offline audio.

A later extraction can add a newer speaker observation for a video (for example a wider sermon window) without
cutting clips for it. When the normalized audio then sits on an unmounted archive, the newest observation cannot
be prepared, although an older observation of the same recording still has verified clips. Those clips stay usable
unless something legitimately invalidates them:

- the clips no longer verify: a different normalized-audio hash, or a missing or changed clip file
  (`load_verified_canonical_clips` checks both);
- the observation belongs to another extraction result than the newest one;
- its span is not inside the newest observation's span (the clips would come from outside the current window);
- it has an effective review other than `qualified_single_speaker`, or a review revocation names it.

The substitution is reported (`SavedClipFallback`) and recorded in the draft's selection manifest; it is never silent.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

QUALIFIED = "qualified_single_speaker"
SPAN_TOLERANCE_SECONDS = 0.001


@dataclass(frozen=True, slots=True)
class SavedClipFallback:
    newest_fingerprint: str
    used_fingerprint: str
    used_observation_id: int
    reason: str

    def manifest(self) -> dict[str, object]:
        return dict(newest_observation_fingerprint=self.newest_fingerprint,
                    used_observation_fingerprint=self.used_fingerprint, reason=self.reason)


def media_is_local(artifact: Any) -> bool:
    """The registered normalized audio can be opened here (a link into an unmounted archive cannot)."""
    return artifact is not None and Path(artifact.artifact_path).is_file()


def choose_observation(
    newest: Any,
    newest_clips: tuple,
    artifact: Any,
    candidates: Callable[[], Iterable[Any]],
    *,
    load_clips: Callable[[Any, Any], tuple],
    review_action: Callable[[Any], str | None],
    revoked_fingerprints: frozenset[str] | set[str],
    media_local: bool,
) -> tuple[Any, tuple, SavedClipFallback | None]:
    """The observation and clips a default review uses, and the fallback taken (if any). `candidates` is only
    called when the newest observation cannot be prepared."""
    if newest_clips or media_local or artifact is None:
        return newest, newest_clips, None
    for observation in sorted(candidates(), key=lambda item: item.id, reverse=True):
        if observation.id == newest.id or observation.video_id != newest.video_id:
            continue
        if observation.extraction_result_id != newest.extraction_result_id:
            continue
        if not (observation.start_seconds >= newest.start_seconds - SPAN_TOLERANCE_SECONDS
                and observation.end_seconds <= newest.end_seconds + SPAN_TOLERANCE_SECONDS):
            continue
        if observation.input_fingerprint in revoked_fingerprints:
            continue
        if review_action(observation) not in (None, QUALIFIED):
            continue
        clips = load_clips(artifact, observation)
        if clips:
            return observation, clips, SavedClipFallback(
                newest.input_fingerprint, observation.input_fingerprint, observation.id,
                'newest observation has no saved clips and its audio is offline; this older observation of the '
                'same extraction has verified clips inside the newest span and no invalidating review')
    return newest, newest_clips, None
