import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol, TypeGuard, cast

import httpx

from lantern.config import Settings
from lantern.errors import ServiceError

logger = logging.getLogger(__name__)

MessageRole = Literal["system", "user", "assistant"]


def _is_json_object(value: object) -> TypeGuard[dict[str, object]]:
    if not isinstance(value, dict):
        return False
    return all(isinstance(key, str) for key in cast(dict[object, object], value))


def _is_json_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


@dataclass(frozen=True)
class ProviderMessage:
    role: MessageRole
    content: str


@dataclass(frozen=True)
class ProviderResult:
    content: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class ProviderStreamChunk:
    text: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None


class ChatProvider(Protocol):
    async def complete(
        self,
        messages: list[ProviderMessage],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult: ...

    async def stream_complete(
        self,
        messages: list[ProviderMessage],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
    ) -> AsyncIterator[ProviderStreamChunk]: ...


class GroqProvider:
    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = "groq"
        self.base_url = "https://api.groq.com/openai/v1"
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def complete(
        self,
        messages: list[ProviderMessage],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ServiceError(
                503,
                "ai_provider_unavailable",
                "The configured AI provider could not be reached.",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ServiceError(
                504,
                "ai_provider_timeout",
                "The AI provider request timed out; the request was not retried.",
            ) from exc
        except httpx.RequestError as exc:
            raise ServiceError(
                502,
                "ai_provider_transport_error",
                "The AI provider request failed.",
            ) from exc
        return _groq_result(response, model)

    async def stream_complete(
        self,
        messages: list[ProviderMessage],
        *,
        model: str,
        temperature: float,
        max_output_tokens: int,
    ) -> AsyncIterator[ProviderStreamChunk]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                ) as response:
                    if not response.is_success:
                        await response.aread()
                        _provider_http_error(
                            httpx.Response(
                                response.status_code,
                                request=response.request,
                                content=response.content,
                                headers=response.headers,
                            ),
                            self.name,
                        )
                    input_tokens: int | None = None
                    output_tokens: int | None = None
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            body: object = json.loads(data)
                        except (ValueError, json.JSONDecodeError):
                            continue
                        if not _is_json_object(body):
                            continue
                        usage_value = body.get("usage")
                        if _is_json_object(usage_value):
                            input_tokens = _token_count(usage_value.get("prompt_tokens"))
                            output_tokens = _token_count(usage_value.get("completion_tokens"))
                        choices = body.get("choices")
                        if not _is_json_array(choices) or not choices:
                            continue
                        choice = choices[0]
                        if not _is_json_object(choice):
                            continue
                        delta = choice.get("delta")
                        if not _is_json_object(delta):
                            continue
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            yield ProviderStreamChunk(text=content)
                    yield ProviderStreamChunk(
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ServiceError(
                503,
                "ai_provider_unavailable",
                "The configured AI provider could not be reached.",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ServiceError(
                504,
                "ai_provider_timeout",
                "The AI provider request timed out; the request was not retried.",
            ) from exc
        except httpx.RequestError as exc:
            raise ServiceError(
                502,
                "ai_provider_transport_error",
                "The AI provider request failed.",
            ) from exc


def _provider_http_error(response: httpx.Response, provider: str) -> None:
    if response.is_success:
        return
    status_code = 429 if response.status_code == 429 else 502
    code = "ai_provider_rate_limited" if response.status_code == 429 else "ai_provider_failed"
    logger.warning(
        "AI provider request failed",
        extra={"provider": provider, "upstream_status": response.status_code},
    )
    raise ServiceError(
        status_code,
        code,
        "The AI provider rejected or failed the generation request.",
        {"upstream_status": response.status_code},
    )


def _token_count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _groq_result(response: httpx.Response, model: str) -> ProviderResult:
    _provider_http_error(response, "groq")
    try:
        body: object = response.json()
    except ValueError as exc:
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider returned an invalid response.",
        ) from exc
    if not _is_json_object(body):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    choices = body.get("choices")
    if not _is_json_array(choices) or not choices or not _is_json_object(choices[0]):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    provider_message = choices[0].get("message")
    if not _is_json_object(provider_message):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    content = provider_message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider returned an empty or unsupported message.",
        )
    usage_value = body.get("usage")
    usage = usage_value if _is_json_object(usage_value) else {}
    return ProviderResult(
        content=content.strip(),
        provider="groq",
        model=model,
        input_tokens=_token_count(usage.get("prompt_tokens")),
        output_tokens=_token_count(usage.get("completion_tokens")),
    )


def provider_configuration_status(settings: Settings) -> tuple[bool, list[str], list[str]]:
    provider = settings.ai_provider
    if provider is None:
        return False, ["LANTERN_AI_PROVIDER"], []
    missing: list[str] = []
    errors: list[str] = []
    if provider != "groq":
        errors.append("LANTERN_AI_PROVIDER must be set to groq.")
    if not settings.ai_model or not settings.ai_model.strip():
        missing.append("LANTERN_AI_MODEL")
    if provider == "groq" and (
        settings.groq_api_key is None or not settings.groq_api_key.get_secret_value().strip()
    ):
        missing.append("LANTERN_GROQ_API_KEY")
    return not missing and not errors, missing, errors


def create_provider(settings: Settings) -> ChatProvider:
    configured, missing, errors = provider_configuration_status(settings)
    if not configured:
        raise ServiceError(
            503,
            "ai_provider_not_configured" if missing else "ai_provider_misconfigured",
            "LANTERN AI generation is unavailable until provider configuration is valid.",
            {"missing_configuration": missing, "configuration_errors": errors},
        )
    assert settings.ai_provider is not None
    assert settings.ai_model is not None
    assert settings.groq_api_key is not None
    return GroqProvider(
        api_key=settings.groq_api_key.get_secret_value(),
        timeout_seconds=settings.ai_timeout_seconds,
    )
