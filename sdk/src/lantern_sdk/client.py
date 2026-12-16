import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx

from lantern_sdk.errors import LanternAPIError, LanternTransportError
from lantern_sdk.models import EvaluationEventRead, IntegrationEvaluationRead

_RETRYABLE_GET_STATUSES = {408, 429, 500, 502, 503, 504}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class LanternClient:
    """Synchronous client for the currently supported project integration API."""

    def __init__(
        self,
        *,
        base_url: str,
        project_id: UUID | str,
        api_key: str,
        timeout: float = 10.0,
        max_retries: int = 2,
        retry_backoff: float = 0.25,
        api_prefix: str = "/api/v1",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be positive.")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative.")
        if max_retries > 10:
            raise ValueError("max_retries cannot exceed 10.")
        if retry_backoff < 0:
            raise ValueError("retry_backoff cannot be negative.")
        if not api_key.strip():
            raise ValueError("api_key cannot be empty.")

        parsed_url = httpx.URL(base_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.host:
            raise ValueError("base_url must be an absolute HTTP or HTTPS URL.")
        if parsed_url.username or parsed_url.password:
            raise ValueError("base_url must not contain embedded credentials.")
        if parsed_url.scheme == "http" and parsed_url.host not in _LOCAL_HOSTS:
            raise ValueError("HTTPS is required except for localhost development.")

        normalized_prefix = "/" + api_prefix.strip("/")
        if normalized_prefix == "/":
            raise ValueError("api_prefix cannot be empty.")

        self.project_id = UUID(str(project_id))
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._client = httpx.Client(
            base_url=str(parsed_url).rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )
        self._api_prefix = normalized_prefix

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "LanternClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def submit_event(
        self,
        *,
        input_text: str,
        output_text: str,
        model_id: UUID | str | None = None,
        model_name: str | None = None,
        model_version: str | None = None,
        context_text: str | None = None,
        expected_output: str | None = None,
        expected_format: str | None = None,
        latency_ms: float | None = None,
        dataset_id: UUID | str | None = None,
        test_case_id: UUID | str | None = None,
        metadata_json: dict[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> EvaluationEventRead:
        event_timestamp = timestamp or datetime.now(UTC)
        if event_timestamp.tzinfo is None or event_timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a UTC offset.")

        payload: dict[str, Any] = {
            "project_id": str(self.project_id),
            "source_type": "PYTHON_SDK",
            "input_text": input_text,
            "output_text": output_text,
            "timestamp": event_timestamp.astimezone(UTC).isoformat(),
            "metadata_json": metadata_json or {},
        }
        optional_values = {
            "model_id": model_id,
            "model_name": model_name,
            "model_version": model_version,
            "context_text": context_text,
            "expected_output": expected_output,
            "expected_format": expected_format,
            "latency_ms": latency_ms,
            "dataset_id": dataset_id,
            "test_case_id": test_case_id,
        }
        payload.update(
            {
                key: str(value) if isinstance(value, UUID) else value
                for key, value in optional_values.items()
                if value is not None
            }
        )
        response = self._request(
            "POST",
            f"{self._api_prefix}/integrations/events",
            json=payload,
        )
        return EvaluationEventRead.model_validate(response.json())

    def get_evaluation(self, run_id: UUID | str) -> IntegrationEvaluationRead:
        response = self._request(
            "GET",
            f"{self._api_prefix}/integrations/evaluations/{UUID(str(run_id))}",
        )
        return IntegrationEvaluationRead.model_validate(response.json())

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        is_read = method == "GET"
        attempt = 0
        while True:
            try:
                response = self._client.request(method, path, json=json)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if attempt < self._max_retries:
                    self._wait(attempt)
                    attempt += 1
                    continue
                raise LanternTransportError(
                    "Could not connect to the LANTERN API.",
                    outcome_unknown=False,
                ) from exc
            except httpx.TimeoutException as exc:
                if is_read and attempt < self._max_retries:
                    self._wait(attempt)
                    attempt += 1
                    continue
                raise LanternTransportError(
                    "The LANTERN API request timed out; submission outcome may be unknown."
                    if not is_read
                    else "The LANTERN API request timed out.",
                    outcome_unknown=not is_read,
                ) from exc

            if (
                is_read
                and response.status_code in _RETRYABLE_GET_STATUSES
                and attempt < self._max_retries
            ):
                self._wait(attempt, response.headers.get("Retry-After"))
                attempt += 1
                continue
            if response.is_success:
                return response
            self._raise_api_error(response)

    def _wait(self, attempt: int, retry_after: str | None = None) -> None:
        try:
            delay = (
                float(retry_after)
                if retry_after is not None
                else self._retry_backoff * (2**attempt)
            )
        except ValueError:
            delay = self._retry_backoff * (2**attempt)
        time.sleep(min(max(delay, 0.0), 5.0))

    @staticmethod
    def _raise_api_error(response: httpx.Response) -> None:
        try:
            body = response.json()
        except ValueError:
            body = {}
        error = body.get("error", {}) if isinstance(body, dict) else {}
        if not isinstance(error, dict):
            error = {}
        raise LanternAPIError(
            str(error.get("message") or f"LANTERN API request failed ({response.status_code})."),
            status_code=response.status_code,
            code=str(error.get("code") or "request_failed"),
            details=error.get("details"),
        )
