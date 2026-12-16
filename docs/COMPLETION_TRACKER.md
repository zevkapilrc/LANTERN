# LANTERN Completion Tracker

Last updated: 2026-12-17

This tracker describes the current repository implementation and records verified
checks. A passing test suite does not imply a security review, a live provider check,
or store approval.

## Current product

- **Browser:** Microsoft Edge extension only. No Chrome release workflow is maintained.
- **AI:** Groq is the sole supported provider. Provider credentials stay on the backend.
- **Identity:** No user accounts, login, signup, OAuth, Firebase Authentication, browser
  identity API, or user tokens are used by the extension or active backend routes.
- **Workspace:** The backend issues a random anonymous session ID and creates a private
  project. The extension stores the ID locally and sends it to session-scoped endpoints.
  Possession of the ID grants access to that workspace. It has no automatic expiry or
  whole-workspace deletion endpoint.
- **Persistence:** Conversation messages, evaluation records, Library items, and AI usage
  are persisted by the backend. Individual conversations and Library items can be
  deleted; evaluation history can be cleared locally. See [PRIVACY.md](../PRIVACY.md).
- **Search:** No external web-search provider or search route is active. Browser pages
  are read only when the user explicitly captures them.
- **Product scope:** Popup, side panel, capture, evaluation, persisted conversations,
  streaming generation, and backend Library APIs exist. A Studio application, automated
  citation verification, contradiction checking, autonomous browser actions, and a
  research experiment engine are not implemented.

## Security boundaries and known limits

- Anonymous session routes validate the session ID and derive its project on the server.
  Session creation uses a process-local per-IP rate limit; AI usage/rate limits are also
  process-local and do not create a shared deployment-wide quota.
- Existing project-key routes remain for server-to-server integrations. They are separate
  from the Edge extension's anonymous workspace.
- Some general project, dataset, model, test-case, and evaluation CRUD routes do not
  require an anonymous session or project key. Deployments must restrict network access
  to these routes appropriately; CORS is not an authorization mechanism.
- Legacy account, OAuth, token, and search database schemas/data are retained for
  compatibility. Active application routes do not use legacy account records. The
  migration does not erase previously stored user data.
- This repository does not establish encryption-at-rest guarantees, a security
  certification, independent security review, or any specific hosting configuration.

## Verification

- Backend: **42 tests passed**.
- Backend static checks: Ruff lint passed; Ruff formatting check passed.
- Extension: Edge safe build passed; **22 tests passed** against the generated build.
- JavaScript SDK: build passed; **2 tests passed**.
- Database: fresh SQLite migration through Alembic head passed.
- Release artifact: `release/lantern-edge-v0.1.2.zip` contains the Edge extension at the
  archive root; no provider credential is packaged.
- Manual installed-Edge interaction, live Groq generation against a deployed backend,
  independent security review, and Microsoft store review have not been verified.

See [architecture.md](architecture.md), [DEPLOYMENT.md](DEPLOYMENT.md), and
[release-verification-v0.1.2.md](release-verification-v0.1.2.md) for implementation,
deployment, and verification details.
