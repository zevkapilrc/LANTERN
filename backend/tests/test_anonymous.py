from fastapi.testclient import TestClient


def _workspace(client: TestClient) -> tuple[str, str]:
    response = client.post("/api/v1/anonymous/sessions", json={})
    assert response.status_code == 201
    value = response.json()
    return value["session_id"], value["project_id"]


def test_anonymous_sessions_isolate_persistent_conversations(client: TestClient) -> None:
    first_id, first_project = _workspace(client)
    second_id, _ = _workspace(client)
    first_headers = {"X-LANTERN-Session-ID": first_id}
    second_headers = {"X-LANTERN-Session-ID": second_id}
    created = client.post(
        "/api/v1/anonymous/conversations", headers=first_headers, json={"title": "Private thread"}
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert created.json()["project_id"] == first_project
    assert client.get("/api/v1/anonymous/conversations", headers=first_headers).json()["total"] == 1
    assert (
        client.get("/api/v1/anonymous/conversations", headers=second_headers).json()["total"] == 0
    )
    assert (
        client.get(
            f"/api/v1/anonymous/conversations/{conversation_id}", headers=second_headers
        ).status_code
        == 404
    )


def test_user_authentication_routes_are_not_registered(client: TestClient) -> None:
    assert client.get("/api/v1/auth/authorize").status_code == 404
    assert client.post("/api/v1/auth/token", json={}).status_code == 404
    assert client.get("/api/v1/auth/me").status_code == 404
    assert (
        client.get(
            "/api/v1/user/projects/00000000-0000-0000-0000-000000000001/conversations"
        ).status_code
        == 404
    )


def test_anonymous_session_is_required_for_workspace_data(client: TestClient) -> None:
    assert client.get("/api/v1/anonymous/conversations").status_code == 401
    assert (
        client.get(
            "/api/v1/anonymous/assistant/capabilities",
            headers={"X-LANTERN-Session-ID": "not-a-uuid"},
        ).status_code
        == 401
    )
