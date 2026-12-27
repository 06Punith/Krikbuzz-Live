# Krikbuzz Live

A live T20 cricket match centre built for **India AI Open Round 2 — Full Stack Developer (Build)**.

> **Current status (27 Dec 2026): LIVE on Railway from `main` (`b2fcf28`,
> GitHub: <https://github.com/06Punith/Krikbuzz-Live>).**
>
> - **Public frontend:** <https://frontend-production-0f274ead.up.railway.app>
> - **Public backend API:** <https://backend-production-858f31ea.up.railway.app>
>   (`/api/health`, `/api/health/ready`, `/docs`)
> - **Demo fan login:** `demo@krikbuzz.live` / `KrikbuzzDemo2026!`
>   (shared, non-admin fan account; or create your own at `/signup`; no default
>   admin credentials are shipped — seed one with `scripts/seed_admin.py`).
> - **Production verified:** all 5 Railway resources `SUCCESS`; PostgreSQL 16
>   and Redis connected; `/api/health` exact contract and readiness green;
>   frontend loads over HTTPS with CSP; live demo match advancing; WSS
>   WebSocket live ball verified; auth, predictions, leaderboard, Groq-moderated
>   chat (benign `200` / abuse `422`), scorecard/stats/commentary/summaries and
>   admin authorization verified. Production smoke was 23/24: the Groq Ask call
>   was rate-limited and returned the clearly labelled deterministic fallback
>   (`provider="fallback", is_fallback=true`), never mislabelled as AI output.
>
> Phases 0–5 are implemented against real FastAPI, PostgreSQL and Redis
> services with Gemini (default) / optional Groq provider support, fail-closed
> moderation and labelled deterministic fallbacks. Local verification: 329
> backend + 103 frontend tests. See
> [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md),
> [`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md),
> [`DEMO_GUIDE.md`](DEMO_GUIDE.md), [`AI_USAGE_LOG.md`](AI_USAGE_LOG.md) and
> [`docs/RAILWAY_DEPLOYMENT.md`](docs/RAILWAY_DEPLOYMENT.md).

## What works today

| Area | Delivery through Phase 5 |
|---|---|
| API | `GET /api/health` returns exactly `{"status":"ok"}`. Readiness at `/api/health/ready` probes PostgreSQL and Redis. |
| Accounts | Signup, login, `GET /api/auth/me` and logout with JWT (`HS256`) and Argon2id password hashing. |
| Security | Every authenticated request reloads the user and role from PostgreSQL. New signups are always `fan`; a submitted `role` is ignored. Admin routes return `403` for fans. Logout revokes the token's `jti` in Redis until expiry. Auth endpoints are rate limited with an atomic Redis sliding window (`429` + `Retry-After`). Chat rate limiting, Ask-the-Match rate limiting and AI moderation fail closed (`503`); Ask returns `429` with numeric `Retry-After` when its per-user quota is exhausted. |
| Scoring engine | Pure T20 rule engine: legal/illegal deliveries, runs, wides, no-balls, byes, leg-byes, all six wicket types including run-outs at either end, strike rotation, over-end swap, new-batter placement, innings completion at 10 wickets / 20 overs / target, scorecards (batting, bowling with maidens/economy, extras, fall of wickets, current over). |
| Autonomous simulator | Dedicated `simulator` worker persists deliveries for match id `demo` every ~2.5s (≤3s) using two 11-player fictional teams, independent of browser connections. Redis leader lease + fence with a PostgreSQL fencing token guarantees a single writer; restarts resume from persisted state and keep the global `seq` increasing. |
| Read APIs | `GET /api/matches` lists persisted matches with team scores; `GET /api/matches/:id`; `GET /api/matches/:id/balls?since=N` returns every persisted ball after `since` in ascending `seq` (no page limit); `GET /api/matches/:id/scorecard` and `/stats` replay persisted balls. Admin-only `POST /api/matches/:id/simulate` persists 1–20 deliveries. |
| Predictions & leaderboard | Authenticated `GET/POST /api/matches/:id/predictions`: one bucket (`0-5`, `6-10`, `11+`) for the next upcoming over only, derived from persisted state; submissions lock the shared match row so they serialize against delivery writes; `409` for locked/future/duplicate/invalid-innings. Scoring runs in the delivery transaction when the over completes (or the innings ends on a partial over) with actual over runs including all extras: exact **10**, adjacent **3**, otherwise **0**; unique score constraints make it exactly-once, with an idempotent reconcile safety net and a `leaderboard` outbox event after scoring. Public `GET /api/matches/:id/leaderboard` aggregates persisted scores only (rank with shared ties, total points, predictions made, exact, correct, accuracy, current fan entry, optional `limit`/`offset`). |
| Fan chat | Public `GET /api/matches/:id/chat` serves accepted history ascending with `limit`/`before`/`after` pagination. Authenticated `POST /api/matches/:id/chat` accepts `{text}` (identity from JWT/DB; sanitized 1..280 chars), applies the Redis atomic Lua limiter (default 5 messages per user per rolling 10 s; 6th returns `429` with numeric `Retry-After`; Redis unavailable `503`), then mandatory real Gemini moderation through a replaceable `ModerationProvider` (untrusted text treated as JSON data, strict `{allowed, category, reason}` output; rejected `422`, missing key/provider failure/malformed output `503` fail closed). Confirmed daily-quota (RPD) 429s are classified from structured `QuotaFailure` fields, are never retried, and start a bounded process-local cooldown from `RetryInfo` so later requests skip Gemini and fail closed with the fixed `503` detail; temporary RPM/TPM 429s and transient transport/5xx failures keep bounded retry/backoff. Accepted messages persist with a `chat` outbox event in one transaction. Limiter runs before moderation, so rejected attempts consume slots. Real-key smoke script: `scripts/moderation_smoke.py`. |
| Grounded AI | Persistent `ai_jobs` queue written in the same transaction as each ball (`commentary`, one job per ball) and each completed innings (`innings_summary`, one job per innings). Dedicated `ai-worker` claims jobs with `FOR UPDATE SKIP LOCKED` and a renewable lease, builds controlled facts only from persisted PostgreSQL rows (no SQL/tools for the LLM), calls the replaceable `GroundedProvider` outside any transaction, validates output against those facts (numbers, names, URLs, markup, SQL-like content) and persists the result plus a live outbox event in one fenced transaction. Missing key, provider failure (including confirmed daily-quota cooldown skips) or invalid output settles immediately as deterministic factual text labelled `provider="fallback"` and `is_fallback=true`; unexpected job errors retry with exponential backoff up to `AI_WORKER_MAX_ATTEMPTS`. Public `GET /api/matches/:id/commentary` (ascending `seq`, `limit` 1..200, optional `after_seq`) and `GET /api/matches/:id/summaries` (newest first, `limit` 1..50) serve persisted rows; live `commentary`/`innings_summary` frames flow over the existing outbox/WS path. Authenticated `POST /api/matches/:id/ask` answers supported intents (score, target, wickets, boundaries, top scorer, player, bowling, last over, result) only from retrieved facts, refuses unsupported questions with a fixed refusal, and uses a per-user Redis limiter (default 10 requests/60 s, fail closed). `ai-worker` heartbeats `krikbuzz:ai:heartbeat`. |
| Persistence | PostgreSQL source of truth with Alembic migrations `0001_users`, `0002_cricket`, `0003_predictions_chat` and `0004_grounded_ai` (`ai_jobs`, `ai_commentary`, `innings_summaries`, plus `predictions`, `prediction_scores`, `chat_messages`, `matches`, `match_cycles`, `teams`, `players`, `innings`, `balls`, transactional `outbox_events`). Migration `0004_grounded_ai` also backfills pending jobs for pre-Phase-5 balls and completed innings with `ON CONFLICT DO NOTHING`. Schema reference: [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md). |
| Realtime | Dedicated `outbox` worker drains unpublished outbox rows per match in insertion order (transaction advisory lock + `FOR UPDATE` batches), publishes JSON to Redis Pub/Sub, marks `published_at` atomically after publish (at-least-once) and heartbeats `krikbuzz:outbox:heartbeat`. `WS /ws?matchId=<id>&since=<seq>` confirms the live channel, replays persisted ball events after `since`, drains buffered live events skipping `seq <= lastSeq`, validates optional JWT/revocation/DB-active-user tokens, and closes with explicit codes (`4400`, `4401`, `4404`, `1013`, `1011`). Opt-in `ready=1` adds a `stream_ready` marker after replay; ball payloads include authoritative `innings_state`. Live `chat`, `leaderboard`, `commentary` and `innings_summary` frames share the same outbox/WS path and are recovered via REST after reconnect. Nginx proxies `/ws` with Upgrade headers. |
| Live match centre | `/matches/:matchId` React page: bounded initial sync (detail + latest-delivery window + replayed scorecard), WebSocket feed with exponential-backoff reconnect and jitter, duplicate suppression, sequence-gap detection with buffered live events and PostgreSQL replay recovery, stale-scorecard guards, live scoreboard (score, overs, run rate, batters, bowler, current over, last delivery), ball-by-ball feed and recent-deliveries strip. Phase 4 adds `PredictionPanel` (backend-derived open/submitted/locked/calculating/revealed/error states, late `409` refresh notice), `LeaderboardPanel` (rank/fan/points/made/correct/exact/accuracy, current fan position, live refresh, loading/empty/error) and `ChatPanel` (history + older pages, live WS updates, POST+WS message-id dedupe, reconnect catch-up, 422/503 errors, 429 countdown, connection state, safe escaped rendering). Phase 5 adds `CommentaryFeed` (history + live WS rows, de-dupe by id/seq, newest first, loading/empty/error/retry, honest provider/fallback labels), `AskMatchPanel` (login prompt, inline validation, loading, grounded/fallback/refusal states, 401/429/503 messages through `data-state`) and `InningsSummaryPanel` (three highlights per completed innings, provider/fallback labels); commentary/summaries history is public and resynced on reconnect. |
| Admin | Environment-driven `scripts/seed_admin.py`, admin-only `GET /api/admin/overview` with live account totals and admin-only match simulation. |
| Frontend | Responsive dark broadcast theme with landing page bound to real `/api/matches`, the live match centre with predictions/leaderboard/chat/grounded AI, login/signup forms, session persistence, route guards and protected admin console. |
| Docker | Isolated Compose project named `krikbuzz-live` with seven default services (`db`, `redis`, `backend`, `frontend`, `simulator`, `outbox`, `ai-worker`), dedicated network, volumes and host ports. |
| Load probe | `scripts/websocket_load_test.py` opens N concurrent `/ws` clients, verifies every persisted delivery against REST ground truth, and reports missing/duplicate/out-of-order counts with p50/p95/max persistence-to-client latency. |

`GET /api/matches` returns `[]` only when the database has no persisted matches
(for example a fresh database queried without the simulator). The default Docker
stack starts the simulator automatically, which idempotently initializes `demo`,
so the landing page shows real persisted scores — never fabricated data.
Outbox rows are published to Redis by the `outbox` worker and streamed over
`/ws`; the match centre consumes that feed with replay-safe recovery.
Predictions, leaderboard, moderated chat and grounded AI
commentary/Ask-the-Match/summaries are implemented as above. With no Gemini key
configured, chat moderation still fails closed with `503`, while grounded AI
persists and returns deterministic factual fallbacks clearly labelled
`provider="fallback"` / `is_fallback=true` (never presented as AI output).

## Stack

- **Frontend:** React 19, Vite 6, TypeScript (strict), Tailwind CSS v4,
  TanStack Query v5, Zustand, React Router, self-hosted Barlow Condensed +
  Inter fonts, Vitest + Testing Library.
- **Backend:** FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, PostgreSQL 16,
  Redis 7, asyncpg, redis-py, httpx (Gemini moderation API), PyJWT,
  pwdlib/Argon2id, Pytest, Ruff, mypy.
- **Workers:** `simulator` (Python asyncio process, Redis Lua lease/fence,
  PostgreSQL row locks/transactions), `outbox` (PostgreSQL advisory-locked
  ordered batches → Redis Pub/Sub) and `ai-worker` (durable `ai_jobs` queue with
  renewable DB leases, grounded provider calls outside transactions, fenced
  result persistence and heartbeat).
- **AI moderation:** `GeminiModerationProvider` or optional
  `_GroqModerationProvider` (`app/ai/moderation.py`), selected by `AI_PROVIDER`
  (`gemini` default / `groq`); replaceable `ModerationProvider` interface
  (deterministic provider injected only in tests).
- **Grounded AI:** shared `GeminiJsonClient`/`GroqJsonClient` transports with
  `GeminiGroundedProvider`/`GroqGroundedProvider` (`app/ai/grounded.py`) for
  commentary, summaries and Ask the Match; pure validation, intent detection
  and deterministic fallbacks live in `app/services/ai_grounding.py`;
  retrieval/authorization/service logic lives in `app/services/ai_service.py`.
  A scripted provider is used only in tests; production selects the configured
  provider, missing keys/provider errors/invalid output fall back
  deterministically, and `ai-worker` defaults to deterministic fallback to avoid
  free-tier RPM contention with interactive moderation/Ask.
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
    ai/             moderation provider, shared Gemini JSON client, grounded
                    provider interface (Gemini) + deterministic test provider
    models/         SQLAlchemy models: user, match, scoring, engagement, ai
    schemas/        Pydantic request/response models (incl. AI contracts)
    services/       auth, cricket_engine, scoring_service, match_queries,
                    prediction_service, leaderboard_service, chat_service,
                    ai_grounding, ai_service
    simulator/      demo rosters, outcome generator, leader lease, runner
    realtime/       channels, outbox_publisher, Redis fan-out hub, /ws handler
    workers/        simulator_worker, outbox_worker and ai_worker entrypoints
  migrations/       Alembic revisions (0001_users, 0002_cricket,
                    0003_predictions_chat, 0004_grounded_ai)
  tests/            integration-first Pytest suite + independent reference replay
frontend/
  src/
    app/            route table and Query client
    components/     layout, auth, matches, UI primitives
    hooks/          session sync, matches, live WebSocket + replay controllers
    layouts/        app and auth shells
    pages/          landing, match centre, login, signup, admin, not found
    services/       typed API clients + live event parser
    store/          Zustand auth store
    types/          shared API and realtime types
  nginx.conf        production edge config (SPA fallback + proxy + headers)
scripts/
  seed_admin.py     environment-driven administrator bootstrap
  websocket_load_test.py  concurrent WS load + persistence-to-client latency probe
  moderation_smoke.py  real-key Gemini moderation smoke test (no key/text output)
docs/
  DATABASE_SCHEMA.md  implemented Phase 2–5 tables, constraints, event types, replay
  PHASE31_TEST_REPORT.md  measured Phase 3.1 test and load results
  PHASE4_FINAL_VERIFICATION.md  measured Phase 4 final verification and missing-key limitation
  PHASE5_FINAL_VERIFICATION.md  measured Phase 5 final verification and missing-key limitation
  FINAL_SUBMISSION_VERIFICATION.md  measured 26 Dec 2026 submission-readiness evidence and blockers
docker-compose.yml  isolated local stack (db, redis, backend, frontend, simulator, outbox, ai-worker)
Dockerfile.backend  backend/simulator/outbox/ai-worker image (Alembic upgrade on API entrypoint)
.env.example        environment template (copy to .env, never commit .env)
DEMO_GUIDE.md       evaluator demo sequence, expected results, failure backups
ARCHITECTURE.md     architecture, invariants and target design
IMPLEMENTATION_STATUS.md  phase tracker, evidence and honest limitations
```

## Quick start — isolated Docker stack

The Compose project is named **`krikbuzz-live`**. It uses its own containers,
bridge network and named volumes, so it can run alongside other local Docker
projects without collisions.

| Resource | Name / value |
|---|---|
| Containers | `krikbuzz-live-db-1`, `krikbuzz-live-redis-1`, `krikbuzz-live-backend-1`, `krikbuzz-live-frontend-1`, `krikbuzz-live-simulator-1`, `krikbuzz-live-outbox-1`, `krikbuzz-live-ai-worker-1` |
| Network | `krikbuzz-live-net` |
| Volumes | `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata` |
| PostgreSQL host port | `55432` (configurable with `POSTGRES_PORT`) |
| Redis host port | `56379` (configurable with `REDIS_PORT`) |
| API host port | `8000` (configurable with `BACKEND_PORT`) |
| Web host port | `5173` → container port `80` (configurable with `FRONTEND_PORT`) |

The `simulator`, `outbox` and `ai-worker` services start by default (not behind
a profile), use the backend image with worker entrypoints, depend on healthy
`db`/`redis`/`backend`, and are health-checked through their Redis heartbeat
keys (`krikbuzz:simulator:heartbeat`, `krikbuzz:outbox:heartbeat`,
`krikbuzz:ai:heartbeat`).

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

   - Web app: <http://localhost:5173> — shows the live `demo` match scores.
   - Match centre: <http://localhost:5173/matches/demo> — live scoreboard,
     ball-by-ball feed, predictions, leaderboard, fan chat, grounded AI
     commentary/Ask-the-Match/innings summaries and reconnect/gap-recovery
     status.
   - API health: <http://localhost:8000/api/health> → `{"status":"ok"}`
   - Match list: <http://localhost:8000/api/matches>
   - Ball history: <http://localhost:8000/api/matches/demo/balls?since=0>
   - Scorecard: <http://localhost:8000/api/matches/demo/scorecard>
   - Leaderboard: <http://localhost:8000/api/matches/demo/leaderboard>
   - Chat history: <http://localhost:8000/api/matches/demo/chat?limit=50>
   - AI commentary history: <http://localhost:8000/api/matches/demo/commentary?limit=100>
   - Innings summaries: <http://localhost:8000/api/matches/demo/summaries?limit=20>
   - Ask the Match: authenticated `POST /api/matches/demo/ask` with `{question}`
   - Live WebSocket (through Nginx): `ws://localhost:5173/ws?matchId=demo&since=0`
     (add `ready=1` for the `stream_ready` marker)
   - Readiness: <http://localhost:8000/api/health/ready> → database + Redis checks
   - OpenAPI docs: <http://localhost:8000/docs>

Chat requires a real Gemini API key with remaining quota. Set `GEMINI_API_KEY` in
`.env` before starting the stack; with an empty key, `POST /api/matches/demo/chat`
fails closed with HTTP `503` and the fixed detail
`"Chat moderation is temporarily unavailable. Please try again later."`
(existing history and the rest of the app keep working). The same fail-closed
`503` is returned when Google reports confirmed daily (RPD) quota exhaustion:
the first request records a bounded cooldown derived from `RetryInfo` (default
60 s when missing/malformed, capped at 24 h) and later requests skip the Gemini
call until the cooldown expires. Grounded AI uses the same key: with an empty key,
within quota cooldown, or on provider failure, the `ai-worker` and Ask-the-Match
still work using deterministic factual text explicitly labelled
`provider="fallback"` and `is_fallback=true` — never presented as Gemini output.
To verify a real key without exposing it, run from the repository root with
`GEMINI_API_KEY` exported in the shell:

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\moderation_smoke.py
```

On 26 Dec 2026 the configured Free Tier key was quota-exhausted, so this smoke
script exited `1` with a structured daily-quota provider error before checking
samples; retest after the quota reset or with a key/project that has remaining
quota. See [`DEMO_GUIDE.md`](DEMO_GUIDE.md) for the reliable demo sequence and
external-API failure backups.

The `backend` container runs `alembic upgrade head` before starting Uvicorn
(including migrations `0003_predictions_chat` and `0004_grounded_ai`).
The `simulator` container initializes the `demo` match/rosters idempotently on
first start and persists one delivery roughly every 2.5 seconds (at least one
per 3 seconds under normal local operation). It continues while no browser is
connected and resumes from PostgreSQL history after restarts. The `outbox`
container publishes persisted outbox rows to each match's Redis Pub/Sub channel
in insertion order (per-match advisory lock + `FOR UPDATE` batch), marks
`published_at`, and heartbeats `krikbuzz:outbox:heartbeat`. The `ai-worker`
container claims durable `ai_jobs` rows with a renewable database lease, builds
facts only from persisted PostgreSQL rows, calls the Gemini grounding provider
outside any transaction, validates output against those facts, and persists
each result plus its live outbox event in one fenced transaction; provider/missing-
key failures settle immediately as labelled deterministic fallback text, and it
heartbeats `krikbuzz:ai:heartbeat`. The `frontend` container serves the built
SPA through Nginx and proxies `/api` and `/ws` to the `backend` service on the
private Compose network.

Useful commands:

```powershell
docker compose logs -f simulator
docker compose logs -f outbox
docker compose logs -f ai-worker
docker compose logs -f backend frontend
docker compose restart simulator   # resumes history without duplicating seq
docker compose down                # stop containers, keep project volumes
docker compose down -v             # also delete this project's volumes (destructive)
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

### Simulator worker

With PostgreSQL and Redis running and migrations applied, start the worker in a
separate terminal (from `backend/`, with the virtualenv active and the host
`DATABASE_URL`/`REDIS_URL` from `.env`):

```powershell
python -m app.workers.simulator_worker
```

It initializes `demo` if missing and writes a delivery roughly every
`SIMULATOR_INTERVAL_SECONDS` (default 2.5s). Stop it with Ctrl+C; it releases
the Redis lease gracefully. Do not run both the local worker and the Compose
`simulator` service against the same `demo` match unless you expect them to
contend for the lease (only one holds leadership at a time; the other waits).

### Outbox publisher worker

With PostgreSQL and Redis running, start the publisher in a separate terminal
(from `backend/`, virtualenv active, host `DATABASE_URL`/`REDIS_URL` in `.env`):

```powershell
python -m app.workers.outbox_worker
```

It drains unpublished outbox rows in per-match ordered batches and marks them
published. Multiple publisher processes are safe (per-match advisory lock), but
normally run only one (the Compose `outbox` service or a local one).

### Grounded AI worker

With PostgreSQL and Redis running and migrations applied, start the AI worker in
a separate terminal (from `backend/`, virtualenv active, host
`DATABASE_URL`/`REDIS_URL` in `.env`):

```powershell
python -m app.workers.ai_worker
```

It polls `ai_jobs` every `AI_WORKER_POLL_INTERVAL_SECONDS` (default 0.25s),
claims due jobs with `FOR UPDATE SKIP LOCKED` and a renewable lease
(`AI_WORKER_LEASE_SECONDS`, default 30s), and heartbeats
`krikbuzz:ai:heartbeat`. Multiple workers are safe (idempotent results, fenced
final persistence); normally run only one (the Compose `ai-worker` service or a
local one). Without `GEMINI_API_KEY`, completed jobs persist labelled
`provider="fallback"` results; this is expected and is not AI-generated text.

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

Administrators can also trigger persisted deliveries with
`POST /api/matches/demo/simulate` (`Authorization: Bearer <admin token>`, JSON
body `{"count": 1}` up to `20`). Fans receive `403`; unauthenticated callers
receive `401`.

## Test accounts and logins

No default, shared or demo credentials are committed to this repository; tracked
configuration contains placeholders only.

- **Fan test account:** create one at `/signup` (or `POST /api/auth/signup`).
  Any valid email and policy-compliant password works; the server always assigns
  the `fan` role even if a role field is submitted.
- **Admin test account (optional):** seed one through the environment-driven
  `scripts/seed_admin.py` command above using your own `ADMIN_EMAIL` and
  `ADMIN_PASSWORD`, then sign in at `/login` and open `/admin`.
- Disposable fan accounts created during local verification live only in the
  local Docker volume and are not portable credentials.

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
| `DATABASE_URL` | `postgresql+asyncpg://…@localhost:55432/krikbuzz` | Used by local dev and scripts. Inside Compose the backend/simulator use `db:5432` automatically. |
| `REDIS_PORT` | `56379` | Host port mapped to Redis. |
| `REDIS_URL` | `redis://localhost:56379/0` | Local Redis URL. Inside Compose the backend/simulator use `redis:6379/0`. |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8000` / `5173` | Host ports exposed by Compose. |
| `CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON list of allowed browser origins. |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` only behind a controlled proxy. |
| `AUTH_RATE_LIMIT_ATTEMPTS` | `10` | Auth attempts allowed per client IP per rolling window. |
| `AUTH_RATE_LIMIT_WINDOW_SECONDS` | `60` | Auth rate-limit window in seconds. |
| `SIMULATOR_INTERVAL_SECONDS` | `2.5` | Delay between persisted simulator deliveries; must be `> 0` and `<= 3.0`. |
| `SIMULATOR_LEASE_TTL_SECONDS` | `10` | Redis leader-lease TTL in seconds; must be `> 2.0`. Renewed before each delivery. |
| `SIMULATOR_RETRY_SECONDS` | `1` | Retry/wait delay when lease acquisition fails or a delivery errors. |
| `OUTBOX_POLL_INTERVAL_SECONDS` | `0.1` | Publisher idle poll delay; `0 < x <= 5.0`. |
| `OUTBOX_BATCH_SIZE` | `200` | Max unpublished outbox rows published per match transaction (`1..1000`). |
| `OUTBOX_RETRY_SECONDS` | `1` | Publisher retry delay after a failed batch (`0 < x <= 30`). |
| `WEBSOCKET_BUFFER_LIMIT` | `1000` | Max live events buffered per WebSocket connection during replay/backpressure (`1..10000`); overflow closes the socket with `1013`. |
| `REALTIME_CHANNEL_PREFIX` | `krikbuzz:match` | Redis Pub/Sub channel prefix (`{prefix}:{matchId}:events`). Change when environments share one Redis server; Pub/Sub is not isolated by Redis DB number. |
| `CHAT_RATE_LIMIT_MESSAGES` | `5` | Chat messages allowed per user per rolling window (Redis Lua, fail closed). Every attempt reaching the handler counts, including moderation rejections. |
| `CHAT_RATE_LIMIT_WINDOW_SECONDS` | `10` | Rolling chat rate-limit window in seconds. |
| `AI_PROVIDER` | `gemini` | AI provider for backend chat moderation and Ask: `gemini` (default) or `groq`. Missing/invalid keys fail closed (moderation `503`) or settle as labelled deterministic fallback. |
| `GEMINI_API_KEY` | empty | Real Gemini API key for chat moderation and grounded AI (sent only in the `x-goog-api-key` header). Empty or quota-exhausted means chat POST fails closed with `503` and grounded AI jobs/Ask settle as labelled `provider="fallback"` deterministic text. Never commit the real key. |
| `GEMINI_MODEL` | `gemini-3.6-flash` | Gemini model used for structured moderation and grounded AI output. `gemini-2.0-flash` was shut down on June 1, 2026; override only with a currently supported model. |
| `GEMINI_API_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Configurable Gemini API base URL. |
| `GEMINI_TIMEOUT_SECONDS` | `8` | Gemini request timeout in seconds (`> 0`, `<= 60`). |
| `GEMINI_MAX_RETRIES` | `2` | Additional Gemini attempts on transport/timeout/temporary 429/5xx failures (`0..5`). Confirmed daily-quota (RPD) 429s are not retried and instead start a bounded process-local cooldown. |
| `GROQ_API_KEY` | empty | Optional Groq key used when `AI_PROVIDER=groq` (Bearer auth to Groq; load from untracked root `.env`). Never commit the real key. |
| `GROQ_MODEL` | `allam-2-7b` | Groq model for moderation and grounded output (`allam-2-7b` is the verified default). |
| `GROQ_API_BASE_URL` | `https://api.groq.com/openai/v1` | Groq OpenAI-compatible API base URL. |
| `GROQ_TIMEOUT_SECONDS` | `8` | Groq request timeout (`> 0`, `<= 60`). |
| `GROQ_MAX_RETRIES` | `2` | Additional Groq attempts on transient/429 failures (`0..5`). |
| `AI_WORKER_AI_PROVIDER` | `gemini` | Optional `ai-worker` provider isolation; defaults to Gemini with an empty key (fast deterministic fallback) so ~24 worker calls/min do not exhaust a shared free-tier Groq RPM pool. Set to `groq` with `AI_WORKER_GROQ_API_KEY` to enable Groq commentary/summaries. |
| `AI_WORKER_GROQ_API_KEY` / `AI_WORKER_GEMINI_API_KEY` | empty | Provider keys for `ai-worker` only (isolated from interactive moderation/Ask). |
| `AI_WORKER_POLL_INTERVAL_SECONDS` | `0.25` | `ai-worker` idle poll delay (`> 0`). |
| `AI_WORKER_LEASE_SECONDS` | `30` | Renewable processing lease for a claimed `ai_jobs` row; also the fencing token value (`> 0`). |
| `AI_WORKER_RETRY_SECONDS` | `2` | Base delay before retrying an unexpected failed job; backs off exponentially up to `AI_WORKER_MAX_ATTEMPTS`. |
| `AI_WORKER_MAX_ATTEMPTS` | `3` | Maximum processing attempts per job before it is marked `failed`. |
| `ASK_RATE_LIMIT_REQUESTS` | `10` | Ask-the-Match requests allowed per user per rolling window (Redis Lua, fail closed `503`). |
| `ASK_RATE_LIMIT_WINDOW_SECONDS` | `60` | Ask-the-Match rolling rate-limit window in seconds. |
| `ASK_MAX_QUESTION_LENGTH` | `500` | Maximum sanitized Ask-the-Match question length (`422` beyond it). |
| `VITE_API_BASE_URL` | empty | Frontend API base URL. Empty means same-origin (`/api...`). |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | commented out | Consumed only by `scripts/seed_admin.py` in the shell where it runs. |

Gemini quota handling is process-local and keyed by `(base_url, model, sha256(api_key))`
with at most 64 cooldown entries; the cooldown uses `RetryInfo.retryDelay`
(capped at 24 h) or 60 s when missing/unparseable. `backend` and `ai-worker` keep
separate cooldowns and both reset on container restart. Transient transport,
timeout and HTTP 500/502/503/504 failures, and temporary 429 rate limits (for
example RPM/TPM), keep the existing bounded retry behaviour.

Later-phase variables (`VAPID_*`, etc.) are documented as comments in
`.env.example` and are not used yet.

## API contract status

Frozen paths from `AGENTS.md` — implemented rows return real persisted data only:

| Method | Path | Status |
|---|---|---|
| `GET` | `/api/health` | **Live** — exactly `{"status":"ok"}`. |
| `POST` | `/api/auth/signup` | **Live** — returns bearer token + user; always creates `fan`; `409` on duplicate email. |
| `POST` | `/api/auth/login` | **Live** — `401` on bad credentials; rate limited. |
| `GET` | `/api/matches` | **Live** — persisted matches with teams/scores; `[]` only if no match rows exist. |
| `GET` | `/api/matches/:id/balls?since=<seq>` | **Live** — `{"balls":[...]}` with every persisted ball `seq > since` in ascending order; no arbitrary page limit. |
| `POST` | `/api/matches/:id/simulate` | **Live** — admin only (`401`/`403` enforced); optional `{"count": 1..20}`; persists validated deliveries. |
| `WS` | `/ws?matchId=<id>&since=<seq>` | **Live** — delivers stored `{"type":"ball","seq":N,...}` events; confirms live channel, replays persisted balls after `since`, drains live buffer skipping `seq <= lastSeq`. Optional JWT via `Authorization: Bearer` or `token` query. Close codes: `4400` bad params, `4401` invalid/revoked token, `4404` unknown match, `1013` overflow/retry later, `1011` infrastructure error. |
| `POST` | `/api/matches/:id/predictions` | **Live** — auth required; frozen body `{innings, over, bucket}` (`0-5`/`6-10`/`11+`); only next upcoming over from persisted state; `404` unknown match, `409` locked/future/duplicate/ended innings, `422` invalid body; match-row lock serializes against delivery writes. |
| `GET` | `/api/matches/:id/leaderboard` | **Live** — public (optional bearer token; invalid token `401`); persisted scored rows only; rank, user, total points, made/exact/correct, accuracy; optional `limit`/`offset`; `current_user` included; `404` unknown match. |
| `POST` | `/api/matches/:id/chat` | **Live** — auth required; body `{text}` sanitized 1..280 chars; Redis limiter 5/10 s fail closed (`429` with numeric `Retry-After`, `503` if Redis down); mandatory real Gemini moderation (`422` rejected, `503` missing key/provider failure/quota cooldown — never saved/broadcast). Confirmed daily-quota 429s are not retried and subsequent requests skip Gemini during the bounded cooldown; the fixed `503` detail is preserved. Accepted message + `chat` outbox event commit atomically. |
| `POST` | `/api/matches/:id/ask` | **Live** — auth required (checked before body validation); body `{question}` sanitized to 1..500 chars; `404` unknown match, `422` invalid/empty too long; per-user Redis limiter default 10/60 s fail closed (`503`), `429` + numeric `Retry-After` and `X-RateLimit-*`; controlled retrieval answers supported intents only from persisted facts, unsupported questions return the fixed refusal (`refused=true`); missing key/provider failure/invalid output returns deterministic factual fallback labelled `provider="fallback"`, `is_fallback=true`. |

Backward-compatible extras live now:

- `GET /api/health/ready` — probes PostgreSQL and Redis.
- `POST /api/auth/logout` — `204`, revokes the presented token in Redis (fails closed with `503` if revocation cannot be persisted).
- `GET /api/auth/me` — current public user profile.
- `GET /api/admin/overview` — admin only; live user counts, environment and server time.
- `GET /api/matches/:id` — match/cycle/innings detail (also the response `match` field of `/simulate`).
- `GET /api/matches/:id/scorecard?cycle=N` — scorecard replayed from persisted balls (defaults to the live/latest cycle).
- `GET /api/matches/:id/stats?cycle=N` — cycle and per-innings statistics replayed from persisted balls.
- `GET /api/matches/:id/predictions` — auth only; backend-derived open over/state, current prediction, last settled, current-cycle history (newest 50) and cumulative points.
- `GET /api/matches/:id/chat?limit=&before=&after=` — public accepted history ascending with pagination and `has_more`.
- `GET /api/matches/:id/commentary?limit=&after_seq=` — public persisted grounded commentary ascending by `seq` (`limit` 1..200 default 100, optional `after_seq` cursor); `404` unknown match; rows include `provider`/`is_fallback`/`model`.
- `GET /api/matches/:id/summaries?limit=` — public persisted innings summaries newest first (`limit` 1..50 default 20) with exactly three highlights each; `404` unknown match.
- `WS /ws` live frames — existing ball/lifecycle frames plus `{"type":"chat",...}`, `{"type":"leaderboard","match_id":...}`, `{"type":"commentary",...}` and `{"type":"innings_summary",...}` (live only; ball `seq` replay unchanged). Commentary/summary history is recovered over REST after reconnect.

Interactive documentation is available at `/docs` while the backend is running.

## Testing and checks

Start the isolated infrastructure once (`docker compose up -d db redis`); the
backend suite creates/migrates its own `krikbuzz_test` database and uses Redis
database 15 (it never reads or modifies the development `krikbuzz` data).

```powershell
# Backend
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy app

# Frontend
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build

# 50-client WebSocket load/latency probe against the running Docker stack
cd ..
.\backend\.venv\Scripts\python.exe .\scripts\websocket_load_test.py `
  --clients 50 --rewind 40 --duration 75 --json-out "$env:TEMP\krikbuzz-load.json"

# Real Gemini moderation smoke test (requires GEMINI_API_KEY exported; prints no key/text)
.\backend\.venv\Scripts\python.exe .\scripts\moderation_smoke.py
```

The probe exits non-zero on any missing delivery, duplicate, out-of-order frame,
disconnect, malformed frame, clock-skewed sample or sub-second latency miss, and
prints p50/p95/max persistence-to-client latency.

### Verified results (final submission verification 2026-12-26; earlier phases retained)

- **Submission readiness verification (measured 2026-12-27):** fixes committed
  and pushed to `main` at `70bea88`; subsequent provider/labelling fix and docs
  in the follow-up commit. Full backend suite **329 passed** (`pytest -q`)
  against real PostgreSQL 16 and Redis 7; `ruff check app tests migrations`
  clean; `ruff format --check app tests migrations` clean (97 files); `mypy app`
  clean (66 source files); frontend `npm run typecheck` and `npm run lint`
  clean; **103 passed**
  across **13 test files** (Vitest 5.1.2); `npm run build` succeeds. All seven
  Docker services healthy; `/api/health` and `/api/health/ready` green through
  Nginx; live smoke verified signup/login/role enforcement/logout revocation,
  demo match + persisted ball history, prediction submit + state, leaderboard,
  WebSocket live ball delivery, scorecard/stats/commentary/summaries, and Groq
  provider selection from root `.env` (`_GroqModerationProvider` +
  `GroqGroundedProvider`; Gemini provider selection verified by override).
  Live Groq moderation verdicts were verified (benign `allowed=true`, abusive
  `allowed=false`); live Groq Ask is verified after the provider-label fix.
  `ai-worker` defaults to deterministic fallback to avoid Groq free-tier 429s
  starving moderation/Ask. Production deployment remains blocked (no hosting
  credentials/config). Details in `docs/FINAL_SUBMISSION_VERIFICATION.md`.
- **Final submission verification (measured 2026-12-26):** full backend suite
  **326 passed** (`pytest -q`, 34 third-party deprecation warnings, 286.36 s)
  against real PostgreSQL 16 and Redis 7; `ruff check app tests` clean;
  `ruff format --check app tests` → **90 files already formatted**; `mypy app`
  → success, no issues in **66 source files**. Frontend `npm run typecheck` and
  `npm run lint` clean; **71 passed** across **11 test files** (Vitest 5.1.2);
  `npm run build` succeeds (146 modules). Full details in
  [`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md).
- **Quota-aware Gemini moderation (measured 2026-12-26):** parser/retry/cooldown
  tests cover daily RPD 429 with no retry, `RetryInfo` parsing, missing/malformed
  error JSON, default 60 s cooldown, 24 h cap, cooldown shared across client
  instances, RPM/TPM temporary 429 retries, ordinary 500/503 transient retries,
  rejection, and fail-closed unavailable-provider paths. Focused runs:
  `tests/test_moderation.py tests/test_ai_provider.py` **119 passed**;
  `tests/test_chat.py` **10 passed** (including mocked real-provider daily-quota
  429 → fixed `503` twice with one upstream call and zero chat/outbox rows).
- **Live Docker stack (measured 2026-12-26):** rebuilt backend/simulator/outbox/
  ai-worker images (frontend unchanged); all **seven** services `healthy`;
  `/api/health` via Nginx → `200 {"status":"ok"}`; `/api/health/ready` →
  database and Redis `ok`. Live end-to-end script through Nginx: **53/53 checks
  passed** — auth/signup/role enforcement, admin simulate, match/balls/scorecard/
  stats, live WebSocket ball + commentary frames, reconnect replay + transition
  to new live ball, invalid/unknown/invalid-since close codes (`4400`/`4404`),
  enqueue/submit/settle predictions (observed `actual_bucket=6-10`,
  `points=3`) and public leaderboard, Ask supported/refusal/validation/401/404,
  commentary/summaries ordering and honest labels, logout revocation. A
  separate live Redis interruption drill passed **9/9 checks**: readiness `503`
  while stopped; authenticated chat/Ask fail closed `503` at the revocation
  check; WebSocket closes `1011`; after restart readiness `200`, chat reaches
  the limiter/fixed moderation-quota `503`, and a fresh WebSocket receives
  `stream_ready` plus a live ball.
- **Live Fan Chat on 2026-12-26 (fail-closed while quota exhausted):** first
  authenticated POST through Nginx made **one** upstream Gemini call (HTTP 429),
  logged `Gemini moderation daily quota exhausted (HTTP 429); pausing requests
  for 11295s`, returned `503` with the exact fixed detail; the next POST logged
  `skipped request during daily quota cooldown`, made no upstream call and
  returned the same `503`. Chat history stayed `0` rows and `chat_messages` /
  `outbox_events(event_type=chat)` remained empty. `scripts/moderation_smoke.py`
  exited `1` with a daily-quota provider error (no retries, no secret output).
  `ai-worker` skipped upstream during cooldown and settled labelled fallback
  commentary for continuing deliveries. Live accepted/rejected Gemini chat
  verdicts remain **unverified** until quota resets; mocked-transport tests cover
  those paths. See [`DEMO_GUIDE.md`](DEMO_GUIDE.md) for the retest steps.
- **Real Gemini grounded-AI evidence (24–26 Dec 2026):** the local DB contained
  **6 persisted `provider="gemini"` commentary rows** (`model="gemini-3.6-flash"`,
  `is_fallback=false`, seq 20204, 20207, 20400, 20401, 20405, 20410) generated
  before the daily quota was exhausted; all later rows settled as labelled
  `provider="fallback"`. Real Gemini innings summaries and Ask answers were not
  observed before exhaustion; their provider/validation paths are covered by
  mocked-transport tests only.
- **Phase 5 backend (measured 2026-12-23):** `pytest -q` → **277 passed**
  against real PostgreSQL 16 and Redis 7 (203 existing through Phase 4 + **74
  new collected Phase 5 tests** across `tests/test_ai_grounding.py` (20),
  `tests/test_ai_provider.py` (39), `tests/test_ai_api.py` (14) and one new
  WebSocket test in `tests/test_realtime_ws.py`). Coverage includes grounding
  and output validation against facts, deterministic fallbacks for every
  delivery type and both innings, commentary/summary/Ask contracts and strict
  request sanitization, Gemini provider framing/header/timeout/retries/
  malformed-output handling with mocked HTTP transport, durable job
  claim/lease/fencing/retry/idempotency behaviour, API auth/limit bounds/404/
  422/429/503 paths, history ordering, per-user Ask rate limiting and live
  commentary/summary WS delivery with balls-only replay. `ruff check app
  tests` clean; `ruff format --check app tests migrations` → **95 files already
  formatted**; `mypy app` → no issues in **66 source files**.
- **Phase 5 frontend (measured 2026-12-23):** TypeScript typecheck and ESLint
  clean; **71 passed** tests across **11 files** (Vitest 5.1.2); production
  Vite build succeeds (146 modules). New `src/test/ai.test.ts` and
  `src/test/aiFeatures.test.tsx` plus extended live parser/replay tests cover
  commentary/summary merge/dedupe, newest-first display, honest provider/
  fallback labels, loading/error/retry/empty states, unauthenticated Ask
  prompt, empty-input validation, loading → grounded/fallback/refusal states,
  401/429/503 handling, reconnect resync of commentary/summaries, and live
  commentary/summary event dispatch without touching ball sequencing.
- **Phase 5 live Docker stack (2026-12-23):** rebuilt backend/frontend images;
  all **seven** services (`db`, `redis`, `backend`, `frontend`, `simulator`,
  `outbox`, `ai-worker`) report `healthy`; backend entrypoint applied migration
  `0004_grounded_ai`. Through Nginx `/api/health` → `200 {"status":"ok"}`. At
  a DB snapshot during verification: `ai_jobs = 13,941` (all `completed`, 0
  pending/processing/failed), `ai_commentary = 13,821` (all
  `provider='fallback'`, `is_fallback=true`, 0 `gemini`), `innings_summaries =
  120` (all fallback, exactly three highlights each), and all `13,941` AI
  outbox rows published (counts keep growing with the simulator). The
  `ai-worker` heartbeat `krikbuzz:ai:heartbeat` is present and new balls settle
  in roughly 2–3 s.
- **Phase 5 live HTTP/WS checks through Nginx:** API verification script
  reported **ALL PASS** — 404 for unknown match history, limit bound `422`,
  ascending commentary with `after_seq`, labelled rows, summaries with three
  highlights, Ask auth checked before body validation (`401`), unknown match
  `404`, empty/over-long `422`, unsupported question fixed labelled refusal,
  supported question sanitized and labelled fallback without key, per-user
  `429` with numeric `Retry-After`/`X-RateLimit-*`, remaining quota allowed,
  commentary still reachable. WS verification script reported **ALL PASS** —
  `ready=1` handshake replays balls only before `stream_ready`, live
  `commentary` frame arrives from outbox/Redis with valid payload and `seq`, a
  tail connection receives live frames only, and no commentary is replayed. A
  dedicated watcher observed a live `innings_summary` frame (cycle 60, innings
  1, `provider="fallback"`, `is_fallback=true`, `model=null`, three highlights)
  alongside 91 live ball/commentary frames, 1 `innings_completed` and 1
  `innings_summary`.
- **Phase 5 final 50-client WS probe** (`scripts/websocket_load_test.py`, 60 s
  Docker stack through Nginx, measured 2026-12-23): 50/50 clients ready, 25
  persisted deliveries in ground truth (`seq 13741..13765`), 1,300 ball frames
  and 1,518 lifecycle/non-ball frames; **0 missing, 0 duplicates, 0
  out-of-order, 0 raw gaps, 0 malformed, 0 disconnects**; live
  persistence-to-client latency (1,200 samples) **p50 0.116 s, p95 0.164 s,
  max 0.206 s** (all ≤ 1 s) → **PASS**.
- **Phase 5 live browser (`/matches/demo`):** real match centre showed
  `LIVE` connection, 100 → 239 commentary items and 20 innings summaries from
  persisted rows, summary entries with three grounded highlights, and honest
  fallback labels (never `AI · Gemini` without a real provider). Signed in as a
  fresh disposable fan, the Ask panel moved from empty to a supported question
  answered with persisted current-score facts and an explicit `DETERMINISTIC
  FALLBACK` notice (`data-state="fallback"`, `data-provider="fallback"`,
  `data-fallback="true"`, `data-refused="false"`); an unsupported question
  returned the fixed refusal (`data-state="refused"`, `data-refused="true"`);
  pressing Ask with empty input showed the inline validation error without an
  API call (network log had exactly the two `200` Ask POSTs). Live commentary
  kept advancing during the session (e.g. over 16.4, `#13847`).
- **Real Gemini grounded-AI calls at Phase 5 time (2026-12-23):** **not
  executed** because no `GEMINI_API_KEY`/`GOOGLE_API_KEY` was available then;
  only labelled fallback paths and mocked-transport provider tests were
  exercised. A key was later configured and 6 real `gemini-3.6-flash`
  commentary rows were persisted on 24–26 Dec 2026 (see final submission
  verification above). Historical Phase 5 record:
  [`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md).

Phase 4 evidence (measured 2026-12-22, retained):

- **Backend:** **203 passed** tests against real PostgreSQL 16 and Redis 7
  (153 existing through Phase 3.1 + **50 new Phase 4 tests**). Phase 4 tests
  cover bucket/scoring matrix (exact 10 / adjacent 3 / otherwise 0), prediction
  auth/validation/state, duplicate/locked/future/ended `409`s, full
  submit→lock→reveal flow, three-bucket settlement with extras and leaderboard
  ranking/tie-break/accuracy, idempotent settlement and reconcile recovery,
  partial final over settlement, concurrent duplicate and multi-user
  submissions, prediction vs first-delivery serialization on the shared match
  row lock, chat sanitization/snapshot/outbox atomicity, exact 280 vs 281
  characters, moderation rejection `422` consuming rate-limit slots, moderation
  failure/missing key `503` fail-closed, 6th-message `429` and per-user
  independence, atomic concurrency limiting, Redis-unavailable `503` without
  moderation call, chat history pagination, Gemini provider framing/auth
  header/schema/strict validation/retries/safety blocks/safe logs (mocked HTTP
  transport), and real Uvicorn WS live chat/leaderboard with balls-only replay.
  Ruff check, Ruff format for new files where checked, and mypy (58 source
  files) are clean.
- **Frontend:** TypeScript typecheck and ESLint clean; **58 passed** tests
  across **9 files** (Vitest 5.1.2); production Vite build succeeds (142
  modules). Phase 4 tests cover prediction panel states/submission/late `409`
  refresh/WS over transition, leaderboard rows/ties/current fan/loading/error/
  empty/WS refresh without duplicate rows, chat history/escaping/older pages/
  POST+WS id dedupe/422/503/429 countdown/reconnect catch-up/offline state, and
  chat/leaderboard event parsing and replay dispatch.
- **50-client load probe** (`scripts/websocket_load_test.py`, 60 s Docker API
  through Nginx, rebuilt Phase 4 stack, measured 2026-12-22): 50/50 clients
  connected and ready, 25 persisted deliveries in ground truth, 1,300 ball
  frames, **0 missing, 0 duplicates, 0 out-of-order, 0 raw gaps, 0
  disconnects**; live persistence-to-client latency **p50 0.113 s, p95
  0.157 s, max 0.168 s** (every sample ≤ 1 s) → **PASS**.
- **Docker/live stack:** rebuilt backend/frontend/simulator/outbox images; all
  six services (`db`, `redis`, `backend`, `frontend`, `simulator`, `outbox`)
  report `healthy`; backend entrypoint applied migration `0003_predictions_chat`.
  Through Nginx: `/api/health` → `200 {"status":"ok"}`; demo leaderboard and
  chat history → `200`; predictions without auth → `401`. Retained Phase 3.1
  evidence (still valid): 50-client 75 s probe 0 loss, two API instances split
  25/25 zero loss, Redis outage reconnect replay, browser reconnect
  `Reconnecting` → `Live` without gap alert; details in
  [`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md).
- **Real AI moderation smoke test at Phase 4 time (2026-12-22):** **not
  executed** because no real `GEMINI_API_KEY`/`GOOGLE_API_KEY` was available
  then; only the script's missing-key path was verified (no network request).
  The smoke script covers normal discussion, cricket criticism, harassment,
  hate, threats and targeted degradation. Gemini provider behavior is covered
  by mocked-transport unit tests and fail-closed API tests. Current 26 Dec 2026
  status: real key reached Google but Free Tier daily quota was exhausted
  (script exited `1`, chat fail-closed `503`); no live accepted/rejected verdict
  is claimed until retested with available quota.
- **Final verification pass (2026-12-22):** live backend and browser checks were
  rerun against the Docker stack through Nginx: predictions submit/lock/settle
  and live leaderboard refresh, missing-key chat `503` with no DB/outbox writes,
  6th-attempt `429` with numeric `Retry-After`, Redis interruption fail-closed
  recovery and reconnect history resync, plus a fresh 50-client WS probe
  (**PASS**, p50 0.109 s / p95 0.157 s / max 0.174 s). Full details and the
  unverified real-key items are in
  [`docs/PHASE4_FINAL_VERIFICATION.md`](docs/PHASE4_FINAL_VERIFICATION.md).
- **Full-cycle verification:** tests complete a seeded full T20 cycle (~two
  innings, realistic runs/boundaries/extras/wickets), roll over into cycle 2
  while preserving older history, and verify the global `seq` continues and both
  completed scorecards agree with independent replay.

Detailed evidence, limitations and the phase roadmap are in
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md),
[`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md),
[`docs/PHASE4_FINAL_VERIFICATION.md`](docs/PHASE4_FINAL_VERIFICATION.md) and
[`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md).

## Known limitations (reviewed 2026-12-26; Phases 6–8 not started)

- **Live Gemini quota exhaustion (26 Dec 2026):** a real Gemini key is configured
  locally and **6 real `gemini-3.6-flash` grounded commentary rows** were
  persisted on 24 and 26 Dec 2026, but the Google Free Tier daily limit (20 RPD)
  is exhausted. Live chat accepted and rejected moderation verdicts therefore
  could **not** be re-verified against Google on 26 Dec 2026:
  `scripts/moderation_smoke.py` exits `1` with a daily-quota provider error and
  chat POST returns fail-closed `503` with the exact fixed detail. Quota-aware
  handling prevents retries and repeated upstream calls during a bounded
  process-local cooldown (default 60 s if `RetryInfo` is missing/unparseable,
  from `RetryInfo` when present, capped at 24 h, max 64 entries, hashed key;
  separate cooldowns in `backend` and `ai-worker`, lost on restart). Temporary
  RPM/TPM 429s and transient transport/timeout/5xx failures still retry. After
  quota resets (~13:30 IST / 08:00 UTC on 26 Dec 2026 in the observed
  `RetryInfo`), rerun the smoke script and one benign + one abusive signed-in
  chat POST to confirm real verdicts. Do not bypass moderation or commit `.env`.
  Mocked-transport tests cover accepted/rejected decisions, parser edge cases,
  RetryInfo, cooldowns and fail-closed `503`; grounded AI commentary/summaries/Ask
  without a usable provider persist/return clearly labelled deterministic
  fallback text (never labelled AI-generated). Real Gemini summaries and Ask
  answers were not observed before quota exhaustion. Moderation is synchronous
  on the chat POST path (bounded by timeout/retries) and runs after the rate
  limiter, so rejected attempts consume rate-limit slots.
- **Grounded AI queue/cost/delivery notes:** the `ai_jobs` queue is durable and
  async, so commentary/summaries can lag ball delivery (observed ~2–3 s per new
  ball locally without a key). Migration `0004_grounded_ai` backfills pending
  jobs for all pre-existing balls and completed innings; the worker drains that
  backlog at its own pace (with no key these settle as fallbacks). AI outbox
  frames (`commentary`, `innings_summary`) are live-only and recovered by REST
  history after reconnect; ball replay stays balls-only. Ask answers are not
  persisted and have no conversation memory; unsupported/out-of-scope questions
  return the fixed refusal. Ask rate limiting counts every authenticated request
  for an existing match after body validation, including unsupported questions
  and provider failures.
- **Chat/leaderboard/AI recovery:** `chat`, `leaderboard`, `commentary` and
  `innings_summary` WS frames are live-only (no ball `seq`, not replayed). After
  reconnect the frontend refetches recent chat/commentary/summaries history and
  re-queries persisted leaderboard/prediction state; at-least-once outbox
  duplicates are harmless because chat is de-duplicated by message id,
  commentary by id/`seq`, summaries by id/innings id, and leaderboard refresh
  replaces state. Leaderboard aggregates all cycles of the match; only fans with
  scored predictions appear, and prediction history in state is the 50 newest
  current-cycle rows.

- **Realtime semantics:** outbox publishing is at-least-once (a crash between
  Redis publish and DB commit may republish a batch); server and clients
  de-duplicate ball events by `seq`, so duplicates are expected and harmless.
  Lifecycle events carry no `seq` and are live-only (not replayed after
  reconnect); the match centre reconciles via the scorecard instead. If Redis
  Pub/Sub fails, open sockets close (`1011`) and clients reconnect with
  `since` using exponential backoff with jitter; there is no automatic
  server-side resume. There is no WebSocket connection rate limit yet. Load
  was measured from one host over loopback (50 clients), not WAN or 100k-user
  scale.
- **Simplified cricket model:** no free hits, DLS, Super Over, substitutions,
  retired hurt, obstruction/timed-out or overthrows beyond explicit extras;
  non-run-out dismissals are accepted only on legal deliveries; wide/no-ball
  running parity follows the documented extras convention.
- **Probabilistic demo simulator:** outcomes are realistic but fictional and
  random; it is not a replay of a real match. Match state resumes from PostgreSQL
  on restart, but the RNG stream is not persisted. Delivery cadence assumes a
  healthy local stack; stopping the simulator or losing infrastructure pauses
  writes (no backfill), and the next delivery continues at the next `seq`.
- **Match centre scope:** the page shows the live/latest innings with a bounded
  delivery window (60 fetched, 200 rendered) and one scorecard view; there is
  no full-history browser, per-over pagination UI or stats page yet.
- **Replay per request:** `/scorecard` and `/stats` replay all persisted balls
  for the selected cycle on each request; adequate at T20/demo scale, not tuned
  for very long histories or 100k-user production load yet. WebSocket replay
  similarly loads all `seq > since` ball rows with no page limit.
- **Admin simulate** persists 1–20 deliveries synchronously per request under
  the same locks as the simulator; it is an operator trigger, not a high-traffic
  path, and does not take the simulator leader lease.
- **Token storage trade-off:** tokens live in `localStorage` to match the
  token-in-JSON contract (mitigated by React escaping, strict CSP, short token
  lifetime and logout revocation; an HttpOnly cookie/BFF is a future hardening
  path).
- No refresh-token rotation yet; an expired token requires signing in again.
- Local Compose serves HTTP only; HTTPS/WSS, managed PostgreSQL/Redis, secret
  management and CI/E2E/browser suites are later phases (7–8). Phases 6–8 (PWA,
  Web Push, voice, hardening, production deployment) are not implemented; the app
  currently runs on the developer's machine via Docker Compose only. Railway CLI
  is not installed/authenticated on the build machine and no hosting token is
  available; the exact Railway runbook is in
  [`docs/RAILWAY_DEPLOYMENT.md`](docs/RAILWAY_DEPLOYMENT.md).
- Local development/verification data (simulator history, disposable fan
  accounts, real Gemini commentary rows) exists only in the local Docker volume
  and is not committed; a fresh checkout with an empty database gets simulated
  `demo` data from the simulator and fallback/no-key behaviour until a key with
  remaining quota is configured.

## Documentation

- [`AI_USAGE_LOG.md`](AI_USAGE_LOG.md) — AI usage disclosure (development
  assistance and runtime AI providers, grounding and fallback behaviour).
- [`DEMO_GUIDE.md`](DEMO_GUIDE.md) — concise evaluator demo sequence, expected
  results and external-API failure backups.
- [`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md)
  — measured verification evidence (26–27 Dec 2026) and remaining blockers.
- [`docs/RAILWAY_DEPLOYMENT.md`](docs/RAILWAY_DEPLOYMENT.md) — exact Railway
  production deployment runbook and verification checklist.
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — invariants, data flow, implemented
  engine/simulator/outbox/WebSocket/AI design, schema summary, security model,
  scaling notes and trade-offs.
- [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md) — implemented Phase 2–5
  tables (including predictions, scores, chat and grounded AI), constraints,
  indexes, outbox event types and publication, sequence/replay strategy.
- [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) — phase tracker, test
  evidence, known gaps and next-phase gate.
- [`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md) — live
  Phase 5 verification evidence, fallback behaviour and the missing-key
  limitation.
- [`AGENTS.md`](AGENTS.md) — binding development rules.
