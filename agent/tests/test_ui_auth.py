"""UI auth: master key comparison, rate limiter, session timeouts."""

from __future__ import annotations

import time

from agent.ui.auth import LoginRateLimiter, session_expired, verify_master_key


def test_verify_master_key() -> None:
    assert verify_master_key("sk-secret", "sk-secret")
    assert not verify_master_key("sk-other", "sk-secret")
    assert not verify_master_key("", "sk-secret")
    assert not verify_master_key("sk-secret", "")


def test_rate_limiter_lockout() -> None:
    rl = LoginRateLimiter(max_attempts=3, window_sec=60, lockout_sec=60)
    assert not rl.locked("1.2.3.4")
    rl.record_failure("1.2.3.4")
    rl.record_failure("1.2.3.4")
    assert not rl.locked("1.2.3.4")
    rl.record_failure("1.2.3.4")
    assert rl.locked("1.2.3.4")
    # other IPs are unaffected
    assert not rl.locked("5.6.7.8")


def test_rate_limiter_success_resets() -> None:
    rl = LoginRateLimiter(max_attempts=2, window_sec=60, lockout_sec=60)
    rl.record_failure("ip")
    rl.record_failure("ip")
    assert rl.locked("ip")
    rl.record_success("ip")
    assert not rl.locked("ip")


def test_session_expired() -> None:
    now = time.time()
    assert session_expired({})
    assert session_expired({"created": now, "touched": now - 31 * 60})  # idle
    assert session_expired({"created": now - 9 * 3600, "touched": now})  # absolute
    assert not session_expired({"created": now, "touched": now})
