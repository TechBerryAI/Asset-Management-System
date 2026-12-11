"""Attempt limits for sign-in and password reset.

Counters live in this process. The API runs as a single uvicorn process, so that
is enough to stop password guessing; a restart clears them.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


class AttemptLimiter:
    """Allow at most max_attempts per key within a sliding window of window_seconds."""

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        while hits and now - hits[0] >= self.window_seconds:
            hits.popleft()
        if not hits:
            del self._hits[key]
        return hits

    def retry_after(self, key: str) -> int:
        """Seconds until key may try again; 0 when it may try now."""
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            if len(hits) < self.max_attempts:
                return 0
            return max(1, math.ceil(self.window_seconds - (now - hits[0])))

    def hit(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(key, now)
            self._hits.setdefault(key, deque()).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


# Failed sign-ins.
# 5 per account from one computer: guessing stops quickly, and it does not lock the
# same account out from a different computer.
LOGIN_FAILURES_PER_ACCOUNT_AND_CLIENT = AttemptLimiter(max_attempts=5, window_seconds=15 * 60)
# Kept for callers that want a per-address count. Login does not enforce it: a global
# email lock lets someone shut a colleague out from every computer.
LOGIN_FAILURES_PER_EMAIL = AttemptLimiter(max_attempts=30, window_seconds=15 * 60)
# 20 per computer across all accounts, so one machine cannot sweep many accounts.
LOGIN_FAILURES_PER_CLIENT = AttemptLimiter(max_attempts=20, window_seconds=15 * 60)
# Forgot-password requests (email check, code sending, code checking) per client.
PASSWORD_RESET_PER_CLIENT = AttemptLimiter(max_attempts=20, window_seconds=15 * 60)

# Windows Agent enrolment and telemetry.
AGENT_ENROLL_PER_CLIENT = AttemptLimiter(max_attempts=20, window_seconds=15 * 60)
AGENT_ENROLL_PER_CODE = AttemptLimiter(max_attempts=10, window_seconds=15 * 60)
AGENT_HEARTBEAT_PER_DEVICE = AttemptLimiter(max_attempts=120, window_seconds=60 * 60)
AGENT_LOCATION_PER_DEVICE = AttemptLimiter(max_attempts=120, window_seconds=60 * 60)

ALL_LIMITERS = (
    LOGIN_FAILURES_PER_ACCOUNT_AND_CLIENT,
    LOGIN_FAILURES_PER_EMAIL,
    LOGIN_FAILURES_PER_CLIENT,
    PASSWORD_RESET_PER_CLIENT,
    AGENT_ENROLL_PER_CLIENT,
    AGENT_ENROLL_PER_CODE,
    AGENT_HEARTBEAT_PER_DEVICE,
    AGENT_LOCATION_PER_DEVICE,
)


def client_key(request: Request) -> str:
    """The caller's address.

    Behind a proxy on this machine (the Vite dev proxy), the proxy appends the real
    address to X-Forwarded-For, so only the last entry is trustworthy: anything before
    it was sent by the caller and can be made up.
    """
    host = request.client.host if request.client else "unknown"
    if host in _LOOPBACK:
        forwarded = request.headers.get("x-forwarded-for", "")
        last = forwarded.split(",")[-1].strip()
        if last:
            return last
    return host


def email_key(email: str) -> str:
    return (email or "").strip().casefold()


def enforce(limiter: AttemptLimiter, key: str, message: str) -> None:
    wait = limiter.retry_after(key)
    if wait:
        minutes = max(1, math.ceil(wait / 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"{message} Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(wait)},
        )
