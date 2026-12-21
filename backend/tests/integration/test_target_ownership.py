"""
Integration tests for target ownership.

Every row that belongs to a target is visible only to the target owner and to
admins. A row of another user returns 404, the same as a missing row. IDs in a
request body or query must belong to the target or snapshot in the path.
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from src.common.auth import get_scoped_db
from src.common.auth.utils import create_access_token
from src.common.config import get_settings
from src.common.database.connection import get_db
from src.common.database.models import (
    Annotation,
    AnswerLabelOverride,
    AnswerScore,
    Judge,
    JobStatusEnum,
    QAJob,
    Snapshot,
    Target,
    TargetRubric,
    User,
)
from tests.conftest import get_test_password_hash

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("with_provider_bypass")]


@pytest.fixture
def scoped_client(test_db_factory):
    """Create a client with every data router behind the scoped session, as in main.py."""
    from src.common.api.routes import providers
    from src.query_generation.api.routes import (
        answers, jobs, kb_documents, personas, questions, targets, web_documents,
    )
    from src.rubric.api.routes import rubrics
    from src.scoring.api.routes import annotations, judges, metrics, qa_jobs, snapshots

    prefix = get_settings().api_prefix
    app = FastAPI()
    scoped = [Depends(get_scoped_db)]
    app.include_router(providers.router, prefix=prefix, dependencies=scoped)
    app.include_router(targets.router, prefix=f"{prefix}/targets", dependencies=scoped)
    app.include_router(rubrics.router, prefix=f"{prefix}/targets", dependencies=scoped)
    app.include_router(personas.router, prefix=f"{prefix}/personas", dependencies=scoped)
    app.include_router(questions.router, prefix=f"{prefix}/questions", dependencies=scoped)
    app.include_router(jobs.router, prefix=prefix, dependencies=scoped)
    app.include_router(kb_documents.router, prefix=prefix, dependencies=scoped)
    app.include_router(web_documents.router, prefix=prefix, dependencies=scoped)
    app.include_router(answers.router, prefix=f"{prefix}/answers", dependencies=scoped)
    app.include_router(snapshots.router, prefix=prefix, dependencies=scoped)
    app.include_router(judges.router, prefix=prefix, dependencies=scoped)
    app.include_router(qa_jobs.router, prefix=prefix, dependencies=scoped)
    app.include_router(annotations.router, prefix=prefix, dependencies=scoped)
    app.include_router(metrics.router, prefix=prefix, dependencies=scoped)

    def override_get_db():
        db = test_db_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def other_user(test_db):
    """Create a second regular user who owns nothing of the sample data."""
    user = User(
        username="other_user",
        hashed_password=get_test_password_hash("password_b"),
        is_active=True,
        is_admin=False,
    )
    test_db.add(user)
    test_db.commit()
    test_db.refresh(user)
    return user


@pytest.fixture
def other_user_world(test_db, other_user):
    """Create a target, rubric and snapshot owned by the second user."""
    target = Target(name="Other User Target", user_id=other_user.id)
    test_db.add(target)
    test_db.commit()
    rubric = TargetRubric(
        target_id=target.id,
        name="Other Rubric",
        criteria="Other criteria",
        options=[
            {"option": "Yes", "description": "Yes"},
            {"option": "No", "description": "No"},
        ],
        best_option="Yes",
        position=0,
    )
    snapshot = Snapshot(target_id=target.id, name="Other v1", description="Other snapshot")
    test_db.add_all([rubric, snapshot])
    test_db.commit()
    return {"target_id": target.id, "rubric_id": rubric.id, "snapshot_id": snapshot.id}


@pytest.fixture
def owner_world(
    test_db,
    sample_target,
    sample_job,
    sample_personas,
    sample_question,
    sample_snapshot,
    sample_answer,
    sample_qa_job,
    sample_kb_documents,
    sample_rubric,
    sample_judge_response_level,
):
    """Create a full set of target data owned by the default test user."""
    annotation = Annotation(
        answer_id=sample_answer.id,
        rubric_id=sample_rubric.id,
        option_value="Professional",
    )
    score = AnswerScore(
        answer_id=sample_answer.id,
        rubric_id=sample_rubric.id,
        judge_id=sample_judge_response_level.id,
        overall_label="Professional",
    )
    override = AnswerLabelOverride(
        answer_id=sample_answer.id,
        rubric_id=sample_rubric.id,
        edited_value="Casual",
    )
    test_db.add_all([annotation, score, override])
    test_db.commit()
    return {
        "target": sample_target.id,
        "job": sample_job.id,
        "persona": sample_personas[0].id,
        "question": sample_question.id,
        "snapshot": sample_snapshot.id,
        "answer": sample_answer.id,
        "qa_job": sample_qa_job.id,
        "kb_document": sample_kb_documents[0].id,
        "rubric": sample_rubric.id,
        "judge": sample_judge_response_level.id,
        "annotation": annotation.id,
    }


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


READ_ROUTES = [
    "/api/v1/targets/{target}",
    "/api/v1/snapshots/{snapshot}",
    "/api/v1/snapshots/{snapshot}/answers",
    "/api/v1/snapshots/{snapshot}/results",
    "/api/v1/snapshots/{snapshot}/qa-jobs",
    "/api/v1/snapshots/{snapshot}/annotations",
    "/api/v1/snapshots/{snapshot}/rubrics/{rubric}/scoring-results",
    "/api/v1/targets/snapshots/{snapshot}/export?rubric_id={rubric}",
    "/api/v1/questions/{question}",
    "/api/v1/questions/{question}/answers",
    "/api/v1/personas/{persona}",
    "/api/v1/jobs/{job}",
    "/api/v1/jobs/{job}/questions",
    "/api/v1/answers/{answer}",
    "/api/v1/answers/{answer}/scores/{judge}?rubric_id={rubric}",
    "/api/v1/answers/{answer}/claims?judge_id={judge}&rubric_id={rubric}",
    "/api/v1/answers/{answer}/label-overrides/{rubric}",
    "/api/v1/answers/{answer}/annotations",
    "/api/v1/answers/{answer}/annotations/{rubric}",
    "/api/v1/annotations/{annotation}?rubric_id={rubric}",
    "/api/v1/knowledge-base/documents/{kb_document}",
    "/api/v1/qa-jobs/{qa_job}",
    "/api/v1/judges/{judge}",
]

WRITE_ROUTES = [
    ("put", "/api/v1/snapshots/{snapshot}", {"name": "changed"}),
    ("put", "/api/v1/questions/{question}", {"text": "changed"}),
    ("post", "/api/v1/questions/{question}/approve", None),
    ("put", "/api/v1/personas/{persona}", {"title": "changed"}),
    ("put", "/api/v1/targets/{target}/rubrics/{rubric}", {"criteria": "changed"}),
    ("put", "/api/v1/answers/{answer}/label-overrides/{rubric}", {"edited_value": "Professional"}),
    ("put", "/api/v1/answers/{answer}/annotations/{rubric}", {"option_value": "Casual"}),
    ("put", "/api/v1/judges/{judge}", {"name": "changed"}),
    ("delete", "/api/v1/answers/{answer}/label-overrides/{rubric}", None),
    ("delete", "/api/v1/annotations/{annotation}?rubric_id={rubric}", None),
    ("delete", "/api/v1/knowledge-base/documents/{kb_document}", None),
    ("delete", "/api/v1/personas/{persona}", None),
    ("delete", "/api/v1/answers/{answer}", None),
    ("delete", "/api/v1/targets/{target}/rubrics/{rubric}", None),
    ("delete", "/api/v1/judges/{judge}", None),
    ("delete", "/api/v1/snapshots/{snapshot}", None),
]


class TestTargetOwnership:
    """A user sees and changes only rows that belong to their own targets."""

    @pytest.mark.parametrize("path", READ_ROUTES)
    def test_other_user_gets_404_on_read(self, scoped_client, owner_world, other_user, path):
        response = scoped_client.get(path.format(**owner_world), headers=_headers(other_user))
        assert response.status_code == 404, response.text

    @pytest.mark.parametrize("method,path,body", WRITE_ROUTES)
    def test_other_user_gets_404_on_write_and_data_is_kept(
        self, scoped_client, owner_world, other_user, test_user, method, path, body
    ):
        url = path.format(**owner_world)
        response = scoped_client.request(method, url, json=body, headers=_headers(other_user))
        assert response.status_code == 404, response.text

        # The owner still sees the original rows.
        owner = _headers(test_user)
        assert scoped_client.get(f"/api/v1/snapshots/{owner_world['snapshot']}", headers=owner).json()["name"] == "v1.0"
        assert scoped_client.get(f"/api/v1/answers/{owner_world['answer']}", headers=owner).status_code == 200
        overrides = scoped_client.get(
            f"/api/v1/answers/{owner_world['answer']}/label-overrides/{owner_world['rubric']}", headers=owner
        )
        assert overrides.json()["edited_value"] == "Casual"

    def test_lists_exclude_other_users_rows(self, scoped_client, owner_world, other_user, test_user):
        other = _headers(other_user)
        assert scoped_client.get("/api/v1/jobs", headers=other).json() == []
        judge_ids = {j["id"] for j in scoped_client.get("/api/v1/judges", headers=other).json()}
        assert owner_world["judge"] not in judge_ids
        assert scoped_client.get(f"/api/v1/judges/by-rubric/{owner_world['rubric']}", headers=other).json() == []

        owner_jobs = scoped_client.get("/api/v1/jobs", headers=_headers(test_user)).json()
        assert [job["id"] for job in owner_jobs] == [owner_world["job"]]

    def test_admin_reads_every_users_rows(self, scoped_client, owner_world, test_admin_user):
        admin = _headers(test_admin_user)
        for path in [
            "/api/v1/snapshots/{snapshot}",
            "/api/v1/questions/{question}",
            "/api/v1/answers/{answer}",
            "/api/v1/knowledge-base/documents/{kb_document}",
            "/api/v1/jobs/{job}",
            "/api/v1/qa-jobs/{qa_job}",
            "/api/v1/annotations/{annotation}?rubric_id={rubric}",
            "/api/v1/judges/{judge}",
            "/api/v1/targets/snapshots/{snapshot}/export?rubric_id={rubric}",
        ]:
            response = scoped_client.get(path.format(**owner_world), headers=admin)
            assert response.status_code == 200, (path, response.text)

    def test_pause_skips_other_users_qa_jobs(self, scoped_client, owner_world, other_user, test_db):
        response = scoped_client.post(
            "/api/v1/qa-jobs/pause",
            json={"job_ids": [owner_world["qa_job"]]},
            headers=_headers(other_user),
        )
        assert response.status_code == 200
        assert response.json() == []
        test_db.expire_all()
        assert test_db.get(QAJob, owner_world["qa_job"]).status == JobStatusEnum.running

    def test_qa_job_start_requires_ids_from_the_path_snapshot(
        self, scoped_client, owner_world, other_user, other_user_world
    ):
        snapshot_id = other_user_world["snapshot_id"]
        url = f"/api/v1/snapshots/{snapshot_id}/qa-jobs/start"
        headers = _headers(other_user)

        with_questions = scoped_client.post(
            url,
            json={"snapshot_id": snapshot_id, "question_ids": [owner_world["question"]], "rubric_specs": []},
            headers=headers,
        )
        assert with_questions.status_code == 404, with_questions.text

        with_jobs = scoped_client.post(
            url,
            json={
                "snapshot_id": snapshot_id,
                "question_ids": [],
                "job_ids": [owner_world["qa_job"]],
                "rubric_specs": [],
            },
            headers=headers,
        )
        assert with_jobs.status_code == 404, with_jobs.text

    def test_snapshot_query_parameter_must_belong_to_the_path_target(
        self, scoped_client, owner_world, other_user, other_user_world
    ):
        target_id = other_user_world["target_id"]
        response = scoped_client.get(
            f"/api/v1/targets/{target_id}/snapshot-metrics?snapshot_id={owner_world['snapshot']}",
            headers=_headers(other_user),
        )
        assert response.status_code == 404, response.text

    def test_rubric_must_belong_to_the_answer_target(
        self, scoped_client, owner_world, test_user, test_db
    ):
        second_target = Target(name="Second Target", user_id=test_user.id)
        test_db.add(second_target)
        test_db.commit()
        foreign_rubric = TargetRubric(
            target_id=second_target.id,
            name="Second Rubric",
            criteria="criteria",
            options=[{"option": "A", "description": "A"}, {"option": "B", "description": "B"}],
            best_option="A",
            position=0,
        )
        test_db.add(foreign_rubric)
        test_db.commit()

        headers = _headers(test_user)
        answer_id = owner_world["answer"]
        for url, body in [
            (f"/api/v1/answers/{answer_id}/label-overrides/{foreign_rubric.id}", {"edited_value": "A"}),
            (f"/api/v1/answers/{answer_id}/annotations/{foreign_rubric.id}", {"option_value": "A"}),
        ]:
            response = scoped_client.put(url, json=body, headers=headers)
            assert response.status_code == 404, (url, response.text)

        metrics = scoped_client.get(
            f"/api/v1/snapshots/{owner_world['snapshot']}/rubrics/{foreign_rubric.id}/scoring-results",
            headers=headers,
        )
        assert metrics.status_code == 404, metrics.text

    def test_create_judge_requires_an_owned_rubric_and_sets_flags_on_the_server(
        self, scoped_client, owner_world, other_user, other_user_world, test_user
    ):
        body = {
            "name": "Custom Judge",
            "model_name": "gemini/gemini-3.1-flash-lite",
            "prompt_template": "Prompt",
            "is_baseline": True,
            "is_editable": False,
        }
        foreign = scoped_client.post(
            "/api/v1/judges",
            json={**body, "rubric_id": owner_world["rubric"], "target_id": owner_world["target"]},
            headers=_headers(other_user),
        )
        assert foreign.status_code == 404, foreign.text

        mismatched = scoped_client.post(
            "/api/v1/judges",
            json={**body, "rubric_id": other_user_world["rubric_id"], "target_id": owner_world["target"]},
            headers=_headers(other_user),
        )
        assert mismatched.status_code == 404, mismatched.text

        created = scoped_client.post(
            "/api/v1/judges",
            json={**body, "rubric_id": owner_world["rubric"]},
            headers=_headers(test_user),
        )
        assert created.status_code == 201, created.text
        payload = created.json()
        assert payload["target_id"] == owner_world["target"]
        assert payload["is_baseline"] is False
        assert payload["is_editable"] is True

        moved = scoped_client.put(
            f"/api/v1/judges/{payload['id']}",
            json={"rubric_id": other_user_world["rubric_id"]},
            headers=_headers(test_user),
        )
        assert moved.status_code == 404, moved.text

    def test_seeded_rubric_judges_belong_to_the_target_owner(self, test_db, sample_target, test_user):
        from src.rubric.services.system_rubrics import bootstrap_target_rubrics_and_judges

        bootstrap_target_rubrics_and_judges(test_db, sample_target.id)
        seeded = test_db.query(Judge).filter(Judge.target_id == sample_target.id).all()
        assert seeded
        assert {judge.user_id for judge in seeded} == {test_user.id}
