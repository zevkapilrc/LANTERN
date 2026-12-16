# LANTERN Edge v0.1.2 verification

**Scope:** Edge-only Manifest V3 package, anonymous workspaces, Groq-only inference,
and no Tavily or account sign-in flow.

## Verified

- Edge TypeScript build completed with `npm run build:edge:safe`.
- Extension tests: **22 passed** against the isolated Edge build.
- Backend tests: **42 passed**.
- Backend lint and format checks passed with Ruff.
- JavaScript SDK build and tests: **2 passed**.
- Alembic upgraded an empty temporary SQLite database through the anonymous-workspace
  revision.
- `release/lantern-edge-v0.1.2.zip` contains `manifest.json` at archive root, compiled
  extension files, and required assets. The package has no `.env` file or provider key.
- Extension manifest does not request the browser identity permission. Tests verify
  account endpoints are absent and anonymous workspace data is session-isolated.

## Not verified

- Manual installation and interaction in a running Microsoft Edge browser.
- Live Groq generation against a deployed backend with an operator-provided Groq key.
- Microsoft Edge Add-ons submission, review, or approval.

These checks are not represented as completed.
