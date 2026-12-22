# Phase 4 final verification — predictions, leaderboard and moderated fan chat

Date: **2026-12-22** · Commit under test: `34f2da2` (Phase 4 implementation)
plus the verification/documentation changes in this commit · Environment:
Windows 11 host, Docker Desktop Compose stack `krikbuzz-live` (PostgreSQL 16,
Redis 7, FastAPI, Nginx, React/Vite), and the isolated test database
`krikbuzz_test` / Redis DB 15 used by Pytest.

## Verdict

Every non-key check passed against the real local stack and the real
PostgreSQL/Redis test environment. **Real Gemini verification is blocked and
unverified on this machine because no `GEMINI_API_KEY` or `GOOGLE_API_KEY` is
available anywhere.** No fake key, mock provider, or alternative AI provider
was substituted in the running application, and no real AI verdict is claimed.
The production moderation provider continues to fail closed with `503`, which
was verified live (including no message/outbox persistence).

## 1. Gemini key availability and smoke script

- Host shell environment: `GEMINI_API_KEY` and `GOOGLE_API_KEY` are both
  absent.
- Repository root `.env`: exists and was inspected by key name only; neither
  Gemini variable is present. Its values were never printed or logged.
- `backend/.env`: does not exist.
- Running `backend` container: `GEMINI_API_KEY` is not set (environment lookup
  false, value length 0); `AI_PROVIDER=gemini` and
  `GEMINI_MODEL=gemini-2.0-flash`.
- `scripts/moderation_smoke.py` (expanded in this commit to a six-category
  matrix covering normal cricket discussion, cricket criticism, harassment,
  hate, threat and targeted degradation) was run locally. It printed
  `GEMINI_API_KEY is not set. Export a real key and run this script again; no network request was made.`
  and exited `2`. No Gemini network request was made.

### Safe real-key configuration for the developer

Do not commit the key or paste it into chat/logs. Use a real Gemini API key
only in the local untracked `.env` or an exported shell variable:

1. Add `GEMINI_API_KEY=<real key>` to the repository-root `.env` (already
   ignored by Git; `.env.example` contains only placeholders). Optionally set
   `GEMINI_MODEL` (default `gemini-2.0-flash`).
2. Recreate the backend container so Compose passes the new value through
   `x-backend-env`:
   `docker compose up -d --force-recreate backend`.
3. From the repository root, run the smoke matrix with the key exported in the
   shell (never echoed):
   `$env:GEMINI_API_KEY = "<real key>"; .\backend\.venv\Scripts\python.exe .\scripts\moderation_smoke.py`.
   The script prints only `allowed`/`category`/`reason` and never the key or
   message text.
4. Then send a normal and an abusive message through `/matches/demo` in the
   browser to verify live `200` acceptance/broadcast and `422` rejection.

The provider sends the key only in the `x-goog-api-key` header, treats user
text as JSON-encoded data, validates strict
`{allowed, category, reason}` JSON, retries transient failures and fails closed
on malformed output, timeout or error.

## 2. Real Gemini smoke verification matrix

| Requirement | Status on this machine | Evidence |
|---|---|---|
| Normal cricket discussion allowed | **Not real-key verified** | Missing-key path only; deterministic provider tests cover accepted path. |
| Cricket criticism allowed | **Not real-key verified** | Matrix sample added to smoke script; no provider call possible. |
| Harassment rejected | **Not real-key verified** | Deterministic provider rejection/`422` tests only. |
| Hate rejected | **Not real-key verified** | Matrix sample added; deterministic provider rejection/`422` tests only. |
| Threat rejected | **Not real-key verified** | Matrix sample added; deterministic provider rejection/`422` tests only. |
| Targeted degradation rejected | **Not real-key verified** | Matrix sample added; deterministic provider rejection/`422` tests only. |
| Strict schema / malformed output fail closed | **Automated only; live missing-key fail-closed verified** | `backend/tests/test_moderation.py` uses real `GeminiModerationProvider` with mocked HTTP transport for framing, header auth, strict schema, malformed envelope/JSON, safety blocks, timeout and retry failures. Live missing-key POST returned `503`. |
| Rejected content never persisted or outboxed | **Live verified for failed/rate-limited attempts; moderation `422` verified by test** | Live DB stayed at `0` chat messages and `0` chat outbox rows after live `503`/`429` attempts. `backend/tests/test_chat.py` verifies `422` and provider failures write neither row. |

No live Gemini allowed/rejected decision or real provider timeout/outage was
observed because there was no key.

## 3. Live backend verification

All HTTP calls went through Nginx at `http://127.0.0.1:5173` using disposable
local test fan accounts. All six containers (`db`, `redis`, `backend`,
`frontend`, `simulator`, `outbox`) reported `healthy`.

### Health and API boundaries

- `GET /api/health` → `200 {"status":"ok"}`.
- `GET /api/health/ready` → `200` with database and Redis both `ok`.
- `GET /api/matches/demo` → `200` with persisted live match data.
- Predictions without token / with invalid token → `401`.
- Chat POST without token → `401`.
- Leaderboard with invalid token → `401`.
- Chat with empty text and with 281 characters → `422` validation errors.
- Unknown match for chat POST/GET and leaderboard GET → `404`.

### Predictions, settlement and leaderboard

- Authenticated prediction state showed cycle 32, innings 1, open over 10,
  `open_over_state: "open"`, no existing prediction, 0 history and 0 points.
- Submitted `{innings: 1, over: 10, bucket: "0-5"}` → `200` with
  `status: "pending"`. A duplicate submission for the same over → `409`
  (`You have already submitted a prediction for over 10.`).
- Subsequent state showed `open_over_state: "submitted"`, the submitted
  prediction in history and 0 points.
- A second disposable fan submitted for live over 13 (`6-10`) from the browser.
  Persisted over 13 completed with **20 runs (`11+`)**, so the adjacent bucket
  scored **+3 points**; both live test fans finished with 3 points.
- Public leaderboard → `200` with **2 entries**, both tied at **rank 1**,
  3 points, 1 prediction made, 1 correct, 0 exact, accuracy `100.0`, with
  deterministic order by name. Authenticated leaderboard included the signed-in
  fan in `current_user`.
- PostgreSQL confirmed **2 predictions**, **2 prediction_scores** and
  **2 leaderboard outbox events** for those two settled predictions.

### Chat auth, missing-key failure and rate limiting

- Public `GET /api/matches/demo/chat?limit=5` → `200` with `messages: []`,
  `limit: 5`, `has_more: false`.
- Fresh disposable fan with no Gemini key: first **5 rapid valid POSTs** each
  returned `503` with generic detail
  `Chat moderation is temporarily unavailable. Please try again later.`
- The **6th** valid POST for that fan returned **`429`** with numeric
  **`Retry-After: 10`** and detail
  `You are sending messages too quickly. Please wait before trying again.`
- An independent fan's next POST returned `503` (its own limit was not consumed
  by the first fan), confirming per-user independence live.
- PostgreSQL before and after all live chat POST attempts:
  **`chat_messages = 0`**, **`chat outbox events = 0`**. Failed attempts were
  never persisted or outboxed.
- For these failed moderation attempts, backend logs recorded only the safe
  warning `Chat moderation unavailable for match demo (ModerationProviderError)`;
  no message text or API key appeared.
- Atomic concurrency (concurrent attempts never exceeding 5) is covered by
  `test_chat_rate_limit_is_atomic_under_concurrency`; it was not separately
  stress-tested through Nginx in this final pass.

### Redis interruption (fail closed)

- Stopped the `redis` container while the other services stayed running.
- `GET /api/health/ready` → `503` with
  `{"status":"degraded","checks":{"database":"ok","redis":"unavailable"}}`.
- Public `GET /api/matches/demo/chat?limit=5` still returned `200`.
- Authenticated `POST /api/matches/demo/chat` returned **`503`**
  (`Authentication service is temporarily unavailable.`) with no new chat row
  or outbox row. In the live request path, JWT revocation lookup in
  `get_current_user` needs Redis and fails closed before the chat limiter is
  reached; the isolated limiter failure path (Redis error inside
  `enforce_rate_limit`, moderation not called, `503`) is covered by
  `test_chat_redis_unavailable_fails_closed_without_moderation`.
- Restarted Redis; readiness returned to `200` with Redis `ok`; all six
  containers healthy. No chat message or outbox row was created during the
  outage.

## 4. Live browser verification

Verified in the in-app browser against the existing match centre at
`http://127.0.0.1:5173/matches/demo` (no redesign), signed in as a disposable
fan:

- **Realtime match centre:** page loaded with persisted match centre data,
  WebSocket connection indicator `LIVE` and advancing `last applied seq`.
- **Prediction:** open-over panel showed all three bucket radios
  (`0-5`, `6-10`, `11+`) and backend state `OPEN · OVER 13 · INNINGS 1`.
  Selected `6-10` and clicked `Lock in prediction`; panel changed to
  `Prediction accepted · Over 13`, `6–10 RUNS`, history row `PENDING`, and the
  call locked in backend state. While the over was in progress the history row
  showed `Calculating result…`. When the over completed, the revealed card
  showed `+3 pts`, `Your call: 6–10`, `Actual: 20 runs (11+)` and the adjacent
  bucket explanation; total points changed from `0` to `3` and history changed
  to scored.
- **Leaderboard:** after settlement, the live leaderboard refreshed without a
  page reload and rendered both tied rank-1 fans with 3 pts, 1 made, 1 correct,
  100% accuracy. The signed-in browser fan was highlighted `YOU` and a
  `YOUR POSITION` summary appeared with rank 1, 3 pts, 1/1 correct, 100%.
- **Chat history and failure feedback:** unresolved/empty chat history rendered
  `No messages yet`. Sending a normal message with no Gemini key produced the
  visible error `Chat moderation is temporarily unavailable. Please try again
  later.`, kept the text in the composer, and showed 0 chat messages. After
  earlier attempts consumed the 5-slot window, a further send displayed
  `Rate limit reached. Try again in 4 seconds.`
- **Reconnect / catch-up:** during the Redis stop the connection indicator
  transitioned to `SYNCING` / `RECONNECTING` with exponential backoff; after
  Redis restarted it returned to `LIVE`, `lastSeq` advanced (7372 → 7377), and
  the client issued a bounded chat history resync
  (`GET /api/matches/demo/chat?limit=200`). No page crash occurred.
- **Console/network:** browser console contained only the expected failed
  resource entries for the intentionally failing chat POSTs (six `503` and one
  `429`), with **no JavaScript exceptions or uncaught React errors**. Network
  requests matched expected history, login, predictions, leaderboard, chat POST
  and reconnect-resync calls.

**Not live-verified in the browser (blocked by missing key):** successful
accepted chat send (`200`), live WebSocket `chat` delivery and POST+WS
de-duplication, moderation-rejection `422` UI, and reconnect catch-up of actual
accepted messages. Those client flows are covered by the 58 passing Vitest
tests (17 engagement tests with mocked API/WebSocket), but are not claimed as
live AI-chat results.

## 5. Automated regressions and static checks (final rerun)

Run after formatting the pre-existing migration and expanding the smoke script;
docs-only edits followed and do not affect code behaviour.

| Check | Command | Result |
|---|---|---|
| Backend tests | `backend\.venv\Scripts\python.exe -m pytest -q` | **203 passed** in 155.93s (32 deprecation warnings) against real PostgreSQL 16 / Redis 7 and real Uvicorn WS |
| Ruff lint | `ruff check .` | clean (all checks passed) |
| Ruff format (full tree) | `ruff format --check .` | **82 files already formatted** after whitespace-only formatting of `backend/migrations/versions/0001_users.py` |
| Smoke script lint/format | `ruff check ..\scripts\moderation_smoke.py`, `ruff format --check ..\scripts\moderation_smoke.py` | clean |
| mypy | `mypy app` | success, no issues in **58 source files** |
| Frontend typecheck | `npm run typecheck` | clean |
| Frontend lint | `npm run lint` | clean |
| Frontend tests | `npm test -- --reporter=dot` | **58 passed** in **9 files** (Vitest 5.1.2) |
| Frontend build | `npm run build` | success, 142 modules, `index-*.js` 442.39 kB (131.16 kB gzip) |
| Smoke script missing-key path | `.\backend\.venv\Scripts\python.exe scripts\moderation_smoke.py` | helper message, exit `2`, no network request |

Phase 3.1 WebSocket behaviour remains intact: the backend suite includes the
Phase 3.1 WebSocket replay/outage tests and the new live chat/leaderboard
balls-only replay test, all passing.

## 6. 50-client WebSocket probe (final rerun)

`.\backend\.venv\Scripts\python.exe scripts\websocket_load_test.py` against
the running Docker stack through Nginx, default 60 s measurement window,
measured 2026-12-22 during this verification pass:

- Clients requested / connected / ready: **50 / 50 / 50**
- Persisted deliveries in ground truth: **24** (`seq 7390..7413`)
- Ball frames: **1250**; `stream_ready` frames: **50**
- Missing deliveries / duplicate ball frames / out-of-order unique frames / raw
  gap frames / disconnects: **0 / 0 / 0 / 0 / 0**
- Live persistence-to-client latency (1,200 samples):
  **p50 0.109 s, p95 0.157 s, max 0.174 s**
- Every sample ≤ 1.000 s → **RESULT: PASS**

## 7. Remaining limitations

- Real Gemini calls and real-key moderation verdicts remain unverified until a
  real key is supplied by the developer; the report above does not claim them.
- Real provider timeout/malformed-response/outage behaviour over the network is
  covered only by mocked-transport tests; live `503` was verified for a missing
  key.
- Live browser accepted chat, realtime `chat` delivery/de-duplication, live
  moderation `422`, and catch-up of accepted messages were not exercised
  because no message can be accepted without a key.
- Live Redis outage testing exercised the fail-closed auth/revocation `503`
  path; the limiter-specific fail-closed `503` path is covered by an isolated
  integration test.
- The earlier Phase 4 recorded figures (`p50 0.113 s`, etc.) remain valid for
  that earlier run; this report records its own fresh measurements above.
