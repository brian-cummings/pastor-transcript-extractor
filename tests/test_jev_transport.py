import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from pastor_transcript_extractor import jev_transport


class TypeSafeBadRequestError(Exception):
    pass


class TypeSafeAuthenticationError(Exception):
    pass


class RecordingClient:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def system_one(self, state, questions, **options):
        self.calls.append((state, questions, options))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(model='jev-1.13.0')


class TransportTests(unittest.TestCase):
    def setUp(self):
        jev_transport.reset()
        self.addCleanup(jev_transport.reset)

    def test_arguments_pass_through_unchanged(self):
        client = RecordingClient()
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=45.0, client=client)
        state, questions = {'metadata': {'title': 't'}}, {'q': object()}
        transport.system_one(state, questions, model='jev-1.13.0', timeout=45.0)
        transport.system_one(state, questions)
        self.assertIs(client.calls[0][0], state)
        self.assertIs(client.calls[0][1], questions)
        self.assertEqual(client.calls[0][2], {'model': 'jev-1.13.0', 'timeout': 45.0})
        self.assertEqual(client.calls[1][2], {})     # nothing the caller left out is added

    def test_an_unknown_model_stops_every_later_request_without_a_call(self):
        failing = RecordingClient(TypeSafeBadRequestError('400 Unknown model: jev-1.13.0'))
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=45.0, client=failing)
        with self.assertRaises(jev_transport.JevFatalError):
            transport.system_one({}, {})
        other = RecordingClient()
        second = jev_transport.JevTransport(model='jev-1.13.0', timeout=45.0, client=other)
        with self.assertRaises(jev_transport.JevFatalError):
            second.system_one({}, {})
        self.assertEqual(other.calls, [])
        with self.assertRaises(jev_transport.JevFatalError):
            jev_transport.raise_if_tripped()

    def test_authentication_is_fatal_but_an_ordinary_bad_request_is_not(self):
        self.assertTrue(jev_transport.is_fatal(TypeSafeAuthenticationError('401')))
        self.assertFalse(jev_transport.is_fatal(TypeSafeBadRequestError('400 too many tokens')))
        self.assertFalse(jev_transport.is_fatal(RuntimeError('provider failure')))
        transport = jev_transport.JevTransport(model='m', timeout=1.0,
                                               client=RecordingClient(TypeSafeBadRequestError('400 too many tokens')))
        with self.assertRaises(TypeSafeBadRequestError):
            transport.system_one({}, {})
        self.assertIsNone(jev_transport.tripped())


# Raw-HTTP senders of closed experiments whose source is hash-pinned in frozen code identities (learning demo,
# reference-field validation, response presence, selection packet). Editing them would break those contracts, so they
# stay as they are; no new caller may send to TypeSafe outside jev_transport.
FROZEN_HTTP_SENDERS = {'evidence_requests.py', 'typesafe_selection_execution.py', 'evidence_supply_revision.py'}


# Closed G1/G2 feasibility reviews: their source files are fingerprinted by later frozen packets
# (sermon_g1_feasibility_revision, evidence_supply_review), so their SDK clients stay as they were.
FROZEN_SDK_CALLERS = {'sermon_g1_feasibility_review.py', 'sermon_g2_feasibility_review.py'}


class SingleInterfaceTests(unittest.TestCase):
    package = Path(jev_transport.__file__).parent

    def test_only_the_transport_module_imports_the_sdk(self):
        offenders = []
        for path in self.package.rglob('*.py'):
            if path.name == 'jev_transport.py':
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                         else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
                if any(name.split('.')[0] == 'typesafe_sdk' for name in names):
                    offenders.append(str(path.relative_to(self.package)))
        self.assertEqual(sorted(set(offenders) - FROZEN_SDK_CALLERS), [])

    def test_no_new_raw_http_sender(self):
        named = {str(path.relative_to(self.package)) for path in self.package.rglob('*.py')
                 if 'api.typesafe.ai/v1' in path.read_text(encoding='utf-8')}
        # typesafe_selection_packet.py only records the endpoint in its frozen packet; it sends nothing.
        self.assertEqual(named - FROZEN_HTTP_SENDERS - {'typesafe_selection_packet.py'}, set())


if __name__ == '__main__':
    unittest.main()


class CallerWiringTests(unittest.TestCase):
    """Each active caller builds its client through the transport, and its request reaches the SDK unchanged."""

    def setUp(self):
        from unittest import mock
        jev_transport.reset()
        self.sent = []
        sent = self.sent

        class FakeSdkClient:
            def __init__(self, **options):
                self.options = options

            def system_one(self, state, questions, **options):
                sent.append((state, questions, options))
                return SimpleNamespace(
                    model='jev-1.13.0', usage=SimpleNamespace(input_tokens=10, output_tokens=0),
                    nouls={k: SimpleNamespace(noul=0.25) for k in questions},
                    choices={k: SimpleNamespace(choice='target_worship_service_or_sermon', confidence=0.9,
                                                probabilities={'target_worship_service_or_sermon': 0.9}) for k in questions},
                    scores={})

        builder = lambda kind: (lambda **kw: dict(kind=kind, **kw))
        fake = SimpleNamespace(TypeSafeClient=FakeSdkClient, Choice=builder('choice'), Noul=builder('noul'),
                               Score=builder('score'), RetryPolicy=lambda **kw: kw)
        patches = [mock.patch.object(jev_transport, '_sdk', return_value=fake),
                   mock.patch.dict('os.environ', {'TYPESAFE_API_KEY': 'test'})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_recording_verifier_gate_request(self):
        from pastor_transcript_extractor.recording_verifier_typesafe import TypeSafeSdkAdapter
        from pastor_transcript_extractor.sermon_classifier_typesafe import recording_gate_question
        adapter = TypeSafeSdkAdapter(model='jev-1.13.0', timeout_seconds=45.0)
        self.assertIsInstance(adapter._client, jev_transport.JevTransport)
        self.assertEqual(adapter._client._client.options, {'model': 'jev-1.13.0', 'timeout': 45.0})
        adapter.assess_recording_gate({'metadata': {'title': 't'}})
        state, questions, options = self.sent[0]
        question = recording_gate_question()
        self.assertEqual(state, {'metadata': {'title': 't'}})
        self.assertEqual(questions, {'recording_type': dict(kind='choice', instructions=question['instructions'],
                                                            criteria=question['criteria'])})
        self.assertEqual(options, {'model': 'jev-1.13.0', 'timeout': 45.0})

    def test_promotion_metadata_thought_units_and_audit_use_the_transport(self):
        from pastor_transcript_extractor.recording_gate_audit import SdkClient
        from pastor_transcript_extractor.speaker_profile_metadata_attribution_typesafe import (
            TypeSafeSdkNameAttributionProvider)
        from pastor_transcript_extractor.speaker_profile_promotion_typesafe import TypeSafeSdkPromotionProvider
        from pastor_transcript_extractor.thought_units.jev import default_factory
        for client in (TypeSafeSdkPromotionProvider(model='jev-1.13.0')._client,
                       TypeSafeSdkNameAttributionProvider(model='jev-1.13.0')._client,
                       default_factory('jev-1.13.0')[0], SdkClient('jev-1.13.0')._client):
            self.assertIsInstance(client, jev_transport.JevTransport)
        self.assertEqual(default_factory('jev-1.13.0')[0]._client.options, {'model': 'jev-1.13.0', 'timeout': 120.0})
        TypeSafeSdkPromotionProvider(model='jev-1.13.0', timeout_seconds=45.0).assess({'candidate_group': {}})
        self.assertEqual(self.sent[-1][2], {'model': 'jev-1.13.0', 'timeout': 45.0})
        self.assertEqual(list(self.sent[-1][1]), ['same_principal_speaker'])


class FatalStopCallerTests(unittest.TestCase):
    def setUp(self):
        jev_transport.reset()
        self.addCleanup(jev_transport.reset)

    def test_explainer_scoring_stops_instead_of_logging_per_pack(self):
        from unittest import mock
        from pastor_transcript_extractor.benchmark_explainer import score
        failing_cache = SimpleNamespace(assess_packs=mock.Mock(side_effect=jev_transport.JevFatalError('Unknown model')))
        block = SimpleNamespace(block_id=0)
        with mock.patch.object(score, 'sermon_blocks', return_value=([], [block], {0: None})), \
                mock.patch.object(score, 'cache_for', return_value=failing_cache):
            failures = []
            with self.assertRaises(jev_transport.JevFatalError):
                score.score_sermon(Path('.'), {'video_id': 1, 'pastor': 'p1', 'extraction_path': 'x'}, object(),
                                   failures, echo=lambda *_: None)
        self.assertEqual(failures, [])

    def test_no_budget_is_reserved_after_a_fatal_stop(self):
        from unittest import mock
        from pastor_transcript_extractor.bound_claims.leaf_pass import LedgeredClient
        ledger = mock.Mock()
        ledger.entry_count.return_value = 0
        jev_transport.trip(jev_transport.JevFatalError('Unknown model'))
        client = LedgeredClient(ledger, lambda model: object(), 'jev-1.13.0', 'v1')
        with self.assertRaises(jev_transport.JevFatalError):
            client.assess_blocks({}, [SimpleNamespace(block_id=0)], requested_packs=frozenset({'x'}))
        ledger.reserve.assert_not_called()


class Observer:
    def __init__(self, refuse=False):
        self.events, self.refuse = [], refuse

    def reserve(self, *, model, questions):
        if self.refuse:
            raise RuntimeError('ceiling reached')
        self.events.append(('reserve', model, questions))
        return len(self.events)

    def resolve(self, ticket, *, result, error):
        self.events.append(('resolve', ticket, jev_transport.usage_input_tokens(result), type(error).__name__ if error else None))


class UsageClient(RecordingClient):
    def system_one(self, state, questions, **options):
        super().system_one(state, questions, **options)
        return SimpleNamespace(model='jev-1.13.0', usage=SimpleNamespace(input_tokens=1234, output_tokens=9))


class ObserverTests(unittest.TestCase):
    def setUp(self):
        jev_transport.reset()
        self.addCleanup(jev_transport.reset)

    def test_no_observer_leaves_requests_unchanged(self):
        client = UsageClient()
        jev_transport.JevTransport(model='jev-1.13.0', timeout=5, client=client).system_one({'a': 1}, {'q': 1})
        self.assertEqual(len(client.calls), 1)

    def test_observer_reserves_before_and_resolves_with_reported_usage(self):
        observer = Observer()
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=5, client=UsageClient())
        with jev_transport.observed(observer):
            transport.system_one({'a': 1}, {'q1': 1, 'q2': 2})
        transport.system_one({'a': 1}, {'q': 1})   # after the block: not observed
        self.assertEqual(observer.events, [('reserve', 'jev-1.13.0', 2), ('resolve', 1, 1234, None)])

    def test_refused_reservation_sends_nothing(self):
        client = UsageClient()
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=5, client=client)
        with jev_transport.observed(Observer(refuse=True)):
            with self.assertRaises(jev_transport.JevFatalError):
                transport.system_one({}, {'q': 1})
            with self.assertRaises(jev_transport.JevFatalError):   # later requests stop too
                transport.system_one({}, {'q': 1})
        self.assertEqual(client.calls, [])

    def test_failed_request_is_resolved_with_its_error(self):
        observer = Observer()
        transport = jev_transport.JevTransport(model='jev-1.13.0', timeout=5, client=RecordingClient(error=TypeSafeBadRequestError('x')))
        with jev_transport.observed(observer), self.assertRaises(TypeSafeBadRequestError):
            transport.system_one({}, {'q': 1})
        self.assertEqual(observer.events[-1], ('resolve', 1, None, 'TypeSafeBadRequestError'))

    def test_nesting_is_refused(self):
        with jev_transport.observed(Observer()):
            with self.assertRaises(RuntimeError), jev_transport.observed(Observer()):
                pass
