"""The one place this application talks to Jev (the TypeSafe SDK).

Every Jev request goes through a `JevTransport`, which has the SDK client's own `system_one(state, questions, *,
model, timeout)` signature and passes the arguments through unchanged. Callers keep their questions, state, caches and
cache keys, so moving a caller here changes no request payload and no saved answer.

What lives here, once:
- importing the SDK and its question types (`question_types()`);
- building the client, with the caller's timeout and, only where a caller already set one, its retry policy;
- fatal-error detection. An unknown model, a bad API key or a refused permission will fail every later request too,
  so the first one trips a process-wide stop (`JevFatalError`): later requests raise at once without reaching the
  network, and callers must not record or cache such an error as an answer or as a per-item failure.

Nothing else in the package may import `typesafe_sdk` (tests enforce it).
"""
from __future__ import annotations

import os
import threading
from types import SimpleNamespace
from typing import Any, Mapping

_INSTALL_HINT = "Install the optional dependency: pip install -e '.[typesafe]'"


class JevFatalError(RuntimeError):
    """A Jev failure that every further request would repeat (unknown model, authentication, permission)."""


_lock = threading.Lock()
_tripped: JevFatalError | None = None


def _sdk():
    try:
        import typesafe_sdk  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(_INSTALL_HINT) from exc
    return typesafe_sdk


def require_api_key(message: str) -> None:
    """Fail before building a client when no key is set (callers keep their own wording)."""
    if not os.environ.get("TYPESAFE_API_KEY"):
        raise RuntimeError(message)


def question_types() -> SimpleNamespace:
    """The SDK's question builders: Choice, Noul, Score."""
    sdk = _sdk()
    return SimpleNamespace(Choice=sdk.Choice, Noul=sdk.Noul, Score=sdk.Score)


def is_fatal(error: BaseException) -> bool:
    if isinstance(error, JevFatalError):
        return True
    name = type(error).__name__
    if name in {"TypeSafeAuthenticationError", "TypeSafePermissionDeniedError"}:
        return True
    return name == "TypeSafeBadRequestError" and "unknown model" in str(error).lower()


def tripped() -> JevFatalError | None:
    return _tripped


def raise_if_tripped() -> None:
    """Call before reserving budget for a request: a tripped stop means the request cannot succeed."""
    if _tripped is not None:
        raise JevFatalError(f"Jev requests are stopped for this run: {_tripped}")


def trip(error: BaseException) -> JevFatalError:
    global _tripped
    with _lock:
        if _tripped is None:
            _tripped = error if isinstance(error, JevFatalError) else JevFatalError(
                f"{type(error).__name__}: {error}")
        return _tripped


def reraise_if_fatal(error: BaseException) -> None:
    """For handlers that record failures and continue: a fatal error must stop the run instead."""
    if is_fatal(error):
        raise trip(error) from error


def reset() -> None:
    """Clear a tripped stop (tests, or a long-lived process after the cause is fixed)."""
    global _tripped
    with _lock:
        _tripped = None


class JevTransport:
    """The SDK client behind one interface. `client` is injectable for tests; otherwise it is built here."""

    def __init__(self, *, model: str, timeout: float, max_retries: int | None = None, client: Any = None):
        self.model, self.timeout = model, timeout
        if client is None:
            sdk = _sdk()
            options: dict[str, Any] = dict(model=model, timeout=timeout)
            if max_retries is not None:
                options["retry"] = sdk.RetryPolicy(max_retries=max_retries)
            client = sdk.TypeSafeClient(**options)
        self._client = client

    def system_one(self, state: Mapping[str, Any], questions: Mapping[str, Any], **options: Any) -> Any:
        """Exactly the SDK call: the caller's state, questions and keyword options (model, timeout) pass through."""
        raise_if_tripped()
        try:
            return self._client.system_one(state, questions, **options)
        except Exception as error:
            if is_fatal(error):
                raise trip(error) from error
            raise
