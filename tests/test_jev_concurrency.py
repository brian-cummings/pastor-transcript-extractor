"""Parallel Jev requests in the shared block cache, and the journal ledger that keeps up with them."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from pastor_transcript_extractor.bound_claims.leaf_pass import LedgeredClient
from pastor_transcript_extractor.bound_claims.ledger import CeilingExceeded, PilotLedger
from pastor_transcript_extractor.recording_verifier_typesafe import TypeSafeSdkAdapter
from pastor_transcript_extractor.sermon_classification import TranscriptBlock
from pastor_transcript_extractor.sermon_classifier_typesafe import TypeSafeBlockCache, jev_concurrency, jev_workers
from pastor_transcript_extractor.sermon_leaf_packs import LISTENER_DIRECTIVES as PACK
from pastor_transcript_extractor.sermon_topics import TopicBlockContext


class SlowSdk:
    """Records how many requests are in flight at once."""

    def __init__(self, fail_on: int | None = None):
        self.lock, self.active, self.peak, self.requests, self.fail_on = threading.Lock(), 0, 0, 0, fail_on

    def system_one(self, state, questions, **kwargs):
        with self.lock:
            self.active += 1
            self.requests += 1
            number = self.requests
            self.peak = max(self.peak, self.active)
        time.sleep(0.05)
        with self.lock:
            self.active -= 1
        if number == self.fail_on:
            raise RuntimeError('provider failure')
        return SimpleNamespace(model='jev-1.13.0', nouls={k: SimpleNamespace(noul=0.8) for k in questions},
                               choices={}, scores={}, usage=SimpleNamespace(input_tokens=1000, output_tokens=0))


def adapter(sdk):
    result = object.__new__(TypeSafeSdkAdapter)
    result.model, result.timeout_seconds, result._client = 'jev-1.13.0', 45, sdk
    result._Noul = lambda **kwargs: kwargs
    return result


def blocks(n):
    return [TranscriptBlock(i, [i], i * 60.0, i * 60.0 + 60, f'Block {i}: serve your neighbor.') for i in range(n)]


def contexts(items):
    return {b.block_id: TopicBlockContext(target_text=b.text, leading_context='', trailing_context='', diagnostics={})
            for b in items}


def assess(root, sdk, items, client=None):
    cache = TypeSafeBlockCache(root, model='jev-1.13.0')
    return cache.assess_packs(client or adapter(sdk), {}, items, requested_packs=frozenset({PACK.version}),
                              topic_contexts=contexts(items))


class BlockCacheConcurrencyTests(unittest.TestCase):
    def test_default_is_one_at_a_time_and_the_setting_is_restored(self):
        self.assertEqual(jev_workers(), 1)
        with jev_concurrency(3):
            self.assertEqual(jev_workers(), 3)
        self.assertEqual(jev_workers(), 1)
        with self.assertRaises(ValueError):
            with jev_concurrency(0):
                pass

    def test_parallel_batches_give_the_same_answers_within_the_worker_limit(self):
        items = blocks(48)   # listener directives: 6 blocks per request, so 8 requests
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as many:
            sequential, parallel = SlowSdk(), SlowSdk()
            first = assess(Path(one), sequential, items)
            with jev_concurrency(3):
                second = assess(Path(many), parallel, items)
            self.assertEqual(sequential.peak, 1)
            self.assertEqual(parallel.peak, 3)
            self.assertEqual(parallel.requests, sequential.requests)
            self.assertEqual({k: v.leaf_answers for k, v in first.items()}, {k: v.leaf_answers for k, v in second.items()})
            replay = SlowSdk()
            with jev_concurrency(3):
                assess(Path(many), replay, items)
            self.assertEqual(replay.requests, 0)   # every parallel answer was cached

    def test_a_failed_batch_raises_and_finished_batches_stay_cached(self):
        items = blocks(48)
        with tempfile.TemporaryDirectory() as root:
            with jev_concurrency(2):
                with self.assertRaises(RuntimeError):
                    assess(Path(root), SlowSdk(fail_on=3), items)
            resumed = SlowSdk()
            assess(Path(root), resumed, items)
            self.assertLess(resumed.requests, 8)

    def test_ledgered_parallel_requests_never_pass_the_ceiling(self):
        items = blocks(48)
        for journal in (False, True):
            with tempfile.TemporaryDirectory() as root:
                ledger = PilotLedger(Path(root) / 'ledger.json', ceiling_usd=Decimal('1'), ceiling_attempts=5, journal=journal)
                client = LedgeredClient(ledger, lambda model: adapter(SlowSdk()), 'jev-1.13.0', 'v1')
                with jev_concurrency(4):
                    with self.assertRaises(CeilingExceeded):
                        assess(Path(root) / 'cache', None, items, client=client)
                self.assertEqual(ledger.attempt_count(), 5)
                self.assertEqual(client.requests, 5)
                ledger.close()


class JournalLedgerTests(unittest.TestCase):
    def test_journal_replays_after_an_interruption_and_checkpoint_clears_it(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'ledger.json'
            ledger = PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10, journal=True)
            ledger.reserve('leaf/a/0', 'leaf', Decimal('0.1'))
            ledger.resolve('leaf/a/0', actual_usd=Decimal('0.02'), input_tokens=10, output_tokens=0)
            ledger.reserve('leaf/a/1', 'leaf', Decimal('0.1'))
            ledger.close()   # interrupted: no checkpoint
            reopened = PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10, journal=True)
            self.assertEqual(reopened.attempt_count(), 2)
            self.assertEqual(reopened.committed_usd(), Decimal('0.12'))
            self.assertEqual(reopened.entry_count('leaf/a/'), 2)
            reopened.checkpoint()
            self.assertFalse(path.with_name('ledger.json.journal.jsonl').exists())
            reopened.close()
            plain = PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10)
            self.assertEqual(plain.committed_usd(), Decimal('0.12'))

    def test_unsaved_journal_and_second_owner_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'ledger.json'
            ledger = PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10, journal=True)
            ledger.reserve('leaf/a/0', 'leaf', Decimal('0.1'))
            with self.assertRaises(ValueError):
                PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10, journal=True)
            with self.assertRaises(ValueError):
                PilotLedger(path, ceiling_usd=Decimal('1'), ceiling_attempts=10)
            ledger.close()

    def test_threads_cannot_overspend_the_journal_ceiling(self):
        with tempfile.TemporaryDirectory() as root:
            ledger = PilotLedger(Path(root) / 'ledger.json', ceiling_usd=Decimal('1.00'), ceiling_attempts=1000, journal=True)
            accepted = []

            def worker(n):
                for i in range(50):
                    try:
                        ledger.reserve(f'leaf/t{n}/{i}', 'leaf', Decimal('0.01'))
                        accepted.append(1)
                    except CeilingExceeded:
                        pass

            threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(accepted), 100)
            self.assertEqual(ledger.committed_usd(), Decimal('1.00'))
            self.assertEqual(ledger.committed_usd(), PilotLedger._committed(ledger._state))
            ledger.close()


if __name__ == '__main__':
    unittest.main()
