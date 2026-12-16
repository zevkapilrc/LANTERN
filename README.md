<p align="center">
  <img src="extension/assets/lantern-logo-512.png" alt="LANTERN" width="160" height="160">
</p>

# LANTERN

LANTERN (Language-Agnostic Reliability Testing & Evaluation for Neural Systems) is a
local-first research platform for evaluating and improving LLM and RAG applications.

This repository contains the backend foundation and a local evaluation engine for
persisted AI input/output records. Evidence verification, adaptive test selection,
failure/drift analysis, and the product frontend remain later phases.

## Backend setup (Windows PowerShell)

Python 3.11 or newer is required. From the repository root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
alembic upgrade head
uvicorn lantern.main:app --app-dir backend\src --reload
```

The API is available at `http://127.0.0.1:8000`; interactive API documentation is at
`http://127.0.0.1:8000/docs`. Check `http://127.0.0.1:8000/health` for database-backed
health status.

Run tests and lint:

```powershell
python -m pytest
python -m ruff check .
```

To create a migration after changing SQLAlchemy models:

```powershell
alembic revision --autogenerate -m "describe schema change"
alembic upgrade head
```

## Import and evaluate local records

The evaluation runner works on recorded `input`/`output` pairs and never calls an LLM.
After starting the API and applying migrations:

```powershell
$project = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/projects" `
  -Method Post -ContentType "application/json" -Body '{"name":"local-evaluation"}'
$datasetBody = @{
  project_id = $project.id
  name = "synthetic-support-records"
  version = "1"
} | ConvertTo-Json
$dataset = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/datasets" `
  -Method Post -ContentType "application/json" -Body $datasetBody
$records = [System.IO.File]::ReadAllBytes("backend\examples\synthetic_records.jsonl")
$ingestion = Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/api/v1/datasets/$($dataset.id)/ingest?format=jsonl" `
  -Method Post -ContentType "application/x-ndjson" -Body $records
$runBody = @{ dataset_id = $dataset.id } | ConvertTo-Json
$run = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/evaluation-runs" `
  -Method Post -ContentType "application/json" -Body $runBody
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/evaluation-runs/$($run.id)/results"
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/evaluation-runs/$($run.id)/summary"
```

Inspect `GET /api/v1/scorers` for each scorer's version and input/output schemas.
Evaluation results and summaries are persisted in SQLite. Imported source files are
stored content-addressed beneath `artifacts\datasets\`; `.gitignore` excludes local
artifacts. The example records are synthetic and are not benchmark evidence.

## Project-scoped integration keys

After applying migrations and creating a project, provision an API key from the local
machine that has database access. The raw key is printed once and is not stored:

```powershell
py -m lantern.cli create-project-key --project-id $project.id --name "local-sdk"
# Optional expiry: add --expires-in-days 90
```

Send the key as `Authorization: Bearer <key>` to the authenticated integration
endpoints:

- `POST /api/v1/integrations/events` validates the project scope, stores an event, and
  runs the registered local evaluation scorers.
- `GET /api/v1/integrations/evaluations/{run_id}` returns the persisted run and its
  stored results only when the key belongs to that run's project.

Revoke a key with
`py -m lantern.cli revoke-project-key --key-id <key-id>`. Keys are project-scoped,
hashed at rest, and can have an expiry. Existing project/dataset CRUD and evaluation
routes remain unchanged and are not authenticated by this integration-key increment.

## Browser extension (Chrome and Edge)

The shared Chromium Manifest V3 extension provides a compact popup and persistent
side panel. It preserves evaluation workflows and adds owner-scoped conversations,
user-controlled page sources, and optional AI response generation through a
server-configured provider. Live Tavily search remains credential-dependent, Studio
does not exist, and provider citations are not independently verified.

The popup and side panel use `prefers-color-scheme` and follow the browser's light or
dark theme automatically. No extension theme preference overrides the browser setting.

From PowerShell:

```powershell
Set-Location extension
npm install
npm test
```

`npm test` rebuilds and replaces the standard `extension\build\chrome` and
`extension\build\edge` folders. To create isolated packages without replacing those
builds, run `npm run build:chrome:safe` or `npm run build:edge:safe`, then load the
printed `extension\build\chrome-safe-*` or `extension\build\edge-safe-*` folder. In
Chrome, open `chrome://extensions`; in Edge, open
`edge://extensions`. Enable Developer mode and choose **Load unpacked** using the
corresponding browser build folder. Configure the local backend URL, project ID, and
project key in the popup or side-panel settings. The key remains in browser-session
storage and clears when the browser session ends. Previously stored extension-local
settings are moved into session storage when the extension UI next loads.

The toolbar popup preserves quick manual or selected-text evaluation and opens the
side panel. In the side panel, **Capture page** and **Collect selected tabs** are
explicit actions. Review, edit, refresh, or remove each captured source before
including it in an AI request. The context-sharing checkbox must be selected for page
sources and notes to be transmitted; the typed question is sent when **Ask LANTERN** is
used. Source URLs omit query strings and fragments. Browser-internal pages and pages
blocked by browser permissions fall back to manual entry. See
[extension/README.md](extension/README.md) for browser builds, installation, permission
behavior, and current capability limits.

The extension requires `activeTab`, `identity`, `scripting`, `storage`, and `sidePanel`.
The `tabs` permission and page origins are optional: the side panel asks to list tabs
only after user action and asks for page access only for checked tabs. It injects no
persistent content script. Edge 159 loaded the extension and its backend health check
succeeded; PKCE sign-in failed with “Authorization page could not be loaded.” Chrome
runtime behavior remains unverified.

## Conversation and authentication foundation

The backend provides project-key legacy conversation routes and owner-scoped
first-party user routes. PKCE authentication is available at `/api/v1/auth/*`;
signed-in users use `/api/v1/auth/me/projects` and
`/api/v1/user/projects/{project_id}/conversations`. The CLI provisions accounts and
explicitly associates projects. User tokens are opaque, hashed at rest,
refresh-rotated, and held in extension session storage.

Authenticated assistant routes expose provider configuration status at
`GET /api/v1/user/projects/{project_id}/assistant/capabilities` and generation at
`POST /api/v1/user/projects/{project_id}/conversations/{conversation_id}/generate`.
Generation is disabled when no valid LANTERN provider is configured. A real provider
response and its user prompt are persisted together only after a successful response;
provider-reported token counts are stored only when supplied. Requests are owner- and
project-scoped, bounded by a configurable context character limit, and rate-limited per
user per process. Groq SSE streaming is supported for real provider output. Persistent
daily/monthly request and token counters are implemented, but provider cost calculation
and shared cross-worker quotas remain separate deployment concerns. Tavily search requires
a server-only credential. Existing project/dataset/evaluation CRUD
routes remain outside first-party user authorization.

Provider configuration uses server-only environment variables. No provider is
configured by default, so AI generation remains unavailable until an operator
explicitly configures one. A local OpenAI-compatible endpoint can be configured, for
example:

```powershell
$env:LANTERN_AI_PROVIDER = "local"
$env:LANTERN_AI_MODEL = "<installed-local-model>"
$env:LANTERN_LOCAL_API_BASE_URL = "http://127.0.0.1:11434/v1"
uvicorn lantern.main:app --app-dir backend\src --reload
```

For Gemini, Groq, or a remote OpenAI-compatible provider, configure
`LANTERN_AI_PROVIDER`, `LANTERN_AI_MODEL`, and the matching `LANTERN_GEMINI_API_KEY`,
`LANTERN_GROQ_API_KEY`, or `LANTERN_OPENAI_COMPATIBLE_API_KEY` /
`LANTERN_OPENAI_COMPATIBLE_BASE_URL` in the server's environment or ignored local
`.env` file. Remote endpoints require HTTPS. Never put provider credentials in the
extension. `LANTERN_AI_TIMEOUT_SECONDS`, `LANTERN_AI_MAX_OUTPUT_TOKENS`,
`LANTERN_AI_CONTEXT_CHAR_LIMIT`, `LANTERN_AI_RATE_LIMIT_ATTEMPTS`, and
`LANTERN_AI_RATE_LIMIT_WINDOW_SECONDS` set request limits. The in-memory rate limit is
per process and is not a shared production quota.

Tavily routes and persistent search history are implemented, but live search remains
disabled until `LANTERN_TAVILY_API_KEY` is configured. Ordinary assistant requests never
trigger web search. Authorization for existing project/dataset/evaluation CRUD routes
remains a separate deployment-security limitation.

The side panel can list and explicitly capture up to five selected web tabs after
optional `tabs` and per-origin host permissions are granted. Captured text remains
editable and source-labeled; no cross-tab synthesis or AI analysis is available yet.

For cross-origin requests, add the exact extension origin shown by the browser (for example
`chrome-extension://<extension-id>`) to the JSON array in `LANTERN_CORS_ORIGINS` in
`.env`, then restart the backend. Do not allow every extension origin.

## Python SDK (current API scope)

The installable `sdk` package supports authenticated single-event submission and
project-scoped retrieval of its persisted evaluation. From the repository root:

```powershell
python -m pip install -e .\sdk
```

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
    saved = client.get_evaluation(event.evaluation_run.id)
    print(saved.evaluation_run.id, len(saved.results))
```

Use HTTPS outside localhost. Safe GET retries are bounded and honor numeric
`Retry-After` values. Event submissions are not retried after server responses or
ambiguous timeouts, to avoid silently creating duplicate records; connection failures
before request delivery may be retried. See [sdk/README.md](sdk/README.md) for the
supported contracts and error behavior. Batch/dataset upload, evidence, and failure
retrieval are not yet exposed by the backend integration API and are not represented
as SDK features.

Configuration is read from `LANTERN_*` environment variables or a local `.env` file.
The default SQLite database is created under `data\lantern.db`; local artifacts are
configured under `artifacts\`. Neither is committed.

See [docs/architecture.md](docs/architecture.md) for boundaries, persistence rules,
and current API scope. See [docs/COMPLETION_TRACKER.md](docs/COMPLETION_TRACKER.md)
for the audited feature inventory, phase status, verification record, known limits,
and next actions.
#   L A N T E R N  
 