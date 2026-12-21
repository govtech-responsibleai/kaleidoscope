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

    def test_blocks_username_at_limit_and_reports_wait(self):
        """The username is blocked at the limit until the oldest failure leaves the window."""
        clock = FakeClock()
        limiter = LoginAttemptLimiter(max_per_username=2, max_per_ip=100, window_seconds=60, clock=clock)

        limiter.record_failure("Alice", "1.1.1.1")
        clock.now += 10
        limiter.record_failure("alice", "1.1.1.1")

        assert limiter.retry_after("ALICE ", "2.2.2.2") == 50
        clock.now += 50
        assert limiter.retry_after("alice", "2.2.2.2") == 0

    def test_blocks_ip_at_limit_for_any_username(self):
        """The client IP is blocked at its limit for every username."""
        limiter = LoginAttemptLimiter(max_per_username=100, max_per_ip=2, window_seconds=60, clock=FakeClock())

        limiter.record_failure("a", "1.1.1.1")
        limiter.record_failure("b", "1.1.1.1")

        assert limiter.retry_after("c", "1.1.1.1") > 0
        assert limiter.retry_after("c", "2.2.2.2") == 0

    def test_success_clears_username_failures(self):
        """A correct login clears the failures of that username."""
        limiter = LoginAttemptLimiter(max_per_username=1, max_per_ip=100, window_seconds=60, clock=FakeClock())

        limiter.record_failure("alice", "1.1.1.1")
        limiter.record_success("alice")

        assert limiter.retry_after("alice", "1.1.1.1") == 0
