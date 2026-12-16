# LANTERN deployment checklist

This checklist is for local or controlled deployment of the existing modular monolith.
It does not claim a hosted deployment has been performed.

## Local startup

```powershell
py -m pip install -e ".[dev]"
py -m alembic -c backend\alembic.ini upgrade head
py -m uvicorn lantern.main:app --app-dir backend\src --host 127.0.0.1 --port 8000
```

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

## Server configuration

Keep credentials only in the server environment or an ignored `.env` file:

- `LANTERN_AI_PROVIDER=groq`
- `LANTERN_AI_MODEL=<verified Groq model ID>`
- `LANTERN_GROQ_API_KEY=<server-only secret>`
- `LANTERN_DATABASE_URL=<SQLite or PostgreSQL URL>`
- `LANTERN_CORS_ORIGINS=<explicit JSON origin list>`
- `LANTERN_OAUTH_REDIRECT_URIS=<explicit Chromium extension redirect URIs>`

Set `LANTERN_DEBUG=false` outside local development. Use HTTPS origins and an explicit
PostgreSQL URL for hosted deployment. The application supports SQLAlchemy database URLs;
PostgreSQL deployment requires installing and configuring the appropriate PostgreSQL
driver and preserving existing SQLite migration/data handling separately.

Tavily search remains unavailable until `LANTERN_TAVILY_API_KEY` is configured with a
real server-only key. Manual sources and saved Library items remain usable without it.

## Browser packaging

```powershell
Set-Location extension
npm install
npm run build:chrome:safe
npm run build:edge:safe
npm test
```

Load the printed unique `build\chrome-safe-*` or `build\edge-safe-*` directory in
Developer mode. Add each exact extension redirect URI to
`LANTERN_OAUTH_REDIRECT_URIS` and each exact `chrome-extension://...` origin to
`LANTERN_CORS_ORIGINS`, then restart the backend.

Release ZIP packages are under `release\lantern-chrome.zip` and
`release\lantern-edge.zip`. They contain the extension manifest and compiled browser
assets only. Store publication has not been performed.

## SDK

```powershell
Set-Location sdk-js
npm install
npm test
npm pack --pack-destination ..\release
```

## Release verification

Run:

```powershell
py -m pytest -q
py -m ruff check backend\src\lantern backend\tests backend\alembic\versions
py -m ruff format --check backend\src\lantern backend\tests backend\alembic\versions
Set-Location extension
npm test
Set-Location ..\sdk-js
npm test
```
