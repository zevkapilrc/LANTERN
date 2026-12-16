import json
from datetime import datetime
from uuid import UUID

import httpx
import pytest

from lantern_sdk import LanternAPIError, LanternClient, LanternTransportError

PROJECT_ID = "ab6e7bf4-0876-4cc4-8a57-3deaf9d334e7"
RUN_ID = "75447760-9356-4589-9b83-278f4a61a0a9"
EVENT_ID = "61f55b3a-668b-4c67-bd2d-afd14796ebeb"
RESULT_ID = "8f13e2d4-85e9-4bf8-ae34-8d35a09f69ad"
CASE_ID = "3a58e0cb-9f4f-4f4d-bd83-94a17657d828"


def event_response() -> dict:
    return {
        "event_id": EVENT_ID,
        "evaluation_run": {
            "id": RUN_ID,
            "project_id": PROJECT_ID,
            "model_id": None,
            "dataset_id": None,
            "status": "completed",
            "started_at": "2026-01-10T10:30:00Z",
            "completed_at": "2026-01-10T10:30:01Z",
            "configuration": {"runner_version": "1.0.0"},
            "created_at": "2026-01-10T10:30:00Z",
            "updated_at": "2026-01-10T10:30:01Z",
        },
        "results": [
            {
                "id": RESULT_ID,
                "evaluation_run_id": RUN_ID,
                "test_case_id": CASE_ID,
                "status": "completed",
                "response_text": "The answer.",
                "metrics": {
                    "scorers": [
                        {
                            "scorer_name": "relevance",
                            "scorer_version": "1.0.0",
                            "kind": "deterministic",
                            "unit": "input_term_coverage",
                            "score": 1.0,
                            "status": "scored",
                            "explanation": "Lexical proxy.",
                            "evaluation_metadata": {},
                            "error_state": None,
                        }
                    ]
                },
                "created_at": "2026-01-10T10:30:01Z",
                "updated_at": "2026-01-10T10:30:01Z",
            }
        ],
    }


def integration_read() -> dict:
    body = event_response()
    return {"evaluation_run": body["evaluation_run"], "results": body["results"]}


def client_for(handler, **kwargs) -> LanternClient:
    return LanternClient(
        base_url="http://127.0.0.1:8000",
        project_id=PROJECT_ID,
        api_key="lntr-test-token",
        retry_backoff=0,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def test_submit_event_uses_project_auth_and_returns_typed_persisted_result() -> None:
    observed = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["request"] = request
        return httpx.Response(201, json=event_response())

    with client_for(handler) as client:
        result = client.submit_event(input_text="Question", output_text="The answer.")

    request = observed["request"]
    body = json.loads(request.content)
    assert str(request.url) == "http://127.0.0.1:8000/api/v1/integrations/events"
    assert request.headers["Authorization"] == "Bearer lntr-test-token"
    assert body["project_id"] == PROJECT_ID
    assert body["source_type"] == "PYTHON_SDK"
    assert result.event_id == UUID(EVENT_ID)
    assert result.evaluation_run.id == UUID(RUN_ID)
    assert result.results[0].metrics["scorers"][0].score == 1.0


def test_get_evaluation_retries_transient_get_and_returns_same_run_id() -> None:
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        if request_count == 1:
            return httpx.Response(503, json={"error": {"code": "unavailable"}})
        return httpx.Response(200, json=integration_read())

    with client_for(handler, max_retries=1) as client:
        result = client.get_evaluation(RUN_ID)

    assert request_count == 2
    assert result.evaluation_run.id == UUID(RUN_ID)
    assert result.results[0].id == UUID(RESULT_ID)


def test_submission_does_not_retry_server_errors_to_avoid_duplicate_events() -> None:
    request_count = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(
            503,
            json={"error": {"code": "temporary", "message": "Try later."}},
        )

    with client_for(handler, max_retries=3) as client:
        with pytest.raises(LanternAPIError) as raised:
            client.submit_event(input_text="Question", output_text="Answer")

    assert request_count == 1
    assert raised.value.status_code == 503
    assert raised.value.code == "temporary"


def test_submission_retries_connection_failure_and_does_not_retry_ambiguous_timeout() -> None:
    connection_attempts = 0

    def connect_once(request: httpx.Request) -> httpx.Response:
        nonlocal connection_attempts
        connection_attempts += 1
        if connection_attempts == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(201, json=event_response())

    with client_for(connect_once, max_retries=1) as client:
        result = client.submit_event(input_text="Question", output_text="Answer")
    assert connection_attempts == 2
    assert result.evaluation_run.id == UUID(RUN_ID)

    timeout_attempts = 0

    def time_out(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_attempts
        timeout_attempts += 1
        raise httpx.ReadTimeout("response timed out", request=request)

    with client_for(time_out, max_retries=3) as client:
        with pytest.raises(LanternTransportError) as raised:
            client.submit_event(input_text="Question", output_text="Answer")
    assert timeout_attempts == 1
    assert raised.value.outcome_unknown


def test_client_requires_https_for_non_local_hosts_and_aware_timestamps() -> None:
    with pytest.raises(ValueError, match="HTTPS is required"):
        LanternClient(
            base_url="http://lantern.example",
            project_id=PROJECT_ID,
            api_key="lntr-test-token",
        )

    with client_for(lambda request: httpx.Response(201, json=event_response())) as client:
        with pytest.raises(ValueError, match="UTC offset"):
            client.submit_event(
                input_text="Question",
                output_text="Answer",
                timestamp=datetime(2026, 1, 1),
            )
