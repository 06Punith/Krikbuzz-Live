# Krikbuzz Live — Implementation Status

Last updated: **2026-12-21**
Current phase: **Phase 1 complete — awaiting explicit developer approval for Phase 2**
Repository branch: `main` (Phase 1 baseline commit created after verification; see `git log`).

This file is the honest source of truth for what is implemented, how it was
verified, and what is still missing. Nothing in later phases is started before
the developer explicitly approves it.

## Phase roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository hygiene, architecture and status docs, environment template, isolated Docker infrastructure (PostgreSQL + Redis), dependency manifests | **Complete** |
| **1** | FastAPI foundation, health, auth (signup/login/me/logout), Argon2id + JWT, PostgreSQL-backed server-side roles, Redis rate limiting, admin bootstrap + overview, React/Vite/Tailwind shell, auth pages, protected admin console, Nginx frontend image, tests and Docker full stack | **Complete** |
| **2** | Cricket engine and T20 match/innings/ball model, deterministic rule correctness, autonomous `demo` simulator with Redis leader lease/fencing, admin-only `POST /api/matches/:id/simulate`, persisted matches + ball history read endpoint | **Not started — needs approval** |
| **3** | Transactional outbox worker, Redis Pub/Sub fan-out, WebSocket hub with subscribe → buffer → replay → drain → live ordering and client de-duplication, outbox/worker idempotency tests | **Not started — needs approval** |
| **4** | Over predictions (one lock per fan per over), exactly-once over settlement, live leaderboard API + UI, realtime leaderboard refresh | **Not started — needs approval** |
| **5** | Moderated fan chat (fail-closed moderation), Redis sliding-window chat limiter, grounded AI commentary + Ask the Match + innings summaries with deterministic labelled fallbacks, async AI workers | **Not started — needs approval** |
| **6** | PWA install/service worker, Web Push (VAPID), voice input and remaining competition bonus UX | **Not started — needs approval** |
| **7** | Verification hardening: replay-race tests, restart recovery tests, `websocket_load_test.py` / scaling checks, accessibility and security review, performance measurements (only real measured results recorded) | **Not started — needs approval** |
| **8** | Production deployment independent of the developer's machine, HTTPS/WSS, managed/persistent PostgreSQL + Redis, external AI secret management, final submission docs | **Not started — needs approval** |

> **Gate:** Phase 2 work does not begin until the developer explicitly approves
> it after reviewing this Phase 1 report.

## Phase 0 — verified foundation

- Git repository preserved; no history rewritten; `main` had no prior commits.
- `.gitignore` excludes `.env*` (except `.env.example`), keys, virtualenvs,
  caches, `node_modules`, build output and logs.
- Local root `.env` generated with a random strong `SECRET_KEY`; never printed
  or committed. `.env.example` contains placeholders only and is excluded from
  Docker build contexts via `.dockerignore`.
- Isolated Docker Compose stack:
  - project name `krikbuzz-live`; containers `krikbuzz-live-{db,redis,backend,frontend}-1`;
  - network `krikbuzz-live-net`;
  - volumes `krikbuzz-live-pgdata`, `krikbuzz-live-redisdata`;
  - host ports: PostgreSQL `55432`, Redis `56379`, API `8000`, web `5173`.
  - Unrelated local Docker stacks on ports `5432`/`5433` were never touched.
- `simulator` and `ai-worker` services exist only under Compose profile
  `workers` as placeholders for later phases; their commands are not implemented.

## Phase 1 — verified implementation

### Backend (FastAPI)

- App factory `app.main:create_app`, lifespan startup config validation and
  dependency probes, `/api` prefix, OpenAPI at `/docs`.
- Request-ID middleware and security headers middleware.
- `GET /api/health` returns exactly `{"status":"ok"}`.
- `GET /api/health/ready` probes PostgreSQL and Redis.
- Alembic migration `0001_users` creates `users` with UUID primary key, unique
  lowercase email index, role CHECK (`fan`/`admin`), active flag and UTC
  timestamps. Container entrypoint runs `alembic upgrade head`.
- Auth:
  - Argon2id hashing (`pwdlib`);
  - JWT HS256 access tokens with `sub`, `role`, `type="access"`, `jti`, `iat`,
    `exp`, `iss`, `aud`; PyJWT validation of signature, expiry, issuer, audience;
  - `POST /api/auth/signup`: always creates a `fan`; submitted `role` ignored
    (`extra="ignore"`); duplicate email `409`; password policy enforced;
  - `POST /api/auth/login`: generic `401` on invalid credentials; dummy Argon2
    verification for unknown emails;
  - `GET /api/auth/me`: public profile from database;
  - `POST /api/auth/logout`: `204`, revokes token `jti` in Redis until expiry;
    returns `503` if revocation cannot be persisted (fail-closed).
- Authorization: bearer token verification followed by PostgreSQL `User` reload
  on every authenticated request; inactive users rejected `401`; DB role is
  authoritative; `require_admin` returns `403` for fans; forged token role claims
  have no effect.
- Rate limiting: atomic Redis Lua sliding window, separate namespaces for signup
  and login, `429` with numeric `Retry-After`; limiter fails open for auth when
  Redis is unavailable (documented; chat will use fail-closed later).
- Admin:
  - `GET /api/admin/overview` (admin only) returns live role totals,
    environment and server UTC time;
  - `scripts/seed_admin.py` validates `ADMIN_EMAIL`, enforces a 12-character
    minimum admin password plus password policy, atomically upserts/promotes
    admin, rotates password on rerun, prints no credentials.
- `GET /api/matches` is wired to the real backend and returns the honest empty
  list `[]` until Phase 2 persists matches.

### Frontend (React + Vite + TypeScript + Tailwind v4)

- Premium dark broadcast theme with lime accent, Barlow Condensed display type
  and self-hosted Inter body font (bundled by Vite, no external font requests).
- Pages/routes:
  - `/` landing with real `/api/matches` query (loading skeletons, retryable
    error, honest empty state, real match card rendering when data exists);
    features section explicitly labelled as a phase roadmap with per-feature
    phase numbers rather than claiming unbuilt functionality;
  - `/login` and `/signup` forms with client validation, server field errors,
    loading states, 401/409/429 handling (including `Retry-After` seconds),
    password visibility toggle and accessible labels/error associations;
  - `/admin` protected admin overview reading live `/api/admin/overview`
    counts, server time and environment; shows a clear "next phase" note for
    simulator controls instead of fake buttons;
  - `404` page; skip link; keyboard-visible focus styles; reduced-motion CSS.
- Session: Zustand persisted store (`krikbuzz.auth.v1`) with token + public user;
  TanStack Query revalidates `/api/auth/me` on load; API `401` clears session;
  logout calls server then clears cached queries.
- Admin guard re-checks `/api/auth/me` with the API and trusts only the returned
  role (verified by test where stored profile is forged as admin); real
  authorization remains server-side on every admin endpoint.
- Typed API client (`ApiError` with field errors + `Retry-After`) and strict
  TypeScript (no `any`).
- Production build served by Nginx (`frontend/nginx.conf`): SPA fallback,
  `/api/` and `/ws` proxy to `backend:8000`, `/healthz`, gzip, CSP and security
  headers, no-cache HTML, immutable hashed assets via `expires`.

### Tests and evidence

All commands run locally against the isolated stack on 2026-12-21.

**Backend**

- `backend/.venv/Scripts/python.exe -m pytest -q` → **47 passed** in 24.22s.
  Coverage areas: health contract, signup/login/logout/me, password policy,
  duplicate signup, invalid credentials, forged/tampered/expired/missing tokens,
  role escalation attempts, admin-only boundaries, inactive users, logout
  revocation incl. Redis failure fail-closed, rate-limit 429/Retry-After,
  input validation/security headers, admin seed script success/rotation/rejection.
- Real services used by tests: PostgreSQL database `krikbuzz_test` created and
  migrated via Alembic on `localhost:55432`; Redis database 15 on
  `localhost:56379`. Tables truncated and Redis DB flushed between tests.
- `ruff check app tests ../scripts/seed_admin.py` → clean.
- `ruff format --check app tests ../scripts/seed_admin.py` → 42 files already
  formatted.
- `mypy app --ignore-missing-imports` → success, no issues in 32 source files.
- Manual running-server smoke: health/readiness JSON verified; signup with forged
  `role="admin"` returned `fan`; admin endpoint returned `403` for fan; logout
  revoked token (`401` afterward); seeded admin logged in and `/api/admin/overview`
  returned live database counts.

**Frontend**

- `npm run typecheck` (`tsc -b`) → clean.
- `npm run lint` (ESLint) → clean, 0 warnings.
- `npm test` (Vitest 5.1.2, jsdom, Testing Library) → **11 passed** across 3 files:
  - landing empty state from mocked real request, match card rendering, retryable
    network error state;
  - signup validation before network, successful signup persists token and opens
    match centre without sending a role field, invalid login message, 429
    Retry-After message;
  - admin signed-out redirect, forged stored admin overridden by server fan role,
    verified admin overview counts/header, error + retry state.
- `npm run build` → production build succeeds (125 modules; JS ~358 kB raw /
  ~111 kB gzip, CSS ~54 kB raw / ~9.5 kB gzip, fonts self-hosted).
- `npm audit` → 0 known vulnerabilities (after upgrading dev test runner to
  Vitest 5.1.2, resolving prior transitive dev advisories).

**Docker and edge verification**

- `docker compose build backend frontend` → both images built successfully.
- `docker compose up -d backend frontend` with db + redis → all four services
  `healthy`.
- Through Nginx on `http://127.0.0.1:5173`:
  - `/healthz` → `ok`;
  - `/api/health` → exact `{"status":"ok"}`;
  - `/api/matches` → `[]`;
  - `/`, `/login`, `/admin` → `200` SPA HTML fallback;
  - CSP, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` present
    on HTML; hashed JS asset served with `max-age=31536000` and security headers;
  - full browser flows verified in Chromium against the Nginx container:
    signup through the form → redirect to landing with persisted session and
    visible fan header, sign-out, visiting `/admin` signed-out → redirect to
    `/login`, admin login → `/admin` console rendering live counts
    (4 total / 2 fans / 2 admins at verification time, including disposable local
    smoke accounts) and environment `local`.

### Unverified / known limitations (honest notes)

- No automated browser end-to-end suite yet; UI flows above were manually
  verified in the in-app Chromium browser and covered by component tests.
- No production environment or HTTPS/WSS setup yet; local Nginx serves HTTP only.
- No CI workflow yet; all checks were run locally as listed above.
- No load, chaos/restart or long-running soak tests yet (Phase 7).
- Access tokens live in `localStorage` to satisfy the token-in-JSON contract;
  XSS trade-off documented in `ARCHITECTURE.md` §13.
- No refresh-token flow; expired access token requires login again.
- The storage/rate-limit revocation check is fail-closed; auth rate limiter is
  fail-open when Redis is unavailable (only affects availability of throttling).
- Local verification left disposable smoke accounts in the local Docker
  PostgreSQL volume (fan `smoke-*`/`browser-fan-*`, admin `admin-smoke@krikbuzz.dev`,
  `admin-ui@krikbuzz.dev`). They are local-only, not in Git, and do not affect
  tests (which use a separate test database). Use `docker compose down -v` to
  reset local data if desired.
- `simulator`/`ai-worker` Compose profile entries are placeholders for later
  phases and must not be started yet.

## Next move — Phase 2 approval required

Planned Phase 2 scope (not started): T20 cricket engine with correct legal-ball
and extra/dismissal rules, strike rotation and scorecards; persisted matches,
innings, balls with global never-reset `seq`; autonomous `demo` simulator under
a renewable Redis leader lease with fencing; admin-only simulate control;
`GET /api/matches/:id/balls?since=` backed by persisted rows; integration tests
and real persisted match data on the landing page.

**Awaiting explicit developer approval before writing any Phase 2 code.**
