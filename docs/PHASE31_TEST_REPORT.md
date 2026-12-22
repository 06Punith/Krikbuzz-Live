# Phase 3.1 test report — realtime hardening, frontend integration, load testing

Date: **2026-12-21** · Commit under test: `26e8dc2` (Phase 3) plus the
uncommitted Phase 3.1 working tree · Environment: Windows 11 host, Docker
Desktop Compose stack `krikbuzz-live`, Node 22 / Vite 6 / Vitest 5 frontend,
Python 3.12 / FastAPI / PostgreSQL 16 / Redis 7 backend.

Every number below was measured in this session. Nothing is estimated or
copied from an earlier phase.

## Automated suites

| Check | Command | Result |
|---|---|---|
| Backend tests | `backend\.venv\Scripts\python.exe -m pytest -q` | **153 passed** in 106.24s (151 Phase 1–3 + 2 Phase 3.1: `stream_ready`/legacy wire format and live Redis outage/replay test; existing tests extended for `innings_state` and `last_seq`) |
| Ruff lint | `ruff check .` | clean |
| Ruff format | `ruff format --check app tests migrations\versions\0002_cricket_scoring.py` | clean (67 files) |
| mypy | `mypy app` | success, no issues in 50 source files |
| Frontend typecheck | `npm run typecheck` | clean |
| Frontend lint | `npm run lint` | clean |
| Frontend tests | `npm test -- --reporter=dot` | **41 passed** across 8 files |
| Frontend build | `npm run build` | success, 136 modules, `index-*.js` 405 kB (123 kB gzip) |

Backend tests run against a real PostgreSQL `krikbuzz_test` database (port
55432), Redis DB 15 (port 56379) and a real Uvicorn WebSocket server. Frontend
tests run in jsdom with a fake WebSocket and mocked HTTP, but drive the real
`MatchReplayController`, reconnect logic and React components.

## Load test

Tool: [`scripts/websocket_load_test.py`](../scripts/websocket_load_test.py)
(committed in this phase).

```powershell
.\backend\.venv\Scripts\python.exe .\scripts\websocket_load_test.py `
  --clients 50 --rewind 40 --duration 75 `
  --json-out "$env:TEMP\phase31_load_test.json"
```

`--rewind 40` starts every client 40 persisted deliveries behind the head so the
WebSocket replay path is exercised under load, not only live delivery.

### Run A — single API instance (Docker backend through Nginx), 75 s

| Metric | Value |
|---|---|
| Clients requested / connected / ready (`stream_ready`) | 50 / **50** / **50** |
| Persisted deliveries in ground truth (`seq 3704..3773`) | 70 |
| Ball frames received | 3,550 |
| Missing deliveries (client × ball) | **0** |
| Duplicate ball frames | **0** |
| Out-of-order unique frames | **0** |
| Raw sequence gaps | **0** |
| Disconnects before stop | **0** |
| Malformed / cross-match frames | 0 / 0 |

**Persistence-to-client latency** (live balls persisted after all clients were
ready; 1,450 samples):

| p50 | p95 | max |
|---|---|---|
| **0.113 s** | **0.166 s** | **0.196 s** |

Every sample was ≤ 1.000 s (target: under one second for every connected fan).

### Run B — two API instances, 60 s

A second API instance (`uvicorn app.main:app --port 8001`) ran from
`backend/.venv` against the same PostgreSQL and Redis, while the Docker backend
served through Nginx. Clients were spread across both endpoints with
`--ws-url ws://127.0.0.1:5173/ws --ws-url ws://127.0.0.1:8001/ws`.

| Metric | Value |
|---|---|
| Clients requested / connected / ready | 50 / **50** / **50** (25 per instance) |
| Persisted deliveries in ground truth (`seq 3765..3819`) | 55 |
| Ball frames received | 2,800 |
| Missing / duplicates / out-of-order / raw gaps | **0 / 0 / 0 / 0** |
| Disconnects before stop | **0** |

| p50 | p95 | max |
|---|---|---|
| **0.098 s** | **0.145 s** | **0.158 s** |

Both instances delivered the identical event stream to their clients; the
per-endpoint summaries reported p95 0.145 s and max 0.157 s (Nginx instance) and
p95 0.145 s / max 0.158 s (second instance).

### Run C — post-review re-run with payload identity verification, 40 s

After the independent review, the probe additionally compares each received
frame's `ball_id` with the authoritative REST row for that `seq` (so latency
cannot be credited to a wrong payload) and fails on mismatches.

| Metric | Value |
|---|---|
| Clients requested / connected / ready | 50 / **50** / **50** |
| Persisted deliveries in ground truth (`seq 4437..4473`) | 37 |
| Ball frames received | 1,900 |
| Missing / duplicates / out-of-order / raw gaps | **0 / 0 / 0 / 0** |
| Payload `ball_id` mismatches | **0** |
| Disconnects before stop | **0** |

| p50 | p95 | max |
|---|---|---|
| **0.122 s** | **0.159 s** | **0.169 s** |

### Latency methodology

Each client records the local receive time of the first frame for every
`seq`. The authoritative ground truth (`GET /api/matches/demo/balls?since=…`)
provides each delivery's persisted `created_at`, so latency covers the whole
path: PostgreSQL insert → outbox publisher → Redis Pub/Sub → API hub →
WebSocket → client. The client and backend share one machine, so their clocks
are the same; the report fails on negative samples (clock skew) and on zero
samples (it cannot pass without evidence). Startup replay samples are reported
separately and excluded from the live percentile (their `created_at` predates
the measurement window by design).

## Redis interruption and recovery (live Docker stack)

Procedure (repeated against the running stack; the same behavior is covered
automatically by `test_redis_outage_interrupts_ws_then_reconnect_replays_without_gaps`):

1. A WebSocket client connected through Nginx at the persisted head and received
   `stream_ready`.
2. `docker compose stop redis` was executed.
3. Observed: the open socket was closed with **1011** (never left claiming
   live); a new connection was also closed with **1011** while Redis was down.
4. Three deliveries were persisted through the real scoring service
   (`record_delivery` + commit) while Redis was unavailable: seq **3857, 3858,
   3859**.
5. `docker compose start redis`; Redis became healthy.
6. The client reconnected with `since` = last applied seq. It received the
   persisted deliveries in order (`3857, 3858, 3859, …`), then
   `stream_ready` with a head that covered all outage deliveries, then live
   balls from the resumed simulator.

Result: **PASS** — 0 missing, 0 duplicates, 0 out-of-order frames across the
outage boundary. The automated backend test additionally asserts that the
publisher rolls back `published_at` marks during the outage, that PostgreSQL
projections still agree with an independent replay afterwards, and that
outbox rows are published exactly in order once Redis returns.

## Reconnect in the real UI (browser)

The match centre (`http://127.0.0.1:5173/matches/demo`) was opened in Chromium.
After `docker compose restart backend`:

- immediately: status **Reconnecting**, attempt 4, close code **1006**, seq
  frozen at 3879, no "Live" label;
- after 3 s: still reconnecting (attempt 5);
- within ~9 s of the restart: status **Live** again at seq **3886**; the applied
  sequence advanced from 3879 through the missed range without a gap alert
  (a skipped persisted ball would have triggered `Catching up` recovery).

Live updates before the restart were also observed: seq 3874 → 3876 and feed
rows 64 → 66 over six seconds, with the newest row showing the real wide
delivery. The scoreboard rendered the authoritative backend state (CHE batting,
cycle 17, `Simulated demo` badge) and the only console error was the expected
anonymous `401` from `/api/auth/me`.

## Independent review follow-up

An independent reviewer audited the uncommitted Phase 3.1 diff (no critical or
high findings). Fixed afterwards:

- the staleness guard now tracks the highest applied sequence per innings for
  live **and** replayed balls, so a scorecard response behind a replay-applied
  delivery is rejected instead of rolling the score back;
- permanent REST recovery errors (4xx other than 408/429) pause recovery and
  surface the error instead of retrying forever; new data or an explicit resync
  retries once;
- a frame rejected by the parser now triggers a REST resync from the last
  applied sequence instead of being silently dropped;
- reconnect backoff resets on real deliveries, not on `stream_ready`, so a
  connection that closes right after becoming ready keeps backing off;
- unknown live player names render as `Syncing name…` instead of a raw UUID;
- the connection status region no longer announces the sequence counter every
  ball, error alerts are no longer nested in the polite live region, and the
  scrollable recent-deliveries list is keyboard focusable.

Documented rather than changed: if an older backend omits
`MatchDetail.last_seq`, initial sync falls back to `since=0` (full history);
a client cursor ahead of persisted data (e.g. a tab open across a demo database
reseed) receives `stream_ready` at its own `since` and will not see lower
sequences until reload.

## Remaining limitations

- Load was generated from one machine over loopback; it measures server-side
  handling and delivery fan-out, not WAN latency or 100k-user scale.
- Latency depends on clock agreement between client and server; on separate
  machines NTP drift would add error (the probe fails on negative samples but
  cannot detect small positive skew).
- The probe checks deliveries by `seq` against ground truth fetched at the end
  of the window; a ball persisted after that snapshot is not part of the
  checked set (it may still be received).
- Two API instances were verified for fan-out; the load balancer itself was not
  in the path for the second instance (clients targeted it directly).
- Redis Pub/Sub remains non-durable; PostgreSQL replay is the recovery
  mechanism, as designed.
