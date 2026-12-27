# Krikbuzz Live — Railway deployment runbook

Last updated: **27 Dec 2026**

This is the exact single-project Railway layout for deploying the committed
`main` branch. It has **not** been executed from the build machine because no
Railway CLI/session/token was present; treat every step below as the deployment
procedure to complete once authenticated.

## 0. The only manual authentication step

Either open the Railway dashboard (<https://railway.com/dashboard>) and sign in,
or authenticate the CLI in a terminal (browser opens once):

```powershell
npx @railway/cli login
npx @railway/cli whoami
```

No secrets are stored in Git. All variables below are entered in Railway only.

## 1. Project resources

Create one Railway project (for example `krikbuzz-live`) and add:

- **PostgreSQL** (Railway-managed; service name `Postgres` recommended)
- **Redis** (Railway-managed; service name `Redis` recommended)
- Five GitHub services from `06Punith/Krikbuzz-Live`, branch `main`:

| Service | Root directory | Dockerfile | Build arg / start config | Public domain | Healthcheck |
|---|---|---|---|---|---|
| `backend` | repository root | `Dockerfile.backend` | `SERVICE_ROLE=api` (runs `alembic upgrade head`, then Uvicorn on Railway `$PORT`) | **Yes** | `/api/health` |
| `simulator` | repository root | `Dockerfile.backend` | `SERVICE_ROLE=simulator` | No | none (process health) |
| `outbox` | repository root | `Dockerfile.backend` | `SERVICE_ROLE=outbox` | No | none (process health) |
| `ai-worker` | repository root | `Dockerfile.backend` | `SERVICE_ROLE=ai-worker` | No | none (process health) |
| `frontend` | `frontend` | `Dockerfile` | Build variable `VITE_API_BASE_URL=https://<backend-domain>` | **Yes** | `/healthz` |

- Generate the backend public domain first (for example
  `backend-production-xxxx.up.railway.app`), then generate the frontend public
  domain (for example `frontend-production-xxxx.up.railway.app`).
- Set the frontend variable `VITE_API_BASE_URL=https://<backend-domain>` **before
  the frontend build**; Vite bakes it into the bundle. WebSocket URL is derived
  automatically as `wss://<backend-domain>/ws?...`.
- Railway injects `PORT`; the frontend Nginx template listens on `${PORT}`, and
  the backend entrypoint listens on `${PORT:-8000}`.

## 2. Environment variables

Use Railway's reference syntax to connect managed services (adjust service names
if yours differ):

```text
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
```

Generate a fresh production secret locally (never commit or paste it in logs):

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### `backend`

```text
SERVICE_ROLE=api
ENVIRONMENT=production
DEBUG=false
LOG_LEVEL=INFO
SECRET_KEY=<generated 48-byte token>
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
CORS_ORIGINS=["https://<frontend-domain>"]
TRUST_PROXY_HEADERS=true
AI_PROVIDER=groq
GROQ_API_KEY=<real Groq key>
GROQ_MODEL=allam-2-7b
```

Use `AI_PROVIDER=gemini` + `GEMINI_API_KEY=<real key>` instead of the Groq lines
if using Gemini. `CORS_ORIGINS` must be a JSON array containing the exact
frontend HTTPS origin; wildcard `*`, `DEBUG=true` and placeholder/short
`SECRET_KEY` values are rejected at production startup. Other rate limits,
simulator/outbox intervals and WebSocket limits have safe defaults from
`.env.example`.

### `simulator` and `outbox`

```text
SERVICE_ROLE=simulator        # or outbox
ENVIRONMENT=production
DEBUG=false
SECRET_KEY=<same production secret>
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
AI_PROVIDER=gemini
GEMINI_API_KEY=
GROQ_API_KEY=
```

### `ai-worker`

```text
SERVICE_ROLE=ai-worker
ENVIRONMENT=production
DEBUG=false
SECRET_KEY=<same production secret>
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
AI_PROVIDER=gemini
GEMINI_API_KEY=
GROQ_API_KEY=
```

With `AI_PROVIDER=gemini` and an empty key, commentary and summaries settle
immediately as clearly labelled deterministic fallback, avoiding ~24 requests/min
consuming the free-tier Groq quota used by interactive moderation/Ask. To enable
Groq commentary/summaries, give this service `AI_PROVIDER=groq` and a dedicated
`GROQ_API_KEY` (or Gemini with a valid key) with sufficient quota.

### `frontend`

```text
VITE_API_BASE_URL=https://<backend-domain>
```

No database, JWT or AI secrets should be set on the frontend service.

## 3. Verify the deployment

Run these checks against the **frontend** and **backend** public HTTPS domains;
do not report success until all pass:

1. `GET https://<frontend-domain>/` returns the SPA (HTTP 200) and
   `GET https://<frontend-domain>/healthz` returns `ok`.
2. `GET https://<backend-domain>/api/health` returns exactly
   `{"status":"ok"}`; `/api/health/ready` returns database + Redis `ok`.
3. In an incognito browser on the frontend domain: sign up a fan at `/signup`,
   login/logout, load `/matches/demo`.
4. Ball-by-ball events advance every ~2.5 s; browser DevTools Network shows
   `wss://<backend-domain>/ws?matchId=demo...` connected, no mixed-content or
   CSP errors.
5. Submit an over prediction, reload and confirm it persists; leaderboard loads
   after settlement.
6. Fan chat: benign message accepted (`200`), abusive message rejected (`422`),
   and Ask the Match returns a grounded answer (or documented labelled fallback
   if the provider is rate-limited).
7. Optional admin: run `scripts/seed_admin.py` with `DATABASE_URL` pointing at
   the Railway Postgres URL and chosen `ADMIN_EMAIL`/`ADMIN_PASSWORD`, then verify
   admin simulate authorization.

## 4. Fastest fallback if Railway remains unavailable

Deploy the same seven-service `docker-compose.yml` stack to any single Linux VM
with Docker Compose, a domain and TLS reverse proxy (for example Caddy/Nginx),
using `ENVIRONMENT=production`, `DEBUG=false`, generated `SECRET_KEY`,
`CORS_ORIGINS=["https://<frontend-domain>"]`, `TRUST_PROXY_HEADERS=true`,
strong `POSTGRES_PASSWORD`, and a configured AI provider key. The repository's
entrypoint applies migrations (`0001`–`0005`) automatically.
