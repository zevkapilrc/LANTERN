import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlparse
from uuid import UUID

from fastapi.testclient import TestClient

from lantern.api_keys import create_project_api_key
from lantern.auth import (
    CLIENT_ID,
    _rate_limiter,
    associate_project_owner,
    create_local_user,
)
from lantern.db import get_session

REDIRECT_URI = "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/"


def _session(client: TestClient):
    dependency = client.app.dependency_overrides[get_session]
    generator = dependency()
    return next(generator), generator


def _create_user(client: TestClient, email: str):
    session, generator = _session(client)
    try:
        return create_local_user(session, email, email.split("@")[0], "correct-horse-battery")
    finally:
        generator.close()


def _authorize(client: TestClient, email: str, *, password: str = "correct-horse-battery"):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    challenge = challenge.rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(32)
    response = client.get(
        "/api/v1/auth/authorize",
        params={
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        },
    )
    assert response.status_code == 200
    request_id = re.search(r'name="request_id" value="([^"]+)"', response.text)
    csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert request_id and csrf_token
    login = client.post(
        "/api/v1/auth/authorize/complete",
        content=urlencode(
            {
                "request_id": request_id.group(1),
                "csrf_token": csrf_token.group(1),
                "email": email,
                "password": password,
            }
        ),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    return login, verifier, state


def _exchange(client: TestClient, code: str, verifier: str):
    return client.post(
        "/api/v1/auth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "code": code,
            "code_verifier": verifier,
        },
    )


def _authenticate(client: TestClient, email: str) -> dict[str, str]:
    login, verifier, state = _authorize(client, email)
    assert login.status_code == 303
    location = urlparse(login.headers["location"])
    query = parse_qs(location.query)
    assert query["state"] == [state]
    tokens = _exchange(client, query["code"][0], verifier)
    assert tokens.status_code == 200
    return tokens.json()


def test_authorization_code_pkce_and_refresh_rotation(client: TestClient) -> None:
    _rate_limiter.reset()
    user = _create_user(client, "pkce@example.test")
    login, verifier, state = _authorize(client, user.email, password="wrong-password")
    assert login.status_code == 401
    assert login.json()["error"]["code"] == "invalid_credentials"

    login, verifier, state = _authorize(client, user.email)
    assert login.status_code == 303
    location = urlparse(login.headers["location"])
    query = parse_qs(location.query)
    assert query["state"] == [state]

    tokens = _exchange(client, query["code"][0], verifier)
    assert tokens.status_code == 200
    token_data = tokens.json()
    assert token_data["user"]["email"] == user.email
    assert token_data["access_token"].startswith("lnt_access_")
    assert token_data["refresh_token"].startswith("lnt_refresh_")
    assert client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    ).json()["id"] == str(user.id)

    replay = _exchange(client, query["code"][0], verifier)
    assert replay.status_code == 400
    assert replay.json()["error"]["code"] == "invalid_oauth_request"

    refreshed = client.post(
        "/api/v1/auth/token",
        json={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": token_data["refresh_token"],
        },
    )
    assert refreshed.status_code == 200
    new_tokens = refreshed.json()
    assert new_tokens["refresh_token"] != token_data["refresh_token"]

    reused = client.post(
        "/api/v1/auth/token",
        json={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": token_data["refresh_token"],
        },
    )
    assert reused.status_code == 401
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
        ).status_code
        == 401
    )


def test_pkce_redirect_allowlist_and_rate_limit(client: TestClient, monkeypatch) -> None:
    _rate_limiter.reset()
    unapproved = client.get(
        "/api/v1/auth/authorize",
        params={
            "client_id": CLIENT_ID,
            "redirect_uri": "https://attacker.example/callback",
            "response_type": "code",
            "code_challenge": "A" * 43,
            "code_challenge_method": "S256",
            "state": "0123456789abcdef",
        },
    )
    assert unapproved.status_code == 400
    assert unapproved.json()["error"]["code"] == "invalid_oauth_request"

    _rate_limiter.reset()
    monkeypatch.setenv("LANTERN_AUTH_RATE_LIMIT_ATTEMPTS", "1")
    from lantern.config import get_settings

    get_settings.cache_clear()
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "code_challenge": "A" * 43,
        "code_challenge_method": "S256",
        "state": "0123456789abcdef",
    }
    assert client.get("/api/v1/auth/authorize", params=params).status_code == 200
    limited = client.get("/api/v1/auth/authorize", params=params)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "authentication_rate_limited"


def test_user_conversations_are_owner_scoped_and_hidden_from_project_keys(
    client: TestClient,
) -> None:
    _rate_limiter.reset()
    user_a = _create_user(client, "owner-a@example.test")
    user_b = _create_user(client, "owner-b@example.test")
    project = client.post("/api/v1/projects", json={"name": "private-project"}).json()
    session, generator = _session(client)
    try:
        _, project_key = create_project_api_key(
            session, UUID(project["id"]), "legacy-conversation-access"
        )
    finally:
        generator.close()
    project_key_headers = {"Authorization": f"Bearer {project_key}"}
    legacy = client.post(
        "/api/v1/integrations/conversations",
        json={"title": "Legacy conversation"},
        headers=project_key_headers,
    )
    assert legacy.status_code == 201

    session, generator = _session(client)
    try:
        associate_project_owner(session, UUID(project["id"]), user_a.email)
    finally:
        generator.close()

    tokens_a = _authenticate(client, user_a.email)
    tokens_b = _authenticate(client, user_b.email)
    headers_a = {"Authorization": f"Bearer {tokens_a['access_token']}"}
    headers_b = {"Authorization": f"Bearer {tokens_b['access_token']}"}
    project_url = f"/api/v1/user/projects/{project['id']}/conversations"

    unauthenticated = client.get(project_url)
    assert unauthenticated.status_code == 401

    created = client.post(project_url, json={"title": "Private notes"}, headers=headers_a)
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    hidden_project = client.get(project_url, headers=headers_b)
    assert hidden_project.status_code == 404
    hidden_conversation = client.get(f"{project_url}/{conversation_id}", headers=headers_b)
    assert hidden_conversation.status_code == 404

    session, generator = _session(client)
    try:
        _, project_key = create_project_api_key(
            session, UUID(project["id"]), "legacy-conversation-access"
        )
    finally:
        generator.close()
    project_key_headers = {"Authorization": f"Bearer {project_key}"}
    project_key_conversations = client.get(
        "/api/v1/integrations/conversations",
        headers=project_key_headers,
    )
    assert project_key_conversations.status_code == 200
    assert project_key_conversations.json()["total"] == 0
    assert (
        client.get(
            f"/api/v1/integrations/conversations/{conversation_id}",
            headers=project_key_headers,
        ).status_code
        == 404
    )

    private_history = client.get(project_url, headers=headers_a)
    assert private_history.status_code == 200
    assert private_history.json()["total"] == 2
    assert legacy.json()["id"] in {item["id"] for item in private_history.json()["items"]}

    messages = client.post(
        f"{project_url}/{conversation_id}/messages",
        json={"content": "Only the owner can see this."},
        headers=headers_a,
    )
    assert messages.status_code == 201
    assert (
        client.get(
            f"{project_url}/{conversation_id}/messages",
            headers=headers_b,
        ).status_code
        == 404
    )


def test_password_hash_is_not_stored_as_plaintext(client: TestClient) -> None:
    user = _create_user(client, "hash@example.test")
    assert user.password_hash is not None
    assert user.password_hash.startswith("scrypt$")
    assert "correct-horse-battery" not in user.password_hash
