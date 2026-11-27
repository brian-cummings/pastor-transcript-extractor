from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import wave

from pastor_transcript_extractor.models import SpeakerObservation
from pastor_transcript_extractor.speaker_pair_diagnostics import (
    AcousticEvidenceUnavailableError,
    AudioSpanCache,
    CachedSpan,
    DecisionPolicy,
    EmbeddingCache,
    ModelSpec,
    PairDiagnosticCache,
    PairOutcome,
    SpanSpec,
    analyze_observation_pair,
    evaluate_reviewed_pair_results,
    measure_non_silent_fraction,
    select_diagnostic_spans,
    validate_reviewed_pair_fixture,
    write_pair_result,
)
from pastor_transcript_extractor.media_artifacts import ArchivedMediaUnavailableError
from pastor_transcript_extractor.storage import Database


class FakeSpanCache:
    def __init__(self, root: Path, *, fail: bool = False):
        self.root = root
        self.fail = fail

    def prepare(self, *, observation, source_audio_path, span):
        if self.fail:
            raise OSError("decoder unavailable")
        key = f"{observation.input_fingerprint}-{span.start_seconds:.3f}"
        digest = hashlib.sha256(key.encode()).hexdigest()
        return CachedSpan(
            observation_fingerprint=observation.input_fingerprint,
            start_seconds=span.start_seconds,
            end_seconds=span.end_seconds,
            wav_path=str(self.root / f"{key}.wav"),
            wav_sha256=digest,
            duration_seconds=span.end_seconds - span.start_seconds,
            rms_dbfs=-20.0,
            clipped_fraction=0.0,
            cache_hit=False,
        )


class FakeBackend:
    def __init__(self, vectors):
        self.vectors = vectors
        self.calls = 0
        digest = hashlib.sha256(repr(sorted(vectors.items())).encode()).hexdigest()
        self.spec = ModelSpec("fake", "review-test", digest, "1")

    def embed(self, wav_path):
        self.calls += 1
        observation = Path(wav_path).name.split("-")[0]
        return self.vectors[observation]


def observation(fingerprint: str, *, start: float = 100.0, end: float = 1100.0):
    return SpeakerObservation(
        id=1,
        video_id=1,
        extraction_result_id=1,
        role="principal_speaker_candidate",
        multiplicity_state="unknown",
        start_seconds=start,
        end_seconds=end,
        artifact_path="speaker-evidence.json",
        content_sha256="b" * 64,
        extractor_version="speaker_evidence_v1",
        input_fingerprint=fingerprint,
        created_at=datetime.now(timezone.utc),
    )


def approved_policy() -> DecisionPolicy:
    return DecisionPolicy(
        version="test-only-v1",
        min_valid_spans=2,
        min_within_median=0.95,
        same_min_cross_p10=0.98,
        same_min_cross_median=0.99,
        different_max_cross_p90=0.10,
    )


class SpeakerPairDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.a = observation("obsA")
        self.b = replace(observation("obsB"), id=2, video_id=2)

    def tearDown(self):
        self.tempdir.cleanup()

    def _analyze(self, backend, *, policy=None, span_cache=None):
        return analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=Path("a.wav"),
            audio_path_b=Path("b.wav"),
            span_cache=span_cache or FakeSpanCache(self.root),
            embedding_cache=EmbeddingCache(self.root / "cache"),
            backend=backend,
            policy=policy,
            span_count=3,
        )

    def test_span_selection_is_deterministic_and_avoids_edges(self):
        first = select_diagnostic_spans(self.a, count=3, duration_seconds=12)
        second = select_diagnostic_spans(self.a, count=3, duration_seconds=12)

        self.assertEqual(first, second)
        self.assertEqual(250.0, first[0].start_seconds)
        self.assertEqual(950.0, first[-1].end_seconds)

    def test_activity_qualified_specs_bypass_absolute_rms_floor(self):
        class QuietSpanCache(FakeSpanCache):
            def prepare(self, **kwargs):
                return replace(super().prepare(**kwargs), rms_dbfs=-60.0)

        result = analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=Path("a.wav"),
            audio_path_b=Path("b.wav"),
            span_cache=QuietSpanCache(self.root),
            embedding_cache=EmbeddingCache(self.root / "quiet-cache"),
            backend=FakeBackend(
                {"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)}
            ),
            policy=approved_policy(),
            span_count=3,
            span_specs_are_activity_qualified=True,
        )

        self.assertNotEqual("too_few_valid_spans", result["reason"])

    def test_prepared_spans_do_not_reopen_parent_audio(self):
        spans = tuple(
            SpanSpec(float(start), float(start + 12))
            for start in (200, 400)
        )
        cache = FakeSpanCache(self.root)
        prepared_a = tuple(
            cache.prepare(
                observation=self.a,
                source_audio_path=Path("offline-a.wav"),
                span=span,
            )
            for span in spans
        )
        prepared_b = tuple(
            cache.prepare(
                observation=self.b,
                source_audio_path=Path("offline-b.wav"),
                span=span,
            )
            for span in spans
        )

        result = analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=None,
            audio_path_b=None,
            span_cache=FakeSpanCache(self.root, fail=True),
            embedding_cache=EmbeddingCache(self.root / "prepared-cache"),
            backend=FakeBackend(
                {"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)}
            ),
            policy=approved_policy(),
            span_specs_a=spans,
            span_specs_b=spans,
            span_specs_are_activity_qualified=True,
            prepared_spans_a=prepared_a,
            prepared_spans_b=prepared_b,
        )

        self.assertEqual(PairOutcome.SAME_SPEAKER, result["outcome"])

    def test_without_approved_policy_valid_analysis_abstains_and_replays_exactly(self):
        backend = FakeBackend({"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)})
        first = self._analyze(backend)
        first_calls = backend.calls
        second = self._analyze(backend)

        self.assertEqual(PairOutcome.INSUFFICIENT_EVIDENCE, first["outcome"])
        self.assertEqual("decision_policy_unavailable", first["reason"])
        self.assertEqual(first, second)
        self.assertEqual(first_calls, backend.calls)
        self.assertFalse(first["registry_mutation_allowed"])

        first_path = self.root / "first.json"
        second_path = self.root / "second.json"
        write_pair_result(first_path, first)
        write_pair_result(second_path, second)
        self.assertEqual(first_path.read_bytes(), second_path.read_bytes())

    def test_complete_pair_diagnostic_replays_independently(self):
        backend = FakeBackend({"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)})
        pair_cache = PairDiagnosticCache(self.root / "pair-cache")
        kwargs = {
            "observation_a": self.a,
            "observation_b": self.b,
            "audio_path_a": Path("a.wav"),
            "audio_path_b": Path("b.wav"),
            "span_cache": FakeSpanCache(self.root),
            "embedding_cache": EmbeddingCache(self.root / "embedding-cache"),
            "backend": backend,
            "policy": approved_policy(),
            "span_count": 3,
            "pair_diagnostic_cache": pair_cache,
        }

        first = analyze_observation_pair(**kwargs)
        calls_after_first = backend.calls
        second = analyze_observation_pair(**kwargs)

        self.assertEqual(first, second)
        self.assertEqual(calls_after_first, backend.calls)
        self.assertEqual(1, pair_cache.misses)
        self.assertEqual(1, pair_cache.hits)

    def test_pair_cache_primes_only_from_verified_association(self):
        backend = FakeBackend({"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)})
        span_cache = FakeSpanCache(self.root)
        result = analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=Path("a.wav"),
            audio_path_b=Path("b.wav"),
            span_cache=span_cache,
            embedding_cache=EmbeddingCache(self.root / "prime-embeddings"),
            backend=backend,
            policy=approved_policy(),
            span_count=3,
        )
        report = {
            "artifact_kind": "speaker_profile_shadow_association",
            "shadow_mode": True,
            "registry_mutation_allowed": False,
            "profiles": [
                {
                    "comparisons": [
                        {
                            "exemplar_observation_id": self.b.id,
                            "exemplar_fingerprint": self.b.input_fingerprint,
                            "exemplar_normalized_audio_sha256": "audio-b",
                            **result,
                        }
                    ]
                }
            ],
        }
        encoded = json.dumps(
            report, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        report["result_sha256"] = hashlib.sha256(encoded).hexdigest()
        report_path = self.root / "association.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")

        pair_cache = PairDiagnosticCache(self.root / "primed-cache")
        pair_cache.prime_from_shadow_associations((report_path,))
        replay_backend = FakeBackend(
            {"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)}
        )
        replay = analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=Path("a.wav"),
            audio_path_b=Path("b.wav"),
            span_cache=span_cache,
            embedding_cache=EmbeddingCache(self.root / "replay-embeddings"),
            backend=replay_backend,
            policy=approved_policy(),
            span_count=3,
            pair_diagnostic_cache=pair_cache,
        )

        self.assertEqual(result, replay)
        self.assertEqual(1, pair_cache.hits)
        self.assertEqual(0, replay_backend.calls)

    def test_audio_span_cache_verifies_nested_manifest_checksum_on_replay(self):
        source = self.root / "source.wav"
        source.write_bytes(b"source-present")
        cache = AudioSpanCache(self.root / "audio-cache")
        span = select_diagnostic_spans(self.a, count=3)[0]
        ffmpeg_calls = []

        def fake_ffmpeg(arguments, **kwargs):
            ffmpeg_calls.append((arguments, kwargs))
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes((1000).to_bytes(2, "little", signed=True) * (16000 * 12))

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run",
            side_effect=fake_ffmpeg,
        ):
            first = cache.prepare(observation=self.a, source_audio_path=source, span=span)
        replay = cache.prepare(observation=self.a, source_audio_path=source, span=span)

        self.assertFalse(first.cache_hit)
        self.assertTrue(replay.cache_hit)
        self.assertEqual(first.wav_sha256, replay.wav_sha256)
        self.assertEqual(1.0, replay.non_silent_fraction)
        self.assertEqual(1, len(ffmpeg_calls))
        arguments, kwargs = ffmpeg_calls[0]
        self.assertIn("-nostdin", arguments)
        self.assertEqual(subprocess.DEVNULL, kwargs["stdin"])

        moved_root = self.root / "moved-cache"
        cache.root.rename(moved_root)
        original_manifest = (moved_root / "spans" / Path(first.wav_path).name).with_suffix(".json")
        historical_bytes = original_manifest.read_bytes()
        moved = AudioSpanCache(moved_root).prepare(
            observation=self.a, source_audio_path=source, span=span,
        )
        self.assertTrue(moved.cache_hit)
        self.assertEqual(str(moved_root / "spans" / Path(first.wav_path).name), moved.wav_path)
        self.assertEqual(historical_bytes, original_manifest.read_bytes())
        self.assertEqual(first.wav_sha256, moved.wav_sha256)

        # The same immutable binding also works with the parent offline.
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        source.unlink()
        offline = AudioSpanCache(moved_root).prepare(
            observation=self.a, source_audio_path=source, span=span,
            expected_source_audio_sha256=source_hash,
        )
        self.assertEqual(moved.wav_path, offline.wav_path)
        Path(moved.wav_path).write_bytes(b"corrupt-relocated-audio")
        with self.assertRaises(AcousticEvidenceUnavailableError):
            AudioSpanCache(moved_root).prepare(
                observation=self.a, source_audio_path=source, span=span,
                expected_source_audio_sha256=source_hash,
            )

    def test_audio_span_cache_invalidates_when_source_content_changes(self):
        source = self.root / "source.wav"
        source.write_bytes(b"source-version-one")
        cache = AudioSpanCache(self.root / "audio-cache")
        span = select_diagnostic_spans(self.a, count=3)[0]
        ffmpeg_calls = []

        def fake_ffmpeg(arguments, **_kwargs):
            ffmpeg_calls.append(arguments)
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes(
                    (1000).to_bytes(2, "little", signed=True) * (16000 * 12)
                )

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run",
            side_effect=fake_ffmpeg,
        ):
            first = cache.prepare(
                observation=self.a, source_audio_path=source, span=span
            )
            source.write_bytes(b"source-version-two-is-different")
            second = cache.prepare(
                observation=self.a, source_audio_path=source, span=span
            )

        self.assertFalse(first.cache_hit)
        self.assertFalse(second.cache_hit)
        self.assertEqual(2, len(ffmpeg_calls))
        manifests = sorted((self.root / "audio-cache" / "spans").glob("*.json"))
        self.assertEqual(2, len(manifests))
        source_hashes = {
            json.loads(path.read_text())["input"]["source_audio_sha256"]
            for path in manifests
        }
        self.assertEqual(2, len(source_hashes))

    def test_audio_span_cache_never_reuses_a_mismatched_authoritative_hash(self):
        source = self.root / "source.wav"
        source.write_bytes(b"authoritative-source")
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        cache = AudioSpanCache(self.root / "hash-bound-cache")
        span = select_diagnostic_spans(self.a, count=3)[0]

        def fake_ffmpeg(arguments, **_kwargs):
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes(
                    (1000).to_bytes(2, "little", signed=True) * (16000 * 12)
                )

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run",
            side_effect=fake_ffmpeg,
        ):
            first = cache.prepare(
                observation=self.a,
                source_audio_path=source,
                span=span,
                expected_source_audio_sha256=source_hash,
            )

        self.assertFalse(first.cache_hit)
        with self.assertRaises(AcousticEvidenceUnavailableError):
            cache.prepare(
                observation=self.a,
                source_audio_path=source,
                span=span,
                expected_source_audio_sha256="wrong-authoritative-hash",
            )

    def test_audio_span_cache_reuses_hash_from_verified_media_layer(self):
        source = self.root / "verified-source.wav"
        source.write_bytes(b"already-verified-source")
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        cache = AudioSpanCache(self.root / "verified-source-cache")

        cache.remember_verified_source(source, source_hash)

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics._sha256_file",
            side_effect=AssertionError("full source must not be rehashed"),
        ):
            self.assertEqual(source_hash, cache._source_audio_sha256(source))

    def test_verified_source_hash_is_invalidated_by_file_stat_change(self):
        source = self.root / "verified-source-change.wav"
        source.write_bytes(b"first")
        cache = AudioSpanCache(self.root / "verified-source-change-cache")
        cache.remember_verified_source(
            source,
            hashlib.sha256(source.read_bytes()).hexdigest(),
        )
        source.write_bytes(b"a changed source")

        self.assertEqual(
            hashlib.sha256(source.read_bytes()).hexdigest(),
            cache._source_audio_sha256(source),
        )

    def test_audio_span_cache_does_not_cross_generation_policies(self):
        source = self.root / "source.wav"
        source.write_bytes(b"policy-bound-source")
        cache = AudioSpanCache(self.root / "policy-bound-cache")
        span = select_diagnostic_spans(self.a, count=3)[0]
        ffmpeg_calls = []

        def fake_ffmpeg(arguments, **_kwargs):
            ffmpeg_calls.append(arguments)
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes(
                    (1000).to_bytes(2, "little", signed=True) * (16000 * 12)
                )

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run",
            side_effect=fake_ffmpeg,
        ):
            first = cache.prepare(
                observation=self.a,
                source_audio_path=source,
                span=span,
                generation_policy_version="canonical-v1",
            )
            second = cache.prepare(
                observation=self.a,
                source_audio_path=source,
                span=span,
                generation_policy_version="canonical-v2",
            )

        self.assertFalse(first.cache_hit)
        self.assertFalse(second.cache_hit)
        self.assertEqual(2, len(ffmpeg_calls))

    def test_audio_span_cache_replays_source_bound_clip_while_archive_is_offline(self):
        archive = self.root / "archive"
        archive.mkdir()
        archived_source = archive / "source.wav"
        archived_source.write_bytes(b"source-present")
        source = self.root / "source.wav"
        source.symlink_to(archived_source)
        source_hash = hashlib.sha256(archived_source.read_bytes()).hexdigest()
        observation = replace(self.a, content_sha256=source_hash)
        cache = AudioSpanCache(self.root / "offline-cache")
        span = select_diagnostic_spans(observation, count=3)[0]

        def fake_ffmpeg(arguments, **_kwargs):
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes(
                    (1000).to_bytes(2, "little", signed=True) * (16000 * 12)
                )

        with patch(
            "pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run",
            side_effect=fake_ffmpeg,
        ):
            first = cache.prepare(
                observation=observation, source_audio_path=source, span=span
            )
        archive.rename(self.root / "archive-offline")
        replay = AudioSpanCache(self.root / "offline-cache").prepare(
            observation=observation, source_audio_path=source, span=span
        )
        self.assertFalse(first.cache_hit)
        self.assertTrue(replay.cache_hit)
        with self.assertRaises(ArchivedMediaUnavailableError):
            AudioSpanCache(self.root / "offline-cache").prepare(
                observation=replace(observation, content_sha256="different"),
                source_audio_path=source,
                span=span,
            )

    def test_unreachable_source_lookup_uses_the_remembered_authoritative_checksum(self):
        archive = self.root / "archive-b"
        archive.mkdir()
        archived_source = archive / "source.wav"
        archived_source.write_bytes(b"source-present")
        source = self.root / "source-b.wav"
        source.symlink_to(archived_source)
        source_hash = hashlib.sha256(archived_source.read_bytes()).hexdigest()
        # the observation's own provenance names an older normalization, so its derived checksum is stale
        observation = replace(self.a, content_sha256="stale-normalization")
        span = select_diagnostic_spans(observation, count=3)[0]

        def fake_ffmpeg(arguments, **_kwargs):
            with wave.open(arguments[-1], "wb") as destination:
                destination.setnchannels(1)
                destination.setsampwidth(2)
                destination.setframerate(16000)
                destination.writeframes((1000).to_bytes(2, "little", signed=True) * (16000 * 12))

        with patch("pastor_transcript_extractor.speaker_pair_diagnostics.subprocess.run", side_effect=fake_ffmpeg):
            AudioSpanCache(self.root / "cache-b").prepare(observation=observation, source_audio_path=source,
                                                          span=span, expected_source_audio_sha256=source_hash)
        archive.rename(self.root / "archive-b-offline")
        offline = AudioSpanCache(self.root / "cache-b")
        with self.assertRaises(ArchivedMediaUnavailableError):   # no checksum: looked up under the stale one
            offline.prepare(observation=observation, source_audio_path=source, span=span)
        offline.remember_verified_source(source, source_hash)
        self.assertTrue(offline.prepare(observation=observation, source_audio_path=source, span=span).cache_hit)

    def test_remembering_an_unreachable_archive_source_is_skipped_and_misses_still_fail_closed(self):
        source = self.root / "unreachable.wav"
        source.symlink_to(self.root / "offline-archive" / "source.wav")
        cache = AudioSpanCache(self.root / "remember-cache")
        cache.remember_verified_source(source, "a" * 64)   # must not raise on a broken archive link
        span = select_diagnostic_spans(self.a, count=3)[0]
        with self.assertRaises(ArchivedMediaUnavailableError):
            cache.prepare(observation=self.a, source_audio_path=source, span=span,
                          expected_source_audio_sha256="a" * 64)

    def test_frame_activity_detects_a_clip_that_is_mostly_silent(self):
        path = self.root / "mostly-silent.wav"
        with wave.open(str(path), "wb") as destination:
            destination.setnchannels(1)
            destination.setsampwidth(2)
            destination.setframerate(16000)
            destination.writeframes(b"\0\0" * (16000 * 10))
            destination.writeframes(
                (1000).to_bytes(2, "little", signed=True) * (16000 * 2)
            )

        fraction = measure_non_silent_fraction(path)

        self.assertGreater(fraction, 0.15)
        self.assertLess(fraction, 0.18)

    def test_recording_activity_profile_adapts_and_caches_quiet_audio(self):
        path = self.root / "quiet-recording.wav"
        frame = 480
        with wave.open(str(path), "wb") as destination:
            destination.setnchannels(1)
            destination.setsampwidth(2)
            destination.setframerate(16000)
            destination.writeframes(b"\0\0" * frame * 80)
            destination.writeframes(
                (300).to_bytes(2, "little", signed=True) * frame * 20
            )
        cache = AudioSpanCache(self.root / "activity-cache")

        first = cache.recording_activity_profile(
            path,
            policy_version="activity-v3",
            frame_duration_ms=30.0,
            reference_percentile=0.90,
            threshold_offset_db=15.0,
            minimum_threshold_dbfs=-60.0,
            maximum_threshold_dbfs=-50.0,
        )
        replay = cache.recording_activity_profile(
            path,
            policy_version="activity-v3",
            frame_duration_ms=30.0,
            reference_percentile=0.90,
            threshold_offset_db=15.0,
            minimum_threshold_dbfs=-60.0,
            maximum_threshold_dbfs=-50.0,
        )

        self.assertLess(first.silence_threshold_dbfs, -50.0)
        self.assertGreaterEqual(first.silence_threshold_dbfs, -60.0)
        self.assertFalse(first.cache_hit)
        self.assertTrue(replay.cache_hit)
        self.assertEqual(
            first.silence_threshold_dbfs,
            replay.silence_threshold_dbfs,
        )

    def test_recording_activity_profile_replays_while_archive_is_offline(self):
        archive = self.root / "activity-archive"
        archive.mkdir()
        archived_source = archive / "source.wav"
        with wave.open(str(archived_source), "wb") as destination:
            destination.setnchannels(1)
            destination.setsampwidth(2)
            destination.setframerate(16000)
            destination.writeframes(
                (300).to_bytes(2, "little", signed=True) * 16000
            )
        source = self.root / "activity-source.wav"
        source.symlink_to(archived_source)
        source_hash = hashlib.sha256(archived_source.read_bytes()).hexdigest()
        cache_root = self.root / "offline-activity-cache"
        options = {
            "expected_source_audio_sha256": source_hash,
            "policy_version": "activity-v3",
            "frame_duration_ms": 30.0,
            "reference_percentile": 0.90,
            "threshold_offset_db": 15.0,
            "minimum_threshold_dbfs": -60.0,
            "maximum_threshold_dbfs": -50.0,
        }

        first = AudioSpanCache(cache_root).recording_activity_profile(
            source, **options
        )
        archive.rename(self.root / "activity-archive-offline")
        replay = AudioSpanCache(cache_root).recording_activity_profile(
            source, **options
        )

        self.assertFalse(first.cache_hit)
        self.assertTrue(replay.cache_hit)
        self.assertEqual(first.source_audio_sha256, replay.source_audio_sha256)

    def test_approved_policy_has_wide_same_different_and_abstention_regions(self):
        same = self._analyze(
            FakeBackend({"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)}),
            policy=approved_policy(),
        )
        different = self._analyze(
            FakeBackend({"obsA": (1.0, 0.0), "obsB": (0.0, 1.0)}),
            policy=approved_policy(),
        )
        borderline = self._analyze(
            FakeBackend({"obsA": (1.0, 0.0), "obsB": (0.8, 0.6)}),
            policy=approved_policy(),
        )

        self.assertEqual(PairOutcome.SAME_SPEAKER, same["outcome"])
        self.assertEqual(PairOutcome.DIFFERENT_SPEAKER, different["outcome"])
        self.assertEqual(PairOutcome.INSUFFICIENT_EVIDENCE, borderline["outcome"])
        self.assertEqual("ambiguous_similarity", borderline["reason"])

    def test_explicit_reviewed_span_specs_are_replayed_instead_of_regenerated(self):
        backend = FakeBackend({"obsA": (1.0, 0.0), "obsB": (1.0, 0.0)})
        specs_a = (SpanSpec(300.0, 312.0), SpanSpec(600.0, 612.0))
        specs_b = (SpanSpec(350.0, 362.0), SpanSpec(650.0, 662.0))

        result = analyze_observation_pair(
            observation_a=self.a,
            observation_b=self.b,
            audio_path_a=Path("a.wav"),
            audio_path_b=Path("b.wav"),
            span_cache=FakeSpanCache(self.root),
            embedding_cache=EmbeddingCache(self.root / "explicit-cache"),
            backend=backend,
            span_specs_a=specs_a,
            span_specs_b=specs_b,
        )

        self.assertEqual([300.0, 600.0], [span["start_seconds"] for span in result["spans"]["a"]])
        self.assertEqual([350.0, 650.0], [span["start_seconds"] for span in result["spans"]["b"]])

    def test_missing_evidence_is_distinct_from_technical_failure(self):
        backend = FakeBackend({"obsA": (1.0, 0.0), "obsB": (0.0, 1.0)})
        missing = analyze_observation_pair(
            observation_a=None,
            observation_b=self.b,
            audio_path_a=None,
            audio_path_b=Path("b.wav"),
            span_cache=FakeSpanCache(self.root),
            embedding_cache=EmbeddingCache(self.root),
            backend=backend,
        )
        failed = self._analyze(backend, span_cache=FakeSpanCache(self.root, fail=True))

        self.assertEqual(PairOutcome.INSUFFICIENT_EVIDENCE, missing["outcome"])
        self.assertEqual("observation_unavailable", missing["reason"])
        self.assertEqual(PairOutcome.ANALYSIS_FAILED, failed["outcome"])
        self.assertEqual("technical_failure", failed["reason"])

    def test_fixture_requires_reviewed_identity_and_exact_span_hashes(self):
        payload = self._fixture_payload()
        validate_reviewed_pair_fixture(payload)
        payload["review_status"] = "draft"
        with self.assertRaisesRegex(ValueError, "explicitly approved"):
            validate_reviewed_pair_fixture(payload)

    def _fixture_payload(self):
        return {
            "schema_version": 1,
            "pair_id": "pair-1",
            "review_status": "approved",
            "reviewer": "human",
            "reviewed_at": "2026-07-15T12:00:00Z",
            "expected_outcome": "same_speaker",
            "variation_tags": ["different_date", "different_microphone"],
            "observations": {
                "a": {
                    "input_fingerprint": "obsA",
                    "reviewed_spans": [{"wav_sha256": "a" * 64}, {"wav_sha256": "b" * 64}],
                },
                "b": {
                    "input_fingerprint": "obsB",
                    "reviewed_spans": [{"wav_sha256": "c" * 64}, {"wav_sha256": "d" * 64}],
                },
            },
        }

    def test_evaluation_requires_exact_reviewed_spans_and_does_not_reward_abstention(self):
        fixture = self._fixture_payload()
        result = {
            "observations": {"a": "obsA", "b": "obsB"},
            "spans": {
                "a": [{"wav_sha256": "a" * 64}, {"wav_sha256": "b" * 64}],
                "b": [{"wav_sha256": "c" * 64}, {"wav_sha256": "d" * 64}],
            },
            "model": {"model_sha256": "e" * 64},
            "policy_version": "reviewed-v1",
            "outcome": "insufficient_evidence",
        }
        report = evaluate_reviewed_pair_results(
            [fixture],
            [result],
            required_decisions_per_outcome=1,
            required_variation_tags=fixture["variation_tags"],
        )

        self.assertEqual(1, report["counts"]["insufficient_evidence"])
        self.assertEqual(0.0, report["rates"]["decision_coverage"])
        self.assertTrue(report["gates"]["observed_zero_error_gate"])
        self.assertFalse(report["gates"]["promotion_ready"])

        result["spans"]["a"][0]["wav_sha256"] = "f" * 64
        mismatch = evaluate_reviewed_pair_results([fixture], [result])
        self.assertEqual(1, mismatch["counts"]["missing_or_nonreplayable_result"])

    def test_decision_policy_file_must_be_approved(self):
        path = self.root / "policy.json"
        path.write_text(
            json.dumps(
                {
                    "review_status": "draft",
                    "version": "v1",
                    "min_valid_spans": 2,
                    "min_within_median": 0.9,
                    "same_min_cross_p10": 0.9,
                    "same_min_cross_median": 0.95,
                    "different_max_cross_p90": 0.2,
                }
            )
        )
        with self.assertRaisesRegex(ValueError, "explicitly approved"):
            DecisionPolicy.from_path(path)

    def test_readonly_database_supports_diagnostics_but_rejects_mutation(self):
        path = self.root / "app.db"
        writable = Database(path)
        writable.initialize()
        writable.add_pastor("sample", "Sample Pastor")
        readonly = Database(path, readonly=True)

        self.assertEqual("sample", readonly.list_pastors()[0].slug)
        with self.assertRaises(sqlite3.OperationalError):
            readonly.add_pastor("forbidden", "Forbidden Write")
        self.assertEqual(1, len(writable.list_pastors()))


if __name__ == "__main__":
    unittest.main()
