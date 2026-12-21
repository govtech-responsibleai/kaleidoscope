"""
Integration tests for the QA run start endpoint limits.
"""

import time
from unittest.mock import AsyncMock, patch

import pytest

from src.common.database.models import QAJob
from src.common.limits import MAX_QA_QUESTION_IDS
from src.scoring.api.routes import qa_jobs
from src.scoring.services.qa_run_limiter import QARunLimiter

pytestmark = [pytest.mark.integration]


class TestQAJobStartLimits:
    """Integration tests for concurrent QA run limits on the start route."""

    def _start(self, test_client, snapshot_id, question_ids):
        return test_client.post(
            f"/api/v1/snapshots/{snapshot_id}/qa-jobs/start",
            json={"snapshot_id": snapshot_id, "question_ids": question_ids},
        )

    def test_start_returns_429_when_user_run_limit_is_full(
        self, test_client, test_db, sample_snapshot, sample_question
    ):
        limiter = QARunLimiter(max_total=10, max_per_user=1)
        assert limiter.try_acquire(None) is None

        with patch.object(qa_jobs, "qa_run_limiter", limiter):
            response = self._start(test_client, sample_snapshot.id, [sample_question.id])

        assert response.status_code == 429
        assert test_db.query(QAJob).count() == 0

    def test_start_returns_429_when_global_run_limit_is_full(
        self, test_client, sample_snapshot, sample_question
    ):
        limiter = QARunLimiter(max_total=1, max_per_user=5)
        assert limiter.try_acquire(12345) is None

        with patch.object(qa_jobs, "qa_run_limiter", limiter):
            response = self._start(test_client, sample_snapshot.id, [sample_question.id])

        assert response.status_code == 429

    def test_start_runs_in_background_and_releases_slot(
        self, test_client, sample_snapshot, sample_question
    ):
        limiter = QARunLimiter(max_total=1, max_per_user=1)
        run_mock = AsyncMock(return_value=None)

        with patch.object(qa_jobs, "qa_run_limiter", limiter), patch.object(qa_jobs, "run_qajobs_phased", run_mock):
            response = self._start(test_client, sample_snapshot.id, [sample_question.id])

            assert response.status_code == 200
            deadline = time.monotonic() + 5
            while limiter.try_acquire(None) is not None and time.monotonic() < deadline:
                time.sleep(0.05)

        run_mock.assert_awaited_once()

    def test_start_rejects_too_many_question_ids(self, test_client, sample_snapshot):
        response = self._start(test_client, sample_snapshot.id, list(range(MAX_QA_QUESTION_IDS + 1)))

        assert response.status_code == 422


class TestQARunLimiter:
    """Unit checks for the run limiter counts."""

    def test_release_frees_slot_for_same_user(self):
        limiter = QARunLimiter(max_total=2, max_per_user=1)
        assert limiter.try_acquire(1) is None
        assert limiter.try_acquire(1) is not None
        limiter.release(1)
        assert limiter.try_acquire(1) is None

    def test_per_user_limit_does_not_block_other_users(self):
        limiter = QARunLimiter(max_total=2, max_per_user=1)
        assert limiter.try_acquire(1) is None
        assert limiter.try_acquire(2) is None
        assert limiter.try_acquire(3) is not None
