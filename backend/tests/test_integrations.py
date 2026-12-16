from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient

from lantern.api_keys import create_project_api_key, revoke_project_api_key
from lantern.db import get_session
from lantern.models import ProjectAPIKey


def create_project(client: TestClient, name: str) -> str:
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def create_key(client: TestClient, project_id: str) -> tuple[str, str]:
    dependency = client.app.dependency_overrides[get_session]
    generator = dependency()
    session = next(generator)
    key, token = create_project_api_key(session, UUID(project_id), "integration-test")
    key_id = str(key.id)
    generator.close()
    return key_id, token


def event_payload(project_id: str, **updates: object) -> dict:
    payload = {
        "project_id": project_id,
        "source_type": "PYTHON_SDK",
        "model_name": "local-assistant",
        "model_version": "v2",
        "input_text": "What is the capital of France?",
        "output_text": "Paris is the capital of France.",
        "context_text": "User-provided context about France.",
        "metadata_json": {"request_id": "req-123"},
        "timestamp": "2026-01-10T12:30:00+02:00",
    }
    payload.update(updates)
    return payload


def test_integration_event_uses_shared_evaluation_core_and_project_key(
    client: TestClient,
) -> None:
    project_id = create_project(client, "sdk-integration")
    key_id, token = create_key(client, project_id)
    response = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_id),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201
    event = response.json()
    assert event["event_id"]
    assert event["evaluation_run"]["status"] == "completed"
    assert event["evaluation_run"]["model_id"] is None
    assert len(event["results"]) == 1
    assert event["results"][0]["response_text"] == "Paris is the capital of France."
    assert len(event["results"][0]["metrics"]["scorers"]) == 6

    case = client.get(f"/api/v1/test-cases/{event['event_id']}")
    assert case.status_code == 200
    assert case.json()["source_type"] == "PYTHON_SDK"
    assert case.json()["model_name"] == "local-assistant"
    assert case.json()["model_version"] == "v2"
    assert case.json()["context_text"] == "User-provided context about France."
    assert case.json()["metadata_json"] == {"request_id": "req-123"}
    assert case.json()["occurred_at"] == "2026-01-10T10:30:00Z"

    retrieved = client.get(
        f"/api/v1/integrations/evaluations/{event['evaluation_run']['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["evaluation_run"]["id"] == event["evaluation_run"]["id"]
    assert retrieved.json()["results"] == event["results"]

    dependency = client.app.dependency_overrides[get_session]
    generator = dependency()
    session = next(generator)
    key = session.get(ProjectAPIKey, UUID(key_id))
    assert key is not None
    assert key.key_hash != token
    assert token not in key.key_hash
    generator.close()


def test_integration_event_requires_auth_and_rejects_cross_project_access(
    client: TestClient,
) -> None:
    project_a = create_project(client, "key-project-a")
    project_b = create_project(client, "key-project-b")
    _, token_a = create_key(client, project_a)

    unauthenticated = client.post("/api/v1/integrations/events", json=event_payload(project_a))
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "api_key_required"

    forbidden = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_b),
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "project_key_scope_mismatch"

    accepted = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_a),
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert accepted.status_code == 201
    _, token_b = create_key(client, project_b)
    cross_project_read = client.get(
        f"/api/v1/integrations/evaluations/{accepted.json()['evaluation_run']['id']}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert cross_project_read.status_code == 404


def test_key_revocation_and_expiry_are_enforced(client: TestClient) -> None:
    project_id = create_project(client, "revocation-project")
    key_id, token = create_key(client, project_id)

    dependency = client.app.dependency_overrides[get_session]
    generator = dependency()
    session = next(generator)
    key = session.get(ProjectAPIKey, UUID(key_id))
    assert key is not None
    key.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    generator.close()

    expired = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_id),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "expired_api_key"

    generator = dependency()
    session = next(generator)
    key, new_token = create_project_api_key(session, UUID(project_id), "revoke-test")
    key_id = key.id
    assert revoke_project_api_key(session, key_id)
    generator.close()

    revoked = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_id),
        headers={"Authorization": f"Bearer {new_token}"},
    )
    assert revoked.status_code == 401
    assert revoked.json()["error"]["code"] == "invalid_api_key"


def test_integration_event_checks_related_records_and_timestamp(client: TestClient) -> None:
    project_a = create_project(client, "reference-project-a")
    project_b = create_project(client, "reference-project-b")
    key_id, token = create_key(client, project_a)
    del key_id

    dataset_b = client.post(
        "/api/v1/datasets",
        json={"project_id": project_b, "name": "other-data", "version": "1"},
    ).json()
    wrong_dataset = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_a, dataset_id=dataset_b["id"]),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert wrong_dataset.status_code == 404
    assert wrong_dataset.json()["error"]["code"] == "dataset_not_found"

    naive_timestamp = client.post(
        "/api/v1/integrations/events",
        json=event_payload(project_a, timestamp="2026-01-10T12:30:00"),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert naive_timestamp.status_code == 422
    assert naive_timestamp.json()["error"]["code"] == "validation_error"
