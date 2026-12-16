from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from lantern.db import get_session
from lantern.models import (
    EvaluationRun,
    Project,
    RegisteredModel,
)
from lantern.models import TestCase as CaseEntity
from lantern.models import TestResult as ResultEntity


def test_project_crud_and_pagination(client: TestClient) -> None:
    created = client.post("/api/v1/projects", json={"name": "support-assistant"})
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "support-assistant"
    assert datetime.fromisoformat(project["created_at"]).tzinfo is not None

    updated = client.patch(
        f"/api/v1/projects/{project['id']}", json={"description": "Internal support RAG"}
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Internal support RAG"

    page = client.get("/api/v1/projects?page=1&page_size=1")
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert len(page.json()["items"]) == 1

    deleted = client.delete(f"/api/v1/projects/{project['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404


def test_dataset_requires_existing_project_and_supports_crud(client: TestClient) -> None:
    missing = client.post(
        "/api/v1/datasets",
        json={"project_id": str(uuid4()), "name": "support-cases", "version": "2026-01"},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "project_not_found"

    project = client.post("/api/v1/projects", json={"name": "dataset-project"}).json()
    created = client.post(
        "/api/v1/datasets",
        json={
            "project_id": project["id"],
            "name": "support-cases",
            "version": "2026-01",
            "description": "Curated support questions",
        },
    )
    assert created.status_code == 201
    dataset = created.json()
    assert dataset["project_id"] == project["id"]

    updated = client.patch(f"/api/v1/datasets/{dataset['id']}", json={"version": "2026-02"})
    assert updated.status_code == 200
    assert updated.json()["version"] == "2026-02"
    assert client.delete(f"/api/v1/datasets/{dataset['id']}").status_code == 204


def test_duplicate_project_and_referenced_delete_return_conflicts(client: TestClient) -> None:
    project = client.post("/api/v1/projects", json={"name": "referenced-project"}).json()
    duplicate = client.post("/api/v1/projects", json={"name": "referenced-project"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "resource_conflict"

    client.post(
        "/api/v1/datasets",
        json={"project_id": project["id"], "name": "retained-data", "version": "1"},
    )
    delete = client.delete(f"/api/v1/projects/{project['id']}")
    assert delete.status_code == 409
    assert delete.json()["error"]["code"] == "resource_conflict"
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 200


def test_register_model_and_create_test_case(client: TestClient) -> None:
    project = client.post("/api/v1/projects", json={"name": "model-project"}).json()
    model = client.post(
        "/api/v1/models",
        json={
            "project_id": project["id"],
            "name": "local-instruct",
            "provider": "local",
            "model_identifier": "example/instruct-8b",
            "version": "2026.1",
        },
    )
    assert model.status_code == 201
    assert model.json()["model_identifier"] == "example/instruct-8b"

    dataset = client.post(
        "/api/v1/datasets",
        json={"project_id": project["id"], "name": "faq", "version": "1"},
    ).json()
    test_case = client.post(
        "/api/v1/test-cases",
        json={
            "project_id": project["id"],
            "dataset_id": dataset["id"],
            "external_id": "faq-001",
            "title": "Return policy",
            "input_text": "How long do I have to return an item?",
            "expected_output": "Items may be returned within 30 days.",
        },
    )
    assert test_case.status_code == 201
    assert test_case.json()["dataset_id"] == dataset["id"]
    assert test_case.json()["metadata_json"] == {}


def test_test_case_rejects_dataset_from_another_project(client: TestClient) -> None:
    first = client.post("/api/v1/projects", json={"name": "first-project"}).json()
    second = client.post("/api/v1/projects", json={"name": "second-project"}).json()
    dataset = client.post(
        "/api/v1/datasets",
        json={"project_id": first["id"], "name": "first-data", "version": "1"},
    ).json()

    response = client.post(
        "/api/v1/test-cases",
        json={
            "project_id": second["id"],
            "dataset_id": dataset["id"],
            "title": "Mismatched project",
            "input_text": "A test input",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "dataset_project_mismatch"


def test_input_validation_and_structured_missing_resource_error(client: TestClient) -> None:
    invalid = client.post("/api/v1/projects", json={"name": ""})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"
    assert invalid.json()["error"]["details"]

    missing = client.get(f"/api/v1/projects/{uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "project_not_found"

    invalid_page = client.get("/api/v1/projects?page=0")
    assert invalid_page.status_code == 422
    assert invalid_page.json()["error"]["code"] == "validation_error"

    empty_patch = client.patch(f"/api/v1/projects/{uuid4()}", json={})
    assert empty_patch.status_code == 422
    assert empty_patch.json()["error"]["code"] == "validation_error"

    null_name = client.post("/api/v1/projects", json={"name": "non-null-name"})
    response = client.patch(f"/api/v1/projects/{null_name.json()['id']}", json={"name": None})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_evaluation_reads_return_only_persisted_records(client: TestClient) -> None:
    app = client.app
    dependency = app.dependency_overrides[get_session]
    session_generator = dependency()
    session: Session = next(session_generator)

    project = Project(name="persisted-evaluation-project")
    session.add(project)
    session.flush()
    model = RegisteredModel(
        project_id=project.id,
        name="registered-model",
        provider="local",
        model_identifier="local/model",
        version="1",
    )
    test_case = CaseEntity(
        project_id=project.id,
        title="Stored test case",
        input_text="What is the capital of France?",
        expected_output="Paris",
    )
    session.add_all([model, test_case])
    session.flush()
    run = EvaluationRun(
        project_id=project.id,
        model_id=model.id,
        status="completed",
        started_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
        configuration={"scorer_version": "manual-record"},
    )
    session.add(run)
    session.flush()
    result = ResultEntity(
        evaluation_run_id=run.id,
        test_case_id=test_case.id,
        status="completed",
        response_text="Paris",
        metrics={"exact_match": 1.0},
    )
    session.add(result)
    session.commit()

    runs = client.get("/api/v1/evaluation-runs")
    assert runs.status_code == 200
    assert runs.json()["total"] == 1
    assert runs.json()["items"][0]["id"] == str(run.id)

    results = client.get(f"/api/v1/evaluation-runs/{run.id}/results")
    assert results.status_code == 200
    assert results.json()["total"] == 1
    assert results.json()["items"][0]["metrics"] == {"exact_match": 1.0}

    empty_results = client.get(f"/api/v1/evaluation-runs/{uuid4()}/results")
    assert empty_results.status_code == 404
    session_generator.close()


def test_database_health_is_checked(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_cors_allows_configured_studio_and_chrome_extension_origins(
    client: TestClient,
) -> None:
    studio = client.options(
        "/api/v1/integrations/events",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert studio.status_code == 200
    assert studio.headers["access-control-allow-origin"] == "http://localhost:3000"

    extension = client.options(
        "/api/v1/integrations/events",
        headers={
            "Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert extension.status_code == 200
    assert (
        extension.headers["access-control-allow-origin"]
        == "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    )

    unconfigured_extension = client.options(
        "/api/v1/integrations/events",
        headers={
            "Origin": "chrome-extension://ponmlkjihgfedcbaponmlkjihgfedcba",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert "access-control-allow-origin" not in unconfigured_extension.headers
