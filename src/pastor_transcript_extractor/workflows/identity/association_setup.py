from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Iterator

from pastor_transcript_extractor.media_artifacts import MediaVerificationCache
from pastor_transcript_extractor.reviewed_speaker_evidence import (
    load_reviewed_speaker_evidence,
)
from pastor_transcript_extractor.speaker_pair_diagnostics import (
    AudioSpanCache,
    EmbeddingCache,
    PairDiagnosticCache,
    SherpaOnnxEmbeddingBackend,
)
from pastor_transcript_extractor.speaker_profile_discovery import (
    ActivityQualifiedSelectionCache,
)
from pastor_transcript_extractor.speaker_shadow_association import (
    ProfileAssociationReadiness,
    ShadowPolicySpec,
    assess_profile_association_readiness,
    load_shadow_policy,
)
from pastor_transcript_extractor.storage import Database
from pastor_transcript_extractor.workflows.identity.association import (
    ShadowAssociationRequest,
)


@dataclass(frozen=True, slots=True)
class ShadowAssociationSetup:
    database: Database
    cache_root: Path
    verification_cache: MediaVerificationCache
    span_cache: AudioSpanCache
    activity_selection_cache: ActivityQualifiedSelectionCache
    policy_spec: ShadowPolicySpec
    readiness: tuple[ProfileAssociationReadiness, ...]
    backend: Any | None
    embedding_cache: EmbeddingCache | None
    pair_diagnostic_cache: PairDiagnosticCache | None


class ShadowAssociationSession:
    """Video-independent association resources reused across one dispatch.

    A batch of single-video association calls otherwise reloads the model,
    reviewed evidence, policy, profile readiness, corpus inventory and the
    span-manifest index for every video. None of these is changed by a
    shadow-association run: the database is opened read-only, association
    writes no review or policy artifacts, and the disk caches keep their
    in-memory indexes current as they write. Reuse is limited to calls with
    an identical resource key; any other request builds afresh. Per-video
    work (scope, admission, routing, comparison) is unchanged.
    """

    def __init__(self) -> None:
        self._key: tuple[Any, ...] | None = None
        self._setup: ShadowAssociationSetup | None = None
        self._inventory: Any | None = None
        self._worker_backends: list[Any] = []
        self._lock = Lock()
        self.setup_builds = 0
        self.setup_reuses = 0

    def setup(
        self,
        key: tuple[Any, ...],
        build: Callable[[], ShadowAssociationSetup],
    ) -> ShadowAssociationSetup:
        if self._setup is not None and self._key == key:
            self.setup_reuses += 1
            return self._setup
        self._key = key
        self._setup = build()
        self._inventory = None
        self._worker_backends = []
        self.setup_builds += 1
        return self._setup

    def inventory(self, database: Database, load: Callable[[Database], Any]) -> Any:
        """Return the corpus inventory for this session's database."""
        if self._setup is None or self._setup.database is not database:
            return load(database)
        if self._inventory is None:
            self._inventory = load(database)
        return self._inventory

    def acquire_worker_backend(self, factory: Callable[[], Any]) -> Any:
        with self._lock:
            if self._worker_backends:
                return self._worker_backends.pop()
        return factory()

    def release_worker_backend(self, backend: Any) -> None:
        with self._lock:
            self._worker_backends.append(backend)


_ACTIVE_SESSION: ContextVar[ShadowAssociationSession | None] = ContextVar(
    "shadow_association_session", default=None
)


@contextmanager
def shadow_association_session() -> Iterator[ShadowAssociationSession]:
    """Reuse video-independent association resources within this block."""
    session = ShadowAssociationSession()
    token = _ACTIVE_SESSION.set(session)
    try:
        yield session
    finally:
        _ACTIVE_SESSION.reset(token)


def active_shadow_association_session() -> ShadowAssociationSession | None:
    return _ACTIVE_SESSION.get()


def _setup_key(
    request: ShadowAssociationRequest, database_path: Path
) -> tuple[Any, ...]:
    return (
        str(Path(database_path).expanduser().resolve()),
        str(request.cache_dir.expanduser().resolve()),
        str(request.evaluation_root.expanduser().resolve()),
        str(request.policy_path.expanduser().resolve()),
        request.minimum_profile_members,
        request.plan_only,
        str(request.model_path.expanduser().resolve()),
        request.model_sha256,
    )


def _build_shared_setup(
    request: ShadowAssociationRequest, database_path: Path
) -> ShadowAssociationSetup:
    database = Database(database_path, readonly=True)
    cache_root = request.cache_dir.expanduser().resolve()
    verification_cache = MediaVerificationCache(
        cache_root / "media-verification"
    )
    span_cache = AudioSpanCache(cache_root)
    evidence = load_reviewed_speaker_evidence(
        request.evaluation_root.expanduser().resolve()
    )
    policy_spec = load_shadow_policy(request.policy_path)
    readiness = tuple(
        assess_profile_association_readiness(
            database,
            evidence,
            minimum_members=request.minimum_profile_members,
        )
    )
    backend = None
    embedding_cache = None
    pair_diagnostic_cache = None
    if not request.plan_only:
        backend = SherpaOnnxEmbeddingBackend(
            request.model_path.expanduser().resolve(),
            expected_sha256=request.model_sha256,
        )
        embedding_cache = EmbeddingCache(cache_root)
        pair_diagnostic_cache = PairDiagnosticCache(cache_root)
    return ShadowAssociationSetup(
        database=database,
        cache_root=cache_root,
        verification_cache=verification_cache,
        span_cache=span_cache,
        activity_selection_cache=ActivityQualifiedSelectionCache(cache_root),
        policy_spec=policy_spec,
        readiness=readiness,
        backend=backend,
        embedding_cache=embedding_cache,
        pair_diagnostic_cache=pair_diagnostic_cache,
    )


def initialize_shadow_association(
    request: ShadowAssociationRequest,
    *,
    database_path: Path,
    pair_cache_progress: Callable[[str, int], None] | None = None,
) -> ShadowAssociationSetup:
    """Open association resources while preserving plan-only boundaries.

    Inside ``shadow_association_session()`` the video-independent resources
    are built once and reused; the per-request pair-cache priming below
    still runs for every call.
    """
    session = active_shadow_association_session()
    if session is None:
        setup = _build_shared_setup(request, database_path)
    else:
        setup = session.setup(
            _setup_key(request, database_path),
            lambda: _build_shared_setup(request, database_path),
        )
    database = setup.database
    candidate_fingerprints = None
    if getattr(request, "youtube_video_id", None) is not None:
        video = database.get_video_by_youtube_id(request.youtube_video_id)
        if video is None:
            raise ValueError(f"Unknown YouTube video ID: {request.youtube_video_id}")
        candidate_fingerprints = tuple(o.input_fingerprint for o in database.list_speaker_observations(video_id=video.id))
    pair_diagnostic_cache = setup.pair_diagnostic_cache
    if pair_diagnostic_cache is not None:
        pair_cache_root = setup.cache_root / "pair-diagnostics"
        if candidate_fingerprints is not None or not pair_cache_root.is_dir() or not next(
            pair_cache_root.glob("*.json"), None
        ):
            root = request.output_root.expanduser().resolve()
            reports = (tuple(dict.fromkeys(p for fp in candidate_fingerprints
                                           for p in (root / fp[:16]).glob("*.json")))
                       if candidate_fingerprints is not None
                       else tuple(root.glob("*/*.json")))
            if pair_cache_progress is not None:
                pair_cache_progress("starting", len(reports))
            pair_diagnostic_cache.prime_from_shadow_associations(reports)
            if pair_cache_progress is not None:
                pair_cache_progress("complete", pair_diagnostic_cache.primed)
    return setup
