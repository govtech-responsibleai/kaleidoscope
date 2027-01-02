"""Limit password login attempts per (username, client IP) and per client IP.

The limiter keeps its counts in memory. The counts are per process: they
are lost on restart, and each worker process has its own counts. The
backend runs as one process, so this is sufficient for now. If the
backend runs as more than one process, move the counts to a shared store.
"""

import math
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, Optional, Tuple

MAX_FAILURES_PER_USERNAME_IP = 5
MAX_FAILURES_PER_IP = 20
WINDOW_SECONDS = 15 * 60

_PRUNE_THRESHOLD = 10_000

class LoginAttemptLimiter:
    """Count login attempts in a sliding time window.

    The limiter counts attempts per (username, client IP) pair and per
    client IP. It has no limit for a username alone, so failures from one
    client do not block the same username from other clients.

    An attempt is counted when it starts. ``acquire`` checks the limits and
    reserves the attempt in one step, so parallel attempts cannot all pass
    the check. ``release`` returns the attempt after a correct login.

    Args:
        max_per_username_ip: Attempts allowed for one username from one IP.
        max_per_ip: Attempts allowed from one client IP in the window.
        window_seconds: Length of the sliding window in seconds.
        clock: Function that returns the current time in seconds.
    """

    def __init__(
        self,
        max_per_username_ip: int = MAX_FAILURES_PER_USERNAME_IP,
        max_per_ip: int = MAX_FAILURES_PER_IP,
        window_seconds: int = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_per_username_ip = max_per_username_ip
        self._max_per_ip = max_per_ip
        self._window = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._by_username_ip: Dict[Tuple[str, str], Deque[float]] = {}
        self._by_ip: Dict[str, Deque[float]] = {}

    @staticmethod
    def _pair(username: str, client_ip: Optional[str]) -> Tuple[str, str]:
        return (username.strip().lower(), client_ip or "")

    def _expire(self, entries: Deque[float], now: float) -> None:
        while entries and entries[0] <= now - self._window:
            entries.popleft()

    def _retry_after(self, store: Dict[Any, Deque[float]], key: Any, limit: int, now: float) -> int:
        entries = store.get(key)
        if not entries:
            return 0
        self._expire(entries, now)
        if len(entries) < limit:
            return 0
        return max(1, math.ceil(entries[0] + self._window - now))

    def acquire(self, username: str, client_ip: Optional[str]) -> int:
        """Check the limits and, if allowed, count the attempt.

        Args:
            username: Username of the login attempt.
            client_ip: Client IP address, or None if unknown.

        Returns:
            0 if the attempt is allowed and now counted, otherwise the
            seconds to wait. A blocked attempt is not counted.
        """
        now = self._clock()
        pair = self._pair(username, client_ip)
        with self._lock:
            wait = self._retry_after(self._by_username_ip, pair, self._max_per_username_ip, now)
            if client_ip:
                wait = max(wait, self._retry_after(self._by_ip, client_ip, self._max_per_ip, now))
            if wait:
                return wait
            self._by_username_ip.setdefault(pair, deque()).append(now)
            if client_ip:
                self._by_ip.setdefault(client_ip, deque()).append(now)
            self._prune(now)
            return 0

    def release(self, username: str, client_ip: Optional[str]) -> None:
        """Clear the pair's attempts and return one IP attempt after a correct login.

        Args:
            username: Username of the successful login.
            client_ip: Client IP address, or None if unknown.
        """
        with self._lock:
            self._by_username_ip.pop(self._pair(username, client_ip), None)
            ip_entries = self._by_ip.get(client_ip) if client_ip else None
            if ip_entries:
                ip_entries.pop()

    def reset(self) -> None:
        """Remove all recorded attempts."""
        with self._lock:
            self._by_username_ip.clear()
            self._by_ip.clear()

    def _prune(self, now: float) -> None:
        for store in (self._by_username_ip, self._by_ip):
            if len(store) < _PRUNE_THRESHOLD:
                continue
            for key in list(store):
                self._expire(store[key], now)
                if not store[key]:
                    del store[key]


login_limiter = LoginAttemptLimiter()
