# AGENTS.md — Krikbuzz Live development rules

These rules are binding for every coding session in this repository. Read this file,
`IMPLEMENTATION_STATUS.md`, and `ARCHITECTURE.md` before changing code.

## Mission

Krikbuzz Live is a competition submission for India AI Open Round 2 (Full Stack
Developer — Build): a live cricket match centre with an autonomous simulator,
reliable realtime delivery, predictions, moderated fan chat, and grounded AI.
Deadline: **December 27, 2026, 11:59 PM IST**. The app must remain deployable and
independent of the developer's computer.

## Non-negotiable rules

1. **Inspect before editing.** Preserve existing work and Git history. Never
   force-push, rewrite published history, or backdate commits.
2. **No fabricated functionality or results.** Every screen must use real API
   data. Never invent test results, latency numbers, AI output, scores, or stats.
   If something is unverified, say so in `IMPLEMENTATION_STATUS.md`.
3. **No secrets in Git.** `.env` files, API keys, VAPID private keys, admin
   passwords, and tokens are never committed. Use `.env.example` placeholders.
4. **Test after every significant change.** Run the relevant backend/frontend
   tests, lint, and type checks. Fix failures before moving on.
5. **Phase gates.** Phases 0–8 are defined in `IMPLEMENTATION_STATUS.md`.
   Do not start the next phase until the developer explicitly approves it.
6. **PostgreSQL is the source of truth.** Redis is for distribution, leases, and
   rate limiting only. Anything a fan can see must be reproducible from persisted
   match data.
7. **No fake realtime.** Balls are persisted and outboxed in one transaction
   before publication. The WebSocket path never depends on an LLM.
8. **No SQL from LLMs.** Ask-the-Match uses controlled retrieval functions; the
   model may phrase facts, never query or invent them.
9. **Server-side authorization only.** The frontend never decides privileges.
   Roles are read from the database on every authorized request.
10. **Keep the stack.** React + Vite + TypeScript + Tailwind + TanStack Query +
    Zustand; FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic + PostgreSQL + Redis;
    PyJWT + Argon2; Pytest. Do not add frameworks without a documented reason.

## Architecture invariants (do not regress)

- Match id for the autonomous demo is exactly `demo`.
- `balls.seq` is a **global, never-reset** monotonic sequence. Older cycles remain.
- A ball is inserted, the score projection is updated, the outbox event is
  inserted, and prediction/AI jobs are queued **in one database transaction**.
- Outbox publisher marks events published and publishes to Redis in sequence
  order. Consumers tolerate duplicates; clients de-duplicate by `seq`.
- WebSocket reconnect order is fixed: authenticate → subscribe to live channel →
  buffer → replay from PostgreSQL after `since` → drain buffer → skip `seq <= last`.
- Simulator leadership uses a renewable Redis lease with a fencing token; only the
  leader writes deliveries.
- Prediction scoring is idempotent (unique scoring operation per prediction) and
  happens exactly once when an over completes.
- Chat moderation runs before persistence/broadcast. Moderation infrastructure
  failure returns 503, never silent acceptance.
- AI commentary failures fall back to deterministic factual text and are marked
  `is_fallback=true`; never label fallback text as LLM-generated.

## Required API contract (paths are frozen)

```
GET  /api/health
POST /api/auth/signup
POST /api/auth/login
GET  /api/matches
GET  /api/matches/:id/balls?since=<seq>
WS   /ws?matchId=<id>&since=<seq>
POST /api/matches/:id/predictions
GET  /api/matches/:id/leaderboard
POST /api/matches/:id/chat
POST /api/matches/:id/ask
POST /api/matches/:id/simulate        (admin only)
```

Extra fields are allowed only if backward compatible. `GET /api/health` must
return exactly `{"status":"ok"}`. Ball history returns `{"balls":[...]}` in
ascending `seq`. Every WS delivery has `{"type":"ball","seq":N,...}`.

## Repository layout

```
backend/app/{api,core,db,models,schemas,services,realtime,simulator,workers,ai,middleware,utils}
backend/migrations/          Alembic migrations (always committed)
backend/tests/               Pytest suite (integration-first)
frontend/src/{app,components,pages,layouts,hooks,services,store,types,utils,styles}
scripts/                     seed_admin.py, websocket_load_test.py
docs/                        reports, protocol notes, deployment notes
```

## Commands

```powershell
# Infrastructure (isolated ports; does not touch other local projects)
docker compose up -d db redis

# Backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# Tests (needs db + redis containers)
cd backend
pytest -q

# Frontend
cd frontend
npm install
npm run dev
npm run lint
npm run typecheck
npm test
```

## Definition of done for a phase

- Feature implemented with real persistence and server-side enforcement.
- Automated tests cover happy paths, failure modes, and security boundaries.
- Backend lint (`ruff check`), frontend lint/typecheck, and tests pass locally.
- `IMPLEMENTATION_STATUS.md` updated with honest status and verification evidence.
- Git diff reviewed; no secrets, build artifacts, or dependencies staged.
- Reviewer pass completed; critical/high findings fixed.
- Commit created with a meaningful message; push only after developer approval.

## Style

- Python: async I/O, typed functions, small services, explicit transactions.
- TypeScript: strict mode, no `any` unless justified, typed API responses.
- CSS: design tokens, dark broadcast theme, responsive, keyboard accessible.
- Comments explain *why* (especially concurrency/security decisions), not syntax.
- Prefer clear names and boring, auditable code over clever abstractions.
