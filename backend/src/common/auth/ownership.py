"""Route helpers that tie IDs from a request to the target or snapshot in the path.

The session filter in ``dependencies.py`` hides rows of other users. These
helpers cover the remaining case: an ID that belongs to the current user but
to a different target or snapshot than the one in the path. Each helper
returns 404, the same as for a missing row.
"""

from typing import Iterable, List

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from src.common.database.models import Answer, QAJob, Question, Snapshot, TargetRubric
from src.common.database.repositories.qa_job_repo import QAJobRepository
from src.common.database.repositories.question_repo import QuestionRepository
from src.common.database.repositories.snapshot_repo import SnapshotRepository
from src.common.database.repositories.target_rubric_repo import TargetRubricRepository


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def require_snapshot_for_target(db: Session, snapshot_id: int, target_id: int) -> Snapshot:
    """Load a snapshot and require that it belongs to a target.

    Args:
        db: Database session.
        snapshot_id: Snapshot ID from the request.
        target_id: Target ID from the path.

    Returns:
        The snapshot.

    Raises:
        HTTPException: 404 if the snapshot is missing or belongs to another target.
    """
    snapshot = SnapshotRepository.get_by_id(db, snapshot_id)
    if snapshot is None or snapshot.target_id != target_id:
        raise _not_found(f"Snapshot {snapshot_id} not found")
    return snapshot


def require_rubric_for_target(db: Session, rubric_id: int, target_id: int) -> TargetRubric:
    """Load a rubric and require that it belongs to a target.

    Args:
        db: Database session.
        rubric_id: Rubric ID from the request.
        target_id: Target ID of the path object.

    Returns:
        The rubric.

    Raises:
        HTTPException: 404 if the rubric is missing or belongs to another target.
    """
    rubric = TargetRubricRepository.get_by_id(db, rubric_id)
    if rubric is None or rubric.target_id != target_id:
        raise _not_found(f"Rubric {rubric_id} not found")
    return rubric


def require_rubric_for_answer(db: Session, rubric_id: int, answer: Answer) -> TargetRubric:
    """Require that a rubric belongs to the same target as an answer.

    Args:
        db: Database session.
        rubric_id: Rubric ID from the request.
        answer: Answer that the request changes.

    Returns:
        The rubric.

    Raises:
        HTTPException: 404 if the rubric is missing or belongs to another target.
    """
    target_id = answer.snapshot.target_id if answer.snapshot else None
    rubric = TargetRubricRepository.get_by_id(db, rubric_id)
    if rubric is None or target_id is None or rubric.target_id != target_id:
        raise _not_found(f"Rubric {rubric_id} not found")
    return rubric


def require_questions_for_target(
    db: Session, question_ids: Iterable[int], target_id: int
) -> List[Question]:
    """Require that every question belongs to a target.

    Args:
        db: Database session.
        question_ids: Question IDs from the request body.
        target_id: Target ID of the path object.

    Returns:
        The questions, in request order.

    Raises:
        HTTPException: 404 if a question is missing or belongs to another target.
    """
    questions = []
    for question_id in question_ids:
        question = QuestionRepository.get_by_id(db, question_id)
        if question is None or question.target_id != target_id:
            raise _not_found(f"Question {question_id} not found")
        questions.append(question)
    return questions


def require_qa_jobs_for_snapshot(
    db: Session, job_ids: Iterable[int], snapshot_id: int
) -> List[QAJob]:
    """Require that every QA job belongs to a snapshot.

    Args:
        db: Database session.
        job_ids: QA job IDs from the request body.
        snapshot_id: Snapshot ID from the path.

    Returns:
        The QA jobs, in request order.

    Raises:
        HTTPException: 404 if a QA job is missing or belongs to another snapshot.
    """
    jobs = []
    for job_id in job_ids:
        job = QAJobRepository.get_by_id(db, job_id)
        if job is None or job.snapshot_id != snapshot_id:
            raise _not_found(f"QA job {job_id} not found")
        jobs.append(job)
    return jobs

