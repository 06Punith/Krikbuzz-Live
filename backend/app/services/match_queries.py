"""Read-side queries: match list/detail, ball history, scorecard and stats."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.match import Match, MatchCycle, Player, Team
from app.models.scoring import Ball, Innings
from app.schemas.matches import (
    BallItem,
    BallListResponse,
    BattingLine,
    BowlingLine,
    CurrentOverDelivery,
    CurrentOverResponse,
    ExtrasBreakdownResponse,
    FallOfWicketItem,
    InningsBrief,
    InningsScorecard,
    InningsStats,
    MatchDetail,
    MatchListItem,
    MatchScorecard,
    MatchStats,
    MatchTeamSummary,
)
from app.services.cricket_engine import (
    ReplayedInnings,
    calculate_run_rate,
    format_overs,
    replay_innings,
)
from app.services.scoring_service import MatchNotFoundError


class CycleNotFoundError(LookupError):
    def __init__(self, match_id: str, cycle_number: int | None = None) -> None:
        label = (
            f"cycle {cycle_number}" if cycle_number is not None else "any match cycle"
        )
        super().__init__(f"No {label} was found for match {match_id!r}")
        self.match_id = match_id
        self.cycle_number = cycle_number


async def _load_teams(session: AsyncSession, match_id: str) -> list[Team]:
    teams = await session.scalars(
        select(Team)
        .options(selectinload(Team.players))
        .where(Team.match_id == match_id)
        .order_by(Team.display_order)
    )
    return list(teams.unique().all())


async def _find_cycle(
    session: AsyncSession, match_id: str, cycle_number: int | None
) -> MatchCycle | None:
    if cycle_number is not None:
        cycle = await session.scalar(
            select(MatchCycle).where(
                MatchCycle.match_id == match_id,
                MatchCycle.cycle_number == cycle_number,
            )
        )
        if cycle is None:
            raise CycleNotFoundError(match_id, cycle_number)
        return cycle
    live = await session.scalar(
        select(MatchCycle)
        .where(MatchCycle.match_id == match_id, MatchCycle.status == "live")
        .order_by(MatchCycle.cycle_number.desc())
    )
    if live is not None:
        return live
    return await session.scalar(
        select(MatchCycle)
        .where(MatchCycle.match_id == match_id)
        .order_by(MatchCycle.cycle_number.desc())
        .limit(1)
    )


async def _require_cycle(
    session: AsyncSession, match_id: str, cycle_number: int | None
) -> MatchCycle:
    cycle = await _find_cycle(session, match_id, cycle_number)
    if cycle is None:
        raise CycleNotFoundError(match_id, cycle_number)
    return cycle


async def _build_match_items(
    session: AsyncSession, matches: list[Match]
) -> list[MatchListItem]:
    if not matches:
        return []
    match_ids = [match.id for match in matches]
    teams = list(
        await session.scalars(
            select(Team)
            .where(Team.match_id.in_(match_ids))
            .order_by(Team.display_order)
        )
    )
    teams_by_match: dict[str, list[Team]] = defaultdict(list)
    for team in teams:
        teams_by_match[team.match_id].append(team)

    cycles = list(
        await session.scalars(
            select(MatchCycle)
            .where(MatchCycle.match_id.in_(match_ids))
            .order_by(MatchCycle.cycle_number)
        )
    )
    cycle_by_match: dict[str, MatchCycle] = {}
    for cycle in cycles:
        current = cycle_by_match.get(cycle.match_id)
        if (
            current is None
            or cycle.status == "live"
            or (current.status != "live" and cycle.cycle_number > current.cycle_number)
        ):
            cycle_by_match[cycle.match_id] = cycle

    cycle_ids = [cycle.id for cycle in cycle_by_match.values()]
    innings_by_cycle: dict[uuid.UUID, list[Innings]] = defaultdict(list)
    if cycle_ids:
        innings_rows = list(
            await session.scalars(
                select(Innings)
                .where(Innings.cycle_id.in_(cycle_ids))
                .order_by(Innings.innings_number)
            )
        )
        for innings in innings_rows:
            innings_by_cycle[innings.cycle_id].append(innings)

    last_event_rows = (
        await session.execute(
            select(Ball.match_id, func.max(Ball.created_at))
            .where(Ball.match_id.in_(match_ids))
            .group_by(Ball.match_id)
        )
    ).all()
    last_event_by_match: dict[str, datetime] = {
        match_id: last_event for match_id, last_event in last_event_rows
    }

    items: list[MatchListItem] = []
    for match in matches:
        current_cycle = cycle_by_match.get(match.id)
        cycle_innings = (
            innings_by_cycle.get(current_cycle.id, []) if current_cycle else []
        )
        live_innings = next(
            (inn for inn in cycle_innings if inn.status == "in_progress"), None
        )
        latest_innings = cycle_innings[-1] if cycle_innings else None
        display_innings = live_innings or latest_innings
        by_batting_team = {inn.batting_team_id: inn for inn in cycle_innings}

        team_summaries: list[MatchTeamSummary] = []
        for team in teams_by_match.get(match.id, []):
            team_innings = by_batting_team.get(team.id)
            if team_innings is None:
                team_summaries.append(
                    MatchTeamSummary(name=team.name, short_name=team.short_name)
                )
            else:
                team_summaries.append(
                    MatchTeamSummary(
                        name=team.name,
                        short_name=team.short_name,
                        runs=team_innings.total_runs,
                        wickets=team_innings.wickets,
                        overs=format_overs(team_innings.legal_balls),
                    )
                )

        items.append(
            MatchListItem(
                id=match.id,
                name=match.name,
                status=match.status,
                format=match.format,
                is_simulated=match.is_simulated,
                teams=team_summaries,
                current_innings=(
                    display_innings.innings_number if display_innings else None
                ),
                run_rate=(
                    calculate_run_rate(
                        display_innings.total_runs, display_innings.legal_balls
                    )
                    if display_innings is not None
                    else None
                ),
                last_event_at=last_event_by_match.get(match.id),
            )
        )
    return items


async def list_matches(session: AsyncSession) -> list[MatchListItem]:
    matches = list(
        await session.scalars(select(Match).order_by(Match.created_at, Match.id))
    )
    return await _build_match_items(session, matches)


async def get_match_detail(session: AsyncSession, match_id: str) -> MatchDetail:
    match = await session.get(Match, match_id)
    if match is None:
        raise MatchNotFoundError(match_id)
    item = (await _build_match_items(session, [match]))[0]
    teams = await _load_teams(session, match_id)
    teams_by_id = {team.id: team for team in teams}
    cycle = await _find_cycle(session, match_id, None)
    briefs: list[InningsBrief] = []
    if cycle is not None:
        innings_rows = list(
            await session.scalars(
                select(Innings)
                .where(Innings.cycle_id == cycle.id)
                .order_by(Innings.innings_number)
            )
        )
        for innings in innings_rows:
            batting_team = teams_by_id[innings.batting_team_id]
            bowling_team = teams_by_id[innings.bowling_team_id]
            briefs.append(
                InningsBrief(
                    innings_id=innings.id,
                    innings_number=innings.innings_number,
                    batting_team=batting_team.name,
                    batting_team_short_name=batting_team.short_name,
                    bowling_team=bowling_team.name,
                    bowling_team_short_name=bowling_team.short_name,
                    status=innings.status,
                    total_runs=innings.total_runs,
                    wickets=innings.wickets,
                    legal_balls=innings.legal_balls,
                    overs=format_overs(innings.legal_balls),
                    run_rate=calculate_run_rate(
                        innings.total_runs, innings.legal_balls
                    ),
                    target=innings.target,
                    result_summary=innings.result_summary,
                )
            )
    last_seq = await session.scalar(
        select(func.max(Ball.seq)).where(Ball.match_id == match_id)
    )
    return MatchDetail(
        **item.model_dump(),
        last_seq=int(last_seq) if last_seq is not None else None,
        cycle_id=cycle.id if cycle else None,
        cycle_number=cycle.cycle_number if cycle else None,
        cycle_status=cycle.status if cycle else None,
        cycle_result_summary=cycle.result_summary if cycle else None,
        innings=briefs,
    )


async def list_balls(
    session: AsyncSession, match_id: str, since: int = 0
) -> BallListResponse:
    match = await session.get(Match, match_id)
    if match is None:
        raise MatchNotFoundError(match_id)
    balls = list(
        await session.scalars(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.seq > since)
            .order_by(Ball.seq)
        )
    )
    player_rows = (
        await session.execute(
            select(Player.id, Player.name)
            .join(Team, Player.team_id == Team.id)
            .where(Team.match_id == match_id)
        )
    ).all()
    player_names = {player_id: name for player_id, name in player_rows}
    items = [
        BallItem(
            id=ball.id,
            seq=ball.seq,
            match_id=ball.match_id,
            cycle_id=ball.cycle_id,
            innings_id=ball.innings_id,
            innings_number=ball.innings_number,
            over_number=ball.over_number,
            delivery_in_over=ball.delivery_in_over,
            legal_ball_in_over=ball.legal_ball_in_over,
            batter_id=ball.batter_id,
            batter_name=player_names.get(ball.batter_id, ""),
            non_striker_id=ball.non_striker_id,
            non_striker_name=player_names.get(ball.non_striker_id, ""),
            bowler_id=ball.bowler_id,
            bowler_name=player_names.get(ball.bowler_id, ""),
            batter_runs=ball.batter_runs,
            extra_runs=ball.extra_runs,
            total_runs=ball.total_runs,
            extra_type=ball.extra_type,
            delivery_type=ball.delivery_type,
            is_legal=ball.is_legal,
            is_wicket=ball.is_wicket,
            wicket_type=ball.wicket_type,
            dismissed_batter_id=ball.dismissed_batter_id,
            dismissed_batter_name=(
                player_names.get(ball.dismissed_batter_id)
                if ball.dismissed_batter_id is not None
                else None
            ),
            created_at=ball.created_at,
        )
        for ball in balls
    ]
    return BallListResponse(balls=items)


async def _replay_cycle(
    session: AsyncSession, match: Match, cycle: MatchCycle
) -> tuple[
    dict[uuid.UUID, Team],
    list[tuple[Innings, Team, Team, ReplayedInnings]],
    list[Ball],
]:
    teams = await _load_teams(session, match.id)
    teams_by_id = {team.id: team for team in teams}
    innings_rows = list(
        await session.scalars(
            select(Innings)
            .where(Innings.cycle_id == cycle.id)
            .order_by(Innings.innings_number)
        )
    )
    balls = list(
        await session.scalars(
            select(Ball).where(Ball.cycle_id == cycle.id).order_by(Ball.seq)
        )
    )
    balls_by_innings: dict[uuid.UUID, list[Ball]] = defaultdict(list)
    for ball in balls:
        balls_by_innings[ball.innings_id].append(ball)
    replayed: list[tuple[Innings, Team, Team, ReplayedInnings]] = []
    for innings in innings_rows:
        batting_team = teams_by_id[innings.batting_team_id]
        bowling_team = teams_by_id[innings.bowling_team_id]
        result = replay_innings(
            innings_number=innings.innings_number,
            balls=balls_by_innings[innings.id],
            batting_players=batting_team.players,
            bowling_players=bowling_team.players,
            target=innings.target,
            status=innings.status,
        )
        replayed.append((innings, batting_team, bowling_team, result))
    return teams_by_id, replayed, balls


def _innings_scorecard(
    innings: Innings,
    batting_team: Team,
    bowling_team: Team,
    replayed: ReplayedInnings,
    player_names: dict[uuid.UUID, str],
) -> InningsScorecard:
    batting = [
        BattingLine(
            player_id=line.player_id,
            name=line.name,
            batting_order=line.batting_order,
            did_bat=line.did_bat,
            runs=line.runs,
            balls_faced=line.balls_faced,
            fours=line.fours,
            sixes=line.sixes,
            strike_rate=line.strike_rate,
            is_out=line.is_out,
            dismissal=line.dismissal,
            dismissal_bowler_id=line.dismissal_bowler_id,
            dismissal_bowler_name=(
                player_names.get(line.dismissal_bowler_id)
                if line.dismissal_bowler_id is not None
                else None
            ),
        )
        for line in replayed.batting
    ]
    bowling = [
        BowlingLine(
            player_id=line.player_id,
            name=line.name,
            overs=line.overs,
            legal_balls=line.legal_balls,
            maidens=line.maidens,
            runs_conceded=line.runs_conceded,
            wickets=line.wickets,
            wides=line.wides,
            no_balls=line.no_balls,
            economy=line.economy,
        )
        for line in replayed.bowling
    ]
    return InningsScorecard(
        innings_id=innings.id,
        innings_number=innings.innings_number,
        batting_team=batting_team.name,
        batting_team_short_name=batting_team.short_name,
        bowling_team=bowling_team.name,
        bowling_team_short_name=bowling_team.short_name,
        status=innings.status,
        completed=replayed.completed,
        total_runs=replayed.total_runs,
        wickets=replayed.wickets,
        legal_balls=replayed.legal_balls,
        overs=replayed.overs,
        run_rate=replayed.run_rate,
        target=replayed.target,
        total_deliveries=replayed.total_deliveries,
        last_seq=replayed.last_seq,
        batting=batting,
        bowling=bowling,
        extras=ExtrasBreakdownResponse(
            wides=replayed.extras.wides,
            no_balls=replayed.extras.no_balls,
            byes=replayed.extras.byes,
            leg_byes=replayed.extras.leg_byes,
            total=replayed.extras.total,
        ),
        fall_of_wickets=[
            FallOfWicketItem(
                wicket_number=fow.wicket_number,
                score=fow.score,
                over=fow.over,
                ball_seq=fow.ball_seq,
                batter_id=fow.batter_id,
                batter_name=fow.batter_name,
                dismissal=fow.dismissal,
                bowler_id=fow.bowler_id,
                bowler_name=fow.bowler_name,
            )
            for fow in replayed.fall_of_wickets
        ],
        current_over=CurrentOverResponse(
            over_number=replayed.current_over.over_number,
            deliveries=[
                CurrentOverDelivery(
                    seq=ball.seq,
                    over_number=ball.over_number,
                    delivery_in_over=ball.delivery_in_over,
                    batter_id=ball.batter_id,
                    bowler_id=ball.bowler_id,
                    batter_runs=ball.batter_runs,
                    extra_runs=ball.extra_runs,
                    total_runs=ball.total_runs,
                    extra_type=ball.extra_type,
                    delivery_type=ball.delivery_type,
                    is_legal=ball.is_legal,
                    is_wicket=ball.is_wicket,
                    wicket_type=ball.wicket_type,
                    dismissed_batter_id=ball.dismissed_batter_id,
                )
                for ball in replayed.current_over.deliveries
            ],
        ),
        current_striker_id=replayed.striker_id,
        current_striker_name=(
            player_names.get(replayed.striker_id)
            if replayed.striker_id is not None
            else None
        ),
        non_striker_id=replayed.non_striker_id,
        non_striker_name=(
            player_names.get(replayed.non_striker_id)
            if replayed.non_striker_id is not None
            else None
        ),
        current_bowler_id=replayed.bowler_id,
        current_bowler_name=(
            player_names.get(replayed.bowler_id)
            if replayed.bowler_id is not None
            else None
        ),
        needs_new_bowler=replayed.needs_new_bowler,
        result_summary=innings.result_summary,
    )


async def get_scorecard(
    session: AsyncSession, match_id: str, cycle_number: int | None = None
) -> MatchScorecard:
    match = await session.get(Match, match_id)
    if match is None:
        raise MatchNotFoundError(match_id)
    cycle = await _require_cycle(session, match_id, cycle_number)
    teams_by_id, replayed, _balls = await _replay_cycle(session, match, cycle)
    player_names = {
        player.id: player.name
        for team in teams_by_id.values()
        for player in team.players
    }
    return MatchScorecard(
        match_id=match.id,
        match_name=match.name,
        status=match.status,
        format=match.format,
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        cycle_status=cycle.status,
        cycle_result_summary=cycle.result_summary,
        innings=[
            _innings_scorecard(
                innings,
                batting_team,
                bowling_team,
                result,
                player_names,
            )
            for innings, batting_team, bowling_team, result in replayed
        ],
    )


async def get_stats(
    session: AsyncSession, match_id: str, cycle_number: int | None = None
) -> MatchStats:
    match = await session.get(Match, match_id)
    if match is None:
        raise MatchNotFoundError(match_id)
    cycle = await _require_cycle(session, match_id, cycle_number)
    _teams_by_id, replayed, balls = await _replay_cycle(session, match, cycle)

    total_deliveries = len(balls)
    legal_balls = sum(1 for ball in balls if ball.is_legal)
    total_runs = sum(ball.total_runs for ball in balls)
    total_wickets = sum(1 for ball in balls if ball.is_wicket)
    fours = sum(1 for ball in balls if ball.batter_runs == 4)
    sixes = sum(1 for ball in balls if ball.batter_runs == 6)
    dot_balls = sum(
        1
        for ball in balls
        if ball.is_legal and ball.extra_type is None and ball.batter_runs == 0
    )
    wides = sum(ball.extra_runs for ball in balls if ball.extra_type == "wide")
    no_balls = sum(ball.extra_runs for ball in balls if ball.extra_type == "no_ball")
    byes = sum(ball.extra_runs for ball in balls if ball.extra_type == "bye")
    leg_byes = sum(ball.extra_runs for ball in balls if ball.extra_type == "leg_bye")
    cycles_completed = int(
        await session.scalar(
            select(func.count())
            .select_from(MatchCycle)
            .where(
                MatchCycle.match_id == match_id,
                MatchCycle.status == "completed",
            )
        )
        or 0
    )
    innings_stats: list[InningsStats] = []
    for innings, _batting, _bowling, result in replayed:
        innings_balls = [ball for ball in balls if ball.innings_id == innings.id]
        innings_stats.append(
            InningsStats(
                innings_number=innings.innings_number,
                runs=result.total_runs,
                wickets=result.wickets,
                legal_balls=result.legal_balls,
                overs=result.overs,
                run_rate=result.run_rate,
                extras=ExtrasBreakdownResponse(
                    wides=result.extras.wides,
                    no_balls=result.extras.no_balls,
                    byes=result.extras.byes,
                    leg_byes=result.extras.leg_byes,
                    total=result.extras.total,
                ),
                fours=sum(line.fours for line in result.batting),
                sixes=sum(line.sixes for line in result.batting),
                dot_balls=sum(
                    1
                    for ball in innings_balls
                    if ball.is_legal
                    and ball.extra_type is None
                    and ball.batter_runs == 0
                ),
                total_deliveries=result.total_deliveries,
            )
        )
    return MatchStats(
        match_id=match_id,
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        cycle_status=cycle.status,
        cycle_result_summary=cycle.result_summary,
        total_deliveries=total_deliveries,
        total_runs=total_runs,
        total_wickets=total_wickets,
        legal_balls=legal_balls,
        overs=format_overs(legal_balls),
        run_rate=calculate_run_rate(total_runs, legal_balls),
        fours=fours,
        sixes=sixes,
        dot_balls=dot_balls,
        extras=ExtrasBreakdownResponse(
            wides=wides,
            no_balls=no_balls,
            byes=byes,
            leg_byes=leg_byes,
            total=wides + no_balls + byes + leg_byes,
        ),
        innings=innings_stats,
        last_seq=balls[-1].seq if balls else None,
        last_event_at=max((ball.created_at for ball in balls), default=None),
        cycles_completed=cycles_completed,
    )
