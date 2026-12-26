"""Security helpers: rate limits, admin auth, headers, client IP."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import deque

from starlette.requests import Request

API_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class RateLimiter:
    """Sliding-window limiter kept in memory.

    On serverless hosting each running copy keeps its own counts, so this is a
    first line of defence. Turn on your host's firewall rate limiting as well.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: float, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            if len(self._hits) > 10_000:
                self._prune(now, window_seconds)
            return True

    def count(self, key: str, window_seconds: float, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0
            return sum(1 for t in hits if t > now - window_seconds)

    def add(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._hits.setdefault(key, deque()).append(now)

    def _prune(self, now: float, window_seconds: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or v[-1] <= now - window_seconds]
        for k in stale:
            del self._hits[k]


def client_ip(request: Request, trust_proxy: bool) -> str:
    """Client address. Proxy headers are only trusted when TRUST_PROXY=1 (set it on Vercel)."""
    if trust_proxy:
        real = request.headers.get("x-real-ip", "").strip()
        if real:
            return real[:64]
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def token_matches(supplied: str, expected: str) -> bool:
    """Constant-time comparison of hashed tokens."""
    if not supplied or not expected:
        return False
    a = hashlib.sha256(supplied.encode("utf-8")).digest()
    b = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()
