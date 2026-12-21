# Krikbuzz Live — Implementation Status

Last updated: **2026-12-21**
Current phase: **Phase 2 complete — awaiting explicit developer approval for Phase 3**
Repository branch: `main` (Phase 1 baseline pushed at `f883598`; Phase 2 is
committed locally after verification and is not pushed until the developer
approves; see `git log`).

This file is the honest source of truth for what is implemented, how it was
verified, and what is still missing. Nothing in later phases is started before
the developer explicitly approves it.

## Phase roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository hygiene, architecture and status docs, environment template, isolated Docker infrastructure (PostgreSQL + Redis), dependency manifests | **Complete** |
| **1** | FastAPI foundation, health, auth (signup/login/me/logout), Argon2id + JWT, PostgreSQL-backed server-side roles, Redis rate limiting, admin bootstrap + overview, React/Vite/Tailwind shell, auth pages, protected admin console, Nginx frontend image, tests and Docker full stack | **Complete** |
| **2** | Cricket engine and T20 match/innings/ball model, deterministic rule correctness, autonomous `demo` simulator with Redis leader lease/fencing, admin-only `POST /api/matches/:id/simulate`, persisted matches + ball history read endpoint | **Complete** |
| **3** | Transactional outbox worker, Redis Pub/Sub fan-out, WebSocket hub with subscribe → buffer → replay → drain → live ordering and client de-duplication, outbox/worker idempotency tests | **Not started — needs approval** |
| **4** | Over predictions (one lock per fan per over), exactly-once over settlement, live leaderboard API + UI, realtime leaderboard refresh | **Not started — needs approval** |
| **5** | Moderated fan chat (fail-closed moderation), Redis sliding-window chat limiter, grounded AI commentary + Ask the Match + innings summaries with deterministic labelled fallbacks, async AI workers | **Not started — needs approval** |
| **6** | PWA install/service worker, Web Push (VAPID), voice input and remaining competition bonus UX | **Not started — needs approval** |
| **7** | Verification hardening: replay-race tests, restart recovery tests, `websocket_load_test.py` / scaling checks, accessibility and security review, performance measurements (only real measured results recorded) | **Not started — needs approval** |
| **8** | Production deployment independent of the developer's machine, HTTPS/WSS, managed/persistent PostgreSQL + Redis, external AI secret management, final submission docs | **Not started — needs approval** |

> **Gate:** Phase 3 work does not begin until the developer explicitly approves
> it after reviewing this Phase 2 report.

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
  service; `ai-worker` remains a profile placeholder for Phase 5.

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
  `ball`, `innings_completed`, `cycle_completed`). They are persisted, not yet
  published (`published_at` remains NULL until Phase 3).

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

### Unverified / known limitations (honest notes)

- **Phase 3 not started:** no outbox publisher worker, no Redis Pub/Sub
  fan-out and no `/ws` WebSocket endpoint. Outbox rows are persisted but remain
  unpublished (`published_at` IS NULL); realtime live UI is not yet available
  and clients must poll REST.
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

## Next move — Phase 3 approval required

Planned Phase 3 scope (not started): outbox publisher worker that drains
unpublished `outbox_events` in order without duplicates (marking `published_at`
only after Redis publish), Redis Pub/Sub per-match fan-out, `/ws` WebSocket hub
implementing authenticate/subscribe → buffer → PostgreSQL replay after `since` →
drain buffer → skip `seq <= last` ordering, client de-duplication by `seq`,
heartbeat/lastSeq handling, and integration tests for outbox idempotency,
replay-vs-live races, reconnect recovery and duplicate tolerance. No WebSocket,
outbox publisher or realtime UI code exists yet.

**Awaiting explicit developer approval before writing any Phase 3 code.**
