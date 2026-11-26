import json
import unittest
from decimal import Decimal
from pathlib import Path

from pastor_transcript_extractor import deepinfra_transport as di

POLICY = di.ChatPolicy(model='deepseek-ai/DeepSeek-V4-Pro-0813', input_usd_per_million='1.30',
                       output_usd_per_million='2.60', output_cap=8000, reasoning_effort='low')


def ok(content='{"a": 1}', finish='stop', usage=(1000, 500)):
    return 200, json.dumps(dict(model=POLICY.model, choices=[dict(finish_reason=finish, message=dict(
        content=content, reasoning_content='thinking'))], usage=dict(prompt_tokens=usage[0], completion_tokens=usage[1])))


class Recorder:
    def __init__(self, *responses):
        self.responses, self.bodies = list(responses), []

    def __call__(self, body, *, key, timeout):
        self.bodies.append(body)
        return self.responses.pop(0)


class TransportTests(unittest.TestCase):
    def setUp(self):
        di.reset()
        self.addCleanup(di.reset)

    def test_sends_the_policy_and_messages_and_prices_reported_usage(self):
        post = Recorder(ok())
        result = di.DeepInfraTransport(POLICY, post=post).chat([dict(role='user', content='hi')],
                                                               response_format={'type': 'json_object'})
        body = post.bodies[0]
        self.assertEqual((body['model'], body['max_tokens'], body['reasoning_effort'], body['stream']),
                         (POLICY.model, 8000, 'low', False))
        self.assertEqual(body['response_format'], {'type': 'json_object'})
        self.assertEqual((result.content, result.reasoning, result.input_tokens), ('{"a": 1}', 'thinking', 1000))
        self.assertEqual(result.usd, Decimal('0.0026'))

    def test_a_prompt_cache_hit_is_recorded_and_priced_at_the_cached_rate(self):
        policy = di.ChatPolicy(**{**POLICY.__dict__, 'cached_input_usd_per_million': '0.10'})
        body = json.loads(ok()[1])
        body['usage']['prompt_tokens_details'] = {'cached_tokens': 800}
        result = di.DeepInfraTransport(policy, post=Recorder((200, json.dumps(body)))).chat([])
        self.assertEqual(result.cached_tokens, 800)
        self.assertEqual(result.usd, (Decimal(200) * Decimal('1.30') + Decimal(800) * Decimal('0.10')
                                      + Decimal(500) * Decimal('2.60')) / Decimal(1_000_000))

    def test_worst_case_reserves_the_whole_output_cap(self):
        self.assertGreaterEqual(POLICY.worst_case([dict(role='user', content='x' * 3600)]), POLICY.cost(1000, 8000))

    def test_hitting_the_output_cap_is_a_costed_failure(self):
        with self.assertRaises(di.OutputCapReached) as caught:
            di.DeepInfraTransport(POLICY, post=Recorder(ok(content='', finish='length', usage=(900, 8000)))).chat([])
        self.assertEqual(caught.exception.result.usd, POLICY.cost(900, 8000))

    def test_a_bad_key_or_unknown_model_stops_every_later_request(self):
        post = Recorder((401, 'unauthorized'))
        with self.assertRaises(di.DeepInfraFatalError):
            di.DeepInfraTransport(POLICY, post=post).chat([])
        later = Recorder(ok())
        with self.assertRaises(di.DeepInfraFatalError):
            di.DeepInfraTransport(POLICY, post=later).chat([])
        self.assertEqual(later.bodies, [])
        self.assertTrue(di.is_fatal_status(404, '{"error": "Model not found"}'))
        self.assertFalse(di.is_fatal_status(429, 'rate limited'))

    def test_a_server_error_fails_only_that_request(self):
        with self.assertRaises(di.DeepInfraRequestError):
            di.DeepInfraTransport(POLICY, post=Recorder((503, 'busy'))).chat([])
        di.DeepInfraTransport(POLICY, post=Recorder(ok())).chat([])   # not tripped


FROZEN_DEEPINFRA_SENDERS = {'deepinfra_requests.py', 'deepinfra_streaming.py'}


class SingleInterfaceTests(unittest.TestCase):
    def test_no_new_deepinfra_sender(self):
        package = Path(di.__file__).parent
        senders = {str(p.relative_to(package)) for p in package.rglob('*.py')
                   if 'api.deepinfra.com/v1' in p.read_text(encoding='utf-8')}
        self.assertEqual(senders - FROZEN_DEEPINFRA_SENDERS - {'deepinfra_transport.py'}, set())



class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        di.reset()

    def test_requests_in_flight_never_exceed_the_worker_count(self):
        import threading
        import time
        from concurrent.futures import ThreadPoolExecutor
        state = dict(active=0, peak=0)
        guard = threading.Lock()

        def slow(body, *, key, timeout):
            with guard:
                state['active'] += 1
                state['peak'] = max(state['peak'], state['active'])
            time.sleep(0.02)
            with guard:
                state['active'] -= 1
            return ok()

        with di.deepinfra_concurrency(3):
            transport = di.DeepInfraTransport(POLICY, post=slow)
            with ThreadPoolExecutor(10) as pool:
                list(pool.map(lambda _: transport.chat([]), range(12)))
            self.assertEqual(di.deepinfra_workers(), 3)
        self.assertEqual(state['peak'], 3)

    def test_the_account_limit_is_enforced(self):
        with self.assertRaises(ValueError):
            with di.deepinfra_concurrency(201):
                pass


if __name__ == '__main__':
    unittest.main()
