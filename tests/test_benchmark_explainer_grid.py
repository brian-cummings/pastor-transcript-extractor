import json
import tempfile
import unittest
from pathlib import Path

from pastor_transcript_extractor.benchmark_explainer import grid, score
from pastor_transcript_extractor.caption_normalization import normalize_caption_fragments


def segments(n=12, seconds=30.0):
    return [dict(start_seconds=i * seconds, end_seconds=(i + 1) * seconds, text=f'Sentence number {i} is here.',
                 label='sermon') for i in range(n)]


def blocks_of(segs, size, first_id=0):
    """A grid: consecutive blocks of `size` segments, text by per-block caption normalization (the old builder)."""
    out = []
    for n, start in enumerate(range(0, len(segs), size)):
        idx = list(range(start, min(start + size, len(segs))))
        out.append(dict(block_id=first_id + n, segment_indexes=idx, start_seconds=segs[idx[0]]['start_seconds'],
                        end_seconds=segs[idx[-1]]['end_seconds'],
                        text=normalize_caption_fragments((i, segs[i]['text']) for i in idx).text))
    return out


def payload(segs, blocks, window, model='jev-1.13.0'):
    return dict(segments=segs, sermon_window=dict(start_seconds=window[0], end_seconds=window[1]) if window else None,
                classification=dict(model=model, blocks=blocks,
                                    classifications=[dict(block_id=b['block_id'], label='sermon') for b in blocks]))


class GridTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        self.segs = segments()
        self.grid = blocks_of(self.segs, 3)     # blocks of 90 s: 0-90, 90-180, 180-270, 270-360
        self.sermon = dict(video_id=1, pastor='p7', extraction_path='unused')

    def blocks(self, window, current=None):
        return grid.scoring_blocks(self.out, self.sermon, payload(self.segs, current or self.grid, window))

    def test_blocks_inside_the_window_are_unchanged(self):
        chosen, info = self.blocks((0.0, 360.0))
        self.assertEqual(chosen, self.grid)
        self.assertEqual(info['kept'], 4)

    def test_a_shorter_window_cuts_only_the_edge_block(self):
        chosen, info = self.blocks((120.0, 360.0))   # starts inside block 1 (segments 3, 4, 5)
        self.assertEqual(chosen[1:], self.grid[2:])
        self.assertEqual(chosen[0]['segment_indexes'], [4, 5])
        self.assertEqual(chosen[0]['text'], normalize_caption_fragments((i, self.segs[i]['text']) for i in (4, 5)).text)
        self.assertEqual((chosen[0]['start_seconds'], chosen[0]['end_seconds']), (120.0, 180.0))
        self.assertEqual(info['edge_cut'], 1)

    def test_a_longer_window_adds_blocks_without_shifting_the_others(self):
        short, _ = self.blocks((180.0, 270.0))
        long, _ = self.blocks((90.0, 360.0))
        self.assertIn(short[0], long)
        self.assertEqual(long, self.grid[1:])

    def test_the_frozen_grid_survives_a_new_classification_and_gaps_take_current_blocks(self):
        grid.freeze(self.out, 1, payload(self.segs, self.grid[:3], None, model='gemma3:4b'), source='test')   # covers 0-270
        current = blocks_of(self.segs, 2, first_id=50)    # a new builder: 60-second blocks
        chosen, info = self.blocks((90.0, 360.0), current=current)
        self.assertEqual(chosen[:2], self.grid[1:3])     # old blocks, unchanged
        tail = chosen[2:]
        self.assertTrue(all(b['block_id'] >= grid.CURRENT_ID_OFFSET for b in tail))
        self.assertEqual([i for b in tail for i in b['segment_indexes']], [9, 10, 11])
        self.assertEqual(info['rule'], 'frozen_grid_window')
        self.assertFalse(grid.freeze(self.out, 1, payload(self.segs, current, None), source='again'))   # write-once

    def test_an_edge_block_whose_text_cannot_be_rebuilt_is_kept_or_dropped_whole(self):
        odd = [dict(b, text=b['text'] + ' (edited)') for b in self.grid]
        kept, info = self.blocks((130.0, 360.0), current=odd)    # cuts block 1 (90-180); its midpoint 135 s is inside
        self.assertEqual(kept[0], odd[1])
        self.assertEqual(info['edge_fallback'], 1)
        dropped, _ = self.blocks((150.0, 360.0), current=odd)    # cuts block 1; its midpoint is outside
        self.assertEqual(dropped[0], odd[2])

    def test_local_llm_classifications_keep_their_labelled_blocks(self):
        legacy = payload(self.segs, self.grid, (180.0, 270.0), model='gemma3:4b')
        chosen, info = grid.scoring_blocks(self.out, self.sermon, legacy)
        self.assertEqual(len(chosen), 4)
        self.assertEqual(info['rule'], 'local_llm_labels')

    def test_staleness_compares_content_not_position(self):
        path = self.out / 'p.json'
        path.write_text(json.dumps(payload(self.segs, self.grid, (90.0, 360.0))))
        sermon = dict(self.sermon, extraction_path=str(path))
        units = score.sermon_units(self.out, sermon)
        renumbered = [dict(u, ordinal=u['ordinal'] + 5, block_id=u['block_id'] + 9) for u in units]
        (self.out / 'signals').mkdir()
        (self.out / 'signals' / 'v1.json').write_text(json.dumps(dict(blocks=renumbered)))
        self.assertFalse(score.is_stale(self.out, sermon))
        path.write_text(json.dumps(payload(self.segs, self.grid, (0.0, 360.0))))   # the window grows at the front
        self.assertTrue(score.is_stale(self.out, sermon))


if __name__ == '__main__':
    unittest.main()
