"""Authentication for the operator UI: LiteLLM master key + signed sessions.

Threat model (docs/web-ui-spec.md §4): a single administrative role; the master
key is used only to verify login, compared with ``hmac.compare_digest``, never
logged or stored. Sessions live in ``app.storage.user`` (signed cookie via
NiceGUI ``storage_secret`` — an independent secret, ``UI_SESSION_SECRET``).

Rate limiting: per-IP failed-attempt counter with a temporary lockout after
``_MAX_ATTEMPTS`` consecutive failures.
"""

from __future__ import annotations

import hmac
import time
from dataclasses import dataclass, field

_WINDOW_SEC = 600.0
_MAX_ATTEMPTS = 5
_LOCKOUT_SEC = 300.0

_IDLE_TIMEOUT_SEC = 30 * 60
_ABSOLUTE_TIMEOUT_SEC = 8 * 3600


@dataclass
class _Attempts:
    failures: list[float] = field(default_factory=list)
    locked_until: float = 0.0


class LoginRateLimiter:
    """In-memory per-IP login rate limiter with temporary lockout."""

    def __init__(
        self,
        max_attempts: int = _MAX_ATTEMPTS,
        window_sec: float = _WINDOW_SEC,
        lockout_sec: float = _LOCKOUT_SEC,
    ) -> None:
        self._max = max_attempts
        self._window = window_sec
        self._lockout = lockout_sec
        self._by_ip: dict[str, _Attempts] = {}

    def locked(self, ip: str) -> bool:
        rec = self._by_ip.get(ip)
        return bool(rec and rec.locked_until > time.monotonic())

    def record_failure(self, ip: str) -> None:
        now = time.monotonic()
        rec = self._by_ip.setdefault(ip, _Attempts())
        rec.failures = [t for t in rec.failures if now - t < self._window]
        rec.failures.append(now)
        if len(rec.failures) >= self._max:
            rec.locked_until = now + self._lockout
            rec.failures.clear()

    def record_success(self, ip: str) -> None:
        self._by_ip.pop(ip, None)


def verify_master_key(provided: str, expected: str) -> bool:
    """Constant-time master key comparison; never reveals which part differs."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())


def _ts(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def session_expired(storage: dict[str, object]) -> bool:
    """Idle (30 min) and absolute (8 h) session timeout check."""
    now = time.time()
    created = _ts(storage.get("created"))
    touched = _ts(storage.get("touched"))
    if not created or not touched:
        return True
    if now - created > _ABSOLUTE_TIMEOUT_SEC:
        return True
    return now - touched > _IDLE_TIMEOUT_SEC
