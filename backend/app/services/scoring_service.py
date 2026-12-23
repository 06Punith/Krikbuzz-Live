"""Persist cricket deliveries and score projections atomically.

Every write runs inside the caller's PostgreSQL transaction and returns the
inserted ball plus the updated projection. The match row is locked first, then
the live cycle and innings, so concurrent simulator/admin writers serialize
instead of racing over ball positions or strike state.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.ai import AiJob
from app.models.match import Match, MatchCycle, Player, Team
from app.models.scoring import Ball, Innings, OutboxEvent
from app.services.cricket_engine import (
    BALLS_PER_OVER,
    MAX_LEGAL_BALLS,
    MAX_WICKETS,
    DeliverySpec,
    InningsProgress,
    ScoringError,
    apply_delivery,
)
from app.services.prediction_service import (
    add_leaderboard_event,
    reconcile_unsettled_predictions,
    settle_over,
)
from app.simulator.demo_data import DEMO_MATCH_ID, DEMO_MATCH_NAME, DEMO_TEAMS

DEMO_INIT_LOCK_KEY = 732_001_2026
MAX_OVERS_PER_BOWLER = 4
MAX_BALLS_PER_BOWLER = MAX_OVERS_PER_BOWLER * BALLS_PER_OVER


class MatchNotFoundError(LookupError):
    def __init__(self, match_id: str) -> None:
        super().__init__(f"Match {match_id!r} was not found")
        self.match_id = match_id


class StaleSimulatorLeaseError(RuntimeError):
    """A simulator tried to write with a fencing token that is no longer current."""


@dataclass(frozen=True, slots=True)
class PlayerInfo:
    id: uuid.UUID
    name: str
    role: str
    batting_order: int
    bowling_order: int | None
    legal_balls_bowled: int = 0


@dataclass(frozen=True, slots=True)
class DeliveryContext:
    """Read-only state handed to an outcome chooser under the match lock."""

    match_id: str
    cycle_number: int
    innings_number: int
    target: int | None
    total_runs: int
    wickets: int
    legal_balls: int
    over_number: int
    delivery_in_over: int
    striker_id: uuid.UUID | None
    non_striker_id: uuid.UUID | None
    needs_new_bowler: bool
    current_bowler_id: uuid.UUID | None
    previous_over_bowler_id: uuid.UUID | None
    next_batter_id: uuid.UUID | None
    batting_players: tuple[PlayerInfo, ...]
    bowling_players: tuple[PlayerInfo, ...]

    @property
    def overs(self) -> str:
        return (
            f"{self.legal_balls // BALLS_PER_OVER}.{self.legal_balls % BALLS_PER_OVER}"
        )

    @property
    def balls_remaining(self) -> int:
        return max(MAX_LEGAL_BALLS - self.legal_balls, 0)

    @property
    def runs_needed(self) -> int | None:
        if self.target is None:
            return None
        return max(self.target - self.total_runs, 0)


@dataclass(frozen=True, slots=True)
class RecordedDelivery:
    ball_id: uuid.UUID
    seq: int
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    innings_id: uuid.UUID
    innings_number: int
    over_number: int
    delivery_in_over: int
    innings_completed: bool
    cycle_completed: bool
    new_cycle_number: int | None
    total_runs: int
    wickets: int
    legal_balls: int
    overs: str


def _now() -> datetime:
    return datetime.now(UTC)


def _player_list(team: Team) -> list[Player]:
    return sorted(team.players, key=lambda player: player.batting_order)


def _ball_event_payload(
    *,
    match_id: str,
    cycle: MatchCycle,
    cycle_id: uuid.UUID,
    ball: Ball,
    progress: InningsProgress,
) -> dict[str, Any]:
    return {
        "type": "ball",
        "match_id": match_id,
        "cycle_id": str(cycle_id),
        "cycle_number": cycle.cycle_number,
        "ball_id": str(ball.id),
        "seq": ball.seq,
        "innings_id": str(ball.innings_id),
        "innings_number": ball.innings_number,
        "over_number": ball.over_number,
        "delivery_in_over": ball.delivery_in_over,
        "legal_ball_in_over": ball.legal_ball_in_over,
        "batter_id": str(ball.batter_id),
        "non_striker_id": str(ball.non_striker_id),
        "bowler_id": str(ball.bowler_id),
        "batter_runs": ball.batter_runs,
        "extra_runs": ball.extra_runs,
        "total_runs": ball.total_runs,
        "extra_type": ball.extra_type,
        "delivery_type": ball.delivery_type,
        "is_legal": ball.is_legal,
        "is_wicket": ball.is_wicket,
        "wicket_type": ball.wicket_type,
        "dismissed_batter_id": (
            str(ball.dismissed_batter_id)
            if ball.dismissed_batter_id is not None
            else None
        ),
        "score": {
            "total_runs": progress.total_runs,
            "wickets": progress.wickets,
            "legal_balls": progress.legal_balls,
            "overs": progress.overs,
        },
        # Authoritative post-delivery projection state so a live scoreboard does
        # not have to re-derive cricket rules (strike rotation, new batter or
        # bowler changes) in the browser. Older persisted rows omit this key.
        "innings_state": {
            "striker_id": (
                str(progress.striker_id) if progress.striker_id is not None else None
            ),
            "non_striker_id": (
                str(progress.non_striker_id)
                if progress.non_striker_id is not None
                else None
            ),
            "bowler_id": (
                str(progress.bowler_id) if progress.bowler_id is not None else None
            ),
            "run_rate": progress.run_rate,
        },
    }


def _result_summary(
    *,
    batting_team: Team,
    bowling_team: Team,
    total_runs: int,
    wickets: int,
    target: int,
) -> str:
    if total_runs >= target:
        wickets_left = MAX_WICKETS - wickets
        unit = "wicket" if wickets_left == 1 else "wickets"
        return f"{batting_team.name} won by {wickets_left} {unit}"
    if total_runs == target - 1:
        return "Match tied"
    margin = target - 1 - total_runs
    unit = "run" if margin == 1 else "runs"
    return f"{bowling_team.name} won by {margin} {unit}"


def _add_event(
    session: AsyncSession,
    *,
    match_id: str,
    cycle_id: uuid.UUID | None,
    event_type: str,
    payload: dict[str, Any],
    ball_id: uuid.UUID | None = None,
    seq: int | None = None,
) -> None:
    session.add(
        OutboxEvent(
            match_id=match_id,
            cycle_id=cycle_id,
            ball_id=ball_id,
            seq=seq,
            event_type=event_type,
            payload=payload,
        )
    )


async def _enqueue_ai_job(
    session: AsyncSession,
    *,
    match_id: str,
    cycle_id: uuid.UUID,
    kind: str,
    ball_id: uuid.UUID | None = None,
    innings_id: uuid.UUID | None = None,
) -> None:
    """Queue grounded AI work in the delivery transaction (idempotent).

    The job row is durable PostgreSQL state, so AI work is decoupled from ball
    persistence/delivery and survives worker crashes. Conflict handling against
    the partial unique indexes keeps replays/backfills from duplicating jobs.
    """
    await session.execute(
        pg_insert(AiJob)
        .values(
            match_id=match_id,
            cycle_id=cycle_id,
            ball_id=ball_id,
            innings_id=innings_id,
            kind=kind,
            status="pending",
        )
        .on_conflict_do_nothing()
    )


async def _load_teams(session: AsyncSession, match_id: str) -> list[Team]:
    teams = await session.scalars(
        select(Team)
        .options(selectinload(Team.players))
        .where(Team.match_id == match_id)
        .order_by(Team.display_order)
    )
    return list(teams.unique().all())


async def _create_demo_teams(session: AsyncSession, match: Match) -> list[Team]:
    for spec in DEMO_TEAMS:
        team = Team(
            match_id=match.id,
            name=spec.name,
            short_name=spec.short_name,
            display_order=spec.display_order,
        )
        session.add(team)
        await session.flush()
        for player in spec.players:
            session.add(
                Player(
                    team_id=team.id,
                    name=player.name,
                    role=player.role,
                    batting_order=player.batting_order,
                    bowling_order=player.bowling_order,
                )
            )
    await session.flush()
    return await _load_teams(session, match.id)


async def _create_innings(
    session: AsyncSession,
    cycle: MatchCycle,
    *,
    batting_team: Team,
    bowling_team: Team,
    innings_number: int,
    target: int | None,
) -> Innings:
    openers = _player_list(batting_team)
    if len(openers) < 2:
        raise ScoringError(f"Team {batting_team.name!r} has fewer than two batters")
    innings = Innings(
        cycle_id=cycle.id,
        innings_number=innings_number,
        batting_team_id=batting_team.id,
        bowling_team_id=bowling_team.id,
        target=target,
        current_striker_id=openers[0].id,
        non_striker_id=openers[1].id,
        current_bowler_id=None,
        next_batting_order=3,
    )
    session.add(innings)
    await session.flush()
    _add_event(
        session,
        match_id=cycle.match_id,
        cycle_id=cycle.id,
        event_type="innings_started",
        payload={
            "type": "innings_started",
            "match_id": cycle.match_id,
            "cycle_id": str(cycle.id),
            "cycle_number": cycle.cycle_number,
            "innings_id": str(innings.id),
            "innings_number": innings_number,
            "batting_team_id": str(batting_team.id),
            "bowling_team_id": str(bowling_team.id),
            "target": target,
            "striker_id": str(openers[0].id),
            "non_striker_id": str(openers[1].id),
        },
    )
    return innings


async def _create_cycle(
    session: AsyncSession,
    match: Match,
    teams: list[Team],
    cycle_number: int,
    *,
    emit_match_started: bool = False,
) -> MatchCycle:
    if len(teams) != 2:
        raise ScoringError("A match requires exactly two teams with rosters")
    first, second = (
        (teams[0], teams[1]) if cycle_number % 2 == 1 else (teams[1], teams[0])
    )
    cycle = MatchCycle(
        match_id=match.id,
        cycle_number=cycle_number,
        status="live",
    )
    session.add(cycle)
    await session.flush()
    if emit_match_started:
        _add_event(
            session,
            match_id=match.id,
            cycle_id=cycle.id,
            event_type="match_started",
            payload={
                "type": "match_started",
                "match_id": match.id,
                "name": match.name,
                "format": match.format,
                "is_simulated": True,
            },
        )
    _add_event(
        session,
        match_id=match.id,
        cycle_id=cycle.id,
        event_type="cycle_started",
        payload={
            "type": "cycle_started",
            "match_id": match.id,
            "cycle_id": str(cycle.id),
            "cycle_number": cycle_number,
            "batting_team_id": str(first.id),
            "bowling_team_id": str(second.id),
        },
    )
    await _create_innings(
        session,
        cycle,
        batting_team=first,
        bowling_team=second,
        innings_number=1,
        target=None,
    )
    return cycle


async def _next_cycle_number(session: AsyncSession, match_id: str) -> int:
    current = await session.scalar(
        select(func.coalesce(func.max(MatchCycle.cycle_number), 0)).where(
            MatchCycle.match_id == match_id
        )
    )
    return int(current or 0) + 1


async def _finish_cycle(
    session: AsyncSession,
    match: Match,
    cycle: MatchCycle,
    *,
    result_summary: str,
) -> None:
    completed_at = _now()
    cycle.status = "completed"
    cycle.completed_at = completed_at
    cycle.result_summary = result_summary
    # Flush the status change before inserting the next live cycle: the partial
    # unique index allows only one live cycle per match.
    await session.flush()
    _add_event(
        session,
        match_id=match.id,
        cycle_id=cycle.id,
        event_type="cycle_completed",
        payload={
            "type": "cycle_completed",
            "match_id": match.id,
            "cycle_id": str(cycle.id),
            "cycle_number": cycle.cycle_number,
            "result_summary": result_summary,
        },
    )


async def _ensure_live_state(
    session: AsyncSession, match: Match, teams: list[Team]
) -> tuple[MatchCycle, Innings]:
    """Recover or create the live cycle/innings without duplicating history."""
    teams_by_id = {team.id: team for team in teams}
    cycle = await session.scalar(
        select(MatchCycle)
        .where(MatchCycle.match_id == match.id, MatchCycle.status == "live")
        .with_for_update()
    )
    if cycle is None:
        cycle_number = await _next_cycle_number(session, match.id)
        cycle = await _create_cycle(session, match, teams, cycle_number)
        innings = await session.scalar(
            select(Innings).where(
                Innings.cycle_id == cycle.id, Innings.status == "in_progress"
            )
        )
        if innings is None:
            raise RuntimeError("Newly created cycle has no live innings")
        return cycle, innings

    innings = await session.scalar(
        select(Innings)
        .where(Innings.cycle_id == cycle.id, Innings.status == "in_progress")
        .with_for_update()
    )
    if innings is not None:
        return cycle, innings

    rows = list(
        await session.scalars(
            select(Innings)
            .where(Innings.cycle_id == cycle.id)
            .order_by(Innings.innings_number)
        )
    )
    if not rows:
        first, second = (
            (teams[0], teams[1])
            if cycle.cycle_number % 2 == 1
            else (teams[1], teams[0])
        )
        created = await _create_innings(
            session,
            cycle,
            batting_team=first,
            bowling_team=second,
            innings_number=1,
            target=None,
        )
        return cycle, created

    last = rows[-1]
    if last.innings_number == 1 and last.status == "completed":
        batting_team = teams_by_id[last.bowling_team_id]
        bowling_team = teams_by_id[last.batting_team_id]
        created = await _create_innings(
            session,
            cycle,
            batting_team=batting_team,
            bowling_team=bowling_team,
            innings_number=2,
            target=last.total_runs + 1,
        )
        return cycle, created

    if last.innings_number == 2 and last.status == "completed":
        summary = last.result_summary or "Match completed"
        await _finish_cycle(session, match, cycle, result_summary=summary)
        next_cycle = await _create_cycle(
            session,
            match,
            teams,
            await _next_cycle_number(session, match.id),
        )
        live_innings = await session.scalar(
            select(Innings).where(
                Innings.cycle_id == next_cycle.id,
                Innings.status == "in_progress",
            )
        )
        if live_innings is None:  # pragma: no cover - defensive
            raise RuntimeError("Newly created cycle has no live innings")
        return next_cycle, live_innings

    raise RuntimeError(
        f"Cycle {cycle.cycle_number} has no live innings and cannot be repaired"
    )


async def ensure_demo_match(session: AsyncSession) -> Match:
    """Idempotently initialize the ``demo`` match and return it.

    Safe to call on every simulator start. Uses a transaction-scoped advisory
    lock so two workers starting together cannot both insert the demo roster.
    The caller owns the transaction and must commit it.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": DEMO_INIT_LOCK_KEY}
    )
    match = await session.scalar(
        select(Match).where(Match.id == DEMO_MATCH_ID).with_for_update()
    )
    if match is None:
        match = Match(
            id=DEMO_MATCH_ID,
            name=DEMO_MATCH_NAME,
            format="T20",
            status="live",
            is_simulated=True,
            fencing_token=0,
        )
        session.add(match)
        await session.flush()
        teams = await _create_demo_teams(session, match)
        await _create_cycle(session, match, teams, 1, emit_match_started=True)
    else:
        teams = await _load_teams(session, match.id)
        if not teams:
            teams = await _create_demo_teams(session, match)
        if len(teams) != 2:
            raise RuntimeError("Demo match must have exactly two teams")
    await _ensure_live_state(session, match, teams)
    await session.flush()
    return match


async def get_fencing_token(session: AsyncSession, match_id: str) -> int:
    """Return the newest fencing token committed for a match."""
    current = await session.scalar(
        select(Match.fencing_token).where(Match.id == match_id)
    )
    if current is None:
        raise MatchNotFoundError(match_id)
    return int(current)


async def claim_fencing_token(
    session: AsyncSession, match_id: str, fencing_token: int
) -> None:
    """Record the newest simulator lease token on the match row.

    A new leader calls this immediately after acquiring the Redis lease. Once
    committed, any older leader's writes fail the equality check in
    :func:`record_delivery` even if its process was merely paused.
    """
    if fencing_token < 1:
        raise ValueError("fencing_token must be positive")
    match = await session.scalar(
        select(Match).where(Match.id == match_id).with_for_update()
    )
    if match is None:
        raise MatchNotFoundError(match_id)
    if fencing_token <= match.fencing_token:
        # Equal is also rejected: after Redis data loss a fresh lease counter
        # can restart at 1, and accepting an equal token would let a paused old
        # leader with that same token keep writing.
        raise StaleSimulatorLeaseError(
            f"Fencing token {fencing_token} is not newer than {match.fencing_token}"
        )
    match.fencing_token = fencing_token
    await session.flush()


async def record_delivery(
    session: AsyncSession,
    match_id: str,
    spec: DeliverySpec,
    *,
    fencing_token: int | None = None,
) -> RecordedDelivery:
    """Persist an explicit delivery; caller commits the transaction."""
    return await _record_delivery(
        session,
        match_id,
        spec=spec,
        chooser=None,
        fencing_token=fencing_token,
    )


async def generate_delivery(
    session: AsyncSession,
    match_id: str,
    chooser: Callable[[DeliveryContext], DeliverySpec],
    *,
    fencing_token: int | None = None,
) -> RecordedDelivery:
    """Build a delivery from locked live state and persist it in one transaction."""
    return await _record_delivery(
        session,
        match_id,
        spec=None,
        chooser=chooser,
        fencing_token=fencing_token,
    )


async def _record_delivery(
    session: AsyncSession,
    match_id: str,
    *,
    spec: DeliverySpec | None,
    chooser: Callable[[DeliveryContext], DeliverySpec] | None,
    fencing_token: int | None,
) -> RecordedDelivery:
    match = await session.scalar(
        select(Match).where(Match.id == match_id).with_for_update()
    )
    if match is None:
        raise MatchNotFoundError(match_id)
    if fencing_token is not None and match.fencing_token != fencing_token:
        raise StaleSimulatorLeaseError(
            f"Fencing token {fencing_token} does not match "
            f"current token {match.fencing_token}"
        )

    # Crash-safe resume: settle any completed over whose predictions somehow
    # missed settlement before recording the next delivery.
    await reconcile_unsettled_predictions(session, match_id)

    teams = await _load_teams(session, match_id)
    if len(teams) != 2:
        raise RuntimeError(f"Match {match_id!r} does not have two teams")
    teams_by_id = {team.id: team for team in teams}
    cycle, innings = await _ensure_live_state(session, match, teams)

    batting_team = teams_by_id[innings.batting_team_id]
    bowling_team = teams_by_id[innings.bowling_team_id]
    batting_players = _player_list(batting_team)
    bowling_players = sorted(
        bowling_team.players,
        key=lambda p: (p.bowling_order is None, p.bowling_order or 99, p.batting_order),
    )
    batting_by_id = {player.id: player for player in batting_players}

    if innings.current_striker_id is None or innings.non_striker_id is None:
        raise ScoringError("Live innings is missing its striker/non-striker pair")
    striker_id = innings.current_striker_id
    non_striker_id = innings.non_striker_id
    if striker_id not in batting_by_id or non_striker_id not in batting_by_id:
        raise ScoringError("Striker/non-striker is not in the batting roster")

    over_number = innings.legal_balls // BALLS_PER_OVER + 1
    last_delivery = await session.scalar(
        select(func.coalesce(func.max(Ball.delivery_in_over), 0)).where(
            Ball.innings_id == innings.id, Ball.over_number == over_number
        )
    )
    delivery_in_over = int(last_delivery or 0) + 1
    # A new bowler is needed only for the first delivery of an over. Checking
    # legal_balls % 6 alone would wrongly rotate bowlers after a wide or no-ball
    # at the start of an over, because illegal deliveries do not advance that
    # counter.
    needs_new_bowler = delivery_in_over == 1

    previous_over_bowler_id: uuid.UUID | None = None
    if needs_new_bowler and over_number > 1:
        previous_over_bowler_id = await session.scalar(
            select(Ball.bowler_id)
            .where(Ball.innings_id == innings.id)
            .order_by(Ball.seq.desc())
            .limit(1)
        )

    bowler_rows = (
        await session.execute(
            select(Ball.bowler_id, func.count())
            .where(Ball.innings_id == innings.id, Ball.is_legal.is_(True))
            .group_by(Ball.bowler_id)
        )
    ).all()
    bowler_ball_counts = {bowler_id: int(count) for bowler_id, count in bowler_rows}
    bowlers_by_id = {player.id: player for player in bowling_players}

    batter_infos = tuple(
        PlayerInfo(
            id=player.id,
            name=player.name,
            role=player.role,
            batting_order=player.batting_order,
            bowling_order=player.bowling_order,
            legal_balls_bowled=bowler_ball_counts.get(player.id, 0),
        )
        for player in batting_players
    )
    bowler_infos = tuple(
        PlayerInfo(
            id=player.id,
            name=player.name,
            role=player.role,
            batting_order=player.batting_order,
            bowling_order=player.bowling_order,
            legal_balls_bowled=bowler_ball_counts.get(player.id, 0),
        )
        for player in bowling_players
    )

    next_batter = next(
        (p for p in batting_players if p.batting_order == innings.next_batting_order),
        None,
    )
    context = DeliveryContext(
        match_id=match.id,
        cycle_number=cycle.cycle_number,
        innings_number=innings.innings_number,
        target=innings.target,
        total_runs=innings.total_runs,
        wickets=innings.wickets,
        legal_balls=innings.legal_balls,
        over_number=over_number,
        delivery_in_over=delivery_in_over,
        striker_id=striker_id,
        non_striker_id=non_striker_id,
        needs_new_bowler=needs_new_bowler,
        current_bowler_id=innings.current_bowler_id,
        previous_over_bowler_id=previous_over_bowler_id,
        next_batter_id=next_batter.id if next_batter is not None else None,
        batting_players=batter_infos,
        bowling_players=bowler_infos,
    )

    if chooser is not None:
        resolved = chooser(context)
    elif spec is not None:
        resolved = spec
    else:  # pragma: no cover - internal call invariant
        raise TypeError("record_delivery requires a spec or chooser")
    if not isinstance(resolved, DeliverySpec):
        raise TypeError("Delivery chooser must return a DeliverySpec")
    resolved.validate()

    new_batter_id: uuid.UUID | None = None
    if resolved.is_wicket and innings.wickets + 1 < MAX_WICKETS:
        if next_batter is None:
            raise ScoringError(
                f"Batting order {innings.next_batting_order} has no player"
            )
        new_batter_id = next_batter.id

    def is_eligible_new_bowler(player: PlayerInfo) -> bool:
        return (
            player.bowling_order is not None
            and player.id != previous_over_bowler_id
            and player.legal_balls_bowled < MAX_BALLS_PER_BOWLER
        )

    if needs_new_bowler:
        eligible = [player for player in bowler_infos if is_eligible_new_bowler(player)]
        if resolved.bowler_id is not None:
            chosen_bowler = next(
                (p for p in eligible if p.id == resolved.bowler_id), None
            )
            if chosen_bowler is None:
                raise ScoringError(
                    "Bowler is ineligible: must be a bowling option, not have "
                    "bowled the previous over, and have overs remaining"
                )
        else:
            if not eligible:
                raise ScoringError("No eligible bowler remains for the next over")
            chosen_bowler = min(
                eligible,
                key=lambda p: (
                    p.bowling_order if p.bowling_order is not None else 99,
                    p.legal_balls_bowled,
                    p.batting_order,
                ),
            )
    else:
        if innings.current_bowler_id is None:
            raise ScoringError("Mid-over delivery has no current bowler")
        current = bowlers_by_id.get(innings.current_bowler_id)
        if current is None or current.bowling_order is None:
            raise ScoringError("Current bowler is not a bowling option")
        if resolved.bowler_id is not None and resolved.bowler_id != current.id:
            raise ScoringError("Bowler cannot change in the middle of an over")
        chosen_bowler = PlayerInfo(
            id=current.id,
            name=current.name,
            role=current.role,
            batting_order=current.batting_order,
            bowling_order=current.bowling_order,
            legal_balls_bowled=bowler_ball_counts.get(current.id, 0),
        )

    progress = InningsProgress(
        innings_number=innings.innings_number,
        total_runs=innings.total_runs,
        wickets=innings.wickets,
        legal_balls=innings.legal_balls,
        extras_wides=innings.extras_wides,
        extras_no_balls=innings.extras_no_balls,
        extras_byes=innings.extras_byes,
        extras_leg_byes=innings.extras_leg_byes,
        target=innings.target,
        striker_id=striker_id,
        non_striker_id=non_striker_id,
        bowler_id=innings.current_bowler_id,
        next_batting_order=innings.next_batting_order,
    )
    next_progress, scored = apply_delivery(
        progress,
        resolved,
        striker_id=striker_id,
        non_striker_id=non_striker_id,
        bowler_id=chosen_bowler.id,
        new_batter_id=new_batter_id,
        over_number=over_number,
        delivery_in_over=delivery_in_over,
    )

    ball = Ball(
        match_id=match.id,
        cycle_id=cycle.id,
        innings_id=innings.id,
        innings_number=innings.innings_number,
        over_number=scored.over_number,
        delivery_in_over=scored.delivery_in_over,
        legal_ball_in_over=scored.legal_ball_in_over,
        batter_id=scored.batter_id,
        non_striker_id=scored.non_striker_id,
        bowler_id=scored.bowler_id,
        batter_runs=scored.batter_runs,
        extra_runs=scored.extra_runs,
        total_runs=scored.total_runs,
        extra_type=scored.extra_type,
        delivery_type=scored.delivery_type,
        is_legal=scored.is_legal,
        is_wicket=scored.is_wicket,
        wicket_type=scored.wicket_type,
        dismissed_batter_id=scored.dismissed_batter_id,
    )
    session.add(ball)
    await session.flush()

    innings.total_runs = next_progress.total_runs
    innings.wickets = next_progress.wickets
    innings.legal_balls = next_progress.legal_balls
    innings.extras_wides = next_progress.extras_wides
    innings.extras_no_balls = next_progress.extras_no_balls
    innings.extras_byes = next_progress.extras_byes
    innings.extras_leg_byes = next_progress.extras_leg_byes
    innings.current_striker_id = next_progress.striker_id
    innings.non_striker_id = next_progress.non_striker_id
    innings.current_bowler_id = next_progress.bowler_id
    innings.next_batting_order = next_progress.next_batting_order

    _add_event(
        session,
        match_id=match.id,
        cycle_id=cycle.id,
        ball_id=ball.id,
        seq=ball.seq,
        event_type="ball",
        payload=_ball_event_payload(
            match_id=match.id,
            cycle=cycle,
            cycle_id=cycle.id,
            ball=ball,
            progress=next_progress,
        ),
    )

    over_completed = bool(
        scored.is_legal and scored.legal_ball_in_over == BALLS_PER_OVER
    )
    if over_completed or scored.innings_completed:
        # Actual over runs include every extra (wides/no-balls count in
        # total_runs). The ball was just flushed so it is included in the sum.
        over_runs = int(
            await session.scalar(
                select(func.coalesce(func.sum(Ball.total_runs), 0)).where(
                    Ball.innings_id == innings.id,
                    Ball.over_number == scored.over_number,
                )
            )
            or 0
        )
        settlement = await settle_over(
            session,
            match_id=match.id,
            cycle_id=cycle.id,
            innings_id=innings.id,
            innings_number=innings.innings_number,
            over_number=scored.over_number,
            actual_runs=over_runs,
        )
        if settlement.scored_predictions > 0:
            # Published through the same transactional outbox after scoring.
            add_leaderboard_event(session, match_id=match.id, cycle_id=cycle.id)

    cycle_completed = False
    new_cycle_number: int | None = None
    if scored.innings_completed:
        completed_at = _now()
        if innings.innings_number == 1:
            summary = (
                f"{batting_team.name} {next_progress.total_runs}/"
                f"{next_progress.wickets} ({next_progress.overs} overs)"
            )
        else:
            if innings.target is None:
                raise ScoringError("Second innings has no target")
            summary = _result_summary(
                batting_team=batting_team,
                bowling_team=bowling_team,
                total_runs=next_progress.total_runs,
                wickets=next_progress.wickets,
                target=innings.target,
            )
        innings.status = "completed"
        innings.completed_at = completed_at
        innings.result_summary = summary
        _add_event(
            session,
            match_id=match.id,
            cycle_id=cycle.id,
            seq=ball.seq,
            event_type="innings_completed",
            payload={
                "type": "innings_completed",
                "match_id": match.id,
                "cycle_id": str(cycle.id),
                "cycle_number": cycle.cycle_number,
                "innings_id": str(innings.id),
                "innings_number": innings.innings_number,
                "total_runs": next_progress.total_runs,
                "wickets": next_progress.wickets,
                "legal_balls": next_progress.legal_balls,
                "overs": next_progress.overs,
                "result_summary": summary,
            },
        )
        # Flush the completed status before inserting the next live innings or
        # cycle so the partial unique indexes stay satisfied.
        await session.flush()
        if innings.innings_number == 1:
            await _create_innings(
                session,
                cycle,
                batting_team=bowling_team,
                bowling_team=batting_team,
                innings_number=2,
                target=next_progress.total_runs + 1,
            )
        else:
            await _finish_cycle(session, match, cycle, result_summary=summary)
            next_cycle = await _create_cycle(
                session,
                match,
                teams,
                cycle.cycle_number + 1,
            )
            cycle_completed = True
            new_cycle_number = next_cycle.cycle_number

    # AI jobs share the delivery transaction so no persisted ball can be
    # missed by a worker crash, while provider latency never blocks delivery.
    await _enqueue_ai_job(
        session,
        match_id=match.id,
        cycle_id=cycle.id,
        kind="commentary",
        ball_id=ball.id,
    )
    if scored.innings_completed:
        await _enqueue_ai_job(
            session,
            match_id=match.id,
            cycle_id=cycle.id,
            kind="innings_summary",
            innings_id=innings.id,
        )

    await session.flush()
    return RecordedDelivery(
        ball_id=ball.id,
        seq=ball.seq,
        match_id=match.id,
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        innings_id=innings.id,
        innings_number=innings.innings_number,
        over_number=scored.over_number,
        delivery_in_over=scored.delivery_in_over,
        innings_completed=scored.innings_completed,
        cycle_completed=cycle_completed,
        new_cycle_number=new_cycle_number,
        total_runs=next_progress.total_runs,
        wickets=next_progress.wickets,
        legal_balls=next_progress.legal_balls,
        overs=next_progress.overs,
    )
