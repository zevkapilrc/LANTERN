# LANTERN Chrome and Edge extension

The extension shares one Manifest V3 implementation for Chromium-based Google Chrome
and Microsoft Edge. It supports evaluation, first-party user sign-in, owner-scoped
conversation history, user-reviewed page context, and optional AI generation through
the LANTERN backend. The popup and side panel follow the browser's
`prefers-color-scheme` setting and switch between light and dark palettes automatically.

## Build

Use the repository's installed Node/npm toolchain from PowerShell:

```powershell
Set-Location extension
npm ci
npm test
```

`npm test` runs the existing build, which deletes and recreates both standard package
folders before testing:

- `build\chrome`
- `build\edge`

To package either browser without changing `dist`, `build\chrome`, or `build\edge`,
run the matching command:

```powershell
npm run build:edge:safe
npm run build:chrome:safe
```

Each command compiles TypeScript in a temporary directory and creates a new, uniquely
named `build\<browser>-safe-*` folder. It does not overwrite or delete prior packages.
Because unpacked extension IDs can differ by output path, add the ID for each loaded
package to `LANTERN_CORS_ORIGINS` before making backend requests.

The two outputs use the same manifest and source because both target Chromium MV3.
The manifest requires Chrome 114 or compatible Chromium/Edge with the Side Panel API.

## Load locally

1. Start the LANTERN backend and apply its migrations.
2. In Chrome, visit `chrome://extensions`; in Edge, visit `edge://extensions`.
3. Enable Developer mode and choose **Load unpacked**.
4. Select the corresponding `extension\build\chrome-safe-*` or
   `extension\build\edge-safe-*` package.
5. Create a LANTERN user and associate the project from the backend CLI:

   ```powershell
   py -m lantern.cli create-user --email "you@example.test" --display-name "Your Name"
   py -m lantern.cli associate-project-owner --project-id "<project-uuid>" --email "you@example.test"
   ```

   The password is prompted interactively. Existing project conversations are
   associated with that user; projects already owned by another user cannot be
   reassigned by this command.
6. Configure `LANTERN_OAUTH_REDIRECT_URIS` in the backend `.env` with the exact
   `chrome.identity.getRedirectURL()` value for the loaded extension ID, and add its
   `chrome-extension://<extension-id>` origin to `LANTERN_CORS_ORIGINS`. Restart the
   backend after changing either setting.
7. Configure the API URL, project ID, and project key in the popup or side-panel
   settings. Click **Save & check**. Localhost is permitted by the manifest; for a remote HTTPS
   backend, the browser requests optional access for that exact origin. The backend
   must allow the extension origin in `LANTERN_CORS_ORIGINS`.
8. Use **Sign in** in the side panel to authenticate with the CLI-provisioned account.
   User access and refresh tokens are held in `chrome.storage.session`, not in the
   packaged extension or persistent local storage.

The extension requires `activeTab`, `identity`, `scripting`, `storage`, and `sidePanel`.
The `tabs` permission and HTTP/HTTPS page origins are optional: listing asks for tabs
access after the user presses **List open tabs**, and capture asks for host access only
for checked tabs. It injects no persistent content script. The background listener
accepts capture messages only from this extension's own side panel.

## Popup and side panel

The toolbar popup preserves quick manual or selected-text evaluation. **Open workspace**
opens the side panel, which remains available while using browser tabs. The side panel
can sign in, list owned projects, and create, list, open, and delete owner-scoped
conversations using the first-party user-token routes. It checks backend provider
configuration and can generate a response in an open conversation when a valid provider
is configured. The response-mode selector supports general answers, page questions,
summaries, and source synthesis. Conversation history is loaded from persisted
backend records, not fabricated locally. **Save message** stores a message without
calling an AI provider; **Ask LANTERN** sends the typed prompt for generation. The
context-sharing checkbox controls whether captured sources and notes are sent.
Project-key evaluation remains a separate workflow.

The backend generates responses only through its server-configured provider. The
extension never contains provider credentials. Requests use bounded source/context
payloads, include previous conversation messages within a configured context budget,
and report token usage only when the provider supplies it. Context excerpts and notes
are persisted in message metadata when shared. Generation is not streamed;
there is no automatic paid fallback, monthly provider quota, or cost calculation.
Source references are retained with the user message, but citations in the response
are not independently verified.

**Capture page** is user-triggered. It prefers a readable `main`/`[role=main]`
region, falls back to a substantial article and then the page body, removes repeated
long lines, normalizes whitespace, and limits page text to 12,000 characters and
selected text to 10,000 characters. This is bounded text extraction, not semantic
fact-checking or AI summarization. Captured input is editable. Evaluation content is
sent only after the user checks its separate submission-consent box and submits the
event.

**Collect selected tabs** lists tab metadata only after the optional tabs permission is
granted. The user must check up to five web tabs, then grant access to those selected
origins before any page text is extracted. Successful captures become individually
editable source cards with title, capture time, and query-free URL; each can be
refreshed or removed. An unreadable source does not discard other successful captures.
When the user selects **Compare and synthesize sources** and explicitly shares context,
the backend provider receives those bounded references for a source-aware response.
This is not automated fact-checking or contradiction verification.

The page title and URL path are stored as event metadata; URL queries and fragments are
removed. Captured text may still contain personal or confidential information. Review
and redact content before submission.

Recent run identifiers are stored locally and can be cleared. API settings are stored
in `chrome.storage.session` and disappear at the end of the browser session. On
upgrade, existing `lanternSettings` are migrated from local to session storage when
the extension UI next opens.

## Implemented and unavailable capabilities

Implemented against existing backend contracts:

- Backend health check
- Manual or user-selected response evaluation
- Explicit page-context capture
- Project-key authenticated event submission
- Persisted evaluation result retrieval
- Recent local run history
- Project-key scoped conversation history and user-message persistence
- PKCE user sign-in, refresh-token rotation, logout, and owner-scoped conversations
- Authenticated provider-capability check and real response generation when configured
- User-selected response modes, follow-up conversation context, and persisted source references
- Real Groq SSE streaming, incremental side-panel rendering, cancellation, and persisted completed exchanges
- Popup quick-action handoff for Ask, summarize/explain selection, and summarize page
- Browser light/dark theme following `prefers-color-scheme`
- Owner-scoped Library CRUD and Tavily search-status/history APIs

Not implemented:

- Live popup-to-provider one-click completion without an owner-scoped signed-in conversation
- Rewrite and translate quick actions
- Tavily live search until `LANTERN_TAVILY_API_KEY` is configured
- Source verification, citation validation, and automated contradiction detection
- Provider cost tracking and deployment-shared cross-worker quotas
- Self-service account registration, password reset, and email verification
- Independently verified cross-source contradiction detection
- Shared Library frontend
- Studio report pages
- Evidence verdicts

The UI identifies these limitations rather than returning demo or fabricated content.
With no LANTERN provider configured, the capability endpoint reports generation as
unavailable and the extension disables **Ask LANTERN**; it does not return a mock
answer. The backend applies a per-user, per-process request rate limit. It is not a
shared multi-worker quota or provider billing cap.
The current user-auth flow does not protect the existing project/dataset/evaluation
CRUD APIs; project-key evaluation remains separate. The backend authentication rate
limiter is in-memory and per process, so this foundation is not a production
multi-worker identity service.

## Tests and limitations

From `extension`:

```powershell
npm test
```

Tests cover evaluation and conversation API request construction, authenticated
assistant capability and generation requests, HTTPS/credential
checks, message-origin validation, restricted-page fallback, selected-tab sender and
ID validation, optional permission declarations, extraction cleanup and character
limits, query/fragment removal from source metadata, authentication token storage and
backend binding, and session/local storage behavior. Safe Chrome and Edge builds each
pass 23 extension tests. Edge 159 loaded the package and its backend health check
succeeded, but sign-in failed with “Authorization page could not be loaded”; authenticated
browser conversation flow and Chrome runtime behavior remain unverified.
