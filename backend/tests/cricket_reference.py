"""Independent T20 replay used by integration tests.

This file deliberately does not import the application's cricket engine. It
recomputes scorecards and projections straight from persisted ``balls`` rows so
tests can detect drift in either the engine or the stored projections.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

BOWLER_CREDITED_WICKETS = frozenset(
    {"bowled", "caught", "lbw", "stumped", "hit_wicket"}
)
BOWLER_CHARGED_EXTRAS = frozenset({"wide", "no_ball"})


def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def run_rate(runs: int, legal_balls: int) -> float:
    if legal_balls <= 0:
        return 0.0
    return runs * 6 / legal_balls


def _running_parity(ball: Any) -> bool:
    extra_type = ball.extra_type
    if extra_type == "wide":
        return (ball.extra_runs - 1) % 2 == 1
    if extra_type == "no_ball":
        return (ball.batter_runs + ball.extra_runs - 1) % 2 == 1
    if extra_type in ("bye", "leg_bye"):
        return ball.extra_runs % 2 == 1
    return ball.batter_runs % 2 == 1


def replay_innings_reference(
    *,
    innings_number: int,
    balls: Sequence[Any],
    batting_players: Sequence[Any],
    bowling_players: Sequence[Any],
    target: int | None,
    status: str | None = None,
) -> dict[str, Any]:
    ordered = sorted(balls, key=lambda row: row.seq)
    batting_order = sorted(batting_players, key=lambda p: p.batting_order)
    bowling_options = sorted(
        (p for p in bowling_players if p.bowling_order is not None),
        key=lambda p: (p.bowling_order, p.batting_order),
    )
    assert len(batting_order) >= 2

    names = {p.id: p.name for p in [*batting_order, *bowling_options]}
    batting: dict[uuid.UUID, dict[str, Any]] = {
        p.id: {
            "player_id": p.id,
            "name": p.name,
            "batting_order": p.batting_order,
            "did_bat": False,
            "runs": 0,
            "balls_faced": 0,
            "fours": 0,
            "sixes": 0,
            "is_out": False,
            "dismissal": None,
            "dismissal_bowler_id": None,
        }
        for p in batting_order
    }
    bowling: dict[uuid.UUID, dict[str, Any]] = {
        p.id: {
            "player_id": p.id,
            "name": p.name,
            "legal_balls": 0,
            "maidens": 0,
            "runs_conceded": 0,
            "wickets": 0,
            "wides": 0,
            "no_balls": 0,
        }
        for p in bowling_options
    }

    striker: uuid.UUID = batting_order[0].id
    non_striker: uuid.UUID = batting_order[1].id
    next_batter_index = 2
    used_batters = {striker, non_striker}
    bowler_id: uuid.UUID | None = None

    total_runs = 0
    wickets = 0
    legal_balls = 0
    extras = {"wides": 0, "no_balls": 0, "byes": 0, "leg_byes": 0}
    fall_of_wickets: list[dict[str, Any]] = []
    over_legal: dict[tuple[uuid.UUID, int], int] = defaultdict(int)
    over_runs: dict[tuple[uuid.UUID, int], int] = defaultdict(int)
    completed = False

    for ball in ordered:
        assert ball.batter_id == striker, (
            f"seq {ball.seq}: expected striker {striker}, got {ball.batter_id}"
        )
        assert ball.non_striker_id == non_striker, (
            f"seq {ball.seq}: expected non-striker {non_striker}, "
            f"got {ball.non_striker_id}"
        )
        assert ball.batter_id != ball.non_striker_id
        assert ball.total_runs == ball.batter_runs + ball.extra_runs

        total_runs += ball.total_runs
        if ball.is_legal:
            legal_balls += 1

        if ball.extra_type == "wide":
            extras["wides"] += ball.extra_runs
        elif ball.extra_type == "no_ball":
            extras["no_balls"] += ball.extra_runs
        elif ball.extra_type == "bye":
            extras["byes"] += ball.extra_runs
        elif ball.extra_type == "leg_bye":
            extras["leg_byes"] += ball.extra_runs

        bat = batting[ball.batter_id]
        if ball.extra_type != "wide":
            bat["balls_faced"] += 1
        bat["runs"] += ball.batter_runs
        if ball.batter_runs == 4:
            bat["fours"] += 1
        elif ball.batter_runs == 6:
            bat["sixes"] += 1
        bat["did_bat"] = True
        batting[ball.non_striker_id]["did_bat"] = True

        bowl = bowling[ball.bowler_id]
        charged = ball.batter_runs + (
            ball.extra_runs if ball.extra_type in BOWLER_CHARGED_EXTRAS else 0
        )
        bowl["runs_conceded"] += charged
        key = (ball.bowler_id, ball.over_number)
        over_runs[key] += charged
        if ball.is_legal:
            bowl["legal_balls"] += 1
            over_legal[key] += 1
        if ball.extra_type == "wide":
            bowl["wides"] += 1
        elif ball.extra_type == "no_ball":
            bowl["no_balls"] += 1

        if ball.is_wicket:
            wickets += 1
            dismissed = ball.dismissed_batter_id
            assert dismissed is not None
            batter = batting[dismissed]
            batter["is_out"] = True
            batter["dismissal"] = ball.wicket_type
            if ball.wicket_type in BOWLER_CREDITED_WICKETS:
                batter["dismissal_bowler_id"] = ball.bowler_id
                bowl["wickets"] += 1
            fall_of_wickets.append(
                {
                    "wicket_number": wickets,
                    "score": total_runs,
                    "over": format_overs(legal_balls),
                    "ball_seq": ball.seq,
                    "batter_id": dismissed,
                    "batter_name": names[dismissed],
                    "dismissal": ball.wicket_type,
                    "bowler_id": ball.bowler_id,
                    "bowler_name": names[ball.bowler_id],
                }
            )

        crossed = _running_parity(ball)
        if ball.is_wicket:
            if crossed:
                striker, non_striker = non_striker, striker
            if wickets < 10:
                incoming = batting_order[next_batter_index]
                next_batter_index += 1
                used_batters.add(incoming.id)
                batting[incoming.id]["did_bat"] = True
                dismissed_was_striker = dismissed == ball.batter_id
                dismissed_at_striker_end = dismissed_was_striker != crossed
                if dismissed_at_striker_end:
                    striker = incoming.id
                else:
                    non_striker = incoming.id
        elif crossed:
            striker, non_striker = non_striker, striker

        over_completed = bool(ball.is_legal and ball.legal_ball_in_over == 6)
        if over_completed:
            striker, non_striker = non_striker, striker
        bowler_id = ball.bowler_id

        completed = bool(
            wickets >= 10
            or legal_balls >= 120
            or (target is not None and total_runs >= target)
        )

    for key, count in over_legal.items():
        if count == 6 and over_runs.get(key, 0) == 0:
            bowling[key[0]]["maidens"] += 1

    last_over = ordered[-1].over_number if ordered else None
    current_over = [b for b in ordered if b.over_number == last_over]
    if ordered:
        needs_new_bowler = bool(
            ordered[-1].is_legal
            and ordered[-1].legal_ball_in_over == 6
            and not completed
        )
    else:
        needs_new_bowler = True

    bowling_lines = [
        {
            **bowling[p.id],
            "overs": format_overs(bowling[p.id]["legal_balls"]),
            "economy": (
                bowling[p.id]["runs_conceded"] * 6 / bowling[p.id]["legal_balls"]
                if bowling[p.id]["legal_balls"] > 0
                else None
            ),
        }
        for p in bowling_options
        if bowling[p.id]["legal_balls"] > 0
        or bowling[p.id]["wides"] > 0
        or bowling[p.id]["no_balls"] > 0
    ]
    batting_lines = []
    for p in batting_order:
        line = batting[p.id]
        batting_lines.append(
            {
                **line,
                "strike_rate": (
                    line["runs"] * 100 / line["balls_faced"]
                    if line["balls_faced"] > 0
                    else None
                ),
            }
        )

    return {
        "innings_number": innings_number,
        "status": status,
        "completed": completed,
        "total_runs": total_runs,
        "wickets": wickets,
        "legal_balls": legal_balls,
        "overs": format_overs(legal_balls),
        "run_rate": run_rate(total_runs, legal_balls),
        "target": target,
        "total_deliveries": len(ordered),
        "last_seq": ordered[-1].seq if ordered else None,
        "batting": batting_lines,
        "bowling": bowling_lines,
        "extras": {**extras, "total": sum(extras.values())},
        "fall_of_wickets": fall_of_wickets,
        "current_over": {
            "over_number": last_over,
            "seqs": [b.seq for b in current_over],
        },
        "striker_id": striker,
        "non_striker_id": non_striker,
        "bowler_id": bowler_id,
        "needs_new_bowler": needs_new_bowler,
        "next_batting_order": min(3 + wickets, 12),
        "used_batters": used_batters,
    }
