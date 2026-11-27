import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from pastor_transcript_extractor import deepinfra_transport as di
from pastor_transcript_extractor import dossier
from pastor_transcript_extractor.dossier import readable, runner


class FakeTransport:
    def __init__(self, policy, calls):
        self.policy, self.calls = policy, calls

    def chat(self, messages, *, response_format=None):
        self.calls.append(self.policy.reasoning_effort)
        if self.policy is dossier.NOTES_POLICY:
            answer = dict(measure_notes=[dict(measure='Christ-centered', note='Matches the sermons.')])
        elif self.policy is dossier.SUMMARY_POLICY:
            user = messages[1]['content']
            block_text = user.split('[block 0 at 0:00 |', 1)[1].split('\n', 1)[1].split('\n', 1)[0]
            quote = ' '.join(block_text.split()[:8])
            answer = dict(main_point='Grace comes first.', summary='He explains grace.', key_points=['grace'],
                          quotes=[dict(block=0, text=quote), dict(block=0, text='words that were never said in this sermon')],
                          uncertain='')
        else:
            answer = dict(overview='A grace preacher.', preaching_style='Expository.',
                          outlook=[dict(theme='Grace', text='Grace first.', sermons=[1, 2]),
                                   dict(theme='Prophecy', text='One sermon.', sermons=[2]),
                                   dict(theme='Bad', text='No sermon.', sermons=[9])],
                          arcs=[dict(title='A series', text='Builds.', sermons=[1, 2])],
                          positions=[dict(question='Secret rapture?', stance='He rejects it.', sermons=[2]),
                                     dict(question='Ghost?', stance='None.', sermons=[])],
                          interview_checks=['Ask about mentoring.', 'Ask why his score is below the floor.'],
                          bottom_line='Conservative on Sabbath.')
        return di.ChatResult(content=json.dumps(answer), reasoning='r', finish_reason='stop', model=self.policy.model,
                             input_tokens=1000, output_tokens=2000, usd=self.policy.cost(1000, 2000))


def _signals(video):
    return dict(blocks=[dict(ordinal=i, block_id=i, start_seconds=60.0 * i, end_seconds=60.0 * i + 60,
                             text=f'sermon {video} block {i} the grace of God comes before anything we do',
                             signals={'S:divine_grace_initiative': 0.9 if i == 1 else 0.1, 'T:jesus_person_work': 0.7})
                        for i in range(4)])


class QuoteTests(unittest.TestCase):
    def test_quotes_must_appear_word_for_word_in_text_that_was_sent(self):
        excerpts = [dict(ordinal=3, start_seconds=180.0, clock='3:00', text='And so, the grace of God comes first, friends.')]
        kept, dropped = dossier.verify_quotes([dict(block=3, text='the grace of God comes first friends'),
                                               dict(block=3, text='the grace of God is earned by our works')], excerpts)
        self.assertEqual([q['clock'] for q in kept], ['3:00'])
        self.assertEqual(len(dropped), 1)


class MessageTests(unittest.TestCase):
    def test_write_up_and_notes_send_identical_prompt_settings(self):
        self.assertEqual(dossier.PROFILE_POLICY.reasoning_effort, dossier.NOTES_POLICY.reasoning_effort)
        self.assertEqual((dossier.PROFILE_POLICY.model, dossier.PROFILE_POLICY.temperature),
                         (dossier.NOTES_POLICY.model, dossier.NOTES_POLICY.temperature))

    def test_write_up_and_notes_share_a_cacheable_prefix_and_only_the_notes_see_numbers(self):
        summaries = [dict(title='T', main_point='M', summary='S', key_points=['k'])]
        write_up = dossier.profile_messages('Pastor One', summaries)
        notes = dossier.notes_messages('Pastor One', summaries, '- Grace first: -0.2, below typical')
        self.assertEqual(write_up[:2], notes[:2])
        self.assertNotIn('-0.2', json.dumps(write_up))
        self.assertIn('-0.2', notes[-1]['content'])


class RunTests(unittest.TestCase):
    def test_end_to_end_with_a_fake_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / 'evaluation' / 'benchmark-explainer-v1'
            (out / 'signals').mkdir(parents=True)
            sermons = [dict(video_id=v, pastor='p1') for v in (11, 12)]
            for v in (11, 12):
                (out / 'signals' / f'v{v}.json').write_text(json.dumps(_signals(v)))
            fit = dict(version='c', ranked=['p1'], pastors=dict(p1=dict(rank=1, sermons=2, want_fit=1.0, below_floor=[],
                       wants=dict(W1=dict(score=1.0, breadth=dict(on_want_side=2, sermons=2))), avoids={})))
            concerns = dict(church='Test Church', version='c', interview_only=['Administration'],
                            concerns=[dict(id='W1', kind='want', name='Christ-centered', importance='high', floor=True)])
            concerns_path = base / 'concerns.json'
            concerns_path.write_text(json.dumps(concerns))
            report = dict(explained=[dict(dimension='T:jesus_person_work', z=2.0, breadth=dict(on_his_side=2, sermons=2))])
            calls = []
            with mock.patch.object(runner.explainer, '_loaded', return_value=(out, base / 'db', sermons, {}, {}, [], {'p1': {}})), \
                    mock.patch.object(runner, 'reading', return_value=fit), \
                    mock.patch.object(runner, 'assemble', return_value=report), \
                    mock.patch.object(runner.data, 'canonical_pool', side_effect=lambda db, s: s), \
                    mock.patch.object(runner.data, 'pastor_names', return_value={'p1': 'Pastor One'}), \
                    mock.patch.object(runner.data, 'video_details', return_value={
                        11: dict(title='First', url='https://www.youtube.com/watch?v=aaaaaaaaaaa'),
                        12: dict(title='Second', url='https://www.youtube.com/watch?v=bbbbbbbbbbb')}), \
                    mock.patch.object(runner.values, 'reference_scales', return_value={}):
                estimate = runner.run(base, concerns_path, min_sermons=1, check_only=True, echo=lambda *_: None)
                self.assertEqual((estimate['summary_requests'], estimate['profile_requests']), (2, 1))
                with di.deepinfra_concurrency(4):             # summaries in parallel, like Jev workers
                    result = runner.run(base, concerns_path, min_sermons=1, ceiling_usd=Decimal('2'), echo=lambda *_: None,
                                        transport_for=lambda policy: FakeTransport(policy, calls))
                again = runner.run(base, concerns_path, min_sermons=1, ceiling_usd=Decimal('2'), echo=lambda *_: None,
                                   transport_for=lambda policy: FakeTransport(policy, calls))
            self.assertEqual(sorted(calls), ['high', 'high', 'low', 'low'])     # the rerun was served from the cache
            saved = json.loads((Path(result['written'][0]).parent / 'dossier.json').read_text())
            self.assertEqual([s['title'] for s in saved['summaries']], ['First', 'Second'])   # sermon order kept
            self.assertEqual(again['requests'], 0)
            text = Path(result['written'][0]).read_text()
            self.assertIn('# Sermon Summaries', text)
            self.assertIn('one sermon only', text)                           # single-sermon theme marked
            self.assertNotIn('## Bad', text)                                 # theme citing no real sermon left out
            notes = (Path(result['written'][0]).parent / 'INTERNAL_NOTES.md').read_text()
            self.assertIn('Ideology label', notes)                           # "Conservative" flagged, not edited
            self.assertIn('did not match the transcript: 2', notes)          # one invented quote per sermon dropped
            self.assertNotIn('Ideology label', text)                         # pipeline checks stay out of the dossier
            self.assertIn('Measurement talk in reviewer-facing text', notes)  # a leaked score is flagged
            self.assertIn('**Overall fit:** not ranked.', text)
            self.assertIn('Not measurable in sermons: Administration', text)
            self.assertIn('# Across His Sermons', text)
            self.assertIn('| Secret rapture? | He rejects it. | 2 (one sermon) |', text)
            self.assertNotIn('| Ghost?', text)                                # a position citing no sermon is left out
            self.assertIn('Christ-centered: Matches the sermons.', notes)
            self.assertNotIn('Matches the sermons', text)                    # measure notes are internal only


class ReadableTests(unittest.TestCase):
    def _fit(self):
        pastors = {f'p{i}': dict(rank=i, sermons=6, want_fit=1.0 - 0.2 * i, below_floor=['W1'] if i == 5 else [],
                                 wants=dict(W1=dict(score=0.5 - 0.2 * i, breadth=dict(on_want_side=6 - i, sermons=6)),
                                            W2=dict(score=None, breadth=dict(on_want_side=0, sermons=6))),
                                 avoids=dict(A1=dict(blocks=i - 1, sermons=min(i - 1, 2), review=i >= 3)))
                   for i in range(1, 6)}
        return dict(ranked=[f'p{i}' for i in range(1, 6)], pastors=pastors)

    def test_ties_count_half_and_bands_bars_follow_the_place(self):
        tied = readable.place(0.0, [0.0, 0.0, 0.0, 0.5])
        self.assertEqual((tied['lower'], tied['higher'], tied['others']), (0, 1, 4))
        self.assertEqual(readable.band(tied)[0], 'Typical')                 # not 'Among the weakest'
        top = readable.place(9, [1, 2, 3])
        self.assertEqual((readable.bar(top), readable.band(top)[0]), ('`' + '█' * 10 + '`', 'Among the strongest'))
        self.assertEqual(readable.bar(readable.place(0, [1, 2])), '`' + '─' * 10 + '`')
        self.assertEqual(readable.cells(7), '`███████───`')          # one code span: every bar the same length
        self.assertEqual(readable.rank_words(readable.place(5, [1, 2, 9, 9])), 'higher than 50% of preachers')
        self.assertEqual(readable.rank_words(readable.place(0, [1, 2])), 'the lowest of all preachers')
        self.assertIsNone(readable.place(None, [1]))

    def test_fit_section_speaks_plainly_and_hides_raw_scores(self):
        fit = self._fit()
        table = {p: {'T:jesus_person_work': dict(value=0.1 * i)} for i, p in enumerate(fit['ranked'], 1)}
        concerns = dict(church='Test Church', importance_weights=dict(high=2, medium=1), concerns=[
            dict(id='W2', kind='want', name='Service', importance='medium'),
            dict(id='W1', kind='want', name='Christ-centered', importance='high', floor=True),
            dict(id='A1', kind='avoid', name='Partisan preaching', importance='high', **{'for': ['P:advocative']})])
        for pastor, expect in (('p1', ['**Overall fit: Among the strongest** `██████████` ranked first of the 5 preachers scored', 'the highest of all preachers', 'Among the strongest', '| **Christ-centered** ✱✅ | counts double |', 'counts double',
                                       'Not measured', 'none found in his 6 sermons', '20% of preachers scored fall short']),
                               ('p5', ['✱❌', 'listed after every preacher', '⚠️ Flagged for review'])):
            d = dict(fit=fit['pastors'][pastor], concerns_list=concerns['concerns'],
                     context=readable.context(pastor, fit, table, ['T:jesus_person_work']))
            text = '\n'.join(runner.fit_section(d, concerns))
            for phrase in expect:
                self.assertIn(phrase, text)
            self.assertLess(text.index('**Christ-centered**'), text.index('**Service**'))   # high weight first
            self.assertNotIn('+0.', text)                                    # no raw z or want-fit numbers
        self.assertEqual(readable.context('p5', fit, table, ['T:jesus_person_work'])['traits']['T:jesus_person_work']['lower'], 4)


class SelectionTests(unittest.TestCase):
    def test_ineligible_benchmark_floor_and_thin_pastors_are_skipped(self):
        fit = dict(ranked=['p1', 'b2', 'p3', 'p4', 'p5', 'p6'], pastors={
            'p1': dict(sermons=8), 'b2': dict(sermons=9), 'p3': dict(sermons=8), 'p4': dict(sermons=2),
            'p5': dict(sermons=6, below_floor=['W1']), 'p6': dict(sermons=5)})
        self.assertEqual(runner.select(fit, top=2, min_sermons=5, profile_keys=None, excluded={'p1'}), ['p3', 'p6'])


class ExportTests(unittest.TestCase):
    def test_copies_the_indexed_dossiers_in_rank_order_under_descriptive_names(self):
        from pastor_transcript_extractor.dossier import export
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'dossier'
            run = root / 'church-v1'
            for key, name, rank in (('65', 'Jonathan Michael (profile 65)', 2), ('93', 'Mark Waters (profile 93)', 3)):
                (run / f'profile-{key}').mkdir(parents=True)
                (run / f'profile-{key}' / 'DOSSIER.md').write_text(f'# {name}\n')
                (run / f'profile-{key}' / 'dossier.json').write_text(json.dumps(
                    dict(name=name, concerns='church-v1', fit=dict(rank=rank))))
            (run / 'profile-1').mkdir()   # an older run's dossier, not in INDEX.md
            (run / 'INDEX.md').write_text('| 2 | x | [DOSSIER.md](profile-65/DOSSIER.md) |\n'
                                          '| 3 | y | [DOSSIER.md](profile-93/DOSSIER.md) |\n')
            written = export.export(root, dict(version='church-v1', church='Peachtree Hills: Newnan'),
                                    Path(tmp) / 'out')
            self.assertEqual([p.name for p in written],
                             ['01 Jonathan Michael - Peachtree Hills- Newnan dossier.md',
                              '02 Mark Waters - Peachtree Hills- Newnan dossier.md'])
            self.assertEqual(written[0].read_text(), '# Jonathan Michael (profile 65)\n')


if __name__ == '__main__':
    unittest.main()
