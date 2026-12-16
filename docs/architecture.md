# Backend architecture

LANTERN is a modular monolith. One FastAPI process hosts versioned HTTP routes; domain
services enforce business rules; repositories isolate SQLAlchemy persistence; and
SQLAlchemy models describe durable entities. There are no separate services or
evaluation workers in this phase.

## Package boundaries

- `lantern.api`: HTTP routing, pagination, and API error translation.
- `lantern.services`: use-case and cross-entity validation.
- `lantern.repositories`: database queries and persistence operations.
- `lantern.models`: SQLAlchemy entities and portable UTC timestamp handling.
- `lantern.schemas`: validated Pydantic request and response contracts.
- `lantern.db` / `lantern.config`: connection lifecycle and environment configuration.

Alembic owns schema creation and upgrades. The application does not create tables at
startup. SQLite foreign-key enforcement is enabled for every connection. SQLAlchemy's
portable types and environment-provided database URL leave room for PostgreSQL, but a
PostgreSQL driver and deployment configuration are not included yet.

## Evaluation engine

JSON and JSONL ingestion validates every record before one database transaction stores
the test cases and an ingestion checksum. Original bytes are stored content-addressed
under the configured local artifact directory, with a relative path recorded alongside
the checksum. Imports enforce configured byte and record limits, reject duplicate
external IDs, and do not leave partial datasets on validation failure.

The local runner evaluates stored input/output pairs synchronously. Its scorer registry
is versioned; each result records scorer name/version, method kind, units, score,
explanation, evaluation metadata, and skipped/error state. A scorer exception is logged
and isolated from sibling scorers. Runs, per-case results, and per-scorer aggregates
are persisted; aggregation reports means and population standard deviations by scorer
only—there is no composite reliability score.

Current methods are deterministic heuristics: input-term coverage, reference-term
recall, expected-format validation, measured latency passthrough, and TF-IDF cosine
similarity to reference/prior responses. TF-IDF is a lexical baseline, not a semantic
entailment model; none of these methods proves truth or factual correctness. Missing
reference, format, comparison response, or timing data yields an explicit `skipped`
result rather than a fabricated score. No model-judged or human-annotation scorer is
currently registered.

## Integration API and key scope

`POST /api/v1/integrations/events` and
`GET /api/v1/integrations/evaluations/{run_id}` are versioned through the existing API
prefix. Events record project, source type, model labels/reference, input, output,
optional context, metadata, timestamp, and optional dataset/test-case references. The
event route persists a test case and calls the same synchronous evaluation service
used by dataset runs; retrieval reads those persisted run/results.

These two routes require project-scoped Bearer API keys. Keys are generated locally
with cryptographic randomness, stored only as SHA-256 digests plus a lookup prefix,
shown once by the local CLI, and may be revoked or expired. The key's project is
checked server-side against event and retrieved-run project IDs. API-key issuance
requires local database access.

Legacy `/api/v1/integrations/conversations` requests remain project-key scoped and see
only conversations without an assigned user owner. The first-party PKCE flow adds
`/api/v1/auth/*` and owner-scoped `/api/v1/user/projects/{project_id}/conversations`
routes. Access and refresh tokens are opaque, stored as digests, and refresh-rotated;
project ownership and conversation ownership are checked server-side. Local accounts
and project association are CLI-provisioned. This does not authorize the existing
project, dataset, or evaluation CRUD routes.

The `lantern.ai` package contains server-only provider adapters and generation
orchestration. The owner-scoped capability route validates whether provider settings are complete and
well-formed; it does not probe network connectivity. The generation route validates project/conversation
ownership, bounds context and recent history, calls only the selected provider, and
atomically persists the prompt, real provider response, shared context excerpts/source
metadata, and provider-reported usage. Failed provider calls do not create success-shaped messages. Supported
adapters are Gemini and OpenAI-compatible endpoints (including loopback-only local
endpoints); no credentials or provider routing logic are packaged in the extension.
Remote endpoints require HTTPS, redirects are not followed, and no paid fallback is
attempted. Page/document content is explicitly marked as untrusted input in the system
instruction. Streaming, Tavily search, monthly provider quotas, and cost calculation
are not implemented. Citation strings may be returned by a provider but are not
independently verified.

The Chromium Manifest V3 extension has a toolbar popup, persistent side panel, and
background service worker. Required permissions include `activeTab`, `identity`,
`scripting`, `storage`, and `sidePanel`; tab enumeration and page origins are optional
and requested only after explicit user actions. It has no broad required website host
permission or persistent content script. Page capture prefers a main/article region,
is capped to 12,000 page-text characters and 10,000 selected-text characters, and is
editable before use. Up to five explicitly selected tabs can be captured after access
to their origins is granted. URL query strings and fragments are excluded from captured
source metadata. Individual source cards retain title, tab identifier, capture time,
and bounded editable content, with explicit refresh and removal controls. Browser-
internal pages fail over to manual input. Project evaluation keys and user auth tokens
are stored in `chrome.storage.session`; recent run IDs remain in extension-local
storage. Legacy extension-local settings are moved to session storage when the UI is
next opened. Capture prefers a readable main region or article, strips repeated long
lines, and applies explicit character budgets before content is displayed or saved.
Page sources and notes are sent for AI generation only after the user explicitly checks
the context-sharing control. CORS allows only configured origins, including extension
origins explicitly listed in `LANTERN_CORS_ORIGINS`.

The side panel can choose general, page-understanding, summarization, or
research-synthesis instructions. Source IDs, titles, canonical URLs, capture times, and
truncation state are persisted in the user message metadata. These references support
attribution but do not validate the provider's claims. Streaming, web search,
automated claim/contradiction verification, popup AI quick actions, Library
synchronization, and Studio continuation remain unavailable.

Existing resource CRUD, dataset ingestion, and ordinary evaluation endpoints remain
unchanged and unauthenticated in this increment for compatibility. The authentication
and assistant-generation rate limiters are in-memory and per process; neither enforces
a monthly provider budget or shared multi-worker quota. Consequently this is not a
complete authentication/authorization layer for the whole API; do not expose
unauthenticated endpoints to untrusted networks.

## Data integrity and research integrity

IDs are UUIDs; associations use explicit foreign keys and restrictive deletes where
removing a parent could orphan research records. Unique and check constraints guard
natural identifiers and run/result/gate state. Timestamp values are normalized to UTC.
Dataset, scorer, model and experiment version fields are persisted as supplied.

No metric is inferred from truth labels; result retrieval returns only records actually
persisted after a local scoring run. Claims, evidence, and failures remain distinct
linked entities rather than being inferred from similarity scores.

## API scope

`/api/v1` provides project, dataset, and test-case CRUD; model registration and listing;
JSON/JSONL dataset ingestion; scorer discovery; evaluation run execution/history;
paginated result retrieval; per-scorer summaries; and authenticated integration-event
submission/result retrieval. Project, dataset, model, test-case, ingestion, run, and
result data are validated and persisted. Evaluation jobs execute synchronously in the
API process; user authentication, background workers, evidence verification, and
product analytics are outside the current phase.

Errors use a stable JSON envelope (`error.code`, `error.message`, and `error.details`).
Collection endpoints use one-based pages with a maximum page size of 100.

## Local configuration

`LANTERN_DATABASE_URL`, `LANTERN_ARTIFACTS_DIR`, `LANTERN_API_PREFIX`,
`LANTERN_DEBUG`, `LANTERN_MAX_IMPORT_BYTES`, `LANTERN_MAX_IMPORT_RECORDS`,
`LANTERN_OAUTH_REDIRECT_URIS`, and `LANTERN_AI_*` are environment-backed settings.
AI provider credentials use `LANTERN_GEMINI_API_KEY`, `LANTERN_GROQ_API_KEY`, or
`LANTERN_OPENAI_COMPATIBLE_API_KEY`; base URLs use
`LANTERN_OPENAI_COMPATIBLE_BASE_URL` or loopback-only `LANTERN_LOCAL_API_BASE_URL`.
Keep secrets and local data out of source control. AI generation remains disabled
unless a provider and model are explicitly configured. No Tavily configuration or
search endpoint is implemented.
