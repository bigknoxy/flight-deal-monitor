"""Per-IP rate limiting for authentication endpoints.

Issue #24: ``/auth/login`` and ``/auth/register`` had no throttle, so an
attacker could brute-force passwords or spam registration without limit.

This module is a small, thread-safe, in-memory sliding-window counter keyed by
``(scope, client_ip)``. It is deliberately dependency-free so it can be unit
tested and reset between tests.

Deployment note: the counters are per process. The app runs a single uvicorn
worker, so the configured limits are exact. If this is ever scaled to multiple
workers, move the store behind a shared backend (e.g. Redis) in this module's
place -- the call sites do not need to change.
"""

import threading
import time
from collections import defaultdict

# Bounded memory: if an attacker rotates source IPs faster than windows expire,
# evict the oldest key rather than growing without bound.
_MAX_KEYS = 10_000

_lock = threading.Lock()
# (scope, ip) -> monotonic timestamps of attempts inside the current window.
_attempts: dict[tuple[str, str], list[float]] = defaultdict(list)


def client_ip(request: object) -> str:
    """Return the immediate peer IP for a request.

    Uses the socket peer (``request.client.host``), not ``X-Forwarded-For``:
    the latter is client-supplied and spoofable unless a trusted proxy strips
    and overwrites it, and trusting it here would make the limiter bypassable.
    """
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client is not None else None
    return host or "unknown"


def _prune(key: tuple[str, str], window: float, now: float) -> None:
    hits = _attempts.get(key)
    if not hits:
        return
    cutoff = now - window
    remaining = [t for t in hits if t >= cutoff]
    if remaining:
        _attempts[key] = remaining
    else:
        _attempts.pop(key, None)


def _evict_if_needed() -> None:
    while len(_attempts) > _MAX_KEYS:
        # dict preserves insertion order; drop the oldest key.
        _attempts.pop(next(iter(_attempts)), None)


def check_rate_limit(scope: str, ip: str, limit: int, window: float) -> tuple[bool, int]:
    """Check whether ``ip`` has exhausted ``limit`` attempts in ``window``.

    Does not record an attempt. Returns ``(allowed, retry_after_seconds)``.
    """
    key = (scope, ip)
    now = time.monotonic()
    with _lock:
        _prune(key, window, now)
        hits = _attempts.get(key, [])
        if len(hits) >= limit:
            retry_after = int(window - (now - hits[0])) + 1
            return False, max(retry_after, 1)
        return True, 0


def record_attempt(scope: str, ip: str, window: float) -> None:
    """Record one attempt for ``(scope, ip)`` inside ``window`` seconds."""
    key = (scope, ip)
    now = time.monotonic()
    with _lock:
        _prune(key, window, now)
        _attempts[key].append(now)
        _evict_if_needed()


def reset(scope: str, ip: str) -> None:
    """Clear all recorded attempts for ``(scope, ip)`` (e.g. after login)."""
    with _lock:
        _attempts.pop((scope, ip), None)


def reset_all() -> None:
    """Clear every counter (test teardown / operational restart helper)."""
    with _lock:
        _attempts.clear()
