"""
Unit tests for the failed login limiter.
"""

import pytest

from src.common.auth.login_limiter import LoginAttemptLimiter

class FakeClock:
    """Clock that moves only when the test moves it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

@pytest.mark.unit
class TestLoginAttemptLimiter:
    """Tests for LoginAttemptLimiter."""

    def test_blocks_username_and_ip_pair_at_limit_and_reports_wait(self):
        """The username is blocked from one IP at the limit until the oldest attempt leaves the window."""
        clock = FakeClock()
        limiter = LoginAttemptLimiter(max_per_username_ip=2, max_per_ip=100, window_seconds=60, clock=clock)

        assert limiter.acquire("Alice", "1.1.1.1") == 0
        clock.now += 10
        assert limiter.acquire("alice", "1.1.1.1") == 0

        assert limiter.acquire("ALICE ", "1.1.1.1") == 50
        clock.now += 50
        assert limiter.acquire("alice", "1.1.1.1") == 0

    def test_failures_from_one_ip_do_not_block_username_from_other_ip(self):
        """Failures from one IP leave the same username free to log in from another IP."""
        limiter = LoginAttemptLimiter(max_per_username_ip=2, max_per_ip=100, window_seconds=60, clock=FakeClock())

        limiter.acquire("alice", "1.1.1.1")
        limiter.acquire("alice", "1.1.1.1")

        assert limiter.acquire("alice", "1.1.1.1") > 0
        assert limiter.acquire("alice", "2.2.2.2") == 0

    def test_blocks_ip_at_limit_for_any_username(self):
        """The client IP is blocked at its limit for every username."""
        limiter = LoginAttemptLimiter(max_per_username_ip=100, max_per_ip=2, window_seconds=60, clock=FakeClock())

        limiter.acquire("a", "1.1.1.1")
        limiter.acquire("b", "1.1.1.1")

        assert limiter.acquire("c", "1.1.1.1") > 0
        assert limiter.acquire("c", "2.2.2.2") == 0

    def test_counts_attempts_that_are_still_in_flight(self):
        """Each allowed attempt counts at once, before its password check ends."""
        limiter = LoginAttemptLimiter(max_per_username_ip=2, max_per_ip=100, window_seconds=60, clock=FakeClock())

        assert limiter.acquire("alice", "1.1.1.1") == 0
        assert limiter.acquire("alice", "1.1.1.1") == 0
        assert limiter.acquire("alice", "1.1.1.1") > 0

    def test_release_clears_pair_failures_and_returns_ip_attempt(self):
        """A correct login clears the pair's failures and does not count toward the IP limit."""
        limiter = LoginAttemptLimiter(max_per_username_ip=2, max_per_ip=2, window_seconds=60, clock=FakeClock())

        limiter.acquire("alice", "1.1.1.1")
        limiter.acquire("alice", "1.1.1.1")
        limiter.release("alice", "1.1.1.1")

        assert limiter.acquire("alice", "1.1.1.1") == 0
        assert limiter.acquire("bob", "1.1.1.1") > 0
