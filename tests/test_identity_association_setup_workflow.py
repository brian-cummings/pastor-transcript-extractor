from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from pastor_transcript_extractor.workflows.identity import association_setup
from pastor_transcript_extractor.workflows.identity.association_setup import (
    active_shadow_association_session,
    initialize_shadow_association,
    shadow_association_session,
)


class IdentityAssociationSetupWorkflowTests(unittest.TestCase):
    def request(self, root: Path, *, plan_only: bool) -> SimpleNamespace:
        return SimpleNamespace(
            cache_dir=root / "cache",
            evaluation_root=root / "evaluation",
            policy_path=root / "policy.json",
            minimum_profile_members=3,
            plan_only=plan_only,
            model_path=root / "model.onnx",
            model_sha256="model-sha",
            output_root=root / "output",
        )

    def test_plan_only_setup_does_not_create_acoustic_resources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(association_setup, "Database", return_value="db"),
                patch.object(
                    association_setup,
                    "load_reviewed_speaker_evidence",
                    return_value="evidence",
                ),
                patch.object(
                    association_setup,
                    "load_shadow_policy",
                    return_value="policy",
                ),
                patch.object(
                    association_setup,
                    "assess_profile_association_readiness",
                    return_value=("ready",),
                ),
                patch.object(
                    association_setup, "SherpaOnnxEmbeddingBackend"
                ) as backend,
                patch.object(association_setup, "EmbeddingCache") as embeddings,
                patch.object(association_setup, "PairDiagnosticCache") as pairs,
            ):
                setup = initialize_shadow_association(
                    self.request(root, plan_only=True),
                    database_path=root / "app.db",
                )

        self.assertEqual(("ready",), setup.readiness)
        self.assertIsNone(setup.backend)
        self.assertIsNone(setup.embedding_cache)
        self.assertIsNone(setup.pair_diagnostic_cache)
        backend.assert_not_called()
        embeddings.assert_not_called()
        pairs.assert_not_called()

    def test_live_setup_primes_missing_pair_cache_with_progress(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_dir = root / "output" / "candidate"
            report_dir.mkdir(parents=True)
            (report_dir / "report.json").write_text("{}", encoding="utf-8")
            pair_cache = Mock(primed=4)
            progress = []
            with (
                patch.object(association_setup, "Database", return_value="db"),
                patch.object(
                    association_setup,
                    "load_reviewed_speaker_evidence",
                    return_value="evidence",
                ),
                patch.object(
                    association_setup,
                    "load_shadow_policy",
                    return_value="policy",
                ),
                patch.object(
                    association_setup,
                    "assess_profile_association_readiness",
                    return_value=(),
                ),
                patch.object(
                    association_setup,
                    "SherpaOnnxEmbeddingBackend",
                    return_value="backend",
                ),
                patch.object(
                    association_setup,
                    "PairDiagnosticCache",
                    return_value=pair_cache,
                ),
            ):
                setup = initialize_shadow_association(
                    self.request(root, plan_only=False),
                    database_path=root / "app.db",
                    pair_cache_progress=lambda stage, count: progress.append(
                        (stage, count)
                    ),
                )

        self.assertEqual("backend", setup.backend)
        reports = pair_cache.prime_from_shadow_associations.call_args.args[0]
        self.assertEqual(1, len(reports))
        self.assertEqual([("starting", 1), ("complete", 4)], progress)

    def test_single_video_primes_only_its_current_and_historical_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for prefix in ("current", "historical", "unrelated"):
                target = root / "output" / prefix / "report.json"
                target.parent.mkdir(parents=True)
                target.write_text("{}")
            # Even an already-populated cache must reuse this video's saved leaves.
            pair_dir = root / "cache" / "pair-diagnostics"
            pair_dir.mkdir(parents=True)
            (pair_dir / "existing.json").write_text("{}")
            db = Mock()
            db.get_video_by_youtube_id.return_value = SimpleNamespace(id=7)
            db.list_speaker_observations.return_value = (
                SimpleNamespace(input_fingerprint="current"),
                SimpleNamespace(input_fingerprint="historical"),
            )
            request = self.request(root, plan_only=False)
            request.youtube_video_id = "video"
            pairs = Mock(primed=2)
            with (patch.object(association_setup, "Database", return_value=db),
                  patch.object(association_setup, "load_reviewed_speaker_evidence"),
                  patch.object(association_setup, "load_shadow_policy"),
                  patch.object(association_setup, "assess_profile_association_readiness", return_value=()),
                  patch.object(association_setup, "SherpaOnnxEmbeddingBackend"),
                  patch.object(association_setup, "PairDiagnosticCache", return_value=pairs)):
                initialize_shadow_association(request, database_path=root / "app.db")
            reports = pairs.prime_from_shadow_associations.call_args.args[0]
            self.assertEqual({"current", "historical"}, {p.parent.name for p in reports})
            db.list_speaker_observations.assert_called_once_with(video_id=7)

    def _patched_setup(self, db, pairs):
        return (
            patch.object(association_setup, "Database", return_value=db),
            patch.object(association_setup, "load_reviewed_speaker_evidence"),
            patch.object(association_setup, "load_shadow_policy"),
            patch.object(association_setup, "assess_profile_association_readiness", return_value=()),
            patch.object(association_setup, "SherpaOnnxEmbeddingBackend"),
            patch.object(association_setup, "PairDiagnosticCache", return_value=pairs),
        )

    def test_session_reuses_shared_setup_but_primes_each_video(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for prefix in ("first", "second"):
                target = root / "output" / prefix / "report.json"
                target.parent.mkdir(parents=True)
                target.write_text("{}")
            db = Mock()
            videos = {"a": SimpleNamespace(id=1), "b": SimpleNamespace(id=2)}
            db.get_video_by_youtube_id.side_effect = videos.get
            db.list_speaker_observations.side_effect = lambda video_id: (
                SimpleNamespace(input_fingerprint="first" if video_id == 1 else "second"),
            )
            pairs = Mock(primed=0)
            patches = self._patched_setup(db, pairs)
            with patches[0] as database, patches[1] as evidence, patches[2], \
                    patches[3] as readiness, patches[4] as backend, patches[5]:
                with shadow_association_session() as session:
                    setups = []
                    for video in ("a", "b"):
                        request = self.request(root, plan_only=False)
                        request.youtube_video_id = video
                        setups.append(initialize_shadow_association(
                            request, database_path=root / "app.db"))
                    changed = self.request(root, plan_only=False)
                    changed.youtube_video_id = "a"
                    changed.minimum_profile_members = 4
                    rebuilt = initialize_shadow_association(
                        changed, database_path=root / "app.db")
                self.assertIsNone(active_shadow_association_session())
                outside = self.request(root, plan_only=False)
                outside.youtube_video_id = "a"
                initialize_shadow_association(outside, database_path=root / "app.db")

        self.assertIs(setups[0], setups[1])
        self.assertIsNot(setups[0], rebuilt)
        self.assertEqual((2, 1), (session.setup_builds, session.setup_reuses))
        # Built for the first key, the changed key, and once outside the session.
        for loader in (database, evidence, readiness, backend):
            self.assertEqual(3, loader.call_count)
        primed = [
            {path.parent.name for path in call.args[0]}
            for call in pairs.prime_from_shadow_associations.call_args_list
        ]
        self.assertEqual([{"first"}, {"second"}, {"first"}, {"first"}], primed)

    def test_session_inventory_and_worker_backends_are_reused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = Mock()
            db.get_video_by_youtube_id.return_value = SimpleNamespace(id=1)
            db.list_speaker_observations.return_value = ()
            patches = self._patched_setup(db, Mock(primed=0))
            with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                with shadow_association_session() as session:
                    request = self.request(root, plan_only=False)
                    request.youtube_video_id = "a"
                    setup = initialize_shadow_association(
                        request, database_path=root / "app.db")
                    load = Mock(return_value="inventory")
                    self.assertEqual("inventory", session.inventory(setup.database, load))
                    self.assertEqual("inventory", session.inventory(setup.database, load))
                    load.assert_called_once_with(setup.database)
                    # A different database is never served the cached inventory.
                    session.inventory(Mock(), load)
                    self.assertEqual(2, load.call_count)

                    factory = Mock(side_effect=["worker-1", "worker-2"])
                    first = session.acquire_worker_backend(factory)
                    second = session.acquire_worker_backend(factory)
                    session.release_worker_backend(first)
                    session.release_worker_backend(second)
                    reused = {
                        session.acquire_worker_backend(factory),
                        session.acquire_worker_backend(factory),
                    }
        self.assertEqual({"worker-1", "worker-2"}, reused)
        self.assertEqual(2, factory.call_count)


if __name__ == "__main__":
    unittest.main()
