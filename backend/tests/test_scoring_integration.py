"""Integration tests for scoring persistence, replay APIs and admin simulate."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import get_session_factory
from app.models.match import Match, MatchCycle, Player, Team
from app.models.scoring import Ball, Innings, OutboxEvent
from app.services.cricket_engine import DeliverySpec, ScoringError
from app.services.scoring_service import (
    MatchNotFoundError,
    StaleSimulatorLeaseError,
    claim_fencing_token,
    ensure_demo_match,
    generate_delivery,
    get_fencing_token,
    record_delivery,
)
from tests.cricket_helpers import (
    count_rows,
    deliver,
    deliver_sequence,
    initialize_demo,
    load_ball_rows,
    load_cycle,
    load_demo_teams,
    load_innings_rows,
)
from tests.cricket_reference import replay_innings_reference
from tests.helpers import (
    GOOD_PASSWORD,
    auth_header,
    create_user_direct,
    signup,
    unique_email,
)

DEMO_MATCH_NAME = "Mumbai Mavericks vs Chennai Chargers"


async def _outbox_events() -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        rows = list(await session.scalars(select(OutboxEvent).order_by(OutboxEvent.id)))
        session.expunge_all()
        return rows


async def _match_row() -> Match:
    async with get_session_factory()() as session:
        match = await session.get(Match, "demo")
        assert match is not None
        session.expunge(match)
        return match


def _reference_for_first_innings(
    balls: list[Ball],
    teams: list[Team],
    *,
    status: str,
    target: int | None = None,
) -> dict:
    return replay_innings_reference(
        innings_number=1,
        balls=balls,
        batting_players=teams[0].players,
        bowling_players=teams[1].players,
        target=target,
        status=status,
    )


def _assert_projection_matches_reference(innings: Innings, reference: dict) -> None:
    assert innings.total_runs == reference["total_runs"]
    assert innings.wickets == reference["wickets"]
    assert innings.legal_balls == reference["legal_balls"]
    assert innings.extras_wides == reference["extras"]["wides"]
    assert innings.extras_no_balls == reference["extras"]["no_balls"]
    assert innings.extras_byes == reference["extras"]["byes"]
    assert innings.extras_leg_byes == reference["extras"]["leg_byes"]
    assert innings.current_striker_id == reference["striker_id"]
    assert innings.non_striker_id == reference["non_striker_id"]
    assert innings.current_bowler_id == reference["bowler_id"]
    assert innings.next_batting_order == reference["next_batting_order"]


def _assert_scorecard_innings_matches_reference(
    api_innings: dict,
    reference: dict,
    *,
    innings: Innings,
    names: dict[uuid.UUID, str],
) -> None:
    assert api_innings["innings_number"] == reference["innings_number"]
    assert api_innings["status"] == reference["status"]
    assert api_innings["completed"] == reference["completed"]
    assert api_innings["total_runs"] == reference["total_runs"]
    assert api_innings["wickets"] == reference["wickets"]
    assert api_innings["legal_balls"] == reference["legal_balls"]
    assert api_innings["overs"] == reference["overs"]
    assert api_innings["run_rate"] == pytest.approx(reference["run_rate"])
    assert api_innings["target"] == reference["target"]
    assert api_innings["total_deliveries"] == reference["total_deliveries"]
    assert api_innings["last_seq"] == reference["last_seq"]
    assert api_innings["result_summary"] == innings.result_summary
    assert api_innings["needs_new_bowler"] == reference["needs_new_bowler"]
    assert api_innings["extras"] == {
        **reference["extras"],
        "total": reference["extras"]["total"],
    }
    assert (
        api_innings["current_over"]["over_number"]
        == reference["current_over"]["over_number"]
    )
    assert [
        item["seq"] for item in api_innings["current_over"]["deliveries"]
    ] == reference["current_over"]["seqs"]

    assert api_innings["current_striker_id"] == (
        str(reference["striker_id"]) if reference["striker_id"] else None
    )
    assert api_innings["current_striker_name"] == (
        names.get(reference["striker_id"])
        if reference["striker_id"] is not None
        else None
    )
    assert api_innings["non_striker_id"] == (
        str(reference["non_striker_id"]) if reference["non_striker_id"] else None
    )
    assert api_innings["non_striker_name"] == (
        names.get(reference["non_striker_id"])
        if reference["non_striker_id"] is not None
        else None
    )
    assert api_innings["current_bowler_id"] == (
        str(reference["bowler_id"]) if reference["bowler_id"] else None
    )
    assert api_innings["current_bowler_name"] == (
        names.get(reference["bowler_id"])
        if reference["bowler_id"] is not None
        else None
    )

    batting_by_id = {
        uuid.UUID(line["player_id"]): line for line in api_innings["batting"]
    }
    assert len(batting_by_id) == len(reference["batting"])
    for expected in reference["batting"]:
        line = batting_by_id[expected["player_id"]]
        assert line["name"] == expected["name"]
        assert line["batting_order"] == expected["batting_order"]
        assert line["did_bat"] == expected["did_bat"]
        assert line["runs"] == expected["runs"]
        assert line["balls_faced"] == expected["balls_faced"]
        assert line["fours"] == expected["fours"]
        assert line["sixes"] == expected["sixes"]
        assert line["is_out"] == expected["is_out"]
        assert line["dismissal"] == expected["dismissal"]
        expected_bowler = expected["dismissal_bowler_id"]
        actual_bowler = (
            uuid.UUID(line["dismissal_bowler_id"])
            if line["dismissal_bowler_id"] is not None
            else None
        )
        assert actual_bowler == expected_bowler
        assert line["dismissal_bowler_name"] == (
            names[expected_bowler] if expected_bowler is not None else None
        )
        if expected["strike_rate"] is None:
            assert line["strike_rate"] is None
        else:
            assert line["strike_rate"] == pytest.approx(expected["strike_rate"])

    bowling_by_id = {
        uuid.UUID(line["player_id"]): line for line in api_innings["bowling"]
    }
    assert set(bowling_by_id) == {line["player_id"] for line in reference["bowling"]}
    for expected in reference["bowling"]:
        line = bowling_by_id[expected["player_id"]]
        assert line["name"] == expected["name"]
        assert line["legal_balls"] == expected["legal_balls"]
        assert line["overs"] == expected["overs"]
        assert line["maidens"] == expected["maidens"]
        assert line["runs_conceded"] == expected["runs_conceded"]
        assert line["wickets"] == expected["wickets"]
        assert line["wides"] == expected["wides"]
        assert line["no_balls"] == expected["no_balls"]
        if expected["economy"] is None:
            assert line["economy"] is None
        else:
            assert line["economy"] == pytest.approx(expected["economy"])

    assert len(api_innings["fall_of_wickets"]) == len(reference["fall_of_wickets"])
    for actual, expected in zip(
        api_innings["fall_of_wickets"], reference["fall_of_wickets"], strict=True
    ):
        assert actual["wicket_number"] == expected["wicket_number"]
        assert actual["score"] == expected["score"]
        assert actual["over"] == expected["over"]
        assert actual["ball_seq"] == expected["ball_seq"]
        assert actual["batter_id"] == str(expected["batter_id"])
        assert actual["batter_name"] == expected["batter_name"]
        assert actual["dismissal"] == expected["dismissal"]
        assert actual["bowler_id"] == str(expected["bowler_id"])
        assert actual["bowler_name"] == expected["bowler_name"]


async def test_ensure_demo_match_initializes_once_and_is_idempotent() -> None:
    await initialize_demo()

    async with get_session_factory()() as session:
        match = await session.get(Match, "demo")
        assert match is not None
        assert match.name == DEMO_MATCH_NAME
        assert match.format == "T20"
        assert match.status == "live"
        assert match.is_simulated is True
        assert match.fencing_token == 0

        teams = list(
            await session.scalars(
                select(Team).where(Team.match_id == "demo").order_by(Team.display_order)
            )
        )
        assert [team.short_name for team in teams] == ["MUM", "CHE"]
        assert [team.name for team in teams] == [
            "Mumbai Mavericks",
            "Chennai Chargers",
        ]
        players_by_team = {}
        for team in teams:
            players = list(
                await session.scalars(
                    select(Player)
                    .where(Player.team_id == team.id)
                    .order_by(Player.batting_order)
                )
            )
            assert len(players) == 11
            assert [player.batting_order for player in players] == list(range(1, 12))
            bowlers = [player for player in players if player.bowling_order is not None]
            assert len(bowlers) == 6
            players_by_team[team.short_name] = players

        cycles = list(
            await session.scalars(
                select(MatchCycle).where(MatchCycle.match_id == "demo")
            )
        )
        assert len(cycles) == 1
        cycle = cycles[0]
        assert cycle.cycle_number == 1
        assert cycle.status == "live"
        assert cycle.completed_at is None

        innings_rows = list(
            await session.scalars(select(Innings).where(Innings.cycle_id == cycle.id))
        )
        assert len(innings_rows) == 1
        innings = innings_rows[0]
        assert innings.innings_number == 1
        assert innings.status == "in_progress"
        assert innings.batting_team_id == teams[0].id
        assert innings.bowling_team_id == teams[1].id
        assert innings.target is None
        assert innings.total_runs == 0
        assert innings.wickets == 0
        assert innings.legal_balls == 0
        assert innings.current_striker_id == players_by_team["MUM"][0].id
        assert innings.non_striker_id == players_by_team["MUM"][1].id
        assert innings.current_bowler_id is None
        assert innings.next_batting_order == 3
        team_ids = {team.id for team in teams}
        player_ids = [player.id for player in players_by_team["MUM"]]

    events = await _outbox_events()
    assert [event.event_type for event in events] == [
        "match_started",
        "cycle_started",
        "innings_started",
    ]
    assert events[0].payload["type"] == "match_started"
    assert events[0].payload["match_id"] == "demo"
    assert events[0].payload["is_simulated"] is True
    assert events[1].payload["cycle_number"] == 1
    assert events[1].payload["batting_team_id"] == str(teams[0].id)
    assert events[2].payload["innings_number"] == 1
    assert events[2].payload["striker_id"] == str(player_ids[0])
    assert events[2].payload["non_striker_id"] == str(player_ids[1])
    assert team_ids

    # A second initialization (for example a restarted simulator) must not
    # duplicate the match, roster, cycle, innings or lifecycle events.
    await initialize_demo()
    assert await count_rows(Match) == 1
    assert await count_rows(Team) == 2
    assert await count_rows(Player) == 22
    assert await count_rows(MatchCycle) == 1
    assert await count_rows(Innings) == 1
    assert await count_rows(Ball) == 0
    assert await count_rows(OutboxEvent) == 3


async def test_record_delivery_is_atomic_with_projection_and_outbox() -> None:
    await initialize_demo()
    recorded = await deliver(DeliverySpec(batter_runs=4))
    assert recorded.seq == 1
    assert recorded.match_id == "demo"
    assert recorded.cycle_number == 1
    assert recorded.innings_number == 1
    assert recorded.over_number == 1
    assert recorded.delivery_in_over == 1
    assert recorded.total_runs == 4
    assert recorded.wickets == 0
    assert recorded.legal_balls == 1
    assert recorded.overs == "0.1"
    assert not recorded.innings_completed
    assert not recorded.cycle_completed
    assert recorded.new_cycle_number is None

    balls = await load_ball_rows()
    assert len(balls) == 1
    ball = balls[0]
    assert ball.id == recorded.ball_id
    assert ball.match_id == "demo"
    assert ball.seq == 1
    assert ball.over_number == 1
    assert ball.delivery_in_over == 1
    assert ball.legal_ball_in_over == 1
    assert ball.batter_runs == 4
    assert ball.extra_runs == 0
    assert ball.total_runs == 4
    assert ball.extra_type is None
    assert ball.delivery_type == "four"
    assert ball.is_legal is True
    assert ball.is_wicket is False
    assert ball.wicket_type is None
    assert ball.dismissed_batter_id is None
    assert ball.innings_id == recorded.innings_id

    teams = await load_demo_teams()
    first_players = teams[0].players
    bowler_ids = {player.id for player in teams[1].players if player.bowling_order}
    assert ball.batter_id == first_players[0].id
    assert ball.non_striker_id == first_players[1].id
    assert ball.bowler_id in bowler_ids

    innings = (await load_innings_rows())[0]
    assert innings.id == recorded.innings_id
    assert innings.total_runs == 4
    assert innings.wickets == 0
    assert innings.legal_balls == 1
    assert innings.extras_wides == 0
    assert innings.extras_no_balls == 0
    assert innings.extras_byes == 0
    assert innings.extras_leg_byes == 0
    assert innings.current_striker_id == first_players[0].id
    assert innings.non_striker_id == first_players[1].id
    assert innings.current_bowler_id == ball.bowler_id
    assert innings.next_batting_order == 3

    events = await _outbox_events()
    assert [event.event_type for event in events] == [
        "match_started",
        "cycle_started",
        "innings_started",
        "ball",
    ]
    ball_event = events[-1]
    assert ball_event.ball_id == ball.id
    assert ball_event.seq == 1
    assert ball_event.cycle_id == recorded.cycle_id
    assert ball_event.payload["type"] == "ball"
    assert ball_event.payload["seq"] == 1
    assert ball_event.payload["ball_id"] == str(ball.id)
    assert ball_event.payload["match_id"] == "demo"
    assert ball_event.payload["innings_number"] == 1
    assert ball_event.payload["batter_id"] == str(ball.batter_id)
    assert ball_event.payload["bowler_id"] == str(ball.bowler_id)
    assert ball_event.payload["total_runs"] == 4
    assert ball_event.payload["batter_runs"] == 4
    assert ball_event.payload["score"] == {
        "total_runs": 4,
        "wickets": 0,
        "legal_balls": 1,
        "overs": "0.1",
    }
    assert ball_event.payload["innings_state"] == {
        "striker_id": str(first_players[0].id),
        "non_striker_id": str(first_players[1].id),
        "bowler_id": str(ball.bowler_id),
        "run_rate": pytest.approx(24.0),
    }

    # A failed transaction must not leave a ball, outbox event or projection
    # change behind.
    with pytest.raises(RuntimeError, match="force rollback"):
        async with get_session_factory()() as session:
            async with session.begin():
                await record_delivery(session, "demo", DeliverySpec(batter_runs=6))
                raise RuntimeError("force rollback")
    assert await count_rows(Ball) == 1
    assert await count_rows(OutboxEvent) == 4
    innings_after_rollback = (await load_innings_rows())[0]
    assert innings_after_rollback.total_runs == 4
    assert innings_after_rollback.legal_balls == 1
    assert innings_after_rollback.current_striker_id == first_players[0].id

    second = await deliver(DeliverySpec(batter_runs=0))
    assert second.seq > 1
    assert second.seq != recorded.seq
    assert await count_rows(Ball) == 2
    balls = await load_ball_rows()
    assert [ball.seq for ball in balls] == [1, second.seq]
    assert balls[1].delivery_in_over == 2
    assert balls[1].legal_ball_in_over == 2
    innings_after = (await load_innings_rows())[0]
    assert innings_after.total_runs == 4
    assert innings_after.legal_balls == 2
    assert innings_after.current_striker_id == first_players[0].id


async def test_over_rotation_bowler_rules_and_illegal_delivery_at_over_start() -> None:
    await initialize_demo()
    teams = await load_demo_teams()
    first_players = teams[0].players

    # A wide at the start of the over is illegal and must not make the
    # persistence layer think a new over has begun on delivery two.
    first = await deliver(DeliverySpec(extra_type="wide", extra_runs=1))
    assert first.over_number == 1
    assert first.delivery_in_over == 1
    assert first.total_runs == 1
    balls = await load_ball_rows()
    first_bowler = balls[0].bowler_id
    assert balls[0].legal_ball_in_over is None
    assert first_bowler in {
        player.id for player in teams[1].players if player.bowling_order
    }

    # Six legal dots continue the same over under the same bowler.
    more = await deliver_sequence([DeliverySpec() for _ in range(5)])
    assert all(recorded.over_number == 1 for recorded in more)
    assert [recorded.delivery_in_over for recorded in more] == [2, 3, 4, 5, 6]
    assert all(recorded.total_runs == 1 for recorded in more)
    assert all(item.legal_balls == index for index, item in enumerate(more, 1))
    balls = await load_ball_rows()
    assert len(balls) == 6
    assert {ball.bowler_id for ball in balls} == {first_bowler}
    assert [ball.legal_ball_in_over for ball in balls] == [None, 1, 2, 3, 4, 5]
    innings = (await load_innings_rows())[0]
    assert innings.legal_balls == 5
    assert innings.total_runs == 1

    seventh = await deliver(DeliverySpec())
    assert seventh.over_number == 1
    assert seventh.delivery_in_over == 7
    assert seventh.legal_balls == 6
    assert seventh.overs == "1.0"
    # Six legal dots after the wide: the strike swaps at the over end.
    assert seventh.wickets == 0
    balls = await load_ball_rows()
    assert all(ball.bowler_id == first_bowler for ball in balls)
    innings = (await load_innings_rows())[0]
    assert innings.legal_balls == 6
    assert innings.current_bowler_id == first_bowler
    assert innings.current_striker_id == first_players[1].id
    assert innings.non_striker_id == first_players[0].id

    # The next over must use a different bowler. Naming the previous bowler is
    # rejected and rolls back without persisting a ball.
    with pytest.raises(ScoringError, match="ineligible"):
        await deliver(
            DeliverySpec(bowler_id=first_bowler),
            match_id="demo",
        )
    assert await count_rows(Ball) == 7
    assert await count_rows(OutboxEvent) == 3 + 7

    non_bowler = next(
        player for player in teams[1].players if player.bowling_order is None
    )
    with pytest.raises(ScoringError, match="ineligible"):
        await deliver(DeliverySpec(bowler_id=non_bowler.id))
    assert await count_rows(Ball) == 7

    next_over = await deliver(DeliverySpec())
    assert next_over.over_number == 2
    assert next_over.delivery_in_over == 1
    assert next_over.legal_balls == 7
    assert next_over.overs == "1.1"
    balls = await load_ball_rows()
    second_bowler = balls[-1].bowler_id
    assert second_bowler != first_bowler
    assert second_bowler in {
        player.id for player in teams[1].players if player.bowling_order
    }

    # The bowler cannot be changed in the middle of an over.
    another_bowler = next(
        player
        for player in teams[1].players
        if player.bowling_order and player.id not in {first_bowler, second_bowler}
    )
    with pytest.raises(ScoringError, match="middle of an over"):
        await deliver(DeliverySpec(bowler_id=another_bowler.id))
    assert await count_rows(Ball) == 8
    mid_over = await deliver(DeliverySpec())
    assert mid_over.over_number == 2
    assert mid_over.delivery_in_over == 2
    assert (await load_ball_rows())[-1].bowler_id == second_bowler


async def test_full_cycle_rolls_over_with_bowler_limits_and_global_seq(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    teams = await load_demo_teams()

    # 120 legal dot balls complete the first innings at 20 overs.
    first_innings = await deliver_sequence([DeliverySpec() for _ in range(120)])
    assert len(first_innings) == 120
    assert [recorded.seq for recorded in first_innings] == list(range(1, 121))
    assert [recorded.over_number for recorded in first_innings] == [
        over for over in range(1, 21) for _ in range(6)
    ]
    assert not any(recorded.innings_completed for recorded in first_innings[:-1])
    last_first = first_innings[-1]
    assert last_first.innings_completed
    assert not last_first.cycle_completed
    assert last_first.legal_balls == 120
    assert last_first.overs == "20.0"
    assert last_first.wickets == 0

    balls = await load_ball_rows()
    assert len(balls) == 120
    per_over_bowlers: dict[int, set[uuid.UUID]] = {}
    per_bowler_legal: dict[uuid.UUID, int] = {}
    for ball in balls:
        per_over_bowlers.setdefault(ball.over_number, set()).add(ball.bowler_id)
        per_bowler_legal[ball.bowler_id] = per_bowler_legal.get(ball.bowler_id, 0) + 1
    assert len(per_over_bowlers) == 20
    assert all(len(bowlers) == 1 for bowlers in per_over_bowlers.values())
    over_bowlers = [next(iter(per_over_bowlers[over])) for over in range(1, 21)]
    assert all(
        over_bowlers[index] != over_bowlers[index - 1]
        for index in range(1, len(over_bowlers))
    )
    assert max(per_bowler_legal.values()) <= 24
    assert set(per_bowler_legal) == {
        player.id for player in teams[1].players if player.bowling_order
    }

    innings_rows = await load_innings_rows()
    assert len(innings_rows) == 2
    first, second = innings_rows
    assert first.innings_number == 1
    assert first.status == "completed"
    assert first.completed_at is not None
    assert first.total_runs == 0
    assert first.legal_balls == 120
    assert first.result_summary == "Mumbai Mavericks 0/0 (20.0 overs)"
    assert second.innings_number == 2
    assert second.status == "in_progress"
    assert second.batting_team_id == teams[1].id
    assert second.bowling_team_id == teams[0].id
    assert second.target == 1
    assert second.total_runs == 0
    assert second.legal_balls == 0
    assert second.current_bowler_id is None
    assert second.current_striker_id == teams[1].players[0].id
    assert second.non_striker_id == teams[1].players[1].id

    cycle_one = await load_cycle(1)
    assert cycle_one is not None
    assert cycle_one.status == "live"
    assert cycle_one.completed_at is None

    # A boundary chases the target, completes innings two and rolls the cycle
    # to cycle 2 in the same transaction as the delivery.
    second_innings_ball = await deliver(DeliverySpec(batter_runs=4))
    assert second_innings_ball.seq == 121
    assert second_innings_ball.cycle_number == 1
    assert second_innings_ball.innings_number == 2
    assert second_innings_ball.over_number == 1
    assert second_innings_ball.delivery_in_over == 1
    assert second_innings_ball.total_runs == 4
    assert second_innings_ball.wickets == 0
    assert second_innings_ball.legal_balls == 1
    assert second_innings_ball.overs == "0.1"
    assert second_innings_ball.innings_completed
    assert second_innings_ball.cycle_completed
    assert second_innings_ball.new_cycle_number == 2

    assert await count_rows(Ball) == 121
    assert await count_rows(MatchCycle) == 2
    assert await count_rows(Innings) == 3
    balls = await load_ball_rows()
    assert [ball.seq for ball in balls] == list(range(1, 122))
    assert balls[-1].innings_number == 2

    all_innings = await load_innings_rows()
    assert len(all_innings) == 3
    cycle_one = await load_cycle(1)
    cycle_two = await load_cycle(2)
    assert cycle_one is not None and cycle_two is not None
    assert cycle_one.status == "completed"
    assert cycle_one.completed_at is not None
    assert cycle_one.result_summary == "Chennai Chargers won by 10 wickets"
    assert cycle_two.status == "live"
    assert cycle_two.cycle_number == 2
    assert cycle_two.completed_at is None

    second_cycle_innings = [
        innings for innings in all_innings if innings.cycle_id == cycle_two.id
    ]
    assert len(second_cycle_innings) == 1
    new_innings = second_cycle_innings[0]
    assert new_innings.innings_number == 1
    assert new_innings.status == "in_progress"
    assert new_innings.batting_team_id == teams[1].id
    assert new_innings.bowling_team_id == teams[0].id
    assert new_innings.target is None
    assert new_innings.current_striker_id == teams[1].players[0].id
    assert new_innings.non_striker_id == teams[1].players[1].id
    assert balls[-1].cycle_id == cycle_one.id
    assert balls[-1].innings_id != new_innings.id

    # The next delivery lands in cycle 2, innings 1 with the global sequence
    # continuing rather than resetting.
    next_cycle_ball = await deliver(DeliverySpec())
    assert next_cycle_ball.seq == 122
    assert next_cycle_ball.cycle_number == 2
    assert next_cycle_ball.new_cycle_number is None
    assert next_cycle_ball.innings_number == 1
    latest_ball = (await load_ball_rows())[-1]
    assert latest_ball.cycle_id == cycle_two.id
    assert latest_ball.innings_id == new_innings.id
    assert next_cycle_ball.innings_id == new_innings.id

    events = await _outbox_events()
    by_type: dict[str, list[OutboxEvent]] = {}
    for event in events:
        by_type.setdefault(event.event_type, []).append(event)
    assert len(by_type["ball"]) == 122
    assert len({event.ball_id for event in by_type["ball"]}) == 122
    assert [event.seq for event in by_type["ball"]] == list(range(1, 123))
    assert len(by_type["match_started"]) == 1
    assert len(by_type["cycle_started"]) == 2
    assert len(by_type["cycle_completed"]) == 1
    assert len(by_type["innings_started"]) == 3
    assert len(by_type["innings_completed"]) == 2
    assert by_type["cycle_completed"][0].payload["cycle_number"] == 1
    assert by_type["cycle_started"][1].payload["cycle_number"] == 2
    assert by_type["innings_completed"][0].payload["innings_number"] == 1
    assert by_type["innings_completed"][1].payload["innings_number"] == 2
    assert by_type["innings_completed"][1].payload["result_summary"] == (
        "Chennai Chargers won by 10 wickets"
    )

    match = await _match_row()
    assert match.status == "live"
    assert match.fencing_token == 0

    # The history API returns every persisted ball with no page limit, across
    # both cycles.
    all_balls_response = await client.get("/api/matches/demo/balls?since=0")
    assert all_balls_response.status_code == 200
    all_balls = all_balls_response.json()["balls"]
    assert len(all_balls) == 122
    assert [item["seq"] for item in all_balls] == list(range(1, 123))
    tail = await client.get("/api/matches/demo/balls?since=121")
    assert [item["seq"] for item in tail.json()["balls"]] == [122]
    assert (await client.get("/api/matches/demo/balls?since=122")).json() == {
        "balls": []
    }

    cycle_one_scorecard = (
        await client.get("/api/matches/demo/scorecard?cycle=1")
    ).json()
    assert cycle_one_scorecard["cycle_number"] == 1
    assert cycle_one_scorecard["cycle_status"] == "completed"
    assert cycle_one_scorecard["cycle_result_summary"] == (
        "Chennai Chargers won by 10 wickets"
    )
    assert len(cycle_one_scorecard["innings"]) == 2
    first_sheet, second_sheet = cycle_one_scorecard["innings"]
    assert first_sheet["status"] == "completed"
    assert first_sheet["completed"] is True
    assert first_sheet["total_runs"] == 0
    assert first_sheet["wickets"] == 0
    assert first_sheet["legal_balls"] == 120
    assert first_sheet["overs"] == "20.0"
    assert first_sheet["total_deliveries"] == 120
    assert first_sheet["last_seq"] == 120
    assert second_sheet["status"] == "completed"
    assert second_sheet["completed"] is True
    assert second_sheet["target"] == 1
    assert second_sheet["total_runs"] == 4
    assert second_sheet["wickets"] == 0
    assert second_sheet["total_deliveries"] == 1
    assert second_sheet["last_seq"] == 121
    assert second_sheet["result_summary"] == "Chennai Chargers won by 10 wickets"
    second_batting = {line["name"]: line for line in second_sheet["batting"]}
    assert second_batting["Pranav Menon"]["runs"] == 4
    assert second_batting["Pranav Menon"]["balls_faced"] == 1
    assert second_batting["Pranav Menon"]["fours"] == 1
    assert second_batting["Pranav Menon"]["did_bat"] is True
    assert second_batting["Pranav Menon"]["is_out"] is False
    assert [ball["seq"] for ball in second_sheet["current_over"]["deliveries"]] == [121]
    assert second_sheet["needs_new_bowler"] is False

    cycle_two_scorecard = (
        await client.get("/api/matches/demo/scorecard?cycle=2")
    ).json()
    assert cycle_two_scorecard["cycle_number"] == 2
    assert cycle_two_scorecard["cycle_status"] == "live"
    assert cycle_two_scorecard["cycle_result_summary"] is None
    assert len(cycle_two_scorecard["innings"]) == 1
    new_sheet = cycle_two_scorecard["innings"][0]
    assert new_sheet["innings_number"] == 1
    assert new_sheet["batting_team"] == "Chennai Chargers"
    assert new_sheet["bowling_team"] == "Mumbai Mavericks"
    assert new_sheet["status"] == "in_progress"
    assert new_sheet["total_runs"] == 0
    assert new_sheet["legal_balls"] == 1
    assert new_sheet["overs"] == "0.1"
    assert new_sheet["total_deliveries"] == 1
    assert new_sheet["last_seq"] == 122
    assert new_sheet["needs_new_bowler"] is False
    assert new_sheet["current_bowler_id"] == str(latest_ball.bowler_id)

    cycle_one_stats = (await client.get("/api/matches/demo/stats?cycle=1")).json()
    assert cycle_one_stats["total_deliveries"] == 121
    assert cycle_one_stats["total_runs"] == 4
    assert cycle_one_stats["legal_balls"] == 121
    assert cycle_one_stats["overs"] == "20.1"
    assert cycle_one_stats["run_rate"] == pytest.approx(4 * 6 / 121)
    assert cycle_one_stats["cycles_completed"] == 1
    assert len(cycle_one_stats["innings"]) == 2
    cycle_two_stats = (await client.get("/api/matches/demo/stats?cycle=2")).json()
    assert cycle_two_stats["total_deliveries"] == 1
    assert cycle_two_stats["total_runs"] == 0
    assert cycle_two_stats["cycles_completed"] == 1
    assert len(cycle_two_stats["innings"]) == 1

    match_list = (await client.get("/api/matches")).json()
    assert [item["id"] for item in match_list] == ["demo"]
    assert match_list[0]["current_innings"] == 1
    assert match_list[0]["run_rate"] == 0.0
    current_teams = {team["short_name"]: team for team in match_list[0]["teams"]}
    assert current_teams["MUM"]["runs"] is None
    assert current_teams["CHE"]["runs"] == 0
    assert current_teams["CHE"]["overs"] == "0.1"


MIXED_DELIVERY_SEQUENCE: list[DeliverySpec] = [
    DeliverySpec(batter_runs=4),
    DeliverySpec(batter_runs=1),
    DeliverySpec(extra_type="wide", extra_runs=1),
    DeliverySpec(batter_runs=2),
    DeliverySpec(batter_runs=1, extra_type="no_ball", extra_runs=1),
    DeliverySpec(extra_type="bye", extra_runs=1),
    DeliverySpec(extra_type="leg_bye", extra_runs=2),
    DeliverySpec(batter_runs=6),
    DeliverySpec(batter_runs=0),
    DeliverySpec(wicket_type="bowled", dismissed_end="striker"),
    DeliverySpec(batter_runs=1),
    DeliverySpec(wicket_type="caught", dismissed_end="striker"),
    DeliverySpec(batter_runs=0),
    DeliverySpec(extra_type="wide", extra_runs=1),
    DeliverySpec(wicket_type="run_out", dismissed_end="non_striker"),
    DeliverySpec(batter_runs=4),
    DeliverySpec(batter_runs=1, wicket_type="run_out", dismissed_end="striker"),
    DeliverySpec(extra_type="wide", extra_runs=2),
    DeliverySpec(batter_runs=4, extra_type="no_ball", extra_runs=1),
    DeliverySpec(extra_type="bye", extra_runs=1),
    DeliverySpec(extra_type="leg_bye", extra_runs=1),
    DeliverySpec(wicket_type="stumped", dismissed_end="striker"),
    DeliverySpec(wicket_type="hit_wicket", dismissed_end="striker"),
    DeliverySpec(batter_runs=0),
    DeliverySpec(wicket_type="lbw", dismissed_end="striker"),
    DeliverySpec(batter_runs=0),
    DeliverySpec(batter_runs=0),
    DeliverySpec(batter_runs=0),
    DeliverySpec(batter_runs=0),
    DeliverySpec(batter_runs=1),
]


async def test_scorecard_and_stats_match_independent_replay(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    recorded = await deliver_sequence(MIXED_DELIVERY_SEQUENCE)
    assert len(recorded) == 30
    assert [item.seq for item in recorded] == list(range(1, 31))
    assert recorded[-1].total_runs == 36
    assert recorded[-1].wickets == 7
    assert recorded[-1].legal_balls == 25
    assert recorded[-1].overs == "4.1"

    teams = await load_demo_teams()
    names = {player.id: player.name for team in teams for player in team.players}
    balls = await load_ball_rows()
    assert len(balls) == 30
    assert [ball.seq for ball in balls] == list(range(1, 31))
    assert {ball.extra_type for ball in balls if ball.extra_type} == {
        "wide",
        "no_ball",
        "bye",
        "leg_bye",
    }
    assert {ball.wicket_type for ball in balls if ball.wicket_type} == {
        "bowled",
        "caught",
        "run_out",
        "stumped",
        "hit_wicket",
        "lbw",
    }
    assert len([ball for ball in balls if ball.batter_runs == 4]) == 3
    assert len([ball for ball in balls if ball.batter_runs == 6]) == 1

    innings_row = (await load_innings_rows())[0]
    reference = _reference_for_first_innings(balls, teams, status=innings_row.status)
    assert reference["total_runs"] == 36
    assert reference["wickets"] == 7
    assert reference["legal_balls"] == 25
    assert reference["overs"] == "4.1"
    assert reference["run_rate"] == pytest.approx(36 * 6 / 25)
    assert reference["extras"] == {
        "wides": 4,
        "no_balls": 2,
        "byes": 2,
        "leg_byes": 3,
        "total": 11,
    }
    assert len(reference["fall_of_wickets"]) == 7
    assert reference["striker_id"] == innings_row.current_striker_id
    assert reference["non_striker_id"] == innings_row.non_striker_id
    assert reference["bowler_id"] == innings_row.current_bowler_id
    assert reference["needs_new_bowler"] is False
    _assert_projection_matches_reference(innings_row, reference)

    # Independently verify each bowler's figures against persisted balls:
    # legal balls, runs conceded (wides/no-balls only), wickets and maidens.
    expected_bowling: dict[uuid.UUID, dict[str, int]] = {}
    over_totals: dict[tuple[uuid.UUID, int], dict[str, int]] = {}
    for ball in balls:
        line = expected_bowling.setdefault(
            ball.bowler_id,
            {
                "legal_balls": 0,
                "runs_conceded": 0,
                "wickets": 0,
                "maidens": 0,
            },
        )
        conceded = ball.batter_runs + (
            ball.extra_runs if ball.extra_type in ("wide", "no_ball") else 0
        )
        line["runs_conceded"] += conceded
        over_line = over_totals.setdefault(
            (ball.bowler_id, ball.over_number),
            {"legal_balls": 0, "runs_conceded": 0},
        )
        over_line["runs_conceded"] += conceded
        if ball.is_legal:
            line["legal_balls"] += 1
            over_line["legal_balls"] += 1
        if ball.wicket_type in ("bowled", "caught", "lbw", "stumped", "hit_wicket"):
            line["wickets"] += 1
    for (bowler_id, _over), totals in over_totals.items():
        if totals["legal_balls"] == 6 and totals["runs_conceded"] == 0:
            expected_bowling[bowler_id]["maidens"] += 1

    scorecard_response = await client.get("/api/matches/demo/scorecard")
    assert scorecard_response.status_code == 200
    scorecard = scorecard_response.json()
    assert scorecard["match_id"] == "demo"
    assert scorecard["match_name"] == DEMO_MATCH_NAME
    assert scorecard["status"] == "live"
    assert scorecard["format"] == "T20"
    assert scorecard["cycle_number"] == 1
    assert scorecard["cycle_status"] == "live"
    assert scorecard["cycle_result_summary"] is None
    assert scorecard["cycle_id"] == str(innings_row.cycle_id)
    assert len(scorecard["innings"]) == 1
    _assert_scorecard_innings_matches_reference(
        scorecard["innings"][0],
        reference,
        innings=innings_row,
        names=names,
    )
    bowling_lines = scorecard["innings"][0]["bowling"]
    assert len(bowling_lines) == len(expected_bowling)
    assert {uuid.UUID(line["player_id"]) for line in bowling_lines} == set(
        expected_bowling
    )
    for line in bowling_lines:
        expected = expected_bowling[uuid.UUID(line["player_id"])]
        assert line["legal_balls"] == expected["legal_balls"]
        assert line["runs_conceded"] == expected["runs_conceded"]
        assert line["wickets"] == expected["wickets"]
        assert line["maidens"] == expected["maidens"]
        assert line["overs"] == (
            f"{expected['legal_balls'] // 6}.{expected['legal_balls'] % 6}"
        )
    assert any(line["maidens"] >= 1 for line in bowling_lines)

    stats_response = await client.get("/api/matches/demo/stats")
    assert stats_response.status_code == 200
    stats = stats_response.json()
    assert stats["match_id"] == "demo"
    assert stats["cycle_id"] == str(innings_row.cycle_id)
    assert stats["cycle_number"] == 1
    assert stats["cycle_status"] == "live"
    assert stats["cycle_result_summary"] is None
    assert stats["total_deliveries"] == 30
    assert stats["total_runs"] == 36
    assert stats["total_wickets"] == 7
    assert stats["legal_balls"] == 25
    assert stats["overs"] == "4.1"
    assert stats["run_rate"] == pytest.approx(36 * 6 / 25)
    assert stats["fours"] == 3
    assert stats["sixes"] == 1
    assert stats["dot_balls"] == sum(
        1
        for ball in balls
        if ball.is_legal and ball.extra_type is None and ball.batter_runs == 0
    )
    assert stats["extras"] == reference["extras"]
    assert stats["cycles_completed"] == 0
    assert stats["last_seq"] == 30
    assert stats["last_event_at"] is not None
    assert len(stats["innings"]) == 1
    innings_stats = stats["innings"][0]
    assert innings_stats["innings_number"] == 1
    assert innings_stats["runs"] == 36
    assert innings_stats["wickets"] == 7
    assert innings_stats["legal_balls"] == 25
    assert innings_stats["overs"] == "4.1"
    assert innings_stats["run_rate"] == pytest.approx(36 * 6 / 25)
    assert innings_stats["extras"] == reference["extras"]
    assert innings_stats["fours"] == 3
    assert innings_stats["sixes"] == 1
    assert innings_stats["total_deliveries"] == 30
    assert innings_stats["dot_balls"] == stats["dot_balls"]


async def test_all_balls_api_returns_full_history_and_match_views(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    assert (await client.get("/api/health")).json() == {"status": "ok"}
    assert (await client.get("/api/matches/demo/balls?since=0")).json() == {"balls": []}

    recorded = await deliver_sequence([DeliverySpec(batter_runs=1) for _ in range(75)])
    assert recorded[-1].legal_balls == 75
    assert recorded[-1].total_runs == 75
    assert recorded[-1].overs == "12.3"

    matches_response = await client.get("/api/matches")
    assert matches_response.status_code == 200
    matches = matches_response.json()
    assert len(matches) == 1
    item = matches[0]
    assert item["id"] == "demo"
    assert item["name"] == DEMO_MATCH_NAME
    assert item["status"] == "live"
    assert item["format"] == "T20"
    assert item["is_simulated"] is True
    assert item["current_innings"] == 1
    assert item["run_rate"] == pytest.approx(6.0)
    assert item["last_event_at"] is not None
    teams_by_short = {team["short_name"]: team for team in item["teams"]}
    assert teams_by_short["MUM"]["name"] == "Mumbai Mavericks"
    assert teams_by_short["MUM"]["runs"] == 75
    assert teams_by_short["MUM"]["wickets"] == 0
    assert teams_by_short["MUM"]["overs"] == "12.3"
    assert teams_by_short["CHE"]["name"] == "Chennai Chargers"
    assert teams_by_short["CHE"]["runs"] is None

    detail_response = await client.get("/api/matches/demo")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["id"] == "demo"
    assert detail["last_seq"] == 75
    assert detail["cycle_number"] == 1
    assert detail["cycle_status"] == "live"
    assert detail["cycle_result_summary"] is None
    assert str(detail["cycle_id"])
    assert len(detail["innings"]) == 1
    innings_brief = detail["innings"][0]
    assert innings_brief["innings_number"] == 1
    assert innings_brief["batting_team"] == "Mumbai Mavericks"
    assert innings_brief["bowling_team"] == "Chennai Chargers"
    assert innings_brief["batting_team_short_name"] == "MUM"
    assert innings_brief["bowling_team_short_name"] == "CHE"
    assert innings_brief["status"] == "in_progress"
    assert innings_brief["total_runs"] == 75
    assert innings_brief["wickets"] == 0
    assert innings_brief["legal_balls"] == 75
    assert innings_brief["overs"] == "12.3"
    assert innings_brief["run_rate"] == pytest.approx(6.0)
    assert innings_brief["target"] is None
    assert innings_brief["result_summary"] is None

    all_balls_response = await client.get("/api/matches/demo/balls?since=0")
    assert all_balls_response.status_code == 200
    payload = all_balls_response.json()
    assert set(payload) == {"balls"}
    balls_json = payload["balls"]
    # No default page limit: every one of the 75 deliveries is returned.
    assert len(balls_json) == 75
    assert [ball["seq"] for ball in balls_json] == list(range(1, 76))
    first_ball = balls_json[0]
    assert first_ball["match_id"] == "demo"
    assert str(first_ball["cycle_id"]) == detail["cycle_id"]
    assert first_ball["innings_number"] == 1
    assert first_ball["over_number"] == 1
    assert first_ball["delivery_in_over"] == 1
    assert first_ball["legal_ball_in_over"] == 1
    assert first_ball["batter_name"] == "Arjun Mehta"
    assert first_ball["non_striker_name"] == "Rohan Iyer"
    assert first_ball["bowler_name"]
    assert first_ball["batter_runs"] == 1
    assert first_ball["extra_runs"] == 0
    assert first_ball["total_runs"] == 1
    assert first_ball["extra_type"] is None
    assert first_ball["delivery_type"] == "runs"
    assert first_ball["is_legal"] is True
    assert first_ball["is_wicket"] is False
    assert first_ball["wicket_type"] is None
    assert first_ball["dismissed_batter_id"] is None
    assert first_ball["dismissed_batter_name"] is None
    assert first_ball["created_at"]
    assert balls_json[1]["batter_name"] == "Rohan Iyer"
    assert balls_json[1]["non_striker_name"] == "Arjun Mehta"

    filtered_response = await client.get("/api/matches/demo/balls?since=70")
    assert filtered_response.status_code == 200
    filtered = filtered_response.json()["balls"]
    assert [ball["seq"] for ball in filtered] == [71, 72, 73, 74, 75]
    empty_response = await client.get("/api/matches/demo/balls?since=75")
    assert empty_response.status_code == 200
    assert empty_response.json() == {"balls": []}
    assert (await client.get("/api/matches/demo/balls?since=-1")).status_code == 422

    for path in (
        "/api/matches/missing",
        "/api/matches/missing/balls",
        "/api/matches/missing/scorecard",
        "/api/matches/missing/stats",
        "/api/matches/demo/scorecard?cycle=99",
        "/api/matches/demo/stats?cycle=99",
    ):
        response = await client.get(path)
        assert response.status_code == 404, path


async def test_initialized_demo_views_before_any_delivery(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    matches = (await client.get("/api/matches")).json()
    assert [item["id"] for item in matches] == ["demo"]
    by_short = {team["short_name"]: team for team in matches[0]["teams"]}
    assert by_short["MUM"]["runs"] == 0
    assert by_short["MUM"]["wickets"] == 0
    assert by_short["MUM"]["overs"] == "0.0"
    assert by_short["CHE"]["runs"] is None
    assert (await client.get("/api/matches/demo/balls?since=0")).json() == {"balls": []}

    scorecard_response = await client.get("/api/matches/demo/scorecard")
    assert scorecard_response.status_code == 200
    scorecard = scorecard_response.json()
    assert len(scorecard["innings"]) == 1
    innings = scorecard["innings"][0]
    assert innings["total_runs"] == 0
    assert innings["wickets"] == 0
    assert innings["legal_balls"] == 0
    assert innings["overs"] == "0.0"
    assert innings["run_rate"] == 0.0
    assert innings["total_deliveries"] == 0
    assert innings["last_seq"] is None
    assert innings["current_striker_name"] == "Arjun Mehta"
    assert innings["non_striker_name"] == "Rohan Iyer"
    assert innings["current_bowler_id"] is None
    assert innings["current_bowler_name"] is None
    assert innings["needs_new_bowler"] is True
    assert innings["current_over"] == {"over_number": None, "deliveries": []}
    assert innings["batting"][0]["did_bat"] is False
    assert innings["bowling"] == []
    assert innings["fall_of_wickets"] == []

    stats_response = await client.get("/api/matches/demo/stats")
    assert stats_response.status_code == 200
    stats = stats_response.json()
    assert stats["total_deliveries"] == 0
    assert stats["total_runs"] == 0
    assert stats["legal_balls"] == 0
    assert stats["overs"] == "0.0"
    assert stats["last_seq"] is None
    assert stats["last_event_at"] is None
    assert stats["innings"][0]["total_deliveries"] == 0


async def test_admin_simulate_endpoint_enforces_auth_validation_and_persists(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    assert (
        await client.post("/api/matches/demo/simulate", json={"count": 1})
    ).status_code == 401

    fan = await signup(client)
    fan_headers = auth_header(fan["token"])
    assert (
        await client.post(
            "/api/matches/demo/simulate", json={"count": 1}, headers=fan_headers
        )
    ).status_code == 403

    admin = await create_user_direct(
        role="admin", email=unique_email("sim-admin"), name="Sim Admin"
    )
    login = await client.post(
        "/api/auth/login",
        json={"email": admin.email, "password": GOOD_PASSWORD},
    )
    assert login.status_code == 200
    admin_headers = auth_header(login.json()["token"])

    response = await client.post(
        "/api/matches/demo/simulate",
        json={"count": 3},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["match_id"] == "demo"
    assert body["deliveries"] == 3
    assert body["last_seq"] == 3
    assert body["match"]["id"] == "demo"
    assert body["match"]["cycle_number"] == 1
    assert len(body["match"]["innings"]) == 1
    assert len(await load_ball_rows()) == 3
    assert [ball.seq for ball in await load_ball_rows()] == [1, 2, 3]

    default_response = await client.post(
        "/api/matches/demo/simulate", headers=admin_headers
    )
    assert default_response.status_code == 200, default_response.text
    assert default_response.json()["deliveries"] == 1
    assert default_response.json()["last_seq"] == 4

    assert (
        await client.post(
            "/api/matches/demo/simulate",
            json={"count": 0},
            headers=admin_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/matches/demo/simulate",
            json={"count": 21},
            headers=admin_headers,
        )
    ).status_code == 422
    assert await count_rows(Ball) == 4

    missing_response = await client.post(
        "/api/matches/nope/simulate",
        json={"count": 1},
        headers=admin_headers,
    )
    assert missing_response.status_code == 404
    assert await count_rows(Ball) == 4
    assert await count_rows(Match) == 1


async def test_concurrent_deliveries_serialize_without_duplicate_positions() -> None:
    await initialize_demo()

    async def score_one() -> int:
        async with get_session_factory()() as session:
            async with session.begin():
                recorded = await record_delivery(
                    session, "demo", DeliverySpec(batter_runs=1)
                )
                return recorded.seq

    seqs = await asyncio.gather(*(score_one() for _ in range(8)))
    assert sorted(seqs) == list(range(1, 9))
    assert len(set(seqs)) == 8

    balls = await load_ball_rows()
    assert len(balls) == 8
    assert [ball.seq for ball in balls] == list(range(1, 9))
    assert [(ball.over_number, ball.delivery_in_over) for ball in balls] == [
        (1, 1),
        (1, 2),
        (1, 3),
        (1, 4),
        (1, 5),
        (1, 6),
        (2, 1),
        (2, 2),
    ]
    assert [ball.legal_ball_in_over for ball in balls] == [
        1,
        2,
        3,
        4,
        5,
        6,
        1,
        2,
    ]
    assert len({ball.bowler_id for ball in balls[:6]}) == 1
    assert len({ball.bowler_id for ball in balls[6:]}) == 1
    assert balls[0].bowler_id != balls[6].bowler_id

    teams = await load_demo_teams()
    innings_row = (await load_innings_rows())[0]
    reference = _reference_for_first_innings(balls, teams, status=innings_row.status)
    assert reference["total_runs"] == 8
    assert reference["legal_balls"] == 8
    assert reference["overs"] == "1.2"
    assert reference["run_rate"] == 6.0
    _assert_projection_matches_reference(innings_row, reference)
    events = await _outbox_events()
    assert len([event for event in events if event.event_type == "ball"]) == 8


async def test_fencing_token_blocks_stale_writes_and_requires_strictly_newer() -> None:
    await initialize_demo()

    with pytest.raises(ValueError):
        async with get_session_factory()() as session:
            async with session.begin():
                await claim_fencing_token(session, "demo", 0)
    # The failed claim rolled back; the match token is still zero.
    assert (await _match_row()).fencing_token == 0

    with pytest.raises(StaleSimulatorLeaseError):
        await deliver(DeliverySpec(), fencing_token=1)
    assert await count_rows(Ball) == 0

    async with get_session_factory()() as session:
        async with session.begin():
            await claim_fencing_token(session, "demo", 1)
    assert (await _match_row()).fencing_token == 1
    first = await deliver(DeliverySpec(batter_runs=2), fencing_token=1)
    assert first.seq == 1
    assert first.total_runs == 2

    with pytest.raises(StaleSimulatorLeaseError):
        async with get_session_factory()() as session:
            async with session.begin():
                await claim_fencing_token(session, "demo", 1)
    assert (await _match_row()).fencing_token == 1

    async with get_session_factory()() as session:
        async with session.begin():
            await claim_fencing_token(session, "demo", 2)
    assert (await _match_row()).fencing_token == 2

    with pytest.raises(StaleSimulatorLeaseError):
        await deliver(DeliverySpec(batter_runs=6), fencing_token=1)
    assert await count_rows(Ball) == 1
    assert await count_rows(OutboxEvent) == 4
    innings_after_stale = (await load_innings_rows())[0]
    assert innings_after_stale.total_runs == 2
    assert innings_after_stale.legal_balls == 1

    second = await deliver(DeliverySpec(batter_runs=0), fencing_token=2)
    assert second.seq == 2
    assert second.total_runs == 2
    assert await count_rows(Ball) == 2

    with pytest.raises(MatchNotFoundError):
        async with get_session_factory()() as session:
            async with session.begin():
                await claim_fencing_token(session, "missing", 1)
    with pytest.raises(MatchNotFoundError):
        async with get_session_factory()() as session:
            await get_fencing_token(session, "missing")
    with pytest.raises(MatchNotFoundError):
        await deliver(DeliverySpec(), match_id="missing")

    async with get_session_factory()() as session:
        assert await get_fencing_token(session, "demo") == 2
    async with get_session_factory()() as session:
        async with session.begin():
            await ensure_demo_match(session)
    assert (await _match_row()).fencing_token == 2
    assert await count_rows(Ball) == 2


async def test_invalid_deliveries_roll_back_without_partial_writes() -> None:
    await initialize_demo()
    recorded = await deliver(DeliverySpec(batter_runs=4))
    assert recorded.seq == 1

    invalid_specs = [
        DeliverySpec(batter_runs=5),
        DeliverySpec(extra_type="wide", extra_runs=1, batter_runs=1),
        DeliverySpec(extra_type="wide", extra_runs=0),
        DeliverySpec(extra_type="bye", extra_runs=1, batter_runs=1),
    ]
    for spec in invalid_specs:
        with pytest.raises(ScoringError):
            await deliver(spec)

    with pytest.raises(ScoringError):
        await deliver(chooser=lambda _context: DeliverySpec(batter_runs=7))

    assert await count_rows(Ball) == 1
    assert await count_rows(OutboxEvent) == 4
    innings = (await load_innings_rows())[0]
    assert innings.total_runs == 4
    assert innings.legal_balls == 1
    assert (await load_ball_rows())[0].id == recorded.ball_id


async def test_database_constraints_reject_duplicate_seq_and_positions() -> None:
    await initialize_demo()
    await deliver(DeliverySpec(batter_runs=1))
    existing = (await load_ball_rows())[0]

    duplicate_seq = Ball(
        match_id="demo",
        cycle_id=existing.cycle_id,
        innings_id=existing.innings_id,
        innings_number=1,
        seq=existing.seq,
        over_number=1,
        delivery_in_over=2,
        legal_ball_in_over=2,
        batter_id=existing.batter_id,
        non_striker_id=existing.non_striker_id,
        bowler_id=existing.bowler_id,
        batter_runs=0,
        extra_runs=0,
        total_runs=0,
        delivery_type="dot",
        is_legal=True,
    )
    with pytest.raises(IntegrityError, match="uq_balls_match_seq"):
        async with get_session_factory()() as session:
            async with session.begin():
                session.add(duplicate_seq)

    duplicate_position = Ball(
        match_id="demo",
        cycle_id=existing.cycle_id,
        innings_id=existing.innings_id,
        innings_number=1,
        over_number=1,
        delivery_in_over=1,
        legal_ball_in_over=1,
        batter_id=existing.batter_id,
        non_striker_id=existing.non_striker_id,
        bowler_id=existing.bowler_id,
        batter_runs=0,
        extra_runs=0,
        total_runs=0,
        delivery_type="dot",
        is_legal=True,
    )
    with pytest.raises(IntegrityError, match="uq_balls_innings_over_delivery"):
        async with get_session_factory()() as session:
            async with session.begin():
                session.add(duplicate_position)

    assert await count_rows(Ball) == 1
    balls = await load_ball_rows()
    assert [ball.seq for ball in balls] == [1]


async def test_generate_delivery_uses_chooser_and_persists() -> None:
    await initialize_demo()
    chosen_specs: list[DeliverySpec] = []

    def chooser(context):  # type: ignore[no-untyped-def]
        assert context.match_id == "demo"
        assert context.cycle_number == 1
        assert context.innings_number == 1
        assert context.total_runs == 0
        assert context.legal_balls == 0
        assert context.over_number == 1
        assert context.delivery_in_over == 1
        assert context.needs_new_bowler is True
        assert context.striker_id is not None
        assert context.non_striker_id is not None
        assert context.next_batter_id is not None
        assert len(context.batting_players) == 11
        assert len(context.bowling_players) == 11
        spec = DeliverySpec(batter_runs=4)
        chosen_specs.append(spec)
        return spec

    async with get_session_factory()() as session:
        async with session.begin():
            recorded = await generate_delivery(session, "demo", chooser)
    assert recorded.seq == 1
    assert recorded.total_runs == 4
    assert chosen_specs == [DeliverySpec(batter_runs=4)]
    assert await count_rows(Ball) == 1
    ballots = await load_ball_rows()
    assert ballots[0].delivery_type == "four"
