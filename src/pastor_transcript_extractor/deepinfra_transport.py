"""The one place new code talks to DeepInfra (OpenAI-compatible chat completions).

Mirrors `jev_transport`: a caller supplies a `ChatPolicy` (model, prices, output cap, reasoning effort, timeout) and its
messages; the transport sends exactly that request and returns the content, reasoning, finish reason and usage.

What lives here, once:
- the endpoint, the API-key check and the HTTP client (no redirects, no proxy from the environment, no hidden
  retries: a caller's bounded retry is its own decision);
- the worst-case cost of a request (its input estimate plus the whole output cap, which a reasoning model can spend
  entirely on thinking), so a ledger can reserve before sending, and the actual cost from reported usage;
- a per-model limit on requests in flight, like Jev's workers (`PTE_DEEPINFRA_WORKERS` or `deepinfra_concurrency`;
  at most the account's 200 per model);
- fatal-error detection: a bad key, a refused permission, an unpaid account or an unknown model would fail every later
  request too, so the first one trips a process-wide stop (`DeepInfraFatalError`) and later requests raise at once.

A response cut off by the output cap (`finish_reason` "length") raises `OutputCapReached` carrying its usage, so the
caller records the cost and treats it as a failure; it is never quietly retried with a larger cap.

`deepinfra_requests.py` and `deepinfra_streaming.py` are the frozen senders of closed experiments (their source is
fingerprinted by frozen packets) and stay as they are; tests fail on any other DeepInfra sender.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
import json
import os
import threading
from typing import Any, Callable, Mapping, Sequence

ENDPOINT = 'https://api.deepinfra.com/v1/openai/chat/completions'
CHARACTERS_PER_TOKEN = 3.6     # conservative estimate for reservations; billing uses reported usage
# DeepInfra requests kept in flight per model, like Jev's PTE_JEV_WORKERS: set per process with PTE_DEEPINFRA_WORKERS
# or `deepinfra_concurrency`; 1 is one at a time. Brian's account allows 200 concurrent requests per model. Paid steps
# reserve each request's worst case first, so the ceiling must cover workers x that worst case.
MAX_DEEPINFRA_WORKERS = 200
_workers = int(os.environ.get('PTE_DEEPINFRA_WORKERS', '1'))


class DeepInfraFatalError(RuntimeError):
    """A failure every further request would repeat (authentication, permission, payment, unknown model)."""


class DeepInfraRequestError(RuntimeError):
    """A failure of this request only (rate limit, server error, malformed response)."""


class OutputCapReached(DeepInfraRequestError):
    def __init__(self, message: str, result: 'ChatResult'):
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class ChatPolicy:
    model: str
    input_usd_per_million: str
    output_usd_per_million: str
    output_cap: int
    reasoning_effort: str            # 'none', 'low', 'medium' or 'high'
    timeout_seconds: float = 300.0
    temperature: float = 0.2
    cached_input_usd_per_million: str | None = None   # the model's cache-read rate; None prices cached input as normal

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> Decimal:
        cached = min(max(cached_tokens or 0, 0), input_tokens) if self.cached_input_usd_per_million else 0
        return ((Decimal(input_tokens - cached) * Decimal(self.input_usd_per_million)
                 + Decimal(cached) * Decimal(self.cached_input_usd_per_million or self.input_usd_per_million)
                 + Decimal(output_tokens) * Decimal(self.output_usd_per_million)) / Decimal(1_000_000))

    def worst_case(self, messages: Sequence[Mapping[str, str]]) -> Decimal:
        characters = sum(len(m.get('content', '')) for m in messages)
        return self.cost(int(characters / CHARACTERS_PER_TOKEN) + 200, self.output_cap)


@dataclass
class ChatResult:
    content: str
    reasoning: str
    finish_reason: str | None
    model: str
    input_tokens: int | None
    output_tokens: int | None
    usd: Decimal | None
    cached_tokens: int = 0      # input tokens the provider served from its prompt cache
    raw: dict = field(repr=False, default_factory=dict)


_lock = threading.Lock()
_tripped: DeepInfraFatalError | None = None
_slots: dict[str, threading.BoundedSemaphore] = {}


def deepinfra_workers() -> int:
    return _workers


@contextmanager
def deepinfra_concurrency(workers: int):
    global _workers
    if not 1 <= workers <= MAX_DEEPINFRA_WORKERS:
        raise ValueError(f'DeepInfra workers must be 1 to {MAX_DEEPINFRA_WORKERS}')
    with _lock:
        previous, _workers = _workers, workers
        _slots.clear()
    try:
        yield
    finally:
        with _lock:
            _workers = previous
            _slots.clear()


def _slot(model: str) -> threading.BoundedSemaphore:
    with _lock:
        if model not in _slots:
            _slots[model] = threading.BoundedSemaphore(_workers)
        return _slots[model]


def raise_if_tripped() -> None:
    if _tripped is not None:
        raise DeepInfraFatalError(f'DeepInfra requests are stopped for this run: {_tripped}')


def trip(error: DeepInfraFatalError) -> DeepInfraFatalError:
    global _tripped
    with _lock:
        if _tripped is None:
            _tripped = error
        return _tripped


def reset() -> None:
    global _tripped
    with _lock:
        _tripped = None


def is_fatal_status(status: int, text: str) -> bool:
    if status in (401, 402, 403):
        return True
    lowered = text.lower()
    return status in (400, 404) and 'model' in lowered and ('not found' in lowered or 'unknown' in lowered
                                                             or 'does not exist' in lowered)


def require_api_key() -> str:
    key = os.environ.get('DEEPINFRA_API_KEY', '').strip()
    if not key:
        raise RuntimeError('Set DEEPINFRA_API_KEY before a paid DeepInfra step')
    return key


def _default_post(body: Mapping[str, Any], *, key: str, timeout: float) -> tuple[int, str]:
    import httpx
    with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False,
                      transport=httpx.HTTPTransport(retries=0)) as client:
        response = client.post(ENDPOINT, headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
                               json=body)
    return response.status_code, response.text


class DeepInfraTransport:
    """`post` is injectable for tests: post(body, key=..., timeout=...) -> (status, text)."""

    def __init__(self, policy: ChatPolicy, *, post: Callable[..., tuple[int, str]] | None = None,
                 key: str | None = None):
        self.policy = policy
        self._post = post or _default_post
        self._key = key if key is not None else (None if post is not None else require_api_key())

    def body(self, messages: Sequence[Mapping[str, str]], response_format: Mapping | None = None) -> dict:
        body = dict(model=self.policy.model, messages=[dict(m) for m in messages], max_tokens=self.policy.output_cap,
                    temperature=self.policy.temperature, reasoning_effort=self.policy.reasoning_effort, stream=False)
        if response_format is not None:
            body['response_format'] = dict(response_format)
        return body

    def chat(self, messages: Sequence[Mapping[str, str]], *, response_format: Mapping | None = None) -> ChatResult:
        raise_if_tripped()
        with _slot(self.policy.model):     # at most `deepinfra_workers()` requests in flight for this model
            raise_if_tripped()
            status, text = self._post(self.body(messages, response_format), key=self._key,
                                      timeout=self.policy.timeout_seconds)
        if status != 200:
            if is_fatal_status(status, text):
                raise trip(DeepInfraFatalError(f'DeepInfra HTTP {status}: {text[:300]}'))
            raise DeepInfraRequestError(f'DeepInfra HTTP {status}: {text[:300]}')
        try:
            raw = json.loads(text)
            choice = raw['choices'][0]
            message = choice.get('message') or {}
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise DeepInfraRequestError(f'Malformed DeepInfra response: {error}') from error
        usage = raw.get('usage') or {}
        tokens_in, tokens_out = usage.get('prompt_tokens'), usage.get('completion_tokens')
        known = type(tokens_in) is int and type(tokens_out) is int
        cached = (usage.get('prompt_tokens_details') or {}).get('cached_tokens')
        cached = cached if type(cached) is int and cached > 0 else 0
        result = ChatResult(content=message.get('content') or '', reasoning=message.get('reasoning_content') or '',
                            finish_reason=choice.get('finish_reason'), model=str(raw.get('model') or self.policy.model),
                            input_tokens=tokens_in if known else None, output_tokens=tokens_out if known else None,
                            usd=self.policy.cost(tokens_in, tokens_out, cached) if known else None, raw=raw,
                            cached_tokens=cached)
        if result.finish_reason == 'length':
            raise OutputCapReached(f'DeepInfra stopped at the {self.policy.output_cap}-token output cap', result)
        return result
