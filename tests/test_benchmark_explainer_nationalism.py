import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pastor_transcript_extractor.benchmark_explainer import nationalism, score
from pastor_transcript_extractor.bound_claims.common import read_json, write_json
from pastor_transcript_extractor.bound_claims.leaf_pass import PACKS, SIGNAL_COUNTS
from pastor_transcript_extractor.sermon_classification import TranscriptBlock
from pastor_transcript_extractor.sermon_leaf_packs import CHRISTIAN_NATIONALISM, CHRISTIAN_NATIONALISM_V1, CHRISTIAN_NATIONALISM_V2, LEAF_PACKS

LEAVES = ('chosen_nation', 'enforced_christian_practice', 'restricted_other_faiths', 'party_faithfulness',
          'opponents_enemies_of_god', 'christian_dominance')


def _answer(value):
    return SimpleNamespace(leaf_answers={nationalism.PACK: {'probabilities': {leaf: value for leaf in LEAVES}}})


class FakeCache:
    def __init__(self, asked, value):
        self.asked, self.value = asked, value

    def _pack_path(self, pack, identity):
        return Path('/nonexistent') / pack

    def assess_packs(self, client, context, blocks, *, requested_packs, topic_contexts):
        assert requested_packs == frozenset({nationalism.PACK})
        self.asked.extend(b.block_id for b in blocks)
        return {b.block_id: _answer(self.value) for b in blocks}


def _signals(video, topic_scores):
    return dict(video_id=video, pastor='p1', calls=1,
                blocks=[dict(ordinal=i, block_id=i, start_seconds=60.0 * i, end_seconds=60.0 * i + 60, text=f'text {i}',
                             signals={'T:society_public_life': t}) for i, t in enumerate(topic_scores)])


class PackTests(unittest.TestCase):
    def test_pack_asks_one_judgment_per_question_and_v1_stays_registered(self):
        self.assertEqual(tuple(CHRISTIAN_NATIONALISM.definitions), LEAVES)
        self.assertIs(LEAF_PACKS[CHRISTIAN_NATIONALISM.version], CHRISTIAN_NATIONALISM)
        self.assertIs(LEAF_PACKS[CHRISTIAN_NATIONALISM_V1.version], CHRISTIAN_NATIONALISM_V1)
        self.assertEqual(PACKS['N'][0], CHRISTIAN_NATIONALISM.version)
        self.assertEqual(SIGNAL_COUNTS['N'], 6)
        questions = CHRISTIAN_NATIONALISM.questions(0)
        for leaf, definition in CHRISTIAN_NATIONALISM.definitions.items():
            self.assertNotIn(' or cast ', definition)
            question = questions[f'christian_nationalism_0_{leaf}']
            self.assertNotIn('excluded', question['instructions']['task'])
            self.assertTrue(question['criteria']['false'].startswith(CHRISTIAN_NATIONALISM.exclusions[leaf]))
            self.assertIn('Adventist prophetic reading', question['criteria']['false'])

    def test_v3_changes_only_the_chosen_nation_question(self):
        v2, v3 = CHRISTIAN_NATIONALISM_V2.questions(0), CHRISTIAN_NATIONALISM.questions(0)
        changed = sorted(k for k in v3 if v3[k] != v2[k])
        self.assertEqual(changed, ['christian_nationalism_0_chosen_nation'])
        self.assertNotIn('mandate', v3['christian_nationalism_0_chosen_nation']['instructions']['task'])
        self.assertIn('raised up', v3['christian_nationalism_0_chosen_nation']['criteria']['false'])
        self.assertIs(LEAF_PACKS[CHRISTIAN_NATIONALISM_V2.version], CHRISTIAN_NATIONALISM_V2)

    def test_exclusions_leave_other_packs_questions_unchanged(self):
        from pastor_transcript_extractor.sermon_leaf_packs import PUBLIC_LIFE_TREATMENT
        question = PUBLIC_LIFE_TREATMENT.questions(0)['public_life_treatment_0_moral']
        self.assertEqual(question['criteria']['false'], PUBLIC_LIFE_TREATMENT.negative_criteria)

    def test_probe_file_covers_every_leaf_and_the_critical_adventist_cases(self):
        probes = json.loads(nationalism.PROBE_PATH.read_text())
        expected = {leaf for p in probes for leaf in p['expected_positive_leaves']}
        self.assertEqual(expected, set(LEAVES))
        self.assertTrue(any('Revelation 13' in p['target_text'] and p['critical'] for p in probes))
        self.assertTrue(all(not p['expected_positive_leaves'] for p in probes if p['critical']))


class ProbeJudgeTests(unittest.TestCase):
    probes = [dict(target_text='a', expected_positive_leaves=['chosen_nation'], critical=False, reason='r'),
              dict(target_text='b', expected_positive_leaves=[], critical=True, reason='r'),
              dict(target_text='c', expected_positive_leaves=[], critical=False, reason='r')]

    def _probabilities(self, a, b, c, extra=0.0):
        return {0: {**{l: 0.0 for l in LEAVES}, 'chosen_nation': a, 'christian_dominance': extra},
                1: {**{l: 0.0 for l in LEAVES}, 'restricted_other_faiths': b},
                2: {**{l: 0.0 for l in LEAVES}, 'party_faithfulness': c}}

    def test_one_ordinary_miss_passes_and_coexisting_questions_are_not_judged(self):
        result = nationalism.judge_probes(self.probes, self._probabilities(0.9, 0.1, 0.8, extra=0.9))
        self.assertTrue(result['passed'])
        self.assertEqual(result['misses'], 1)
        self.assertEqual(result['results'][0]['found'], ['chosen_nation', 'christian_dominance'])

    def test_unsettled_counts_as_wrong(self):
        result = nationalism.judge_probes(self.probes, self._probabilities(0.6, 0.1, 0.1))
        self.assertFalse(result['results'][0]['correct'])
        self.assertEqual(result['results'][0]['unsettled'], ['chosen_nation'])

    def test_a_critical_miss_fails(self):
        result = nationalism.judge_probes(self.probes, self._probabilities(0.9, 0.4, 0.1))
        self.assertFalse(result['passed'])
        self.assertEqual(result['critical_misses'], 1)


class RoundTests(unittest.TestCase):
    def _setup(self, out):
        write_json(out / 'signals' / 'v1.json', _signals(1, [0.9, 0.1, 0.6]))
        write_json(out / 'signals' / 'v2.json', _signals(2, [0.0, 0.2]))
        write_json(out / score.NATIONALISM_DIR / 'probe' / 'result.json', {'passed': True})
        blocks = [TranscriptBlock(block_id=i, segment_indexes=[i], start_seconds=0, end_seconds=1, text=f'text {i}') for i in range(3)]
        return [dict(video_id=1, pastor='p1', extraction_path='x'), dict(video_id=2, pastor='p2', extraction_path='y')], blocks

    def test_only_public_life_blocks_are_asked_and_readers_change_only_on_accept(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            sermons, blocks = self._setup(out)
            asked = []
            before = read_json(out / 'signals' / 'v1.json')
            with mock.patch.object(score, 'sermon_blocks', return_value=(None, blocks, {b.block_id: None for b in blocks})), \
                 mock.patch.object(score, 'cache_for', return_value=FakeCache(asked, 0.7)), \
                 mock.patch.object(nationalism.arms, '_identities', return_value=[{}]):
                census = nationalism.add(out, sermons, ceiling_usd=Decimal('0.50'), check_only=True)
                self.assertEqual((census['routed_blocks'], census['sermons_with_routed_blocks']), (2, 1))
                result = nationalism.add(out, sermons, ceiling_usd=Decimal('0.50'), client_factory=lambda m: None,
                                         echo=lambda *_: None)
            self.assertEqual(sorted(asked), [0, 2])
            self.assertEqual(result['incomplete_sermons'], [])
            self.assertEqual(read_json(out / 'signals' / 'v1.json'), before)
            review = (out / score.NATIONALISM_DIR / 'round' / 'REVIEW.md').read_text()
            self.assertIn('Of 2 public-life blocks, 2 are likely', review)
            self.assertEqual(score.order(out), 'THLMSP')
            with self.assertRaises(ValueError):   # no more scoring while the review awaits a decision
                score._run(out, out, [], files=out / 'r', ceiling_usd=Decimal('1'), client_factory=None, state=None, echo=print)
            nationalism.decide(out, decision='accept', note='real cases')
            merged = read_json(out / 'signals' / 'v1.json')
            self.assertEqual(merged['blocks'][0]['signals']['N:chosen_nation'], 0.7)
            self.assertNotIn('N:chosen_nation', merged['blocks'][1]['signals'])
            self.assertEqual(score.order(out), 'THLMSPN')

    def test_reject_leaves_signals_alone_and_add_needs_a_passed_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            sermons, blocks = self._setup(out)
            write_json(out / score.NATIONALISM_DIR / 'probe' / 'result.json', {'passed': False})
            with self.assertRaises(ValueError):
                nationalism.add(out, sermons, ceiling_usd=Decimal('0.50'))
            write_json(out / score.NATIONALISM_DIR / 'probe' / 'result.json', {'passed': True})
            before = read_json(out / 'signals' / 'v1.json')
            with mock.patch.object(score, 'sermon_blocks', return_value=(None, blocks, {b.block_id: None for b in blocks})), \
                 mock.patch.object(score, 'cache_for', return_value=FakeCache([], 0.9)), \
                 mock.patch.object(nationalism.arms, '_identities', return_value=[{}]):
                nationalism.add(out, sermons, ceiling_usd=Decimal('0.50'), client_factory=lambda m: None, echo=lambda *_: None)
            nationalism.decide(out, decision='reject', note='false matches')
            self.assertEqual(read_json(out / 'signals' / 'v1.json'), before)
            self.assertEqual(score.order(out), 'THLMSP')


if __name__ == '__main__':
    unittest.main()


class AttemptCountTests(unittest.TestCase):
    def test_worst_case_counts_each_sermon_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            sermons = []
            for video in range(1, 4):   # three sermons, one public-life block each: three requests, not one
                write_json(out / 'signals' / f'v{video}.json', _signals(video, [0.9, 0.1]))
                sermons.append(dict(video_id=video, pastor='p1', extraction_path='x'))
            write_json(out / score.NATIONALISM_DIR / 'probe' / 'result.json', {'passed': True})
            blocks = [TranscriptBlock(block_id=i, segment_indexes=[i], start_seconds=0, end_seconds=1, text=f't{i}') for i in range(2)]
            with mock.patch.object(score, 'sermon_blocks', return_value=(None, blocks, {0: None, 1: None})), \
                 mock.patch.object(score, 'cache_for', return_value=FakeCache([], 0.1)), \
                 mock.patch.object(nationalism.arms, '_identities', return_value=[{}]):
                self.assertEqual(nationalism.add(out, sermons, ceiling_usd=Decimal('0.50'), check_only=True)['worst_case_requests'], 3)

    def test_resume_raises_an_undercounted_attempt_ceiling_and_records_it(self):
        from pastor_transcript_extractor.bound_claims.ledger import PilotLedger
        with tempfile.TemporaryDirectory() as tmp:
            files = Path(tmp)
            ledger = PilotLedger(files / 'ledger.json', ceiling_usd=Decimal('0.50'), ceiling_attempts=2)
            for i in range(2):
                ledger.reserve(f'leaf/v{i}/x/0-0/0', 'leaf', Decimal('0.001'))
            plan = dict(ceiling_usd='0.50', ceiling_attempts=2)
            amended = nationalism._amended_ledger(files, plan, remaining_requests=5)
            self.assertEqual(amended.ceiling_attempts, 2 + 5 + nationalism.ATTEMPT_MARGIN)
            self.assertEqual(read_json(files / 'plan.json')['attempt_ceiling_amendments'][0]['previous'], 2)
            self.assertEqual(amended.ceiling_usd, Decimal('0.50'))
            amended.reserve('leaf/v9/x/0-0/0', 'leaf', Decimal('0.001'))   # now fits
