import json
import tempfile
import unittest
from pathlib import Path

from decimal import Decimal
from types import SimpleNamespace

from pastor_transcript_extractor import jev_transport
from pastor_transcript_extractor.benchmark_explainer import refresh, score
from pastor_transcript_extractor.thought_units import public_set


def proposed(labels, *, model='gemma3:4b', window=(0.0, 400.0), status='accepted_sermon'):
    """A saved extraction: one final pass of 100-second blocks with the given labels."""
    blocks = [dict(block_id=i, text=f'block {i} text', start_seconds=100.0 * i, end_seconds=100.0 * (i + 1),
                   segment_indexes=[i]) for i in range(len(labels))]
    return dict(classification=dict(model=model, blocks=blocks,
                                     classifications=[dict(block_id=i, label=l) for i, l in enumerate(labels)]),
                sermon_window=dict(start_seconds=window[0], end_seconds=window[1]) if window else None,
                final_disposition=dict(status=status),
                segments=[dict(start_seconds=b['start_seconds'], end_seconds=b['end_seconds'], text=b['text'], label='sermon')
                          for b in blocks])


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


class RefreshTests(unittest.TestCase):
    """Three legacy sermons of profile 7 (one whose window narrows, one unchanged, one the gate now rejects) and one
    Jev-era sermon that must be skipped."""

    def setUp(self):
        jev_transport.reset()
        self.addCleanup(jev_transport.reset)
        self.root = Path(tempfile.mkdtemp())
        self.out = self.root / 'out'
        self.sermons = []
        self.now = {1: proposed(['other', 'sermon', 'sermon', 'sermon']), 2: proposed(['sermon', 'sermon']),
                    3: proposed(['sermon', 'sermon']), 4: proposed(['sermon'], model='jev-1.13.0')}
        self.after = {1: proposed(['other', 'other', 'sermon', 'sermon'], model='jev-1.13.0', window=(200.0, 400.0)),
                      2: proposed(['sermon', 'sermon'], model='jev-1.13.0'),
                      3: proposed(['other', 'other'], model='jev-1.13.0', window=None, status='rejected_no_sermon')}
        for video, payload in self.now.items():
            path = write(self.root / f'v{video}' / 'extracted' / 'proposed.json', payload)
            write(path.parent / 'llm-classification-v1.json', {'old': video})
            write(self.out / 'signals' / f'v{video}.json', signals_for(payload, video))
            self.sermons.append(dict(video_id=video, pastor='p7', extraction_path=str(path)))
        write(self.out / 'measured.json', {str(v): {'F:sermon_minutes': 10} for v in self.now})
        self.dropped, self.reclassified = [], []

    def _reclassify(self, video_id):
        self.reclassified.append(video_id)
        write(Path(self.sermons[video_id - 1]['extraction_path']), self.after[video_id])

    def _run(self, **kwargs):
        options = dict(profile_ids=[7], video_ids=[], ceiling_usd=Decimal('1.00'), check_only=False,
                       reclassify=self._reclassify, measure=lambda s: {'F:sermon_minutes': 5},
                       drop=self.dropped.extend, echo=lambda *_: None)
        return refresh.run(self.out, 'pilot-1', self.sermons, **(options | kwargs))

    def test_check_only_plans_the_legacy_sermons_and_sends_nothing(self):
        plan = self._run(check_only=True)
        self.assertEqual(plan['video_ids'], [1, 2, 3])
        self.assertEqual(plan['already_jev_skipped'], [4])
        self.assertEqual(self.reclassified, [])
        self.assertTrue((self.out / 'refresh' / 'pilot-1' / 'plan.json').exists())

    def test_the_paid_run_needs_its_plan(self):
        with self.assertRaises(ValueError):
            self._run()

    def test_run_archives_then_clears_stale_scores_and_drops_rejected_recordings(self):
        self._run(check_only=True)
        result = self._run()
        self.assertEqual(self.reclassified, [1, 2, 3])
        self.assertEqual(result['to_rescore'], [1])
        self.assertEqual(result['unchanged'], [2])
        self.assertEqual(result['dropped'], [3])
        self.assertEqual(self.dropped, [3])
        signals = self.out / 'signals'
        self.assertFalse((signals / 'v1.json').exists())
        self.assertTrue((signals / 'v2.json').exists())
        self.assertFalse((signals / 'v3.json').exists())
        archived = self.out / 'refresh' / 'pilot-1' / 'archive' / 'v1'
        self.assertEqual(json.loads((archived / 'proposed.json').read_text()), self.now[1])
        self.assertEqual(json.loads((archived / 'llm-classification-v1.json').read_text()), {'old': 1})
        self.assertEqual(json.loads((archived / 'signals.json').read_text()), signals_for(self.now[1], 1))
        self.assertEqual(json.loads((archived / 'measured.json').read_text()), {'F:sermon_minutes': 10})
        measured = json.loads((self.out / 'measured.json').read_text())
        self.assertEqual(measured['1'], {'F:sermon_minutes': 5})
        self.assertEqual(measured['3'], {'F:sermon_minutes': 10})   # dropped: left as it was
        with self.assertRaises(ValueError):   # complete runs once
            self._run()

    def test_the_ceiling_stops_the_run_before_the_request_and_changes_nothing(self):
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=5, client=SimpleNamespace(
            system_one=lambda *a, **k: SimpleNamespace(usage=SimpleNamespace(input_tokens=60000))))

        def reclassify(video_id):
            for _ in range(3):   # the third request would pass a $0.006 ceiling (each reserves about $0.0028)
                transport.system_one({}, {'q': 1})
            self._reclassify(video_id)

        self._run(check_only=True, ceiling_usd=Decimal('0.006'))
        with self.assertRaises(jev_transport.JevFatalError):
            self._run(ceiling_usd=Decimal('0.006'), reclassify=reclassify)
        self.assertEqual(self.reclassified, [])
        self.assertTrue((self.out / 'signals' / 'v1.json').exists())
        self.assertEqual(json.loads(Path(self.sermons[0]['extraction_path']).read_text()), self.now[1])
        ledger = json.loads((self.out / 'refresh' / 'pilot-1' / 'ledger.json').read_text())
        self.assertEqual(len(ledger['entries']), 2)

    def test_a_stop_swallowed_by_the_fallback_is_undone_and_raised(self):
        def reclassify(video_id):   # production fallback: a tripped first pass becomes a local-LLM classification
            jev_transport.trip(jev_transport.JevFatalError('ceiling'))
            write(Path(self.sermons[video_id - 1]['extraction_path']), proposed(['sermon'], model='gemma3:4b'))

        self._run(check_only=True)
        with self.assertRaises(jev_transport.JevFatalError):
            self._run(reclassify=reclassify)
        self.assertEqual(json.loads(Path(self.sermons[0]['extraction_path']).read_text()), self.now[1])
        self.assertTrue((self.out / 'signals' / 'v1.json').exists())

    def test_an_abstaining_first_pass_restores_the_old_classification(self):
        def reclassify(video_id):
            write(Path(self.sermons[video_id - 1]['extraction_path']), proposed(['sermon'], model='gemma3:4b'))

        self._run(check_only=True)
        result = self._run(reclassify=reclassify)
        self.assertEqual(result['jev_abstained_restored'], [1, 2, 3])
        self.assertEqual(result['to_rescore'], [])
        for video in (1, 2, 3):
            self.assertEqual(json.loads(Path(self.sermons[video - 1]['extraction_path']).read_text()), self.now[video])
            self.assertTrue((self.out / 'signals' / f'v{video}.json').exists())
        self.assertEqual(self.dropped, [])

    def _no_sermon_for(self, *videos):
        def reclassify(video_id):
            if video_id in videos:
                raise RuntimeError(refresh.NO_JEV_SERMON)
            self._reclassify(video_id)
        return reclassify

    def _gate(self, video, choice):
        folder = Path(self.sermons[video - 1]['extraction_path']).parent / 'inference-cache' / 'typesafe-first' / 'jev-1.13.0' / 'recording-gates'
        write(folder / 'g.json', {'answer': {'choice': choice, 'probabilities': {choice: 0.62, 'unclear': 0.3}}})

    def test_no_window_and_a_non_sermon_gate_drops_the_recording_and_keeps_its_files(self):
        self._gate(2, 'other_non_sermon_event')
        self._run(check_only=True)
        result = self._run(reclassify=self._no_sermon_for(2))
        self.assertEqual(result['no_jev_sermon_dropped'], [2])
        self.assertEqual(result['failed'], 0)
        self.assertEqual(self.dropped, [2, 3])
        self.assertFalse((self.out / 'signals' / 'v2.json').exists())
        self.assertTrue((self.out / 'refresh' / 'pilot-1' / 'archive' / 'v2' / 'signals.json').exists())
        self.assertEqual(json.loads(Path(self.sermons[1]['extraction_path']).read_text()), self.now[2])

    def test_no_window_on_a_sermon_keeps_it_with_its_old_classification_and_scores(self):
        self._gate(2, 'target_worship_service_or_sermon')
        self._run(check_only=True)
        result = self._run(reclassify=self._no_sermon_for(2))
        self.assertEqual(result['jev_unresolved_kept'], [2])
        self.assertEqual(self.dropped, [3])
        self.assertTrue((self.out / 'signals' / 'v2.json').exists())
        self.assertEqual(json.loads(Path(self.sermons[1]['extraction_path']).read_text()), self.now[2])

    def test_a_resume_turns_earlier_no_sermon_failures_into_outcomes_without_asking_again(self):
        self._gate(2, 'other_non_sermon_event')
        self._run(check_only=True)
        rows = self.out / 'refresh' / 'pilot-1' / 'rows.json'
        before = refresh.summary_of(self.now[2])
        write(rows, {'2': dict(video_id=2, pastor='p7', before=before, outcome='failed',
                               error=f'RuntimeError: {refresh.NO_JEV_SERMON}')})
        result = self._run()
        self.assertEqual(self.reclassified, [1, 3])
        self.assertEqual(result['no_jev_sermon_dropped'], [2])
        self.assertIn(2, self.dropped)

    def test_recheck_returns_wrongly_dropped_sermons_with_their_scores(self):
        self._run(check_only=True)
        self._run(reclassify=self._no_sermon_for(1, 2))
        rows_path = self.out / 'refresh' / 'pilot-1' / 'rows.json'
        rows = json.loads(rows_path.read_text())
        rows['1'].update(outcome='no_jev_sermon', gate={'choice': 'target_worship_service_or_sermon'})   # old rule
        rows['2'].update(outcome='no_jev_sermon', gate={'choice': 'other_non_sermon_event'})
        rows_path.write_text(json.dumps(rows))
        (self.out / 'signals' / 'v1.json').unlink()
        undropped = []
        result = refresh.recheck(self.out, 'pilot-1', undrop=undropped.extend, echo=lambda *_: None)
        self.assertEqual(result['returned_to_pool'], [1])
        self.assertEqual(undropped, [1])
        self.assertEqual(json.loads((self.out / 'signals' / 'v1.json').read_text()), signals_for(self.now[1], 1))
        self.assertIn(2, result['still_dropped'])

    def test_a_resume_skips_finished_sermons(self):
        self._run(check_only=True)
        calls = []

        def flaky(video_id):
            calls.append(video_id)
            if video_id == 2 and calls.count(2) == 1:
                raise RuntimeError('timeout')
            self._reclassify(video_id)

        first = self._run(reclassify=flaky)
        self.assertEqual(first['failed'], 1)
        rows = self.out / 'refresh' / 'pilot-1' / 'rows.json'
        data = json.loads(rows.read_text()); del data['2']; rows.write_text(json.dumps(data))   # retry the failed one
        second = self._run(reclassify=flaky)
        self.assertEqual(calls, [1, 2, 3, 2])
        self.assertEqual(second['failed'], 0)


class FallbackStopTests(unittest.TestCase):
    def setUp(self):
        jev_transport.reset()
        self.addCleanup(jev_transport.reset)

    def test_a_fatal_first_pass_error_is_not_replaced_by_a_fallback_classification(self):
        from pastor_transcript_extractor import extraction

        def fail(*args, **kwargs):
            raise jev_transport.trip(RuntimeError('Reservation would exceed the pilot ceiling'))

        window = SimpleNamespace(start_seconds=0.0, end_seconds=60.0, included_segment_indexes=[0], confidence=0.9,
                                 suspicious_boundary=False, excluded_segment_indexes=[], suspicious_boundary_reasons=[],
                                 method='rules')
        with self.assertRaises(jev_transport.JevFatalError):
            extraction._classify_with_fallback([], window, classifier='typesafe', llm_client=object(), prompt_version='p',
                                               semantic_classifier=SimpleNamespace(classify_sermon=fail))

    def test_an_ordinary_first_pass_error_still_falls_back(self):
        from pastor_transcript_extractor import extraction

        def fail(*args, **kwargs):
            raise RuntimeError('timeout')

        window = SimpleNamespace(start_seconds=0.0, end_seconds=60.0, included_segment_indexes=[0], confidence=0.9,
                                 suspicious_boundary=False, excluded_segment_indexes=[], suspicious_boundary_reasons=[],
                                 method='rules')
        classification, _ = extraction._classify_with_fallback([], window, classifier='typesafe', llm_client=None,
                                                                prompt_version='p',
                                                                semantic_classifier=SimpleNamespace(classify_sermon=fail))
        self.assertEqual(classification['method'], 'rule_based_fallback')


class ProductionReclassifierTests(unittest.TestCase):
    def _build(self, verifier):
        from unittest import mock
        from pastor_transcript_extractor import application, config, extraction
        from pastor_transcript_extractor.benchmark_explainer import runner
        calls = []
        with mock.patch('pastor_transcript_extractor.commands.common.get_database', return_value='db'), \
                mock.patch.object(config, 'build_paths', return_value='paths'), \
                mock.patch.object(application, 'build_recording_verifier_runner', return_value=verifier), \
                mock.patch.object(extraction, 'reclassify_video', side_effect=lambda *a, **k: calls.append((a, k))):
            runner._production_reclassifier(Path('/base'))(42)
        return calls

    def test_reclassifies_with_jev_and_no_local_llm(self):
        verifier = SimpleNamespace(first_pass=object())
        (args, options), = self._build(verifier)
        self.assertEqual(args, ('db', 'paths', 42))
        self.assertIsNone(options['llm_client'])
        self.assertIs(options['recording_verifier'], verifier)

    def test_refuses_without_the_jev_first_pass(self):
        with self.assertRaises(ValueError):
            self._build(SimpleNamespace(first_pass=None))


class CompareTests(unittest.TestCase):
    CONCERNS = dict(concerns=[dict(id='W1', kind='want', floor=True), dict(id='A1', kind='avoid')])

    @staticmethod
    def reading(**fits):
        return dict(pastors={p: dict(sermons=4, want_fit=f, rank=i + 1, below_floor=floor, wants={'W1': dict(score=f)})
                             for i, (p, (f, floor)) in enumerate(fits.items())})

    def test_small_changes_do_not_count_and_the_saved_reading_is_checked(self):
        before = self.reading(p1=(1.0, []), p2=(0.5, []))
        after = self.reading(p1=(1.15, []), p2=(0.45, []))
        result = refresh.compare(self.CONCERNS, before, after, ['p1', 'p2'], saved=before)
        self.assertEqual(result['moved'], [])
        self.assertTrue(result['before_reproduces_saved_reading'])
        self.assertIn('not the decision test', result['verdict'])

    def test_a_large_change_or_a_floor_crossing_counts(self):
        before = self.reading(p1=(1.0, []), p2=(0.5, []))
        after = self.reading(p1=(0.7, []), p2=(0.45, ['W1']))
        result = refresh.compare(self.CONCERNS, before, after, ['p1', 'p2'], saved=None)
        self.assertEqual(result['moved'], ['p1', 'p2'])
        self.assertIn('justified', result['verdict'])

    def test_only_a_move_in_the_top_10_justifies_the_full_run(self):
        names = [f'p{i}' for i in range(1, 12)]
        before = self.reading(**{p: (1.0, []) for p in names})
        after = self.reading(**{p: (1.0, []) for p in names[:10]}, p11=(0.5, []))
        result = refresh.compare(self.CONCERNS, before, after, names, saved=None)
        self.assertEqual(result['moved'], ['p11'])
        self.assertIn('can wait', result['verdict'])
        after = self.reading(p1=(0.5, []), **{p: (1.0, []) for p in names[1:]})
        result = refresh.compare(self.CONCERNS, before, after, names, saved=None)
        self.assertEqual(result['moved_in_top'], ['p1'])
        self.assertIn('justified', result['verdict'])

    def test_before_restores_archived_scores_and_dropped_sermons(self):
        folder = Path(tempfile.mkdtemp())
        write(folder / 'archive' / 'v3' / 'signals.json', {'old': 3})
        write(folder / 'archive' / 'v3' / 'measured.json', {'F:sermon_minutes': 9})
        write(folder / 'archive' / 'v4' / 'signals.json', {'old': 4})
        rows = {'3': dict(pastor='p7', outcome='dropped'), '4': dict(pastor='p7', outcome='no_jev_sermon'),
                '5': dict(pastor='p7', outcome='failed')}
        sermons, scored, measured = refresh.before_inputs(folder, rows, [dict(video_id=1, pastor='p7')], {1: {'new': 1}},
                                                          {1: {}})
        self.assertEqual([s['video_id'] for s in sermons], [1, 3, 4])
        self.assertEqual(scored[4], {'old': 4})
        self.assertEqual(scored[3], {'old': 3})
        self.assertEqual(measured[3], {'F:sermon_minutes': 9})


if __name__ == '__main__':
    unittest.main()


class ReplayCheckTests(unittest.TestCase):
    ROWS = {'1': dict(outcome='jev_unresolved'), '2': dict(outcome='jev_unresolved'),
            '3': dict(outcome='stale', after=dict(window=dict(start_seconds=100.0, end_seconds=900.0))),
            '4': dict(outcome='jev_unresolved')}

    def judge(self, **changes):
        replayed = {1: dict(tier='medium', start_seconds=10.0, end_seconds=20.0, refused=0),
                    2: dict(tier='low', refused=0),
                    3: dict(tier='high', start_seconds=100.4, end_seconds=900.0, refused=0),
                    4: dict(tier='low', refused=0)}
        for video, result in changes.items():
            replayed[int(video[1:])] = result
        return refresh.replay_checks(self.ROWS, replayed, expect_resolved=[1], expect_unresolved=[2])

    def test_expected_outcomes_and_unchanged_windows_pass(self):
        result = self.judge()
        self.assertEqual(result['verdict'], 'PASS')
        self.assertEqual([c['check'] for c in result['checks']],
                         ['resolves', 'stays unresolved', 'window unchanged', 'reported only'])

    def test_a_moved_window_a_refused_request_or_a_wrong_outcome_fails(self):
        self.assertEqual(self.judge(v3=dict(tier='high', start_seconds=160.0, end_seconds=900.0, refused=0))['verdict'], 'FAIL')
        self.assertEqual(self.judge(v1=dict(tier='medium', start_seconds=1.0, end_seconds=2.0, refused=1))['verdict'], 'FAIL')
        self.assertEqual(self.judge(v2=dict(tier='medium', start_seconds=1.0, end_seconds=2.0, refused=0))['verdict'], 'FAIL')


class ShortWindowTests(unittest.TestCase):
    def test_only_kept_windows_under_15_minutes_are_listed(self):
        w = lambda a, b: dict(window=dict(start_seconds=a, end_seconds=b))
        rows = {'1': dict(outcome='stale', after=w(0.0, 420.0)), '2': dict(outcome='stale', after=w(0.0, 1800.0)),
                '3': dict(outcome='jev_unresolved', before=w(0.0, 300.0)), '4': dict(outcome='dropped', after=w(0.0, 60.0))}
        self.assertEqual(refresh.short_windows(rows), ['1'])


class RiskTests(unittest.TestCase):
    PASTORS = {
        'p1': dict(rank=1, want_fit=1.0, below_floor=[], wants={}),
        'p2': dict(rank=2, want_fit=0.8, below_floor=[], wants={}),
        'p3': dict(rank=3, want_fit=0.7, below_floor=[], wants={}),              # within 0.2 of cutoff
        'p4': dict(rank=4, want_fit=0.3, below_floor=[], wants={}),              # too far
        'p5': dict(rank=5, want_fit=0.9, below_floor=['W1'], wants={'W1': dict(score=-0.1)}),   # floor close
        'p6': dict(rank=6, want_fit=0.9, below_floor=['W1'], wants={'W1': dict(score=-0.6)}),   # floor far
        'p7': dict(rank=7, want_fit=0.75, below_floor=[], wants={}),             # no legacy sermons
    }

    def test_only_profiles_within_both_bounds_with_legacy_sermons_are_at_risk(self):
        legacy = dict(p3=2, p4=5, p5=1, p6=3)
        result = refresh.at_risk(self.PASTORS, legacy, top_n=2, fit_bound=0.2, floor_bound=0.3)
        self.assertEqual([r['pastor'] for r in result['at_risk']], ['p3', 'p5'])
        self.assertEqual(result['legacy_sermons'], 3)

    def test_ineligible_pastors_free_their_place_and_lower_the_cutoff(self):
        # p2 ineligible: the top 2 becomes p1, p3, so the cutoff is p3's 0.7 and p4 (0.3) is still far
        result = refresh.at_risk(self.PASTORS, dict(p2=1, p3=2, p4=5, p7=0), top_n=2, fit_bound=0.2,
                                 floor_bound=0.3, excluded={'p2'})
        self.assertAlmostEqual(result['cutoff_want_fit'], 0.7)
        self.assertEqual(result['at_risk'], [])
        result = refresh.at_risk(self.PASTORS, dict(p2=1, p4=5), top_n=2, fit_bound=0.5, floor_bound=0.3,
                                 excluded={'p2'})
        self.assertEqual([r['pastor'] for r in result['at_risk']], ['p4'])   # ineligible p2 never listed

    def test_a_profile_left_only_with_unresolved_sermons_is_listed_apart(self):
        result = refresh.at_risk(self.PASTORS, dict(p3=1, p5=2), top_n=2, fit_bound=0.2, floor_bound=0.3,
                                 unresolved=dict(p3=1, p5=1))
        self.assertEqual([(r['pastor'], r['legacy_sermons']) for r in result['at_risk']], [('p5', 1)])
        self.assertEqual([r['pastor'] for r in result['unresolved']], ['p3'])

    def test_bounds_come_from_the_largest_rise_not_the_largest_drop(self):
        reports = [dict(profiles=[dict(pastor='p1', change=-0.30, concerns={'W1': dict(before=0.1, after=-0.6)}),
                                  dict(pastor='p2', change=0.05, concerns={'W2': dict(before=0.0, after=0.1)})])]
        seen = refresh.observed_changes(reports, ['W1', 'W2'])
        self.assertAlmostEqual(seen['max_fit_rise'], 0.05)
        self.assertAlmostEqual(seen['max_floor_rise'], 0.1)
        self.assertEqual(refresh.bound_violations(reports[0], ['W1', 'W2'], 0.04, 0.5), ['p2'])
        self.assertEqual(refresh.bound_violations(reports[0], ['W1', 'W2'], 0.05, 0.1), [])   # drops never violate


class EmptyWindowTests(unittest.TestCase):
    def test_a_rejected_recording_has_no_window(self):
        self.assertIsNone(refresh.window({'sermon_window': {'start_seconds': None, 'end_seconds': None}}))
        self.assertEqual(refresh.window({'sermon_window': {'start_seconds': 0.0, 'end_seconds': 60.0}}),
                         {'start_seconds': 0.0, 'end_seconds': 60.0})
