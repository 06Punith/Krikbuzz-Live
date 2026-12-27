# Krikbuzz Live — Architecture

> Status (reviewed **26 Dec 2026**): **Phases 0–5 complete** (Phase 6 and later
> await explicit developer approval; final submission verification sprint is in
> the working tree). Accounts, cricket scoring engine, PostgreSQL model, read
> APIs, autonomous `demo` simulator, transactional outbox publisher, Redis
> Pub/Sub fan-out, `/ws` WebSocket feed, the React live match centre with
> replay-safe reconnect/gap recovery, over predictions with exactly-once
> settlement, live leaderboard, persistent AI-moderated fan chat, and grounded
> AI commentary, Ask the Match and innings summaries through a durable `ai_jobs`
> queue and dedicated `ai-worker` (with labelled deterministic fallbacks) are
> implemented and verified. A real Gemini key is configured locally: real
> `gemini-3.6-flash` commentary was persisted (6 rows), while live chat
> accepted/rejected verdicts are blocked by Free Tier daily quota exhaustion;
> quota-aware non-retryable cooldown handling keeps chat fail-closed and
> grounded AI on labelled fallback during cooldown. Sections marked _(planned)_
> describe design for later phases and are not claimed as built.
> See `IMPLEMENTATION_STATUS.md` for evidence and phase gates,
> [`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md)
> for the 26 Dec 2026 verification report, [`DEMO_GUIDE.md`](DEMO_GUIDE.md) for
> the evaluator demo sequence,
> [`docs/PHASE31_TEST_REPORT.md`](docs/PHASE31_TEST_REPORT.md) for measured
> load/latency results,
> [`docs/PHASE4_FINAL_VERIFICATION.md`](docs/PHASE4_FINAL_VERIFICATION.md) for
> live Phase 4 verification and the missing-key limitation,
> [`docs/PHASE5_FINAL_VERIFICATION.md`](docs/PHASE5_FINAL_VERIFICATION.md) for
> live Phase 5 verification and the missing-key limitation, and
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
  REST -->|chat moderation| GEM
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
per-match fan-out, `/ws` WebSocket hub (PostgreSQL ball replay + live events),
over predictions + leaderboard + moderated persistent chat (synchronous Gemini
moderation on `POST /chat`), grounded AI commentary/innings summaries through
the durable `ai_jobs` queue and dedicated `ai-worker` plus Ask-the-Match
(controlled retrieval + validation), React SPA and Nginx edge. Service Worker /
PWA and Web Push boxes remain Phase 6 targets on the diagram.

### Request/data paths

- **Write path (implemented):** simulator worker → PostgreSQL transaction (ball
  + projections + outbox rows + next innings/cycle) → commit. Outbox publisher →
  PostgreSQL unpublished rows (per-match ordered/locked) → Redis Pub/Sub
  channel → every API process hub → local WebSocket clients.
- **Read path (implemented):** SPA → REST for match list/detail, full persisted
  ball history and replayed scorecards/stats; clients reconnect to `/ws` for
  live deltas and replay persisted balls after `since`.
- **Engagement path (implemented, Phase 4):** fan prediction → `POST
  /api/matches/:id/predictions` under the shared match row lock → persisted
  `predictions` row. Ball delivery/innings completion scores the over in the
  same transaction (unique `prediction_scores` rows) and inserts a
  `leaderboard` outbox event when anything was settled; `GET /leaderboard`
  aggregates persisted scores only. Chat POST → Redis Lua rate limit → mandatory
  Gemini moderation via `ModerationProvider` (reject 422; failure/missing key
  503) → `chat_messages` + `chat` outbox row in one transaction. Outbox
  publisher → Redis Pub/Sub → `/ws` live chat/leaderboard frames; chat history
  and leaderboard state recover via REST after reconnect.
- **Reconnect path (implemented):** `/ws` subscribe + confirm → buffer live
  events → replay persisted ball outbox payloads with `seq > since` → drain
  buffer skipping `seq <= lastSeq` → live. Client de-duplicates by `seq` too.
  Non-ball live events (lifecycle, `chat`, `leaderboard`, `commentary`,
  `innings_summary`) are forwarded live and are not replayed by `seq`; clients
  resync chat/commentary/summary history and leaderboard/prediction state over
  REST.
- **AI path (implemented, Phase 5):** ball/innings write inserts a durable
  `ai_jobs` row in the same transaction → separate `ai-worker` claims it with a
  renewable lease → explicit controlled SQL builds plain facts from persisted
  rows → provider call outside any transaction (with validation) → fenced
  persistence of the result + outbox event → existing outbox publisher/Redis/
  `/ws` live frame. Missing key/provider/invalid-output failures settle as
  deterministic factual fallbacks explicitly marked `provider="fallback"` and
  `is_fallback=true`. (Phase 4 chat moderation is intentionally synchronous and
  fail-closed, unlike the Phase 5 async commentary queue.) Ask-the-Match uses
  explicit retrieval + validation in the request path after releasing the read
  transaction and enforcing a fail-closed per-user Redis limiter; it never
  exposes SQL/tools to the model.

## 3. Repository layout

```
backend/
  app/
    api/routes/       HTTP endpoints (health, auth, matches, admin, engagement, ai)
    core/             config, security, rate limiting, logging
    db/               engine/session, Redis client
    models/           SQLAlchemy models: user, match, scoring, engagement, ai
    schemas/          Pydantic v2 request/response contracts (incl. engagement, AI)
    services/         auth, cricket_engine, scoring_service, match_queries,
                      prediction_service, leaderboard_service, chat_service,
                      ai_grounding, ai_service
    simulator/        demo data, outcome generator, leader lease, runner
    workers/          simulator_worker, outbox_worker and ai_worker entrypoints
    realtime/         channels, outbox_publisher, Redis hub, /ws handler
    ai/               moderation provider, shared Gemini JSON client, grounded
                      provider interface (Gemini) + deterministic test provider
    middleware/       request id, security headers
    utils/
  migrations/         Alembic revisions (0001_users, 0002_cricket,
                      0003_predictions_chat, 0004_grounded_ai)
  tests/              integration-first Pytest suite + independent reference replay
frontend/
  src/{app,components,pages,layouts,hooks,services,store,types,utils,styles}
scripts/              seed_admin.py, websocket_load_test.py, moderation_smoke.py
docs/                 DATABASE_SCHEMA.md, phase reports and protocol notes
```

## 4. Current implementation (through Phase 5)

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
  (`ai-worker` was a profiled placeholder at this stage; Phase 5 activates it.)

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

### Phase 4 — predictions, leaderboard and moderated fan chat

- **Schema migration `0003_predictions_chat`** (down `0002_cricket`): creates
  `predictions`, `prediction_scores` and `chat_messages`, extends
  `outbox_events.event_type` with `chat`/`leaderboard` and makes
  `outbox_events.cycle_id` nullable. Models in `app/models/engagement.py`,
  contracts in `app/schemas/engagement.py`, routes in
  `app/api/routes/engagement.py`.
- **Predictions** (`app/services/prediction_service.py`):
  - `POST /api/matches/:id/predictions` (auth only; frozen body
    `{innings, over, bucket}`) locks the match row — the same serialization
    point as delivery writes — then live cycle/innings, validates the requested
    innings and that the over is the unique next upcoming over derived from
    persisted state (current over is open until its first persistent delivery,
    then the following over opens; no open over when innings ends), rejects
    duplicates (`409`) and catches the unique-constraint race via a savepoint.
  - `GET /api/matches/:id/predictions` (auth only) returns backend-derived
    state: live cycle/innings, `open_over`, `open_over_state`
    (`open`/`submitted`/`unavailable`), fan's open-over prediction, last
    settled prediction, up to 50 current-cycle history rows and match-cumulative
    scored points.
  - Settlement is embedded in the delivering transaction in
    `scoring_service._record_delivery`: when an over completes (6th legal ball)
    or the innings ends on a partial over, all unscored predictions for that
    over are scored using `Ball.total_runs` (extras included): exact bucket 10,
    adjacent bucket 3, otherwise 0. `prediction_scores` has unique
    `prediction_id` and unique `(match, cycle, innings, over, user)` plus check
    constraints, making scoring exactly-once; a `leaderboard` outbox event is
    written in that transaction only when at least one prediction was settled.
    `reconcile_unsettled_predictions` is an idempotent safety net used by
    delivery writes and GET predictions/leaderboard; it locks the match only
    when completed pending work exists.
- **Leaderboard** (`app/services/leaderboard_service.py`): public
  `GET /api/matches/:id/leaderboard` (optional auth; invalid token `401`,
  unknown match `404`) aggregates `prediction_scores` + `users.name` only.
  Rank is `RANK() OVER (ORDER BY total_points DESC)` (equal points share a
  rank) with deterministic tie ordering `total_points DESC, exact DESC,
  correct DESC, name ASC, user_id ASC`; returns `total_points`,
  `predictions_made`, `exact_predictions`, `correct_predictions`, `accuracy`
  (`round(100*correct/made, 2)`), optional `limit`/`offset` pagination and
  `current_user` even when outside the page.
- **Moderated chat** (`app/services/chat_service.py`,
  `app/ai/moderation.py`):
  - `GET /api/matches/:id/chat` exposes accepted messages only, ascending,
    paginated with `limit` 1..200 (default 50), `before` and `after` cursors
    and `has_more`.
  - `POST /api/matches/:id/chat` (auth only) accepts only `{text}`; identity
    comes from the JWT+DB user and the user's name is snapshotted as
    `display_name`. Text is sanitized (line breaks/tabs to spaces, control
    chars stripped, whitespace collapsed) and constrained to 1..280 chars.
  - Handler order: match check (404) → release read transaction after capturing
    identity → Redis atomic Lua sliding-window limiter
    (`rl:chat:<user_id>`, default 5 messages / rolling 10 s, fail-open disabled,
    Redis outage `503`) → mandatory moderation → persist message + `chat`
    outbox event in one transaction. 6th attempt returns `429` with numeric
    `Retry-After`; the limiter runs before moderation so rejected/failed
    moderation attempts consume slots (documented).
  - `ModerationProvider` protocol with production `GeminiModerationProvider`
    (strict structured result `{allowed, category, reason}`, key in
    `x-goog-api-key` header, configurable model/base URL/timeout/retries,
    JSON-encoded untrusted message in system-prompt-framed request, strict
    Pydantic response validation, retries on transport/429/5xx, provider safety
    blocks mapped to disallowed, fail-closed `503` on missing key/malformed
    output/errors). Disallowed returns `422`; rejected messages are never
    persisted or broadcast. Deterministic provider exists only as a test
    dependency override. Logs omit message content and API key.
  - `scripts/moderation_smoke.py` covers a six-category real-key matrix
    (normal cricket discussion, cricket criticism, harassment, hate, threat,
    targeted degradation) when `GEMINI_API_KEY` is supplied. At Phase 4
    verification time (2026-12-22) only its missing-key path was verified; a
    real key was later configured, and on 26 Dec 2026 the smoke run reached
    Google but exited `1` because the Free Tier daily quota was exhausted (see
    sections 11, 17 and 18 for current behaviour).
- **Realtime extension:** accepted chat writes `chat_messages` + `chat`
  outbox event `{"type":"chat","message":{id,match_id,user:{name},text,
  created_at}}` atomically; settlement writes `{"type":"leaderboard",
  "match_id":...}`. The existing outbox publisher/hub/`/ws` path carries them;
  `/ws` replays only persisted ball `seq > since` events and streams chat/
  leaderboard live.
- **Frontend:** `useMatchEngagement` plus `PredictionPanel` (states loading,
  unauthenticated, error, open, submitting, accepted, already-submitted,
  locked, calculating, over-completed/revealed; late 409 notice preserved
  across refresh), `LeaderboardPanel` (rank/user/points/accuracy/correct/made,
  current fan position, loading/empty/error, refresh on WS `leaderboard`
  events) and `ChatPanel` (history + older pagination, realtime, message-id
  de-duplication across history/POST/WS, 422/503 errors, 429 Retry-After
  countdown, connection state, reconnect history catch-up, safe React-escaped
  rendering). `MatchReplayController` dispatches chat/leaderboard events
  without affecting ball sequencing or gap recovery.
- **Measured verification (2026-12-22):** backend **203 passed** (50 new
  Phase 4 tests), Ruff and mypy clean (58 files); frontend typecheck/lint clean,
  **58 passed** in 9 files, production build succeeds (142 modules); 50-client
  WebSocket probe through the rebuilt Docker stack/Nginx: 50/50 clients,
  25 persisted deliveries, 1,300 ball frames, 0 missing/duplicates/out-of-order/
  gaps/disconnects, live latency p50 0.113 s / p95 0.157 s / max 0.168 s; all
  six containers healthy with migration `0003_predictions_chat` applied. Real
  Gemini smoke was unrun at that time (no key); current key/quota status is
  recorded in sections 11, 17 and 18.

### Phase 5 — grounded AI commentary, Ask the Match, innings summaries and AI worker

- **Schema migration `0004_grounded_ai`** (down `0003_predictions_chat`):
  creates `ai_jobs`, `ai_commentary`, `innings_summaries`; extends the
  `outbox_events.event_type` CHECK to 10 types (`commentary`,
  `innings_summary` added). Backfills pending `commentary` jobs for pre-existing
  balls and `innings_summary` jobs for completed innings with
  `ON CONFLICT DO NOTHING` (safe with unique partial indexes). Models in
  `app/models/ai.py`, contracts in `app/schemas/ai.py`, routes in
  `app/api/routes/ai.py`.
- **Grounded facts and validation** (`app/services/ai_grounding.py`,
  `app/services/ai_service.py`):
  - explicit controlled SQL loads persisted ball/innings/replayed-scorecard
    facts only; no database handle, SQL or tools are ever exposed to the model;
  - pure validators require provider text to stay grounded in the supplied
    facts (numbers/names/URLs/markup/SQL-like content checked), commentary ≤ 700
    chars, summaries exactly three distinct grounded highlights ≤ 240 chars;
  - deterministic fallback builders cover commentary for every delivery type,
    three-highlight summaries for both innings, and Ask answers for every
    supported intent; fallbacks always carry `provider="fallback"`,
    `is_fallback=true`, `model=null`;
  - Ask intent detection maps supported questions to `score`, `target`,
    `wickets`, `boundaries`, `top_scorer`, `player`, `bowling`, `last_over`,
    `result`; unsupported questions return the fixed `ASK_REFUSAL` with
    `refused=true`.
- **Provider integration** (`app/ai/gemini_client.py`, `app/ai/grounded.py`,
  `app/ai/moderation.py`):
  - shared `GeminiJsonClient` transport handles `models/{model}:generateContent`,
    `x-goog-api-key` header auth, configurable base URL/model/timeout/retries,
    strict JSON parsing and transient retry policy; moderation was refactored
    onto it without changing its Phase 4 fail-closed contract;
  - `GroundedProvider` protocol with production `GeminiGroundedProvider` for
    commentary, summaries and Ask; prompts frame facts as controlled data,
    forbid SQL/tool use, validate structured output against facts and map
    safety blocks/malformed/invalid output to `GroundedProviderError`;
  - `AI_PROVIDER` selects `gemini` (default) or optional `groq`
    (`allam-2-7b` via the OpenAI-compatible `GroqJsonClient`); Groq returns a
    JSON content string parsed and validated with the same Pydantic models.
    Missing/unknown keys fall back to a Gemini-capable provider that fails
    closed/falls back; a `ScriptedGroundedProvider` exists only in tests.
    Missing key/provider error/invalid output settles immediately as labelled
    deterministic fallback.
- **Durable queue and worker** (`app/workers/ai_worker.py`, `scoring_service.py`):
  - ball persistence inserts one `commentary` job in the same transaction;
    innings completion inserts one `innings_summary` job (first and second
    innings); scoring/outbox/WebSocket never wait for AI;
  - `ai-worker` polls due jobs, claims with `FOR UPDATE SKIP LOCKED`, sets
    `locked_at` as a renewable lease token, renews while the provider call runs
    outside any transaction, and persists result + live outbox event in one
    fenced transaction requiring `status='processing'` and the same lease token;
  - provider/missing-key/invalid-output failures settle as fallback without
    retries; unexpected job errors record `last_error`, retry with exponential
    backoff (`AI_WORKER_RETRY_SECONDS` base) up to `AI_WORKER_MAX_ATTEMPTS` then
    mark `failed`; expired processing jobs are reclaimed or failed at max
    attempts;
  - idempotent via unique `ball_id`/`innings_id` constraints, unique partial job
    indexes and `ON CONFLICT DO NOTHING`; duplicate job processing cannot create
    duplicate result rows or outbox events; heartbeat `krikbuzz:ai:heartbeat`.
- **APIs:**
  - public `GET /api/matches/:id/commentary` (ascending `seq`, `limit` 1..200
    default 100, optional `after_seq`) and `GET /api/matches/:id/summaries`
    (newest first, `limit` 1..50 default 20) serve persisted labelled rows;
    unknown match `404`;
  - authenticated `POST /api/matches/:id/ask` (`{question}`, sanitized 1..500
    chars; auth before validation; unknown match `404`): prepares controlled
    facts in a read pass, releases the DB transaction, enforces the per-user
    Redis Lua limiter `rl:ask:<user_id>` (default 10/60s, fail closed `503`;
    `429` + numeric `Retry-After` and `X-RateLimit-*`), then calls the provider
    over retrieved facts and validates output. Answers are not persisted and
    there is no conversation memory.
- **Realtime:** AI results write flattened outbox payloads
  `{"type":"commentary"|"innings_summary", ...item fields}` with `ball_id=NULL`
  and `seq=NULL`; the existing outbox publisher/Redis hub/`/ws` delivers them
  live only. Ball replay remains balls-only; clients recover commentary and
  summaries via REST after reconnect.
- **Frontend:** `CommentaryFeed` (history + live WS rows de-duplicated by id and
  `seq`, newest first, loading/error/retry/empty, honest provider/fallback
  labels), `AskMatchPanel` (unauthenticated prompt, inline validation,
  `data-state` loading/error/refused/fallback/answered, 401/429/503 messages,
  `data-testid="ask-response"` labels, no API call for empty input) and
  `InningsSummaryPanel` (three highlights per completed innings, honest labels)
  wired into `MatchCentrePage`. `useMatchEngagement` resyncs commentary
  (`limit=200`) and summaries (`limit=20`) on live/reconnect alongside chat/
  leaderboard; the live parser/replay dispatches AI events without touching
  ball `seq`.
- **Measured verification (2026-12-23):** backend **277 passed** (74 new
  collected Phase 5 tests across grounding, provider mocked-HTTP tests, API/
  worker and WS), Ruff check/format clean (95 files), mypy clean (66 files);
  frontend typecheck/lint clean, **71 passed** in 11 files, production build
  succeeds (146 modules); all seven Docker containers healthy with migration
  `0004_grounded_ai` applied; live HTTP/WS checks reported ALL PASS, including
  live `commentary` and `innings_summary` frames with balls-only handshake
  replay; fresh 50-client probe through Nginx: 50/50 ready, 25 deliveries,
  1,300 ball frames, 0 missing/duplicates/out-of-order/gaps/disconnects, p50
  0.116 s / p95 0.164 s / max 0.206 s; live browser verified fallback/refusal/
  validation Ask states and 100→239 commentary / 20 summary fallback rows. At
  that time real Gemini calls were unverified without a key; a key was later
  configured and 6 real `gemini-3.6-flash` commentary rows were persisted on
  24 and 26 Dec 2026 before the daily quota was exhausted. Current status is in
  sections 11, 17 and 18 and `docs/FINAL_SUBMISSION_VERIFICATION.md`.

### Not yet implemented

PWA/service worker/Web Push/voice (Phase 6), verification hardening and load/
security/accessibility review (Phase 7), production deployment independent of
the developer's machine (Phase 8). A real Gemini key is configured locally and
real grounded commentary was persisted; live chat accepted/rejected verdict
verification is currently blocked by Free Tier daily quota exhaustion (covered
by mocked-transport tests). See `IMPLEMENTATION_STATUS.md` and
`docs/FINAL_SUBMISSION_VERIFICATION.md`.

## 5. Data model

### Implemented (Phases 2–5)

| Table | Purpose |
|---|---|
| `users` | Accounts and server-side roles (Phase 1). |
| `matches` | Match container; `id = 'demo'` across all cycles; `fencing_token`. |
| `match_cycles` | One T20 match episode; monotonic `cycle_number`; older cycles preserved; one live cycle per match via partial unique index. |
| `teams` / `players` | Two teams, 11 players each; batting and bowling orders; bowling option order. |
| `innings` | Live score projection + current striker/non-striker/bowler state; one live innings per cycle via partial unique index. |
| `balls` | Raw persisted deliveries; global identity `seq`; over/delivery positions and complete run/extra/wicket fields. |
| `outbox_events` | Transactional outbox rows for match/cycle/innings lifecycle, each ball, accepted chat, leaderboard updates, commentary and innings summaries; uniquely tied to a ball via nullable unique `ball_id`; 10 event types; nullable `cycle_id`; the Phase 3 publisher publishes to Redis and sets `published_at` (at-least-once, per-match order). |
| `predictions` | One locked bucket prediction per fan/match/cycle/innings/over (unique constraint); `settled_at` marks settlement. |
| `prediction_scores` | Immutable settlement rows; unique `prediction_id` and unique fan/over, points 0/3/10 with consistency checks; exactly-once over settlement. |
| `chat_messages` | Accepted-only persisted chat with display-name snapshot, sanitized text length 1..280, moderation category/reason and creation timestamp. |
| `ai_jobs` | Durable Phase 5 AI queue (`commentary`/`innings_summary`), status/attempts/lease (`locked_at`), unique partial target indexes; written in the scoring transaction and drained by `ai-worker`. |
| `ai_commentary` | Persisted grounded commentary, one row per ball (`ball_id` unique), text 1..700 chars, provider/fallback/model labels and `seq` index. |
| `innings_summaries` | Persisted grounded innings summary, one row per innings (`innings_id` unique), JSONB `highlights` constrained to exactly three entries, provider/fallback/model labels. |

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
- Predictions: unique `(user_id, match_id, cycle_id, innings_number,
  over_number)`; bucket CHECK `0-5`/`6-10`/`11+`; over `1..20`; innings `1..2`.
- Prediction scores: unique `prediction_id`; unique `(match_id, cycle_id,
  innings_number, over_number, user_id)`; CHECK `points IN (0, 3, 10)` with
  exact/points and `is_correct = (points > 0)` consistency.
- Chat: CHECK `moderation_status = 'accepted'` and `char_length(text) BETWEEN
  1 AND 280`.
- AI: `ai_jobs` CHECK kind/status/target consistency and attempts >= 0;
  unique partial indexes on commentary `ball_id` and summary `innings_id`;
  `ai_commentary` unique `ball_id`, CHECK text 1..700 and provider labels;
  `innings_summaries` unique `innings_id`, CHECK three highlights and provider
  labels.
- Score projections on `innings` exist for cheap reads but `/scorecard` and
  `/stats` replay raw balls; integration tests independently recompute every
  displayed figure and assert exact agreement.

### Planned tables (later phases)

`push_subscriptions` (Phase 6 Web Push).

Key constraints planned:

- Web Push subscriptions and delivery state in PostgreSQL.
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

## 7. Transactional outbox and realtime delivery (implemented, Phases 3–5)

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
  `innings_completed`, `cycle_completed`, Phase 4 `chat` alongside each
  accepted chat message and `leaderboard` alongside over settlement, Phase 5
  `commentary`/`innings_summary` alongside each persisted AI result; AI outbox
  rows have `ball_id=NULL` and `seq=NULL`). A failure while writing cannot leave
  partial state because all rows share the transaction. There is no second
  Pub/Sub mechanism or process-local bypass.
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
- Phase 4 live frames: `{"type":"chat","message":{id,match_id,user:{name},
  text,created_at}}` and `{"type":"leaderboard","match_id":"demo"}` are
  forwarded live only (never part of `seq` replay); reconnect recovery uses
  REST chat history and leaderboard/prediction GETs.
- Phase 5 live frames: `commentary` and `innings_summary` payloads are flattened
  persisted item fields with `type` and no ball `seq`; they are forwarded live
  only (ball replay remains `event_type = 'ball' AND seq > since`). Reconnect
  recovery uses public `GET /commentary` and `GET /summaries` history; clients
  de-duplicate commentary by id/`seq` and summaries by id/`innings_id`.
- Verified with a real Uvicorn server and `websockets` client: replay order,
  live delivery through Nginx, replay/live race with 80 historical + 20
  concurrent deliveries (contiguous 1..100), duplicate/malformed suppression,
  overflow close, shared multi-client subscription, two-hub fan-out,
  outbox-published chat/leaderboard frames delivered live while ball replay
  remains balls-only, and Phase 5 commentary/innings_summary frames delivered
  live while handshake replay remains balls-only.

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

## 10. Predictions and leaderboard (implemented, Phase 4)

- Fan predicts the runs bucket (`0-5`, `6-10`, `11+`) for the **next** over
  only via `POST /api/matches/:id/predictions` (auth; body
  `{innings, over, bucket}`). The server derives the open over from persisted
  live-cycle/innings/ball state (current over until its first persisted
  delivery, then the following over; `null` at innings end) and rejects past,
  current-after-start, future, wrong-innings and duplicate submissions with
  HTTP `409`. Submission takes the `Match` row `FOR UPDATE` lock shared with
  delivery writers, so a request racing the over's first ball is serialized;
  the unique `(user, match, cycle, innings, over)` constraint is the backstop.
- `GET /api/matches/:id/predictions` (auth) returns backend-derived state for
  the UI: open over/state, current fan prediction, last settled result,
  current-cycle history (newest 50) and match-cumulative points.
- Settlement happens in the same transaction as the completing ball
  (`over_completed` on the 6th legal ball, or innings completion for a terminal
  partial over). Actual runs sum `Ball.total_runs` including all extras; points
  are exact bucket **10**, adjacent bucket **3**, otherwise **0** (`is_correct =
  points > 0`). Unique `prediction_scores.prediction_id` and unique
  `(match, cycle, innings, over, user)` make scoring exactly-once. A
  `leaderboard` outbox event is added in the same transaction when any
  prediction was settled. `reconcile_unsettled_predictions` is an idempotent
  safety net for completed overs that missed settlement.
- `GET /api/matches/:id/leaderboard` (public, optional auth) aggregates persisted
  `prediction_scores` only: rank (shared rank for equal total points via SQL
  `RANK()`), deterministic order tie-break, total points, predictions made,
  exact, correct and accuracy (`correct/made %` rounded 2 decimals), optional
  `limit`/`offset`, and `current_user` even outside the page. The frontend
  refreshes it on live `leaderboard` events.

## 11. Moderated fan chat (implemented, Phase 4)

- `POST /api/matches/:id/chat` (auth) accepts only `{text}`; text is sanitized
  (line breaks/tabs to spaces, control chars removed, whitespace collapsed) and
  must be 1..280 characters. Identity and display-name snapshot come from the
  authenticated DB user, never the request body.
- Redis atomic Lua sliding-window limiter (`rl:chat:<user_id>`): 5 messages per
  user per rolling 10 seconds (configurable); 6th attempt is HTTP `429` with
  numeric `Retry-After`. The limiter runs before moderation, so moderation-
  rejected attempts consume slots; Redis failure fails closed with `503`.
- Mandatory moderation through the replaceable `ModerationProvider` interface
  (production: `GeminiModerationProvider` using structured JSON output and
  strict response validation; message treated as untrusted JSON data in the
  prompt; API key sent only in the `x-goog-api-key` header). Disallowed decisions
  return `422` and are never persisted or broadcast. Missing key, provider
  errors, exhausted retries or malformed/invalid model output return `503`
  (fail closed), never silent acceptance.
- **Quota-aware Gemini errors (shared `GeminiJsonClient`):** 429 bodies are
  parsed safely (missing/malformed JSON never crashes). Structured
  `QuotaFailure` details are classified via `quotaMetric`/`quotaId`/`description`
  matching `per-day`/`daily` (RPD) versus temporary rate limits (RPM/TPM);
  `RetryInfo.retryDelay` (for example `"5878s"`) is parsed when present. A
  confirmed daily-quota 429 raises `GeminiDailyQuotaExhaustedError` immediately
  with **no retry**, sets a bounded process-local cooldown (`OrderedDict`, max 64
  entries keyed by `(base_url, model, sha256(api_key))`; delay from `RetryInfo`
  capped at 24 h, or 60 s when missing/unparseable) and later requests skip the
  upstream call and fail closed with the same fixed `503`. Logs contain only
  status, exception class and cooldown seconds — never keys, prompts, messages
  or response bodies. Temporary 429s, transport/timeout and HTTP 500/502/503/504
  failures keep bounded retry/backoff. Cooldowns are per process (`backend` and
  `ai-worker` separately) and reset on restart; no new Redis/PostgreSQL
  infrastructure is required.
- Accepted messages are persisted with their `chat` outbox event in one
  transaction, then delivered through the existing outbox publisher → Redis
  Pub/Sub → `/ws` path. `GET /api/matches/:id/chat` serves accepted history
  with `limit` (1..200, default 50), `before`/`after` pagination and `has_more`;
  the frontend de-duplicates chat by message id and resyncs history on
  reconnect. A deterministic moderation provider is used only in tests.

## 12. Grounded AI (implemented, Phase 5)

All async commentary/summary work goes through a persistent PostgreSQL
`ai_jobs` queue and dedicated `ai-worker`; Ask-the-Match is synchronous but uses
the same controlled retrieval, validation and fallback primitives. The model
never receives SQL, a database handle or tools — only plain facts retrieved by
explicit application queries.

- **Provider interface:** `GroundedProvider` protocol with production
  `GeminiGroundedProvider` (shared `GeminiJsonClient` transport: `x-goog-api-key`
  header, configurable base URL/model/timeout/retries, JSON MIME structured
  output, strict parsing/validation, transient retries, quota-aware daily-quota
  cooldown skips, safety blocks mapped to provider errors). A scripted provider
  is used only in tests. Missing key, provider errors (including confirmed
  daily-quota exhaustion/cooldown), malformed/invalid output all fail into
  deterministic factual fallbacks explicitly labelled `provider="fallback"`,
  `is_fallback=true`, `model=null`; fallback text is never presented as
  AI-generated. Real Gemini `gemini-3.6-flash` commentary generated 6 persisted
  `provider="gemini"` rows on 24 and 26 Dec 2026 before the daily quota was
  exhausted.
- **Commentary:** every persisted ball inserts one `commentary` job in the
  scoring transaction. Facts come from the persisted delivery plus the post-ball
  innings score aggregate. The worker validates output against those facts and
  persists at most one `ai_commentary` row per ball (`ball_id` unique) plus a
  live `commentary` outbox event in a fenced transaction. Provider/missing-key/
  invalid-output failures settle immediately as deterministic fallback without
  retries; unexpected job errors retry with exponential backoff up to
  `AI_WORKER_MAX_ATTEMPTS` then fail.
- **Innings summary:** completing either innings inserts one unique
  `innings_summary` job in the same transaction. Facts are replayed from
  persisted balls (`replay_innings`): totals, extras, top scorer, best bowler
  and (second innings only) result summary. Output must be exactly three
  distinct grounded highlights; persisted once per innings with a live
  `innings_summary` outbox event; same fallback/retry rules.
- **Ask the Match:** authenticated `POST /api/matches/:id/ask` (auth before
  validation; sanitized 1..500 chars; unknown match `404`) detects one of nine
  supported intents (`score`, `target`, `wickets`, `boundaries`, `top_scorer`,
  `player`, `bowling`, `last_over`, `result`), builds only retrieved facts in a
  read pass, releases the DB transaction, enforces the per-user fail-closed
  Redis Lua limiter (`rl:ask:<user_id>`, default 10 requests / 60 s; `429` with
  numeric `Retry-After` and `X-RateLimit-*`; `503` if Redis unavailable), then
  asks the provider and validates its output against facts. Unsupported
  questions return the fixed refusal string with `refused=true`; answers are
  not persisted and there is no conversation memory.
- **Prompt injection / safety:** question and fact payloads are delimited as
  untrusted/controlled data; prompts forbid SQL/tool use; validators reject
  invented numbers, names, URLs, markup and SQL-like content not present in the
  facts. Logs record safe status/error classes only, never API keys.
- **Realtime/recovery:** `commentary`/`innings_summary` outbox events are
  live-only (ball replay stays balls-only). Public history endpoints
  `GET /api/matches/:id/commentary` (ascending `seq`, `limit` 1..200, optional
  `after_seq`, `has_more`) and `GET /api/matches/:id/summaries` (newest first,
  `limit` 1..50) recover missed frames after reconnect; the frontend merges and
  de-duplicates live rows with REST history.
- **Worker lease/fencing:** jobs are claimed with `FOR UPDATE SKIP LOCKED` and a
  renewable lease token stored in `locked_at`; result persistence requires
  `status='processing'` and the same token, preventing a stale worker from
  overwriting a reclaimed job. `ai-worker` heartbeats
  `krikbuzz:ai:heartbeat`. Migration `0004_grounded_ai` backfills pending jobs
  for pre-existing balls/completed innings with `ON CONFLICT DO NOTHING`.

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
  choice for login/signup). Phase 4 chat rate limiting fails closed (`503` when
  Redis is unavailable) and chat moderation fails closed (`503` on missing key,
  provider error or malformed/invalid model output; never silent acceptance).
- Chat moderation treats user text as untrusted JSON data, validates the
  provider output strictly (`extra="forbid"`, strict booleans/strings), keeps
  the Gemini key in the `x-goog-api-key` header (never URLs/logs), and logs only
  match/user/category/status/error class — never message text or keys.
- Prediction locks, next-over authority, scoring and leaderboard are enforced
  from persisted PostgreSQL rows under row locks and unique constraints; the
  frontend only renders server-derived state.
- Chat messages and leaderboard/prediction/AI endpoints expose only public
  fields (display-name snapshot, text, timestamps; provider/fallback labels;
  no emails or user roles). React escapes all chat/AI/question text; no raw
  HTML is rendered.
- Phase 5 grounded AI: provider receives only server-retrieved facts, never DB
  credentials/SQL/tools; outputs are validated against facts before persistence
  or return; invalid output becomes deterministic fallback labelled
  `is_fallback=true`. Ask requires auth, sanitizes input, validates length,
  enforces a per-user Redis limiter fail-closed (`503` on Redis failure, `429`
  with numeric `Retry-After` when limited), releases the DB transaction before
  the external provider call and does not persist answers. Gemini key is sent
  only in `x-goog-api-key`; logs omit keys and untrusted prompt text. `ai-worker`
  claims jobs with leases and fences result writes so concurrent/stale workers
  cannot corrupt results; outbox events are written in the same transaction as
  results. A real key is configured locally and produced 6 persisted Gemini
  commentary rows; live accepted/rejected Gemini chat verdicts remain unverified
  while Free Tier daily quota is exhausted (see
  `docs/FINAL_SUBMISSION_VERIFICATION.md`).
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

## 14. Deployment _(local stack; production is Phase 8 — not deployed)_

- **Deployment status (27 Dec 2026):** no production deployment of this
  codebase exists; no hosting credentials or platform config are present on the
  build machine. The older public `krikbuzz-live.vercel.app` and
  `krikbuzz-live.onrender.com` deployments serve a different older project and
  do not run this repository's code. Production requires a host running the
  seven-service Docker Compose stack (or equivalent managed PostgreSQL/Redis +
  backend/worker/frontend services) with production secrets, HTTPS/WSS and
  verified public health/readiness.
- **Provider selection and worker isolation (27 Dec 2026):** `AI_PROVIDER`
  selects Gemini (default) or Groq for backend moderation and Ask. `ai-worker`
  supports `AI_WORKER_AI_PROVIDER` / `AI_WORKER_GROQ_API_KEY` and defaults to
  Gemini-with-empty-key (deterministic fallback), because calling Groq for every
  delivery (~24/min) exhausted free-tier RPM and caused HTTP 429s that starved
  interactive moderation/Ask.
- Docker Compose project `krikbuzz-live`: PostgreSQL 16, Redis 7, backend
  (`Dockerfile.backend`, Alembic on start), frontend (Nginx multi-stage image),
  `simulator` worker, `outbox` publisher worker and `ai-worker`. All seven have
  health checks.
- The `simulator`, `outbox` and `ai-worker` services use the backend image with
  worker entrypoints (`python -m app.workers.simulator_worker`,
  `python -m app.workers.outbox_worker`, `python -m app.workers.ai_worker`),
  depend on healthy db/redis/backend, and are health-checked through their Redis
  heartbeat keys (`krikbuzz:simulator:heartbeat`, `krikbuzz:outbox:heartbeat`,
  `krikbuzz:ai:heartbeat`). None is gated behind a profile.
- Nginx serves the SPA and proxies `/api` and `/ws` to the backend, giving
  same-origin requests; it adds CSP/security headers and SPA fallback, and exposes
  `/healthz` for the container health check. Its `/ws` proxy includes WebSocket
  Upgrade/Connection headers and long read/send timeouts.
- Local host ports are isolated (`55432` PostgreSQL, `56379` Redis, `8000` API,
  `5173` web) and configurable through `.env`, so the project does not collide
  with other local databases.
- The local stack was rebuilt with the Phase 5 backend/frontend/AI worker images
  and verified end to end: all seven containers healthy, migration
  `0004_grounded_ai` applied on startup, `/api/matches/demo/commentary` and
  `/api/matches/demo/summaries` reachable through Nginx, Ask boundaries/rate
  limiting and fallback/refusal paths verified live, live `commentary`/
  `innings_summary` WS frames observed with balls-only handshake replay, and the
  50-client WebSocket probe passing.
- Grounded AI configuration lives in `x-backend-env` and `.env.example`
  (`AI_WORKER_POLL_INTERVAL_SECONDS=0.25`, `AI_WORKER_LEASE_SECONDS=30`,
  `AI_WORKER_RETRY_SECONDS=2`, `AI_WORKER_MAX_ATTEMPTS=3`,
  `ASK_RATE_LIMIT_REQUESTS=10`, `ASK_RATE_LIMIT_WINDOW_SECONDS=60`,
  `ASK_MAX_QUESTION_LENGTH=500`; with an empty `GEMINI_API_KEY`, during daily
  quota cooldown, or on provider failure the worker and Ask settle as labelled
  deterministic fallbacks). The local stack was rebuilt and re-verified on
  26 Dec 2026: all seven containers healthy, `/api/health/ready` returned
  database/redis `ok`, and the live verification script passed 53/53 checks.
  Real `gemini-3.6-flash` commentary was persisted (6 rows); live chat
  accepted/rejected verdicts could not be verified because Google Free Tier
  daily quota (20 RPD) was exhausted.
- Chat moderation configuration lives in `x-backend-env` and `.env.example`
  (`AI_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL`,
  `GEMINI_API_BASE_URL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_RETRIES`,
  `CHAT_RATE_LIMIT_MESSAGES=5`, `CHAT_RATE_LIMIT_WINDOW_SECONDS=10`). With an
  empty key, a confirmed daily-quota cooldown, or provider failure, chat POST
  fails closed with `503` and the fixed detail `"Chat moderation is temporarily
  unavailable. Please try again later."`; nothing is persisted or broadcast. On
  26 Dec 2026 the real-key smoke script reached Google, made one upstream call
  for the first sample and exited `1` with a daily-quota provider error; live
  chat POSTs showed one upstream 429 followed by cooldown-skipped `503`s. Local
  Compose serves HTTP only; production deployment is not implemented (Phase 8).
- Production requires external managed PostgreSQL/Redis (or durable volumes), a
  strong `SECRET_KEY`, explicit CORS origins, HTTPS/WSS termination, a managed
  Gemini API key, and long-running workers. No paid resource will be provisioned
  without developer approval.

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
- Rate limits and leases live in Redis; keys are namespaced and TTL-bound
  (`rl:chat:<user_id>` for the per-user chat sliding window, `rl:ask:<user_id>`
  for Ask the Match). Ask fails closed when Redis is unavailable.
- Predictions lock the match row per submission, so write throughput for a single
  match is serialized (acceptable for T20 cadence). Settlement batches all
  predictions for an over under the delivery transaction; leaderboard reads use
  `prediction_scores` indexes on `(match_id, user_id)` and `(match_id, points)`
  and aggregate persisted scores only. At 100k users the leaderboard aggregate
  and per-over settlement fan-out should be measured and possibly materialized.
- Chat moderation is a synchronous external call on the POST path only; the live
  ball feed and scoring never wait for it. Accepted chat adds one outbox row per
  message, sharing the existing per-match ordered outbox stream.
- AI work is decoupled in durable PostgreSQL `ai_jobs` and rate-limited by
  `ai-worker`; commentary backlog never affects ball delivery. Workers scale
  horizontally with `FOR UPDATE SKIP LOCKED` claims, renewable leases, fenced
  result writes and idempotent unique results/outbox rows. One AI outbox event
  per ball plus one per completed innings joins the existing ordered per-match
  outbox stream; if provider latency/quota becomes a bottleneck, scale workers
  and tune poll/lease settings. Ask provider calls are synchronous per request
  and bounded by timeout/retries with per-user Redis limiting; no answers are
  stored. Commentary/summary history reads use `(match_id, seq)` and
  `(match_id, created_at)` indexes and bounded limits.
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
| Predictions serialized on the shared match row lock | race between submission and first delivery is impossible; reuses scoring lock | one match's prediction submissions/deliveries serialize |
| Settlement inside delivery transaction + unique score constraints | exactly-once points with atomic leaderboard outbox event; crash-safe reconcile | settlement work adds to the completing-ball transaction |
| Synchronous fail-closed chat moderation | rejected/abusive messages never persisted or broadcast; no queue lag | chat POST latency bounded by provider timeout/retries; unavailability returns 503 |
| AI async queue | live feed never blocks | commentary can lag; fallback text required |
| Durable `ai_jobs` queue + fenced AI worker | LLM work survives restarts, never blocks scoring, retries/fallbacks are auditable | commentary/summaries can lag; exhausted unexpected failures mark jobs `failed` without a result |
| Deterministic fallbacks labelled `provider="fallback"` | app stays useful and truthful without a key or on provider failure | output is templated, not generative; UI must clearly show the fallback label |
| Ask synchronous with fail-closed Redis limit | grounded answer returned in-request; abuse bounded per user | latency bounded by provider timeout/retries; Redis outage returns `503`; no conversation memory |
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
- AI worker container: `krikbuzz-live-ai-worker-1` (worker entrypoint, no host
  port), auto-started with the default stack; health is `krikbuzz:ai:heartbeat`.
- Frontend container: `krikbuzz-live-frontend-1` on `http://localhost:5173`
  (Nginx serving the production SPA and proxying `/api` and `/ws`).
- Local dev (outside app containers): Vite on `http://localhost:5173` proxies
  `/api` and `/ws` to `http://127.0.0.1:8000`; FastAPI/Uvicorn runs locally with
  `backend/.venv`; run workers locally with
  `python -m app.workers.simulator_worker`, `python -m app.workers.outbox_worker`
  and `python -m app.workers.ai_worker` after `alembic upgrade head` and against
  the host-mapped `DATABASE_URL` / `REDIS_URL`.
- Simulator settings (`.env.example`): `SIMULATOR_INTERVAL_SECONDS=2.5`,
  `SIMULATOR_LEASE_TTL_SECONDS=10`, `SIMULATOR_RETRY_SECONDS=1`.
- Outbox/realtime settings (`.env.example`):
  `OUTBOX_POLL_INTERVAL_SECONDS=0.1`, `OUTBOX_BATCH_SIZE=200`,
  `OUTBOX_RETRY_SECONDS=1`, `WEBSOCKET_BUFFER_LIMIT=1000`,
  `REALTIME_CHANNEL_PREFIX=krikbuzz:match` (test suite uses
  `krikbuzz-test:match` because Redis Pub/Sub channels are global across Redis
  DB numbers).
- Engagement settings (`.env.example`): `CHAT_RATE_LIMIT_MESSAGES=5`,
  `CHAT_RATE_LIMIT_WINDOW_SECONDS=10`, `AI_PROVIDER=gemini`, `GEMINI_API_KEY`
  (empty by default; never commit a real key; chat POST fails closed `503`
  without it or during quota cooldown), `GEMINI_MODEL=gemini-3.6-flash`
  (`gemini-2.0-flash` was shut down on 1 June 2026), `GEMINI_API_BASE_URL`,
  `GEMINI_TIMEOUT_SECONDS=8`, `GEMINI_MAX_RETRIES=2` (transient attempts only;
  confirmed daily-quota 429s are not retried and start the bounded cooldown).
- Grounded AI settings (`.env.example`, Phase 5):
  `AI_WORKER_POLL_INTERVAL_SECONDS=0.25`, `AI_WORKER_LEASE_SECONDS=30`,
  `AI_WORKER_RETRY_SECONDS=2`, `AI_WORKER_MAX_ATTEMPTS=3`,
  `ASK_RATE_LIMIT_REQUESTS=10`, `ASK_RATE_LIMIT_WINDOW_SECONDS=60`,
  `ASK_MAX_QUESTION_LENGTH=500`. With `GEMINI_API_KEY` empty, exhausted/cooldown
  active, or provider failure, `ai-worker` and Ask persist/return labelled
  deterministic fallbacks; a real key with remaining quota is required for live
  Gemini output.
- Tests use a separate PostgreSQL database (`krikbuzz_test` on port 55432) and
  Redis database 15; the test suite creates the database, runs Alembic migrations
  and truncates/flushes state between tests (including `ai_jobs`,
  `ai_commentary` and `innings_summaries`). They never touch the `krikbuzz`
  development database data. WebSocket tests run a real Uvicorn server on an
  ephemeral localhost port with the `websockets` client.

## 18. Verification summary (final submission verification 2026-12-26; earlier phases retained)

- **Final submission verification (measured 2026-12-26):** backend suite
  **326 passed** (`pytest -q`, 34 third-party deprecation warnings, 286.36 s)
  against real PostgreSQL 16 and Redis 7; Ruff check clean, Ruff format clean
  for **90 files**, mypy clean in **66 source files**. Frontend typecheck/lint
  clean; **71 passed** in **11 files**; production build succeeds (146 modules).
  All seven Docker containers healthy; `/api/health` via Nginx →
  `{"status":"ok"}`; `/api/health/ready` → database/redis `ok`; live end-to-end
  verification script through Nginx **53/53 checks passed** (auth/roles, simulate,
  match/balls/scorecard/stats, WebSocket live ball + commentary, reconnect
  replay + new live ball, close codes, prediction submit/duplicate/settle points
  and public leaderboard, chat validation and fail-closed quota path, Ask
  supported/refusal/bounds, commentary/summaries labels, logout revocation).
  Live chat evidence: one upstream Gemini 429 logged as daily quota exhausted
  (`pausing requests for 11295s`), first POST `503` fixed detail, second POST
  cooldown-skipped with no upstream call and same `503`, zero chat rows/outbox
  chat events; smoke script exited `1` with daily-quota provider error. Local DB
  held 6 real persisted `provider="gemini"` commentary rows
  (`gemini-3.6-flash`, 24 and 26 Dec 2026) before exhaustion. Full report:
  `docs/FINAL_SUBMISSION_VERIFICATION.md`.
- **Honest current limitations (2026-12-26):** live accepted/rejected Gemini chat
  verdicts could not be verified while Free Tier daily quota (20 RPD) is
  exhausted; quota-aware parser/retry/cooldown and accepted/rejected/`503` paths
  are covered by mocked-transport tests. Cooldown state is process-local (max 64
  entries, default 60 s, capped 24 h, separate per process, reset on restart).
  Real Gemini summaries and Ask answers were not observed before exhaustion.
  Phases 6–8 (including production deployment independent of the developer's
  machine, HTTPS/WSS and managed infrastructure) are **not implemented**; the
  stack currently runs locally via Docker Compose only.
- **Retained Phase 5 verification (measured 2026-12-23):** backend suite
  **277 passed** against real PostgreSQL 16 and Redis 7 (203 existing through
  Phase 4 + 74 Phase 5 tests); Ruff check clean, Ruff format clean for 95 files,
  mypy clean in 66 source files; frontend **71 passed** in **11 files**;
  production build succeeds (146 modules).
- 50-client load probe against the rebuilt Docker stack through Nginx (60 s
  window, 2026-12-23): 50/50 connected and ready, 25 persisted deliveries
  (`seq 13741..13765`), 1,300 ball frames, 1,518 lifecycle/non-ball frames;
  **0 missing, 0 duplicates, 0 out-of-order, 0 raw gaps, 0 malformed, 0
  disconnects**; live persistence-to-client latency p50 **0.116 s**, p95
  **0.164 s**, max **0.206 s** (all ≤ 1 s) → **PASS**.
- Docker stack: all **seven** containers healthy; migration `0004_grounded_ai`
  applied by backend entrypoint; live HTTP checks through Nginx reported ALL
  PASS (history order/cursors/labels, Ask auth/validation/refusal/fallback/429);
  live WebSocket checks reported ALL PASS (balls-only handshake replay, live
  commentary frame, tail live-only, live innings summary observed); browser
  verified fallback/refusal/validation Ask states and 100→239 commentary / 20
  summary fallback rows with three grounded highlights per summary.
- Phase 4 retained evidence: real-key Gemini moderation smoke was not executed;
  chat POST fails closed `503` without a key. Phase 3.1 retained evidence:
  50-client 75 s probe 0 loss, two API instances 25/25 zero loss, Redis outage
  replay after reconnect, browser reconnect `Reconnecting` → `Live` without
  gaps; see `docs/PHASE31_TEST_REPORT.md` and
  `docs/PHASE4_FINAL_VERIFICATION.md`.
- Retained Phase 5 honest limitations: at Phase 5 verification time (2026-12-23)
  no Gemini key was available, so live AI output was labelled deterministic
  fallback only; provider error/validation paths are covered by
  mocked-transport tests. AI outbox frames are live-only and recovered via REST;
  worker/provider latency under a real key is not benchmarked; Ask is stateless
  and limited to fixed grounded intents. Current 2026-12-26 key/quota status and
  final submission blockers are recorded at the top of this section and in
  `IMPLEMENTATION_STATUS.md` and `docs/FINAL_SUBMISSION_VERIFICATION.md`.
