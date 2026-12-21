# Krikbuzz Live

A live T20 cricket match centre built for **India AI Open Round 2 — Full Stack Developer (Build)**.

> **Current status: Phase 0 and Phase 1 complete.** Accounts, server-side roles, the
> isolated Docker stack and the React shell are live against real FastAPI,
> PostgreSQL and Redis services. The cricket engine, simulator, realtime
> delivery, predictions, moderated chat and grounded AI arrive in later phases
> and require explicit developer approval before work starts. See
> [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) for the phase-by-phase
> source of truth.

## What works today

| Area | Phase 1 delivery |
|---|---|
| API | `GET /api/health` returns exactly `{"status":"ok"}`. Readiness at `/api/health/ready` probes PostgreSQL and Redis. |
| Accounts | Signup, login, `GET /api/auth/me` and logout with JWT (`HS256`) and Argon2id password hashing. |
| Security | Every authenticated request reloads the user and role from PostgreSQL. New signups are always `fan`; a submitted `role` is ignored. Admin routes return `403` for fans. Logout revokes the token's `jti` in Redis until expiry. Auth endpoints are rate limited with an atomic Redis sliding window (`429` + `Retry-After`). |
| Admin | Environment-driven `scripts/seed_admin.py` and an admin-only `GET /api/admin/overview` with live account totals. |
| Frontend | Responsive dark broadcast theme with landing page, real `/api/matches` loading/empty/error states, login/signup forms, session persistence, route guards and a protected admin console. |
| Docker | Isolated Compose stack named `krikbuzz-live` with dedicated containers, network, volumes and host ports. |

`GET /api/matches` currently returns `[]` from the real backend because no match
has been simulated yet. This is intentional — no fake scores or matches are
shown. The landing page labels the full product blueprint as a phase roadmap.

Not yet implemented: cricket engine, autonomous simulator, ball history
endpoint, transactional outbox, WebSocket hub, predictions, leaderboard, fan
chat, moderation, AI commentary, Ask the Match, PWA/push/voice and production
deployment. See the roadmap table in
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).

## Stack

- **Frontend:** React 19, Vite 6, TypeScript (strict), Tailwind CSS v4,
  TanStack Query v5, Zustand, React Router, self-hosted Barlow Condensed +
  Inter fonts, Vitest + Testing Library.
- **Backend:** FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, PostgreSQL 16,
  Redis 7, asyncpg, redis-py, PyJWT, pwdlib/Argon2id, Pytest, Ruff, mypy.
- **Edge / runtime:** Nginx (static SPA + `/api` and `/ws` reverse proxy),
  Docker Compose.

## Repository layout

```text
backend/
  app/
    api/            FastAPI routers and dependencies
    core/           settings, JWT/Argon2 security, Redis rate limiting, logging
    db/             async engine/session, Redis client
    middleware/     request ID and security headers
    models/         SQLAlchemy models (users in Phase 1)
    schemas/        Pydantic request/response models
    services/       authentication logic
  migrations/       Alembic revisions
  tests/            integration-first Pytest suite
frontend/
  src/
    app/            route table and Query client
    components/     layout, auth, matches, UI primitives
    hooks/          session sync, matches, logout, page title
    layouts/        app and auth shells
    pages/          landing, login, signup, admin, not found
    services/       typed API clients
    store/          Zustand auth store
    types/          shared API types
  nginx.conf        production edge config (SPA fallback + proxy + headers)
scripts/
  seed_admin.py     environment-driven administrator bootstrap
docker-compose.yml  isolated local stack
Dockerfile.backend  backend image (Alembic upgrade on start)
.env.example        environment template (copy to .env, never commit .env)
ARCHITECTURE.md     architecture, invariants and target design
IMPLEMENTATION_STATUS.md  phase tracker, evidence and honest limitations
```

## Quick start — isolated Docker stack

The Compose project is named **`krikbuzz-live`**. It uses its own containers,
bridge network and named volumes, so it can run alongside other local Docker
projects without collisions.

| Resource | Name / value |
|---|---|
| Containers | `krikbuzz-live-db-1`, `krikbuzz-live-redis-1`, `krikbuzz-live-backend-1`, `krikbuzz-live-frontend-1` |
| Network | `krikbuzz-live-net` |
| Volumes | `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata` |
| PostgreSQL host port | `55432` (configurable with `POSTGRES_PORT`) |
| Redis host port | `56379` (configurable with `REDIS_PORT`) |
| API host port | `8000` (configurable with `BACKEND_PORT`) |
| Web host port | `5173` → container port `80` (configurable with `FRONTEND_PORT`) |

Workers (`simulator`, `ai-worker`) are defined under the `workers` profile for
later phases and are not started by default.

1. Create a local environment file and generate a strong secret:

   ```powershell
   Copy-Item .env.example .env
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   # Put the generated value in .env as SECRET_KEY (the example value is rejected).
   ```

2. Start the stack:

   ```powershell
   docker compose up -d --build
   docker compose ps
   ```

3. Open:

   - Web app: <http://localhost:5173>
   - API health: <http://localhost:8000/api/health> → `{"status":"ok"}`
   - Readiness: <http://localhost:8000/api/health/ready> → database + Redis checks
   - OpenAPI docs: <http://localhost:8000/docs>

The `backend` container runs `alembic upgrade head` before starting Uvicorn.
The `frontend` container serves the built SPA through Nginx and proxies `/api`
and `/ws` to the `backend` service on the private Compose network.

Useful commands:

```powershell
docker compose logs -f backend frontend
docker compose down          # stop containers, keep project volumes
docker compose down -v       # also delete this project's volumes (destructive)
```

These commands only affect the `krikbuzz-live` Compose project. They never stop
or modify containers/volumes belonging to other repositories.

## Local development without app containers

You still get isolated PostgreSQL and Redis from Compose:

```powershell
docker compose up -d db redis
```

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

The settings loader reads the repository root `.env` and `backend/.env`. Use the
host-mapped ports (`55432` for PostgreSQL, `56379` for Redis) in your local
`.env`, as shown in `.env.example`.

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

Vite runs on <http://localhost:5173> and proxies `/api` and `/ws` to
`http://127.0.0.1:8000`. Leave `VITE_API_BASE_URL` empty in local development.

## Administrator setup

New signups are always fans. Administrators are created or rotated only through
the environment-driven bootstrap script; credentials are never printed.

```powershell
# From the repository root, with backend dependencies installed and the database running:
$env:ADMIN_EMAIL = "admin@yourdomain.com"      # must be a valid email address
$env:ADMIN_PASSWORD = "<at least 12 characters, including a letter and a number>"
$env:ADMIN_NAME = "Match Administrator"        # optional
.\backend\.venv\Scripts\python.exe .\scripts\seed_admin.py
```

The command atomically upserts on the unique email, sets `role = "admin"` and
`is_active = true`, and rotates the password hash on repeat runs. The target
database is taken from `DATABASE_URL` (host `.env`) or the backend settings.
Then sign in at `/login` and open `/admin` — an admin console link also appears
in the header. A fan account visiting `/admin` is redirected after the API
verifies the role from PostgreSQL.

## Environment variables

Copy `.env.example` to `.env`. Never commit `.env`; it is ignored by Git and
excluded from Docker build contexts.

| Variable | Default in `.env.example` | Purpose |
|---|---|---|
| `ENVIRONMENT` | `local` | `local`, `test`, `staging` or `production`. |
| `DEBUG` | `false` | Must be `false` in production. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `SECRET_KEY` | placeholder (rejected) | Required JWT signing secret, at least 32 characters. Startup rejects short/placeholder values; production also rejects debug and wildcard CORS. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `120` | Access token lifetime (5–10080). |
| `JWT_ISSUER` / `JWT_AUDIENCE` | `krikbuzz-live` / `krikbuzz-fans` | JWT `iss` and `aud` claims. |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | `krikbuzz` / `krikbuzz` / local dev value | Local PostgreSQL container credentials. Use real secrets outside local development. |
| `POSTGRES_PORT` | `55432` | Host port mapped to PostgreSQL. |
| `DATABASE_URL` | `postgresql+asyncpg://…@localhost:55432/krikbuzz` | Used by local dev and scripts. Inside Compose the backend uses `db:5432` automatically. |
| `REDIS_PORT` | `56379` | Host port mapped to Redis. |
| `REDIS_URL` | `redis://localhost:56379/0` | Local Redis URL. Inside Compose the backend uses `redis:6379/0`. |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8000` / `5173` | Host ports exposed by Compose. |
| `CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON list of allowed browser origins. |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` only behind a controlled proxy. |
| `AUTH_RATE_LIMIT_ATTEMPTS` | `10` | Auth attempts allowed per client IP per rolling window. |
| `AUTH_RATE_LIMIT_WINDOW_SECONDS` | `60` | Auth rate-limit window in seconds. |
| `VITE_API_BASE_URL` | empty | Frontend API base URL. Empty means same-origin (`/api...`). |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | commented out | Consumed only by `scripts/seed_admin.py` in the shell where it runs. |

Later-phase variables (`AI_PROVIDER`, `GEMINI_API_KEY`, `VAPID_*`, etc.) are
documented as comments in `.env.example` and are not used by the Phase 1 code.

## API contract status

Frozen paths from `AGENTS.md` — Phase 1 implements the first five rows and
returns real data only:

| Method | Path | Status |
|---|---|---|
| `GET` | `/api/health` | **Live** — exactly `{"status":"ok"}`. |
| `POST` | `/api/auth/signup` | **Live** — returns bearer token + user; always creates `fan`; `409` on duplicate email. |
| `POST` | `/api/auth/login` | **Live** — `401` on bad credentials; rate limited. |
| `GET` | `/api/matches` | **Live** — JSON array; returns `[]` until the Phase 2 engine persists matches. |
| `GET` | `/api/matches/:id/balls?since=<seq>` | Planned — Phase 2/3. Must return `{"balls":[...]}` ascending `seq`. |
| `WS` | `/ws?matchId=<id>&since=<seq>` | Planned — Phase 3. Must deliver `{"type":"ball","seq":N,...}`. |
| `POST` | `/api/matches/:id/predictions` | Planned — Phase 4. |
| `GET` | `/api/matches/:id/leaderboard` | Planned — Phase 4. |
| `POST` | `/api/matches/:id/chat` | Planned — Phase 5. |
| `POST` | `/api/matches/:id/ask` | Planned — Phase 5. |
| `POST` | `/api/matches/:id/simulate` | Planned — Phase 2, admin only. |

Backward-compatible extras live now:

- `GET /api/health/ready` — probes PostgreSQL and Redis.
- `POST /api/auth/logout` — `204`, revokes the presented token in Redis (fails closed with `503` if revocation cannot be persisted).
- `GET /api/auth/me` — current public user profile.
- `GET /api/admin/overview` — admin only; live user counts, environment and server time.

Interactive documentation is available at `/docs` while the backend is running.

## Testing and checks

Start the isolated infrastructure once (`docker compose up -d db redis`); the
backend suite creates/migrates its own `krikbuzz_test` database and uses Redis
database 15.

```powershell
# Backend
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests ..\scripts\seed_admin.py
.\.venv\Scripts\ruff.exe format --check app tests ..\scripts\seed_admin.py
.\.venv\Scripts\mypy.exe app --ignore-missing-imports

# Frontend
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build
```

### Verified results (2026-12-21)

- Backend: **47 passed** integration tests against real PostgreSQL and Redis;
  Ruff check and format clean; mypy clean across 32 source files.
- Frontend: TypeScript build/typecheck clean; ESLint clean; **11 passed** tests
  across 3 files (Vitest 5.1.2); production Vite build succeeds; `npm audit`
  reports zero known vulnerabilities for the installed dependency tree.
- Docker: backend and frontend images build; all four default services report
  `healthy`; Nginx serves the SPA, SPA route fallback (`/login`, `/admin`),
  `/healthz`, `/api/health` (exact JSON), `/api/matches` (`[]`), security headers
  and immutable asset caching; browser smoke flows verified signup, persisted
  session, sign-out, admin route protection, admin login and live admin counts.
- Manual admin bootstrap verified with `scripts/seed_admin.py`, followed by login
  and a real admin overview response.

Detailed evidence, limitations and the phase roadmap are in
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).

## Known limitations (Phase 1)

- Match data, simulator, WebSockets, predictions, chat and AI are not built yet;
  `/api/matches` intentionally returns `[]`.
- Tokens are stored in `localStorage` to match the token-in-JSON contract. This
  is an XSS trade-off mitigated by React escaping, strict CSP, short token
  lifetime and logout revocation; a production hardening path is an HttpOnly
  cookie/BFF without changing the API response contract.
- No refresh-token rotation yet; an expired token requires signing in again.
- No production deployment, TLS termination or CI pipeline is configured yet.
  Local Compose maps HTTP port 5173; HTTPS/WSS and managed PostgreSQL/Redis are
  Phase 8 work.
- Browser flows were verified manually in the in-app Chromium browser; there is
  no automated cross-browser E2E suite yet.
- `docker compose --profile workers` is reserved for later phases; those worker
  commands do not exist yet and are not started by default.

## Documentation

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — invariants, data flow, data model, sequence
  strategy, security model, scaling notes and trade-offs.
- [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) — phase tracker, test
  evidence, known gaps and next-phase gate.
- [`AGENTS.md`](AGENTS.md) — binding development rules.
