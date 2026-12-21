"""
Service for scoring answers using LLM judges.
"""

import copy
import logging
from typing import Any, Callable, List
from sqlalchemy.orm import Session

from src.common.concurrency import gather_with_concurrency
from src.common.config import get_settings

from src.common.database.models import JobStatusEnum
from src.common.database.repositories.answer_repo import AnswerRepository
from src.common.database.repositories.answer_claim_repo import AnswerClaimRepository
from src.common.database.repositories.answer_score_repo import AnswerScoreRepository
from src.common.database.repositories.answer_claim_score_repo import AnswerClaimScoreRepository
from src.common.database.repositories.judge_repo import JudgeRepository
from src.common.database.repositories.qa_job_repo import QAJobRepository
from src.common.database.repositories.kb_document_repo import KBDocumentRepository
from src.common.database.repositories.target_rubric_repo import TargetRubricRepository
from src.common.llm import LLMClient, CostTracker
from src.common.llm.provider_service import resolve_model_runtime_config_for_target
from src.common.prompts import render_template
from src.common.prompts.template_loader import PromptRenderError, get_loader
from src.common.models import ClaimJudgmentResult, RubricJudgmentResult
from src.rubric.services.prompt_files import resolve_rubric_prompt_text
from src.rubric.services.system_rubrics import negative_option_for_rubric

logger = logging.getLogger(__name__)

ENGLISH_OUTPUT_DIRECTIVE = (
    "\n\n## Output Language\n"
    "Write your reasoning and explanation in English, even if the question, "
    "answer, or knowledge base is in another language. Keep any verdict or "
    "option label exactly as specified above.\n"
)


class AnswerJudge:
    """Service for scoring answers using LLM judges."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        job_id: int,
        override_judge_id: int | None = None,
        override_rubric_id: int | None = None,
        skip_job_update: bool = False,
    ):
        """
        Initialize answer judge.

        Args:
            session_factory: Callable returning a new DB session (e.g. ``SessionLocal``).
                A short-lived session is opened here only to snapshot the plain data
                needed for scoring; no session is held across the LLM calls, so a
                pooled connection is never pinned during the slow judge requests.
            job_id: QAJob ID for this scoring run
            override_judge_id: If set, use this judge instead of job.judge_id
            override_rubric_id: If set, use this rubric for rubric scoring
            skip_job_update: If True, don't write costs to QAJob (caller aggregates)
        """
        self.session_factory = session_factory
        self.job_id = job_id
        self.skip_job_update = skip_job_update
        self.cost_tracker = CostTracker(job_id=job_id)

        # Snapshot every value scoring needs into plain attributes, then release the
        # connection. ORM objects would detach once the session closes, so nothing
        # loaded here is retained past this block.
        db = session_factory()
        try:
            job = QAJobRepository.get_by_id(db, job_id)
            if not job:
                raise ValueError(f"QAJob {job_id} not found")
            self.job_status = job.status
            self.job_stage = job.stage
            self.answer_id = job.answer_id

            judge_id = override_judge_id or job.judge_id
            judge = JudgeRepository.get_by_id(db, judge_id)
            if not judge:
                raise ValueError(f"Judge {judge_id} not found")
            self.judge_id = judge.id
            self.judge_name = judge.name
            self.judge_model_name = judge.model_name
            self.judge_params = dict(judge.params or {})

            answer = AnswerRepository.get_by_id(db, job.answer_id)
            if not answer:
                raise ValueError(f"Answer {job.answer_id} not found")
            self.answer_target_id = answer.question.target_id
            self.question_text = answer.question.text
            self.answer_content = answer.answer_content
            self.answer_system_prompt = answer.system_prompt
            self.answer_rag_citations = copy.deepcopy(answer.rag_citations) if answer.rag_citations else None

            # Rubric: explicit override first, then fall back to judge's rubric_id
            self.rubric_id = override_rubric_id or judge.rubric_id
            self.rubric_scoring_mode = None
            self.rubric_best_option = None
            self.rubric_negative_option = None
            self.rubric_name = None
            self.rubric_criteria = None
            self.rubric_options = None
            self.rubric_prompt_text = None
            if self.rubric_id:
                rubric = TargetRubricRepository.get_by_id(db, self.rubric_id)
                if not rubric:
                    raise ValueError(f"Rubric {self.rubric_id} not found")
                self.rubric_scoring_mode = rubric.scoring_mode
                self.rubric_best_option = rubric.best_option
                self.rubric_negative_option = negative_option_for_rubric(rubric)
                self.rubric_name = rubric.name
                self.rubric_criteria = rubric.criteria
                self.rubric_options = copy.deepcopy(rubric.options) if rubric.options else rubric.options
                self.rubric_prompt_text = resolve_rubric_prompt_text(rubric)

            runtime_config = resolve_model_runtime_config_for_target(
                db,
                self.answer_target_id,
                self.judge_model_name,
            )
        finally:
            db.close()

        self.llm_client = LLMClient(
            model=self.judge_model_name,
            provider_kwargs=runtime_config.litellm_kwargs,
        )

    async def score(self, raise_on_error: bool = False) -> None:
        """
        Score answer based on judge type (claim-based or response-level).

        This is the main entry point that:
        1. Checks if job is still running
        2. Updates job stage to "scoring_answers"
        3. Routes to appropriate scoring function based on judge type
        4. Updates job status to "completed"

        Raises:
            Exception: If scoring fails
        """
        try:
            # Check if job is still running
            if self.job_status != JobStatusEnum.running:
                logger.info(f"QAJob {self.job_id} is not running (status={self.job_status.value}). Skipping scoring.")
                return

            # Route based on rubric.scoring_mode
            if self.rubric_id is None:
                raise ValueError(f"Judge {self.judge_id} must be bound to a rubric before scoring")

            if self.rubric_scoring_mode == "claim_based":
                logger.info(f"QAJob {self.job_id}: Using claim-based scoring (rubric {self.rubric_id})")
                answer_score = await self._score_claim_level()
            else:
                logger.info(f"QAJob {self.job_id}: Using response-level scoring (rubric {self.rubric_id})")
                answer_score = await self._score_response_level()

            # Update job costs
            if not self.skip_job_update:
                self._update_job_status()

            logger.info(f"QAJob {self.job_id}: Scoring complete with overall_label={answer_score.overall_label}")

        except Exception as e:
            logger.error(f"Answer scoring failed for job {self.job_id}: {e}", exc_info=True)

            # Only update job status when this scorer owns the job lifecycle.
            # When skip_job_update=True the caller (e.g. _score_single_rubric)
            # manages job status, so writing "failed" here would corrupt a job
            # that may still complete successfully via other parallel scorers.
            if not self.skip_job_update:
                db = self.session_factory()
                try:
                    QAJobRepository.update_status(
                        db,
                        self.job_id,
                        JobStatusEnum.failed,
                        self.job_stage,
                        error_message=str(e)
                    )
                finally:
                    db.close()
            if raise_on_error:
                raise

    def _render_rubric_prompt(self, loader: Any, template: str, **variables: Any) -> str:
        """
        Render a rubric judge prompt in the sandboxed string environment.

        Args:
            loader: Prompt template loader.
            template: Judge prompt template text.
            **variables: Variables for the template.

        Returns:
            Rendered prompt string.

        Raises:
            ValueError: If the template cannot be rendered. The scoring of this
                answer fails with this error. Other answers continue.
        """
        try:
            return loader.render_from_string(template, **variables)
        except PromptRenderError as e:
            raise ValueError(
                f"Judge prompt for rubric {self.rubric_id} could not be rendered. "
                f"Use only plain text and the documented placeholders. Details: {e}"
            ) from e

    def _apply_english_output_directive(self, prompt: str) -> str:
        """
        Append a fixed "respond in English" directive to a rendered judge prompt.

        Applied post-render so it covers preset, and LLM-generated custom
        judge prompts uniformly without touching any template. The directive is
        unconditional: even when the question, answer, or knowledge base is in
        another language, the judge's reasoning stays in English.

        Args:
            prompt: The fully rendered judge prompt

        Returns:
            The prompt with the English-output directive appended
        """
        return prompt + ENGLISH_OUTPUT_DIRECTIVE

    def _resolved_rubric_id(self) -> int | None:
        if self.rubric_id is None:
            raise ValueError("Rubric is required for scoring")
        return self.rubric_id

    def _negative_option(self) -> str:
        if self.rubric_id is None:
            raise ValueError("Rubric is required for scoring")
        return self.rubric_negative_option

    async def _score_claim_level(self):
        """
        Score an answer using claim-based judging.

        This function:
        1. Gets all checkworthy claims for the answer
        2. Asynchronously scores each claim using LLM
        3. Creates AnswerClaimScore records
        4. Aggregates claim scores to overall answer label
        5. Creates AnswerScore record

        Returns:
            Created AnswerScore object
        """
        # --- Snapshot phase: read context + claims in a short session, then close it ---
        db = self.session_factory()
        try:
            # Get context for scoring - prefer RAG citations, fallback to KB documents
            if self.answer_rag_citations:
                # Priority 1: Use RAG citations from answer
                include_chunk_ids = len(self.answer_rag_citations) > 1
                rag_chunks = [
                    (
                        f"=== Source Document: {chunk['source']}"
                        + (f" (Chunk {chunk['id']})" if include_chunk_ids and chunk.get("id") else "")
                        + f" ===\n{chunk['chunk']}"
                    )
                    for chunk in self.answer_rag_citations
                ]
                kb_text = "\n\n".join(rag_chunks)
            else:
                # Priority 2: Fallback to uploaded KB documents
                kb_documents = KBDocumentRepository.get_by_target(db, self.answer_target_id)
                if kb_documents:
                    kb_text = "\n\n".join([doc.processed_text for doc in kb_documents])
                else:
                    # Priority 3: Empty fallback
                    kb_text = "[document is empty]"

            # Snapshot checkworthy claims as plain (id, text) tuples so nothing is
            # held on the session while the LLM calls run.
            all_claims = AnswerClaimRepository.get_by_answer(db, self.answer_id)
            claim_snaps = [(c.id, c.claim_text) for c in all_claims if c.checkworthy]

            if not claim_snaps:
                logger.warning(f"No checkworthy claims found for answer {self.answer_id}. Creating default AnswerScore.")
                # No checkworthy claims - mark as accurate by default
                answer_score_data = {
                    "answer_id": self.answer_id,
                    "rubric_id": self._resolved_rubric_id(),
                    "judge_id": self.judge_id,
                    "overall_label": self.rubric_best_option,
                    "explanation": "No checkworthy claims to evaluate"
                }
                answer_score = AnswerScoreRepository.replace_for_answer_judge_rubric(db, answer_score_data)
                return answer_score
        finally:
            db.close()

        rubric_prompt = self.rubric_prompt_text
        if not rubric_prompt:
            raise ValueError(f"Claim-based rubric {self.rubric_id} is missing judge prompt content")

        # --- LLM phase: no session open while awaiting the judge calls ---
        tasks = []
        for claim_id, claim_text in claim_snaps:
            prompt = self._render_rubric_prompt(
                get_loader(),
                rubric_prompt,
                question_text=self.question_text,
                answer_text=self.answer_content,
                claim_text=claim_text,
                kb_documents=kb_text,
                **self.judge_params
            )
            prompt = self._apply_english_output_directive(prompt)

            task = self._score_single_claim(claim_id, prompt)
            tasks.append((claim_id, task))

        # Execute tasks with bounded concurrency to avoid rate limiting
        settings = get_settings()
        results = await gather_with_concurrency(
            settings.batch_max_concurrent_claims,
            *[task for _, task in tasks]
        )

        # Aggregate claim scores
        overall_label, overall_explanation = self._aggregate_claim_scores(results)

        answer_score_data = {
            "answer_id": self.answer_id,
            "rubric_id": self._resolved_rubric_id(),
            "judge_id": self.judge_id,
            "overall_label": overall_label,
            "explanation": overall_explanation,
        }

        claim_scores_data = [
            {
                "claim_id": claim_id,
                "answer_score_id": None,
                "label": result.label,
                "explanation": result.reasoning,
            }
            for (claim_id, _), result in zip(tasks, results)
        ]

        # --- Persist phase: single-commit boundary in a fresh short session ---
        db = self.session_factory()
        try:
            answer_score = AnswerScoreRepository.replace_for_answer_judge_rubric_no_commit(
                db,
                answer_score_data,
            )
            for claim_score_data in claim_scores_data:
                claim_score_data["answer_score_id"] = answer_score.id
            AnswerClaimScoreRepository.create_many_no_commit(db, claim_scores_data)
            db.commit()
            db.refresh(answer_score)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        logger.info(f"Scored {len(claim_snaps)} claims for answer {self.answer_id}. Overall: {overall_label}")
        return answer_score

    async def _score_single_claim(self, claim_id: int, prompt: str) -> ClaimJudgmentResult:
        """
        Score a single claim using LLM judge.

        Args:
            claim_id: ID of the AnswerClaim to score (used only for logging)
            prompt: Rendered prompt for the judge

        Returns:
            ClaimJudgmentResult with accuracy judgment
        """
        try:
            result, metadata = await self.llm_client.generate_structured_async(
                prompt=prompt,
                response_model=ClaimJudgmentResult,
                temperature=0.0,
                metadata={
                    "generation_name": "llm-judge",
                    "tags": ["llm-judge", "claim-level"],
                    "trace_metadata": {
                        "judge_name": self.judge_name,
                        "judge_level": "claim-level",
                    },
                }
            )

            # Track costs
            self.cost_tracker.add_call(metadata)

            logger.debug(f"Claim {claim_id} scored: accurate={result.label}")
            return result

        except Exception as e:
            logger.error(f"Failed to score claim {claim_id}: {e}", exc_info=True)
            return ClaimJudgmentResult(
                label=False,
                reasoning=f"Error during scoring: {e}"
            )

    def _aggregate_claim_scores(self, results: List[ClaimJudgmentResult]) -> tuple[str, str]:
        """
        Aggregate claim-level scores to overall answer label.
        All claims must be accurate for overall_label to be accurate.

        Args:
            results: List of ClaimJudgmentResult objects

        Returns:
            Tuple of (overall_label, explanation)
        """
        if not results:
            return self.rubric_best_option, "No claims to evaluate"

        accurate_count = sum(1 for r in results if r.label)
        total_count = len(results)
        accuracy_ratio = accurate_count / total_count

        overall_label = self.rubric_best_option if accurate_count == total_count else self._negative_option()

        explanation = (
            f"Aggregated from {total_count} claims: "
            f"{accurate_count} accurate, {total_count - accurate_count} inaccurate. "
            f"Accuracy ratio: {accuracy_ratio:.2f}"
        )

        return overall_label, explanation

    async def _score_response_level(self):
        """
        Score an answer using response-level holistic judging.

        This function:
        1. Scores the entire response with a single LLM call
        2. Creates AnswerScore record directly (no claim breakdown)

        Returns:
            Created AnswerScore object
        """
        prompt_template = self.rubric_prompt_text
        if prompt_template:
            loader = get_loader()
            prompt = self._render_rubric_prompt(
                loader,
                prompt_template,
                Question=self.question_text,
                Answer=self.answer_content,
                question_text=self.question_text,
                answer_text=self.answer_content,
                rubric_name=self.rubric_name,
                rubric_criteria=self.rubric_criteria,
                rubric_options=self.rubric_options,
            )
        else:
            prompt = render_template(
                "default_rubric_judge.md",
                question_text=self.question_text,
                answer_text=self.answer_content,
                rubric_name=self.rubric_name,
                rubric_criteria=self.rubric_criteria,
                rubric_options=self.rubric_options,
            )

        prompt = self._apply_english_output_directive(prompt)

        # Call LLM (no DB session open while awaiting the judge)
        try:
            result, metadata = await self.llm_client.generate_structured_async(
                prompt=prompt,
                response_model=RubricJudgmentResult,
                temperature=0.0,
                metadata={
                    "generation_name": "llm-judge",
                    "tags": ["llm-judge", "rubric"],
                    "trace_metadata": {
                        "judge_name": self.judge_name,
                        "judge_level": "rubric",
                    },
                }
            )

            # Track costs
            self.cost_tracker.add_call(metadata)

            # Create AnswerScore in a short session
            answer_score_data = {
                "answer_id": self.answer_id,
                "rubric_id": self._resolved_rubric_id(),
                "judge_id": self.judge_id,
                "overall_label": result.chosen_option,
                "explanation": result.explanation,
            }
            db = self.session_factory()
            try:
                answer_score = AnswerScoreRepository.replace_for_answer_judge_rubric(db, answer_score_data)
            finally:
                db.close()

            logger.info(f"Scored answer {self.answer_id} holistically. Verdict: {answer_score.overall_label}")
            return answer_score

        except Exception as e:
            logger.error(f"Failed to score answer {self.answer_id}: {e}", exc_info=True)
            raise

    def _update_job_status(self) -> None:
        """Update job costs in database."""
        summary = self.cost_tracker.get_summary()

        # Update job using repository (keeps current status/stage, adds costs)
        db = self.session_factory()
        try:
            QAJobRepository.update_status(
                db,
                self.job_id,
                status=self.job_status,  # Keep current status
                stage=self.job_stage,    # Keep current stage
                prompt_tokens=summary["prompt_tokens"],
                completion_tokens=summary["completion_tokens"],
                total_cost=summary["total_cost"]
            )
        finally:
            db.close()

        logger.info(f"Updated QAJob {self.job_id} costs: ${summary['total_cost']:.4f}")


async def score_answer(
    session_factory: Callable[[], Session],
    job_id: int,
    override_judge_id: int | None = None,
    override_rubric_id: int | None = None,
    skip_job_update: bool = False,
) -> None:
    """Async convenience wrapper for running the judge."""
    judge = AnswerJudge(
        session_factory, job_id,
        override_judge_id=override_judge_id,
        override_rubric_id=override_rubric_id,
        skip_job_update=skip_job_update,
    )
    await judge.score()
