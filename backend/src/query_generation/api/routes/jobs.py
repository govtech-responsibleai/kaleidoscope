"""
API routes for Job management and generation endpoints.
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from src.common.database.connection import get_db
from src.common.config import get_settings
from src.common.limits import MAX_GENERATION_PERSONA_LANGUAGE_PAIRS
from src.common.database.repositories import (
    JobRepository,
    TargetRepository,
    PersonaRepository,
    QuestionRepository
)
from src.common.llm.provider_service import require_default_generation_model, require_valid_model_for_user
from src.common.models import (
    JobCreate,
    JobResponse,
    PersonaResponse,
    QuestionResponse
)
from src.common.database.models import JobTypeEnum
from src.query_generation.services import generate_personas_for_job, generate_questions_for_job

router = APIRouter()
logger = logging.getLogger(__name__)


def _resolve_job_model(db: Session, target, model_used: Optional[str]) -> str:
    settings = get_settings()
    resolved = model_used or settings.default_llm_model
    if target.user_id is not None:
        try:
            resolved = model_used or require_default_generation_model(db, int(target.user_id))
            require_valid_model_for_user(db, int(target.user_id), resolved)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return resolved


def run_persona_generation_background(
    job_id: int,
    sample_personas: Optional[List[str]] = None
):
    """
    Background task for running persona generation asynchronously.

    Args:
        job_id: Job ID for the generation task
        sample_personas: Optional list of example persona descriptions
    """
    from src.common.database.connection import SessionLocal
    db = SessionLocal()

    try:
        generate_personas_for_job(
            db,
            job_id,
            sample_personas=sample_personas
        )
        logger.info(f"Background task completed persona generation for job {job_id}")
    except Exception as e:
        logger.error(f"Background persona generation failed for job {job_id}: {e}", exc_info=True)
    finally:
        db.close()


def run_question_generation_background(
    job_id: int,
    persona_ids: Optional[List[int]] = None,
    sample_questions: Optional[List[str]] = None,
    input_style: Optional[str] = None,
    languages: Optional[List[str]] = None
):
    """
    Background task for running question generation asynchronously.

    Args:
        job_id: Job ID for the generation task
        persona_ids: Optional list of persona IDs to generate for
        sample_questions: Optional list of example questions
        input_style: Optional input_style level (casual, regular, formal)
        languages: Optional list of languages to split the question set across
    """
    # Create a new database session for the background task
    from src.common.database.connection import SessionLocal
    db = SessionLocal()

    try:
        generate_questions_for_job(
            db,
            job_id,
            persona_ids=persona_ids,
            sample_questions=sample_questions,
            input_style=input_style,
            languages=languages
        )
        logger.info(f"Background task completed question generation for job {job_id}")
    except Exception as e:
        logger.error(f"Background question generation failed for job {job_id}: {e}", exc_info=True)
        # Error handling is done inside generate_questions_for_job (updates job status to failed)
    finally:
        db.close()


@router.post(
    "/jobs/personas",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED
)
def create_persona_generation_job(
    job_request: JobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Create a persona generation job for a target.

    Runs generation asynchronously in the background. Returns immediately with status="running".
    Use GET /jobs/{id} to check completion status.

    Args:
        job_request: Generation job configuration (includes target_id)
        background_tasks: FastAPI background tasks
        db: Database session

    Returns:
        Created job with status="running"

    Raises:
        HTTPException: If target not found
    """
    # Verify target exists
    target = TargetRepository.get_by_id(db, job_request.target_id)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target {job_request.target_id} not found"
        )

    # Create job
    settings = get_settings()
    resolved_model = _resolve_job_model(db, target, job_request.model_used)
    job_data = {
        "target_id": job_request.target_id,
        "type": JobTypeEnum.persona_generation,
        "count_requested": job_request.count_requested or settings.default_persona_count,
        "model_used": resolved_model,
        "status": "running"
    }
    job = JobRepository.create(db, job_data)

    # Run persona generation asynchronously in background
    background_tasks.add_task(
        run_persona_generation_background,
        job.id,
        job_request.sample_personas
    )

    logger.info(f"Created persona generation job {job.id}, running in background")

    # Return immediately with status="running"
    return job


@router.post(
    "/jobs/questions",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED
)
def create_question_generation_job_for_target(
    job_request: JobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Create a question generation job for personas in a target.

    Runs generation asynchronously in the background. Returns immediately with status="running".
    Use GET /jobs/{id} to check completion status.

    If persona_ids is provided in the body, generates questions for those specific personas.
    If persona_ids is not provided, generates questions for all approved personas.

    Args:
        job_request: Generation job configuration (includes target_id, can include persona_ids)
        background_tasks: FastAPI background tasks
        db: Database session

    Returns:
        Created job with status="running"

    Raises:
        HTTPException: If target not found, no personas available, or invalid persona_ids
    """
    # Verify target exists
    target = TargetRepository.get_by_id(db, job_request.target_id)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target {job_request.target_id} not found"
        )

    settings = get_settings()
    resolved_count_requested = job_request.count_requested or settings.default_question_count
    resolved_model = _resolve_job_model(db, target, job_request.model_used)

    # Normalize requested languages: strip blanks, dedupe (preserve order).
    # Empty/omitted -> None, which the generator treats as English-only.
    resolved_languages: Optional[List[str]] = None
    if job_request.languages:
        resolved_languages = list(
            dict.fromkeys(lang.strip() for lang in job_request.languages if lang and lang.strip())
        ) or None
    num_languages = len(resolved_languages) if resolved_languages else 1

    selected_persona_ids: Optional[List[int]] = None

    # Validate persona IDs if provided
    if job_request.persona_ids:
        selected_persona_ids = list(dict.fromkeys(job_request.persona_ids))
        for persona_id in selected_persona_ids:
            persona = PersonaRepository.get_by_id(db, persona_id)
            if not persona:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Persona {persona_id} not found"
                )
            if persona.target_id != job_request.target_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Persona {persona_id} does not belong to target {job_request.target_id}"
                )
        selected_persona_count = len(selected_persona_ids)
    else:
        # Check if there are approved personas when no specific IDs provided
        approved_personas = PersonaRepository.get_approved_by_target(db, job_request.target_id)
        if not approved_personas:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Target {job_request.target_id} has no approved personas"
            )
        selected_persona_count = len(approved_personas)

    # Each language gets an even slice of the total, and each slice needs at least
    # one question per persona, so the total must cover personas x languages.
    min_required = selected_persona_count * num_languages
    if min_required > MAX_GENERATION_PERSONA_LANGUAGE_PAIRS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Question generation supports at most {MAX_GENERATION_PERSONA_LANGUAGE_PAIRS} "
                f"personas x languages per job: requested {selected_persona_count} personas "
                f"x {num_languages} languages"
            ),
        )
    if resolved_count_requested < min_required:
        if num_languages > 1:
            detail = (
                f"Question generation requires at least one question per persona per language: "
                f"requested {resolved_count_requested} for {selected_persona_count} personas "
                f"x {num_languages} languages (need at least {min_required})"
            )
        else:
            detail = (
                f"Question generation requires at least one question per persona: "
                f"requested {resolved_count_requested} for {selected_persona_count} personas"
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail
        )

    # Create job
    job_data = {
        "target_id": job_request.target_id,
        "type": JobTypeEnum.question_generation,
        "persona_id": None,  # Multiple personas
        "count_requested": resolved_count_requested,
        "model_used": resolved_model,
        "status": "running"
    }
    job = JobRepository.create(db, job_data)

    # Run question generation asynchronously in background
    background_tasks.add_task(
        run_question_generation_background,
        job.id,
        selected_persona_ids,
        job_request.sample_questions,
        job_request.input_style,
        resolved_languages
    )

    logger.info(f"Created question generation job {job.id}, running in background")

    # Return immediately with status="running"
    return job


@router.get("/jobs", response_model=List[JobResponse])
def list_jobs(
    target_id: Optional[int] = None,
    job_type: Optional[JobTypeEnum] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    """
    List all jobs, optionally filtered by target_id and/or job_type.

    Args:
        target_id: Optional target ID to filter by
        job_type: Optional filter by job type
        skip: Pagination offset
        limit: Pagination limit
        db: Database session

    Returns:
        List of jobs
    """
    # Verify target exists if target_id is provided
    if target_id is not None:
        target = TargetRepository.get_by_id(db, target_id)
        if not target:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target {target_id} not found"
            )

    jobs = JobRepository.get_all(db, target_id, job_type, skip, limit)
    return jobs


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    db: Session = Depends(get_db)
):
    """
    Get a specific job by ID.

    Args:
        job_id: Job ID
        db: Database session

    Returns:
        Job details
    """
    job = JobRepository.get_by_id(db, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found"
        )
    return job


@router.get("/jobs/{job_id}/personas", response_model=List[PersonaResponse])
def get_personas_from_job(
    job_id: int,
    db: Session = Depends(get_db)
):
    """
    Get all personas generated by a specific job.

    Args:
        job_id: Job ID
        db: Database session

    Returns:
        List of personas from this job
    """
    job = JobRepository.get_by_id(db, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found"
        )

    if job.type != JobTypeEnum.persona_generation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a persona generation job"
        )

    personas = PersonaRepository.get_by_job(db, job_id)
    return personas


@router.get("/jobs/{job_id}/questions", response_model=List[QuestionResponse])
def get_questions_from_job(
    job_id: int,
    db: Session = Depends(get_db)
):
    """
    Get all questions generated by a specific job.

    Args:
        job_id: Job ID
        db: Database session

    Returns:
        List of questions from this job
    """
    job = JobRepository.get_by_id(db, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found"
        )

    if job.type != JobTypeEnum.question_generation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a question generation job"
        )

    questions = QuestionRepository.get_by_job(db, job_id)
    return questions
