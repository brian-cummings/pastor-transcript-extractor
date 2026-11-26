import json
import tempfile
import unittest
from pathlib import Path

from pastor_transcript_extractor.benchmark_explainer import score
from pastor_transcript_extractor.thought_units import public_set


def proposed(labels, *, model='gemma3:4b', window=(0.0, 400.0), status='accepted'):
    """A saved extraction: one final pass of 100-second blocks with the given labels."""
    blocks = [dict(block_id=i, text=f'block {i} text', start_seconds=100.0 * i, end_seconds=100.0 * (i + 1),
                   segment_indexes=[i]) for i in range(len(labels))]
    return dict(classification=dict(model=model, blocks=blocks,
                                     classifications=[dict(block_id=i, label=l) for i, l in enumerate(labels)]),
                sermon_window=dict(start_seconds=window[0], end_seconds=window[1]) if window else None,
                final_disposition=dict(status=status), segments=[])


def write(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    return path


def signals_for(payload, video_id=1, pastor='p7'):
    units = public_set.unit_records(public_set.sermon_blocks(payload))
    return dict(video_id=video_id, pastor=pastor, calls=1,
                blocks=[dict(ordinal=u['ordinal'], block_id=u['block_id'], start_seconds=u['start_seconds'],
                             end_seconds=u['end_seconds'], text=u['text'], signals={'T:x': 0.9}) for u in units])


class StalenessTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.out = self.root / 'out'

    def _sermon(self, scored_from, now):
        path = write(self.root / 'v1' / 'proposed.json', now)
        write(self.out / 'signals' / 'v1.json', signals_for(scored_from))
        return dict(video_id=1, pastor='p7', extraction_path=str(path))

    def test_unchanged_blocks_are_current(self):
        payload = proposed(['sermon'] * 4)
        self.assertEqual(score.stale_video_ids(self.out, [self._sermon(payload, payload)]), [])

    def test_a_reclassified_window_makes_the_scores_stale(self):
        before = proposed(['other', 'sermon', 'sermon', 'sermon'])
        after = proposed(['other', 'other', 'sermon', 'sermon'], model='jev-1.13.0')
        self.assertEqual(score.stale_video_ids(self.out, [self._sermon(before, after)]), [1])

    def test_unscored_sermons_are_not_stale(self):
        path = write(self.root / 'v2' / 'proposed.json', proposed(['sermon']))
        self.assertEqual(score.stale_video_ids(self.out, [dict(video_id=2, pastor='p7', extraction_path=str(path))]), [])


if __name__ == '__main__':
    unittest.main()
