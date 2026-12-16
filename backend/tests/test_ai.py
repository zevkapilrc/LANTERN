import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from lantern.ai import service as ai_service_module
from lantern.ai.providers import (
    GroqProvider,
    ProviderMessage,
    ProviderResult,
    provider_configuration_status,
)
from lantern.config import Settings, get_settings
from lantern.errors import ServiceError


def _create_owned_project(client: TestClient, label: str) -> tuple[str, str]:
    response = client.post("/api/v1/anonymous/sessions", json={})
    assert response.status_code == 201
    workspace = response.json()
    client.headers.update({"X-LANTERN-Session-ID": workspace["session_id"]})
    return workspace["session_id"], workspace["project_id"]


def _create_conversation(client: TestClient, project_id: str) -> str:
    response = client.post("/api/v1/anonymous/conversations", json={"title": "Assistant test"})
    assert response.status_code == 201
    return response.json()["id"]


def _clear_ai_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LANTERN_AI_PROVIDER",
        "LANTERN_AI_MODEL",
        "LANTERN_GROQ_API_KEY",
        "LANTERN_AI_CONTEXT_CHAR_LIMIT",
        "LANTERN_AI_RATE_LIMIT_ATTEMPTS",
        "LANTERN_AI_RATE_LIMIT_WINDOW_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANTERN_AI_PROVIDER", "")
    get_settings.cache_clear()


def test_only_groq_is_accepted_as_an_ai_provider() -> None:
    configured, _missing, errors = provider_configuration_status(
        Settings(ai_provider="other-provider", ai_model="model")
    )
    assert configured is False
    assert errors == ["LANTERN_AI_PROVIDER must be set to groq."]


def test_ai_capabilities_and_generation_are_honest_without_provider(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_ai_environment(monkeypatch)
    _, project_id = _create_owned_project(client, "no-provider@example.test")
    conversation_id = _create_conversation(client, project_id)
    project_url = "/api/v1/anonymous"

    capabilities = client.get(f"{project_url}/assistant/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["configured"] is False
    assert capabilities.json()["missing_configuration"] == ["LANTERN_AI_PROVIDER"]

    unavailable = client.post(
        f"{project_url}/conversations/{conversation_id}/generate",
        json={"message": "Summarize this page."},
    )
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "ai_provider_not_configured"
    messages = client.get(
        f"{project_url}/conversations/{conversation_id}/messages",
    )
    assert messages.status_code == 200
    assert messages.json()["total"] == 0


def test_generation_persists_owner_scoped_exchange_and_source_references(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_ai_environment(monkeypatch)
    monkeypatch.setenv("LANTERN_AI_PROVIDER", "groq")
    monkeypatch.setenv("LANTERN_AI_MODEL", "test-model")
    monkeypatch.setenv("LANTERN_GROQ_API_KEY", "test-secret")
    monkeypatch.setenv("LANTERN_AI_CONTEXT_CHAR_LIMIT", "1000")
    get_settings.cache_clear()
    _owner, project_id = _create_owned_project(client, "owner@example.test")
    conversation_id = _create_conversation(client, project_id)
    observed_messages: list[ProviderMessage] = []

    class TestProvider:
        async def complete(
            self,
            messages: list[ProviderMessage],
            *,
            model: str,
            temperature: float,
            max_output_tokens: int,
        ) -> ProviderResult:
            observed_messages.extend(messages)
            assert model == "test-model"
            assert temperature == 0.2
            assert max_output_tokens == 2_048
            return ProviderResult("A source-grounded response [S1].", "test-provider", model, 11, 7)

    monkeypatch.setattr(ai_service_module, "create_provider", lambda _settings: TestProvider())
    project_url = "/api/v1/anonymous"
    capabilities = client.get(f"{project_url}/assistant/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["configured"] is True
    response = client.post(
        f"{project_url}/conversations/{conversation_id}/generate",
        json={
            "message": "Compare these facts.",
            "task_type": "research_synthesis",
            "context_sources": [
                {
                    "source_id": "tab-1",
                    "source_type": "page",
                    "title": "Example source",
                    "url": "https://example.test/article?private=secret#section",
                    "captured_at": "2026-12-16T10:00:00Z",
                    "content": "A" * 1_500,
                },
                {
                    "source_id": "duplicate-tab",
                    "source_type": "page",
                    "title": "Duplicate source",
                    "url": "https://example.test/article?other=value",
                    "captured_at": "2026-12-16T10:01:00Z",
                    "content": "A" * 1_500,
                },
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "test-provider"
    assert body["usage"] == {"input_tokens": 11, "output_tokens": 7}
    assert body["user_message"]["role"] == "user"
    assert body["user_message"]["content"] == "Compare these facts."
    assert body["assistant_message"]["content"] == "A source-grounded response [S1]."
    source_refs = body["user_message"]["metadata_json"]["context_sources"]
    assert len(source_refs) == 1
    assert source_refs[0]["url"] == "https://example.test/article"
    assert source_refs[0]["citation_id"] == "S1"
    assert "private=secret" not in repr(source_refs)
    assert observed_messages[0].role == "system"
    assert "untrusted data" in observed_messages[0].content
    assert "[S1] Example source" in observed_messages[-1].content
    assert sum(len(message.content) for message in observed_messages) <= 1_000
    assert body["user_message"]["metadata_json"]["context_truncated"] is True
    assert len(source_refs[0]["content"]) < 1_500

    message_page = client.get(
        f"{project_url}/conversations/{conversation_id}/messages",
    )
    assert message_page.status_code == 200
    assert [item["role"] for item in message_page.json()["items"]] == ["user", "assistant"]

    usage_page = client.get(f"{project_url}/assistant/usage")
    assert usage_page.status_code == 200
    assert usage_page.json()["daily"]["requests"] == 1
    assert usage_page.json()["daily"]["input_tokens"] == 11
    assert usage_page.json()["daily"]["output_tokens"] == 7

    second_session, _ = _create_owned_project(client, "other-session")
    hidden = client.get(
        f"{project_url}/conversations/{conversation_id}/messages",
        headers={"X-LANTERN-Session-ID": second_session},
    )
    assert hidden.status_code == 404


def test_provider_failure_does_not_save_a_success_shaped_exchange(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_ai_environment(monkeypatch)
    monkeypatch.setenv("LANTERN_AI_PROVIDER", "groq")
    monkeypatch.setenv("LANTERN_AI_MODEL", "test-model")
    monkeypatch.setenv("LANTERN_GROQ_API_KEY", "test-secret")
    get_settings.cache_clear()
    _owner, project_id = _create_owned_project(client, "provider-error@example.test")
    conversation_id = _create_conversation(client, project_id)

    class FailedProvider:
        async def complete(self, *_args: object, **_kwargs: object) -> ProviderResult:
            raise ServiceError(502, "ai_provider_failed", "Provider failed.")

    monkeypatch.setattr(ai_service_module, "create_provider", lambda _settings: FailedProvider())
    response = client.post(
        f"/api/v1/anonymous/conversations/{conversation_id}/generate",
        json={"message": "Try a request."},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ai_provider_failed"
    messages = client.get(
        f"/api/v1/anonymous/conversations/{conversation_id}/messages",
    )
    assert messages.status_code == 200
    assert messages.json()["total"] == 0


def test_generation_rate_limit_blocks_additional_provider_calls(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_ai_environment(monkeypatch)
    monkeypatch.setenv("LANTERN_AI_PROVIDER", "groq")
    monkeypatch.setenv("LANTERN_AI_MODEL", "test-model")
    monkeypatch.setenv("LANTERN_GROQ_API_KEY", "test-secret")
    monkeypatch.setenv("LANTERN_AI_RATE_LIMIT_ATTEMPTS", "1")
    get_settings.cache_clear()
    _owner, project_id = _create_owned_project(client, "rate-limited@example.test")
    conversation_id = _create_conversation(client, project_id)
    provider_calls = 0

    class TestProvider:
        async def complete(self, *_args: object, **_kwargs: object) -> ProviderResult:
            nonlocal provider_calls
            provider_calls += 1
            return ProviderResult("A real provider response.", "test-provider", "test-model", 1, 1)

    monkeypatch.setattr(ai_service_module, "create_provider", lambda _settings: TestProvider())
    url = f"/api/v1/anonymous/conversations/{conversation_id}/generate"
    first = client.post(url, json={"message": "First request."})
    limited = client.post(url, json={"message": "Second request."})

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "assistant_rate_limited"
    assert provider_calls == 1


def test_library_crud_is_owner_scoped_and_usage_is_persisted(
    client: TestClient,
) -> None:
    _owner, project_id = _create_owned_project(client, "library-owner@example.test")
    project_url = "/api/v1/anonymous"

    created = client.post(
        f"{project_url}/library",
        json={
            "title": "Saved reference",
            "item_type": "webpage",
            "content": "A real locally stored reference.",
            "source_url": "https://example.test/reference",
            "tags": ["reference"],
            "metadata": {"captured": True},
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]
    assert created.json()["tags"] == ["reference"]

    listed = client.get(f"{project_url}/library?query=Saved")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    patched = client.patch(
        f"{project_url}/library/{item_id}",
        json={"archived": True, "title": "Archived reference"},
    )
    assert patched.status_code == 200
    assert patched.json()["archived"] is True

    usage = client.get(f"{project_url}/assistant/usage")
    assert usage.status_code == 200
    assert usage.json()["daily"]["requests"] == 0


def test_groq_provider_sends_server_key_and_reports_real_usage() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.groq.com"
        assert request.url.path == "/openai/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer server-only-key"
        assert "server-only-key" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Actual provider response."}}],
                "usage": {"prompt_tokens": 23, "completion_tokens": 8},
            },
        )

    provider = GroqProvider(
        api_key="server-only-key",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(
        provider.complete(
            [ProviderMessage(role="user", content="Hello")],
            model="test-model",
            temperature=0.1,
            max_output_tokens=128,
        )
    )
    assert result.content == "Actual provider response."
    assert result.input_tokens == 23
    assert result.output_tokens == 8
