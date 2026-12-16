from uuid import UUID

from fastapi.testclient import TestClient

from lantern.api_keys import create_project_api_key
from lantern.db import get_session


def create_project(client: TestClient, name: str) -> str:
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def create_key(client: TestClient, project_id: str) -> str:
    dependency = client.app.dependency_overrides[get_session]
    generator = dependency()
    session = next(generator)
    _, token = create_project_api_key(session, UUID(project_id), "conversation-test")
    generator.close()
    return token


def test_conversation_messages_persist_and_are_project_scoped(client: TestClient) -> None:
    project_a = create_project(client, "conversation-project-a")
    project_b = create_project(client, "conversation-project-b")
    token_a = create_key(client, project_a)
    token_b = create_key(client, project_b)
    auth_a = {"Authorization": f"Bearer {token_a}"}
    auth_b = {"Authorization": f"Bearer {token_b}"}

    created = client.post(
        "/api/v1/integrations/conversations",
        json={"title": "Browser research"},
        headers=auth_a,
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert created.json()["project_id"] == project_a

    appended = client.post(
        f"/api/v1/integrations/conversations/{conversation_id}/messages",
        json={"content": "Compare the selected sources."},
        headers=auth_a,
    )
    assert appended.status_code == 201
    assert appended.json()["role"] == "user"
    assert appended.json()["content"] == "Compare the selected sources."

    restored = client.get(
        f"/api/v1/integrations/conversations/{conversation_id}/messages",
        headers=auth_a,
    )
    assert restored.status_code == 200
    assert restored.json()["total"] == 1
    assert restored.json()["items"][0]["id"] == appended.json()["id"]

    assert client.get("/api/v1/integrations/conversations", headers=auth_b).json()["total"] == 0
    hidden = client.get(f"/api/v1/integrations/conversations/{conversation_id}", headers=auth_b)
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "conversation_not_found"


def test_conversation_crud_validation_and_message_deletion(client: TestClient) -> None:
    project_id = create_project(client, "conversation-crud")
    token = create_key(client, project_id)
    headers = {"Authorization": f"Bearer {token}"}

    unauthenticated = client.get("/api/v1/integrations/conversations")
    assert unauthenticated.status_code == 401

    blank_title = client.post(
        "/api/v1/integrations/conversations",
        json={"title": "   "},
        headers=headers,
    )
    assert blank_title.status_code == 422

    created = client.post(
        "/api/v1/integrations/conversations",
        json={"title": "  Initial title  "},
        headers=headers,
    )
    assert created.status_code == 201
    assert created.json()["title"] == "Initial title"
    conversation_id = created.json()["id"]

    renamed = client.patch(
        f"/api/v1/integrations/conversations/{conversation_id}",
        json={"title": "Renamed"},
        headers=headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Renamed"

    empty_message = client.post(
        f"/api/v1/integrations/conversations/{conversation_id}/messages",
        json={"content": "  "},
        headers=headers,
    )
    assert empty_message.status_code == 422

    assistant_message = client.post(
        f"/api/v1/integrations/conversations/{conversation_id}/messages",
        json={"content": "A generated answer", "role": "assistant"},
        headers=headers,
    )
    assert assistant_message.status_code == 422

    appended = client.post(
        f"/api/v1/integrations/conversations/{conversation_id}/messages",
        json={"content": "A user prompt"},
        headers=headers,
    )
    assert appended.status_code == 201

    deleted = client.delete(
        f"/api/v1/integrations/conversations/{conversation_id}", headers=headers
    )
    assert deleted.status_code == 204
    assert (
        client.get(
            f"/api/v1/integrations/conversations/{conversation_id}/messages",
            headers=headers,
        ).status_code
        == 404
    )
