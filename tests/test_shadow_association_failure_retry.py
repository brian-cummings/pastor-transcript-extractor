"""A saved technical failure is retried: never reused as the answer, and replaced (kept as .bak) on rewrite."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pastor_transcript_extractor.speaker_shadow_association import (
    is_reusable_shadow_association,
    load_reusable_shadow_association,
    refresh_shadow_association_receipt,
    write_shadow_association,
)


def _report(outcome: str) -> dict:
    report = {"candidate": {"input_fingerprint": "c" * 64}, "input_fingerprint": "i" * 64, "outcome": outcome,
              "artifact_kind": "speaker_profile_shadow_association", "shadow_mode": True}
    refresh_shadow_association_receipt(report)
    return report


class FailureRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_technical_failure_is_not_reusable(self) -> None:
        self.assertFalse(is_reusable_shadow_association({"outcome": "analysis_failed"}))
        self.assertTrue(is_reusable_shadow_association({"outcome": "proposed_match"}))

    def test_a_retry_replaces_a_saved_failure_and_keeps_it(self) -> None:
        path = write_shadow_association(self.root, _report("analysis_failed"))
        replaced = write_shadow_association(self.root, _report("proposed_match"))
        self.assertEqual(path, replaced)
        self.assertEqual("proposed_match", json.loads(path.read_text())["outcome"])
        self.assertEqual(1, len(list(path.parent.glob("*.failed-*.json.bak"))))
        self.assertEqual([path], list(path.parent.glob("*.json")))
        self.assertIsNotNone(load_reusable_shadow_association(self.root, candidate_fingerprint="c" * 64,
                                                              input_fingerprint="i" * 64))

    def test_an_answer_is_never_overwritten(self) -> None:
        write_shadow_association(self.root, _report("proposed_match"))
        with self.assertRaises(ValueError):
            write_shadow_association(self.root, _report("no_match"))


if __name__ == "__main__":
    unittest.main()
