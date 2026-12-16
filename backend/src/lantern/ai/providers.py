import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol, TypeGuard, cast
from urllib.parse import quote, urlsplit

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


def _validated_base_url(value: str, *, local_only: bool = False) -> str:
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError as exc:
        raise ServiceError(
            503,
            "ai_provider_misconfigured",
            "The configured AI provider URL is invalid.",
        ) from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ServiceError(
            503,
            "ai_provider_misconfigured",
            "The configured AI provider URL is invalid.",
        )
    is_local = hostname.casefold() in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not is_local:
        raise ServiceError(
            503,
            "ai_provider_misconfigured",
            "HTTPS is required for remote AI provider endpoints.",
        )
    if local_only and not is_local:
        raise ServiceError(
            503,
            "ai_provider_misconfigured",
            "The local AI provider must use a loopback address.",
        )
    return value.rstrip("/")


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str | None,
        timeout_seconds: int,
        local_only: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self.base_url = _validated_base_url(base_url, local_only=local_only)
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
        return _openai_result(response, self.name, model)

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


class GeminiProvider:
    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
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
        system_parts: list[dict[str, str]] = [
            {"text": message.content} for message in messages if message.role == "system"
        ]
        contents: list[dict[str, object]] = [
            {
                "role": "model" if message.role == "assistant" else "user",
                "parts": [{"text": message.content}],
            }
            for message in messages
            if message.role != "system"
        ]
        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(model, safe='')}:generateContent"
        )
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": self.api_key},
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
        return _gemini_result(response, model)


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


def _openai_result(response: httpx.Response, provider: str, model: str) -> ProviderResult:
    _provider_http_error(response, provider)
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
        provider=provider,
        model=model,
        input_tokens=_token_count(usage.get("prompt_tokens")),
        output_tokens=_token_count(usage.get("completion_tokens")),
    )


def _gemini_result(response: httpx.Response, model: str) -> ProviderResult:
    _provider_http_error(response, "gemini")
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
    candidates = body.get("candidates")
    if not _is_json_array(candidates) or not candidates or not _is_json_object(candidates[0]):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    content_value = candidates[0].get("content")
    if not _is_json_object(content_value):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    parts = content_value.get("parts")
    if not _is_json_array(parts):
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider response did not contain a message.",
        )
    text_parts: list[str] = []
    for part in parts:
        if _is_json_object(part):
            text = part.get("text")
            if isinstance(text, str):
                text_parts.append(text)
    content = "\n".join(text_parts)
    if not content.strip():
        raise ServiceError(
            502,
            "ai_provider_invalid_response",
            "The AI provider returned an empty or unsupported message.",
        )
    usage_value = body.get("usageMetadata")
    usage = usage_value if _is_json_object(usage_value) else {}
    return ProviderResult(
        content=content.strip(),
        provider="gemini",
        model=model,
        input_tokens=_token_count(usage.get("promptTokenCount")),
        output_tokens=_token_count(usage.get("candidatesTokenCount")),
    )


def provider_configuration_status(settings: Settings) -> tuple[bool, list[str], list[str]]:
    provider = settings.ai_provider
    if provider is None:
        return False, ["LANTERN_AI_PROVIDER"], []
    missing: list[str] = []
    errors: list[str] = []
    if not settings.ai_model or not settings.ai_model.strip():
        missing.append("LANTERN_AI_MODEL")
    if provider == "gemini" and (
        settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value().strip()
    ):
        missing.append("LANTERN_GEMINI_API_KEY")
    elif provider == "groq" and (
        settings.groq_api_key is None or not settings.groq_api_key.get_secret_value().strip()
    ):
        missing.append("LANTERN_GROQ_API_KEY")
    elif provider == "openai-compatible":
        if not settings.openai_compatible_base_url:
            missing.append("LANTERN_OPENAI_COMPATIBLE_BASE_URL")
        elif not _is_valid_base_url(settings.openai_compatible_base_url):
            errors.append("LANTERN_OPENAI_COMPATIBLE_BASE_URL must be a secure HTTP(S) URL.")
        if (
            settings.openai_compatible_api_key is None
            or not settings.openai_compatible_api_key.get_secret_value().strip()
        ):
            missing.append("LANTERN_OPENAI_COMPATIBLE_API_KEY")
    elif provider == "local":
        if not settings.local_api_base_url:
            missing.append("LANTERN_LOCAL_API_BASE_URL")
        elif not _is_valid_base_url(settings.local_api_base_url, local_only=True):
            errors.append("LANTERN_LOCAL_API_BASE_URL must use a loopback address.")
    return not missing and not errors, missing, errors


def _is_valid_base_url(value: str, *, local_only: bool = False) -> bool:
    try:
        _validated_base_url(value, local_only=local_only)
    except ServiceError:
        return False
    return True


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
    if settings.ai_provider == "gemini":
        assert settings.gemini_api_key is not None
        return GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            timeout_seconds=settings.ai_timeout_seconds,
        )
    if settings.ai_provider == "groq":
        assert settings.groq_api_key is not None
        return OpenAICompatibleProvider(
            name="groq",
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.groq_api_key.get_secret_value(),
            timeout_seconds=settings.ai_timeout_seconds,
        )
    if settings.ai_provider == "openai-compatible":
        assert settings.openai_compatible_base_url is not None
        assert settings.openai_compatible_api_key is not None
        return OpenAICompatibleProvider(
            name="openai-compatible",
            base_url=settings.openai_compatible_base_url,
            api_key=settings.openai_compatible_api_key.get_secret_value(),
            timeout_seconds=settings.ai_timeout_seconds,
        )
    assert settings.local_api_base_url is not None
    return OpenAICompatibleProvider(
        name="local",
        base_url=settings.local_api_base_url,
        api_key=None,
        timeout_seconds=settings.ai_timeout_seconds,
        local_only=True,
    )
