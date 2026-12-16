# LANTERN architecture and feature audit

This document reflects the implementation in this repository. The supported browser
product is Microsoft Edge; the extension is Manifest V3.

## Product and data flow

The extension popup and side panel call the configured LANTERN backend. Page capture is
user initiated and supports the current page or tabs the user explicitly selects. The
extension stores a server-issued anonymous workspace session ID in Edge local storage.
The backend validates that ID against `anonymous_sessions`, then scopes conversations,
messages, evaluations, AI usage, and Library records to the workspace's private project
and session row. A session ID is a private capability; possession grants access to that
workspace. Workspace creation is limited in process by client IP, while AI generation
has per-session request and persisted daily/monthly usage limits.

The backend is the only holder of the Groq API key. AI configuration accepts Groq only;
other provider names are rejected. Generation sends the prompt, bounded recent
conversation history, and only the context supplied by the user to Groq. Failed
generation requests return errors and do not save a successful exchange. No web-search
provider is integrated; LANTERN can analyze only user-supplied or browser-captured
sources and must not claim it searched the web.

## Feature inventory

| Area | Status | Evidence and limit |
| --- | --- | --- |
| Edge popup and side panel | Implemented | `extension/src/popup.ts`, `extension/src/sidepanel.ts`; user-selected capture and manual text entry. |
| Current page capture | Implemented | User action, bounded readable text, editable source cards. |
| Multi-tab context | Implemented | User lists, selects, and authorizes up to five tabs; no automatic all-tab scan. |
| Anonymous workspace | Implemented | Random backend session ID, private project, session-scoped routes and local persistence. |
| Conversation history | Implemented | Create, list, open, rename, delete, save messages, generate and stream; backend persistence. |
| AI provider | Implemented with configuration | Groq is the only provider. A valid server-side key and model are required; no fake fallback. |
| Evaluation | Implemented | Reviewed text can be submitted and persisted as evaluation runs/results. |
| Library API and SDK | Partially implemented | Anonymous-scoped CRUD and SDK methods exist; the Edge UI has no Library screen. |
| Research | Partially implemented | User-provided pages can be analyzed and compared; external search is unavailable. |
| Studio | Not implemented as a connected workspace | Backend evaluation resources exist, but there is no complete Studio authoring UI. |
| SDK | Partially implemented | JavaScript SDK supports anonymous conversations, generation, and Library CRUD. Python SDK remains for project-key server integrations. |
| OAuth/account flows | Removed from active application | No auth routes, CLI account commands, extension identity permission, or browser token flow. Legacy database records are retained. |

## API access boundaries

`/api/v1/anonymous/sessions` creates a new private workspace and applies an in-memory
per-client-IP creation limit. Every other `/api/v1/anonymous/*` route requires
`X-LANTERN-Session-ID`; the server resolves the session in the database and derives the
project scope server-side. Clients cannot choose a project by changing a request body.
Conversations, AI generation, evaluation events/results, Library records, and usage
totals use that validated scope. The browser never receives a Groq key or project API
key.

`/api/v1/integrations/*` retains project API keys for server-to-server integrations.
The key is stored as a digest and scoped to its project. Those routes are separate from
the Edge anonymous-workspace flow. Existing project, dataset, model, test-case, and
evaluation administration routes do not use anonymous-session authorization; operators
must restrict those routes at the network/deployment layer. This change does not make
those pre-existing routes suitable for an untrusted public deployment.

The backend no longer serves `/api/v1/auth/*` or `/api/v1/user/*`. Old user, OAuth,
and token tables remain in migration history and existing databases for compatibility;
the application has no login code that reads or issues those records. Anonymous
sessions have no automatic expiry or whole-workspace deletion endpoint. Individual
conversations and Library items can be deleted.

## Build, configuration, and verification

The Edge build uses `npm run build:edge:safe`. The backend is configured with
`LANTERN_DATABASE_URL`, `LANTERN_ARTIFACTS_DIR`, `LANTERN_GROQ_API_KEY`,
`LANTERN_AI_PROVIDER=groq`, and `LANTERN_AI_MODEL`. No Tavily or alternate AI-provider
configuration is used. Remote backend URLs require HTTPS; loopback HTTP is permitted
for local development. Extension page access and tabs permissions are optional and are
requested only as needed.

Automated tests cover anonymous session isolation, absence of account routes, backend
conversation and AI behavior, evaluation APIs, extension request construction, storage,
permissions, and SDK request contracts. They do not replace a manual Edge installation
test against a configured Groq deployment. See [PRIVACY.md](../PRIVACY.md) for the
data-handling description.
