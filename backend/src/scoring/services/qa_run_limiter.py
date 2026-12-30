"""
Limit the number of QA runs that execute at the same time.

Each started QA run takes one slot. A slot is released when the run ends.
The limiter keeps state in process memory, so each backend process has its
own count.
"""

import threading
from collections import defaultdict
from typing import Dict, Optional

from src.common.limits import MAX_CONCURRENT_QA_RUNS, MAX_CONCURRENT_QA_RUNS_PER_USER


class QARunLimiter:
    """Thread-safe counter of active QA runs, per user and in total."""

    def __init__(self, max_total: int, max_per_user: int) -> None:
        """
        Args:
            max_total: Maximum active runs across all users
            max_per_user: Maximum active runs for one user
        """
        self.max_total = max_total
        self.max_per_user = max_per_user
        self._lock = threading.Lock()
        self._total = 0
        self._per_user: Dict[Optional[int], int] = defaultdict(int)

    def try_acquire(self, user_id: Optional[int]) -> Optional[str]:
        """
        Take a slot for a new run.

        Args:
            user_id: ID of the user who starts the run

        Returns:
            None if a slot was taken, else a message that says which limit is full
        """
        with self._lock:
            if self._per_user[user_id] >= self.max_per_user:
                return (
                    f"You already have {self.max_per_user} QA runs in progress. "
                    "Wait for one to finish, then try again."
                )
            if self._total >= self.max_total:
                return "The server is busy with other QA runs. Try again in a few minutes."
            self._per_user[user_id] += 1
            self._total += 1
            return None

    def release(self, user_id: Optional[int]) -> None:
        """
        Release a slot when a run ends.

        Args:
            user_id: ID of the user who started the run
        """
        with self._lock:
            if self._per_user[user_id] > 0:
                self._per_user[user_id] -= 1
                self._total -= 1
            if self._per_user[user_id] == 0:
                del self._per_user[user_id]


qa_run_limiter = QARunLimiter(
    max_total=MAX_CONCURRENT_QA_RUNS,
    max_per_user=MAX_CONCURRENT_QA_RUNS_PER_USER,
)
