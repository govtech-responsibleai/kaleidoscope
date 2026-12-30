"""Limit failed password logins per username and per client IP.

The limiter keeps its counts in memory. The counts are per process: they
are lost on restart, and each worker process has its own counts. The
backend runs as one process, so this is sufficient for now. If the
backend runs as more than one process, move the counts to a shared store.
"""

import math
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional

MAX_FAILURES_PER_USERNAME = 5
MAX_FAILURES_PER_IP = 20
WINDOW_SECONDS = 15 * 60

# When the number of tracked keys reaches this value, remove the keys
# that have no failures left in the window.
_PRUNE_THRESHOLD = 10_000


class LoginAttemptLimiter:
    """Count failed logins in a sliding time window.

    Args:
        max_per_username: Failures allowed for one username in the window.
        max_per_ip: Failures allowed from one client IP in the window.
        window_seconds: Length of the sliding window in seconds.
        clock: Function that returns the current time in seconds.
    """

    def __init__(
        self,
        max_per_username: int = MAX_FAILURES_PER_USERNAME,
        max_per_ip: int = MAX_FAILURES_PER_IP,
        window_seconds: int = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_per_username = max_per_username
        self._max_per_ip = max_per_ip
        self._window = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._by_username: Dict[str, Deque[float]] = {}
        self._by_ip: Dict[str, Deque[float]] = {}

    @staticmethod
    def _normalize(username: str) -> str:
        return username.strip().lower()

    def _expire(self, entries: Deque[float], now: float) -> None:
        while entries and entries[0] <= now - self._window:
            entries.popleft()

    def _retry_after(self, store: Dict[str, Deque[float]], key: str, limit: int, now: float) -> int:
        entries = store.get(key)
        if not entries:
            return 0
        self._expire(entries, now)
        if len(entries) < limit:
            return 0
        return max(1, math.ceil(entries[0] + self._window - now))

    def retry_after(self, username: str, client_ip: Optional[str]) -> int:
        """Return the seconds to wait before a new attempt is allowed.

        Args:
            username: Username of the login attempt.
            client_ip: Client IP address, or None if unknown.

        Returns:
            0 if the attempt is allowed, otherwise the seconds to wait.
        """
        now = self._clock()
        with self._lock:
            wait = self._retry_after(
                self._by_username, self._normalize(username), self._max_per_username, now
            )
            if client_ip:
                wait = max(wait, self._retry_after(self._by_ip, client_ip, self._max_per_ip, now))
            return wait

    def record_failure(self, username: str, client_ip: Optional[str]) -> None:
        """Record one failed login attempt.

        Args:
            username: Username of the failed attempt.
            client_ip: Client IP address, or None if unknown.
        """
        now = self._clock()
        with self._lock:
            self._by_username.setdefault(self._normalize(username), deque()).append(now)
            if client_ip:
                self._by_ip.setdefault(client_ip, deque()).append(now)
            self._prune(now)

    def record_success(self, username: str) -> None:
        """Clear the failures of a username after a correct login.

        Args:
            username: Username of the successful login.
        """
        with self._lock:
            self._by_username.pop(self._normalize(username), None)

    def reset(self) -> None:
        """Remove all recorded failures."""
        with self._lock:
            self._by_username.clear()
            self._by_ip.clear()

    def _prune(self, now: float) -> None:
        for store in (self._by_username, self._by_ip):
            if len(store) < _PRUNE_THRESHOLD:
                continue
            for key in list(store):
                self._expire(store[key], now)
                if not store[key]:
                    del store[key]


login_limiter = LoginAttemptLimiter()
