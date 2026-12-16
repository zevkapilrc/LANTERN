# LANTERN for Microsoft Edge

![LANTERN logo](assets/lantern-logo.png)

LANTERN is a Manifest V3 extension for reviewing AI responses, capturing user-selected
page context, saving conversations, and optionally generating AI replies through the
configured LANTERN backend. It has no login, signup, OAuth, identity provider, or user
account requirement. The popup and side panel follow the browser light/dark theme.

## Build and test

From PowerShell:

```powershell
Set-Location extension
npm ci
npm run build:edge:safe
```

The Edge package is created in a new `build\edge-safe-*` folder without replacing
existing standard build folders. To run the suite against that package, set
`LANTERN_TEST_DIST_DIR` to its `dist` folder and run `node --test tests/*.test.mjs`.

## Load locally

1. Start the LANTERN backend and apply database migrations.
2. In Edge, open `edge://extensions`, enable Developer mode, and choose **Load unpacked**.
3. Select the new `extension\build\edge-safe-*` package.
4. Set the backend URL in the popup or side panel and choose **Save & check**. Localhost
   is permitted by the manifest. A remote backend must use HTTPS; Edge requests optional
   permission for that exact origin. The backend must allow the extension origin in
   `LANTERN_CORS_ORIGINS`.

The backend creates a private anonymous workspace automatically. The extension stores
the returned random session ID in Edge local storage so conversations persist for that
browser installation. Treat the session ID as private: anyone who obtains it can access
the workspace's stored data. No project API key or AI provider credential is placed in
the browser extension. Workspace sessions are not user accounts and are not recoverable
through identity verification if the local session ID is lost.

The extension permissions are `activeTab`, `scripting`, `storage`, and `sidePanel`.
The `tabs` permission and HTTP/HTTPS page origins are optional: listing asks for tabs
access after the user presses **List open tabs**, and capture asks for host access only
for checked tabs. It injects no persistent content script. The background listener
accepts capture messages only from this extension's own side panel.

## Popup and side panel

The toolbar popup supports manual or selected-text evaluation and opens the persistent
side panel for conversations. The side panel can create, list, open, and delete
conversations; save messages without AI processing; and generate a reply when the
backend provider is configured. Users choose whether captured sources and notes are
included with an AI request. Previous conversation messages are included within the
backend's context limit. The backend stores successful user/assistant exchanges and
per-session AI usage totals. Provider credentials stay on the backend.

Page capture is user-triggered. It extracts readable text, removes repeated long lines,
normalizes whitespace, and limits page text to 12,000 characters and selected text to
10,000 characters. Selected-tab capture requires the user to choose up to five tabs and
grant access to their origins. Captured source cards are editable, refreshable, and
removable. Source URLs sent with conversations omit query strings and fragments.

Evaluation sends only the text the user reviews and explicitly submits. The backend
stores evaluation events and results. Recent run identifiers are stored locally and can
be cleared. Conversation deletion removes that conversation and its messages. There is
no control to delete an entire workspace, evaluation records, AI usage totals, or saved
research history; those records have no automatic expiry. See the repository
[privacy policy](../PRIVACY.md) for data handling details.

## Implemented

- Backend health check and automatic anonymous workspace creation
- Manual or user-selected response evaluation and persisted result retrieval
- User-triggered page capture and selected-tab capture
- Persistent, session-scoped conversation CRUD and message history
- AI capability check, response generation, streaming, and cancellation when supported
- Groq-only inference without browser-side credentials
- Anonymous-session Library CRUD and selected-page research workflows without an external search provider
- Popup quick-action handoff and local recent evaluation history
- Browser light/dark theme support

External web search is unavailable. LANTERN does not independently verify source claims
or citations, calculate provider costs, or guarantee that removing the extension deletes
backend or provider records.
