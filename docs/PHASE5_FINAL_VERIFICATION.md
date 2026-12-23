# Phase 5 final verification — grounded AI, Ask the Match and innings summaries

Date: **2026-12-23** · Working tree on top of `456ae51` (Phase 4 verified
baseline) · Environment: Windows 11 host, Docker Desktop Compose stack
`krikbuzz-live` (PostgreSQL 16, Redis 7, FastAPI, Nginx, React/Vite, simulator,
outbox and AI workers), and the isolated test database `krikbuzz_test` / Redis
DB 15 used by Pytest.

## Verdict

Every non-key check passed against the real local stack and the real
PostgreSQL/Redis test environment. **Real Gemini grounded-AI verification is
blocked and unverified on this machine because no `GEMINI_API_KEY` or
`GOOGLE_API_KEY` is available anywhere.** No fake key, mock provider or
alternative provider was substituted in the running application, and no real
AI-generated commentary, summary or answer is claimed.

With no key, the production `ai-worker` and Ask endpoint behave exactly as
designed: grounded jobs settle as deterministic factual text labelled
`provider="fallback"` and `is_fallback=true`, unsupported questions receive the
fixed refusal (`refused=true`), and nothing is labelled as Gemini-generated. The
fallback/refusal paths were verified live through the API and browser; real
Gemini calls remain unverified until a key is supplied.

## 1. Gemini key availability

- Host shell environment: `GEMINI_API_KEY` and `GOOGLE_API_KEY` are both absent.
- Repository root `.env`: exists and was inspected by key name only; neither
  Gemini variable is present (0 matching lines). Its values were never printed
  or logged.
- `backend/.env`: does not exist.
- Running `backend` container: `GEMINI_API_KEY` is not set (key lookup false,
  value length 0); `AI_PROVIDER=gemini` and `GEMINI_MODEL=gemini-2.0-flash`.
- `ai-worker` logs showed
  `AI job <id> (commentary) provider fallback (GroundedProviderError)` followed
  by `settled with deterministic fallback`, confirming the missing-key fallback
  path; no Gemini network request was made.
- At a DB snapshot during verification: `alembic_version = 0004_grounded_ai`;
  `ai_jobs = 13,941`, all `completed` (`pending = 0`, `processing = 0`,
  `failed = 0`); `ai_commentary = 13,821`, all `provider = 'fallback'` /
  `is_fallback = true` (`gemini = 0`); `innings_summaries = 120`, all fallback
  with three highlights each; all `13,941` AI outbox rows published. These
  counts continue to grow while the simulator runs.

### Safe real-key configuration for the developer

Do not commit the key or paste it into chat/logs. Use a real Gemini API key
only in the local untracked `.env` or an exported shell variable:

1. Add `GEMINI_API_KEY=<real key>` to the repository-root `.env` (already
   ignored by Git; `.env.example` contains only placeholders). Optionally set
   `GEMINI_MODEL` (default `gemini-2.0-flash`).
2. Recreate the containers so Compose passes the new value through
   `x-backend-env`:
   `docker compose up -d --force-recreate backend ai-worker`.
3. Confirm a new commentary row or summary/Ask response returns
   `provider: "gemini"`, `is_fallback: false` and a non-null `model`, and that
   `/api/matches/demo/commentary`, `/api/matches/demo/summaries` and the match
   centre show the `AI · Gemini` label rather than the fallback label.
4. Optionally rerun `scripts/moderation_smoke.py` with the key exported in the
   shell (chat moderation smoke; prints no key or message text).

## 2. Real Gemini verification matrix

| Requirement | Status on this machine | Evidence |
|---|---|---|
| Grounded Gemini commentary for balls | **Not real-key verified** | Missing-key live path settled as labelled fallback. Provider request/validation/timeout paths covered by mocked-HTTP tests in `backend/tests/test_ai_provider.py`. |
| Grounded Gemini innings summary (three distinct highlights) | **Not real-key verified** | Live summary frame was fallback-labelled with three grounded highlights. Grounding/validation and provider tests cover the Gemini path. |
| Ask the Match supported questions via Gemini | **Not real-key verified** | Live supported question returned grounded deterministic fallback labelled `provider="fallback"`, `is_fallback=true` (no key). |
| Ask the Match unsupported question refusal | **Live verified** | Fixed refusal returned with `refused=true`, `provider="fallback"`, no AI-generated answer claimed. |
| Facts only from persisted PostgreSQL rows; no LLM SQL/tools | **Automated verified** | Controlled retrieval functions build facts from persisted rows; prompt/provider tests inspect requests and reject unsupported numbers/names/URLs/markup/SQL-like output. |
| Missing key / provider failure / invalid output labelled fallback | **Live missing-key verified; failures covered by tests** | Worker logs and DB rows show fallback labels; tests cover provider errors and invalid output settling as fallback without pretending to be AI. |
| Prompt injection / untrusted question handling | **Automated only** | Ask request sanitization/validation and provider prompt framing/validation tests; no real-key model behaviour observed. |

No live Gemini commentary, summary or answer was generated because there was
no key. No real-key verdict is claimed for grounded AI.

## 3. Automated checks

All tests ran against real isolated PostgreSQL 16 (`krikbuzz_test` on port
55432) and Redis 7 DB 15 (port 56379); no mocked database. Provider HTTP
transport tests use mocked HTTP responses only.

| Check | Command | Result |
|---|---|---|
| Backend tests | `backend\.venv\Scripts\python.exe -m pytest -q` | **277 passed** (203 existing through Phase 4 + 74 new collected Phase 5 tests: `test_ai_grounding.py` 20, `test_ai_provider.py` 39, `test_ai_api.py` 14, plus 1 new WebSocket test in `test_realtime_ws.py`) |
| Backend lint | `ruff check app tests` | clean |
| Backend format | `ruff format --check app tests migrations` | **95 files already formatted** |
| Backend types | `mypy app` | success, no issues in **66 source files** |
| Frontend typecheck | `npm run typecheck` | clean |
| Frontend lint | `npm run lint` | clean |
| Frontend tests | `npm test -- --reporter=dot` | **71 passed** in **11 files** (Vitest 5.1.2) |
| Frontend build | `npm run build` | success, 146 modules |

Phase 5 test coverage highlights:

- **Grounding and fallbacks (`test_ai_grounding.py`):** allowed-number/name
  extraction, strict grounded safe-output cleaning, commentary validation,
  three-distinct-grounded-highlight summary validation, deterministic fallback
  commentary for every delivery type (including special deliveries and long
  text truncation), fallback summary for both innings shapes, Ask intent
  detection and every intent having a grounded fallback, Ask request
  sanitization/validation, refusal/fallback contracts.
- **Provider and schemas (`test_ai_provider.py`):** request framing, API key
  header auth (never in URLs/logs), timeout/model/base-URL configuration, JSON
  code-fence parsing, invalid commentary/summary/ask output raising provider
  errors, blocked/malformed envelopes, Gemini transport retries/failures with
  mocked HTTP transport for the real `GeminiGroundedProvider`.
- **API, worker and realtime (`test_ai_api.py`, `test_realtime_ws.py`):**
  commentary/summaries history ordering, limit bounds, cursor, public access
  and 404s; Ask authentication-before-validation, 404, validation/sanitization,
  per-user rate limiting fail-closed and 429 headers, supported/unsupported
  answers, provider-invalid fallback; durable job enqueue in the ball/innings
  transaction, idempotent commentary and summary results, worker lease
  claiming/renewal/fencing, unexpected-error retries/backoff to `failed`,
  provider-failure fallback without retries, replay of completed/conflicting
  jobs without duplicates, and live WebSocket delivery of `commentary`/
  `innings_summary` frames while replay remains balls-only.
- **Frontend:** `src/test/ai.test.ts` (dedupe/order for commentary and
  summaries, honest fallback labelling) and `src/test/aiFeatures.test.tsx`
  (loading/error/retry/empty states, live row merge, reconnect resync,
  unauthenticated Ask prompt, empty-input validation, loading → grounded/
  fallback/refused states, 429 handling), plus extended live event parser and
  replay dispatch tests.

## 4. Live Docker stack and HTTP verification

All HTTP calls in this section went through Nginx at
`http://127.0.0.1:5173` unless noted. All **seven** containers (`db`, `redis`,
`backend`, `frontend`, `simulator`, `outbox`, `ai-worker`) reported `healthy`;
`GET /api/health` → `200 {"status":"ok"}`; backend entrypoint applied migration
`0004_grounded_ai`; Redis held `krikbuzz:ai:heartbeat`.

Disposable local fan accounts created during verification live only in the
local development database (not committed); no passwords are recorded in the
repository or this report. Signup returned HTTP `200` (the existing Phase 1
route contract).

HTTP verification script result: **ALL PASS** (26 checks):

- Unknown match: `GET /api/matches/missing-match/commentary` → `404`;
  `GET /api/matches/missing-match/summaries` → `404`.
- Validation bounds: commentary `limit=0` and `limit=201` → `422`; summaries
  `limit=0` and `limit=51` → `422`.
- Commentary history `200`: response shape with `match_id`, `commentary`,
  `limit`, `has_more`; ascending `seq`; rows honestly labelled
  (`provider="fallback"`, `is_fallback=true`, `model=null`); `after_seq` cursor
  returned only later rows.
- Summaries history `200`: response shape; newest-first rows; each observed
  summary item labelled with exactly three highlights (all items checked).
- Ask auth: unauthenticated request → `401`; auth is checked before body
  validation (invalid unauthenticated body still `401`).
- Ask boundaries: unknown match → `404`; empty question → `422`; over-long
  question → `422`.
- Unsupported question → fixed refusal with `refused=true`,
  `provider="fallback"`, `is_fallback=true` (exact
  `ASK_REFUSAL` text: `I can only answer questions about the live match score,
  batters, bowlers, overs and recent deliveries from the stored match facts.`).
- Supported question (sanitized whitespace/newlines) → grounded deterministic
  fallback answer with `provider="fallback"`, `is_fallback=true`, matched
  intent, `refused=false`.
- Rate limit: after consuming the per-user quota, next Ask returned `429` with
  numeric `Retry-After`, `X-RateLimit-Limit` and `X-RateLimit-Remaining`;
  remaining quota was allowed within the window; a separate user's quota was
  independent.
- Commentary history remained `200` after Ask rate limiting.

Example measured supported Ask response without a key (from the browser flow):

> `Mumbai Mavericks are 92/1 after 10.3 overs at 8.76 runs per over.`

with the visible label `DETERMINISTIC FALLBACK` and the explanation
`The AI provider was unavailable or returned invalid output. This is
deterministic fallback text generated from match facts, not AI-generated.`

## 5. Live WebSocket verification

- **API WebSocket check (`/ws?matchId=demo&since=...&ready=1`) — ALL PASS:**
  replayed persisted balls after `since` in order before `stream_ready`
  (`replay_balls=6`); only ball frames were replayed (no commentary replay);
  a live `commentary` frame arrived from outbox/Redis with a valid payload,
  `seq` and `created_at`; a tail connection (`since = current tail`) received
  live frames only; observed frame types `ball`, `commentary`, `stream_ready`.
- **Live summary watcher — PASS:** observed a live `innings_summary` frame
  (cycle 60, innings 1, `provider="fallback"`, `is_fallback=true`,
  `model=null`, three highlights, `created_at: 2026-12-23T07:38:25.911443Z`).
  Frame counts: `stream_ready=1`, `ball=91`, `commentary=91`,
  `innings_completed=1`, `innings_started=1`, `innings_summary=1` — live ball
  and commentary stream kept flowing.
- **Fresh 50-client WebSocket load probe**
  (`scripts/websocket_load_test.py`, 60 s, Docker stack through Nginx,
  2026-12-23): base `since=13740`; **50/50** clients connected and ready;
  ground truth **25** persisted deliveries (`seq 13741..13765`); **1,300** ball
  frames and **1,518** lifecycle/non-ball frames; `stream_ready=50`;
  **0 missing, 0 duplicates, 0 out-of-order, 0 raw gaps, 0 malformed,
  0 cross-match, 0 disconnects**; live persistence-to-client latency (1,200
  samples with 1,250 expected copies) **p50 0.116 s, p95 0.164 s, max 0.206 s**;
  all samples under 1 s → **PASS**. JSON report saved outside the repository at
  `%LOCALAPPDATA%\Temp\krikbuzz-phase5-load.json`.

## 6. Live browser verification

Verified in the in-app browser against the real stack at
`http://127.0.0.1:5173/matches/demo` (no redesign):

- Match centre loaded persisted match data; connection indicator became
  `LIVE`; commentary panel populated with **100** rows initially and grew live
  to **239** rows; innings summary panel showed **20** rows. All observed
  commentary/summary providers were `fallback` with `data-fallback="true"`,
  the UI displayed the deterministic fallback label (never `AI · Gemini`), and
  summary items rendered three grounded highlights (e.g. `Mumbai Mavericks
  finished 153/10 after 16.4 overs at 9.18 runs per over.` and `Match result:
  Chennai Chargers won by 26 runs.`). Live commentary advanced during the
  session (e.g. `Over 16.4 · #13847`).
- Signed in as a fresh disposable fan:
  - Ask panel started in `data-state="empty"`.
  - Asking `What is the current score?` returned `data-state="fallback"`,
    `data-provider="fallback"`, `data-fallback="true"`,
    `data-refused="false"`, with the grounded current-score answer and the
    explicit deterministic-fallback/not-AI notice.
  - Asking `Who will win the World Cup final?` returned
    `data-state="refused"`, `data-provider="fallback"`,
    `data-fallback="true"`, `data-refused="true"` and the fixed refusal with
    `REFUSED · OUTSIDE MATCH DATA`; no AI-generated answer was shown.
  - Submitting an empty question displayed the inline validation message
    `Enter a question about this match.` (`data-state="error"`) and made no API
    request; network log showed exactly the two earlier `200` Ask POSTs.
- An earlier browser visit with an expired session showed the Ask panel in
  `data-state="unauthenticated"` with the login prompt (401 `/api/auth/me`
  cleared the stored session as designed).

**Not live-verified in the browser (blocked by missing key):** Gemini-generated
commentary/summaries/Ask answers and the `AI · Gemini` provider label on real
AI output. Those paths are covered by deterministic scripted-provider tests and
mocked-HTTP provider tests, but are not claimed as live AI results.

## 7. Remaining limitations

- Real Gemini calls for grounded commentary, summaries and Ask are unverified
  until a real key is supplied by the developer; the live stack used labelled
  deterministic fallback text for every AI result.
- Real provider timeout/429/5xx/malformed-response and prompt-injection behaviour
  over the network is covered only by mocked-transport unit tests; the live
  network path observed was the missing-key fallback.
- AI outbox frames (`commentary`, `innings_summary`) are live-only and not
  replayed by `seq`; reconnect recovery relies on the public REST history
  endpoints (`commentary` limit 200, `summaries` limit 20) which the frontend
  refetches alongside chat/leaderboard on reconnect. Ball replay remains
  balls-only.
- Migration `0004_grounded_ai` backfilled pending jobs for all pre-Phase-5 balls
  and completed innings; the worker drained the backlog at its own pace. With no
  key those jobs settled as fallbacks. Live worker settlement for new balls was
  observed around 2–3 seconds locally; provider latency under a real key is not
  benchmarked.
- Ask the Match is synchronous (bounded by provider timeout/retries), stateless
  (answers are not persisted), supports a fixed set of grounded intents, and
  returns the fixed refusal for anything else. Its per-user limiter fails
  closed (`503`) if Redis is unavailable and counts all authenticated requests
  for an existing match after body validation, including refusals/provider
  failures.
- Disposable fan accounts created during live verification remain only in the
  local development `krikbuzz` database. Earlier Phase 1–4 limitations remain
  documented in `IMPLEMENTATION_STATUS.md`.
