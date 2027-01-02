"""
Integration tests for question generation API endpoints.
"""

import io
import pytest

from src.common.database.models import Persona, StatusEnum
from src.common.limits import (
    MAX_GENERATION_COUNT,
    MAX_GENERATION_LANGUAGES,
    MAX_GENERATION_PERSONA_LANGUAGE_PAIRS,
    MAX_GENERATION_SAMPLE_CHARS,
    MAX_GENERATION_SAMPLES,
    MAX_LANGUAGE_NAME_CHARS,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("with_provider_bypass")]

class TestQuestionGenerationAPI:
    """Integration tests for question generation API."""

    def test_question_generation_all_approved_personas(
        self, test_client, sample_target, sample_personas
    ):
        """
        Test question generation job creation for all approved personas.

        Tests:
        1. Create job without persona_ids (generates for all approved personas)
        2. Job is created with status="running" (async processing)
        3. Endpoint returns immediately without waiting for completion

        Note: This test verifies async job creation. The actual generation
        runs in background and is tested separately in unit tests.
        """
        # 1. Generate questions for all approved personas
        gen_response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 10,
                "model_used": "gpt-4o-mini"
            }
        )

        assert gen_response.status_code == 201
        job_data = gen_response.json()
        assert job_data["type"] == "question_generation"
        assert job_data["status"] == "running"  # Returns immediately with running status
        assert job_data["count_requested"] == 10
        job_id = job_data["id"]

        # 2. Verify job exists and can be retrieved
        job_response = test_client.get(f"/api/v1/jobs/{job_id}")
        assert job_response.status_code == 200
        assert job_response.json()["id"] == job_id

    def test_question_generation_specific_personas(
        self, test_client, sample_target, sample_personas
    ):
        """
        Test question generation job creation for specific personas using persona_ids.

        Tests:
        1. Create job with persona_ids in body
        2. Job is created with status="running"
        3. Endpoint validates persona_ids belong to target

        Note: This test verifies async job creation with persona_ids.
        """
        # Get the first persona ID (which is approved)
        approved_persona_id = sample_personas[0].id

        # 1. Generate questions for specific persona
        gen_response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 5,
                "model_used": "gpt-4o-mini",
                "persona_ids": [approved_persona_id]
            }
        )

        assert gen_response.status_code == 201
        job_data = gen_response.json()
        assert job_data["type"] == "question_generation"
        assert job_data["status"] == "running"  # Returns immediately
        assert job_data["count_requested"] == 5
        job_id = job_data["id"]

        # 2. Verify job was created correctly
        job_response = test_client.get(f"/api/v1/jobs/{job_id}")
        assert job_response.status_code == 200

    def test_question_generation_invalid_persona_id(self, test_client, sample_target):
        """Test error handling when persona_id doesn't exist."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 5,
                "model_used": "gpt-4o-mini",
                "persona_ids": [9999]  # Non-existent persona
            }
        )

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_question_generation_persona_wrong_target(
        self, test_client, sample_target, sample_personas, other_target
    ):
        """Test error handling when persona doesn't belong to target."""
        # Try to generate questions for other_target using a persona that belongs to sample_target
        persona_id = sample_personas[0].id

        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": other_target.id,
                "count_requested": 5,
                "model_used": "gpt-4o-mini",
                "persona_ids": [persona_id]
            }
        )

        assert response.status_code == 400
        assert "does not belong to target" in response.json()["detail"].lower()

    def test_question_generation_no_approved_personas(self, test_client, sample_target):
        """Test error handling when target has no approved personas."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 5,
                "model_used": "gpt-4o-mini"
                # No persona_ids, should use all approved personas
            }
        )

        # Since sample_target fixture doesn't automatically have approved personas,
        # this should fail
        # Note: sample_personas fixture creates personas but they may not all be approved
        # by default in the fixture
        assert response.status_code == 400
        assert "no approved personas" in response.json()["detail"].lower()

    def test_question_generation_target_not_found(self, test_client):
        """Test error handling when target doesn't exist."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": 999,
                "count_requested": 5,
                "model_used": "gpt-4o-mini"
            }
        )

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_question_generation_multiple_personas(
        self, test_client, sample_target, sample_personas
    ):
        """Test question generation job creation for multiple specific personas."""
        # Get multiple persona IDs
        persona_ids = [p.id for p in sample_personas[:2]]  # First 2 personas

        # Generate questions for multiple personas
        gen_response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 10,
                "model_used": "gpt-4o-mini",
                "persona_ids": persona_ids
            }
        )

        assert gen_response.status_code == 201
        job_data = gen_response.json()
        assert job_data["type"] == "question_generation"
        assert job_data["status"] == "running"  # Returns immediately
        assert job_data["count_requested"] == 10
        job_id = job_data["id"]

        # Verify job was created correctly
        job_response = test_client.get(f"/api/v1/jobs/{job_id}")
        assert job_response.status_code == 200
        assert job_response.json()["id"] == job_id

    def test_question_generation_with_languages(
        self, test_client, sample_target, sample_personas
    ):
        """A question generation job can request multiple languages."""
        gen_response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 6,
                "model_used": "gpt-4o-mini",
                "persona_ids": [sample_personas[0].id],
                "languages": ["English", "Malay", "Tamil"],
            },
        )

        assert gen_response.status_code == 201
        job_data = gen_response.json()
        assert job_data["type"] == "question_generation"
        assert job_data["status"] == "running"

    def test_question_generation_insufficient_count_for_languages(
        self, test_client, sample_target, sample_personas
    ):
        """Total count must cover at least one question per persona per language."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 3,
                "model_used": "gpt-4o-mini",
                "persona_ids": [p.id for p in sample_personas[:2]],
                "languages": ["English", "Malay"],
            },
        )

        assert response.status_code == 400
        assert "per persona per language" in response.json()["detail"].lower()

    def test_question_generation_accepts_largest_allowed_job(
        self, test_client, sample_target, sample_personas
    ):
        """A job at the count and language limits is accepted."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": MAX_GENERATION_COUNT,
                "model_used": "gpt-4o-mini",
                "persona_ids": [sample_personas[0].id],
                "languages": [f"Language {i}" for i in range(MAX_GENERATION_LANGUAGES)],
            },
        )

        assert response.status_code == 201

    @pytest.mark.parametrize(
        "overrides",
        [
            {"count_requested": MAX_GENERATION_COUNT + 1},
            {"languages": [f"Language {i}" for i in range(MAX_GENERATION_LANGUAGES + 1)]},
            {"languages": ["x" * (MAX_LANGUAGE_NAME_CHARS + 1)]},
            {"persona_ids": list(range(1, MAX_GENERATION_COUNT + 2))},
            {"sample_questions": ["Example?"] * (MAX_GENERATION_SAMPLES + 1)},
            {"sample_questions": ["x" * (MAX_GENERATION_SAMPLE_CHARS + 1)]},
        ],
        ids=[
            "count",
            "languages",
            "language_name",
            "persona_ids",
            "sample_questions",
            "sample_question_text",
        ],
    )
    def test_question_generation_rejects_oversized_request(
        self, test_client, sample_target, overrides
    ):
        """Requests above the job size limits fail validation."""
        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": 10,
                "model_used": "gpt-4o-mini",
                **overrides,
            },
        )

        assert response.status_code == 422

    def test_question_generation_rejects_too_many_persona_language_pairs(
        self, test_client, test_db, sample_target, sample_job
    ):
        """Personas x languages must stay within the per-job limit."""
        personas = [
            Persona(
                job_id=sample_job.id,
                target_id=sample_target.id,
                title=f"Persona {i}",
                info="Info",
                style="Style",
                use_case="Use case",
                status=StatusEnum.approved,
            )
            for i in range(4)
        ]
        test_db.add_all(personas)
        test_db.commit()
        language_count = MAX_GENERATION_PERSONA_LANGUAGE_PAIRS // len(personas) + 1

        response = test_client.post(
            "/api/v1/jobs/questions",
            json={
                "target_id": sample_target.id,
                "count_requested": MAX_GENERATION_COUNT,
                "model_used": "gpt-4o-mini",
                "persona_ids": [p.id for p in personas],
                "languages": [f"Language {i}" for i in range(language_count)],
            },
        )

        assert response.status_code == 400
        assert "personas x languages" in response.json()["detail"].lower()


class TestQuestionUploadAPI:
    """Integration tests for question file upload endpoint."""

    def test_upload_valid_csv(self, test_client, sample_target):
        """Upload a valid CSV creates questions in the database."""
        csv_content = b"question,type,scope\nWhat is AI?,typical,in_kb\nHow does ML work?,edge,out_kb\n"
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("questions.csv", io.BytesIO(csv_content), "text/csv")},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 2
        assert body["target_id"] == sample_target.id

    def test_upload_invalid_format_returns_400(self, test_client, sample_target):
        """Uploading a file with unsupported format returns 400."""
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("questions.txt", io.BytesIO(b"random data"), "text/plain")},
        )

        assert response.status_code == 400

    def test_upload_csv_missing_question_column(self, test_client, sample_target):
        """CSV without 'question' column returns 400."""
        csv_content = b"name,description\nAlice,Something\n"
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("bad.csv", io.BytesIO(csv_content), "text/csv")},
        )

        assert response.status_code == 400

    def test_upload_unknown_persona_still_creates(self, test_client, sample_target):
        """CSV with unknown persona should still create questions (persona_id=None)."""
        csv_content = b"question,persona\nWhat is AI?,NonExistentPersona\n"
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("q.csv", io.BytesIO(csv_content), "text/csv")},
        )

        assert response.status_code == 200
        assert response.json()["count"] == 1

    def test_upload_target_not_found(self, test_client):
        """Uploading to non-existent target returns 404."""
        csv_content = b"question\nWhat is AI?\n"
        response = test_client.post(
            "/api/v1/questions/upload?target_id=99999",
            files={"file": ("q.csv", io.BytesIO(csv_content), "text/csv")},
        )

        assert response.status_code == 404

    def test_upload_over_size_limit_returns_413(self, test_client, sample_target):
        """A file over the upload size limit is rejected with 413."""
        from src.common.limits import MAX_UPLOAD_BYTES

        content = b"question\n" + b"a" * MAX_UPLOAD_BYTES
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("q.csv", io.BytesIO(content), "text/csv")},
        )

        assert response.status_code == 413

    def test_upload_over_row_limit_returns_400(self, test_client, sample_target):
        """A file with more rows than the limit is rejected with 400."""
        from src.common.limits import MAX_UPLOAD_QUESTION_ROWS

        rows = "\n".join(f"Question {i}" for i in range(MAX_UPLOAD_QUESTION_ROWS + 1))
        response = test_client.post(
            f"/api/v1/questions/upload?target_id={sample_target.id}",
            files={"file": ("q.csv", io.BytesIO(f"question\n{rows}\n".encode()), "text/csv")},
        )

        assert response.status_code == 400
        assert "too many rows" in response.json()["detail"]
