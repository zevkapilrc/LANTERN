# LANTERN Python SDK

This package is an HTTP client for the authenticated integration API. It does not run
scorers locally; event submission invokes the same backend evaluation service as other
integration clients.

## Install

From the LANTERN repository root in PowerShell:

```powershell
python -m pip install -e .\sdk
```

## Configure and submit

Create a project-scoped API key with the backend CLI. Set `LANTERN_PROJECT_ID` and
`LANTERN_API_KEY` in the process environment; do not commit them.

```python
import os
from uuid import UUID

from lantern_sdk import LanternClient

with LanternClient(
    base_url="http://127.0.0.1:8000",
    project_id=UUID(os.environ["LANTERN_PROJECT_ID"]),
    api_key=os.environ["LANTERN_API_KEY"],
    timeout=10,
) as client:
    event = client.submit_event(
        input_text="What is the capital of France?",
        output_text="Paris is the capital of France.",
    )
    evaluation = client.get_evaluation(event.evaluation_run.id)
```

`submit_event()` returns typed event, run, and result models. `get_evaluation()` returns
the persisted run/results for the same run ID. Supported optional event fields are
model registration/labels, context, expected output/format, measured latency, dataset
or test-case references, metadata, and a timezone-aware timestamp. Project scope is
enforced by the backend key.

## Timeouts, retries, and errors

- The default request timeout is 10 seconds; pass `timeout` to change it.
- GET result retrieval retries connection failures, timeouts, and selected transient
  status codes up to `max_retries` (default 2, maximum 10). Numeric `Retry-After` is
  capped at five seconds.
- Event POST is never retried after a server response or an ambiguous timeout. Such a
  retry could create a second persisted event. Connection establishment failures may
  be retried because the request was not delivered.
- `LanternAPIError` exposes `status_code`, `code`, and `details`.
- `LanternTransportError.outcome_unknown` is true when a POST may have reached the
  server before timing out. Check persisted records before manually resubmitting.
- HTTPS is required except for localhost development URLs. Redirects are not followed.

The current integration API does not provide authorized batch event ingestion, dataset
uploads, evidence reports, or failure retrieval. The SDK intentionally does not invent
those methods. There is no async client yet.

## Tests

From the repository root:

```powershell
python -m pytest sdk\tests
```
