"""Real Redis/PostgreSQL tests for leader lease, fencing and simulator loop."""

from __future__ import annotations

import asyncio
import random
import time
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

import pytest
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.models.match import Match, MatchCycle, Player, Team
from app.models.scoring import Ball, Innings, OutboxEvent
from app.services.cricket_engine import DeliverySpec
from app.services.scoring_service import DeliveryContext
from app.simulator.demo_data import DEMO_MATCH_ID
from app.simulator.lease import (
    SIMULATOR_FENCE_KEY,
    SIMULATOR_HEARTBEAT_KEY,
    SIMULATOR_LEASE_KEY,
    LeaderLease,
)
from app.simulator.outcomes import DemoOutcomeGenerator
from app.simulator.runner import DemoSimulator
from tests.cricket_helpers import (
    count_rows,
    initialize_demo,
    load_ball_rows,
    load_cycle,
    load_demo_teams,
    load_innings_rows,
)
from tests.cricket_reference import replay_innings_reference

ChooserFn = Callable[[DeliveryContext], DeliverySpec]
SleepFn = Callable[[float], Awaitable[object]]


def make_settings(**overrides: float) -> Settings:
    values: dict[str, float] = {
        "simulator_interval_seconds": 0.02,
        "simulator_lease_ttl_seconds": 2.5,
        "simulator_retry_seconds": 0.02,
    }
    values.update(overrides)
    return get_settings().model_copy(update=values)


def make_simulator(
    *,
    settings: Settings,
    rng_seed: int = 2026,
    chooser: ChooserFn | None = None,
    sleep: SleepFn | None = None,
) -> DemoSimulator:
    return DemoSimulator(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=settings,
        chooser=chooser,
        rng=random.Random(rng_seed),
        sleep=sleep,
    )


def assert_contiguous_positions(balls: Sequence[Ball]) -> None:
    """Persisted rows must have contiguous global seq and per-innings positions."""
    assert [ball.seq for ball in balls] == list(range(1, len(balls) + 1))
    by_innings: dict[uuid.UUID, list[Ball]] = defaultdict(list)
    for ball in balls:
        by_innings[ball.innings_id].append(ball)
    for innings_balls in by_innings.values():
        over, legal, delivery = 1, 0, 1
        for ball in innings_balls:
            assert (ball.over_number, ball.delivery_in_over) == (over, delivery)
            if ball.is_legal:
                legal += 1
                assert ball.legal_ball_in_over == legal
                if legal == 6:
                    over += 1
                    legal = 0
                    delivery = 1
                else:
                    delivery += 1
            else:
                assert ball.legal_ball_in_over is None
                delivery += 1


async def _outbox_events() -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        events = list(
            await session.scalars(select(OutboxEvent).order_by(OutboxEvent.id))
        )
        session.expunge_all()
        return events


async def _fencing_token() -> int:
    async with get_session_factory()() as session:
        match = await session.get(Match, DEMO_MATCH_ID)
        assert match is not None
        return int(match.fencing_token)


async def test_leader_lease_grants_one_owner_and_failed_attempts_use_no_tokens() -> (
    None
):
    redis = get_redis()
    contenders = [
        LeaderLease(redis, ttl_ms=2_000, owner_id=f"contender-{index}")
        for index in range(8)
    ]
    tokens = await asyncio.gather(*(lease.try_acquire() for lease in contenders))
    assert sum(token is not None for token in tokens) == 1
    winner_index = next(
        index for index, token in enumerate(tokens) if token is not None
    )
    winner = contenders[winner_index]
    assert tokens[winner_index] == 1
    assert winner.is_leader
    assert await redis.get(SIMULATOR_LEASE_KEY) == f"1:{winner.owner_id}"
    assert await redis.get(SIMULATOR_FENCE_KEY) == "1"
    assert await winner.renew() is True

    # Releasing a lease that was never acquired must not affect the leader.
    for index, lease in enumerate(contenders):
        if index != winner_index:
            assert lease.token is None
            await lease.release()
    assert await redis.get(SIMULATOR_LEASE_KEY) == f"1:{winner.owner_id}"
    assert await winner.renew() is True

    await winner.release()
    assert winner.is_leader is False
    assert await redis.get(SIMULATOR_LEASE_KEY) is None
    assert await redis.get(SIMULATOR_FENCE_KEY) == "1"

    next_leader = LeaderLease(redis, ttl_ms=2_000, owner_id="next")
    assert await next_leader.try_acquire() == 2
    assert await redis.get(SIMULATOR_LEASE_KEY) == "2:next"
    await next_leader.release()


async def test_lease_expiry_renewal_failure_and_takeover() -> None:
    redis = get_redis()
    first = LeaderLease(redis, ttl_ms=80, owner_id="first")
    assert await first.try_acquire() == 1
    assert await first.renew() is True

    await asyncio.sleep(0.2)
    # The key expired in Redis; the former leader must notice on renewal.
    assert await first.renew() is False
    assert first.is_leader is False

    second = LeaderLease(redis, ttl_ms=2_000, owner_id="second")
    assert await second.try_acquire() == 2
    assert second.is_leader
    assert await second.renew() is True
    # While the new leader holds the lease, the old object cannot acquire it.
    assert await first.try_acquire() is None

    # Even a stale holder replaying its old value cannot release the new lease.
    stale = LeaderLease(redis, ttl_ms=2_000, owner_id="first")
    stale.token = 1
    stale._value = "1:first"
    await stale.release()
    assert await redis.get(SIMULATOR_LEASE_KEY) == "2:second"
    assert await second.renew() is True
    await second.release()
    assert await redis.get(SIMULATOR_LEASE_KEY) is None


async def test_fence_floor_synchronizes_after_redis_data_loss() -> None:
    redis = get_redis()
    first = LeaderLease(redis, ttl_ms=1_000, owner_id="first")
    assert await first.try_acquire() == 1
    await first.release()
    await redis.delete(SIMULATOR_FENCE_KEY)

    assert await first.ensure_fence_at_least(7) == 7
    assert await redis.get(SIMULATOR_FENCE_KEY) == "7"
    # Never lower the fence below the recovery floor.
    assert await first.ensure_fence_at_least(3) == 7
    assert await redis.get(SIMULATOR_FENCE_KEY) == "7"

    second = LeaderLease(redis, ttl_ms=1_000, owner_id="second")
    assert await second.try_acquire() == 8
    await second.release()
    with pytest.raises(ValueError):
        await first.ensure_fence_at_least(-1)


class _UnavailableRedis:
    async def eval(self, *args: object, **kwargs: object) -> object:
        raise RedisError("redis unavailable")


async def test_lease_fails_closed_when_redis_is_unavailable() -> None:
    broken = cast(Redis, _UnavailableRedis())
    lease = LeaderLease(broken, ttl_ms=1_000, owner_id="offline")
    assert await lease.try_acquire() is None
    assert not lease.is_leader

    lease.token = 1
    lease._value = "1:offline"
    assert await lease.renew() is False
    assert not lease.is_leader
    assert await lease.ensure_fence_at_least(4) is None
    # Release swallows the Redis outage and still clears local ownership.
    lease.token = 1
    lease._value = "1:offline"
    await lease.release()
    assert not lease.is_leader


def test_simulator_interval_setting_caps_gap_at_three_seconds() -> None:
    defaults = get_settings()
    assert 0 < defaults.simulator_interval_seconds <= 3.0
    assert Settings(simulator_interval_seconds=3.0).simulator_interval_seconds == 3.0
    with pytest.raises(ValidationError):
        Settings(simulator_interval_seconds=3.01)
    with pytest.raises(ValidationError):
        Settings(simulator_interval_seconds=0)
    with pytest.raises(ValidationError):
        Settings(simulator_lease_ttl_seconds=1.5)


async def test_simulator_initializes_match_and_persists_with_loop_interval() -> None:
    redis = get_redis()
    waits: list[float] = []

    async def recording_sleep(seconds: float) -> None:
        waits.append(seconds)
        await asyncio.sleep(0)

    settings = make_settings(simulator_interval_seconds=0.05)
    simulator = make_simulator(settings=settings, rng_seed=11, sleep=recording_sleep)
    deliveries = await simulator.run(max_deliveries=5)
    assert deliveries == 5
    assert simulator.deliveries == 5
    # Wait between consecutive deliveries, never after the final one.
    assert waits == [0.05, 0.05, 0.05, 0.05]

    assert await count_rows(Match) == 1
    assert await count_rows(Team) == 2
    assert await count_rows(Player) == 22
    assert await count_rows(MatchCycle) == 1
    assert await count_rows(Innings) == 1
    assert await count_rows(Ball) == 5

    balls = await load_ball_rows()
    assert_contiguous_positions(balls)
    assert balls[-1].created_at >= balls[0].created_at
    allowed_types = {
        "dot",
        "runs",
        "four",
        "six",
        "wide",
        "no_ball",
        "bye",
        "leg_bye",
        "wicket",
    }
    assert {ball.delivery_type for ball in balls} <= allowed_types
    assert all(
        ball.extra_type in {None, "wide", "no_ball", "bye", "leg_bye"} for ball in balls
    )

    events = await _outbox_events()
    by_type: dict[str, int] = defaultdict(int)
    for event in events:
        by_type[event.event_type] += 1
    assert by_type["match_started"] == 1
    assert by_type["cycle_started"] == 1
    assert by_type["innings_started"] == 1
    assert by_type["ball"] == 5

    assert await _fencing_token() == 1
    assert await redis.get(SIMULATOR_LEASE_KEY) is None
    assert await redis.get(SIMULATOR_FENCE_KEY) == "1"
    assert await redis.get(SIMULATOR_HEARTBEAT_KEY) == "1:5"


async def test_simulator_real_timer_persists_before_three_second_deadline() -> None:
    redis = get_redis()
    settings = make_settings(
        simulator_interval_seconds=0.05, simulator_retry_seconds=0.01
    )
    simulator = make_simulator(settings=settings, rng_seed=3)
    started = time.monotonic()
    deliveries = await asyncio.wait_for(simulator.run(max_deliveries=3), timeout=10)
    elapsed = time.monotonic() - started
    assert deliveries == 3
    # Two real 50 ms waits between three deliveries; allow scheduling jitter.
    assert elapsed >= 0.08
    assert elapsed < 5.0

    balls = await load_ball_rows()
    assert_contiguous_positions(balls)
    gaps = [
        (balls[index].created_at - balls[index - 1].created_at).total_seconds()
        for index in range(1, len(balls))
    ]
    assert all(0 <= gap <= 3.0 for gap in gaps)
    assert await redis.get(SIMULATOR_LEASE_KEY) is None


async def test_two_simulators_share_leadership_without_duplicate_deliveries() -> None:
    settings = make_settings(
        simulator_interval_seconds=0.01, simulator_retry_seconds=0.01
    )
    first = make_simulator(settings=settings, rng_seed=17)
    second = make_simulator(settings=settings, rng_seed=29)
    first_deliveries, second_deliveries = await asyncio.wait_for(
        asyncio.gather(
            first.run(max_deliveries=4),
            second.run(max_deliveries=4),
        ),
        timeout=30,
    )
    assert first_deliveries == 4
    assert second_deliveries == 4
    assert await count_rows(Match) == 1
    assert await count_rows(MatchCycle) == 1
    assert await count_rows(Innings) == 1
    assert await count_rows(Ball) == 8

    balls = await load_ball_rows()
    assert_contiguous_positions(balls)
    assert len({(b.innings_id, b.over_number, b.delivery_in_over) for b in balls}) == 8
    assert len({ball.id for ball in balls}) == 8

    events = await _outbox_events()
    by_type: dict[str, int] = defaultdict(int)
    for event in events:
        by_type[event.event_type] += 1
    assert by_type["match_started"] == 1
    assert by_type["cycle_started"] == 1
    assert by_type["innings_started"] == 1
    assert by_type["ball"] == 8
    assert len({event.ball_id for event in events if event.event_type == "ball"}) == 8

    redis = get_redis()
    # Both workers led in turn, claiming tokens 1 and 2.
    assert await _fencing_token() == 2
    assert await redis.get(SIMULATOR_FENCE_KEY) == "2"
    assert await get_redis().get(SIMULATOR_LEASE_KEY) is None
    assert first.lease.token is None
    assert second.lease.token is None
    heartbeat = await redis.get(SIMULATOR_HEARTBEAT_KEY)
    assert heartbeat is not None
    assert heartbeat.startswith("2:")


async def test_simulator_restart_resumes_state_from_postgres() -> None:
    settings = make_settings(
        simulator_interval_seconds=0.01, simulator_retry_seconds=0.01
    )
    first = make_simulator(settings=settings, rng_seed=101)
    assert await first.run(max_deliveries=4) == 4

    first_balls = await load_ball_rows()
    assert len(first_balls) == 4
    assert_contiguous_positions(first_balls)
    snapshot = [
        (ball.seq, ball.id, ball.innings_id, ball.total_runs, ball.delivery_type)
        for ball in first_balls
    ]
    innings_rows = await load_innings_rows()
    assert len(innings_rows) == 1
    live = innings_rows[0]
    assert live.status == "in_progress"
    last_ball = first_balls[-1]

    captured: list[DeliveryContext] = []
    generator = DemoOutcomeGenerator(random.Random(202))

    def recording_chooser(context: DeliveryContext) -> DeliverySpec:
        if not captured:
            captured.append(context)
        return generator.choose(context)

    second = make_simulator(settings=settings, rng_seed=777, chooser=recording_chooser)
    assert await second.run(max_deliveries=3) == 3

    assert len(captured) == 1
    context = captured[0]
    assert context.match_id == DEMO_MATCH_ID
    assert context.cycle_number == 1
    assert context.innings_number == live.innings_number
    assert context.total_runs == live.total_runs
    assert context.wickets == live.wickets
    assert context.legal_balls == live.legal_balls
    assert context.striker_id == live.current_striker_id
    assert context.non_striker_id == live.non_striker_id
    assert context.current_bowler_id == live.current_bowler_id
    expected_over = live.legal_balls // 6 + 1
    expected_delivery = (
        1 if live.legal_balls % 6 == 0 else last_ball.delivery_in_over + 1
    )
    assert context.over_number == expected_over
    assert context.delivery_in_over == expected_delivery
    assert context.needs_new_bowler is (expected_delivery == 1)
    if expected_delivery == 1:
        assert context.previous_over_bowler_id == last_ball.bowler_id
    else:
        assert context.previous_over_bowler_id is None
    legal_counts: dict[uuid.UUID, int] = defaultdict(int)
    for ball in first_balls:
        if ball.is_legal:
            legal_counts[ball.bowler_id] += 1
    for player in context.bowling_players:
        assert player.legal_balls_bowled == legal_counts.get(player.id, 0)

    all_balls = await load_ball_rows()
    assert len(all_balls) == 7
    assert_contiguous_positions(all_balls)
    assert [
        (ball.seq, ball.id, ball.innings_id, ball.total_runs, ball.delivery_type)
        for ball in all_balls[:4]
    ] == snapshot
    assert second.deliveries == 3

    assert await count_rows(Match) == 1
    assert await count_rows(MatchCycle) == 1
    events = await _outbox_events()
    assert len([event for event in events if event.event_type == "ball"]) == 7
    assert len([event for event in events if event.event_type == "match_started"]) == 1
    assert len([event for event in events if event.event_type == "cycle_started"]) == 1
    assert (
        len([event for event in events if event.event_type == "innings_started"]) == 1
    )
    assert await _fencing_token() == 2


async def test_simulator_recovers_when_redis_fence_lags_postgres() -> None:
    await initialize_demo()
    async with get_session_factory()() as session:
        async with session.begin():
            match = await session.get(Match, DEMO_MATCH_ID)
            assert match is not None
            match.fencing_token = 40

    redis = get_redis()
    await redis.delete(
        SIMULATOR_LEASE_KEY, SIMULATOR_FENCE_KEY, SIMULATOR_HEARTBEAT_KEY
    )
    settings = make_settings(
        simulator_interval_seconds=0.01, simulator_retry_seconds=0.01
    )
    simulator = make_simulator(settings=settings, rng_seed=5)
    deliveries = await asyncio.wait_for(simulator.run(max_deliveries=1), timeout=15)
    assert deliveries == 1
    assert simulator.lease.token is None

    # Redis restarted its counter at 1; token 1 was rejected by Postgres (40),
    # then the floor was restored and the next token was 41.
    assert await redis.get(SIMULATOR_FENCE_KEY) == "41"
    assert await redis.get(SIMULATOR_HEARTBEAT_KEY) == "41:1"
    assert await redis.get(SIMULATOR_LEASE_KEY) is None
    assert await _fencing_token() == 41
    balls = await load_ball_rows()
    assert len(balls) == 1
    assert balls[0].seq == 1
    assert [event.event_type for event in await _outbox_events()].count("ball") == 1


async def test_seeded_simulator_completes_t20_cycle_and_continues_sequence() -> None:
    settings = make_settings(
        simulator_interval_seconds=0.001,
        simulator_retry_seconds=0.001,
        simulator_lease_ttl_seconds=5.0,
    )
    generator = DemoOutcomeGenerator(random.Random(42))
    simulator_holder: list[DemoSimulator] = []
    stop_requested = False

    def chooser(context: DeliveryContext) -> DeliverySpec:
        nonlocal stop_requested
        if context.cycle_number >= 2 and not stop_requested:
            stop_requested = True
            simulator_holder[0].request_stop()
        return generator.choose(context)

    simulator = make_simulator(settings=settings, chooser=chooser)
    simulator_holder.append(simulator)
    started = time.monotonic()
    deliveries = await asyncio.wait_for(simulator.run(), timeout=120)
    elapsed = time.monotonic() - started
    assert stop_requested is True
    assert deliveries == simulator.deliveries
    # Cycle 1 plus one delivery in cycle 2; a realistic T20 cycle is well
    # inside this bound.
    assert 130 <= deliveries <= 500
    assert elapsed < 110

    balls = await load_ball_rows()
    assert len(balls) == deliveries
    assert_contiguous_positions(balls)

    cycle_one = await load_cycle(1)
    cycle_two = await load_cycle(2)
    assert cycle_one is not None and cycle_two is not None
    assert cycle_one.status == "completed"
    assert cycle_one.completed_at is not None
    assert cycle_one.result_summary
    assert cycle_two.status == "live"
    assert cycle_two.cycle_number == 2
    assert cycle_two.completed_at is None

    all_innings = await load_innings_rows()
    assert len(all_innings) == 3
    cycle_one_innings = [inn for inn in all_innings if inn.cycle_id == cycle_one.id]
    assert [inn.innings_number for inn in cycle_one_innings] == [1, 2]
    first_innings, second_innings = cycle_one_innings
    assert first_innings.status == "completed"
    assert first_innings.completed_at is not None
    assert second_innings.status == "completed"
    assert second_innings.completed_at is not None
    assert second_innings.target == first_innings.total_runs + 1
    teams = await load_demo_teams()
    teams_by_id = {team.id: team for team in teams}
    assert first_innings.result_summary == (
        f"{teams_by_id[first_innings.batting_team_id].name} "
        f"{first_innings.total_runs}/{first_innings.wickets} "
        f"({first_innings.legal_balls // 6}."
        f"{first_innings.legal_balls % 6} overs)"
    )
    assert cycle_one.result_summary == second_innings.result_summary
    assert second_innings.result_summary is not None
    assert (
        " won by " in second_innings.result_summary
        or second_innings.result_summary == "Match tied"
    )

    cycle_one_balls = [ball for ball in balls if ball.cycle_id == cycle_one.id]
    cycle_two_balls = [ball for ball in balls if ball.cycle_id == cycle_two.id]
    assert len(cycle_one_balls) == deliveries - 1
    assert len(cycle_two_balls) == 1
    assert cycle_two_balls[0].seq == deliveries
    assert cycle_two_balls[0].seq > cycle_one_balls[-1].seq
    assert cycle_two_balls[0].cycle_id != cycle_one_balls[-1].cycle_id

    new_innings = [inn for inn in all_innings if inn.cycle_id == cycle_two.id]
    assert len(new_innings) == 1
    assert new_innings[0].innings_number == 1
    assert new_innings[0].status == "in_progress"
    assert cycle_two_balls[0].innings_id == new_innings[0].id

    # Independently replay both completed innings from persisted deliveries and
    # verify realistic generated cricket plus exact agreement.
    first_reference = replay_innings_reference(
        innings_number=1,
        balls=[ball for ball in cycle_one_balls if ball.innings_id == first_innings.id],
        batting_players=teams_by_id[first_innings.batting_team_id].players,
        bowling_players=teams_by_id[first_innings.bowling_team_id].players,
        target=None,
        status="completed",
    )
    second_reference = replay_innings_reference(
        innings_number=2,
        balls=[
            ball for ball in cycle_one_balls if ball.innings_id == second_innings.id
        ],
        batting_players=teams_by_id[second_innings.batting_team_id].players,
        bowling_players=teams_by_id[second_innings.bowling_team_id].players,
        target=first_innings.total_runs + 1,
        status="completed",
    )
    for innings_row, reference in (
        (first_innings, first_reference),
        (second_innings, second_reference),
    ):
        assert reference["completed"] is True
        assert reference["total_runs"] == innings_row.total_runs
        assert reference["wickets"] == innings_row.wickets
        assert reference["legal_balls"] == innings_row.legal_balls
        assert (
            reference["overs"]
            == f"{innings_row.legal_balls // 6}.{innings_row.legal_balls % 6}"
        )
        assert reference["extras"]["wides"] == innings_row.extras_wides
        assert reference["extras"]["no_balls"] == innings_row.extras_no_balls
        assert reference["extras"]["byes"] == innings_row.extras_byes
        assert reference["extras"]["leg_byes"] == innings_row.extras_leg_byes
    assert 30 <= first_reference["total_runs"] <= 260
    assert 0 <= first_reference["wickets"] <= 10
    assert first_reference["extras"]["total"] >= 0
    assert len({ball.delivery_type for ball in cycle_one_balls}) >= 4
    assert sum(1 for ball in cycle_one_balls if ball.batter_runs == 4) >= 1
    assert sum(1 for ball in cycle_one_balls if ball.is_wicket) == (
        first_innings.wickets + second_innings.wickets
    )
    # Both innings end either at 10 wickets or after 20 overs (or chasing).
    assert first_innings.wickets == 10 or first_innings.legal_balls == 120
    assert (
        second_innings.wickets == 10
        or second_innings.legal_balls == 120
        or second_innings.total_runs >= (second_innings.target or 0)
    )

    events = await _outbox_events()
    by_type: dict[str, list[OutboxEvent]] = defaultdict(list)
    for event in events:
        by_type[event.event_type].append(event)
    assert len(by_type["ball"]) == deliveries
    assert [event.seq for event in by_type["ball"]] == list(range(1, deliveries + 1))
    assert len({event.ball_id for event in by_type["ball"]}) == deliveries
    assert len(by_type["match_started"]) == 1
    assert len(by_type["cycle_started"]) == 2
    assert len(by_type["cycle_completed"]) == 1
    assert by_type["cycle_completed"][0].payload["cycle_number"] == 1
    assert (
        by_type["cycle_completed"][0].payload["result_summary"]
        == cycle_one.result_summary
    )
    assert len(by_type["innings_started"]) == 3
    assert len(by_type["innings_completed"]) == 2
    assert by_type["innings_completed"][0].payload["innings_number"] == 1
    assert by_type["innings_completed"][1].payload["innings_number"] == 2

    redis = get_redis()
    assert await redis.get(SIMULATOR_LEASE_KEY) is None
    assert await _fencing_token() == 1
