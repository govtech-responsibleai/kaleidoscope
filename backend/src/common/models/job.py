"""
Pydantic models for Job API requests and responses.
"""

from datetime import datetime
from typing import Annotated, Optional, List
from pydantic import BaseModel, Field
from enum import Enum

from src.common.limits import (
    MAX_GENERATION_COUNT,
    MAX_GENERATION_LANGUAGES,
    MAX_GENERATION_SAMPLE_CHARS,
    MAX_GENERATION_SAMPLES,
    MAX_INPUT_STYLE_CHARS,
    MAX_LANGUAGE_NAME_CHARS,
    MAX_MODEL_NAME_CHARS,
)

LanguageName = Annotated[str, Field(max_length=MAX_LANGUAGE_NAME_CHARS)]
SampleText = Annotated[str, Field(max_length=MAX_GENERATION_SAMPLE_CHARS)]


class JobType(str, Enum):
    """Type of generation job."""
    persona_generation = "persona_generation"
    question_generation = "question_generation"


class JobStatus(str, Enum):
    """Status of a generation job."""
    running = "running"
    completed = "completed"
    failed = "failed"


class JobCreate(BaseModel):
    """Request model for creating a generation job."""
    target_id: int = Field(..., description="Target ID for the generation job")
    count_requested: Optional[int] = Field(
        None,
        description="Number of items to generate. Defaults to DEFAULT_QUESTION_COUNT from settings.",
        gt=0,
        le=MAX_GENERATION_COUNT,
    )
    model_used: Optional[str] = Field(
        None,
        description="LLM model to use. If not specified, uses the configured default model.",
        max_length=MAX_MODEL_NAME_CHARS,
    )
    persona_ids: Optional[List[int]] = Field(
        None,
        description="List of persona IDs (for question generation only). If not provided, generates for all approved personas.",
        max_length=MAX_GENERATION_COUNT,
    )
    input_style: Optional[str] = Field(
        None,
        description="Input style for question generation (brief, regular, detailed). Defaults to regular.",
        max_length=MAX_INPUT_STYLE_CHARS,
    )
    languages: Optional[List[LanguageName]] = Field(
        None,
        description="Languages to split the question set across (for question generation only). Defaults to English. The count_requested total is divided evenly across these languages.",
        max_length=MAX_GENERATION_LANGUAGES,
    )
    sample_personas: Optional[List[SampleText]] = Field(
        None,
        description="Optional list of example persona descriptions (for persona generation only)",
        max_length=MAX_GENERATION_SAMPLES,
    )
    sample_questions: Optional[List[SampleText]] = Field(
        None,
        description="Optional list of example questions (for question generation only)",
        max_length=MAX_GENERATION_SAMPLES,
    )


class JobResponse(BaseModel):
    """Response model for Job."""
    id: int
    target_id: int
    type: JobType
    persona_id: Optional[int] = None
    count_requested: int
    model_used: str
    generation_prompt: Optional[str] = None
    status: JobStatus
    prompt_tokens: int
    completion_tokens: int
    total_cost: float
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class JobStats(BaseModel):
    """Statistics for a generation job."""
    total_generated: int = Field(..., description="Total items generated")
    by_status: dict = Field(..., description="Counts by status")
    prompt_tokens: int
    completion_tokens: int
    total_cost: float
