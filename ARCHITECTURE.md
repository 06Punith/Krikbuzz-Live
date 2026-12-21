# Krikbuzz Live — Architecture

> Status: **Phase 1 foundation complete** (awaiting developer approval for Phase 2).
> Sections marked _(planned)_ describe the target design that later phases
> implement. Nothing marked planned is claimed as built. See
> `IMPLEMENTATION_STATUS.md` for verified evidence and the phase gate.

## 1. Principles

1. **PostgreSQL is the source of truth.** Scores, ball history, predictions, chat,
   AI results, and outbox events live in PostgreSQL. Redis is a distribution and
   coordination layer, never durable storage.
2. **Persist before publish.** A delivery, its score projection updates, its outbox
   event, and follow-up jobs commit in one transaction. No fan sees data that could
   disappear after a crash.
3. **Replay over trust.** Realtime clients can always recover with
   `GET /api/matches/:id/balls?since=N`; WebSocket is an optimization, not the record.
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
    SIM[Simulator worker<br/>leader lease]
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

### Request/data paths

- **Write path:** simulator → PostgreSQL transaction (ball + projection + outbox +
  AI job + prediction lock state) → outbox publisher → Redis channel → every API
  instance → WebSockets.
- **Read path:** SPA → REST for snapshots/history; WebSocket for live deltas.
- **Reconnect path:** WebSocket subscribe → buffer → REST replay after `since` →
  drain → de-duplicate → live.
- **AI path:** persisted job → separate worker → provider call with retries →
  persisted result → realtime event. Failures produce deterministic factual
  fallbacks explicitly marked as such.

## 3. Repository layout

```
backend/
  app/
    api/routes/       HTTP endpoints (health, auth, matches, predictions, chat, ai, admin)
    core/             config, security, rate limiting, logging
    db/               engine/session, Redis client, models
    schemas/          Pydantic v2 request/response contracts
    services/         domain logic (auth, cricket, predictions, chat, AI retrieval)
    realtime/         WebSocket hub, replay, outbox publisher (Phase 3)
    simulator/        cricket outcome generator + leader lease (Phase 2)
    workers/          simulator and AI worker entrypoints
    ai/               provider interface, Gemini adapter, prompts, guards
    middleware/       request id, security headers
    utils/
  migrations/         Alembic revisions (committed)
  tests/              integration-first Pytest suite
frontend/
  src/{app,components,pages,layouts,hooks,services,store,types,utils,styles}
scripts/              seed_admin.py, websocket_load_test.py
docs/                 protocol notes, test reports, deployment notes
```

## 4. Current implementation (Phase 1)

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
- `GET /api/matches` returns the honest empty list `[]` until Phase 2 persists
  matches.
- React/Vite/TypeScript/Tailwind shell with dark broadcast design, landing page
  bound to `/api/matches` (loading, error, honest empty state and match-card
  rendering), login/signup forms, session persistence via Zustand, TanStack Query
  and typed API services, API-revalidated admin route guard and protected admin
  overview page. Features on the landing page are labelled as a phase roadmap,
  never as shipped functionality.
- Nginx production frontend image: SPA fallback, `/api` and `/ws` proxy to the
  backend service, `/healthz`, gzip, CSP and security headers, immutable hashed
  assets.
- Isolated Docker Compose project `krikbuzz-live` (dedicated containers, network
  `krikbuzz-live-net`, volumes `krikbuzz-live-pgdata` / `krikbuzz-live-redisdata`,
  host ports 55432/56379/8000/5173) with backend entrypoint running Alembic.
  `simulator` and `ai-worker` are defined under profile `workers` for Phase 2/5
  but their commands do not exist yet.

Not yet implemented: cricket engine, simulator, WebSockets, predictions, chat, AI,
PWA, push, voice. See `IMPLEMENTATION_STATUS.md`.

## 5. Data model

### Implemented

`users`

| column | type | notes |
|---|---|---|
| id | uuid PK | generated server-side |
| email | varchar(320) | stored lowercase, **unique** |
| name | varchar(80) | display name |
| password_hash | varchar(255) | Argon2id |
| role | varchar(16) | `fan` or `admin`, CHECK constraint, default `fan` |
| is_active | boolean | revoked accounts fail auth |
| created_at / updated_at | timestamptz | UTC, server defaults |

### Planned tables

`matches`, `match_cycles`, `innings`, `balls`, `predictions`,
`prediction_scores`, `chat_messages`, `outbox_events`, `ai_commentary`, `ai_jobs`,
`innings_summaries`, `push_subscriptions`.

Key constraints planned:

- `balls.seq` globally unique, monotonically increasing, **never reset**.
- `(match_id, cycle, innings, over_number, ball_in_over, delivery_index)` unique to
  make delivery insertion idempotent.
- One prediction per `(user_id, match_id, cycle, innings, over_number)`.
- One scoring row per prediction (`prediction_id` unique).
- One commentary row per ball (`ball_id` unique).
- One innings summary per innings.
- Unique outbox event per ball; index on unpublished events.
- All timestamps `timestamptz` in UTC.

Score projections are stored on `innings`/`match_cycles` for fast reads but every
displayed statistic must be reproducible by replaying `balls`. A future verification
test will recompute scorecards from raw deliveries and compare.

## 6. Sequence strategy

- `balls.seq` comes from a PostgreSQL sequence (`BIGINT`), never from Redis and never
  reset between match cycles. `demo` keeps its id while cycles increment.
- The unique sequence is assigned inside the same transaction that inserts the ball
  and outbox event.
- Outbox rows carry the same `seq`. The publisher orders by `seq` and publishes
  events for a match in order; consumers and clients tolerate duplicates.
- Clients track `lastSeq` and ignore any event with `seq <= lastSeq`. A detected gap
  triggers REST replay; the WebSocket is not trusted to be complete.
- Global ordering (not per-match) is intentional: it gives one monotonic cursor for
  replay and outbox auditing. Per-match filtering happens in queries.

## 7. Transactional outbox and realtime delivery _(planned, Phase 3)_

```mermaid
sequenceDiagram
  participant S as Simulator (leader)
  participant DB as PostgreSQL
  participant P as Outbox publisher
  participant R as Redis Pub/Sub
  participant A as API instance A
  participant B as API instance B
  participant C as Fan WebSocket

  S->>DB: BEGIN; insert ball(seq); update score; insert outbox(seq); COMMIT
  P->>DB: SELECT unpublished ORDER BY seq FOR UPDATE SKIP LOCKED
  P->>R: PUBLISH match:{id} event
  P->>DB: mark published
  R-->>A: event
  R-->>B: event
  A-->>C: {"type":"ball","seq":N,...}
```

- The outbox publisher runs as its own worker; it may batch, but per-match order is
  preserved. Publishing is at-least-once; idempotency is at the client and consumer.
- Redis Pub/Sub is fire-and-forget. If a fan is disconnected or an instance misses
  an event, PostgreSQL replay repairs it.
- Slow clients: bounded per-connection queue; if the queue overflows, the server
  closes the socket with a retryable code and the client reconnects with `since`.

### WebSocket reconnect algorithm (contract)

1. Client opens `/ws?matchId=<id>&since=<lastSeq>` (optional JWT for identity).
2. Server validates match/params; optional token authentication.
3. Server subscribes to the Redis live channel and **confirms** the subscription.
4. Server buffers live events received during catch-up.
5. Server queries persisted balls with `seq > since` in ascending order.
6. Server sends those balls in order (batched if large).
7. Server drains the buffer, skipping `seq <= lastSent`.
8. Server switches to live streaming; duplicates are ignored by the client too.

The replay query is never started before the live subscription exists, which closes
the race between "read history" and "start live". Tests will inject deliveries during
catch-up to prove no gap or duplicate.

## 8. Simulator _(planned, Phase 2)_

- T20 match, two realistic rosters, match id exactly `demo`.
- Produces a delivery at least every 3 seconds (target ~2.5s) regardless of fans.
- Legal-ball/extra rules, strike rotation, over and innings completion, wickets,
  new cycle when both innings finish. Older cycles persist.
- Each delivery commits ball + projection + outbox + jobs atomically.
- Redis lease (`SET key token NX PX ttl`) renewed by the leader; a fencing token is
  checked in the write transaction so a paused old leader cannot double-write.
- Recovery: on startup, resume from persisted match state; if the lease is lost,
  stop writing and retry acquisition with backoff.

## 9. Cricket engine _(planned, Phase 2)_

- Delivery types: dot, 1/2/3, four, six, wide, no-ball, bye, leg-bye, wicket,
  run-out, and other valid dismissals.
- Wides and no-balls are illegal deliveries (no ball-count increment); byes and
  leg-byes are legal. Extras count to the team total; batter runs stay separate.
- Over display uses `completedOvers.balls` (e.g. `5.1`), never decimal tenths.
- Run rate uses legal balls only: `runs / (legal_balls / 6)`.
- Strike rotation from odd batter runs and end-of-over swap; new batter takes the
  correct end after a dismissal; run-outs handle the dismissed end explicitly.
- Scorecards: batting (runs, balls, fours, sixes, SR, dismissal), bowling (overs,
  maidens, runs, wickets, economy), extras breakdown, fall of wickets.
- Concurrency: innings row locked (`SELECT ... FOR UPDATE`) for scoring writes;
  unique delivery key prevents duplicate application under retries.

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

## 11. Chat and moderation _(planned, Phase 4–5)_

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
  are rejected. Admin routes use a dedicated dependency; simulation is admin-only.
- Signup always creates `fan`; a submitted `role` is ignored (tested).
- Pydantic validation on every input; SQLAlchemy parameterized queries only.
- CORS allow-list, security headers, request IDs, bounded body sizes, rate limits.
- Login uses a dummy Argon2 verification for unknown emails to reduce timing leaks.
- Frontend renders text through React escaping; no `dangerouslySetInnerHTML`.
- Secrets only via environment; `.env*` ignored; admin bootstrap reads env and
  prints no credentials.
- The frontend route guard revalidates `/api/auth/me` and redirects non-admins,
  but this is UX only; every admin API endpoint enforces the database role.
- Phase 1 auth rate limiting fails open if Redis is unavailable (availability
  choice for login/signup). Future chat rate limiting and moderation must fail
  closed as specified.

Known trade-off: the SPA stores the access token in `localStorage` to satisfy the
token-in-JSON API contract. This is XSS-exposed; mitigations are a strict CSP,
React escaping, short token lifetime, and logout revocation. A production hardening
step would use an HttpOnly cookie/BFF while keeping the contract response.

## 14. Deployment _(Phase 1 local stack ready; production is Phase 8)_

- Docker Compose project `krikbuzz-live`: PostgreSQL 16, Redis 7, backend
  (`Dockerfile.backend`, Alembic on start), frontend (Nginx multi-stage image).
  All four have health checks. Compose project name, containers, bridge network
  and named volumes are unique so the stack is isolated from other local Docker
  projects.
- Nginx serves the SPA and proxies `/api` and `/ws` to the backend, giving
  same-origin requests; it adds CSP/security headers and SPA fallback, and exposes
  `/healthz` for the container health check.
- Local host ports are isolated (`55432` PostgreSQL, `56379` Redis, `8000` API,
  `5173` web) and configurable through `.env`, so the project does not collide
  with other local databases.
- `simulator` and `ai-worker` Compose services are defined under profile
  `workers` for Phase 2/5 and are not started in the default stack.
- Production requires external managed PostgreSQL/Redis (or durable volumes), a
  strong `SECRET_KEY`, explicit CORS origins, HTTPS/WSS termination and
  long-running workers. No paid resource will be provisioned without developer
  approval.

## 15. Scaling to 100,000 users

- Stateless API instances behind a load balancer; WebSocket connections distributed
  across instances with sticky-free Redis fan-out.
- One Redis channel per match; each instance subscribes once and fans out locally.
  At very high fan counts, shard channels by match and use dedicated pub/sub nodes.
- PostgreSQL: index `balls(match_id, seq)`; partition large ball/outbox tables by
  cycle if needed; read replicas for history; score projections avoid full scans.
- Outbox publisher uses `FOR UPDATE SKIP LOCKED` so multiple publishers can drain
  safely while preserving per-match order via partition keys.
- Rate limits and leases live in Redis; keys are namespaced and TTL-bound.
- AI work is decoupled and rate-limited; commentary backlog must never affect ball
  delivery. AI workers scale horizontally with idempotent jobs.
- Slow WebSocket clients are disconnected and recover via replay; per-connection
  queues are bounded.
- Bottlenecks to watch: Redis Pub/Sub fan-out bandwidth, PostgreSQL write rate for
  deliveries (low for cricket), outbox drain latency, and AI provider quotas.

## 16. Trade-offs

| Decision | Benefit | Cost |
|---|---|---|
| Global `seq` for all matches | one replay cursor, simple outbox | per-match filters needed; gaps across matches are normal |
| PostgreSQL projections + raw balls | fast reads, auditable source | projection code must stay consistent (verified by replay tests) |
| Redis Pub/Sub (not Streams) | simple, low latency, matches requirement | no durability; PostgreSQL replay is mandatory |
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
- Frontend container: `krikbuzz-live-frontend-1` on `http://localhost:5173`
  (Nginx serving the production SPA and proxying `/api` and `/ws`).
- Local dev (outside app containers): Vite on `http://localhost:5173` proxies
  `/api` and `/ws` to `http://127.0.0.1:8000`; FastAPI/Uvicorn runs locally with
  `backend/.venv`.
- Tests use a separate PostgreSQL database (`krikbuzz_test` on port 55432) and
  Redis database 15; the test suite creates the database, runs Alembic migrations
  and flushes state between tests.
