import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from pastor_transcript_extractor import recording_gate_audit as audit


class FakeClient:
    def __init__(self, answers, tokens=1200):
        self.answers, self.calls, self.tokens = answers, 0, tokens

    def ask(self, state):
        self.calls += 1
        value = self.answers[state['metadata']['title']]
        if isinstance(value, Exception):
            raise value
        return audit.Answer(dict(multi_person_program=value[0], teaching_session=value[1]), 'jev-test', self.tokens)


def _recording(video_id, title):
    return dict(video_id=video_id, title=title, profile='p1', metadata={'title': title})


class DecideTests(unittest.TestCase):
    def test_either_judgment_high_is_out_both_low_is_keep_otherwise_review(self):
        self.assertEqual(audit.decide({'a': 0.9, 'b': 0.1}), 'out')
        self.assertEqual(audit.decide({'a': 0.1, 'b': 0.75}), 'out')
        self.assertEqual(audit.decide({'a': 0.1, 'b': 0.2}), 'keep')
        self.assertEqual(audit.decide({'a': 0.5, 'b': 0.1}), 'review')


class AcceptanceTests(unittest.TestCase):
    def test_passes_only_within_the_frozen_limits(self):
        def rows(overrides):
            return [dict(video_id=v, decision=overrides.get(v, 'out' if e == 'out' else 'keep'))
                    for v, e in audit.CHECK_SET.items()]
        self.assertTrue(audit.acceptance(rows({}))['passed'])
        self.assertTrue(audit.acceptance(rows({4197: 'review', 4205: 'keep', 42: 'out'}))['passed'])
        self.assertFalse(audit.acceptance(rows({4197: 'keep', 4205: 'keep', 4199: 'review'}))['passed'])  # 17/20
        self.assertFalse(audit.acceptance(rows({4100: 'out'}))['passed'])                               # a seminar
        self.assertFalse(audit.acceptance(rows({42: 'out', 52: 'out'}))['passed'])                     # two controls
        self.assertFalse(audit.acceptance(rows({})[:-1])['passed'])                                    # one missing

    def test_check_set_is_twenty_out_five_seminars_twenty_six_controls(self):
        values = list(audit.CHECK_SET.values())
        self.assertEqual((values.count('out'), len(audit.SEMINARS), values.count('in') - len(audit.SEMINARS)), (20, 5, 26))


class RunTests(unittest.TestCase):
    def test_answers_are_cached_failures_are_errors_and_the_report_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = FakeClient({'Bible Answers Live': (0.95, 0.1), 'Grace': (0.02, 0.05), 'Broken': RuntimeError('down')})
            recordings = [_recording(1, 'Bible Answers Live'), _recording(2, 'Grace'), _recording(3, 'Broken')]
            first = audit.run(recordings, out_dir=root / 'run1', cache_root=root / 'cache', model='jev-test',
                              ceiling_usd=Decimal('1.00'), client_factory=lambda model: client, echo=lambda *_: None)
            self.assertEqual([r['decision'] for r in first['rows']], ['out', 'keep'])
            self.assertEqual([f['video_id'] for f in first['failures']], [3])   # not counted as a 'keep'
            self.assertGreater(Decimal(first['held_for_unknown_usage_usd']), 0)   # the failed call is held, not spent
            self.assertLess(Decimal(first['spent_usd']), Decimal(first['held_for_unknown_usage_usd']))
            self.assertTrue((root / 'run1' / 'REPORT.md').exists())
            self.assertEqual(json.loads((root / 'run1' / 'report.json').read_text())['counts']['out'], 1)
            calls = client.calls
            again = audit.run(recordings[:2], out_dir=root / 'run2', cache_root=root / 'cache', model='jev-test',
                              ceiling_usd=Decimal('1.00'), client_factory=lambda model: client, echo=lambda *_: None)
            self.assertEqual((client.calls, again['requests']), (calls, 0))      # served from the cache

    def test_the_dollar_ceiling_stops_new_requests(self):
        from pastor_transcript_extractor.bound_claims.leaf_pass import JEV_REQUEST_RESERVATION
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = FakeClient({'A': (0.1, 0.1), 'B': (0.1, 0.1)}, tokens=None)   # unknown usage keeps the reservation
            report = audit.run([_recording(1, 'A'), _recording(2, 'B')], out_dir=root / 'run', cache_root=root / 'cache',
                               model='jev-test', ceiling_usd=JEV_REQUEST_RESERVATION * Decimal('1.5'),
                               client_factory=lambda model: client, echo=lambda *_: None)
            self.assertEqual(client.calls, 1)                 # the second reservation would pass the ceiling
            self.assertIn('video 2', report['stopped_at_ceiling'])
            self.assertTrue((root / 'run' / 'REPORT.md').exists())


class CollectTests(unittest.TestCase):
    def test_only_currently_accepted_recordings_are_audited(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = {}
            for video_id, status in ((1, 'accepted_sermon'), (2, 'rejected_no_sermon'), (3, 'review_required')):
                paths[video_id] = root / f'{video_id}.json'
                paths[video_id].write_text(json.dumps({'final_disposition': {'status': status}}))
            database = SimpleNamespace(
                get_latest_extraction_result_for_video=lambda vid: (SimpleNamespace(proposed_json_path=str(paths[vid]))
                                                                    if vid in paths else None),
                get_latest_metadata_artifact_for_video=lambda vid: None)
            videos = [SimpleNamespace(id=v, title=f't{v}', channel_name=None, published_at=None, duration_seconds=None,
                                      url=None) for v in (1, 2, 3, 4)]
            recordings, skipped = audit.collect(database, videos, profile_of={1: 9})
            self.assertEqual([r['video_id'] for r in recordings], [1, 3])
            self.assertEqual(recordings[0]['profile'], 'p9')
            self.assertEqual(skipped, {'no_extraction': 1, 'not_accepted': 1, 'unreadable': 0})


if __name__ == '__main__':
    unittest.main()


class FatalStopTests(unittest.TestCase):
    def test_an_unknown_model_stops_the_audit_after_one_request(self):
        from pastor_transcript_extractor import jev_transport

        class TypeSafeBadRequestError(Exception):
            pass

        jev_transport.reset()
        self.addCleanup(jev_transport.reset)
        client = FakeClient({'A': TypeSafeBadRequestError('400 Unknown model: jev-1.13.0'), 'B': (0.1, 0.1)})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = audit.run([_recording(1, 'A'), _recording(2, 'B')], out_dir=root / 'run', cache_root=root / 'cache',
                               model='jev-test', ceiling_usd=Decimal('1.00'), client_factory=lambda model: client,
                               echo=lambda *_: None)
            self.assertEqual(client.calls, 1)
            self.assertIn('fatal Jev error at video 1', report['stopped_at_ceiling'])
            self.assertEqual(list((root / 'cache').iterdir()), [])     # nothing cached as an answer
