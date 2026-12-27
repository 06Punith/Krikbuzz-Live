# Krikbuzz Live — Implementation Status

Last updated: **2026-12-27**
Current phase: **Phases 0–5 implemented, verified and deployed on Railway from
`main` commit `b2fcf28`; Phases 6–8 (PWA/push/voice, hardening, managed prod
deployment) remain open.**
Repository branch: `main` (Phase 1 `f883598`; Phase 2 `2f6394e`; Phase 3
`26e8dc2`; Phase 3.1 `523afab`; Phase 4 `34f2da2`, final verification `456ae51`;
Phase 5 `f934ef0`; Groq provider/fixes `70bea88`; submission fixes `77da113`;
combined workers role `b2fcf28`).
**Submission readiness (honest): DEPLOYED and publicly verified on Railway.**
- Frontend: https://frontend-production-0f274ead.up.railway.app (HTTP 200)
- Backend: https://backend-production-858f31ea.up.railway.app
  (`/api/health` exact `{"status":"ok"}`; `/api/health/ready` database + Redis
  `ok`; all migrations `0001`–`0005` applied)
- Demo fan login: `demo@krikbuzz.live` / `KrikbuzzDemo2026!` (fan role; no
  default admin credentials shipped)
- All five Railway resources `SUCCESS` (backend, frontend, combined workers
  service running simulator/outbox/ai-worker, managed Postgres, Redis); public
  smoke 23/24 with only Groq Ask rate-limited to an honest labelled deterministic
  fallback; WSS live ball verified; detailed evidence in
  `docs/FINAL_SUBMISSION_VERIFICATION.md` section 10.
Remaining non-blocking limits: Groq free-tier rate limits can produce labelled
fallback Ask/grounded output; live Gemini success calls remain covered by tests
(no valid Gemini key available locally). Phases 6–7 UX/hardening scope remains
unimplemented.

This file is the honest source of truth for what is implemented, how it was
verified, and what is still missing. Nothing in later phases is started before
the developer explicitly approves it.

## Phase roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository hygiene, architecture and status docs, environment template, isolated Docker infrastructure (PostgreSQL + Redis), dependency manifests | **Complete** |
| **1** | FastAPI foundation, health, auth (signup/login/me/logout), Argon2id + JWT, PostgreSQL-backed server-side roles, Redis rate limiting, admin bootstrap + overview, React/Vite/Tailwind shell, auth pages, protected admin console, Nginx frontend image, tests and Docker full stack | **Complete** |
| **2** | Cricket engine and T20 match/innings/ball model, deterministic rule correctness, autonomous `demo` simulator with Redis leader lease/fencing, admin-only `POST /api/matches/:id/simulate`, persisted matches + ball history read endpoint | **Complete** |
| **3** | Transactional outbox publisher worker, Redis Pub/Sub fan-out, WebSocket hub with subscribe → buffer → replay → drain → live ordering and client de-duplication, outbox/worker idempotency tests | **Complete** |
| **3.1** | Realtime hardening: React live match centre (`useLiveMatch`, `useMatchWebSocket`, `useBallReplay`, scoreboard/feed components), bounded initial sync, reconnect with exponential backoff + jitter, sequence-gap detection and REST replay recovery, `stream_ready` marker, authoritative `innings_state`, Redis interruption recovery verification, 50-client load/latency probe | **Complete** |
| **4** | Over predictions (one lock per fan per over, next-upcoming-over enforcement, shared match row lock), exactly-once over settlement (exact 10 / adjacent 3 / otherwise 0, extras included, terminal partial over), live leaderboard API + UI, realtime leaderboard refresh, persistent moderated fan chat (real Gemini provider, fail-closed), Redis atomic sliding-window chat limiter, realtime chat events through existing outbox | **Complete — implementation at `34f2da2`; final verification in `docs/PHASE4_FINAL_VERIFICATION.md`** |
| **5** | Grounded AI commentary + Ask the Match + innings summaries with deterministic labelled fallbacks, async AI workers (chat moderation was delivered in Phase 4) | **Complete — Phase 5 verification in `docs/PHASE5_FINAL_VERIFICATION.md`; 26 Dec 2026: real `gemini-3.6-flash` commentary persisted (6 rows); live chat accepted/rejected verdicts currently blocked by Free Tier daily quota exhaustion (quota-aware fail-closed handling added, mocked-transport coverage)** |
| **6** | PWA install/service worker, Web Push (VAPID), voice input and remaining competition bonus UX | **Not started — needs approval** |
| **7** | Verification hardening: replay-race tests, restart recovery tests, `websocket_load_test.py` / scaling checks, accessibility and security review, performance measurements (only real measured results recorded) | **Not started — needs approval** |
| **8** | Production deployment independent of the developer's machine, HTTPS/WSS, managed/persistent PostgreSQL + Redis, external AI secret management, final submission docs | **Not started — needs approval** |

> **Gate:** Phase 4 began only after the developer explicitly approved it after
> reviewing the Phase 3.1 report. Phase 5 began only after explicit developer
> approval following the Phase 4 report, and its implementation and final
> verification are now documented. The 26 Dec 2026 submission-readiness sprint
> fixed and verified existing Phases 0–5 scope only. Phase 6 work does not begin
> until the developer explicitly approves it; Phase 7–8 remain unstarted.

## Phase 0 — verified foundation

- Git repository preserved; no history rewritten.
- `.gitignore` excludes `.env*` (except `.env.example`), keys, virtualenvs,
  caches, `node_modules`, build output and logs.
- Local root `.env` was generated with a random strong `SECRET_KEY`; never
  printed or committed. `.env.example` contains placeholders only and is excluded
  from Docker build contexts via `.dockerignore`.
- Isolated Docker Compose stack:
  - project name `krikbuzz-live`; network `krikbuzz-live-net`;
  - volumes `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata`;
  - host ports: PostgreSQL `55432`, Redis `56379`, API `8000`, web `5173`;
  - containers: `krikbuzz-live-{db,redis,backend,frontend,simulator}-1`
    (the fifth container, `simulator`, was activated in Phase 2);
  - unrelated local Docker stacks on ports `5432`/`5433` were never touched.
- Phase 0 originally defined `simulator` and `ai-worker` as placeholders under
  the Compose profile `workers`. Phase 2 activated `simulator` as a default
  service; Phase 5 activated `ai-worker` as a default service (see Phase 5
  below).

## Phase 1 — verified implementation

### Backend (FastAPI)

- App factory `app.main:create_app`, /api prefix, OpenAPI at `/docs`.
- Request-ID middleware and security headers middleware.
- `GET /api/health` returns exactly `{"status":"ok"}`.
- `GET /api/health/ready` probes PostgreSQL and Redis.
- Alembic migration `0001_users` creates `users` with UUID primary key, unique
  lowercase email index, role CHECK (`fan`/`admin`), active flag and UTC
  timestamps. Container entrypoint runs `alembic upgrade head`.
- Auth: Argon2id hashing (`pwdlib`); JWT HS256 access tokens with `sub`, `role`,
  `type="access"`, `jti`, `iat`, `exp`, `iss`, `aud`; PyJWT validation of
  signature, expiry, issuer and audience. Signup always creates `fan` and ignores
  a submitted `role`; duplicate email `409`; password policy enforced. Login
  returns generic `401` and uses dummy Argon2 verification for unknown emails.
  Logout revokes `jti` in Redis until expiry (fail-closed `503` if revocation
  cannot persist).
- Authorization: bearer token verification followed by PostgreSQL `User` reload
  on every authenticated request; inactive users `401`; DB role is
  authoritative; `require_admin` returns `403` for fans; forged token role claims
  have no effect.
- Rate limiting: atomic Redis Lua sliding window, separate namespaces for signup
  and login, `429` with numeric `Retry-After`; auth limiter fails open when Redis
  is unavailable (documented; chat will use fail-closed later).
- Admin: `GET /api/admin/overview` (admin only) with live role counts,
  environment and server UTC time; `scripts/seed_admin.py` validates env vars,
  minimum 12-character admin password plus password policy, atomically
  upserts/promotes admin, rotates password on rerun, prints no credentials.
- Phase 1 `GET /api/matches` returned `[]` until Phase 2 persisted matches.

### Frontend (React + Vite + TypeScript + Tailwind v4)

- Premium dark broadcast theme with lime accent, self-hosted Barlow Condensed +
  Inter fonts (no external font requests).
- Pages/routes: `/` landing bound to real `/api/matches` (loading skeletons,
  retryable error, honest empty state, real match cards when data exists),
  `/login`, `/signup` with accessible validation and 401/409/429 handling,
  `/admin` protected overview reading live `/api/admin/overview`, and `404`.
- Session: Zustand persisted store (`krikbuzz.auth.v1`) with token + public user;
  TanStack Query revalidates `/api/auth/me`; API `401` clears session. Admin
  guard re-checks `/api/auth/me` and trusts only the returned role; server
  authorization remains authoritative on every endpoint.
- Typed API client (`ApiError` with field errors + `Retry-After`), strict
  TypeScript (no `any`).
- Production build served by Nginx (`frontend/nginx.conf`): SPA fallback,
  `/api/` and `/ws` proxy to `backend:8000`, `/healthz`, gzip, CSP and security
  headers, no-cache HTML, immutable hashed assets.

### Phase 1 test evidence (retained)

- Backend: **47 passed** in 24.22s; Ruff/Ruff format clean; mypy clean in 32
  source files.
- Frontend: typecheck/lint clean; **11 passed** tests (3 files); production
  build succeeded; `npm audit` 0 known vulnerabilities at the time.
- Docker/Nginx/browser smoke verified auth, session, admin route protection and
  admin overview.

## Phase 2 — verified implementation

### Data model, migration and invariants

- Alembic migration `0002_cricket_scoring` (revision `0002_cricket`, down
  `0001_users`) creates `matches`, `match_cycles`, `teams`, `players`,
  `innings`, `balls` and `outbox_events`; applied to the local development
  database and recreated from scratch in the test database by the test fixture.
- Schema reference: [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).
- Frozen/required invariants preserved:
  - public demo match id is exactly `demo`; older cycles/innings/balls persist;
  - `balls.seq` is a PostgreSQL identity column (globally monotonic, never
    reset); unique `(match_id, seq)`;
  - `GET /api/health` is still exactly `{"status":"ok"}`; all Phase 1 auth/API
    contracts unchanged;
  - PostgreSQL is the source of truth; Redis holds only the simulator lease,
    fence floor and heartbeat (and auth rate-limit/revocation keys).
- DB constraints/indexes: one live cycle per match and one live innings per
  cycle (partial unique indexes); unique delivery positions per innings and
  unique legal-ball positions; checks for run values, extras/legality, wide/no-
  ball illegality, wicket field consistency, projection ranges, status vs
  completion timestamp. Outbox has unique `ball_id`, event-type check, match/seq
  index and partial unpublished index.
- `outbox_events` rows are written in the same transaction as each ball and
  lifecycle transition (`match_started`, `cycle_started`, `innings_started`,
  `ball`, `innings_completed`, `cycle_completed`). Phase 3's outbox publisher now
  drains them to Redis and marks `published_at` (see Phase 3 below).

### Cricket engine and persistence

- Pure scoring engine `backend/app/services/cricket_engine.py` (no DB/network):
  - supports batter runs `0,1,2,3,4,6`; extras wide/no-ball/bye/leg-bye;
  - wides and no-balls are illegal and do not advance legal balls; byes and
    leg-byes are legal; wide cannot combine batter runs; no-ball combines its
    1-run penalty with optional batter runs;
  - team total = batter runs + extras; wides/no-balls are charged to the bowler,
    byes/leg-byes are not;
  - overs formatted from legal-ball count (`0.0`, `0.1`, `1.0`, `1.1`, ...);
    run rate = `runs / (legal_balls / 6)`;
  - strike rotation from odd running runs (excluding the wide/no-ball penalty
    run), over-end swap on the 6th legal ball, new-batter replacement at the
    dismissed end, run-outs at striker/non-striker end including on extras and
    with completed-run crossing before replacement, wicket on the last ball
    combining replacement and over-end swap;
  - wickets: bowled, caught, LBW, run-out, stumped, hit wicket (bowler credit
    except run-out);
  - innings ends at 10 wickets, 120 legal balls, or chasing target reached;
  - `replay_innings` rebuilds batting lines (runs, balls faced excluding wides,
    fours, sixes, strike rate, dismissal), bowling figures (overs, legal balls,
    maidens, runs conceded, wickets, wides, no-balls, economy), extras
    breakdown, fall of wickets, current-over deliveries, current striker/non-
    striker/bowler, `needs_new_bowler` and completion from raw persisted balls.
  - Documented modelling limits: non-run-out dismissals only on legal
    deliveries; no free hits, DLS, Super Over, substitutions, retired hurt,
    obstruction/timed-out or overthrows beyond explicit extra runs.
- Persistence service `backend/app/services/scoring_service.py`:
  - `ensure_demo_match` idempotently creates the `demo` match, two teams, 22
    players, cycle 1, innings 1 and lifecycle outbox rows using a transaction-
    scoped advisory lock + row locks; safe for concurrent starts;
  - `record_delivery` / `generate_delivery` lock match → live cycle → live
    innings, validate the delivery, insert the ball (`seq` allocated by
    PostgreSQL), update projections, insert outbox rows, and when needed create
    the next innings or cycle atomically in the caller's transaction;
  - strict checking of striker/non-striker/new batter membership; bowler
    rotation enforces bowling options, no consecutive-over bowler, max 4 overs
    (24 legal balls), and retains the current bowler mid-over including after an
    illegal delivery at over start; `needs_new_bowler` is based on delivery
    index 1, not legal-ball count modulo 6;
  - fencing enforcement: `claim_fencing_token` accepts only a strictly newer
    token than `matches.fencing_token`; `record_delivery(..., fencing_token=t)`
    rejects writes when the stored token differs (`StaleSimulatorLeaseError`);
  - when the second innings completes, the completing ball remains in the old
    cycle; the same transaction marks innings/cycle completed, writes
    `innings_completed`/`cycle_completed`, and creates the next live cycle +
    innings 1. The next delivery receives the next global `seq` and belongs to
    the new cycle.

### Read APIs and admin simulate

Implemented in `backend/app/api/routes/matches.py`,
`backend/app/services/match_queries.py`, `backend/app/schemas/matches.py`:

- `GET /api/matches` — live persisted matches (empty list only when no match
  rows exist, e.g. empty DB without simulator). Backward-compatible extras added
  to each item (`teams` score summary, `current_innings`, `run_rate`,
  `last_event_at`) that the existing landing match card already renders.
- `GET /api/matches/{id}` — match detail with cycle status, cycle result and
  innings briefs (`404` unknown).
- `GET /api/matches/{id}/balls?since=N` — all persisted balls with `seq > since`
  in ascending `seq`, **no arbitrary page limit**; includes player names and full
  delivery fields (`404` unknown match, `422` invalid `since`).
- `GET /api/matches/{id}/scorecard?cycle=N` — scorecard replayed from persisted
  balls (defaults to live/latest cycle; `404` unknown match/cycle).
- `GET /api/matches/{id}/stats?cycle=N` — cycle-level and per-innings aggregates
  replayed from persisted balls.
- `POST /api/matches/{id}/simulate` — admin-only, body `{count: 1..20}`
  (default 1); persists sequential deliveries through the validated scoring
  service; returns `401` unauthenticated, `403` non-admin, `404` unknown match,
  `409` scoring failure, `422` invalid body/count.
- `GET /api/health` remains exactly `{"status":"ok"}`.

### Autonomous `demo` simulator

- `backend/app/simulator/demo_data.py`: deterministic fictional T20 rosters —
  Mumbai Mavericks (`MUM`) and Chennai Chargers (`CHE`), 11 players each, six
  bowling options per side, full batting order.
- `backend/app/simulator/outcomes.py`: state-aware probabilistic generator for
  dot/1/2/3/four/six, wide (1 or 5), no-ball (penalty + 0/1/4/6 off bat), bye,
  leg-bye and wickets (bowled/caught/lbw/run-out/stumped/hit-wicket with
  dismissal end); adjusts for powerplay, required rate and tailenders; chooses
  eligible bowlers by bowling order and remaining overs. Separate from scoring
  and persistence.
- `backend/app/simulator/lease.py`: Redis `LeaderLease` with atomic Lua acquire
  (only when free; increments fence counter after free check so failed
  contenders consume no tokens), renew-if-owner, release-if-owner, and
  `ensure_fence_at_least` floor sync. Keys: `krikbuzz:simulator:leader`,
  `krikbuzz:simulator:fence`, `krikbuzz:simulator:heartbeat`. Redis errors
  return failure (fail-closed for acquisition/renewal).
- `backend/app/simulator/runner.py` + `backend/app/workers/simulator_worker.py`:
  - dedicated worker process, run in the `simulator` Compose service via
    `entrypoint: ["python", "-m", "app.workers.simulator_worker"]` (bypasses the
    API entrypoint); the service is active by default, depends on healthy
    db/redis/backend, and is health-checked via the Redis heartbeat key;
  - initializes/recovers demo state from PostgreSQL, acquires lease → claims
    fencing token in PostgreSQL (strictly newer) → generates and persists one
    delivery per loop, renewing the lease before each write and writing the
    heartbeat;
  - on stale token, releases lease, resyncs Redis fence floor from PostgreSQL
    and retries; if Redis fence counter was lost, next token is above DB token;
  - loop waits `SIMULATOR_INTERVAL_SECONDS` (default **2.5s**; settings require
    `0 < interval <= 3.0`, lease TTL `> 2.0`, retry delay positive) between
    deliveries; logs seq/cycle/innings/over/score and lifecycle events; logs
    contain no credentials/URLs;
  - on shutdown finishes in-flight work, logs persisted count, releases lease;
  - resumes after restart from persisted state (striker/non-striker/bowler/
    over/innings/cycle/next batting order) without duplicates.
- Compose and config: `SIMULATOR_INTERVAL_SECONDS`, `SIMULATOR_LEASE_TTL_SECONDS`,
  `SIMULATOR_RETRY_SECONDS` added to `x-backend-env`, `docker-compose.yml` and
  `.env.example`.

### Phase 2 tests and evidence

All commands were run locally against real isolated PostgreSQL 16 and Redis 7 on
2026-12-21 (test DB `krikbuzz_test` on port 55432, Redis DB 15 on port 56379).

**Backend suite:**

- `backend/.venv/Scripts/python.exe -m pytest -q` → **135 passed** (64 engine
  unit tests + 13 scoring integration tests + 11 simulator tests + 47 existing
  Phase 1 tests). The full run completed in ~84 seconds; the seeded full-cycle
  simulator test alone takes ~13s.
- New test modules:
  - `tests/test_cricket_engine.py` (64): overs/run-rate, delivery validation,
    legality, runs/extras, strike parity, over-end swap, all wicket types,
    run-outs on both ends and on extras with crossing, replacement + over swap,
    10 wickets/120 balls/target completion, replay empty innings, extras/
    maidens/economy/FOW, replay players validation.
  - `tests/test_scoring_integration.py` (13): idempotent demo init + roster +
    lifecycle outbox, atomic rollback on failure, DB constraints rejecting
    duplicate `seq`/delivery position, bowler rules + illegal delivery at over
    start, full cycle rollover with bowler limits/global `seq`/outbox/API views,
    mixed-delivery scorecard & stats exact agreement with independent replay,
    full history balls API (`since=0` returns all 122 balls; tail/since/404/422),
    initialized views before any delivery, admin simulate auth (`401`/`403`/`200`/
    `404`/`422`), 8 concurrent writers serialized without duplicate positions,
    fencing token stale/equal rejection and match-not-found, generated delivery
    chooser context.
  - `tests/test_simulator.py` (11): single lease owner + failed contenders use
    no tokens + non-owner release safe, lease expiry/renewal failure/takeover,
    fence floor sync after Redis data loss, Redis outage fail-closed, interval
    setting bounds, simulator init + loop waits/heartbeat/outbox, real-timer
    deliveries with gaps ≤3s, two simulators sharing leadership without duplicate
    deliveries, restart resumes state/context from PostgreSQL, recovery when
    Redis fence lags PostgreSQL (DB 40 → next token 41), seeded full T20 cycle
    completion (both innings realistic outcomes, lifecycle outbox, rollover into
    cycle 2, continuing global `seq`, independent replay agreement).
- `tests/cricket_reference.py` is an independent replay used by integration and
  simulator tests; it imports no application scoring-engine code and recomputes
  every scorecard/statistic from persisted ball rows.
- No mocked database: all integration/simulator tests use real PostgreSQL and
  Redis.

**Lint / type checks:**

- `ruff check .` → clean.
- `ruff format --check app tests migrations/versions/0002_cricket_scoring.py` →
  clean. (The pre-existing Phase 1 `migrations/versions/0001_users.py` was left
  untouched to avoid unrelated churn; all Phase 2 files are formatted.)
- `mypy app` → success, no issues in 44 source files.

**Frontend checks (unchanged Phase 1 SPA, rebuilt/checked against live API):**

- `npm run typecheck` → clean; `npm run lint` → clean.
- `npm test -- --run` → **11 passed** across 3 files.
- `npm run build` → production build succeeds (125 modules).
- Existing MatchCard already renders `teams[]` scores/overs from `/api/matches`;
  no frontend code changes were required in Phase 2 (scope boundary). Live API
  through Nginx (`http://127.0.0.1:5173/api/matches`) returns the `demo` match
  with real team scores.

**Docker build and live runtime verification:**

- Rebuilt `backend` and `simulator` images; `docker compose up -d backend
  simulator`; all five services report `healthy`:
  `krikbuzz-live-{db,redis,backend,frontend,simulator}-1`.
- Simulator logs show `Starting autonomous demo simulator (interval=2.50s,
  lease_ttl=10.0s)`, leadership acquisition with fencing token, per-delivery
  seq/score lines and cycle/innings events; log scan found no database/Redis
  URL, password or secret strings.
- Through Nginx on `http://127.0.0.1:5173`:
  - `/api/health` → exactly `{"status":"ok"}`; `/api/matches` → persisted live
    `demo` match (e.g. at one snapshot: MUM 138/8 in 20.0 overs, CHE 99/2 in 9.4
    overs, second innings live).
  - Persisted history grew continuously and contiguously by `seq`.
- **Cadence evidence:** undisturbed last 30 gaps at 137 balls: min **2.530s**,
  max **2.566s**, mean **2.547s** (all ≤3s). Over a separate 6.2s observation
  window 3 new deliveries (seq 138–140) were persisted. The only >3s gap observed
  was a deliberate `docker compose stop simulator` during the restart test
  (~11.5s, documented below); the worker does not backfill while stopped and
  resumes at the next `seq`.
- **Stop/restart and history preservation:** with the simulator stopped at 167
  persisted balls (seq 1..167), repeated API reads returned all 167 balls and
  the backend stayed healthy for the ~6s outage window; after
  `docker compose start simulator`, the worker logged leadership at fencing
  token 3 and continued at seq 168 with contiguous seqs and the same match state.
  An earlier `docker compose restart simulator` similarly preserved seq 1..56
  and resumed at 57+ (worker logged `Simulator stopped after N persisted
  deliveries` before restart). No duplicate deliveries or gaps were produced.
- **Single leader/fencing keys:** Redis held one lease value
  (`<token>:<uuid>`), fence counter matched PostgreSQL `fencing_token`, heartbeat
  `<token>:<deliveries>` present; after restart token/fence incremented and DB
  matched. Tests also cover two concurrent simulators and Redis fence loss.
- **API vs DB vs independent replay (aligned snapshot at 185 balls):**
  - 1 match (`demo`, live), 1 live cycle, 2 teams, 22 players, 2 innings, 185
    balls (seq 1..185), 190 outbox rows = 185 `ball` events (185 distinct
    `ball_id`s) + 1 `match_started` + 1 `cycle_started` + 2 `innings_started` + 1
    `innings_completed`; 0 outbox rows published yet (Phase 3).
  - `GET /api/matches/demo/scorecard` (cycle 1): innings 1 completed `138/8`
    (20.0 overs, 123 deliveries, last_seq 123); innings 2 in progress `99/2`
    (9.4 overs, 62 deliveries, last_seq 185). `GET /api/matches/demo/stats`:
    185 deliveries, 237 runs, 10 wickets, 25 fours, 7 sixes.
  - The live second-innings projection (99/2, 58 legal balls, extras split,
    current striker/non-striker/bowler, next batting order) matched the
    independent replay from persisted balls exactly.
- **Seeded full-cycle evidence:** the integration test completed a full T20
  cycle (both innings, ~130–500 deliveries) and one delivery into cycle 2 with
  exact agreement between persisted projections and independent replay for both
  innings; cycle 1 was marked completed with result summary, cycle 2 live at
  innings 1, and outbox lifecycle counts/rows verified (global `seq` continued
  across the cycle boundary).
- **Scoring-logic review:** reviewed the rule matrix, engine, persistence
  locking/fencing, strike/over/run-out transitions and replay against the
  independent reference; no critical/high logic defects remain. Documented
  modelling limits above are intentional and tested.

### Phase 2 notes and ongoing limitations (honest notes)

- **Scoring model scope:** simplified cricket rules as listed (no free hits,
  DLS, Super Over, substitutions, retired hurt, obstruction/timed-out or
  complex overthrow fields; non-run-out dismissals require legal deliveries;
  wide/no-ball running parity uses the explicit extras convention above). The
  simulator's generated matches are realistic simulations, not real match feeds.
- **Simulator guarantees:** the 3-second cadence relies on the default 2.5s
  interval and healthy local stack; container stop/restart, DB outage or Redis
  outage pauses writes (no catch-up/backfill). Settings reject intervals >3.0s,
  but infrastructure pauses can exceed 3s; on recovery the next delivery uses
  the next global `seq` and persisted state. The probabilistic generator's RNG
  state is not persisted across restarts (only match state is resumed).
- **Replay cost:** `/scorecard` and `/stats` replay all balls for the selected
  cycle per request (fine for T20/demo history sizes, ~hundreds of deliveries,
  but no caching yet for large scale/100k users).
- **Admin simulate** processes 1–20 deliveries synchronously per request, shares
  row locks with the simulator worker, and is not intended as a high-traffic
  path. It does not participate in the autonomous simulator leader lease.
- **Phase 1 retained limitations:** access token in `localStorage` (contract
  trade-off, CSP/escaping/lifetime/revocation mitigations), no refresh-token
  rotation, auth rate limiter fails open if Redis is down, no automated browser
  E2E suite, local HTTP-only Nginx (no HTTPS/WSS production deployment yet), no
  CI pipeline, no load/chaos/soak testing yet (Phase 7).
- **Local data:** the local Docker `krikbuzz` database volume now holds live
  simulated `demo` history from verification (not in Git; continues growing
  while the simulator runs). Tests use the separate `krikbuzz_test` database and
  Redis DB 15.
- **Frontend:** unchanged Phase 1 SPA; it displays live match cards from
  `/api/matches`, but there is no dedicated scorecard/ball-history UI yet
  (not part of Phase 2 scope; backend APIs are ready). Browser UI verification
  for the live match data was through the API/Nginx response and existing
  component tests rather than a new manual browser session.

## Phase 3 — verified implementation

### Transactional outbox publisher

Implemented in `backend/app/realtime/outbox_publisher.py`,
`backend/app/realtime/channels.py` and `backend/app/workers/outbox_worker.py`:

- **Channel/key names:** Redis Pub/Sub channel per match is
  `{REALTIME_CHANNEL_PREFIX}:{match_id}:events` (default prefix
  `krikbuzz:match` → `krikbuzz:match:demo:events`; `match_channel`); publisher
  heartbeat is `krikbuzz:outbox:heartbeat` with a 10s TTL and value equal to the
  count of events published by that worker process.
- **Ordered, atomic-per-match publication:**
  - candidate matches are selected as distinct unpublished `match_id`s ordered
    by their oldest unpublished outbox id (up to 16 candidates per poll);
  - Redis channel is `{REALTIME_CHANNEL_PREFIX}:{match_id}:events` (default
    `krikbuzz:match:demo:events`);
  - each match is guarded by a transaction-scoped PostgreSQL advisory lock
    `pg_try_advisory_xact_lock(hashtextextended('outbox:{match_id}', 0))`, so
    concurrent/restarted publishers cannot interleave the same match; other
    matches are not blocked;
  - up to `OUTBOX_BATCH_SIZE` unpublished rows for the locked match are selected
    `ORDER BY id FOR UPDATE`, JSON payloads are published sequentially to the
    match channel, and all rows in the batch are marked with the same
    `published_at` before commit;
  - **failure semantics:** any Redis error raises, the transaction rolls back
    every `published_at` mark in the batch and the loop retries after
    `OUTBOX_RETRY_SECONDS`. A crash after Redis publish and before commit
    republishes the batch. Publishing is therefore **at-least-once**, never
    out of order per match; consumers and clients tolerate duplicates.
  - The publisher uses per-match advisory locks plus `FOR UPDATE` (not
    `SKIP LOCKED`) deliberately: skipping locked rows could publish a later row
    of the same match ahead of an in-flight earlier row.
- **Worker loop:** `run()` polls continuously (`OUTBOX_POLL_INTERVAL_SECONDS`,
  default 0.1s), retries errors with `OUTBOX_RETRY_SECONDS` (default 1s),
  writes the heartbeat on every loop iteration, and stops cleanly on
  SIGINT/SIGTERM via `request_stop()`. `python -m app.workers.outbox_worker`
  is the entrypoint.
- **Configuration:** `OUTBOX_POLL_INTERVAL_SECONDS=0.1` (`0 < x <= 5`),
  `OUTBOX_BATCH_SIZE=200` (`1..1000`), `OUTBOX_RETRY_SECONDS=1`
  (`0 < x <= 30`), `WEBSOCKET_BUFFER_LIMIT=1000` (`1..10000`) and
  `REALTIME_CHANNEL_PREFIX=krikbuzz:match` (safe colon-separated segment pattern)
  are in `Settings`, `.env.example` and Compose `x-backend-env`. The channel
  prefix is configurable because Redis Pub/Sub channels are global per Redis
  server even across logical databases; the test suite sets
  `REALTIME_CHANNEL_PREFIX=krikbuzz-test:match` (in `tests/conftest.py`) so live
  events from a running dev stack can never leak into test sockets.

### Redis Pub/Sub fan-out hub

Implemented in `backend/app/realtime/hub.py`, wired into the FastAPI lifespan
(`app.state.realtime_hub`, closed on shutdown):

- One shared Redis Pub/Sub subscription per match per API process, created on
  the first local WebSocket subscriber and closed when the last one leaves.
- `subscribe()` waits for Redis's `subscribe` confirmation before returning, so
  events published while the handler replays PostgreSQL are buffered rather
  than lost.
- Each connection has a bounded queue (`WEBSOCKET_BUFFER_LIMIT`); a slow
  connection sets `overflowed` instead of growing memory and is closed by the
  handler with `1013` so it can reconnect and replay. Redis subscription
  failures set `failed` and close affected connections with `1011`.
- Redis payloads are validated before fan-out: JSON must be an object with a
  non-empty string `type`; `ball` events also require a positive integer `seq`
  (booleans rejected). Malformed payloads are logged and dropped.
- The reader polls `get_message(timeout=1.0)` rather than relying on a blocking
  read longer than the Redis client socket timeout. Each subscriber has a
  `wakeup` event set on failure/overflow (and on hub shutdown); the WebSocket
  handler waits on queue/disconnect/wakeup tasks instead of cancelling a pending
  `queue.get()` with a timeout, so a live event cannot be dropped at a poll
  boundary. Subscription reader failures take the hub lock before marking
  subscribers failed and removing the dead subscription, so a concurrent
  `subscribe()` cannot attach to a dead channel.

### WebSocket live feed

Implemented in `backend/app/realtime/websocket.py` (`WS /ws`, outside `/api`;
Nginx already proxies `/ws` with Upgrade/Connection headers):

- **Query contract:** `/ws?matchId=<id>&since=<seq>`; `since` defaults to `0`,
  accepts integers `0..2^63-1`; `matchId` must match
  `^[A-Za-z0-9_-]{1,64}$` (safe as a Redis channel component). Invalid or
  missing `matchId`/`since` closes with **4400**.
- **Optional authentication:** no token is required for the public live feed.
  If an `Authorization: Bearer <jwt>` header or `token`/`access_token` query
  parameter is supplied, it must decode as a valid access token, be unrevoked
  in Redis, and belong to an existing active PostgreSQL user; otherwise the
  socket closes with **4401**. Auth infrastructure failures close with **1011**
  (fail closed). A malformed Authorization header counts as a supplied invalid
  token.
- **Reconnect/order algorithm (fixed):** validate params → optional auth →
  subscribe/confirm on the match's live Redis channel → load persisted ball
  outbox payloads (`event_type = 'ball'`, `seq > since`, ordered by `seq`;
  unknown match closes **4404**) and send them in order → drain live events
  from the confirmed buffer, skipping any event with `seq <= lastSeq` and
  ignoring malformed ball events → stream live. Lifecycle payloads
  (`match_started`, `cycle_started`, `innings_started`, `innings_completed`,
  `cycle_completed`) are forwarded live as stored outbox JSON.
- **Close codes:** `4400` invalid params, `4401` invalid/revoked token,
  `4404` unknown match, `1013` live buffer overflow (retry with `since`),
  `1011` subscription/replay/auth-infrastructure failure. Client disconnects
  are detected by a watcher task and the hub subscription is always released in
  `finally`.
- Every ball delivery is the stored outbox payload:
  `{"type":"ball","seq":N,...}` with match/innings/score fields.

### Compose and Nginx

- Added default `outbox` service to `docker-compose.yml` using
  `Dockerfile.backend`, `entrypoint: ["python", "-m", "app.workers.outbox_worker"]`,
  `x-backend-env`, depends on healthy `db`/`redis`/`backend`, and health-checks
  the Redis `krikbuzz:outbox:heartbeat` key.
- Default stack now runs **six** containers:
  `krikbuzz-live-{db,redis,backend,frontend,simulator,outbox}-1`.
  (`ai-worker` was a `workers`-profile placeholder at this stage and was
  activated as the seventh default service in Phase 5.)
- No frontend code changes were required: Nginx already proxies `/ws` (and
  `/api`) to `backend:8000` with WebSocket upgrade headers.

### Phase 3 tests and evidence

All commands were run locally on 2026-12-21 against real isolated PostgreSQL 16
(`krikbuzz_test` on port 55432), Redis 7 DB 15 (port 56379), and a real
Uvicorn WebSocket server; no mocked database.

**New test modules (16 tests):**

- `tests/test_outbox.py` (6): ordered publication of initialized demo
  lifecycle + 3 deliveries with exact stored payloads and single
  `published_at`; batch boundaries (size 2) preserve per-match order across
  polls; two matches publish to isolated channels in order; injected Redis
  failure mid-batch rolls back all marks and retry republishes in order
  (duplicates allowed); two concurrent publishers with slow Redis never
  reorder/duplicate 40 synthetic rows; `run()` publishes, writes heartbeat
  with TTL, and stops cleanly on `request_stop()`.
- `tests/test_realtime_ws.py` (10): invalid params/unknown match close codes
  and hub cleanup; optional token via query/header accepted, malformed token,
  revoked token, inactive user (4401) and auth infrastructure failure (1011);
  replay after `since` + live balls + `since` default/head behavior and Redis
  unsubscription on close; outbox publisher → WebSocket lifecycle + ball
  stream; replay/live race with 80 pre-existing balls and 20 concurrent live
  deliveries (contiguous 1..100, gap-free, duplicates skipped); stale,
  duplicate and malformed live Redis payloads skipped; live buffer overflow
  closes 1013; hub shares one Redis subscription, fans out validated events,
  rejects malformed payloads and unsubscribes last client; two hubs on separate
  processes each receive the channel; hub overflow and subscribe failure
  (unreachable Redis) cleanup. Test channels use the separate
  `krikbuzz-test:match` prefix so a running Docker `outbox` worker (whose Redis
  Pub/Sub namespace is global across logical DBs) cannot inject `demo` events
  into test sockets.

**Backend suite and static checks:**

- `backend/.venv/Scripts/python.exe -m pytest -q` → **151 passed** in 100.28s
  (135 existing Phase 1–2 tests + 16 new Phase 3 tests).
- `ruff check app tests/test_outbox.py tests/test_realtime_ws.py` → clean;
  `ruff format --check` on Phase 2/3 app and test files → clean.
- `mypy app` → success, no issues in **50 source files**.

**Frontend checks (unchanged SPA, dependencies unchanged):**

- `npm run lint` → clean; `npm run typecheck` → clean;
  `npm test -- --run` → **11 passed** (3 files); `npm run build` → succeeds
  (125 modules).

**Docker rebuild and live runtime verification:**

- Rebuilt `backend`, `simulator` and `outbox` images; `docker compose up -d`
  recreated `backend`/`simulator` and started `outbox`. All six services report
  `healthy` (`docker compose ps`).
- Outbox worker logs: `Starting outbox publisher (poll=0.10s, batch=200)`, then
  immediately drained the pre-existing persisted backlog in 200-event batches
  (logs showed 1,349 events published within the first ~2s, e.g. totals 200,
  400, …, 1200, 1348, 1349) and continued publishing each new simulator ball.
  A DB snapshot during verification showed **1,355 outbox rows, 1,355 with
  `published_at` set, 1,320 ball rows, 0 unpublished**; a later snapshot showed
  1,385 rows / 1,346 balls, all published. A SQL check for any published row
  with an earlier unpublished row for the same match returned **0**.
- Live WebSocket through Nginx (`ws://127.0.0.1:5173/ws?matchId=demo&since=1319`):
  replayed persisted balls seq **1321, 1322** matching their exact PostgreSQL
  outbox payloads in order, then received live simulator balls seq **1323,
  1324** contiguously with `type:"ball"`, `match_id:"demo"`. A fresh connection
  with `since=0` replayed balls starting at seq **1, 2, 3**. Redis held
  `krikbuzz:outbox:heartbeat` and `krikbuzz:simulator:*` keys. `GET /api/health`
  through both `:8000` and Nginx `:5173` returned exactly `{"status":"ok"}`.
- Log scan across all Compose services found **0** matches for the local DB
  password/URL, `SECRET_KEY=...`, `VAPID`, `Bearer ...`, JWT-like strings,
  `sk-...` or `AIza...` patterns.
- **Final rebuild re-verification:** after adding the channel-prefix isolation
  and non-cancelling WebSocket wakeup loop, rebuilt `backend`/`simulator`/`outbox`
  and recreated the default services. All six report `healthy`; through Nginx,
  replay returned persisted balls **1598–1599** and live balls **1600–1601**
  arrived contiguously; fresh `since=0` replayed seq 1,2,3; a DB snapshot showed
  1,650 outbox rows / 1,650 published / 1,605 balls, 0 unpublished, 0
  published-before-unpublished inversions; log scan again found 0 secret
  pattern matches.

### Phase 3 known limitations (honest notes)

- **At-least-once, not exactly-once, live delivery:** a crash/failure between
  Redis publish and PostgreSQL commit republishes the batch. Server skips
  `seq <= lastSeq` and clients must also ignore duplicates by `seq` (documented
  contract). Non-ball lifecycle events have no `seq`; buffered duplicates of
  them are possible and not de-duplicated (no lifecycle id on the wire).
- **Replay covers ball events only:** after a reconnect with `since`, lifecycle
  events written while disconnected are not replayed (they carry no ball `seq`);
  persisted ball history is complete. This is acceptable for the live-score
  cursor but means a client relying on lifecycle notifications must read match
  detail via REST.
- **No automatic resume of an open WebSocket after Redis Pub/Sub failure:** the
  connection is closed (`1011`) and the client reconnects with its `since`.
  This is intentional fail-closed behavior, not auto-resubscribe.
- **Startup backlog drain and single publisher process:** batches are 200 rows
  per transaction/poll; a very large unpublished backlog drains over multiple
  loops and is not benchmarked for 100k-user scale yet. Multiple publishers
  safely coordinate per match via advisory locks (tested with two), but only
  one `outbox` container is run by default.
- **No WebSocket connection/rate limiting or auth-required mode yet:** the
  public feed is read-only and needs only `matchId`/`since`; token validation
  applies when a token is supplied. Per-IP connection limits and load/chaos
  tests are Phase 7 work.
- **No frontend live consumer yet:** the existing SPA still reads REST
  `/api/matches`; Phase 3 exposes and verifies the backend WebSocket feed and
  Nginx `/ws` proxy only. Live UI consumption is later-phase UI work.
- **Phase 2 limitations remain:** simplified cricket rules, probabilistic
  simulator with unpersisted RNG state, replay cost per request, admin simulate
  synchronous 1–20 deliveries, localStorage token trade-off, no HTTPS/WSS
  production deployment, no CI or browser E2E suite yet.

## Phase 3.1 — realtime hardening, frontend integration and load testing (working tree)

Approved by the developer as a sub-phase of Phase 3 before Phase 4. Full
measured evidence: [`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md).

### Backward-compatible backend additions

- `backend/app/services/scoring_service.py`: ball outbox payloads now include
  `innings_state` (`striker_id`, `non_striker_id`, `bowler_id`, `run_rate`) from
  the authoritative post-delivery projection, so the browser never re-derives
  strike rotation or bowler changes. Older persisted rows omit the key and
  clients tolerate its absence.
- `backend/app/services/match_queries.py` + `schemas/matches.py`:
  `GET /api/matches/{id}` adds `last_seq` (highest persisted ball seq for the
  match across all cycles) so clients can bound their initial sync window
  instead of loading full history.
- `backend/app/realtime/websocket.py`: opt-in `ready=1` query flag. After the
  confirmed subscription and the PostgreSQL replay, the server sends
  `{"type":"stream_ready","match_id":…,"since":…,"last_seq":…}` before draining
  buffered live events. Absent/`0` keeps the exact Phase 3 wire format; any
  other value closes `4400`. The frozen `/ws?matchId=&since=` contract and all
  ball payload fields are unchanged.

### Frontend live match centre

- Reusable modules: `types/realtime.ts`, `services/liveEvents.ts` (frame
  parser + URL builder), `services/liveReplay.ts` (`MatchReplayController`),
  `hooks/useBallReplay.ts`, `hooks/useMatchWebSocket.ts`,
  `hooks/useLiveMatch.ts`, `utils/liveMatch.ts`, components
  `LiveConnectionIndicator`, `LiveScoreboard`, `BallByBallFeed`,
  `RecentDeliveries`, page `MatchCentrePage` and route `/matches/:matchId`
  (linked from every match card).
- **Initial sync:** match detail → bounded latest-delivery window
  (`since = max(0, last_seq - 60)`) → scorecard (404 tolerated before a cycle
  exists). The WS cursor starts at the window head, lowered to the scorecard's
  innings `last_seq` when that snapshot is older, so the scoreboard cannot skip
  persisted deliveries. Full history never enters browser memory; the feed/DOM
  is capped at 200 deliveries while gap recovery still applies every missed ball.
- **Scoreboard and feed:** runs/wickets/overs/run rate, current batters, bowler,
  current over, last delivery and recent sequence are taken from the scorecard
  or the ball event's authoritative `score`/`innings_state`; no cricket rules
  run in the browser. Boundaries/wickets are highlighted, extras/wicket/delivery
  types are labelled, and the score animation is cosmetic only (respects
  `prefers-reduced-motion` through the existing global rule).
- **Reconnect algorithm (`MatchReplayController`):** exponential backoff with
  jitter and a 10 s cap; non-retryable close codes (`4400/4401/4404`) stop
  retrying; cleanup aborts the socket, timers and replay on unmount. Every valid
  frame is match-scoped and validated. Duplicates (`seq <= lastApplied`) are
  ignored; a gap (`seq > lastApplied + 1`) or an advertised `stream_ready` head
  buffers live frames and starts exactly one REST recovery
  (`GET /api/matches/:id/balls?since=lastSeq`), applies persisted balls in
  ascending order, drains the buffer without duplicates and repeats if draining
  reveals another gap. Failures retry with backoff and surface an error; a
  disposed controller drops all work.
- **Connection status:** the indicator only claims `Live` after `stream_ready`;
  replay frames, reconnects, Redis interruptions and non-retryable closes are
  shown distinctly (`Syncing replay`, `Reconnecting`, `Feed unavailable`,
  `Catching up` during gap recovery).
- **Scorecard refresh:** triggered by lifecycle events, innings/cycle changes,
  recovery completion and unknown player names; serialized (one in-flight
  request, queued re-run), bounded retries, and guarded by a monotonic
  latest-applied sequence so a stale response can never roll live values
  backwards.

### Verification evidence (all measured 2026-12-21)

- Backend: **153 passed**; Ruff check/format clean; mypy clean in 50 files.
- Frontend: typecheck/lint clean; **41 passed** in 8 files; production build
  succeeds (136 modules).
- 50-client load probe (75 s, 40-ball rewind, single Docker API through Nginx):
  50/50 connected and `stream_ready`, 70 persisted deliveries in ground truth,
  3,550 ball frames, **0 missing, 0 duplicates, 0 out-of-order, 0 raw gaps,
  0 disconnects**; live persistence-to-client latency **p50 0.113 s,
  p95 0.166 s, max 0.196 s** (all ≤ 1 s).
- Two API instances (Docker backend + a second local Uvicorn against the same
  PostgreSQL/Redis), 50 clients split 25/25 for 60 s: **0 missing, 0
  duplicates, 0 out-of-order**; p50 0.098 s, p95 0.145 s, max 0.158 s.
- Live Redis interruption: socket closed `1011` (never falsely live), new
  connections closed `1011`, three deliveries persisted during the outage
  (seq 3857–3859), and after Redis restarted the client reconnected with
  `since` and received every persisted delivery in order (0 missing,
  0 duplicates) before resuming live.
- Browser check on the real stack: match centre showed `Live` with real
  scoreboard/feed data and updated on new balls (seq 3874 → 3876); restarting
  the backend container showed `Reconnecting` (close 1006, seq frozen), then
  automatic return to `Live` at seq 3886 with the missed range applied and
  no gap alert.

### Independent review

An independent reviewer audited the uncommitted Phase 3.1 diff and reported
**no critical or high issues**. Follow-up fixes (all re-tested): per-innings
monotonic applied-sequence tracking for replayed balls, permanent-error pause
in gap recovery, REST resync after rejected frames, backoff reset only on real
deliveries, `Syncing name…` instead of raw UUIDs, and live-region/keyboard
accessibility of the connection indicator and recent-deliveries list. Remaining
review notes are documented as limitations (older backend without `last_seq`,
cursor ahead of persisted data after a database reseed).

### Phase 3.1 known limitations (honest notes)

- Load was generated from one host over loopback: it measures server-side
  handling and fan-out, not WAN latency or 100k-user scale. Latency assumes
  client/server clock agreement (same machine here; the probe fails on negative
  samples).
- The load probe checks deliveries against ground truth fetched at the end of
  the measurement window; a ball persisted after that snapshot is not part of
  the checked set.
- Lifecycle events remain live-only (no `seq`), so they are not replayed after
  reconnect; the scorecard refresh after recovery reconciles state instead.
- Gap recovery retries indefinitely with a 5 s cap while a known persisted head
  is unreachable (it never silently skips); the UI surfaces the error.
- `innings_state`/`last_seq` are present only on rows/detail written by the
  Phase 3.1 backend; older outbox rows and cached clients degrade gracefully.
  If an older backend omits `MatchDetail.last_seq`, initial sync falls back to
  `since=0` (full history). A client cursor ahead of persisted data (for
  example a tab open across a demo database reseed) receives `stream_ready` at
  its own `since` and will not see lower sequences until it reloads.
- Phase 3 limitations still stand: at-least-once duplicates possible,
  no WS rate limiting, single outbox publisher by default, no HTTPS/WSS
  production deployment.

## Phase 4 — over predictions, exactly-once scoring, leaderboard and moderated fan chat (committed at `34f2da2`)

Approved explicitly by the developer after Phase 3.1. Phase 4 was scoped to
include moderated fan chat plus the prediction/leaderboard engine.

### Schema (`0003_predictions_chat`)

- Migration `backend/migrations/versions/0003_predictions_chat.py` (revision
  `0003_predictions_chat`, down `0002_cricket`) creates:
  - `predictions` — `id`, `user_id` FK, `match_id` FK, `cycle_id` FK,
    `innings_id` FK, `innings_number`, `over_number`, `bucket` CHECK
    `0-5`/`6-10`/`11+`, `created_at`, `settled_at`; unique
    `(user_id, match_id, cycle_id, innings_number, over_number)`; CHECK innings
    `1..2`, over `1..20`; indexes on `(match_id, innings_id, over_number)` and
    `(user_id, match_id, created_at)`.
  - `prediction_scores` — immutable settlement rows with unique
    `prediction_id` (exactly-once backstop) and unique
    `(match_id, cycle_id, innings_number, over_number, user_id)`; CHECK
    `actual_runs >= 0`, bucket values, `points IN (0, 3, 10)`,
    exact/points consistency (exact => 10; non-exact => 0 or 3) and
    `is_correct = (points > 0)`; indexes on `(match_id, user_id)` and
    `(match_id, points)`.
  - `chat_messages` — `id`, `match_id` FK, `user_id` FK, `display_name`
    snapshot (80), `text` (CHECK length 1..280), `moderation_status` CHECK must
    be `accepted`, `moderation_category`, `moderation_reason`, `created_at`;
    indexes on `(match_id, created_at, id)` and `(user_id, created_at)`.
- `outbox_events.event_type` CHECK extended with `chat` and `leaderboard`;
  `outbox_events.cycle_id` made nullable (chat can exist for a match with no
  live cycle). Downgrade deletes `chat`/`leaderboard`/cycle-less outbox rows
  before restoring the old NOT NULL/check contract.
- All Phase 4 Pydantic contracts live in `app/schemas/engagement.py`; models in
  `app/models/engagement.py`; routes in `app/api/routes/engagement.py`.

### Predictions and open-over authority

- `GET /api/matches/{id}/predictions` (auth required, JWT + PostgreSQL user)
  returns `PredictionStateResponse`: match/cycle/innings ids and numbers,
  `open_over`, `open_over_state` (`open`/`submitted`/`unavailable`),
  `my_prediction`, `last_settled`, current-cycle `history` (newest first,
  limit 50) and cumulative `total_points` across all cycles of the match.
- `POST /api/matches/{id}/predictions` (auth required) accepts the frozen body
  `{innings, over, bucket}` (`bucket` one of `0-5`, `6-10`, `11+`; extra fields
  ignored) and returns the created `PredictionItem`. Missing/invalid token is
  `401`, malformed body/values `422`, unknown match `404`, and locked/past/
  future/ended/not-started/duplicate submissions `409` with explanatory detail.
- Open-over rule (`prediction_service.compute_open_over`): derived only from
  persisted live-cycle/in-progress-innings state. `current_over = legal_balls //
  6 + 1`; if the current over has no persisted delivery yet it is the open over,
  otherwise the following over is open. Innings completion or out-of-range
  values yield no open over. The frontend never decides or unlocks an over.
- Submission locks the `Match` row `FOR UPDATE` — the exact same lock every
  delivery writer takes — then locks the live cycle/innings and re-validates
  innings/over state. A request racing the first delivery of an over is
  therefore serialized: either the prediction commits before the over starts or
  it sees the started over and receives `409`. Duplicate protection is both an
  explicit check and the unique DB constraint via a nested savepoint that maps
  `IntegrityError` to `409`.

### Exactly-once settlement and leaderboard

- Scoring (`prediction_service.score_for_bucket`): exact bucket = **10**,
  adjacent bucket = **3**, otherwise **0**; `is_correct = points > 0`.
  Actual over runs sum `Ball.total_runs` for every delivery in that over,
  including all extras (wides/no-balls/byes/leg-byes). Buckets: `0-5`, `6-10`,
  `11+`.
- Settlement is wired into `_record_delivery` in the same transaction as the
  delivering ball and its outbox rows: on the 6th legal ball (`over_completed`)
  or when the innings completes (terminal partial over), all unscored
  predictions for that match/cycle/innings/over are scored and their
  `prediction_scores` rows plus `predictions.settled_at` are written. Unique
  `prediction_id` and fan/over constraints make re-scoring impossible. When at
  least one prediction was settled, a `leaderboard` outbox event
  `{"type":"leaderboard","match_id":"demo"}` is inserted in the same
  transaction; if nobody predicted that over, no extra event is emitted.
- Crash-safety net `reconcile_unsettled_predictions` runs inside
  `_record_delivery` and on the GET predictions/leaderboard routes. It finds
  pending prediction groups whose over is complete (6 legal balls, or an innings
  `completed` with at least one delivery in the over — a never-bowled over is
  not settled), takes the match lock only when actual work exists, re-checks,
  settles idempotently and emits a leaderboard event per settled group. Read
  routes commit only when they settled missed work.
- `GET /api/matches/{id}/leaderboard` (public; optional bearer token, invalid
  token still `401`; unknown match `404`) aggregates **persisted scored rows
  only** over the match's cycles: `rank`, `user_id`, `name`, `total_points`,
  `predictions_made`, `exact_predictions`, `correct_predictions`, `accuracy`
  (`round(correct * 100 / made, 2)`, `0` when none). Equal points share a
  competition rank (`RANK() OVER (ORDER BY total_points DESC)`); display order
  inside ties is deterministic (`total_points DESC, exact DESC, correct DESC,
  name ASC, user_id ASC`). Response includes `match_id`, `entries`, `total`,
  `limit`, `offset`, and `current_user` (the signed-in fan's entry even when
  outside the requested page). `limit` (1..200) and `offset` (>= 0) are optional;
  omitting `limit` returns all entries.

### Moderated fan chat

- `GET /api/matches/{id}/chat` (public) returns accepted messages only in
  chronological order `{messages, limit, has_more}`; `limit` 1..200 (default
  50), `before` (older page: latest `limit` before the timestamp, returned
  ascending) and `after` (forward scan ascending) cursor filters; unknown match
  `404`.
- `POST /api/matches/{id}/chat` (auth required) accepts only `{text}`; extra
  fields are ignored and identity comes strictly from the JWT/DB user. Text is
  sanitized (`\r\n`/`\r`/`\n`/`\t` become spaces, control characters removed,
  whitespace collapsed) and must remain 1..280 characters (`422` otherwise,
  including empty). Response shape is `{id, match_id, user:{name}, text,
  created_at}` — the same object embedded in the WebSocket `chat` event.
- The handler order is: match existence check (`404`) → capture `user_id` and
  `display_name` snapshot, release the read transaction → **Redis rate limiter**
  (`rl:chat:<user_id>`, default limit 5 per rolling 10 s from
  `CHAT_RATE_LIMIT_*`, existing atomic Lua sliding window with
  `fail_open=False`) → **moderation** → persist accepted message + outbox row
  in one transaction.
- Rate limiting uses Redis only (no process-local state): 6th attempt within
  the rolling window returns `429` with numeric `Retry-After` and
  `X-RateLimit-Limit`/`X-RateLimit-Remaining` headers; concurrent requests are
  atomic across processes and independent per user. Redis unavailability
  returns `503` before moderation is called. The limiter deliberately runs
  **before** moderation, so moderation-rejected attempts (and provider-failed
  attempts that pass rate limiting) consume slots; this is documented in
  `.env.example` and covered by tests.
- Moderation is mandatory real AI through the replaceable
  `ModerationProvider` interface (`app/ai/moderation.py`):
  - Production dependency `get_moderation_provider()` always constructs
    `GeminiModerationProvider`; a deterministic `ScriptedModerationProvider` is
    injected only in tests via FastAPI dependency override.
  - `GeminiModerationProvider` calls `models/{model}:generateContent` with
    `x-goog-api-key` header (never key in URL/logs), timeout, model, base URL
    and retry count from `GEMINI_*` settings. Prompt/system instruction treats
    the message as JSON-encoded untrusted data and forbids following embedded
    instructions; response uses JSON MIME + strict schema
    `{allowed: boolean, category: string, reason: string}` validated with
    Pydantic strict mode (`extra="forbid"`), tolerating markdown code fences.
  - Abusive/disallowed decisions return `422` and the message is never
    persisted or broadcast. Provider `promptFeedback.blockReason` or
    safety/prohibited finish reasons map to a disallowed `provider_blocked`
    decision. Missing API key, transport error, exhausted retries (429/5xx),
    non-retryable HTTP error, malformed envelope/JSON/schema, or any unexpected
    provider bug all fail closed with `503` (generic detail), never silent
    acceptance. Logs contain match/user/category/status/error class only — no
    message text or API key.
  - Real-key smoke script `scripts/moderation_smoke.py` reads `GEMINI_API_KEY`
    from the environment, makes a real moderation call and prints decisions
    without the key or message text. The missing-key path was verified locally
    (prints `GEMINI_API_KEY is not set...; no network request was made.` and
    exits 2). **The real-key smoke run has NOT been executed on this machine**
    because no `GEMINI_API_KEY`/`GOOGLE_API_KEY` is present in the environment
    or `.env`; see limitations below.

### Realtime extension through the existing outbox

- No second Pub/Sub mechanism and no process-local bypass: accepted chat writes
  `ChatMessage` + `OutboxEvent(event_type="chat", payload={"type":"chat",
  "message":{id, match_id, user:{name}, text, created_at}})` in the same
  transaction. Settlement writes `OutboxEvent(event_type="leaderboard",
  payload={"type":"leaderboard","match_id":...})` in the delivery/settlement
  transaction. Both are drained by the existing ordered `OutboxPublisher`
  worker and fanned out by the existing Redis hub/`/ws` endpoint.
- `/ws` replays only persisted `ball` events with `seq > since`; live `chat`
  and `leaderboard` frames are delivered live to connected sockets (and are not
  part of `seq` replay). Reconnecting clients recover chat via REST history and
  leaderboard/prediction state via REST, then resume live.
- Verified in real Uvicorn WebSocket integration test: outbox publisher ->
  WS delivers `chat` and `leaderboard` frames live while persisting ball replay
  remains balls-only.

### Frontend integration

- New/changed modules: `types/api.ts` + `types/realtime.ts` (prediction,
  leaderboard, chat and live event types), `services/engagement.ts`,
  `services/liveEvents.ts` parser validation for `chat`/`leaderboard`,
  `services/liveReplay.ts` dispatch of engagement events without touching ball
  `seq` tracking, `hooks/useBallReplay.ts`, `hooks/useLiveMatch.ts`,
  `hooks/useMatchEngagement.ts`, `utils/engagement.ts`, and panels
  `PredictionPanel`, `LeaderboardPanel`, `ChatPanel` integrated into
  `MatchCentrePage`.
- **Prediction panel** renders backend-driven states: loading, unauthenticated
  prompt, API error + retry, open (upcoming over, 3 bucket radios, countdown/
  open indicator, backend state line, points/history), submitting, accepted,
  already-submitted (inputs locked), locked, calculating (pending earlier over),
  over-completed/revealed (actual runs, bucket, points, explanation, history).
  Late `409` rejections keep a persistent alert while immediately refreshing
  backend state. Prediction state refreshes on live ball/lifecycle transitions
  and leaderboard events.
- **Leaderboard panel** shows rank, fan, points, predictions made, correct,
  exact and accuracy with the current fan's row highlighted and a separate
  current-position summary; handles loading, empty, error + retry; refreshes on
  WebSocket `leaderboard` events by re-querying persisted data (no duplicate
  row merging).
- **Chat panel** shows public history with loading/empty/error states, loads
  older pages via `before`, renders names/text/timestamps with React escaping
  (no raw HTML), accepts 1..280 chars with counter, sends authenticated POST,
  shows 422 moderation rejection, 503 moderation unavailable, 429 `Retry-After`
  countdown with send disabled until expiry, and connection state
  (`connecting`/`syncing`/`live`/`reconnecting`/`unavailable`). Messages from
  history, live WebSocket `chat` events and POST responses are merged and
  de-duplicated by message id; on initial live/reconnect it resyncs recent
  history (limit 200) to fetch missed messages. Unauthenticated visitors can
  read history but see a login prompt instead of the composer.

### Phase 4 test and verification evidence (measured 2026-12-22)

All tests ran against real isolated PostgreSQL 16 (`krikbuzz_test` on port
55432) and Redis 7 DB 15 (port 56379); no mocked database.

- **Backend suite:** `backend/.venv/Scripts/python.exe -m pytest -q` →
  **203 passed** (153 existing Phase 1–3.1 tests + **50 new Phase 4 tests**).
  - `tests/test_predictions.py` (8): bucket boundaries and scoring matrix
    (exact 10 / adjacent 3 / otherwise 0), auth/validation/initial state,
    full flow (submit -> duplicate 409 -> started-over lock 409 -> revealed
    status), three-bucket scoring with extras and leaderboard ranking
    (tie deterministic order/rank + accuracy), idempotent settlement and
    reconcile recovery of missed scores, partial final over settlement on
    innings completion + reconcile, concurrent duplicate and multi-user
    submissions, and submission racing first delivery serialized on the shared
    match row lock.
  - `tests/test_chat.py` (9): auth/validation/sanitization/display-name
    snapshot/outbox, exact 280 vs 281 chars, moderation rejection 422 consumes
    rate-limit slots, moderation failures and missing key 503 (not persisted/
    broadcast), 6th message 429 per user independently (5 allowed, 6th denied,
    other user unaffected, numeric Retry-After), atomic concurrency (e.g.
    concurrent attempts never exceed limit 5), Redis unavailable fail-closed
    503 without calling moderation, history pagination/order/match scope, and
    message + outbox single-transaction atomicity.
  - `tests/test_moderation.py` (32 collected incl. parametrizations): real
    `GeminiModerationProvider` with mocked HTTP transport — request framing/
    schema/header auth (key never in URL/body), timeout/model/base URL
    configuration, code fence parsing, provider safety blocks, missing key
    fails closed without network, invalid model output/malformed envelopes/
    invalid JSON fail closed, transient 429/5xx retries then success, retries
    exhausted and non-retryable failures fail closed, client error not retried,
    timeout retried with logs free of key/message, and factory returns the real
    Gemini provider.
  - `tests/test_realtime_ws.py` gained
    `test_ws_delivers_chat_and_leaderboard_and_replays_balls_only`.
- **Static checks:** `ruff check .` clean; `mypy app` success (no issues in
  **58 source files**); `ruff check scripts/moderation_smoke.py` clean.
- **Frontend:** `npm run typecheck` clean, `npm run lint` clean, `npm test --
  --reporter=dot` → **58 passed** in **9 files** (41 existing + 17 new across
  `src/test/engagement.test.tsx` and expanded live parser/replay tests);
  `npm run build` succeeds (142 modules). New tests cover prediction panel
  states/submission/submitting/accepted/already-submitted/locked/calculating/
  revealed/error retry/late 409 refresh/WS over transition, leaderboard
  loading/error/empty/ties/current fan/WS refresh without duplicate rows, chat
  history/render escaping/older pagination/POST 422/503/429 countdown/POST+WS
  id de-duplication/reconnect catch-up/offline state, and chat/leaderboard
  event parsing and replay dispatch.
- **Docker rebuild and live stack (2026-12-22):** rebuilt backend, outbox,
  simulator and frontend images; recreated services; all six containers report
  `healthy`. Backend entrypoint log records
  `Running upgrade 0002_cricket -> 0003_predictions_chat`. Through Nginx on
  `http://127.0.0.1:5173`: `GET /api/health` → `200 {"status":"ok"}`;
  `GET /api/matches/demo/leaderboard` → `200` empty persisted leaderboard;
  `GET /api/matches/demo/chat?limit=5` → `200` empty history;
  `GET /api/matches/demo/predictions` without token → `401`.
- **50-client WebSocket probe** (`scripts/websocket_load_test.py` against the
  rebuilt Docker stack through Nginx on 2026-12-22, default 60 s window):
  50/50 clients connected and ready; 25 persisted deliveries in ground truth;
  1,300 ball frames, 50 `stream_ready` frames; **0 missing, 0 duplicate
  ball frames, 0 out-of-order, 0 raw gaps, 0 disconnects**; live
  persistence-to-client latency (1,200 samples) **p50 0.113 s, p95 0.157 s,
  max 0.168 s**; all live samples ≤ 1.000 s → **RESULT: PASS**.
- **Real-key Gemini smoke test:** not executed (no real key available on this
  machine). Only the protected missing-key behavior of
  `scripts/moderation_smoke.py` was verified. No AI output or real moderation
  verdict is claimed.

### Phase 4 final verification (measured 2026-12-22, on top of `34f2da2`)

Full report: [`docs/PHASE4_FINAL_VERIFICATION.md`](docs/PHASE4_FINAL_VERIFICATION.md).
Every result below was measured in this final pass; no real-key Gemini result
is claimed.

- **Gemini key availability:** host `GEMINI_API_KEY`/`GOOGLE_API_KEY` absent,
  root `.env` has neither key (key names checked only, values never printed),
  `backend/.env` absent, running backend container key empty with
  `AI_PROVIDER=gemini`. `scripts/moderation_smoke.py` (expanded in this pass to
  six samples: normal cricket discussion, cricket criticism, harassment, hate,
  threat, targeted degradation) exited `2` with the missing-key message and
  made no network request. Safe `.env`/shell configuration steps for a later
  real-key run are documented in the report.
- **Live backend through Nginx (`http://127.0.0.1:5173`):** all six containers
  healthy; `/api/health` `200 {"status":"ok"}`; readiness `200` database+Redis
  ok. Disposable fan prediction submission for open over 10 (`0-5`) → `200`
  pending, duplicate → `409`, state showed submitted; a second fan's over-13
  `6-10` call settled against persisted 20 runs (`11+`) for **+3** points.
  Leaderboard `200` with 2 tied rank-1 entries (3 pts, 1/1, 100%) and signed-in
  `current_user`; DB held 2 predictions, 2 prediction_scores, 2 leaderboard
  outbox rows. Chat history `200` empty. Missing-key chat bursts: fresh fan got
  five `503`s, 6th attempt **`429` with numeric `Retry-After: 10`**, independent
  fan got `503` (per-user independence). PostgreSQL stayed at **0 chat_messages
  and 0 chat outbox rows**; logs carried only `ModerationProviderError` class,
  no message/key. Auth/validation boundaries live: unauth/invalid token `401`,
  empty or 281-char text `422`, unknown match `404`.
- **Live Redis interruption:** stopping `redis` made readiness `503` with Redis
  `unavailable`; public chat history remained `200`; authenticated chat POST
  returned fail-closed `503` via JWT revocation dependency
  (`Authentication service is temporarily unavailable.`) before the limiter,
  with no chat/outbox writes. Restarted Redis → readiness `200` and all healthy.
  Limiter-specific failure (`enforce_rate_limit` error, moderation not called,
  `503`) is covered by `test_chat_redis_unavailable_fails_closed_without_moderation`.
- **Live browser (`/matches/demo`, no redesign):** logged in as disposable fan;
  connection `LIVE` with advancing seq; prediction panel showed open over and
  buckets, accepted/locked `6-10` call for over 13, calculating state, then
  revealed **`+3 pts`** with actual 20 runs (`11+`), total points 3 and scored
  history; leaderboard refreshed live with two tied rank-1 rows and `YOU` /
  `YOUR POSITION` summary. Empty chat history rendered; normal send with missing
  key showed `Chat moderation is temporarily unavailable...` and preserved
  input with 0 messages; next send after slots consumed showed
  `Rate limit reached. Try again in 4 seconds.` During Redis stop the UI showed
  `SYNCING`/`RECONNECTING`, then recovered to `LIVE`, advanced seq 7372 → 7377
  and refetched `/api/matches/demo/chat?limit=200`; console had only expected
  503/429 failed-resource entries and no JS exceptions.
- **Not live-verified in browser:** accepted `200` chat, realtime `chat` WS
  delivery/dedupe, moderation-rejection `422` UI and catch-up of actual accepted
  messages (no key). These remain covered only by the 58 Vitest tests and
  deterministic-provider backend tests.
- **Final automated quality gate:** backend **203 passed** in 155.93s; `ruff
  check .` clean; `ruff format --check .` → **82 files already formatted**
  (after whitespace-only formatting of `backend/migrations/versions/0001_users.py`);
  `mypy app` clean in 58 files; smoke script Ruff lint/format clean; frontend
  typecheck/lint clean, **58 passed** in 9 files, build succeeds (142 modules,
  JS 442.39 kB / 131.16 kB gzip). Phase 3.1 WS tests remain in the passing
  suite.
- **Final 50-client WS probe rerun:** 50/50 clients ready, 24 persisted
  deliveries (`seq 7390..7413`), 1,250 ball frames, 0 missing/duplicate/
  out-of-order/raw-gap/disconnect; latency p50 **0.109 s**, p95 **0.157 s**,
  max **0.174 s** → **PASS**.
- **Small verification-pass changes:** six-sample moderation smoke matrix in
  `scripts/moderation_smoke.py` (and removal of an unused `noqa`), whitespace-only
  Ruff formatting of migration `0001_users.py`, new final verification report and
  this status update. No application logic or frontend behaviour changed; the
  migration edit is whitespace-only formatting.

### Phase 4 known limitations (honest notes)

- **Real Gemini moderation smoke unrun:** the Gemini provider is covered by
  deterministic unit tests with mocked HTTP responses and by fail-closed API
  tests, but no live network call was made with a real `GEMINI_API_KEY` here.
  In production/local Docker without a key, `POST /api/matches/demo/chat`
  correctly returns `503` until `GEMINI_API_KEY` is configured. Run
  `scripts/moderation_smoke.py` with a real key before claiming live AI
  moderation operation.
- **Rate-limit accounting:** every structurally valid POST for an existing
  match consumes a slot after auth, including moderation rejections and
  provider-failure attempts; a user can hit `429` sooner if rejected messages
  count. This is intentional and documented.
- **Synchronous moderation latency:** chat POST waits for the moderation call
  (configurable timeout + retries); it never blocks ball scoring or the
  WebSocket ball feed, but a slow provider can delay chat sends up to the
  timeout/retry budget before returning 503.
- **Live-only non-ball events:** `chat` and `leaderboard` outbox events carry
  no replayable `seq`; after reconnect they are recovered through REST
  (`GET /chat`, `GET /leaderboard`, `GET /predictions`). At-least-once outbox
  delivery can duplicate frames; chat de-duplicates by message id and
  leaderboard refresh is idempotent.
- **Leaderboard scope:** rankings aggregate all persisted scored predictions
  across the match's cycles (no per-cycle filter in the API/UI yet); only fans
  with at least one scored prediction appear. Prediction state returns the 50
  newest current-cycle rows in `history`; `total_points` is match-cumulative.
- **Prediction open-over model:** the open over is derived from persisted
  innings projection/over presence; a match with no live innings returns
  `unavailable` (`open_over: null`). There is no editing/deleting predictions.
- **No real-key browser chat session was exercised** (no accepted chat message
  or realtime `chat` frame could be produced); live browser verification in the
  final pass covered the match centre, predictions/settlement/leaderboard,
  chat history/empty state, missing-key 503 feedback, 429 rate-limit feedback
  and reconnect resync, while accepted/rejected chat flows are covered by the
  58 Vitest/Testing Library tests and deterministic-provider backend tests.
- Phase 1–3.1 limitations remain as listed in their sections (simplified
  cricket rules, at-least-once realtime, localStorage token, local HTTP-only
  stack, no CI/E2E, etc.).

## Phase 5 — grounded AI commentary, Ask the Match, innings summaries and AI worker

Approved explicitly by the developer after the Phase 4 report. Full measured
evidence: [`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md).

### Schema (`0004_grounded_ai`)

- Migration `backend/migrations/versions/0004_grounded_ai.py` (revision
  `0004_grounded_ai`, down `0003_predictions_chat`) creates:
  - `ai_jobs` — durable background queue: `id` identity bigint PK, `match_id`,
    `cycle_id`, nullable `ball_id`/`innings_id`, `kind` (`commentary`/
    `innings_summary`), `status` (`pending`/`processing`/`completed`/`failed`),
    `attempts`, `available_at`, `locked_at` (lease token), `last_error`,
    `created_at`/`updated_at`; CHECK target consistency (commentary has
    `ball_id` and no `innings_id`; summary the reverse), attempts >= 0; unique
    partial indexes `uq_ai_jobs_commentary_ball` (one commentary job per ball)
    and `uq_ai_jobs_innings_summary` (one summary job per innings); claim index
    `(status, available_at, id)` and match/created index.
  - `ai_commentary` — one persisted row per ball (`ball_id` unique), with
    match/cycle/innings/ball/innings_number/over/delivery/seq, `text` CHECK
    1..700, `provider` CHECK `gemini`/`fallback`, nullable `model`,
    `is_fallback` default false, `created_at`; index `(match_id, seq)`.
  - `innings_summaries` — one persisted row per innings (`innings_id` unique),
    with match/cycle/innings/innings_number, JSONB `highlights` CHECK
    `jsonb_array_length(highlights) = 3`, `provider` CHECK, nullable `model`,
    `is_fallback`, `created_at`; index `(match_id, created_at)`.
  - `outbox_events.event_type` CHECK extended with `commentary` and
    `innings_summary` (10 event types total).
  - Migration backfill inserts pending `commentary` jobs for all pre-existing
    balls and pending `innings_summary` jobs for all completed innings using
    `ON CONFLICT DO NOTHING`; unique partial indexes make the backfill safe.
- Models in `app/models/ai.py` (exported from `app/models/__init__.py`),
  contracts in `app/schemas/ai.py`, routes in `app/api/routes/ai.py` mounted in
  `app/api/router.py`.
- Schema reference updated in [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).

### Grounding, validation and deterministic fallbacks

- `backend/app/services/ai_grounding.py` holds pure functions:
  - allowed-number/name collection from controlled fact payloads and textual
    grounding cleaning/validation (rejects output containing numbers, names or
    web/markup/SQL-like content not present in the facts; commentary max 700
    chars, summary highlights max 240 chars);
  - `validate_summary_highlights` requires exactly three distinct grounded
    highlights; `validate_commentary_text`/`validate_ask_answer` validate
    provider output against the same facts;
  - deterministic fallback builders produce factual commentary for every
    delivery type and both innings shapes, three-highlight summary fallbacks
    for both innings, and Ask fallback answers for every supported intent;
  - `detect_ask_intent` maps supported questions to nine intents: `score`,
    `target`, `wickets`, `boundaries`, `top_scorer`, `player`, `bowling`,
    `last_over`, `result`. Unsupported questions return the fixed
    `ASK_REFUSAL`:
    `I can only answer questions about the live match score, batters, bowlers, overs and recent deliveries from the stored match facts.`
- `backend/app/services/ai_service.py` performs controlled retrieval with
  explicit SQL over persisted PostgreSQL rows (no SQL/tools are ever exposed to
  the model):
  - commentary facts load the persisted ball, teams/rosters, and the
    post-ball score aggregate for that innings;
  - summary facts replay persisted deliveries with the existing cricket engine
    (`replay_innings`) and extract innings totals, extras, top scorer, best
    bowler and (second innings only) match result summary;
  - Ask facts load teams/players, the live/latest cycle and its latest innings,
    replay persisted balls and expose only the facts relevant to the detected
    intent (score/target/wickets/boundaries/top scorer/player/bowling/last
    over/result); missing context is handled explicitly (for example player
    fallback handles a missing/None player; unsupported facts refuse).
  - Every provider failure, missing key or invalid provider output settles as
    labelled deterministic fallback text (`provider="fallback"`,
    `is_fallback=true`, `model=null`); refusal responses are
    `provider="fallback"`, `is_fallback=true`, `refused=true` with the fixed
    refusal, never presented as AI-generated.

### Gemini provider integration

- `backend/app/ai/gemini_client.py` extracts the shared Gemini JSON transport
  from moderation (`GeminiJsonClient`) used by both moderation and grounded AI:
  `models/{model}:generateContent`, key sent only in the `x-goog-api-key`
  header, configurable base URL/model/timeout/retries, strict JSON parsing
  (defensive code-fence handling), retries on transport/timeout/429/5xx.
- `backend/app/ai/moderation.py` was refactored onto the shared client while
  preserving its Phase 4 contract (fail-closed `503`, strict moderation schema,
  safety blocks, safe logs).
- `backend/app/ai/grounded.py` defines the replaceable `GroundedProvider`
  protocol and production `GeminiGroundedProvider` for commentary, innings
  summaries and Ask answers: prompts frame facts as controlled JSON data, forbid
  tool/SQL use, parse strict JSON outputs, validate with the grounding
  validators, map provider safety blocks/malformed/invalid output to
  `GroundedProviderError`; logs record error classes only (no API key). A
  scripted provider exists only in tests (`backend/tests/ai_helpers.py`) via
  FastAPI dependency override; production `get_grounded_provider()` always
  returns the real Gemini provider.
- `GEMINI_API_KEY` empty means chat moderation still fails closed `503` and
  grounded AI settles labelled fallbacks; no fake provider is used in
  production.

### Durable `ai_jobs` queue and `ai-worker`

- `backend/app/services/scoring_service.py` inserts AI jobs in the same
  delivery/innings transaction as the ball/outbox writes:
  - one `commentary` job per persisted ball (written alongside ball insert);
  - one `innings_summary` job when an innings completes (first and second
    innings), unique per innings.
  Scoring and ball/outbox persistence never wait for an external AI call.
- `backend/app/workers/ai_worker.py` is the dedicated worker (`python -m
  app.workers.ai_worker`):
  - polls due jobs every `AI_WORKER_POLL_INTERVAL_SECONDS` (default 0.25s) and
    claims one with `FOR UPDATE SKIP LOCKED`, marking `status='processing'`,
    incrementing `attempts`, and setting `locked_at` as a renewable lease token;
  - renews the lease while the provider call is in flight (using
    `AI_WORKER_LEASE_SECONDS`, default 30s); expired processing jobs are
    reclaimable, and expired jobs at/above `AI_WORKER_MAX_ATTEMPTS` (default 3)
    are marked `failed`;
  - builds facts and calls the provider outside any database transaction;
  - missing key/provider error/invalid output produces a deterministic fallback
    result immediately without retries; unexpected job exceptions record
    `last_error` and retry with exponential backoff (`AI_WORKER_RETRY_SECONDS`
    default 2s) up to `AI_WORKER_MAX_ATTEMPTS`, then mark `failed`;
  - persists the result and its live outbox event (`commentary` or
    `innings_summary`) in one fenced transaction that requires
    `status='processing'` and the same `locked_at` token, so a stale worker
    cannot overwrite a reclaimed job;
  - idempotent by unique constraints (`ai_commentary.ball_id`,
    `innings_summaries.innings_id`, unique partial job indexes, outbox
    `ball_id` uniqueness/null combinations) and `ON CONFLICT DO NOTHING`;
    reprocessing a completed/conflicting job increments the processed counter
    but creates no duplicate result/event;
  - writes heartbeat `krikbuzz:ai:heartbeat` (Redis TTL) and stops cleanly on
    shutdown.
- `docker-compose.yml` activates `ai-worker` as the seventh default service
  using `Dockerfile.backend` with
  `entrypoint: ["python", "-m", "app.workers.ai_worker"]`, `x-backend-env`,
  depends on healthy `db`/`redis`/`backend`, and health-checks the Redis
  `krikbuzz:ai:heartbeat` key.
- New settings in `Settings`, `.env.example`, Compose `x-backend-env`:
  `AI_WORKER_POLL_INTERVAL_SECONDS=0.25`, `AI_WORKER_LEASE_SECONDS=30`,
  `AI_WORKER_RETRY_SECONDS=2`, `AI_WORKER_MAX_ATTEMPTS=3`,
  `ASK_RATE_LIMIT_REQUESTS=10`, `ASK_RATE_LIMIT_WINDOW_SECONDS=60`,
  `ASK_MAX_QUESTION_LENGTH=500`.

### Realtime extension through the existing outbox

- Outbox event types are now 10: `match_started`, `cycle_started`,
  `cycle_completed`, `innings_started`, `innings_completed`, `ball`, `chat`,
  `leaderboard`, `commentary`, `innings_summary`.
- AI worker writes `OutboxEvent(event_type="commentary"|"innings_summary",
  ball_id=NULL, seq=NULL, payload={"type":<event_type>, ...persisted item
  fields})` in the same fenced transaction as the result row. The existing
  ordered `OutboxPublisher` drains them through Redis Pub/Sub to `/ws`; no
  second realtime mechanism was added.
- `/ws` continues to replay only persisted `ball` events with `seq > since`
  (commentary/summaries are not replayed during handshake); live
  `commentary`/`innings_summary` frames are delivered to connected clients.
- Frontend `useMatchEngagement` merges live frames with REST history:
  commentary de-duplicated by id and `seq` (ascending canonical, displayed
  newest first), summaries de-duplicated by id and `innings_id` (newest
  first). On initial live/reconnect (`onRealtimeLive`) it resyncs commentary
  (`limit=200`) and summaries (`limit=20`) alongside chat/leaderboard, so
  frames missed while disconnected are recovered via REST.

### API contracts

- `GET /api/matches/{id}/commentary` (public): persisted commentary in
  ascending `seq`; `limit` 1..200 default 100; optional `after_seq` cursor
  (`>= 0`); response `{match_id, commentary, limit, has_more}`; items carry
  `id`, `match_id`, `cycle_id`, `cycle_number`, `ball_id`, `innings_id`,
  `innings_number`, `over_number`, `delivery_in_over`, `seq`, `text`,
  `provider`, `model`, `is_fallback`, `created_at`; unknown match `404`;
  invalid limits/cursor `422`.
- `GET /api/matches/{id}/summaries` (public): persisted summaries newest first;
  `limit` 1..50 default 20; response `{match_id, summaries, limit}`; items carry
  `id`, `match_id`, `cycle_id`, `cycle_number`, `innings_id`, `innings_number`,
  `highlights` (exactly three), `provider`, `model`, `is_fallback`,
  `created_at`; unknown match `404`; invalid limit `422`.
- `POST /api/matches/{id}/ask` (auth required):
  - auth is enforced before body validation (`401` unauthenticated even with an
    invalid body); body accepts only `{question}` (extra fields ignored) and
    sanitizes line breaks/tabs/control characters and collapses whitespace;
    1..`ASK_MAX_QUESTION_LENGTH` (500) chars (`422` empty/over-long); unknown
    match `404`;
  - facts are prepared from a read pass, the DB transaction is released, then
    the per-user Redis Lua sliding-window limiter (`rl:ask:<user_id>`, default
    10 requests / 60s) runs fail-closed (`503` if Redis unavailable; `429` with
    numeric `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` when
    exceeded). The limiter counts every authenticated request for an existing
    match after body validation, including refusals/provider failures;
  - supported intents are answered from the controlled facts (Gemini when
    available, otherwise grounded deterministic fallback); unsupported
    questions return the fixed refusal with `refused=true`; response
    `{match_id, question, answer, intent, provider, is_fallback, refused}`.
    Answers are not persisted and there is no conversation memory.

### Frontend integration

- New/changed modules: `utils/ai.ts` (merge/dedupe commentary and summaries),
  `types/api.ts` + `types/realtime.ts` (AI AI item/response/event types),
  `services/engagement.ts` (public commentary/summaries GETs with `auth:
  false`, authenticated Ask POST), `services/liveEvents.ts` +
  `services/liveReplay.ts` (parse/dispatch `commentary`/`innings_summary`
  without touching ball sequencing), `hooks/useBallReplay.ts`,
  `hooks/useLiveMatch.ts`, `hooks/useMatchEngagement.ts` (AI history/live state,
  reconnect resync, ask mutation), components `CommentaryFeed`,
  `AskMatchPanel`, `InningsSummaryPanel`, and `MatchCentrePage` wiring.
- **CommentaryFeed:** renders loading/error with retry/empty states, newest
  first from canonical ascending order, bounded count display, honest provider
  labels (`AI · Gemini` only for `provider="gemini"` with
  `is_fallback=false`; otherwise `Deterministic fallback`), and exposes
  `data-testid="commentary-panel"`, `data-testid="commentary-item"`,
  `data-provider`, `data-fallback`.
- **InningsSummaryPanel:** renders each completed innings' three highlights,
  loading/error with retry/empty states, honest provider/fallback labels,
  `data-testid="innings-summary-panel"`, `data-testid="innings-summary-item"`.
- **AskMatchPanel:** `data-testid="ask-match-panel"` with `data-state` one of
  `unauthenticated|empty|loading|error|refused|fallback|answered`; login prompt
  when unauthenticated (never calls Ask); inline validation for empty/invalid
  input without an API call; 401/429/503 messages; response
  `data-testid="ask-response"` with `data-provider`, `data-fallback`,
  `data-refused`; refused responses render as refused/outside-match-data rather
  than AI or fallback-as-AI, and fallback responses show an explicit
  deterministic-fallback/not-AI notice.
- **Match centre layout:** commentary feed and Ask panel grid appear after the
  top scoreboard section; innings summary panel sits in the aside above the
  feed explanation; grounded-AI bullet added.

### Phase 5 test and verification evidence (measured 2026-12-23)

All tests ran against real isolated PostgreSQL 16 (`krikbuzz_test` port 55432)
and Redis 7 DB 15 (port 56379); no mocked database. Full live details:
[`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md).

- **Backend suite:** `backend/.venv/Scripts/python.exe -m pytest -q` →
  **277 passed** (203 existing Phase 1–4 tests + **74 new collected Phase 5
  tests**):
  - `tests/test_ai_grounding.py` (20 collected): allowed numbers/names
    extraction, strict grounded text validation, commentary validation,
    three-distinct-highlight summary validation, deterministic fallback
    commentary for every delivery type + special deliveries + long-text
    truncation, fallback summaries for both innings shapes, Ask intent mapping
    and fallback answers for every intent, Ask request sanitization/validation;
  - `tests/test_ai_provider.py` (39 collected, mocked HTTP transport): real
    `GeminiGroundedProvider` request framing/header auth/timeout/model/base URL,
    JSON code-fence parsing, invalid commentary/summary/Ask output, blocked/
    malformed envelopes and provider error mapping;
  - `tests/test_ai_api.py` (14): commentary/summaries history ordering, bounds,
    cursor, labels, public access/404; Ask auth-before-validation, 404,
    422/sanitization, per-user rate limit fail-closed and 429 headers,
    supported/unsupported/fallback contracts; scoring/innings transaction job
    enqueue, idempotent commentary/summary persistence, worker lease/claim/
    renewal/fencing/retry/backoff/failed/fallback settlement and idempotent
    reprocessing;
  - `tests/test_realtime_ws.py` gained
    `test_ws_delivers_live_commentary_and_summary_but_replays_balls_only`.
- **Static checks:** `ruff check app tests` clean; `ruff format --check app
  tests migrations` → **95 files already formatted**; `mypy app` → success, no
  issues in **66 source files**.
- **Frontend:** `npm run typecheck` clean; `npm run lint` clean;
  `npm test -- --reporter=dot` → **71 passed** in **11 files** (Vitest 5.1.2;
  58 existing + 13 new collected across `src/test/ai.test.ts`,
  `src/test/aiFeatures.test.tsx` and expanded live parser/replay tests);
  `npm run build` succeeds (146 modules). Tests cover merge/dedupe/order,
  honest fallback labels, loading/error/retry/empty states, unauthenticated
  Ask prompt, empty-input validation, loading → grounded/fallback/refusal
  states, 429 handling, reconnect resync, and commentary/summary event parsing
  and replay dispatch.
- **Docker stack:** rebuilt backend/frontend images; all **seven** services
  (`db`, `redis`, `backend`, `frontend`, `simulator`, `outbox`, `ai-worker`)
  healthy; backend entrypoint applied migration `0004_grounded_ai`;
  `/api/health` through Nginx `200 {"status":"ok"}`; `ai-worker` heartbeat
  present. At a DB snapshot during verification: `ai_jobs = 13,941` all
  completed (0 pending/processing/failed), `ai_commentary = 13,821` all
  fallback (`gemini = 0`), `innings_summaries = 120` all fallback with three
  highlights each, all `13,941` AI outbox rows published. The migration
  backfilled ~13,490 commentary jobs and ~118 summary jobs, which the worker
  drained as labelled fallbacks without a key; counts continue to grow while
  the simulator runs.
- **Live HTTP through Nginx:** verification script **ALL PASS** (26 checks) —
  unknown match `404` for commentary/summaries; limit bounds `422`; commentary
  history `200` with shape, ascending `seq`, `after_seq` cursor and labelled
  rows; summaries `200` with three labelled highlights per row; Ask `401`
  auth-before-validation, `404`, empty/over-long `422`; unsupported question
  fixed labelled refusal; supported question sanitized and labelled fallback
  without key; per-user `429` with numeric `Retry-After` and `X-RateLimit-*`;
  remaining quota allowed and independent per user; commentary still reachable
  after limits. Disposable fan signup returned HTTP `200` (existing Phase 1
  route).
- **Live WebSocket through Nginx:** verification script **ALL PASS** —
  `ready=1` handshake replays persisted balls only before `stream_ready` (no
  commentary replay); live `commentary` frame from outbox/Redis with valid
  payload, `seq` and `created_at`; tail connection receives live frames only.
  A dedicated summary watcher observed a live `innings_summary` frame (cycle
  60, innings 1, provider `fallback`, `is_fallback=true`, `model=null`, three
  highlights, created `2026-12-23T07:38:25.911443Z`) with counts
  `stream_ready=1`, `ball=91`, `commentary=91`, `innings_completed=1`,
  `innings_started=1`, `innings_summary=1`.
- **Fresh 50-client WS load probe** (`scripts/websocket_load_test.py`, 60 s
  Docker stack through Nginx): 50/50 clients ready, 25 persisted deliveries
  (`seq 13741..13765`), 1,300 ball frames, 1,518 lifecycle/non-ball frames; 0
  missing, 0 duplicates, 0 out-of-order, 0 raw gaps, 0 malformed, 0
  disconnects; live latency p50 **0.116 s**, p95 **0.164 s**, max **0.206 s**;
  all samples ≤ 1 s → **PASS**.
- **Live browser (`/matches/demo`):** real match centre showed `LIVE`
  connection, 100 → 239 commentary items and 20 summaries, all labelled
  `fallback` (never `AI · Gemini`), with three grounded highlights per summary.
  Signed in as a fresh disposable fan: Ask empty → supported question returned
  grounded current-score fallback with explicit not-AI notice
  (`data-state="fallback"`, `data-provider="fallback"`, `data-fallback="true"`,
  `data-refused="false"`); unsupported question returned `data-state="refused"`
  with `data-refused="true"` and fixed refusal; empty submission showed inline
  validation with no API call (network log had only the two `200` Ask POSTs).
  Live commentary advanced during the session (e.g. over 16.4 `#13847`).
- **Real Gemini grounded-AI calls:** **not executed** because no
  `GEMINI_API_KEY`/`GOOGLE_API_KEY` was available (host env absent, root `.env`
  no key lines, `backend/.env` absent, container key empty,
  `AI_PROVIDER=gemini`, `GEMINI_MODEL=gemini-2.0-flash`); worker logs showed
  `provider fallback (GroundedProviderError)`. Provider request/validation
  paths are covered by mocked-HTTP tests only; no real AI output is claimed.
  Disposable local fan accounts from verification remain only in the local
  development database (not in Git).

### Phase 5 known limitations (honest notes)

- **Real Gemini grounded-AI verification at Phase 5 time (2026-12-23) was
  unrun:** live commentary, summaries and Ask answers were only observed through
  the labelled deterministic fallback path because no key was configured then.
  **Superseded in part on 24–26 Dec 2026:** a real key was configured and 6 real
  `gemini-3.6-flash` commentary rows persisted (`provider="gemini"`,
  `is_fallback=false`); live chat accepted/rejected verdicts remain blocked by
  daily quota exhaustion on 26 Dec 2026 and real Gemini summaries/Ask answers
  were not observed before exhaustion. Timeout/malformed-output/prompt-injection
  and moderation verdict paths are covered only by mocked-transport tests; see
  the final submission verification section below.
- **Worker latency/backlog:** AI work is async; settlement of new balls was
  observed around 2–3 s locally with no key, and provider latency under a real
  key is not benchmarked. Migration `0004_grounded_ai` backfills pending jobs
  for all pre-existing balls/completed innings; the worker drains that backlog
  at its own pace. Unexpected persistent job errors can exhaust
  `AI_WORKER_MAX_ATTEMPTS` and mark a job `failed` without a result (manual
  investigation needed); missing-key/provider/invalid-output failures settle
  immediately as labelled fallback instead.
- **Live-only AI frames:** `commentary` and `innings_summary` outbox/WS frames
  carry no ball `seq` and are not replayed by `/ws`; reconnect recovery uses the
  public REST history endpoints (frontend resyncs commentary limit 200 and
  summaries limit 20). Commentary history is cursor-paged up to 200 rows per
  request; summaries up to 50 per request, newest first.
- **Ask limitations:** Ask is synchronous (bounded by provider timeout/
  retries), stateless (answers not persisted, no conversation memory),
  supports nine fixed grounded intents, and returns the fixed refusal for
  anything else. Its limiter fails closed (`503`) if Redis is unavailable and
  counts all validated authenticated requests for an existing match, including
  refusals/provider failures.
- **Repository/dev data:** local `krikbuzz` Docker volume contains simulated
  history and disposable verification fan accounts; tests use the separate
  `krikbuzz_test` database and Redis DB 15. Phase 1–4 limitations remain as
  documented in their sections.

### Fan chat moderation incident (2026-12-24)

- **Observed failure:** `POST /api/matches/demo/chat` returned `503` with
  `"Chat moderation is temporarily unavailable. Please try again later."`.
  Backend logs showed `Chat moderation unavailable for match demo
  (ModerationProviderError)`.
- **Root cause 1 — missing credential:** the root `.env` and host environment
  had no `GEMINI_API_KEY`; the running backend container received
  `GEMINI_API_KEY` with length `0` (and `AI_PROVIDER=gemini`). The client
  fails closed before making a network call when the key is empty.
- **Root cause 2 — retired default model:** the configured default
  `gemini-2.0-flash` was shut down by Google on **June 1, 2026** (Google
  Gemini deprecation schedule), so it would fail even after supplying a key.
- **Changes:** default `GEMINI_MODEL` updated to `gemini-3.6-flash` (Google's
  recommended replacement, free tier, structured outputs supported) in
  `config.py`, both Gemini providers, `gemini_client.py`, `docker-compose.yml`,
  `.env.example`, `README.md` and the smoke-script comment. Removed the
  deprecated `temperature` field from Gemini request bodies (ignored on Gemini
  3.6 Flash and newer); strict prompt + structured schema remain. Fail-closed
  moderation behaviour is unchanged.
- **Verification:** `ruff check` clean; `ruff format --check` 95 files already
  formatted; `mypy app` clean; full backend suite **277 passed** (including
  `test_moderation.py`, `test_chat.py`, `test_ai_provider.py`, `test_ai_api.py`
  and `test_ws_delivers_chat_and_leaderboard_and_replays_balls_only`, which
  cover accepted message persistence + atomic `chat` outbox + WebSocket
  broadcast, `422` rejection with no persistence, and provider/missing-key
  `503` fail-closed paths); frontend tests **71 passed**, lint/typecheck clean.
  Rebuilt and recreated only `backend` and `ai-worker`; all seven Compose
  services healthy; `GET /api/health` via Nginx `200 {"status":"ok"}`;
  container now reports `GEMINI_MODEL=gemini-3.6-flash`, key unset/length 0.
  Live authenticated chat POST through Nginx still returned the documented
  fail-closed `503` with the exact detail message; `chat_messages` and
  `outbox_events(event_type=chat)` counts for `demo` were unchanged (`0`
  before/after).
- **Follow-up (24–26 Dec 2026):** the existing `GEMINI_API_KEY` line in the
  untracked root `.env` was restored (value never printed or committed), the
  stack was rebuilt with `GEMINI_MODEL=gemini-3.6-flash`, and real Gemini calls
  then reached Google. Grounded AI persisted **6 real `gemini-3.6-flash`
  commentary rows** on 24 and 26 Dec 2026 before Google returned HTTP `429`
  daily-quota exhaustion (Free Tier 20 requests/day, `QuotaFailure` quotaId
  `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, `quotaValue=20`). Live
  accepted/rejected moderation verdicts therefore could not be re-verified on
  26 Dec 2026; quota-aware handling and its verification are recorded below.

## Final submission verification sprint — 2026-12-26 (working tree, uncommitted)

Full report: [`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md).
Evaluator script and failure backups: [`DEMO_GUIDE.md`](DEMO_GUIDE.md).

### Fixes implemented

- **Quota-aware Gemini error handling** in `backend/app/ai/gemini_client.py`:
  - safely parses error JSON; missing/malformed/non-JSON bodies never crash;
  - detects confirmed daily (RPD) quota exhaustion from structured
    `QuotaFailure` fields (`quotaMetric`, `quotaId`, `description`) using
    `per-day`/`daily` matching, separating it from temporary RPM/TPM 429s;
  - parses `RetryInfo.retryDelay` (for example `"5878s"`), ignores
    negative/zero/non-finite/malformed values;
  - on confirmed daily exhaustion raises `GeminiDailyQuotaExhaustedError`
    immediately with **no retry**, and starts a bounded process-local cooldown
    (`OrderedDict`, max 64 entries, keyed by `(base_url, model, sha256(api_key))`;
    delay from `RetryInfo` capped at 24 h, default 60 s when absent/unparseable);
  - later calls during cooldown skip the upstream call, log only a safe message
    and raise the same error; cooldown is shared by providers using the same
    client configuration in a process (`backend` and `ai-worker` are separate
    processes and reset on restart);
  - temporary 429 (RPM/TPM or unparseable JSON) and transport/timeout/HTTP
    500/502/503/504 failures preserve bounded retries/backoff;
  - fail-closed moderation chain unchanged: `GeminiClientError` →
    `ModerationProviderError` → fixed HTTP `503` detail
    `"Chat moderation is temporarily unavailable. Please try again later."`,
    no chat row/outbox event, no broadcast. Grounded AI catches the same client
    error and settles labelled deterministic fallback.
- **Default model/key config:** `gemini-3.6-flash` default across settings,
  providers, Compose and `.env.example`; deprecated `temperature` omitted;
  root `.env` key restored in place without exposing it; shared
  `x-backend-env` wiring confirmed for backend and ai-worker.
- **Tests added:** parser extraction/all fields/malformed shapes/RetryInfo
  variants, daily RPD no-retry + RetryInfo cooldown + shared cooldown across
  instances, default/malformed RetryInfo cooldown, 24 h cap, RPM/TPM retry,
  temporary 429 exhaustion without cooldown, ordinary 500/503/malformed error
  bodies retry, grounded provider daily-quota fallback/cooldown, and real
  provider mocked integration in chat (fixed `503` twice with one upstream call
  and no chat row/outbox). Autouse test fixture resets cooldowns for isolation.

### Exact verification results

- **Backend tests:** `pytest -q` → **326 passed, 34 warnings in 286.36 s**
  (warnings are third-party `websockets`/`uvicorn` deprecations).
- **Backend static checks:** `ruff check app tests` → all checks passed;
  `ruff format --check app tests` → **90 files already formatted**;
  `mypy app` → success, no issues in **66 source files**.
- **Focused quota/chat runs:** `tests/test_moderation.py tests/test_ai_provider.py`
  → **119 passed in 55.44 s**; `tests/test_chat.py` → **10 passed in 13.34 s**.
- **Frontend:** `npm run typecheck` clean; `npm run lint` clean; `npm test` →
  **71 passed (71) across 11 test files** in 17.56 s (Vitest 5.1.2);
  `npm run build` succeeded (146 modules; Vite 6.4.6 production bundle).
- **Docker:** rebuilt `backend`, `simulator`, `outbox`, `ai-worker` (all share
  `Dockerfile.backend`; frontend unchanged); all **seven** services (`ai-worker`,
  `backend`, `db`, `frontend`, `outbox`, `redis`, `simulator`) healthy.
  `GET /api/health` via Nginx → `200 {"status":"ok"}`;
  `GET /api/health/ready` → `{"status":"ok","checks":{"database":"ok","redis":"ok"}}`.
  Container env confirmed key configured, `GEMINI_MODEL=gemini-3.6-flash`,
  `GEMINI_MAX_RETRIES=2` (no key value printed).
- **Live end-to-end verification through Nginx:** **53/53 checks passed**:
  health/readiness/SPA CSP/SPA fallback/Nginx `/healthz`; signup (fan role
  forced, 409 duplicate), login (401 bad, 200 fan), `/auth/me`, fan 403 admin
  overview, unauth 401, invalid token 401, admin login + live overview, fan
  403/unauth 401 simulate, admin simulate `seq 20554 -> 20555`; match list/detail
  `last_seq`, ball history ascending, scorecard/stats; WS handshake ready,
  live ball frame with score state, live labelled commentary frame, reconnect
  replay without gaps + transition to new live ball (seq 20558), close codes
  `4400` (invalid matchId/since) and `4404` (unknown match); prediction invalid
  bucket 422, submit open over 14, duplicate 409, settlement at over completion
  with `points=3`, `actual_bucket=6-10` matching adjacent rule, public
  leaderboard persisted fan entry and current_user; chat unauth 401,
  whitespace 422, live fail-closed path (below); commentary history 5 rows
  ascending labelled, summaries 3 rows each with 3 highlights, unknown match
  404/limit 0 422; Ask unauth 401/empty 422, supported score intent 200 grounded
  labelled fallback, unsupported fixed refusal, unknown match 404; logout 204
  and revoked token 401 on protected endpoints.
- **Live Redis interruption drill through Nginx:** **9/9 checks passed** —
  readiness 503 while `redis` stopped; authenticated chat and Ask failed closed
  `503` with `"Authentication service is temporarily unavailable."` (token
  revocation check fails closed before handlers); WebSocket attempt closed
  `1011`; after `docker compose start redis`, readiness returned 200
  (database/redis ok), chat reached the limiter and returned the fixed
  moderation-quota `503`, and a fresh WebSocket completed `stream_ready` and
  received live ball seq `20848`; all seven services healthy again afterward,
  chat rows 0, 0 unpublished outbox events.
- **Live Fan Chat (real configured key, quota exhausted):** first authenticated
  POST through Nginx produced **one** upstream Gemini request (HTTP 429), backend
  logged `Gemini moderation daily quota exhausted (HTTP 429); pausing requests
  for 11295s`, and returned `503` with exact fixed detail; second POST logged
  `Gemini moderation provider skipped request during daily quota cooldown`, made
  **no** upstream call, returned the same `503`. `chat_messages` stayed `0`, no
  `chat` outbox events, chat history count `0 -> 0`. `scripts/moderation_smoke.py`
  against the real key exited `1` with `normal_cricket_discussion: provider
  error: Gemini moderation provider daily quota exhausted (HTTP 429).` (one
  call, no retry, no secret output). `ai-worker` likewise skipped upstream
  during its own cooldown and settled labelled fallbacks for continuing balls.
- **Real Gemini grounded-AI evidence:** snapshot at ~04:52 UTC on 2026-12-26:
  `ai_commentary` had **6 `provider='gemini'` rows** (`model=gemini-3.6-flash`,
  `is_fallback=false`, seq 20204, 20207, 20400, 20401, 20405, 20410; created
  24 Dec and 26 Dec 2026) and 20,473 `provider='fallback'` rows; all
  `innings_summaries` rows were labelled fallback with exactly three highlights;
  `ai_jobs` had 0 pending/non-completed jobs; `outbox_events` had 41,734 rows,
  **0 unpublished**, 0 `chat` events. Counts keep growing with the simulator.
- **Live accepted/rejected Gemini verdicts:** **not verified** on 2026-12-26
  because the Free Tier daily quota is exhausted; covered only by
  mocked-transport/integration tests in this sprint. Do not claim live verdict
  verification until retested after quota reset.
- **Security/repository checks (updated 2026-12-27):** tracked-file scan found
  only `.env.example` (no `.env`, `.pem`, `.key` or build artifacts);
  `git grep`/staged-diff scan for `gsk_...`, Google `AIza...`, private key
  blocks and hosting tokens found **no real secrets**; `.env` is ignored by
  `.gitignore` and excluded by `.dockerignore`; `.env` holds the local Groq key
  on `GROQ_API_KEY` with `AI_PROVIDER=groq` and is never committed. Commit
  `70bea88` (66 files) was pushed to `origin/main`; follow-up provider-label
  fixes and docs are in the next commit on `main`.

### Verdict and remaining blockers

- **READY for local/offline evaluator demo and repository handoff:** all Phases
  0–5 features were exercised against real FastAPI/PostgreSQL/Redis/Docker data;
  **329 backend + 103 frontend passed**, ruff/format/mypy clean, frontend
  typecheck/lint/build clean, all seven Docker services healthy, live API,
  WebSocket and predictions/leaderboard/chat/Ask checks pass; Groq provider
  selection from root `.env` and live moderation verdicts verified; worker
  fallback isolation prevents Groq free-tier 429s starving chat/Ask; missing/
  failing providers fail closed or use clearly labelled deterministic fallback.
- **NOT READY for public/production submission yet:**
  1. **Phase 8 production deployment is not implemented** — the app runs only on
     the developer's machine via local Docker Compose over HTTP; HTTPS/WSS,
     managed PostgreSQL/Redis, external secret management and a public URL do
     not exist yet.
  2. **No hosting credentials/config on the build machine** — no Vercel,
     Render, Railway, Fly.io, Netlify, Heroku, AWS, GCP or Azure CLI/tokens;
     existing public `krikbuzz-live.vercel.app` / `krikbuzz-live.onrender.com`
     serve a different older project and must not be presented as this codebase.
  3. **Live Gemini success calls are unverified** (no valid Gemini key locally;
     the local key was Groq-format and moved to `GROQ_API_KEY`). Gemini provider
     selection and all request/quota/fallback paths are covered by tests and
     override-selection verification; live Groq moderation and Ask are verified.
- Suggested next step: deploy current `main` using
  `docs/RAILWAY_DEPLOYMENT.md` (exact Railway services/env/verification; only
  manual Railway authentication/dashboard login is missing) or a single-host
  Docker Compose VM, then verify the public URL unauthenticated
  (health/readiness, signup/login, demo live feed + WebSocket,
  predictions/leaderboard, chat/Ask, worker health).

## Next move — production deployment

Phase 6 scope (not started): PWA install/service worker, Web Push (VAPID),
voice input and remaining competition bonus UX. Phase 7 (hardening/review) and
Phase 8 (production deployment independent of the developer's machine, final
submission) are also not started. Repository changes were committed and pushed
to `origin/main` with developer authorization on 2026-12-27. The immediate
remaining blocker is a hosting account/credentials for production deployment
and verification of the public URL.

**Awaiting explicit developer approval before starting Phase 6–8.**
