# Krikbuzz Live — Database Schema (Phases 2–5)

Last updated: **2026-12-23**

PostgreSQL 16 is the durable source of truth. SQLAlchemy 2 (async) models live in
`backend/app/models/` and every schema change ships as a committed Alembic
migration in `backend/migrations/versions/`.

- `0001_users` — `users` (Phase 1 authentication and roles).
- `0002_cricket` — cricket scoring tables listed below (Phase 2).
- Phase 3 adds no migration: the outbox publisher and WebSocket replay build on
  the existing `outbox_events` table and now set `published_at`.
- `0003_predictions_chat` — `predictions`, `prediction_scores`, `chat_messages`
  (Phase 4), plus extended outbox event types and nullable `outbox_events.cycle_id`.
- `0004_grounded_ai` — `ai_jobs`, `ai_commentary`, `innings_summaries`
  (Phase 5), extended outbox event types (`commentary`, `innings_summary`) and
  an idempotent `ON CONFLICT DO NOTHING` backfill of pending AI jobs for
  pre-Phase-5 balls and completed innings.

Apply migrations with `alembic upgrade head` from `backend/` (the backend Docker
entrypoint does this automatically). Tests create and migrate a separate
`krikbuzz_test` database and truncate all tables between tests.

## Entity relationships

```mermaid
erDiagram
    matches ||--o{ match_cycles : "has cycles (older preserved)"
    matches ||--o{ teams : "has two teams"
    matches ||--o{ balls : "owns history"
    matches ||--o{ outbox_events : "transactional outbox"
    match_cycles ||--o{ innings : "two innings per cycle"
    match_cycles ||--o{ balls : "cycle deliveries"
    match_cycles ||--o{ outbox_events : "cycle events (nullable)"
    teams ||--o{ players : "11 players each"
    teams ||--o{ innings : "bats/bowls"
    innings ||--o{ balls : "delivery history"
    players ||--o{ balls : "on-strike / non-striker / bowler / dismissed"
    balls ||--o| outbox_events : "at most one ball event"
    users ||--o{ predictions : "submits"
    matches ||--o{ predictions : "prediction scope"
    match_cycles ||--o{ predictions : "cycle predictions"
    innings ||--o{ predictions : "innings predictions"
    predictions ||--o| prediction_scores : "scored once"
    users ||--o{ prediction_scores : "earns points"
    matches ||--o{ prediction_scores : "leaderboard scope"
    users ||--o{ chat_messages : "authors"
    matches ||--o{ chat_messages : "accepted chat history"
    matches ||--o{ ai_jobs : "AI work queue"
    match_cycles ||--o{ ai_jobs : "cycle jobs"
    balls ||--o{ ai_jobs : "commentary job"
    innings ||--o{ ai_jobs : "summary job"
    matches ||--o{ ai_commentary : "grounded commentary"
    balls ||--o| ai_commentary : "at most one commentary"
    matches ||--o{ innings_summaries : "grounded summaries"
    innings ||--o| innings_summaries : "at most one summary"
```

The `demo` match keeps id `demo` across every cycle; `match_cycles.cycle_number`
increases forever and older cycles, innings and balls are never deleted.

## Tables added in `0002_cricket`

### `matches`

| Column | Type | Notes |
|---|---|---|
| `id` | `varchar(64)` PK | Public match id; demo is exactly `demo`. |
| `name` | `varchar(120)` | Display name. |
| `format` | `varchar(16)` | Default `T20`. |
| `status` | `varchar(16)` | Default `live`; CHECK `live` / `completed`. |
| `is_simulated` | `boolean` | Default `true`. |
| `fencing_token` | `bigint` | Default `0`; CHECK `>= 0`; newest simulator lease token claimed in PostgreSQL. |
| `created_at` / `updated_at` | `timestamptz` | UTC, server defaults. |

`fencing_token` is a monotonic DB fence. A new simulator leader must claim a
strictly newer token before writing; `record_delivery` rejects a write whose
token does not equal the stored value. Equal or older tokens are rejected so a
paused former leader cannot write after takeover or after Redis data loss.

### `match_cycles`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_number` | `integer` | CHECK `>= 1`; unique `(match_id, cycle_number)` |
| `status` | `varchar(16)` | Default `live`; CHECK `live` / `completed` |
| `result_summary` | `varchar(240)` | Nullable; second-innings result / tie text |
| `started_at` | `timestamptz` | Server default `now()` |
| `completed_at` | `timestamptz` | Nullable |

Constraints:

- `uq_match_cycles_match_cycle` on `(match_id, cycle_number)`.
- CHECK `(status = 'live' AND completed_at IS NULL) OR (status = 'completed' AND completed_at IS NOT NULL)`.
- Partial unique index `uq_match_cycles_one_live` on `match_id` WHERE `status = 'live'` — at most one live cycle per match.

When the second innings ends, the completed ball, innings completion,
`cycle_completed` outbox row, new `cycle_number + 1` live cycle, its first
innings and lifecycle outbox rows all commit in the same transaction. The
delivery that ended cycle N stays in cycle N; the next delivery belongs to
cycle N+1 with the next global `seq`. Batting order alternates by cycle parity
(Mumbai Mavericks first in odd cycles, Chennai Chargers first in even cycles).

### `teams`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `name` | `varchar(100)` | e.g. `Mumbai Mavericks` |
| `short_name` | `varchar(8)` | e.g. `MUM`, `CHE` |
| `display_order` | `smallint` | Default `0`; CHECK `>= 0` |
| `created_at` | `timestamptz` | Server default `now()` |

Unique constraints: `(match_id, short_name)` (`uq_teams_match_short_name`) and
`(match_id, display_order)` (`uq_teams_match_display_order`).

### `players`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `team_id` | `uuid` FK → `teams.id` | `ON DELETE CASCADE` |
| `name` | `varchar(100)` | Unique per team |
| `role` | `varchar(20)` | CHECK `batter`, `bowler`, `all_rounder`, `wicketkeeper` |
| `batting_order` | `smallint` | CHECK `1..11`; unique per team |
| `bowling_order` | `smallint` | Nullable; CHECK `1..10`; `NULL` means not a bowling option |

Unique constraints: `(team_id, batting_order)` and `(team_id, name)`. The demo
roster seeds 2 teams × 11 players, with six bowling options per side. Bowlers
are limited to four overs (24 legal balls) per innings and cannot bowl
consecutive overs.

### `innings`

One row per innings. It stores both the live score **projection** and the
current striker/non-striker/bowler state. Every displayed value is
independently reproducible by replaying `balls` (verified by tests and by the
scorecard endpoints, which always replay persisted deliveries).

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE`; indexed |
| `innings_number` | `smallint` | CHECK `1` or `2`; unique `(cycle_id, innings_number)` |
| `batting_team_id` / `bowling_team_id` | `uuid` FK → `teams.id` | |
| `status` | `varchar(16)` | Default `in_progress`; CHECK `in_progress` / `completed` |
| `target` | `integer` | Nullable; CHECK `>= 1`; only for the chase |
| `total_runs` | `integer` | Default `0`; CHECK `>= 0` |
| `wickets` | `smallint` | Default `0`; CHECK `0..10` |
| `legal_balls` | `integer` | Default `0`; CHECK `0..120` |
| `extras_wides`, `extras_no_balls`, `extras_byes`, `extras_leg_byes` | `integer` | Default `0`; CHECK all `>= 0` |
| `current_striker_id`, `non_striker_id`, `current_bowler_id` | `uuid` FK → `players.id` | Nullable; state after the last persisted delivery |
| `next_batting_order` | `smallint` | Default `3`; CHECK `3..12`; next eligible batting position |
| `result_summary` | `varchar(240)` | Nullable; first-innings score line or chase result |
| `started_at` | `timestamptz` | Server default `now()` |
| `completed_at` | `timestamptz` | Nullable |
| `updated_at` | `timestamptz` | Server default `now()`, updated by SQLAlchemy |

Constraints and indexes:

- `uq_innings_cycle_number` on `(cycle_id, innings_number)`.
- CHECK status/completion timestamp consistency.
- CHECK ranges on runs, wickets, legal balls, extras, target, next batting order.
- `ix_innings_cycle_id` on `cycle_id`.
- Partial unique index `uq_innings_one_live_per_cycle` on `cycle_id` WHERE
  `status = 'in_progress'` — at most one live innings per cycle.

`needs_new_bowler` is intentionally not stored: it is derived from whether the
next delivery in the live over is delivery 1. This correctly handles illegal
deliveries at the start of an over (the over has not advanced, so the current
bowler continues).

### `balls`

Every persisted delivery. This table is the raw record from which scorecards
and statistics are rebuilt.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE`; indexed |
| `innings_id` | `uuid` FK → `innings.id` | `ON DELETE CASCADE` |
| `innings_number` | `smallint` | CHECK `1` or `2` |
| `seq` | `bigint` | `GENERATED BY DEFAULT AS IDENTITY`; global, never-reset sequence |
| `over_number` | `smallint` | CHECK `1..20` |
| `delivery_in_over` | `smallint` | CHECK `>= 1` (counts legal and illegal deliveries) |
| `legal_ball_in_over` | `smallint` | Nullable; CHECK `1..6` when `is_legal`, `NULL` otherwise |
| `batter_id`, `non_striker_id`, `bowler_id` | `uuid` FK → `players.id` | On-strike batter, non-striker, bowler at delivery time |
| `batter_runs` | `smallint` | CHECK `0, 1, 2, 3, 4, 6` |
| `extra_runs` | `smallint` | CHECK `>= 0` |
| `total_runs` | `smallint` | CHECK `total_runs = batter_runs + extra_runs` |
| `extra_type` | `varchar(16)` | Nullable; CHECK `wide`, `no_ball`, `bye`, `leg_bye` |
| `delivery_type` | `varchar(16)` | CHECK `dot`, `runs`, `four`, `six`, `wide`, `no_ball`, `bye`, `leg_bye`, `wicket` |
| `is_legal` | `boolean` | Wides and no-balls are illegal; byes/leg-byes are legal |
| `is_wicket` | `boolean` | Default `false` |
| `wicket_type` | `varchar(16)` | Nullable; CHECK `bowled`, `caught`, `lbw`, `run_out`, `stumped`, `hit_wicket` |
| `dismissed_batter_id` | `uuid` FK → `players.id` | Nullable |
| `created_at` | `timestamptz` | Server default `now()` |

Consistency constraints:

- Extras: `(extra_type IS NULL AND extra_runs = 0) OR (extra_type IS NOT NULL AND extra_runs >= 1)`.
- Legality matches extra: `wide`/`no_ball` imply `is_legal = false`; `NULL`, `bye` and `leg_bye` imply `is_legal = true`.
- A wide cannot also carry batter runs.
- Legal ball positions: `(is_legal = true AND legal_ball_in_over BETWEEN 1 AND 6) OR (is_legal = false AND legal_ball_in_over IS NULL)`.
- Wicket fields: `(is_wicket = true AND wicket_type IS NOT NULL AND dismissed_batter_id IS NOT NULL) OR (is_wicket = false AND wicket_type IS NULL AND dismissed_batter_id IS NULL)`.

Uniqueness and indexes:

- `uq_balls_match_seq` on `(match_id, seq)`.
- `uq_balls_innings_over_delivery` on `(innings_id, over_number, delivery_in_over)`.
- `uq_balls_innings_over_legal_position` — partial unique index on `(innings_id, over_number, legal_ball_in_over)` WHERE `is_legal`.
- `ix_balls_innings_seq` on `(innings_id, seq)`; `ix_balls_cycle_id` on `(cycle_id)`.

Sequence strategy:

- `balls.seq` is a PostgreSQL identity sequence value, globally monotonic and
  never reset between cycles or matches. It is allocated inside the same
  transaction that inserts the ball, updates projections and inserts outbox
  rows.
- Clients treat `since` as a cursor (`seq > since`). Because PostgreSQL
  sequences are non-transactional, a rolled-back transaction that already
  allocated a value can leave a gap; consumers must not assume `seq` is
  gapless or use `last_seq - since` as a delivery count.
- The `demo` match keeps its id; cycles increment and history continues with
  higher `seq` values.

### `outbox_events`

Transactional outbox written in the same transaction as every state change.
Phase 3's `OutboxPublisher` worker drains unpublished rows per match in
insertion order (`ORDER BY id` under a transaction-scoped advisory lock and
`FOR UPDATE`), publishes each JSONB payload to Redis Pub/Sub channel
`{REALTIME_CHANNEL_PREFIX}:{match_id}:events` (default
`krikbuzz:match:{match_id}:events`), marks `published_at` for the batch, and
commits. Publication is at-least-once (a Redis publish followed by rollback is
re-published on retry) and preserves per-match order.

| Column | Type | Notes |
|---|---|---|
| `id` | `bigint` | Identity primary key |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE`; indexed `ix_outbox_events_match_id` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | Nullable since `0003_predictions_chat` (e.g. chat for a match with no live cycle); `ON DELETE CASCADE` |
| `ball_id` | `uuid` FK → `balls.id` | Nullable; `ON DELETE CASCADE`; unique `uq_outbox_events_ball_id` |
| `seq` | `bigint` | Nullable; matches `balls.seq` for delivery/innings-completion events |
| `event_type` | `varchar(32)` | CHECK the ten event types below (`chat` and `leaderboard` added in `0003_predictions_chat`; `commentary` and `innings_summary` added in `0004_grounded_ai`) |
| `payload` | `jsonb` | Event payload |
| `created_at` | `timestamptz` | Server default `now()` |
| `published_at` | `timestamptz` | Nullable; set by the Phase 3 outbox publisher after Redis publish succeeds (batch commit marks all rows; failure rolls back marks) |

Indexes: `ix_outbox_events_match_seq` on `(match_id, seq)` and partial
`ix_outbox_events_unpublished` on `(id)` WHERE `published_at IS NULL`. The
publisher's candidate selection groups by `match_id` ordered by minimum
unpublished `id`; the partial index serves that scan and the replay query uses
the `(match_id, seq)` index for `event_type = 'ball' AND seq > since`.

Publication and replay notes:

- `published_at` is publisher wall time after Redis `PUBLISH` succeeds; Redis
  Pub/Sub is not durable, so consumers/reconnecting clients recover ball events
  from PostgreSQL.
- `GET /ws?matchId=<id>&since=<seq>` replays stored `ball` payloads with
  `seq > since` in ascending `seq` (exact payloads published live), then streams
  live events from Redis. On live delivery the server and clients skip
  `ball` events with `seq <= lastSeq` (at-least-once duplicate tolerance).
- Lifecycle, `chat`, `leaderboard`, `commentary` and `innings_summary` event
  types carry `seq = NULL` (only the ball and innings-completion events carry
  the ball `seq`); they are forwarded live but are not replayed by the
  WebSocket endpoint (ball replay selects only `event_type = 'ball' AND
  seq > since`). Chat and leaderboard state is recovered through REST after
  reconnect; commentary and innings summaries are recovered through
  `GET /api/matches/:id/commentary` and `GET /api/matches/:id/summaries`.

Event types:

| `event_type` | `ball_id` | `seq` | Written when |
|---|---|---|---|
| `match_started` | `NULL` | `NULL` | Demo match first created |
| `cycle_started` | `NULL` | `NULL` | Each new cycle (including the rollover cycle) |
| `innings_started` | `NULL` | `NULL` | Each new innings (first and second) |
| `ball` | Ball id | Ball `seq` | Every persisted delivery (unique per ball) |
| `innings_completed` | `NULL` | Completing ball `seq` | An innings ends (10 wickets, 20 overs or target reached) |
| `cycle_completed` | `NULL` | `NULL` | Second innings ends and the cycle is finalized |
| `chat` | `NULL` | `NULL` | An accepted, moderated chat message is persisted (same transaction) |
| `leaderboard` | `NULL` | `NULL` | An over is settled and at least one prediction was scored (same transaction as delivery/innings completion or reconcile) |
| `commentary` | `NULL` | `NULL` (payload carries the ball `seq`) | `ai-worker` persists a grounded commentary row (same fenced transaction as `ai_commentary`) |
| `innings_summary` | `NULL` | `NULL` | `ai-worker` persists a grounded innings summary (same fenced transaction as `innings_summaries`) |

Ball events include `type: "ball"`, `match_id`, cycle/innings ids and numbers,
`seq`, over/delivery positions, player ids, run/extra/wicket fields and the
post-ball score projection. Lifecycle payloads carry cycle/innings/result
details. Phase 4 payload shapes:

- `chat`: `{"type":"chat","message":{"id":..., "match_id":..., "user":{"name":...},
  "text":..., "created_at":...}}` (same object returned by `POST /chat` and
  included in `GET /chat` history).
- `leaderboard`: `{"type":"leaderboard","match_id":"demo"}` (notification; the
  client re-queries persisted `GET /leaderboard`).

Phase 5 payload shapes (flattened persisted row fields, `ball_id = NULL`,
`seq = NULL` on the outbox row):

- `commentary`: `{"type":"commentary","id":...,"match_id":...,"cycle_id":...,
  "cycle_number":...,"ball_id":...,"innings_id":...,"innings_number":...,
  "over_number":...,"delivery_in_over":...,"seq":<ball seq>,"text":...,
  "provider":"gemini"|"fallback","model":...|null,"is_fallback":...,
  "created_at":...}` (same item shape returned by `GET /commentary`).
- `innings_summary`: `{"type":"innings_summary","id":...,"match_id":...,
  "cycle_id":...,"cycle_number":...,"innings_id":...,"innings_number":...,
  "highlights":[three strings],"provider":"gemini"|"fallback",
  "model":...|null,"is_fallback":...,"created_at":...}` (same item shape
  returned by `GET /summaries`).

The unique `ball_id` constraint prevents duplicate ball events; the new-ball
insert, projection update, outbox rows, prediction settlement and any
next-innings/next-cycle rows are committed atomically. Accepted chat
persistence and its `chat` outbox row share one transaction; a failed/rolled
back chat never emits an event. Ordering is strictly by `outbox_events.id`
within a match regardless of event type.

## Tables added in `0003_predictions_chat` (Phase 4)

### `predictions`

One locked run-bucket prediction per fan for an upcoming over.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `user_id` | `uuid` FK → `users.id` | `ON DELETE CASCADE`; authenticated fan |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE` |
| `innings_id` | `uuid` FK → `innings.id` | `ON DELETE CASCADE` |
| `innings_number` | `smallint` | CHECK `1` or `2` |
| `over_number` | `smallint` | CHECK `1..20` |
| `bucket` | `varchar(5)` | CHECK `0-5`, `6-10`, `11+` |
| `created_at` | `timestamptz` | Server default `now()` |
| `settled_at` | `timestamptz` | Nullable; set when the over is scored |

Constraints and indexes:

- `uq_predictions_user_match_cycle_innings_over` on `(user_id, match_id,
  cycle_id, innings_number, over_number)` — one prediction per fan per over;
  concurrent duplicate submissions are also serialized by the shared `matches`
  row lock and this unique constraint is the backstop.
- CHECK constraints on bucket, innings number and over range.
- `ix_predictions_match_innings_over` on `(match_id, innings_id, over_number)`
  and `ix_predictions_user_match_created` on `(user_id, match_id, created_at)`.

Submission rules enforced by the service (`prediction_service.py`): the fan
must be authenticated; only the next upcoming over derived from persisted live
innings/ball state is accepted; started/past/future/wrong-innings/duplicate
requests are conflicts (HTTP `409`); the match row is locked `FOR UPDATE`
before validation so submissions serialize against delivery writers.

### `prediction_scores`

Immutable settlement result; exactly one row per scored prediction.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `prediction_id` | `uuid` FK → `predictions.id` | `ON DELETE CASCADE`; unique |
| `user_id` | `uuid` FK → `users.id` | `ON DELETE CASCADE` |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE` |
| `innings_id` | `uuid` FK → `innings.id` | `ON DELETE CASCADE` |
| `innings_number` | `smallint` | `1` or `2` |
| `over_number` | `smallint` | `1..20` |
| `predicted_bucket` | `varchar(5)` | CHECK `0-5`/`6-10`/`11+` |
| `actual_runs` | `integer` | CHECK `>= 0`; sum of all `balls.total_runs` in the over (extras included) |
| `actual_bucket` | `varchar(5)` | CHECK `0-5`/`6-10`/`11+` |
| `points` | `smallint` | CHECK `0`, `3` or `10` |
| `is_exact` | `boolean` | True only for exact bucket (10 points) |
| `is_correct` | `boolean` | CHECK `is_correct = (points > 0)` |
| `scored_at` | `timestamptz` | Server default `now()` |

Constraints and indexes:

- `uq_prediction_scores_prediction_id` on `prediction_id` — exactly-once score
  row per prediction.
- `uq_prediction_scores_fan_over` on `(match_id, cycle_id, innings_number,
  over_number, user_id)` — second idempotency backstop per fan/over.
- `points_valid` CHECK `points IN (0, 3, 10)` and
  `exact_points_consistent`: `(is_exact = true AND points = 10) OR
  (is_exact = false AND points IN (0, 3))`; `correct_points_consistent`:
  `is_correct = (points > 0)`.
- Bucket value checks, `actual_runs >= 0`.
- `ix_prediction_scores_match_user` on `(match_id, user_id)` and
  `ix_prediction_scores_match_points` on `(match_id, points)`.

Scoring and settlement rules:

- Buckets: `0-5` (0–5 runs), `6-10` (6–10 runs), `11+` (11 or more).
- Points: exact bucket **10**, adjacent bucket **3**, otherwise **0**;
  `is_correct` is true for exact or adjacent (any positive score).
- Settlement runs inside the delivery transaction when an over completes (6th
  legal ball) or when the innings completes on a terminal partial over after at
  least one delivery; actual over runs sum every `balls.total_runs` row for that
  innings/over, including wides/no-balls/byes/leg-byes.
- On settlement each unscored prediction gets a `prediction_scores` row and
  `predictions.settled_at`; a `leaderboard` outbox row is inserted in the same
  transaction only when `scored_predictions > 0`.
- `reconcile_unsettled_predictions` is an idempotent crash-safety net invoked
  by delivery writes and GET predictions/leaderboard: it identifies pending
  prediction groups whose over is complete (6 legal balls, or a completed
  innings with at least one delivery in the over), locks the match row only
  when completed pending work exists, re-checks, and settles/scored emitted
  leaderboard events exactly once (unique constraints remain the final guard).
- Leaderboard reads aggregate `prediction_scores` joined to `users.name` only;
  equal total points share a SQL `RANK()` competition rank and rows are
  deterministically ordered by `(total_points DESC, exact_predictions DESC,
  correct_predictions DESC, name ASC, user_id ASC)`. Accuracy is
  `round(correct * 100 / made, 2)` (`0` when made is 0).

### `chat_messages`

Accepted fan chat messages only; rejected or failed moderation attempts are
never persisted.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | Also used as the realtime message id for de-duplication |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `user_id` | `uuid` FK → `users.id` | `ON DELETE CASCADE`; server-side authenticated author, never from body |
| `display_name` | `varchar(80)` | Snapshot of the author's name at send time |
| `text` | `varchar(280)` | Sanitized message; CHECK `char_length(text) BETWEEN 1 AND 280` |
| `moderation_status` | `varchar(16)` | Default `accepted`; CHECK `moderation_status = 'accepted'` |
| `moderation_category` | `varchar(64)` | Nullable; provider category |
| `moderation_reason` | `varchar(500)` | Nullable; provider reason (not exposed in public API) |
| `created_at` | `timestamptz` | Server default `now()`; UTC |

Constraints and indexes:

- CHECK `text_length_valid` (1..280) and `moderation_status_valid`
  (`accepted` only).
- `ix_chat_messages_match_created` on `(match_id, created_at, id)` supports
  history and cursor pagination; `ix_chat_messages_user_created` on
  `(user_id, created_at)`.

Chat write path and rate limit (outside PostgreSQL durable state but enforced
before persistence):

- `POST /api/matches/:id/chat` requires auth; body only `{text}`; input is
  sanitized (CRLF/CR/LF/tab → space, control characters removed, whitespace
  collapsed) and length validated 1..280 before the handler proceeds. The
  response/public shape is `{id, match_id, user:{name}, text, created_at}`.
- Redis atomic Lua sliding-window limiter key `rl:chat:<user_id>` defaults to
  5 messages per rolling 10 seconds (`CHAT_RATE_LIMIT_*`); fail-open is
  disabled, so Redis failure returns `503` before moderation. The 6th attempt
  returns `429` with numeric `Retry-After`. The limiter runs **before**
  moderation, so moderation-rejected attempts consume slots (documented and
  tested). Rejected messages (HTTP `422`) and moderation-unavailable failures
  (HTTP `503`, including missing Gemini key) are never inserted and never emit
  outbox events.
- Accepted persistence inserts the `chat_messages` row and its `chat`
  `outbox_events` row in one transaction with the match's live cycle id (or
  `NULL` if no live cycle exists). The existing outbox publisher publishes the
  payload live over Redis Pub/Sub/WS; history is served from PostgreSQL.

## Tables added in `0004_grounded_ai` (Phase 5)

### `ai_jobs`

Durable background queue for grounded AI work. Jobs are inserted in the same
transaction as the scoring state change (one `commentary` job per ball, one
`innings_summary` job per completed innings) and drained by the separate
`ai-worker` process with a renewable database lease; ball delivery never waits
for AI.

| Column | Type | Notes |
|---|---|---|
| `id` | `bigint` | Identity PK |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE` |
| `ball_id` | `uuid` FK → `balls.id` | Nullable; `ON DELETE CASCADE`; set only for `commentary` jobs |
| `innings_id` | `uuid` FK → `innings.id` | Nullable; `ON DELETE CASCADE`; set only for `innings_summary` jobs |
| `kind` | `varchar(24)` | CHECK `commentary` / `innings_summary` |
| `status` | `varchar(16)` | Default `pending`; CHECK `pending`, `processing`, `completed`, `failed` |
| `attempts` | `smallint` | Default `0`; CHECK `>= 0`; incremented on each claim |
| `available_at` | `timestamptz` | Server default `now()`; retry backoff / eligibility time |
| `locked_at` | `timestamptz` | Nullable; set on claim and renewed while the provider call runs; acts as the fencing token for result persistence |
| `last_error` | `varchar(500)` | Nullable; safe error class/summary for failed attempts |
| `created_at` / `updated_at` | `timestamptz` | UTC, server defaults. |

Constraints and indexes:

- CHECK `kind_valid` (`commentary`/`innings_summary`), `status_valid`
  (`pending`/`processing`/`completed`/`failed`), `attempts_non_negative`
  (`attempts >= 0`) and `target_consistent`:
  `(kind = 'commentary' AND ball_id IS NOT NULL AND innings_id IS NULL) OR
  (kind = 'innings_summary' AND innings_id IS NOT NULL AND ball_id IS NULL)`.
- Unique partial index `uq_ai_jobs_commentary_ball` on `ball_id` WHERE
  `kind = 'commentary'` — at most one commentary job per ball.
- Unique partial index `uq_ai_jobs_innings_summary` on `innings_id` WHERE
  `kind = 'innings_summary'` — at most one summary job per innings.
- Claim index `ix_ai_jobs_claim` on `(status, available_at, id)`;
  `ix_ai_jobs_match_created` on `(match_id, created_at)`.

Worker lease/fencing and retry rules:

- Claim: `FOR UPDATE SKIP LOCKED` on due `pending` rows (or expired
  `processing` leases), set `status = 'processing'`, increment `attempts`, set
  `locked_at`; renew the lease while the provider call runs outside any
  database transaction.
- Expired `processing` jobs are reclaimable; expired jobs at/above
  `AI_WORKER_MAX_ATTEMPTS` become `failed` using
  `coalesce(last_error, <lease-expired error>)`.
- Provider/missing-key/invalid-output failures settle immediately as labelled
  deterministic fallback (no retries). Unexpected job errors record
  `last_error`, set `available_at` with exponential backoff from
  `AI_WORKER_RETRY_SECONDS`, and become `failed` after
  `AI_WORKER_MAX_ATTEMPTS`.
- Result persistence requires `status = 'processing'` and the matching
  `locked_at` token, so a stale worker cannot overwrite a reclaimed job;
  result row + outbox event are written in that one fenced transaction.
- Idempotent: unique result constraints (`ai_commentary.ball_id`,
  `innings_summaries.innings_id`), unique partial job indexes and
  `ON CONFLICT DO NOTHING` prevent duplicate rows/events even when a completed
  or conflicting job is reprocessed.

Backfill: `0004_grounded_ai` inserts pending `commentary` jobs for all
pre-existing `balls` and pending `innings_summary` jobs for all completed
`innings`, using `ON CONFLICT DO NOTHING` so re-running is safe with the unique
partial indexes. The worker drains this backlog asynchronously (with no key
these settle as labelled fallbacks). Downgrade drops the AI tables and removes
`commentary`/`innings_summary` outbox rows before restoring the eight-type
CHECK.

### `ai_commentary`

Persisted grounded commentary; at most one row per ball.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE` |
| `ball_id` | `uuid` FK → `balls.id` | `ON DELETE CASCADE`; unique (`uq_ai_commentary_ball_id`) |
| `innings_id` | `uuid` FK → `innings.id` | `ON DELETE CASCADE` |
| `innings_number`, `over_number`, `delivery_in_over` | `smallint` | Copied from the ball for efficient read models |
| `seq` | `bigint` | Ball `seq` (global identity); ordering/cursor column |
| `text` | `varchar(700)` | CHECK `char_length(text) BETWEEN 1 AND 700` |
| `provider` | `varchar(24)` | CHECK `gemini` / `fallback` |
| `model` | `varchar(120)` | Nullable; set for real provider output, `NULL` for fallback |
| `is_fallback` | `boolean` | Default `false`; `true` for deterministic fallback text |
| `created_at` | `timestamptz` | Server default `now()` |

Index `ix_ai_commentary_match_seq` on `(match_id, seq)` serves ascending
history and `after_seq` cursor reads. Provider/missing-key/invalid-output paths
always store `provider = 'fallback'`, `is_fallback = true`, `model = NULL` —
fallback text is never labelled as Gemini output.

### `innings_summaries`

Persisted grounded summary for a completed innings; at most one row per
innings.

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_id` | `varchar(64)` FK → `matches.id` | `ON DELETE CASCADE` |
| `cycle_id` | `uuid` FK → `match_cycles.id` | `ON DELETE CASCADE` |
| `innings_id` | `uuid` FK → `innings.id` | `ON DELETE CASCADE`; unique (`uq_innings_summaries_innings_id`) |
| `innings_number` | `smallint` | `1` or `2` |
| `highlights` | `jsonb` | Array of three grounded highlight strings; CHECK `jsonb_array_length(highlights) = 3` |
| `provider` | `varchar(24)` | CHECK `gemini` / `fallback` |
| `model` | `varchar(120)` | Nullable; `NULL` for fallback |
| `is_fallback` | `boolean` | Default `false` |
| `created_at` | `timestamptz` | Server default `now()` |

Index `ix_innings_summaries_match_created` on `(match_id, created_at)` serves
newest-first summary history. Highlights are validated as three distinct
grounded statements before persistence or fallback construction.

Ask-the-Match (`POST /api/matches/:id/ask`) does not persist answers: it reads
persisted match facts through controlled retrieval, uses the same provider and
validators, and returns grounded answers or labelled deterministic fallbacks /
fixed refusals in the HTTP response only.

## Table from Phase 1

`users` — `id` uuid PK, unique lowercase `email varchar(320)`, `name`,
`password_hash` (Argon2id), `role` CHECK `fan`/`admin`, `is_active`, UTC
timestamps. Authorization reloads this row on every authenticated request.

## Planned tables (later phases, not yet created)

`push_subscriptions`.

Planned invariants (not yet implemented):

- Web Push subscriptions and delivery state in PostgreSQL (Phase 6).

## Replay and verification

`backend/app/services/cricket_engine.py` provides the pure scoring rules and
`replay_innings`, which rebuilds batting/bowling figures, extras, fall of
wickets, current-over deliveries, strike/bowler state and completion from raw
`balls` rows plus the two team rosters. `GET /api/matches/:id/scorecard` and
`GET /api/matches/:id/stats` use that replay rather than trusting projections.

Integration tests independently replay persisted rows with
`backend/tests/cricket_reference.py` (no application engine imports) and assert
exact agreement with persisted `innings` projections, API scorecards and API
stats, including extras, wickets, run-outs, maidens, economy-rate figures and
fall of wickets.

Phase 4 integration tests (`backend/tests/test_predictions.py`,
`test_chat.py`, `test_moderation.py`, `test_realtime_ws.py`) run against the
real migrated `krikbuzz_test` PostgreSQL database and Redis DB 15. They verify
prediction uniqueness/conflict handling, shared match-row-lock serialization
against delivery writes, exact settlement scores with extras, idempotent
re-scoring attempts and reconcile recovery, terminal partial-over settlement,
deterministic leaderboard ranking/tie-break/accuracy, chat sanitization and
one-transaction message + outbox atomicity, moderation fail-closed behavior,
atomic per-user rate limiting including concurrent requests, and WS delivery
of live chat/leaderboard events with balls-only `seq` replay.

Phase 5 tests (`backend/tests/test_ai_grounding.py`,
`test_ai_provider.py`, `test_ai_api.py` and the extended
`test_realtime_ws.py`; 74 new collected tests in the 277-test suite) verify
grounding/validation against persisted facts, deterministic labelled fallbacks
for every delivery/summary/Ask shape, declared `ai_jobs` enqueue in the
ball/innings transaction, worker claim/lease/renewal/fencing/retry/backoff and
idempotent result + outbox persistence, commentary/summaries history ordering
and bounds, Ask auth/validation/refusal/fallback/per-user rate limiting
(fail-closed and `429` headers), mocked-HTTP Gemini provider framing and
failure mapping, and live WS delivery of `commentary`/`innings_summary` frames
while handshake replay remains balls-only. The test database truncation
includes `ai_jobs`, `ai_commentary` and `innings_summaries`. Real-key Gemini
smoke remains unrun on this machine (no key available); live stack verification
observed labelled fallback rows only, and no real AI-generated verdict is
claimed. See `docs/PHASE5_FINAL_VERIFICATION.md`.
