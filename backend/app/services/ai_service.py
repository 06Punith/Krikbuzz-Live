"""Grounded AI facts, persisted result queries, and Ask-the-Match logic.

All retrieval is explicit controlled SQL over persisted PostgreSQL rows. The
LLM only receives the resulting plain facts, never a database handle or SQL.
Provider failures and invalid output fall back to deterministic factual text,
which is always labelled ``provider="fallback"`` and ``is_fallback=True``.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.grounded import GroundedProvider, GroundedProviderError
from app.models.ai import AiCommentary, InningsSummary
from app.models.match import Match, MatchCycle, Player, Team
from app.models.scoring import Ball, Innings
from app.schemas.ai import (
    AiProvider,
    AskResponse,
    CommentaryItem,
    CommentaryResponse,
    InningsSummaryItem,
    InningsSummaryResponse,
)
from app.services.ai_grounding import (
    ASK_REFUSAL,
    GroundedValidationError,
    detect_ask_intent,
    fallback_ask_answer,
    fallback_commentary,
    fallback_summary,
    find_player_in_question,
    validate_ask_answer,
    validate_commentary_text,
    validate_summary_highlights,
)
from app.services.cricket_engine import (
    ReplayedInnings,
    calculate_run_rate,
    format_overs,
    replay_innings,
)
from app.services.scoring_service import MatchNotFoundError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CommentaryJobData:
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    ball_id: uuid.UUID
    innings_id: uuid.UUID
    innings_number: int
    over_number: int
    delivery_in_over: int
    seq: int
    facts: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SummaryJobData:
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    innings_id: uuid.UUID
    innings_number: int
    facts: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PreparedAsk:
    match_id: str
    question: str
    intent: str | None
    facts: dict[str, Any]


@dataclass(frozen=True, slots=True)
class AskAnswer:
    answer: str
    intent: str | None
    provider: AiProvider
    is_fallback: bool
    refused: bool


async def require_match(session: AsyncSession, match_id: str) -> None:
    exists = await session.scalar(select(Match.id).where(Match.id == match_id))
    if exists is None:
        raise MatchNotFoundError(match_id)


async def _load_teams(session: AsyncSession, match_id: str) -> list[Team]:
    teams = await session.scalars(
        select(Team)
        .options(selectinload(Team.players))
        .where(Team.match_id == match_id)
        .order_by(Team.display_order)
    )
    return list(teams.unique().all())


def _player_names(teams: list[Team]) -> dict[uuid.UUID, str]:
    return {player.id: player.name for team in teams for player in team.players}


def _top_batter(replayed: ReplayedInnings) -> dict[str, Any] | None:
    batters = [line for line in replayed.batting if line.did_bat]
    if not batters:
        return None
    ordered = sorted(
        batters,
        key=lambda line: (
            -line.runs,
            -(line.fours * 4 + line.sixes * 6),
            line.balls_faced,
            line.batting_order,
        ),
    )
    best = ordered[0]
    return {
        "name": best.name,
        "runs": best.runs,
        "balls_faced": best.balls_faced,
        "fours": best.fours,
        "sixes": best.sixes,
    }


def _best_bowler(replayed: ReplayedInnings) -> dict[str, Any] | None:
    bowlers = [
        line
        for line in replayed.bowling
        if line.legal_balls > 0 or line.wides > 0 or line.no_balls > 0
    ]
    if not bowlers:
        return None
    ordered = sorted(
        bowlers,
        key=lambda line: (
            -line.wickets,
            line.runs_conceded,
            -line.legal_balls,
            line.bowling_order,
        ),
    )
    best = ordered[0]
    return {
        "name": best.name,
        "wickets": best.wickets,
        "runs_conceded": best.runs_conceded,
        "overs": best.overs,
    }


async def build_commentary_job_data(
    session: AsyncSession, ball_id: uuid.UUID
) -> CommentaryJobData:
    """Load persisted delivery facts, including the score *after* this ball."""
    ball = await session.get(Ball, ball_id)
    if ball is None:
        raise LookupError(f"Ball {ball_id} was not found")
    cycle = await session.get(MatchCycle, ball.cycle_id)
    innings = await session.get(Innings, ball.innings_id)
    if cycle is None or innings is None:
        raise LookupError(f"Ball {ball_id} is missing its cycle or innings")
    teams = await _load_teams(session, ball.match_id)
    teams_by_id = {team.id: team for team in teams}
    batting_team = teams_by_id[innings.batting_team_id]
    bowling_team = teams_by_id[innings.bowling_team_id]
    names = _player_names(teams)

    row = (
        await session.execute(
            select(
                func.coalesce(func.sum(Ball.total_runs), 0),
                func.coalesce(
                    func.sum(case((Ball.is_wicket.is_(True), 1), else_=0)), 0
                ),
                func.coalesce(func.sum(case((Ball.is_legal.is_(True), 1), else_=0)), 0),
            ).where(Ball.innings_id == ball.innings_id, Ball.seq <= ball.seq)
        )
    ).one()
    total_runs, wickets, legal_balls = int(row[0]), int(row[1]), int(row[2])
    run_rate = round(calculate_run_rate(total_runs, legal_balls), 2)

    facts: dict[str, Any] = {
        "match_id": ball.match_id,
        "cycle_number": cycle.cycle_number,
        "innings_number": ball.innings_number,
        "ball": {
            "seq": ball.seq,
            "over_number": ball.over_number,
            "delivery_in_over": ball.delivery_in_over,
            "legal_ball_in_over": ball.legal_ball_in_over,
            "batter": names.get(ball.batter_id, "Unknown"),
            "non_striker": names.get(ball.non_striker_id, "Unknown"),
            "bowler": names.get(ball.bowler_id, "Unknown"),
            "batter_runs": ball.batter_runs,
            "extra_runs": ball.extra_runs,
            "total_runs": ball.total_runs,
            "extra_type": ball.extra_type,
            "delivery_type": ball.delivery_type,
            "is_legal": ball.is_legal,
            "is_wicket": ball.is_wicket,
            "wicket_type": ball.wicket_type,
            "dismissed_batter": (
                names.get(ball.dismissed_batter_id, "Unknown")
                if ball.dismissed_batter_id is not None
                else None
            ),
        },
        "score": {
            "batting_team": batting_team.name,
            "bowling_team": bowling_team.name,
            "status": "in_progress",
            "total_runs": total_runs,
            "wickets": wickets,
            "legal_balls": legal_balls,
            "overs": format_overs(legal_balls),
            "run_rate": run_rate,
        },
    }
    return CommentaryJobData(
        match_id=ball.match_id,
        cycle_id=ball.cycle_id,
        cycle_number=cycle.cycle_number,
        ball_id=ball.id,
        innings_id=ball.innings_id,
        innings_number=ball.innings_number,
        over_number=ball.over_number,
        delivery_in_over=ball.delivery_in_over,
        seq=ball.seq,
        facts=facts,
    )


async def build_summary_job_data(
    session: AsyncSession, innings_id: uuid.UUID
) -> SummaryJobData:
    """Replay persisted deliveries to build grounded innings-summary facts."""
    innings = await session.get(Innings, innings_id)
    if innings is None:
        raise LookupError(f"Innings {innings_id} was not found")
    cycle = await session.get(MatchCycle, innings.cycle_id)
    if cycle is None:
        raise LookupError(f"Innings {innings_id} is missing its cycle")
    teams = await _load_teams(session, cycle.match_id)
    teams_by_id = {team.id: team for team in teams}
    batting_team = teams_by_id[innings.batting_team_id]
    bowling_team = teams_by_id[innings.bowling_team_id]
    balls = list(
        await session.scalars(
            select(Ball).where(Ball.innings_id == innings.id).order_by(Ball.seq)
        )
    )
    replayed = replay_innings(
        innings_number=innings.innings_number,
        balls=balls,
        batting_players=batting_team.players,
        bowling_players=bowling_team.players,
        target=innings.target,
        status=innings.status,
    )
    top_scorer = _top_batter(replayed)
    best_bowler = _best_bowler(replayed)
    facts: dict[str, Any] = {
        "match_id": cycle.match_id,
        "cycle_number": cycle.cycle_number,
        "innings": {
            "innings_number": innings.innings_number,
            "batting_team": batting_team.name,
            "bowling_team": bowling_team.name,
            "status": "completed",
            "total_runs": replayed.total_runs,
            "wickets": replayed.wickets,
            "legal_balls": replayed.legal_balls,
            "overs": replayed.overs,
            "run_rate": round(replayed.run_rate, 2),
            "fours": sum(line.fours for line in replayed.batting),
            "sixes": sum(line.sixes for line in replayed.batting),
        },
        "extras": {
            "wides": replayed.extras.wides,
            "no_balls": replayed.extras.no_balls,
            "byes": replayed.extras.byes,
            "leg_byes": replayed.extras.leg_byes,
            "total": replayed.extras.total,
        },
        "top_scorer": top_scorer,
        "best_bowler": best_bowler,
        # Innings 1 stores a score line in ``result_summary``; only innings 2
        # holds the match result that belongs in a grounded summary.
        "result_summary": (
            innings.result_summary if innings.innings_number == 2 else None
        ),
    }
    return SummaryJobData(
        match_id=cycle.match_id,
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        innings_id=innings.id,
        innings_number=innings.innings_number,
        facts=facts,
    )


def _player_fact(
    *,
    question: str,
    player_name: str,
    player_role: str,
    batting_line: Any,
    bowling_line: Any,
) -> dict[str, Any]:
    lowered = question.lower()
    if any(
        hint in lowered for hint in ("bowl", "conceded", "economy", "spell", "wicket")
    ):
        is_bowling = True
    elif any(
        hint in lowered for hint in ("bat", "run", "six", "four", "score", "strike")
    ):
        is_bowling = False
    elif player_role == "bowler":
        is_bowling = True
    elif player_role in ("batter", "wicketkeeper"):
        is_bowling = False
    else:
        batted = bool(
            batting_line is not None
            and (
                batting_line.did_bat
                or batting_line.balls_faced > 0
                or batting_line.runs > 0
            )
        )
        bowled = bool(
            bowling_line is not None
            and (
                bowling_line.legal_balls > 0
                or bowling_line.wides > 0
                or bowling_line.no_balls > 0
            )
        )
        is_bowling = bowled and not batted
    if is_bowling:
        wickets = int(bowling_line.wickets) if bowling_line is not None else 0
        runs_conceded = (
            int(bowling_line.runs_conceded) if bowling_line is not None else 0
        )
        overs = bowling_line.overs if bowling_line is not None else "0.0"
        economy = bowling_line.economy if bowling_line is not None else None
        return {
            "name": player_name,
            "role": "bowler",
            "wickets": wickets,
            "runs_conceded": runs_conceded,
            "overs": overs,
            "economy": round(economy, 2) if economy is not None else None,
        }
    return {
        "name": player_name,
        "role": "batter",
        "runs": int(batting_line.runs) if batting_line is not None else 0,
        "balls_faced": (
            int(batting_line.balls_faced) if batting_line is not None else 0
        ),
        "fours": int(batting_line.fours) if batting_line is not None else 0,
        "sixes": int(batting_line.sixes) if batting_line is not None else 0,
        "is_out": bool(batting_line.is_out) if batting_line is not None else False,
    }


async def _build_ask_facts(
    session: AsyncSession,
    match_id: str,
    question: str,
    intent: str,
) -> dict[str, Any]:
    teams = await _load_teams(session, match_id)
    players_by_name = {player.name: player for team in teams for player in team.players}
    teams_by_id = {team.id: team for team in teams}
    cycle = await session.scalar(
        select(MatchCycle)
        .where(MatchCycle.match_id == match_id, MatchCycle.status == "live")
        .order_by(MatchCycle.cycle_number.desc())
        .limit(1)
    )
    if cycle is None:
        cycle = await session.scalar(
            select(MatchCycle)
            .where(MatchCycle.match_id == match_id)
            .order_by(MatchCycle.cycle_number.desc())
            .limit(1)
        )
    facts: dict[str, Any] = {
        "cycle_number": cycle.cycle_number if cycle is not None else None,
        "innings": None,
        "boundaries": {"fours": 0, "sixes": 0},
        "top_scorer": None,
        "best_bowler": None,
        "player": None,
        "last_over": None,
        "result_summary": None,
    }
    if cycle is None:
        return facts
    # The live innings is always the newest innings in a live cycle; for a
    # completed cycle the latest innings is the most recent state.
    innings = await session.scalar(
        select(Innings)
        .where(Innings.cycle_id == cycle.id)
        .order_by(Innings.innings_number.desc())
        .limit(1)
    )
    if innings is None:
        return facts
    batting_team = teams_by_id[innings.batting_team_id]
    bowling_team = teams_by_id[innings.bowling_team_id]
    balls = list(
        await session.scalars(
            select(Ball).where(Ball.innings_id == innings.id).order_by(Ball.seq)
        )
    )
    replayed = replay_innings(
        innings_number=innings.innings_number,
        balls=balls,
        batting_players=batting_team.players,
        bowling_players=bowling_team.players,
        target=innings.target,
        status=innings.status,
    )
    names = _player_names(teams)
    target = replayed.target
    runs_needed = max(target - replayed.total_runs, 0) if target is not None else None
    facts["innings"] = {
        "innings_number": innings.innings_number,
        "batting_team": batting_team.name,
        "bowling_team": bowling_team.name,
        "status": innings.status,
        "total_runs": replayed.total_runs,
        "wickets": replayed.wickets,
        "legal_balls": replayed.legal_balls,
        "overs": replayed.overs,
        "run_rate": round(replayed.run_rate, 2),
        "target": target,
        "runs_needed": runs_needed,
        "balls_remaining": max(120 - replayed.legal_balls, 0),
    }
    facts["boundaries"] = {
        "fours": sum(line.fours for line in replayed.batting),
        "sixes": sum(line.sixes for line in replayed.batting),
    }
    facts["top_scorer"] = _top_batter(replayed)
    facts["best_bowler"] = _best_bowler(replayed)
    facts["result_summary"] = innings.result_summary
    if balls:
        latest_over = max(ball.over_number for ball in balls)
        over_balls = [ball for ball in balls if ball.over_number == latest_over]
        facts["last_over"] = {
            "over_number": latest_over,
            "runs": sum(ball.total_runs for ball in over_balls),
            "wickets": sum(1 for ball in over_balls if ball.is_wicket),
            "deliveries": [
                {
                    "batter": names.get(ball.batter_id, "Unknown"),
                    "bowler": names.get(ball.bowler_id, "Unknown"),
                    "batter_runs": ball.batter_runs,
                    "extra_runs": ball.extra_runs,
                    "total_runs": ball.total_runs,
                    "extra_type": ball.extra_type,
                    "is_wicket": ball.is_wicket,
                    "wicket_type": ball.wicket_type,
                    "dismissed_batter": (
                        names.get(ball.dismissed_batter_id, "Unknown")
                        if ball.dismissed_batter_id is not None
                        else None
                    ),
                }
                for ball in over_balls
            ],
        }
    if intent == "player":
        matched_name = find_player_in_question(question, list(players_by_name))
        if matched_name is not None:
            player = players_by_name[matched_name]
            batting_line = next(
                (line for line in replayed.batting if line.player_id == player.id),
                None,
            )
            bowling_line = next(
                (line for line in replayed.bowling if line.player_id == player.id),
                None,
            )
            facts["player"] = _player_fact(
                question=question,
                player_name=player.name,
                player_role=player.role,
                batting_line=batting_line,
                bowling_line=bowling_line,
            )
    return facts


async def prepare_ask(
    session: AsyncSession, match_id: str, question: str
) -> PreparedAsk:
    await require_match(session, match_id)
    rows = (
        await session.execute(
            select(Player.name)
            .join(Team, Player.team_id == Team.id)
            .where(Team.match_id == match_id)
        )
    ).scalars()
    player_names = list(rows)
    intent = detect_ask_intent(question, player_names)
    if intent is None:
        return PreparedAsk(
            match_id=match_id,
            question=question,
            intent=None,
            facts={},
        )
    facts = await _build_ask_facts(session, match_id, question, intent)
    return PreparedAsk(
        match_id=match_id,
        question=question,
        intent=intent,
        facts=facts,
    )


async def answer_prepared_ask(
    prepared: PreparedAsk, provider: GroundedProvider
) -> AskAnswer:
    if prepared.intent is None:
        return AskAnswer(
            answer=ASK_REFUSAL,
            intent=None,
            provider="fallback",
            is_fallback=True,
            refused=True,
        )
    try:
        raw = await provider.ask(prepared.facts, prepared.question)
        answer = validate_ask_answer(raw, prepared.facts)
    except (GroundedProviderError, GroundedValidationError) as exc:
        logger.warning(
            "Ask-the-Match provider fallback for match %s (%s)",
            prepared.match_id,
            type(exc).__name__,
        )
        answer = fallback_ask_answer(prepared.intent, prepared.facts)
        return AskAnswer(
            answer=answer,
            intent=prepared.intent,
            provider="fallback",
            is_fallback=True,
            refused=answer == ASK_REFUSAL,
        )
    except Exception as exc:
        logger.warning(
            "Unexpected Ask-the-Match provider failure for match %s (%s)",
            prepared.match_id,
            type(exc).__name__,
        )
        answer = fallback_ask_answer(prepared.intent, prepared.facts)
        return AskAnswer(
            answer=answer,
            intent=prepared.intent,
            provider="fallback",
            is_fallback=True,
            refused=answer == ASK_REFUSAL,
        )
    # Label the answer from the provider that actually produced it; unknown
    # provider names fail closed to the fallback label.
    provider_label = getattr(provider, "provider_name", "gemini")
    canonical_provider: AiProvider = "fallback"
    if provider_label == "gemini":
        canonical_provider = "gemini"
    elif provider_label == "groq":
        canonical_provider = "groq"
    if answer == ASK_REFUSAL:
        return AskAnswer(
            answer=ASK_REFUSAL,
            intent=prepared.intent,
            provider="fallback",
            is_fallback=True,
            refused=True,
        )
    return AskAnswer(
        answer=answer,
        intent=prepared.intent,
        provider=canonical_provider,
        is_fallback=False,
        refused=False,
    )


async def ask_match(
    session: AsyncSession,
    match_id: str,
    question: str,
    provider: GroundedProvider,
) -> AskResponse:
    prepared = await prepare_ask(session, match_id, question)
    answer = await answer_prepared_ask(prepared, provider)
    return AskResponse(
        match_id=match_id,
        question=question,
        answer=answer.answer,
        intent=answer.intent,
        provider=answer.provider,
        is_fallback=answer.is_fallback,
        refused=answer.refused,
    )


def _commentary_item(row: AiCommentary, cycle_number: int) -> CommentaryItem:
    return CommentaryItem(
        id=row.id,
        match_id=row.match_id,
        cycle_id=row.cycle_id,
        cycle_number=cycle_number,
        ball_id=row.ball_id,
        innings_id=row.innings_id,
        innings_number=row.innings_number,
        over_number=row.over_number,
        delivery_in_over=row.delivery_in_over,
        seq=row.seq,
        text=row.text,
        provider=row.provider,
        model=row.model,
        is_fallback=row.is_fallback,
        created_at=row.created_at,
    )


def _summary_item(row: InningsSummary, cycle_number: int) -> InningsSummaryItem:
    return InningsSummaryItem(
        id=row.id,
        match_id=row.match_id,
        cycle_id=row.cycle_id,
        cycle_number=cycle_number,
        innings_id=row.innings_id,
        innings_number=row.innings_number,
        highlights=list(row.highlights),
        provider=row.provider,
        model=row.model,
        is_fallback=row.is_fallback,
        created_at=row.created_at,
    )


def commentary_event_payload(item: CommentaryItem) -> dict[str, Any]:
    return {"type": "commentary", **item.model_dump(mode="json")}


def summary_event_payload(item: InningsSummaryItem) -> dict[str, Any]:
    return {"type": "innings_summary", **item.model_dump(mode="json")}


async def list_commentary(
    session: AsyncSession,
    match_id: str,
    *,
    limit: int = 100,
    after_seq: int | None = None,
) -> CommentaryResponse:
    await require_match(session, match_id)
    base = (
        select(AiCommentary, MatchCycle.cycle_number)
        .join(MatchCycle, AiCommentary.cycle_id == MatchCycle.id)
        .where(AiCommentary.match_id == match_id)
    )
    has_more = False
    if after_seq is not None:
        rows = list(
            await session.execute(
                base.where(AiCommentary.seq > after_seq)
                .order_by(AiCommentary.seq.asc(), AiCommentary.id.asc())
                .limit(limit + 1)
            )
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
    else:
        rows = list(
            await session.execute(
                base.order_by(AiCommentary.seq.desc(), AiCommentary.id.desc()).limit(
                    limit
                )
            )
        )
        rows.reverse()
    return CommentaryResponse(
        match_id=match_id,
        commentary=[_commentary_item(row, cycle_number) for row, cycle_number in rows],
        limit=limit,
        has_more=has_more,
    )


async def list_summaries(
    session: AsyncSession,
    match_id: str,
    *,
    limit: int = 20,
) -> InningsSummaryResponse:
    await require_match(session, match_id)
    rows = list(
        await session.execute(
            select(InningsSummary, MatchCycle.cycle_number)
            .join(MatchCycle, InningsSummary.cycle_id == MatchCycle.id)
            .where(InningsSummary.match_id == match_id)
            .order_by(
                MatchCycle.cycle_number.desc(),
                InningsSummary.innings_number.desc(),
                InningsSummary.created_at.desc(),
                InningsSummary.id.desc(),
            )
            .limit(limit)
        )
    )
    return InningsSummaryResponse(
        match_id=match_id,
        summaries=[_summary_item(row, cycle_number) for row, cycle_number in rows],
        limit=limit,
    )


def fallback_commentary_text(facts: dict[str, Any]) -> str:
    return fallback_commentary(facts)


def fallback_summary_highlights(facts: dict[str, Any]) -> list[str]:
    return fallback_summary(facts)


def validate_provider_commentary(raw: object, facts: dict[str, Any]) -> str:
    return validate_commentary_text(raw, facts)


def validate_provider_summary(raw: object, facts: dict[str, Any]) -> list[str]:
    return validate_summary_highlights(raw, facts)
