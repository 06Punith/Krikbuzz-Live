# Krikbuzz Live — Evaluator Demo Guide

Last verified: **27 Dec 2026**. This guide covers the reliable local demo
sequence, expected results and backups when the external AI API is unavailable
or rate-limited. Measured evidence is in
[`docs/FINAL_SUBMISSION_VERIFICATION.md`](docs/FINAL_SUBMISSION_VERIFICATION.md).

> **Current AI status (27 Dec 2026):** the app supports **Gemini** (default) and
> optional **Groq** (`AI_PROVIDER=groq`, verified model `allam-2-7b`). In the
> verified local configuration, root `.env` selects Groq: benign/abusive chat
> moderation works live, Ask uses Groq when the key's rate limit allows, and
> `ai-worker` defaults to deterministic fallback (`AI_WORKER_AI_PROVIDER=gemini`
> with no key) so ~24 worker calls/min do not exhaust the free-tier Groq RPM
> shared with chat/Ask. If the provider is missing, rate-limited or errors,
> **Fan Chat POST fails closed `503`** (never accepts unmoderated text) and
> **commentary/summaries/Ask settle as clearly labelled deterministic fallback**.
> Everything else (live scores, predictions, leaderboard, WebSocket) is
> unaffected. No default test credentials are shipped: sign up a fan at
> `/signup` or seed an admin as shown below. Production deployment is not yet
> available (see README/verification doc).

## 1. Start the stack (PowerShell, repository root)

Prerequisites: Docker Desktop running; ports `5173`, `8000`, `55432`, `56379`
free; PowerShell. No secret values are printed by any command below.

```powershell
# First time only: create local env from the template
Copy-Item .env.example .env
# Edit .env and set a strong SECRET_KEY:
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
# Optional live AI (choose one): GEMINI_API_KEY=<key> with AI_PROVIDER=gemini
# (default), or AI_PROVIDER=groq with GROQ_API_KEY=<key> (model allam-2-7b).
# Keep ai-worker isolation defaults unless you have Groq quota for the worker.
# Never commit .env.

docker compose up -d --build
docker compose ps
Invoke-RestMethod http://127.0.0.1:5173/api/health
Invoke-RestMethod http://127.0.0.1:5173/api/health/ready
```

Expected: all seven services (`db`, `redis`, `backend`, `frontend`, `simulator`,
`outbox`, `ai-worker`) show `healthy`; `/api/health` returns exactly
`{"status":"ok"}`; `/api/health/ready` returns database and Redis `ok`.
The simulator starts automatically and persists one `demo` delivery roughly
every 2.5 s; the landing page and match centre read persisted PostgreSQL data.

Optional admin setup (fresh database; needs backend virtualenv dependencies as in
`README.md`):

```powershell
$env:ADMIN_EMAIL = "admin@yourdomain.com"
$env:ADMIN_PASSWORD = "<at least 12 chars with a letter and a number>"
$env:ADMIN_NAME = "Match Administrator"
.\backend\.venv\Scripts\python.exe .\scripts\seed_admin.py
```

Do not use example credentials in a public deployment. Skip this step if only
the match centre/fan features are being demonstrated.

Open:

- Web app: <http://localhost:5173>
- Match centre: <http://localhost:5173/matches/demo>
- API docs: <http://localhost:8000/docs>
- Readiness: <http://localhost:8000/api/health/ready>

## 2. Suggested evaluator demo sequence

| Step | Action | Expected result |
|---|---|---|
| 1 | Open `/` | Real persisted `demo` match appears with fictional teams/scores; score updates as the simulator writes. No fabricated matches. |
| 2 | Open `/matches/demo` | Connection indicator reaches `LIVE` after `stream_ready`; scoreboard, ball-by-ball feed, commentary and innings summaries update live. Ball commentary is labelled `AI · Gemini` only for genuine Gemini rows, otherwise `DETERMINISTIC FALLBACK`. |
| 3 | Reconnect demo: in DevTools toggle Network offline for ~5 s then online, or run `docker compose restart backend` while the page stays open | Indicator shows reconnecting/offline; on recovery it replays missed balls from `since`, returns to `LIVE`, shows no gap alert, and re-fetches commentary/summaries/chat/leaderboard from REST. |
| 4 | Sign up as a new fan on `/signup` | Account created with server-side role `fan`; any submitted admin role is ignored; redirected to app. Visiting `/admin` is denied for a fan. |
| 5 | On `/matches/demo`, use **Predictions** | Only the next upcoming over is open. Pick `0-5`, `6-10` or `11+`, submit → `pending`/submitted state; resubmitting the same over returns conflict/refresh notice. When the over completes, settlement reveals actual bucket and points: exact `10`, adjacent `3`, otherwise `0` (extras included). Leaderboard updates live with the fan's points/rank. |
| 6 | Fan Chat — benign message | **With a valid Gemini key/quota:** sanitized benign cricket message is accepted, persisted, broadcast live via WS, and appears in public history. **With no key or exhausted quota:** POST returns `503` with fixed message `"Chat moderation is temporarily unavailable. Please try again later."`; message is not saved or broadcast and history is unchanged (correct fail-closed behaviour). |
| 7 | Fan Chat — abusive/harassment message | **With a valid Gemini key/quota:** rejected (`422` inline error), not persisted or broadcast. **Without usable quota:** same fail-closed `503` as step 6 (never silently accepted). |
| 8 | Ask the Match — supported question (e.g. "What is the current score?") | Signed-in fan receives a grounded answer from persisted facts (`intent=score`), labelled Gemini when real output is valid or labelled deterministic fallback otherwise. Empty question shows inline validation with no API call. |
| 9 | Ask the Match — out-of-scope question (e.g. "Who will win the next election?") | Fixed refusal (`refused=true`), not an invented answer. |
| 10 | Commentary & summaries panel | Persisted rows load in documented order; summaries show exactly three grounded highlights; labels honestly distinguish `provider="gemini"` from `provider="fallback"`/`is_fallback=true`. While quota is exhausted, new rows settle as fallback. |
| 11 | Admin (if seeded) — sign in and open `/admin` | Live user/role counts and environment/time from `/api/admin/overview`. Trigger `POST /api/matches/demo/simulate` (`{"count": 1}`) → new delivery appears in match feed within a few seconds. Fan token receives `403`; unauthenticated `401`. |
| 12 | Logout and revisit a protected page | Token is revoked in Redis; `/api/auth/me` and predictions return `401`; user must sign in again. |

## 3. External-API failure backups

The app is designed to degrade truthfully without Gemini; never bypass
moderation, inject a fake provider in production, or label fallback text as AI.

| Failure | Observed behaviour | Demo backup |
|---|---|---|
| `GEMINI_API_KEY` empty/unset | Chat POST returns fixed `503` before any network call; history stays intact. `ai-worker` and Ask settle as deterministic factual fallback (`provider="fallback"`, `is_fallback=true`, `model=null`). | Demo live scores, predictions, leaderboard, chat fail-closed message, Ask fallback/refusal, commentary/summary fallback and admin flows. Explain fail-closed design. |
| Gemini daily (RPD) quota exhausted (`429`, `QuotaFailure` per-day/daily) | First call makes one upstream request, logs safe status/cooldown, **does not retry**, starts bounded cooldown (`RetryInfo` delay capped 24 h, default 60 s if missing/malformed). Later chat POSTs skip Gemini and return the same fixed `503`; nothing persisted/broadcast. Grounded AI/Ask skip upstream during cooldown and use labelled fallback. Cooldown is per process (`backend`/`ai-worker`) and resets on restart. | Show the fixed `503` and unchanged history as intentional fail-closed; demo grounded Ask/commentary with explicit `DETERMINISTIC FALLBACK` label. Retest real verdicts after quota reset or with another key/project that has quota. Current reset estimate ≈13:30 IST / 08:00 UTC on 26 Dec 2026. |
| Temporary rate limit (RPM/TPM `429`) or transport/timeout/HTTP 500/502/503/504 | Bounded retries/backoff up to `GEMINI_MAX_RETRIES`; if still failing, chat fails closed `503` and grounded AI uses fallback. No immediate infinite retry. | Same as above; capture backend/ai-worker logs showing attempt counts and safe messages only (no prompts/keys). |
| Malformed/missing JSON error body or malformed model output | Error parsing never crashes; unparseable 429 is treated as temporary (retries, no daily cooldown); invalid moderation output returns `503`; invalid grounded output becomes labelled fallback. | Show fallback labels/503 and explain validator/grounding protections. |
| Redis unavailable | `/api/health/ready` reports Redis failure (`503`); authenticated chat/Ask requests fail closed `503` with `"Authentication service is temporarily unavailable."` (token revocation check runs before handlers); chat/Ask limiters and logout revocation also fail closed; WebSocket closes `1011` and UI reconnects with backoff once Redis returns. Auth rate limiting fails open by design (documented). | Restart Redis (`docker compose restart redis` or `docker compose start redis`) and let clients reconnect; readiness recovers, new WebSocket receives `stream_ready` + live balls, and PostgreSQL persistence remains authoritative. |
| PostgreSQL unavailable | Readiness fails; writes/reads cannot proceed. No in-memory fake scores are shown. | Restart `db`/stack (`docker compose up -d`); volumes preserve data. Do not delete volumes unless intentionally resetting local data. |
| Gemini key with quota available | Real verdicts and grounded output work; labels reflect `gemini`. | Retest first with `scripts/moderation_smoke.py`, then one benign + one abusive signed-in chat POST and a fresh Ask/commentary row. |

Note: chat rate limiting runs before moderation (5 attempts per user per rolling
10 s). Repeated failed moderation attempts still consume limiter slots; the 6th
attempt in the window returns `429` with numeric `Retry-After`.

## 4. Verification commands (optional)

```powershell
# Backend (needs Docker db + redis; uses separate krikbuzz_test DB and Redis DB 15)
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m mypy app

# Frontend
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build

# Real Gemini moderation smoke (prints no key or message text)
cd ..
.\backend\.venv\Scripts\python.exe .\scripts\moderation_smoke.py
```

Measured 26 Dec 2026: backend **326 passed**; Ruff check clean; Ruff format 90
files formatted; mypy clean (66 files); frontend **71 passed** in 11 files,
typecheck/lint/build clean; Docker all seven services healthy; live end-to-end
script **53/53 checks passed** plus live Redis interruption drill **9/9 checks
passed**. The real-key smoke script exited `1` with a
structured daily-quota provider error because the Free Tier daily quota was
exhausted; rerun after reset for live verdict verification.

## 5. Troubleshooting

- **Commands fail / Docker unreachable:** start Docker Desktop and wait until
  ready, then rerun `docker compose up -d --build`.
- **Port already in use:** adjust `FRONTEND_PORT`/`BACKEND_PORT` in `.env` only
  if another project conflicts; default isolated ports are `5173`/`8000`.
- **Fresh demo data:** local history is in the Docker volume. A destructive
  reset is `docker compose down -v` (deletes this project's local simulated data
  and disposable verification accounts; never run on production data).
- **Chat always 503:** check whether the key is missing and whether
  `docker compose logs backend ai-worker` shows `daily quota exhausted` or
  `skipped request during daily quota cooldown`. Wait for quota reset or supply
  a key/project with quota; do not disable moderation.
- **UI shows fallback labels:** expected when no provider/key is usable, during
  quota cooldown, or on provider failure. The text is real deterministic output
  from persisted facts, not AI-generated.
