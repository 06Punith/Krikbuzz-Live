# Krikbuzz Live — Architecture

> Status: **Phases 0–3.1 complete** (Phase 4 and later await explicit developer
> approval). Accounts, cricket scoring engine, PostgreSQL model, read APIs,
> autonomous `demo` simulator, transactional outbox publisher, Redis Pub/Sub
> fan-out, `/ws` WebSocket feed and the React live match centre with replay-safe
> reconnect/gap recovery are implemented and verified. Sections marked
> _(planned)_ describe design for later phases and are not claimed as built.
> See `IMPLEMENTATION_STATUS.md` for evidence and phase gates,
> [`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md) for measured
> load/latency results, and
> [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md) for the implemented
> schema.

## 1. Principles

1. **PostgreSQL is the source of truth.** Scores, ball history, predictions, chat,
   AI results, and outbox events live in PostgreSQL. Redis is a distribution and
   coordination layer, never durable storage.
2. **Persist before publish.** A delivery, its score projection updates, its outbox
   event, and follow-up jobs commit in one transaction. No fan sees data that could
   disappear after a crash.
3. **Replay over trust.** Realtime clients can always recover with
   `GET /api/matches/:id/balls?since=N`; WebSocket is an optimization, not the record.
   Scorecards are likewise rebuilt by replaying persisted deliveries.
4. **Server-side authority.** Roles, prediction locks, chat moderation, and admin
   actions are enforced in the API from database state. The SPA is untrusted.
5. **AI is asynchronous and optional.** The live feed never waits for an LLM.
   Grounded retrieval produces facts; the model only phrases them.
6. **Boring, auditable concurrency.** Database constraints, row locks, unique
   operations, leases, and idempotent workers instead of clever in-memory state.

## 2. System overview

```mermaid
flowchart LR
  subgraph Browser
    SPA[React SPA<br/>TanStack Query + Zustand]
    SW[Service Worker / PWA]
    PUSH[Web Push]
  end

  subgraph Edge
    NGINX[Nginx<br/>static + reverse proxy]
  end

  subgraph API["FastAPI instances (N ≥ 2)"]
    REST[REST API]
    WS[WebSocket hub]
    AUTH[JWT + Argon2]
  end

  subgraph Workers
    SIM[Simulator worker<br/>leader lease + fencing]
    OUT[Outbox publisher]
    AI[AI worker<br/>commentary / summaries]
  end

  PG[(PostgreSQL<br/>durable source of truth)]
  RD[(Redis<br/>Pub/Sub, leases, rate limits)]
  GEM[Gemini API<br/>configurable provider]

  SPA -->|HTTPS /api| NGINX --> REST
  SPA -->|WSS /ws| NGINX --> WS
  SPA -. optional .-> SW
  REST --> PG
  REST --> RD
  WS --> RD
  SIM --> PG
  SIM --> RD
  OUT --> PG
  OUT --> RD
  AI --> PG
  AI --> GEM
  RD --> WS
  PUSH --> SPA
```

Implemented today: REST API, auth, PostgreSQL cricket scoring model, autonomous
simulator worker, transactional outbox publisher worker, Redis Pub/Sub
per-match fan-out, `/ws` WebSocket hub (PostgreSQL replay + live), React SPA and
Nginx edge. The AI worker and grounded AI endpoints are Phase 5 targets; their
boxes remain on the target diagram.

### Request/data paths

- **Write path (implemented):** simulator worker → PostgreSQL transaction (ball
  + projections + outbox rows + next innings/cycle) → commit. Outbox publisher →
  PostgreSQL unpublished rows (per-match ordered/locked) → Redis Pub/Sub
  channel → every API process hub → local WebSocket clients.
- **Read path (implemented):** SPA → REST for match list/detail, full persisted
  ball history and replayed scorecards/stats; clients reconnect to `/ws` for
  live deltas and replay persisted balls after `since`.
- **Reconnect path (implemented):** `/ws` subscribe + confirm → buffer live
  events → replay persisted ball outbox payloads with `seq > since` → drain
  buffer skipping `seq <= lastSeq` → live. Client de-duplicates by `seq` too.
- **AI path (planned, Phase 5):** persisted job → separate worker → provider call
  with retries → persisted result → realtime event. Failures produce deterministic
  factual fallbacks explicitly marked as such.

## 3. Repository layout

```
backend/
  app/
    api/routes/       HTTP endpoints (health, auth, matches, admin)
    core/             config, security, rate limiting, logging
    db/               engine/session, Redis client
    models/           SQLAlchemy models: user, match, scoring (implemented)
    schemas/          Pydantic v2 request/response contracts
    services/         auth, cricket_engine, scoring_service, match_queries
    simulator/        demo data, outcome generator, leader lease, runner
    workers/          simulator_worker and outbox_worker entrypoints
    realtime/         channels, outbox_publisher, Redis hub, /ws handler
    ai/               provider interface, prompts, guards (planned Phase 5)
    middleware/       request id, security headers
    utils/
  migrations/         Alembic revisions (0001_users, 0002_cricket committed)
  tests/              integration-first Pytest suite + independent reference replay
frontend/
  src/{app,components,pages,layouts,hooks,services,store,types,utils,styles}
scripts/              seed_admin.py, websocket_load_test.py
docs/                 DATABASE_SCHEMA.md and later protocol/report notes
```

## 4. Current implementation (through Phase 3.1)

### Phase 1 — foundation and accounts

- FastAPI app factory with liveness (`GET /api/health` → exactly
  `{"status":"ok"}`) and readiness (`GET /api/health/ready`) endpoints, request-ID
  and security-headers middleware.
- Async SQLAlchemy 2 engine/session; Alembic migration `0001_users` for `users`.
- Argon2id password hashing (`pwdlib`), PyJWT HS256 access tokens with `sub`,
  `role`, `type`, `jti`, `iat`, `exp`, `iss`, `aud`.
- Signup/login/logout/me; logout revokes the token's `jti` in Redis until expiry
  (fail-closed with `503` if revocation cannot be stored). Passwords must be
  8–128 characters with at least one letter and one number; common passwords
  are rejected.
- Roles (`fan`, `admin`) stored in PostgreSQL; every authenticated request reloads
  the user, so authorization never trusts token claims or the frontend. New
  signups ignore any submitted `role` and always become `fan`.
- Redis Lua sliding-window rate limiting on signup/login (429 + numeric
  `Retry-After`); the auth limiter is fail-open when Redis is unreachable.
- Admin bootstrap `scripts/seed_admin.py` (environment-driven, atomic upsert,
  rotates admin password, minimum 12-char admin password) and admin-only
  `GET /api/admin/overview` with live role counts.
- React/Vite/TypeScript/Tailwind shell with dark broadcast design, landing page
  bound to `/api/matches` (loading, error, empty state and real match-card
  rendering including team scores from the API), login/signup forms, session
  persistence via Zustand, TanStack Query and typed API services, API-revalidated
  admin route guard and protected admin overview page.
- Nginx production frontend image: SPA fallback, `/api` and `/ws` proxy to the
  backend service, `/healthz`, gzip, CSP and security headers, immutable hashed
  assets.

### Phase 2 — cricket engine, scoring APIs and autonomous simulator

- **Schema (`0002_cricket`):** `matches`, `match_cycles`, `teams`, `players`,
  `innings`, `balls` and `outbox_events`. Full column, constraint and index
  reference is in [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md).
- **Pure scoring engine** (`app/services/cricket_engine.py`): no DB/network
  access; validates deliveries, applies T20 rules to the innings projection,
  rotates strike, handles over-end swap and new-batter placement (including
  run-outs at either end and on extras), completes innings at 10 wickets / 120
  legal balls / target reached, formats overs from legal balls, calculates run
  rate, and independently replays persisted balls into full scorecards
  (batting, bowling with maidens/economy, extras, fall of wickets, current over,
  current striker/non-striker/bowler and `needs_new_bowler`).
- **Transactional persistence** (`app/services/scoring_service.py`):
  - `ensure_demo_match` uses a transaction-scoped advisory lock and row locks to
    initialize match `demo`, two teams, 22 players, cycle 1, innings 1 and
    lifecycle outbox events idempotently.
  - `record_delivery` / `generate_delivery` lock the match row, then the live
    cycle/innings, validate the delivery, insert the ball with its global
    `seq`, update the innings projection, insert outbox rows and — when an
    innings/cycle ends — create the next innings/cycle and its lifecycle rows in
    one transaction. The caller owns commit/rollback.
  - Bowler rules enforced in persistence: a new bowler is chosen only for
    delivery 1 of an over, must be a bowling option, cannot bowl the previous
    over, and is capped at 4 overs (24 legal balls). Mid-over deliveries retain
    the current bowler, including after an illegal delivery at over start.
  - Fencing: `claim_fencing_token` requires a strictly newer token than the
    match row; generated/recorded simulator writes pass their token and are
    rejected with `StaleSimulatorLeaseError` if it does not equal the DB row.
- **Autonomous simulator** (`app/simulator/`, `app/workers/simulator_worker.py`):
  - Separate worker process started by its own Compose service (`simulator`),
    using the backend image with a worker entrypoint; it does not depend on any
    browser connections.
  - Redis leader lease (`krikbuzz:simulator:leader`) via atomic Lua scripts for
    acquire, renew and owner-checked release; fencing counter
    `krikbuzz:simulator:fence`; heartbeat `krikbuzz:simulator:heartbeat`.
  - Only a lease holder claims the next fencing token in PostgreSQL and writes.
    Failed acquire attempts do not consume fencing tokens. On stale token or
    loss of lease, the worker stops writing, releases, and resynchronizes
    Redis's fence floor with PostgreSQL's committed token so a Redis data loss
    cannot reuse an old token.
  - Default interval 2.5 seconds (settings enforce `0 < interval <= 3.0` and
    lease TTL `> 2.0`), measured persisted gaps around 2.55 seconds in Docker.
    On startup it resumes entirely from persisted PostgreSQL state (striker,
    non-striker, bowler, over/delivery, batting order, innings/cycle), so a
    restart continues the global `seq` without duplicates. On graceful stop it
    releases the lease; logs never print credentials or connection URLs.
  - State-aware probabilistic outcome generator (`DemoOutcomeGenerator`) chooses
    runs, boundaries, wides, no-balls, byes, leg-byes, wickets and eligible
    bowlers from locked live `DeliveryContext`; separate from scoring/persistence.
- **Read APIs** (`app/api/routes/matches.py`, `app/services/match_queries.py`):
  `GET /api/matches`, `GET /api/matches/{id}` (backward-compatible extra),
  `GET /api/matches/{id}/balls?since=N` (all persisted balls after `since` in
  ascending `seq`, no page limit), `GET /api/matches/{id}/scorecard?cycle=N`
  (replayed from persisted balls), `GET /api/matches/{id}/stats?cycle=N`, and
  admin-only `POST /api/matches/{id}/simulate` (1–20 sequential deliveries
  through the same validated persistence service; fan tokens get `403`,
  unauthenticated `401`). `GET /api/health` remains exactly `{"status":"ok"}`.
- **Compose:** `simulator` is active by default (not under a profile), depends
  on healthy db/redis/backend, and has a heartbeat health check. `backend` and
  `simulator` share `x-backend-env` including `SIMULATOR_*` settings.
  `ai-worker` remains a profiled placeholder for Phase 5.

### Phase 3 — transactional outbox, Redis fan-out and WebSocket live feed

- **Schema unchanged:** migration `0002_cricket` remains the latest; outbox
  `payload` JSONB already stores the exact wire event. Phase 3 starts writing
  `published_at`.
- **Outbox publisher worker** (`app/realtime/outbox_publisher.py`,
  `app/workers/outbox_worker.py`):
  - selects up to 16 candidate matches with unpublished rows ordered by oldest
    unpublished id, takes a transaction-scoped PostgreSQL advisory lock
    `pg_try_advisory_xact_lock(hashtextextended('outbox:{match_id}', 0))` per
    match, locks up to `OUTBOX_BATCH_SIZE` rows `ORDER BY id FOR UPDATE`,
    publishes each JSON payload sequentially to
    `krikbuzz:match:{match_id}:events`, marks every row in the batch with
    `published_at` and commits;
  - because the advisory lock and row marks share one transaction, concurrent
    publishers cannot reorder a match; skipping a locked match never lets a later
    row of the same match overtake earlier rows. A Redis failure rolls back all
    marks in the batch and retries, so publication is at-least-once with
    per-match order preserved;
  - `run()` polls every `OUTBOX_POLL_INTERVAL_SECONDS` (default 0.1s), retries
    failures after `OUTBOX_RETRY_SECONDS` (default 1s), writes heartbeat
    `krikbuzz:outbox:heartbeat` (10s TTL), and stops cleanly on
    SIGINT/SIGTERM.
- **Realtime hub** (`app/realtime/hub.py`): one confirmed Redis Pub/Sub
  subscription per match per API process, shared by local WebSocket clients.
  Each connection has a bounded queue (`WEBSOCKET_BUFFER_LIMIT`, default 1000).
  Overflow marks the connection and it closes with `1013`; Redis errors close
  affected connections with `1011`. Payloads are JSON-validated (object with
  non-empty `type`; `ball` requires positive integer `seq`); malformed messages
  are dropped.
- **WebSocket endpoint** (`app/realtime/websocket.py`, `/ws` outside `/api`):
  - `WS /ws?matchId=<id>&since=<seq>`; validates `matchId` (`[A-Za-z0-9_-]{1,64}`)
    and `since` (`0..2^63-1`, default 0), invalid closes `4400`;
  - optional auth via `Authorization: Bearer` or `token`/`access_token` query;
    a supplied token must be unrevoked, valid JWT and active DB user or closes
    `4401`; auth infrastructure failure closes `1011`; no token is allowed for
    the public live feed;
  - fixed order: subscribe + confirm match channel → replay persisted ball
    outbox payloads (`seq > since`, ascending) → drain buffered live events
    skipping `seq <= lastSeq` → live. Unknown match closes `4404`. Lifecycle
    events are forwarded live only (no `seq`, not replayed).
- **Compose:** default `outbox` service uses the backend image with
  `entrypoint: ["python", "-m", "app.workers.outbox_worker"]`, shares
  `x-backend-env`, depends on healthy db/redis/backend and is health-checked via
  the Redis outbox heartbeat. Nginx already proxies `/ws` with upgrade headers.
  Pub/Sub channel names use `REALTIME_CHANNEL_PREFIX` (default `krikbuzz:match`)
  so environments sharing a Redis server can isolate channels (tests use
  `krikbuzz-test:match`).

### Phase 3.1 — frontend live match centre and realtime hardening

- **Backend additions (backward compatible):**
  - ball outbox payloads include `innings_state` (`striker_id`,
    `non_striker_id`, `bowler_id`, `run_rate`) from the authoritative
    post-delivery projection;
  - `GET /api/matches/{id}` includes `last_seq` (max persisted ball seq for the
    match across cycles) for bounded initial sync;
  - `/ws` accepts opt-in `ready=1` and, after the confirmed subscription and
    PostgreSQL replay, sends
    `{"type":"stream_ready","match_id":…,"since":…,"last_seq":…}` before
    draining buffered live events. Absent/`0` keeps the Phase 3 wire format;
    other values close `4400`.
- **Frontend data flow** (`frontend/src`):
  - `services/liveEvents.ts` validates every frame (shape, types, match scope)
    and builds the same-origin `ws(s)` URL with `ready=1`.
  - `services/liveReplay.ts` (`MatchReplayController`) owns the applied
    sequence. Duplicates (`seq <= last`) are dropped; a gap or a
    `stream_ready` head beyond the applied sequence buffers live frames and runs
    exactly one REST recovery (`/balls?since=lastApplied`), applying persisted
    balls ascending, then draining the buffer without duplicates and repeating
    if another gap appears. Failures retry with backoff, are reported, and are
    aborted on dispose.
  - `hooks/useMatchWebSocket.ts` reconnects with exponential backoff
    (500 ms base, 10 s cap) plus 50–100 % jitter, stops on
    `4400/4401/4404`, exposes `connecting/syncing/live/reconnecting/unavailable`
    and cleans up socket + timers on unmount. `live` is only claimed after
    `stream_ready`.
  - `hooks/useLiveMatch.ts` performs the initial sync (detail → bounded
    latest-delivery window → scorecard), chooses the WS cursor (window head,
    lowered to the scorecard's innings sequence when older), merges events by
    `seq`, applies authoritative score/innings state, and refreshes the
    scorecard on lifecycle/innings/cycle/recovery with a monotonic
    latest-applied guard against stale responses.
  - Components: `LiveConnectionIndicator`, `LiveScoreboard`, `BallByBallFeed`,
    `RecentDeliveries`; page `MatchCentrePage` at `/matches/:matchId`.
  - Memory is bounded: 60 deliveries fetched initially, at most 200 kept for
    the feed/DOM; full history stays on the server behind the replay endpoint.
- **Measured verification:** 50 concurrent clients against the Docker stack for
  75 s: 0 missing, 0 duplicate, 0 out-of-order deliveries, 0 disconnects;
  persistence-to-client p50 0.113 s / p95 0.166 s / max 0.196 s. Two API
  instances split 25/25 clients with the same zero-loss result (p95 0.145 s).
  Redis stop/restart interrupted sockets with `1011`, persisted deliveries
  during the outage were replayed in order after reconnect with 0 missing and
  0 duplicates. Full numbers: [`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md).

### Not yet implemented

Predictions and leaderboard, moderated chat, grounded AI commentary/Ask-the-Match/
summaries and AI worker, PWA/service worker/Web Push/voice. See
`IMPLEMENTATION_STATUS.md`.

## 5. Data model

### Implemented (Phase 2)

| Table | Purpose |
|---|---|
| `users` | Accounts and server-side roles (Phase 1). |
| `matches` | Match container; `id = 'demo'` across all cycles; `fencing_token`. |
| `match_cycles` | One T20 match episode; monotonic `cycle_number`; older cycles preserved; one live cycle per match via partial unique index. |
| `teams` / `players` | Two teams, 11 players each; batting and bowling orders; bowling option order. |
| `innings` | Live score projection + current striker/non-striker/bowler state; one live innings per cycle via partial unique index. |
| `balls` | Raw persisted deliveries; global identity `seq`; over/delivery positions and complete run/extra/wicket fields. |
| `outbox_events` | Transactional outbox rows for match/cycle/innings lifecycle and each ball; uniquely tied to a ball via nullable unique `ball_id`; **Phase 3 publisher publishes to Redis and sets `published_at`** (at-least-once, per-match order). |

Key implemented constraints (full list in
[`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md)):

- `balls.seq` is a PostgreSQL identity (monotonic, never reset, global across
  matches), unique `(match_id, seq)`, with unique delivery positions
  `(innings_id, over_number, delivery_in_over)` and unique legal-ball position
  `(innings_id, over_number, legal_ball_in_over)` where `is_legal`.
- Check constraints enforce legal run values, extras consistency, legality vs
  extra type, wide/no-ball illegality, wicket-field consistency, innings/cycle
  state vs completion timestamp, and projection ranges.
- `match_cycles`: unique `(match_id, cycle_number)` + partial unique one live
  cycle per match. `innings`: unique `(cycle_id, innings_number)` + partial
  unique one live innings per cycle.
- Score projections on `innings` exist for cheap reads but `/scorecard` and
  `/stats` replay raw balls; integration tests independently recompute every
  displayed figure and assert exact agreement.

### Planned tables (later phases)

`predictions`, `prediction_scores`, `chat_messages`, `ai_jobs`, `ai_commentary`,
`innings_summaries`, `push_subscriptions`.

Key constraints planned:

- One prediction per `(user_id, match_id, cycle, innings, over_number)`.
- One scoring row per prediction (`prediction_id` unique), exactly-once over
  settlement.
- One commentary row per ball (`ball_id` unique); one innings summary per innings.
- All timestamps `timestamptz` in UTC.

## 6. Sequence strategy

- `balls.seq` is a PostgreSQL identity sequence (`BIGINT`), never from Redis and
  never reset between match cycles; `demo` keeps its id while `cycle_number`
  increments.
- A delivery is inserted with its `seq` in the same transaction as its
  projection updates and outbox rows. The global sequence means older cycles and
  even other matches share one monotonic cursor space; queries filter by
  `match_id`.
- Because PostgreSQL sequences are non-transactional, a bug/constraint failure
  that rolls back after allocation can leave a gap. Clients and consumers treat
  `since` as a cursor (`seq > since`) and must not derive counts from
  `last_seq - since` or assume gaplessness.
- Outbox rows carry the ball `seq` on `ball` events (and `innings_completed`
  rows reference the completing ball's `seq`); lifecycle events written before
  any delivery (`match_started`, `cycle_started`, `innings_started`) and
  `cycle_completed` have `seq = NULL`. The outbox publisher orders rows strictly
  per match by PostgreSQL `outbox_events.id` (insertion order), which equals
  delivery order for ball events, while an advisory lock prevents concurrent
  publishers from interleaving a match.
- Clients track `lastSeq` and ignore any event with `seq <= lastSeq` (server
  does the same for buffered live events); a detected gap triggers REST replay,
  because WebSocket is not trusted to be complete.

## 7. Transactional outbox and realtime delivery (implemented, Phase 3)

```mermaid
sequenceDiagram
  participant S as Simulator (leader)
  participant DB as PostgreSQL
  participant P as Outbox publisher
  participant R as Redis Pub/Sub
  participant A as API instance A
  participant B as API instance B
  participant C as Fan WebSocket

  S->>DB: BEGIN; lock match/cycle/innings; insert ball(seq); update projection; insert outbox rows; next innings/cycle; COMMIT
  P->>DB: BEGIN; pick match candidate; pg_try_advisory_xact_lock(outbox:{match_id}); SELECT unpublished ORDER BY id FOR UPDATE
  P->>R: PUBLISH krikbuzz:match:{id}:events payload (in id order)
  P->>DB: set published_at; COMMIT
  R-->>A: event
  R-->>B: event
  A-->>C: {"type":"ball","seq":N,...}
```

- **Writing:** every write stores its outbox rows atomically with the state
  change (`match_started`, `cycle_started`, `innings_started`, `ball`,
  `innings_completed`, `cycle_completed`). A failure while writing cannot leave
  partial state because all rows share the transaction.
- **Publishing:** `OutboxPublisher` drains unpublished rows per match under a
  transaction-scoped advisory lock, selects up to `OUTBOX_BATCH_SIZE` rows
  `ORDER BY id FOR UPDATE`, publishes them sequentially to Redis Pub/Sub, marks
  `published_at`, and commits. Any Redis error rolls back the whole batch so the
  next attempt republishes it. This is **at-least-once** (duplicates can occur
  after a crash between Redis publish and commit); per-match ordering is
  preserved; different matches do not block each other. `SKIP LOCKED` is not
  used because skipping a locked row could publish a later row of the same match
  out of order.
- **Fan-out:** each API process holds at most one confirmed Redis subscription
  per match and fans events into bounded per-connection buffers; publish
  failures close affected sockets with `1011` so clients reconnect, read buffer
  overflow closes with `1013` with a hint to reconnect with `since`. Redis
  Pub/Sub is fire-and-forget; PostgreSQL replay repairs missed events.
- **Reconnect replay:** `/ws?matchId=<id>&since=<lastSeq>` subscribes and
  confirms the live channel first, buffers live events, replays persisted ball
  outbox payloads with `seq > since` in ascending order from PostgreSQL, then
  drains the buffer skipping `seq <= lastSeq`. Lifecycle events are live-only
  and not replayed because they carry no `seq`. Clients also de-duplicate balls
  by `seq`.

### WebSocket contract (implemented)

- Path `WS /ws?matchId=<id>&since=<seq>` (outside `/api`, proxied by Nginx);
  `since` optional default `0`; `matchId` safe alphabet `[A-Za-z0-9_-]{1,64}`.
- Optional `ready=1` opts into a `stream_ready` marker emitted after replay;
  omitted/`0` preserves the original wire format and other values close
  `4400`. The marker lets clients distinguish "replay finished" from "replay
  still streaming" without changing ball payloads.
- Optional `Authorization: Bearer <token>` or `token`/`access_token` query; when
  present the token is verified (JWT, Redis revocation, active DB user) or the
  socket closes `4401`; auth infrastructure errors close `1011`. Public live
  feed needs no token.
- Close codes: `4400` invalid params, `4401` unauthenticated invalid token,
  `4404` match not found, `1013` live buffer overflow (retry with `since`),
  `1011` subscription/replay/auth infrastructure failure.
- Every ball delivery is the stored outbox payload
  `{"type":"ball","seq":N,...}` (including authoritative `score` and, for newer
  rows, `innings_state`); lifecycle payloads are the stored JSON objects with
  `type`/`match_id` etc.
- Verified with a real Uvicorn server and `websockets` client: replay order,
  live delivery through Nginx, replay/live race with 80 historical + 20
  concurrent deliveries (contiguous 1..100), duplicate/malformed suppression,
  overflow close, shared multi-client subscription and two-hub fan-out.

## 8. Simulator (implemented, Phase 2)

- T20 match id exactly `demo`; two teams with 11-player realistic fictional
  rosters (Mumbai Mavericks, Chennai Chargers); six bowling options per team.
- Dedicated worker process (`python -m app.workers.simulator_worker`) run by the
  `simulator` Compose service with the backend image. It runs independently of
  API requests and browser connections.
- Produces and persists one delivery per `SIMULATOR_INTERVAL_SECONDS` (default
  **2.5s**; enforced `<= 3.0`). Observed Docker timestamps persisted every
  ~2.55s; the gap only exceeded 3s during a deliberate container stop/restart
  test, after which the loop resumed immediately at the next `seq`.
- **Leader election and fencing:**
  - `LeaderLease` (`app/simulator/lease.py`) uses atomic Redis Lua scripts:
    acquire only when the lease key is absent (allocating the fence token with
    `INCR` after the free check, so failed contenders never consume tokens),
    renew only while the stored owner value matches, release only if still
    owner.
  - Redis keys: lease `krikbuzz:simulator:leader` value `<token>:<owner>`,
    fence counter `krikbuzz:simulator:fence`, heartbeat
    `krikbuzz:simulator:heartbeat` value `<token>:<deliveries>`.
  - After acquiring a lease token, the worker claims it in PostgreSQL
    (`matches.fencing_token`, strictly newer; equal/older rejected). Every
    simulator delivery passes the token; `record_delivery` checks equality under
    the match row lock, so a paused old leader's write fails after a new leader
    claims a newer token.
  - If the Redis fence counter is lost/lags behind PostgreSQL (e.g. Redis
    restart), the worker releases, calls `ensure_fence_at_least(db_token)` and
    retries; the next acquired token is above the DB floor. Lease loss on renew
    stops writes and re-enters contention.
  - Lease TTL default 10s renewed before each delivery; failure of Redis
    acquisition/renewal fails closed for writes.
- **Recovery:** on startup the worker idempotently ensures the demo match/rosters
  and live innings from PostgreSQL, then resumes from locked persisted state
  (score, legal balls, striker/non-striker, current bowler, next batting order,
  over/delivery, innings/cycle). Delivery outcomes are chosen from that state,
  never from in-memory ball history.
- **Cycle rollover:** when the chasing innings ends, the completing ball stays
  in the old cycle; that transaction marks the innings/cycle completed, writes
  `innings_completed`/`cycle_completed` outbox rows, and creates the next live
  cycle + innings 1. The next delivery gets the next global `seq`.
- **Shutdown:** on SIGTERM/SIGINT the worker finishes any in-flight transaction,
  logs its persisted count, releases the Redis lease if still owned and exits.
- **Admin simulate:** `POST /api/matches/demo/simulate` is an explicit,
  authenticated admin action that persists 1–20 sequential deliveries through
  the same scoring service and row locks. It does not participate in the
  simulator leader lease (it is not an autonomous simulator instance).

## 9. Cricket engine (implemented, Phase 2)

Pure module `backend/app/services/cricket_engine.py`; persistence and
simulation are separate modules.

- **Deliveries:** batter runs `0,1,2,3,4,6`; extras `wide`, `no_ball`, `bye`,
  `leg_bye`. Wides and no-balls are illegal and do not increment legal balls;
  byes and leg-byes are legal. No-ball can combine the 1-run penalty with batter
  runs; a wide cannot carry batter runs.
- **Runs:** `total_runs = batter_runs + extra_runs`; team total sums deliveries;
  extras split into wides/no-balls/byes/leg-byes. Wides and no-balls are charged
  to the bowler; byes and leg-byes are not.
- **Overs and run rate:** `format_overs(legal_balls)` uses legal-ball notation
  (`0.0`, `0.1`, `1.0`, `1.1`); `run_rate = runs / (legal_balls / 6)`.
- **Strike/over state:** odd running runs rotate strike; the wide/no-ball
  penalty run is excluded from running parity; over end (6th legal ball) swaps
  ends; illegal deliveries do not end the over; a new batter replaces the
  dismissed end. Run-outs accept `dismissed_end` striker/non-striker, including
  on wides/no-balls, and apply completed-run crossing before placing the
  incoming batter; over-end swap is applied after wicket replacement.
- **Dismissals:** `bowled`, `caught`, `lbw`, `run_out`, `stumped`, `hit_wicket`.
  Bowler credit applies to all except `run_out`. Run-outs are handled on both
  ends and on extras; other wicket types are restricted to legal deliveries
  (stumped-off-a-wide and other non-legal combinations are not modelled).
- **Innings/cycle completion:** 10 wickets, 120 legal balls, or target reached
  for the chase. First innings produces a `Runs/Wickets (x.y overs)` summary and
  sets the target `runs + 1`; the second innings produces a win margin
  (runs/wickets), tie, or chase summary. A new cycle starts immediately.
- **Scorecard replay:** `replay_innings` reads raw balls and rosters only and
  builds batting lines (did-bat, runs, balls faced excluding wides, fours,
  sixes, strike rate, dismissal/bowler), bowling lines (overs, legal balls,
  maidens, runs conceded, wickets, wides, no-balls, economy), extras, fall of
  wickets, current-over deliveries, current striker/non-striker/bowler and
  `needs_new_bowler`. Byes/leg-byes do not spoil a maiden; wides/no-balls do.
- **Persistence integration:** match row lock → cycle/innings row locks;
  unique delivery/legal-position constraints and sequence backstop duplicates;
  `DeliveryContext` handed to the simulator chooser while locks are held so
  outcomes and bowler choices reflect the exact state being updated. Bowler
  eligibility: six bowling options per side, no consecutive overs, maximum 4
  overs per innings.
- **Documented modelling limits:** no free hits, overthrows beyond explicit
  extra runs, substitutions, retired hurt, obstruction/timed-out, DLS or Super
  Over; non-run-out dismissals only on legal balls; extras/parity follow the
  simplified convention above. These limits are covered in tests and noted in
  `IMPLEMENTATION_STATUS.md`.

## 10. Predictions _(planned, Phase 4)_

- Fan predicts the runs bucket (`0-5`, `6-10`, `11+`) for the **next** over only.
- Server computes the upcoming over from persisted state; submissions for the
  current or past over are rejected. Unique constraint enforces one per
  user/match/cycle/innings/over.
- Over completion enqueues scoring in the same transaction; a unique
  `prediction_scores.prediction_id` makes it exactly-once. Points: exact 10,
  adjacent 3, otherwise 0.
- Leaderboard aggregates scores with rank, points, predictions, correct count and
  accuracy; a realtime event refreshes it.

## 11. Chat and moderation _(planned, Phase 5)_

- Authenticated POST; text length validated; persisted before broadcast.
- Redis sliding-window limiter: 5 messages per user per rolling 10 seconds; 6th is
  HTTP 429. Atomic Lua script, shared across instances.
- AI moderation runs before save/broadcast. Rejections are HTTP 422. Provider or
  infrastructure failure returns 503 (fail closed), never silent acceptance.
- Message history and realtime broadcast come from PostgreSQL + Redis.

## 12. AI design _(planned, Phase 5)_

Provider interface with a Gemini adapter and deterministic test provider. All calls
are asynchronous via a persistent `ai_jobs` queue.

- **Commentary:** one job per ball, built only from the persisted delivery and
  scorecard facts. Idempotent by ball id. Retries with backoff. On failure, store a
  deterministic factual sentence with `is_fallback=true` and `provider=fallback`.
- **Ask the Match:** intent detection + controlled retrieval functions (top scorer,
  player score, wickets, current score, overs, run rate, last over, boundaries,
  batting/bowling figures). The LLM receives only retrieved facts and may not emit
  numbers/names that fail validation against them. Unsupported questions return the
  fixed refusal string. Provider failure uses deterministic templated answers.
- **Innings summary:** exactly three grounded highlights, persisted, retried, and
  broadcast at innings end.
- **Prompt injection:** user chat/question text is delimited and treated as data;
  system prompts forbid tool/SQL use; outputs are validated. No LLM-generated SQL.

## 13. Security model

- Argon2id hashing; passwords never logged or returned.
- JWT HS256 with strong secret, issuer/audience validation, expiry, and `jti`
  revocation in Redis on logout. Production startup rejects placeholder secrets.
- Authorization reads the user and role from PostgreSQL per request; inactive users
  are rejected. Admin routes use a dedicated dependency; simulation is admin-only
  (fans receive `403`, unauthenticated callers `401`; tested).
- Signup always creates `fan`; a submitted `role` is ignored (tested).
- Pydantic validation on every input; SQLAlchemy parameterized queries only.
- CORS allow-list, security headers, request IDs, bounded body sizes, rate limits.
- Simulator leadership is lease- and fence-protected; stale tokens are rejected
  by PostgreSQL under the match row lock, and Redis outage fails closed for
  acquisition/renewal.
- Login uses a dummy Argon2 verification for unknown emails to reduce timing leaks.
- Frontend renders text through React escaping; no `dangerouslySetInnerHTML`.
- Secrets only via environment; `.env*` ignored; admin bootstrap reads env and
  prints no credentials. Simulator logs contain sequence/score/error context, not
  environment URLs or credentials (verified in container logs).
- The frontend route guard revalidates `/api/auth/me` and redirects non-admins,
  but this is UX only; every admin API endpoint enforces the database role.
- Phase 1 auth rate limiting fails open if Redis is unavailable (availability
  choice for login/signup). Chat rate limiting and moderation (Phase 5) must fail
  closed as specified.
- WebSocket `/ws`: `matchId` restricted to a safe alphabet because it is part of
  the Redis channel; `since` bounded to bigint; optional tokens are validated
  with the same JWT/revocation/DB-active-user checks as REST (fail closed `1011`
  when auth infrastructure fails); Redis payloads are JSON-validated before
  fan-out; per-connection queues are bounded; malformed/unauthenticated
  connections are closed with explicit codes. Public live feed exposes only
  persisted public match event payloads.

Known trade-off: the SPA stores the access token in `localStorage` to satisfy the
token-in-JSON API contract. This is XSS-exposed; mitigations are a strict CSP,
React escaping, short token lifetime, and logout revocation. A production hardening
step would use an HttpOnly cookie/BFF while keeping the contract response.

## 14. Deployment _(local stack through Phase 3; production is Phase 8)_

- Docker Compose project `krikbuzz-live`: PostgreSQL 16, Redis 7, backend
  (`Dockerfile.backend`, Alembic on start), frontend (Nginx multi-stage image),
  `simulator` worker and `outbox` publisher worker. All six have health checks.
- The `simulator` and `outbox` services use the backend image with worker
  entrypoints (`python -m app.workers.simulator_worker`,
  `python -m app.workers.outbox_worker`), depend on healthy db/redis/backend,
  and are health-checked through their Redis heartbeat keys. Neither is gated
  behind a profile. `ai-worker` remains a profiled placeholder for Phase 5.
- Nginx serves the SPA and proxies `/api` and `/ws` to the backend, giving
  same-origin requests; it adds CSP/security headers and SPA fallback, and exposes
  `/healthz` for the container health check. Its `/ws` proxy includes WebSocket
  Upgrade/Connection headers and long read/send timeouts.
- Local host ports are isolated (`55432` PostgreSQL, `56379` Redis, `8000` API,
  `5173` web) and configurable through `.env`, so the project does not collide
  with other local databases.
- The local stack was rebuilt with the Phase 3 backend/simulator/outbox images
  and verified end to end: all six containers healthy, outbox backlog drained
  and live rows published in order, WebSocket replay + live delivery verified
  through Nginx, and logs free of credentials/URLs.
- Production requires external managed PostgreSQL/Redis (or durable volumes), a
  strong `SECRET_KEY`, explicit CORS origins, HTTPS/WSS termination and
  long-running workers. No paid resource will be provisioned without developer
  approval.

## 15. Scaling to 100,000 users

- Stateless API instances behind a load balancer; WebSocket connections distributed
  across instances with sticky-free Redis fan-out.
- One Redis channel per match; each instance subscribes once and fans out locally.
  At very high fan counts, shard channels by match and use dedicated pub/sub nodes.
- PostgreSQL: index `balls(match_id, seq)` via per-match lookups and
  `balls(innings_id, seq)`; `match_id` filter plus unique `(match_id, seq)`.
  Scorecard replay currently loads all balls for a cycle per request, which is
  small for T20 demo scale; production can cache/snapshot cycle scorecards or
  add read replicas. Partition large ball/outbox tables by cycle if needed.
- Outbox publisher uses per-match transaction advisory locks (`hashtextextended`
  of `outbox:{match_id}`) plus `FOR UPDATE` row locks so multiple publishers can
  drain independent matches concurrently while preserving per-match insertion
  order; batch size bounds transaction/Redis work per poll. If outbox throughput
  becomes a bottleneck, partition by match or increase batch size/parallel
  worker count; `published_at` index candidate keeps polling cheap.
- Rate limits and leases live in Redis; keys are namespaced and TTL-bound.
- AI work is decoupled and rate-limited; commentary backlog must never affect ball
  delivery. AI workers scale horizontally with idempotent jobs.
- Slow WebSocket clients are disconnected and recover via replay; per-connection
  queues are bounded.
- Bottlenecks to watch: Redis Pub/Sub fan-out bandwidth, PostgreSQL write rate for
  deliveries (low for cricket), outbox drain latency, AI provider quotas and
  per-request replay cost for very long histories.

## 16. Trade-offs

| Decision | Benefit | Cost |
|---|---|---|
| Global `seq` for all matches | one monotonic cursor, simple outbox ordering | per-match filters needed; gaps across matches/rollbacks are normal; not gapless |
| PostgreSQL projections + raw balls, scorecard APIs replay balls | fast match-list reads, auditable source; tests prove agreement | replay cost grows with history (fine at T20 scale) |
| Redis Pub/Sub (not Streams) | simple, low latency, matches requirement | no durability; PostgreSQL replay is mandatory (implemented Phase 3: ball replay via `since`) |
| Per-match outbox advisory lock + `FOR UPDATE` batches | strict per-match ordering with concurrent publishers; no out-of-order skip | one match drains serially (fine for T20 cadence); advisory lock held across Redis publishes |
| At-least-once WebSocket delivery with `seq` de-duplication | no lost events after crashes; server/client skip stale `seq` | occasional duplicate ball frames possible; clients must track `lastSeq` |
| Redis leader lease + PostgreSQL fencing token | single autonomous writer, safe takeover after pause/Redis loss | extra DB write only on leader claim |
| Probabilistic state-aware simulator | realistic varied T20 outcomes without an external feed | not a deterministic replay of a real match; RNG seed not persisted |
| JWT in localStorage | contract-compatible, simple | XSS exposure; mitigated, documented |
| AI async queue | live feed never blocks | commentary can lag; fallback text required |
| Monorepo | shared docs/scripts, simple deploy | frontend/backend toolchains in one repo |

## 17. Local environment

- Compose project: `krikbuzz-live`; network: `krikbuzz-live-net`; volumes:
  `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata`.
- PostgreSQL container: `krikbuzz-live-db-1` on `localhost:55432`.
- Redis container: `krikbuzz-live-redis-1` on `localhost:56379`.
- Backend container: `krikbuzz-live-backend-1` on `http://localhost:8000`
  (`/docs` for OpenAPI), built from `Dockerfile.backend`.
- Simulator container: `krikbuzz-live-simulator-1` (worker entrypoint, no host
  port), auto-started with the default stack; health is the Redis heartbeat.
- Outbox container: `krikbuzz-live-outbox-1` (worker entrypoint, no host port),
  auto-started with the default stack; health is `krikbuzz:outbox:heartbeat`.
- Frontend container: `krikbuzz-live-frontend-1` on `http://localhost:5173`
  (Nginx serving the production SPA and proxying `/api` and `/ws`).
- Local dev (outside app containers): Vite on `http://localhost:5173` proxies
  `/api` and `/ws` to `http://127.0.0.1:8000`; FastAPI/Uvicorn runs locally with
  `backend/.venv`; run workers locally with
  `python -m app.workers.simulator_worker` and
  `python -m app.workers.outbox_worker` after `alembic upgrade head` and against
  the host-mapped `DATABASE_URL` / `REDIS_URL`.
- Simulator settings (`.env.example`): `SIMULATOR_INTERVAL_SECONDS=2.5`,
  `SIMULATOR_LEASE_TTL_SECONDS=10`, `SIMULATOR_RETRY_SECONDS=1`.
- Outbox/realtime settings (`.env.example`):
  `OUTBOX_POLL_INTERVAL_SECONDS=0.1`, `OUTBOX_BATCH_SIZE=200`,
  `OUTBOX_RETRY_SECONDS=1`, `WEBSOCKET_BUFFER_LIMIT=1000`,
  `REALTIME_CHANNEL_PREFIX=krikbuzz:match` (test suite uses
  `krikbuzz-test:match` because Redis Pub/Sub channels are global across Redis
  DB numbers).
- Tests use a separate PostgreSQL database (`krikbuzz_test` on port 55432) and
  Redis database 15; the test suite creates the database, runs Alembic migrations
  and truncates/flushes state between tests. They never touch the `krikbuzz`
  development database data. WebSocket tests run a real Uvicorn server on an
  ephemeral localhost port with the `websockets` client.

## 18. Verification summary (Phase 3.1)

- Backend suite: **153 passed** against real PostgreSQL 16 and Redis 7; Ruff
  check/format clean; mypy clean in 50 source files.
- Frontend: typecheck/lint clean; **41 passed** in 8 files; production build
  succeeds.
- 50-client load probe against the Docker stack (75 s): 0 missing, 0
  duplicates, 0 out-of-order, 0 disconnects; live latency p50 0.113 s, p95
  0.166 s, max 0.196 s (all ≤ 1 s). Two API instances split 25/25: same
  zero-loss result, p95 0.145 s.
- Live Redis outage: sockets interrupted with `1011` (never falsely live),
  persisted outage deliveries replayed in order on reconnect with 0 missing
  and 0 duplicates. Backend restart in the browser: `Reconnecting` → automatic
  `Live` with replay and no gap alert.
- Honest limitations: loopback load from one host, latency depends on clock
  agreement, lifecycle events remain live-only, no WS rate limiting. See
  `IMPLEMENTATION_STATUS.md` and `docs/PHASE31_TEST_REPORT.md`.
