"""Optional API key authentication & lightweight per-IP rate limiting for Sayanox Server."""

from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional


def resolve_api_key(config_value: Optional[str] = None) -> str:
    return (config_value or os.getenv("SAYANOX_API_KEY") or "").strip()


def verify_api_key(expected: str, auth_header: str = "", x_api_key: str = "") -> bool:
    """Return True if auth is disabled (empty expected) or token matches in constant time."""
    if not expected:
        return True
    candidate = x_api_key.strip()
    if not candidate and auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
    if not candidate:
        return False
    return hmac.compare_digest(expected, candidate)


class RateLimiter:
    """Simple sliding-window per-client IP rate limiter (0 = disabled)."""

    def __init__(self, requests_per_minute: int = 0):
        self.limit = max(0, int(requests_per_minute))
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, client_key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        bucket = self._hits[client_key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            return False
        bucket.append(now)
        return True
