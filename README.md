# Krikbuzz Live

A live T20 cricket match centre built for **India AI Open Round 2 — Full Stack Developer (Build)**.

> **Current status: Phases 0, 1, 2, 3 and 3.1 complete.** Accounts, server-side
> roles, the isolated Docker stack, the T20 cricket scoring engine, persisted
> match/ball history APIs, the autonomous `demo` simulator, the transactional
> outbox publisher worker, Redis Pub/Sub per-match fan-out, the `/ws`
> WebSocket live feed and the React live match centre (replay-safe
> reconnect/gap recovery) are live against real FastAPI, PostgreSQL and Redis
> services. Predictions, moderated chat and grounded AI arrive in later phases
> and require explicit developer approval before work starts. See
> [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) for the phase-by-phase
> source of truth.

## What works today

| Area | Delivery through Phase 3.1 |
|---|---|
| API | `GET /api/health` returns exactly `{"status":"ok"}`. Readiness at `/api/health/ready` probes PostgreSQL and Redis. |
| Accounts | Signup, login, `GET /api/auth/me` and logout with JWT (`HS256`) and Argon2id password hashing. |
| Security | Every authenticated request reloads the user and role from PostgreSQL. New signups are always `fan`; a submitted `role` is ignored. Admin routes return `403` for fans. Logout revokes the token's `jti` in Redis until expiry. Auth endpoints are rate limited with an atomic Redis sliding window (`429` + `Retry-After`). |
| Scoring engine | Pure T20 rule engine: legal/illegal deliveries, runs, wides, no-balls, byes, leg-byes, all six wicket types including run-outs at either end, strike rotation, over-end swap, new-batter placement, innings completion at 10 wickets / 20 overs / target, scorecards (batting, bowling with maidens/economy, extras, fall of wickets, current over). |
| Autonomous simulator | Dedicated `simulator` worker persists deliveries for match id `demo` every ~2.5s (≤3s) using two 11-player fictional teams, independent of browser connections. Redis leader lease + fence with a PostgreSQL fencing token guarantees a single writer; restarts resume from persisted state and keep the global `seq` increasing. |
| Read APIs | `GET /api/matches` lists persisted matches with team scores; `GET /api/matches/:id`; `GET /api/matches/:id/balls?since=N` returns every persisted ball after `since` in ascending `seq` (no page limit); `GET /api/matches/:id/scorecard` and `/stats` replay persisted balls. Admin-only `POST /api/matches/:id/simulate` persists 1–20 deliveries. |
| Persistence | PostgreSQL source of truth with Alembic migration `0002_cricket` (`matches`, `match_cycles`, `teams`, `players`, `innings`, `balls`, transactional `outbox_events`). Schema reference: [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md). |
| Realtime | Dedicated `outbox` worker drains unpublished outbox rows per match in insertion order (transaction advisory lock + `FOR UPDATE` batches), publishes JSON to Redis Pub/Sub, marks `published_at` atomically after publish (at-least-once) and heartbeats `krikbuzz:outbox:heartbeat`. `WS /ws?matchId=<id>&since=<seq>` confirms the live channel, replays persisted ball events after `since`, drains buffered live events skipping `seq <= lastSeq`, validates optional JWT/revocation/DB-active-user tokens, and closes with explicit codes (`4400`, `4401`, `4404`, `1013`, `1011`). Opt-in `ready=1` adds a `stream_ready` marker after replay; ball payloads include authoritative `innings_state`. Nginx proxies `/ws` with Upgrade headers. |
| Live match centre | `/matches/:matchId` React page: bounded initial sync (detail + latest-delivery window + replayed scorecard), WebSocket feed with exponential-backoff reconnect and jitter, duplicate suppression, sequence-gap detection with buffered live events and PostgreSQL replay recovery, stale-scorecard guards, live scoreboard (score, overs, run rate, batters, bowler, current over, last delivery), ball-by-ball feed and recent-deliveries strip. Only authoritative backend state is displayed; no cricket scoring runs in the browser. |
| Admin | Environment-driven `scripts/seed_admin.py`, admin-only `GET /api/admin/overview` with live account totals and admin-only match simulation. |
| Frontend | Responsive dark broadcast theme with landing page bound to real `/api/matches`, the live match centre above, login/signup forms, session persistence, route guards and protected admin console. |
| Docker | Isolated Compose project named `krikbuzz-live` with six default services (`db`, `redis`, `backend`, `frontend`, `simulator`, `outbox`), dedicated network, volumes and host ports. |
| Load probe | `scripts/websocket_load_test.py` opens N concurrent `/ws` clients, verifies every persisted delivery against REST ground truth, and reports missing/duplicate/out-of-order counts with p50/p95/max persistence-to-client latency. |

`GET /api/matches` returns `[]` only when the database has no persisted matches
(for example a fresh database queried without the simulator). The default Docker
stack starts the simulator automatically, which idempotently initializes `demo`,
so the landing page shows real persisted scores — never fabricated data.
Outbox rows are published to Redis by the `outbox` worker and streamed over
`/ws`; the match centre consumes that feed with replay-safe recovery, while
predictions, leaderboard, chat and AI are not built yet.

## Stack

- **Frontend:** React 19, Vite 6, TypeScript (strict), Tailwind CSS v4,
  TanStack Query v5, Zustand, React Router, self-hosted Barlow Condensed +
  Inter fonts, Vitest + Testing Library.
- **Backend:** FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, PostgreSQL 16,
  Redis 7, asyncpg, redis-py, PyJWT, pwdlib/Argon2id, Pytest, Ruff, mypy.
- **Workers:** `simulator` (Python asyncio process, Redis Lua lease/fence,
  PostgreSQL row locks/transactions) and `outbox` (PostgreSQL advisory-locked
  ordered batches → Redis Pub/Sub).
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
    models/         SQLAlchemy models: user, match, scoring
    schemas/        Pydantic request/response models
    services/       auth, cricket_engine, scoring_service, match_queries
    simulator/      demo rosters, outcome generator, leader lease, runner
    realtime/       channels, outbox_publisher, Redis fan-out hub, /ws handler
    workers/        simulator_worker and outbox_worker entrypoints
  migrations/       Alembic revisions (0001_users, 0002_cricket)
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
docs/
  DATABASE_SCHEMA.md  implemented Phase 2 tables, constraints, event types, replay
  PHASE31_TEST_REPORT.md  measured Phase 3.1 test and load results
docker-compose.yml  isolated local stack (db, redis, backend, frontend, simulator, outbox)
Dockerfile.backend  backend/simulator/outbox image (Alembic upgrade on API entrypoint)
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
| Containers | `krikbuzz-live-db-1`, `krikbuzz-live-redis-1`, `krikbuzz-live-backend-1`, `krikbuzz-live-frontend-1`, `krikbuzz-live-simulator-1`, `krikbuzz-live-outbox-1` |
| Network | `krikbuzz-live-net` |
| Volumes | `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata` |
| PostgreSQL host port | `55432` (configurable with `POSTGRES_PORT`) |
| Redis host port | `56379` (configurable with `REDIS_PORT`) |
| API host port | `8000` (configurable with `BACKEND_PORT`) |
| Web host port | `5173` → container port `80` (configurable with `FRONTEND_PORT`) |

The `simulator` and `outbox` services start by default (not behind a profile),
use the backend image with worker entrypoints, depend on healthy
`db`/`redis`/`backend`, and are health-checked through their Redis heartbeat
keys. `ai-worker` remains a `workers`-profile placeholder for a later phase.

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
     ball-by-ball feed and reconnect/gap-recovery status.
   - API health: <http://localhost:8000/api/health> → `{"status":"ok"}`
   - Match list: <http://localhost:8000/api/matches>
   - Ball history: <http://localhost:8000/api/matches/demo/balls?since=0>
   - Scorecard: <http://localhost:8000/api/matches/demo/scorecard>
   - Live WebSocket (through Nginx): `ws://localhost:5173/ws?matchId=demo&since=0`
     (add `ready=1` for the `stream_ready` marker)
   - Readiness: <http://localhost:8000/api/health/ready> → database + Redis checks
   - OpenAPI docs: <http://localhost:8000/docs>

The `backend` container runs `alembic upgrade head` before starting Uvicorn.
The `simulator` container initializes the `demo` match/rosters idempotently on
first start and persists one delivery roughly every 2.5 seconds (at least one
per 3 seconds under normal local operation). It continues while no browser is
connected and resumes from PostgreSQL history after restarts. The `outbox`
container publishes persisted outbox rows to each match's Redis Pub/Sub channel
in insertion order (per-match advisory lock + `FOR UPDATE` batch), marks
`published_at`, and heartbeats `krikbuzz:outbox:heartbeat`. The `frontend`
container serves the built SPA through Nginx and proxies `/api` and `/ws` to the
`backend` service on the private Compose network.

Useful commands:

```powershell
docker compose logs -f simulator
docker compose logs -f outbox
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
| `VITE_API_BASE_URL` | empty | Frontend API base URL. Empty means same-origin (`/api...`). |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | commented out | Consumed only by `scripts/seed_admin.py` in the shell where it runs. |

Later-phase variables (`AI_PROVIDER`, `GEMINI_API_KEY`, `VAPID_*`, etc.) are
documented as comments in `.env.example` and are not used by the Phase 3 code.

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
| `POST` | `/api/matches/:id/predictions` | Planned — Phase 4. |
| `GET` | `/api/matches/:id/leaderboard` | Planned — Phase 4. |
| `POST` | `/api/matches/:id/chat` | Planned — Phase 5. |
| `POST` | `/api/matches/:id/ask` | Planned — Phase 5. |

Backward-compatible extras live now:

- `GET /api/health/ready` — probes PostgreSQL and Redis.
- `POST /api/auth/logout` — `204`, revokes the presented token in Redis (fails closed with `503` if revocation cannot be persisted).
- `GET /api/auth/me` — current public user profile.
- `GET /api/admin/overview` — admin only; live user counts, environment and server time.
- `GET /api/matches/:id` — match/cycle/innings detail (also the response `match` field of `/simulate`).
- `GET /api/matches/:id/scorecard?cycle=N` — scorecard replayed from persisted balls (defaults to the live/latest cycle).
- `GET /api/matches/:id/stats?cycle=N` — cycle and per-innings statistics replayed from persisted balls.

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
.\.venv\Scripts\python.exe -m ruff format --check app tests migrations\versions\0002_cricket_scoring.py
.\.venv\Scripts\python.exe -m mypy app

# Frontend
cd ..\frontend
npm run typecheck
npm run lint
npm test -- --run
npm run build

# 50-client WebSocket load/latency probe against the running Docker stack
cd ..
.\backend\.venv\Scripts\python.exe .\scripts\websocket_load_test.py `
  --clients 50 --rewind 40 --duration 75 --json-out "$env:TEMP\krikbuzz-load.json"
```

The probe exits non-zero on any missing delivery, duplicate, out-of-order frame,
disconnect, malformed frame, clock-skewed sample or sub-second latency miss, and
prints p50/p95/max persistence-to-client latency.

### Verified results (2026-12-21, through Phase 3.1)

- **Backend:** **153 passed** tests against real PostgreSQL 16 and Redis 7
  (the 151 Phase 1–3 tests plus Phase 3.1 coverage). Tests include an
  independent replay implementation (`tests/cricket_reference.py`, no engine
  imports) that recomputes scorecards from persisted balls and asserts exact
  agreement with projections and API responses. Phase 3 tests cover ordered
  atomic outbox batches, failure rollback/at-least-once retry, concurrent
  publishers, heartbeat/shutdown, real Uvicorn WebSocket replay/live delivery,
  replay-vs-live race (80 persisted + 20 concurrent deliveries contiguous),
  duplicate/malformed suppression, token validation/revocation, overflow close
  codes, shared hub fan-out and two-hub delivery. Phase 3.1 adds the
  `stream_ready` marker/legacy wire format and a live Redis outage test (socket
  `1011`, fail-closed new connections, persisted deliveries during the outage,
  ordered replay without duplicates, correct DB projections). Ruff check, Ruff
  format check, and mypy (50 source files) are clean.
- **Frontend:** live match centre with real WebSocket consumption; TypeScript
  typecheck and ESLint clean; **41 passed** tests across 8 files (Vitest
  5.1.2); production Vite build succeeds (136 modules). Tests cover frame
  parsing, replay controller dedupe/gap/buffering/retry/`stream_ready`,
  permanent-error pause and resync, backoff and jitter, bounded initial sync,
  live scoreboard updates, never-live on close/reconnect, stale-scorecard
  guards, invalid-frame resync and the not-found state.
- **50-client load probe** (`scripts/websocket_load_test.py`, 75 s, 40-ball
  rewind, Docker API through Nginx): 50/50 clients connected and ready, 70
  persisted deliveries in ground truth, 3,550 ball frames, **0 missing,
  0 duplicates, 0 out-of-order, 0 raw gaps, 0 disconnects**; live
  persistence-to-client latency **p50 0.113 s, p95 0.166 s, max 0.196 s**
  (every sample ≤ 1 s).
- **Two API instances** (Docker backend + a second local Uvicorn sharing
  PostgreSQL/Redis), 50 clients split 25/25 for 60 s: **0 missing, 0
  duplicates, 0 out-of-order**; p50 0.098 s, p95 0.145 s, max 0.158 s.
- **Docker/live stack:** rebuilt backend/frontend/simulator/outbox images; all
  six services (`db`, `redis`, `backend`, `frontend`, `simulator`, `outbox`)
  report `healthy`. The outbox worker kept up with live balls and the match
  centre in Chromium showed `Live` with real scoreboard/feed data that updated
  on new deliveries; restarting the backend container displayed
  `Reconnecting` (close 1006, sequence frozen) and then automatically returned
  to `Live` with the missed range applied and no gap alert. Stopping Redis
  closed the socket `1011` (never falsely live), persisted deliveries during
  the outage were replayed in order after restart with 0 missing and 0
  duplicates. Logs contain no credentials or connection URLs.
- **Full-cycle verification:** tests complete a seeded full T20 cycle (~two
  innings, realistic runs/boundaries/extras/wickets), roll over into cycle 2
  while preserving older history, and verify the global `seq` continues and both
  completed scorecards agree with independent replay.

Detailed evidence, limitations and the phase roadmap are in
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) and
[`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md).

## Known limitations (through Phase 3.1)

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
  management and CI/E2E/browser suites are later phases (7–8).

## Documentation

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — invariants, data flow, implemented
  engine/simulator/outbox/WebSocket design, schema summary, security model,
  scaling notes and trade-offs.
- [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md) — implemented Phase 2
  tables, constraints, indexes, outbox event types and publication, sequence/
  replay strategy.
- [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) — phase tracker, test
  evidence, known gaps and next-phase gate.
- [`AGENTS.md`](AGENTS.md) — binding development rules.
