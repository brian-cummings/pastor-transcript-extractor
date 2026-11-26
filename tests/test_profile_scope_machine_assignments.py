"""Active machine assignments count toward a profile's analysis scope, never toward reviewed membership."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pastor_transcript_extractor.config import build_paths, ensure_directories
from pastor_transcript_extractor.models import SourceType, VideoStatus
from pastor_transcript_extractor.profile_analysis import (
    machine_assigned_observation_ids,
    resolve_profile_sermon_scope,
)
from pastor_transcript_extractor.storage import Database


class MachineAssignmentScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        paths = build_paths(base)
        ensure_directories(paths)
        self.db = Database(paths.database)
        self.db.initialize()
        pastor = self.db.add_pastor("sample", "Sample Pastor")
        source = self.db.add_source("https://www.youtube.com/@sample", SourceType.CHANNEL, pastor_id=pastor.id)
        self.profile = self.db.ensure_speaker_profile(stable_key="person:a", display_label="A", lifecycle_state="active",
                                                      created_reason="test")
        self.other = self.db.ensure_speaker_profile(stable_key="person:b", display_label="B", lifecycle_state="active",
                                                    created_reason="test")
        self.obs = []
        for i in range(3):
            video = self.db.add_video(source_id=source.id, pastor_id=pastor.id, youtube_video_id=f"v{i}",
                                      title=f"Sermon {i}", url=f"https://www.youtube.com/watch?v=v{i}",
                                      status=VideoStatus.EXTRACTED)
            extraction = self.db.add_extraction_result(video_id=video.id, version=1,
                                                       proposed_text_path=str(base / f"p{i}.md"),
                                                       proposed_json_path=str(base / f"p{i}.json"))
            self.obs.append(self.db.add_speaker_observation(
                video_id=video.id, extraction_result_id=extraction.id, role="principal_speaker_candidate",
                multiplicity_state="single", start_seconds=0.0, end_seconds=60.0, artifact_path=str(base / f"p{i}.json"),
                content_sha256=f"c{i}", extractor_version="test-v1", input_fingerprint=f"obs-{i}"))
        # obs[0] reviewed into the profile; obs[1] and obs[2] machine-assigned to it
        self.db.add_profile_observation_event(profile_id=self.profile.id, observation_id=self.obs[0].id, action="attach",
                                              reviewer="test", reason="verified", event_fingerprint="attach-0")
        self.evidence = {i: self._activate(i) for i in (1, 2)}

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _activate(self, i: int) -> int:
        evidence = self.db.add_speaker_machine_evidence(
            observation_id=self.obs[i].id, profile_id=self.profile.id, candidate_input_fingerprint=f"obs-{i}",
            association_result_sha256=f"r{i}", association_artifact_path=f"/tmp/a{i}.json", model_fingerprint="m",
            policy_fingerprint="p", profile_snapshot_fingerprint="s", exemplar_fingerprints_json="[]",
            same_exemplar_count=2, different_exemplar_count=0, decision="proposed_match", evidence_fingerprint=f"e{i}")
        self._event(i, evidence, "activate")
        return evidence

    def _event(self, i: int, evidence: int, action: str) -> None:
        self.db.add_speaker_machine_assignment_event(
            machine_evidence_id=evidence, observation_id=self.obs[i].id, profile_id=self.profile.id, action=action,
            actor="test", reason=action, event_fingerprint=f"{action}-{i}-{evidence}")

    def test_active_assignments_join_the_analysis_scope_but_not_reviewed_membership(self) -> None:
        scope = resolve_profile_sermon_scope(self.db, self.profile.id)
        self.assertEqual(sorted(o.id for o in self.obs), list(scope.observation_ids))
        self.assertEqual((self.obs[1].id, self.obs[2].id), scope.machine_observation_ids)
        self.assertEqual([self.obs[0].id], self.db.list_effective_observation_ids_for_profile(self.profile.id))

    def test_a_revoked_assignment_leaves_the_scope(self) -> None:
        self._event(1, self.evidence[1], "revoke")
        self.assertEqual([self.obs[2].id], machine_assigned_observation_ids(self.db, self.profile.id))

    def test_a_reviewed_decision_wins(self) -> None:
        self.db.add_profile_observation_event(profile_id=self.other.id, observation_id=self.obs[1].id, action="attach",
                                              reviewer="test", reason="other speaker", event_fingerprint="attach-1-b")
        self.db.add_profile_observation_event(profile_id=self.profile.id, observation_id=self.obs[2].id, action="attach",
                                              reviewer="test", reason="x", event_fingerprint="attach-2")
        self.db.add_profile_observation_event(profile_id=self.profile.id, observation_id=self.obs[2].id, action="detach",
                                              reviewer="test", reason="not him", event_fingerprint="detach-2")
        self.assertEqual([], machine_assigned_observation_ids(self.db, self.profile.id))

    def test_a_profile_with_only_machine_assignments_has_a_scope(self) -> None:
        self.db.add_profile_observation_event(profile_id=self.profile.id, observation_id=self.obs[0].id, action="detach",
                                              reviewer="test", reason="x", event_fingerprint="detach-0")
        scope = resolve_profile_sermon_scope(self.db, self.profile.id)
        self.assertEqual(2, len(scope.videos))


if __name__ == "__main__":
    unittest.main()
