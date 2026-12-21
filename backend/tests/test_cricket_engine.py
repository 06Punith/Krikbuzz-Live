"""Unit tests for the pure T20 scoring engine and independent replay."""

from __future__ import annotations

import uuid

import pytest

from app.models.match import Player
from app.models.scoring import Ball
from app.services.cricket_engine import (
    BALLS_PER_OVER,
    MAX_LEGAL_BALLS,
    MAX_WICKETS,
    DeliverySpec,
    InningsCompleteError,
    InningsProgress,
    ScoringError,
    apply_delivery,
    calculate_run_rate,
    format_overs,
    replay_innings,
)

BATTERS = [uuid.UUID(int=index) for index in range(1, 12)]
BOWLERS = [uuid.UUID(int=100 + index) for index in range(1, 7)]
STRIKER, NON_STRIKER, THIRD, FOURTH, FIFTH, SIXTH = BATTERS[:6]
BOWLER_X, BOWLER_Y = BOWLERS[:2]


def make_progress(**overrides: object) -> InningsProgress:
    values: dict[str, object] = {
        "innings_number": 1,
        "striker_id": STRIKER,
        "non_striker_id": NON_STRIKER,
        "bowler_id": BOWLER_X,
        "next_batting_order": 3,
    }
    values.update(overrides)
    return InningsProgress(**values)  # type: ignore[arg-type]


def score(
    progress: InningsProgress,
    spec: DeliverySpec,
    *,
    over_number: int | None = None,
    delivery_in_over: int = 1,
    new_batter_id: uuid.UUID | None = None,
    bowler_id: uuid.UUID | None = None,
) -> tuple[InningsProgress, object]:
    return apply_delivery(  # type: ignore[return-value]
        progress,
        spec,
        striker_id=progress.striker_id,
        non_striker_id=progress.non_striker_id,
        bowler_id=bowler_id or progress.bowler_id or BOWLER_X,
        new_batter_id=new_batter_id,
        over_number=(
            over_number if over_number is not None else progress.next_over_number
        ),
        delivery_in_over=delivery_in_over,
    )


def make_players(
    ids: list[uuid.UUID],
    prefix: str,
    *,
    bowling_orders: dict[int, int] | None = None,
) -> list[Player]:
    team_id = uuid.uuid4()
    players: list[Player] = []
    for index, player_id in enumerate(ids, start=1):
        players.append(
            Player(
                id=player_id,
                team_id=team_id,
                name=f"{prefix}{index}",
                role="all_rounder",
                batting_order=index,
                bowling_order=(bowling_orders or {}).get(index),
            )
        )
    return players


def make_ball(
    *,
    seq: int,
    over_number: int,
    delivery_in_over: int,
    legal_ball_in_over: int | None,
    batter_id: uuid.UUID,
    non_striker_id: uuid.UUID,
    bowler_id: uuid.UUID,
    batter_runs: int = 0,
    extra_type: str | None = None,
    extra_runs: int = 0,
    wicket_type: str | None = None,
    dismissed_batter_id: uuid.UUID | None = None,
) -> Ball:
    is_legal = extra_type not in ("wide", "no_ball")
    total_runs = batter_runs + extra_runs
    if wicket_type is not None:
        delivery_type = "wicket"
    elif extra_type is not None:
        delivery_type = extra_type
    elif batter_runs == 4:
        delivery_type = "four"
    elif batter_runs == 6:
        delivery_type = "six"
    elif batter_runs == 0:
        delivery_type = "dot"
    else:
        delivery_type = "runs"
    return Ball(
        id=uuid.uuid4(),
        match_id="demo",
        cycle_id=uuid.uuid4(),
        innings_id=uuid.uuid4(),
        innings_number=1,
        seq=seq,
        over_number=over_number,
        delivery_in_over=delivery_in_over,
        legal_ball_in_over=legal_ball_in_over if is_legal else None,
        batter_id=batter_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        batter_runs=batter_runs,
        extra_runs=extra_runs,
        total_runs=total_runs,
        extra_type=extra_type,
        delivery_type=delivery_type,
        is_legal=is_legal,
        is_wicket=wicket_type is not None,
        wicket_type=wicket_type,
        dismissed_batter_id=dismissed_batter_id,
    )


def test_format_overs_uses_legal_ball_notation() -> None:
    assert format_overs(0) == "0.0"
    assert format_overs(1) == "0.1"
    assert format_overs(5) == "0.5"
    assert format_overs(6) == "1.0"
    assert format_overs(7) == "1.1"
    assert format_overs(19) == "3.1"
    assert format_overs(MAX_LEGAL_BALLS) == "20.0"
    with pytest.raises(ScoringError):
        format_overs(-1)


def test_calculate_run_rate_formula() -> None:
    assert calculate_run_rate(0, 0) == 0.0
    assert calculate_run_rate(60, 60) == 6.0
    assert calculate_run_rate(7, 12) == 3.5
    assert calculate_run_rate(100, 114) == pytest.approx(100 * 6 / 114)
    assert BALLS_PER_OVER == 6


@pytest.mark.parametrize(
    "kwargs",
    [
        {"batter_runs": 5},
        {"batter_runs": -1},
        {"extra_type": "bogus", "extra_runs": 1},
        {"extra_type": None, "extra_runs": 2},
        {"extra_type": "wide", "extra_runs": 0},
        {"extra_type": "wide", "extra_runs": 1, "batter_runs": 1},
        {"extra_type": "bye", "extra_runs": 1, "batter_runs": 1},
        {"extra_type": "leg_bye", "extra_runs": 1, "batter_runs": 2},
        {"wicket_type": "bowled"},
        {"wicket_type": "bowled", "dismissed_end": "non_striker"},
        {"wicket_type": "lbw", "dismissed_end": "striker", "batter_runs": 1},
        {
            "wicket_type": "caught",
            "dismissed_end": "striker",
            "extra_type": "no_ball",
            "extra_runs": 1,
        },
        {"wicket_type": "mystery", "dismissed_end": "striker"},
        {"dismissed_end": "striker"},
    ],
)
def test_delivery_spec_validation_rejects_invalid_input(kwargs: dict) -> None:
    with pytest.raises(ScoringError):
        DeliverySpec(**kwargs).validate()


def test_delivery_spec_properties_and_delivery_types() -> None:
    dot = DeliverySpec()
    assert dot.delivery_type == "dot"
    assert dot.is_legal and not dot.is_wicket and dot.total_runs == 0
    assert DeliverySpec(batter_runs=1).delivery_type == "runs"
    assert DeliverySpec(batter_runs=4).delivery_type == "four"
    assert DeliverySpec(batter_runs=6).delivery_type == "six"
    wide = DeliverySpec(extra_type="wide", extra_runs=1)
    assert wide.delivery_type == "wide"
    assert not wide.is_legal
    no_ball = DeliverySpec(batter_runs=1, extra_type="no_ball", extra_runs=1)
    assert no_ball.delivery_type == "no_ball"
    assert not no_ball.is_legal
    assert no_ball.total_runs == 2
    bye = DeliverySpec(extra_type="bye", extra_runs=2)
    assert bye.delivery_type == "bye"
    assert bye.is_legal
    leg_bye = DeliverySpec(extra_type="leg_bye", extra_runs=1)
    assert leg_bye.delivery_type == "leg_bye"
    assert leg_bye.is_legal
    wicket = DeliverySpec(wicket_type="run_out", dismissed_end="non_striker")
    assert wicket.delivery_type == "wicket"
    assert wicket.is_wicket and wicket.is_legal


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (DeliverySpec(batter_runs=0), False),
        (DeliverySpec(batter_runs=1), True),
        (DeliverySpec(batter_runs=2), False),
        (DeliverySpec(batter_runs=3), True),
        (DeliverySpec(batter_runs=4), False),
        (DeliverySpec(batter_runs=6), False),
        (DeliverySpec(extra_type="wide", extra_runs=1), False),
        (DeliverySpec(extra_type="wide", extra_runs=2), True),
        (DeliverySpec(extra_type="wide", extra_runs=3), False),
        (DeliverySpec(batter_runs=0, extra_type="no_ball", extra_runs=1), False),
        (DeliverySpec(batter_runs=1, extra_type="no_ball", extra_runs=1), True),
        (DeliverySpec(batter_runs=2, extra_type="no_ball", extra_runs=1), False),
        (DeliverySpec(batter_runs=1, extra_type="no_ball", extra_runs=2), False),
        (DeliverySpec(batter_runs=0, extra_type="no_ball", extra_runs=2), True),
        (DeliverySpec(extra_type="bye", extra_runs=1), True),
        (DeliverySpec(extra_type="bye", extra_runs=2), False),
        (DeliverySpec(extra_type="leg_bye", extra_runs=1), True),
        (DeliverySpec(extra_type="leg_bye", extra_runs=2), False),
        (DeliverySpec(extra_type="leg_bye", extra_runs=4), False),
        (
            DeliverySpec(wicket_type="run_out", dismissed_end="striker", batter_runs=1),
            True,
        ),
    ],
)
def test_strike_changes_for_runs_excludes_penalty_runs(
    spec: DeliverySpec, expected: bool
) -> None:
    assert spec.strike_changes_for_runs() is expected


def test_running_runs_update_projection_and_rotate_strike() -> None:
    progress = make_progress()
    next_progress, scored = score(progress, DeliverySpec(batter_runs=0))
    assert scored.total_runs == 0
    assert next_progress.total_runs == 0
    assert next_progress.legal_balls == 1
    assert next_progress.striker_id == STRIKER
    assert next_progress.non_striker_id == NON_STRIKER
    assert next_progress.wickets == 0
    assert not scored.innings_completed

    next_progress, _ = score(next_progress, DeliverySpec(batter_runs=1))
    assert next_progress.total_runs == 1
    assert next_progress.legal_balls == 2
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER

    next_progress, _ = score(next_progress, DeliverySpec(batter_runs=2))
    assert next_progress.total_runs == 3
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER

    next_progress, _ = score(next_progress, DeliverySpec(batter_runs=3))
    assert next_progress.total_runs == 6
    assert next_progress.striker_id == STRIKER
    assert next_progress.non_striker_id == NON_STRIKER

    next_progress, _ = score(next_progress, DeliverySpec(batter_runs=4))
    assert next_progress.total_runs == 10
    assert next_progress.striker_id == STRIKER
    next_progress, _ = score(next_progress, DeliverySpec(batter_runs=6))
    assert next_progress.total_runs == 16
    assert next_progress.legal_balls == 6
    # The sixth legal ball also ends the over, swapping the strike.
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER
    assert next_progress.overs == "1.0"
    assert next_progress.extras_total == 0


def test_wide_is_illegal_and_keeps_over_position() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(extra_type="wide", extra_runs=1),
        delivery_in_over=1,
    )
    assert not scored.is_legal
    assert scored.legal_ball_in_over is None
    assert scored.over_number == 1
    assert scored.delivery_in_over == 1
    assert scored.delivery_type == "wide"
    assert next_progress.total_runs == 1
    assert next_progress.legal_balls == 0
    assert next_progress.extras_wides == 1
    assert next_progress.overs == "0.0"
    assert next_progress.striker_id == STRIKER
    assert next_progress.non_striker_id == NON_STRIKER
    assert next_progress.next_over_number == 1

    # The next delivery is still in over 1, at delivery position 2.
    next_progress, scored = score(
        next_progress,
        DeliverySpec(extra_type="wide", extra_runs=2),
        delivery_in_over=2,
    )
    assert scored.over_number == 1
    assert scored.delivery_in_over == 2
    assert next_progress.legal_balls == 0
    assert next_progress.total_runs == 3
    assert next_progress.extras_wides == 3
    # A two-run wide has one non-penalty run, so the batters crossed.
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER

    next_progress, scored = score(
        next_progress,
        DeliverySpec(batter_runs=0),
        delivery_in_over=3,
    )
    assert scored.over_number == 1
    assert scored.legal_ball_in_over == 1
    assert scored.delivery_in_over == 3
    assert next_progress.legal_balls == 1
    assert next_progress.extras_wides == 3


def test_no_ball_is_illegal_and_combines_penalty_with_bat_runs() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(batter_runs=1, extra_type="no_ball", extra_runs=1),
        delivery_in_over=1,
    )
    assert not scored.is_legal
    assert scored.legal_ball_in_over is None
    assert scored.batter_runs == 1
    assert scored.total_runs == 2
    assert scored.delivery_type == "no_ball"
    assert next_progress.total_runs == 2
    assert next_progress.legal_balls == 0
    assert next_progress.extras_no_balls == 1
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER

    next_progress, scored = score(
        next_progress,
        DeliverySpec(batter_runs=4, extra_type="no_ball", extra_runs=1),
        delivery_in_over=2,
    )
    assert scored.total_runs == 5
    assert next_progress.total_runs == 7
    assert next_progress.legal_balls == 0
    assert next_progress.extras_no_balls == 2
    # Four running runs are even, so the strike does not change.
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER


def test_byes_and_leg_byes_are_legal_and_do_not_add_batter_runs() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(extra_type="bye", extra_runs=1),
    )
    assert scored.is_legal
    assert scored.legal_ball_in_over == 1
    assert scored.batter_runs == 0
    assert scored.total_runs == 1
    assert next_progress.legal_balls == 1
    assert next_progress.extras_byes == 1
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER

    next_progress, scored = score(
        next_progress,
        DeliverySpec(extra_type="leg_bye", extra_runs=2),
    )
    assert scored.is_legal
    assert scored.legal_ball_in_over == 2
    assert scored.total_runs == 2
    assert next_progress.total_runs == 3
    assert next_progress.legal_balls == 2
    assert next_progress.extras_leg_byes == 2
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == STRIKER


def test_six_legal_balls_end_over_and_swap_strike() -> None:
    progress = make_progress()
    for index in range(1, 6):
        progress, scored = score(
            progress,
            DeliverySpec(batter_runs=0),
            over_number=1,
            delivery_in_over=index,
        )
        assert scored.legal_ball_in_over == index
        assert progress.next_over_number == 1
    assert progress.striker_id == STRIKER

    progress, scored = score(
        progress,
        DeliverySpec(batter_runs=1),
        over_number=1,
        delivery_in_over=6,
    )
    assert scored.legal_ball_in_over == 6
    assert progress.legal_balls == 6
    assert progress.overs == "1.0"
    assert progress.next_over_number == 2
    # Single rotates strike, then the over-end swap rotates it back.
    assert progress.striker_id == STRIKER
    assert progress.non_striker_id == NON_STRIKER


def test_six_dots_swap_strike_at_over_end() -> None:
    progress = make_progress()
    for index in range(1, 7):
        progress, _ = score(
            progress,
            DeliverySpec(batter_runs=0),
            over_number=1,
            delivery_in_over=index,
        )
    assert progress.legal_balls == 6
    assert progress.striker_id == NON_STRIKER
    assert progress.non_striker_id == STRIKER


def test_illegal_delivery_does_not_end_over() -> None:
    progress = make_progress()
    for index in range(1, 6):
        progress, scored = score(
            progress,
            DeliverySpec(batter_runs=0),
            over_number=1,
            delivery_in_over=index,
        )
    assert scored.legal_ball_in_over == 5
    progress, scored = score(
        progress,
        DeliverySpec(extra_type="wide", extra_runs=1),
        over_number=1,
        delivery_in_over=6,
    )
    assert scored.legal_ball_in_over is None
    assert progress.legal_balls == 5
    assert progress.next_over_number == 1

    progress, scored = score(
        progress,
        DeliverySpec(batter_runs=0),
        over_number=1,
        delivery_in_over=7,
    )
    assert scored.legal_ball_in_over == 6
    assert progress.legal_balls == 6
    assert progress.next_over_number == 2
    assert progress.striker_id == NON_STRIKER


@pytest.mark.parametrize(
    "wicket_type", ["bowled", "caught", "lbw", "stumped", "hit_wicket"]
)
def test_striker_dismissals_replace_striker_with_new_batter(
    wicket_type: str,
) -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(wicket_type=wicket_type, dismissed_end="striker"),
        delivery_in_over=1,
        new_batter_id=THIRD,
    )
    assert scored.is_wicket
    assert scored.wicket_type == wicket_type
    assert scored.dismissed_batter_id == STRIKER
    assert next_progress.wickets == 1
    assert next_progress.total_runs == 0
    assert next_progress.legal_balls == 1
    assert next_progress.striker_id == THIRD
    assert next_progress.non_striker_id == NON_STRIKER
    assert next_progress.next_batting_order == 4


def test_run_out_of_non_striker_replaces_non_striker() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(wicket_type="run_out", dismissed_end="non_striker"),
        new_batter_id=THIRD,
    )
    assert scored.dismissed_batter_id == NON_STRIKER
    assert next_progress.wickets == 1
    assert next_progress.striker_id == STRIKER
    assert next_progress.non_striker_id == THIRD
    assert next_progress.next_batting_order == 4


def test_run_out_of_striker_replaces_striker() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(wicket_type="run_out", dismissed_end="striker"),
        new_batter_id=THIRD,
    )
    assert scored.dismissed_batter_id == STRIKER
    assert next_progress.striker_id == THIRD
    assert next_progress.non_striker_id == NON_STRIKER


def test_run_out_after_odd_completed_runs_rotates_before_replacement() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(batter_runs=1, wicket_type="run_out", dismissed_end="striker"),
        new_batter_id=THIRD,
    )
    assert scored.total_runs == 1
    assert scored.dismissed_batter_id == STRIKER
    assert next_progress.total_runs == 1
    assert next_progress.wickets == 1
    # The batters crossed for the completed run; the original non-striker is
    # now on strike and the incoming batter fills the non-striker's end.
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == THIRD

    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(batter_runs=1, wicket_type="run_out", dismissed_end="non_striker"),
        new_batter_id=THIRD,
    )
    assert scored.dismissed_batter_id == NON_STRIKER
    # After crossing, the run-out non-striker was at the striker's end, so the
    # incoming batter takes strike and the original striker is non-striker.
    assert next_progress.striker_id == THIRD
    assert next_progress.non_striker_id == STRIKER


def test_run_out_on_wide_or_no_ball_applies_running_parity() -> None:
    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(
            extra_type="wide",
            extra_runs=2,
            wicket_type="run_out",
            dismissed_end="striker",
        ),
        new_batter_id=THIRD,
    )
    assert not scored.is_legal
    assert scored.total_runs == 2
    assert next_progress.legal_balls == 0
    assert next_progress.extras_wides == 2
    assert next_progress.wickets == 1
    assert scored.dismissed_batter_id == STRIKER
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == THIRD

    progress = make_progress()
    next_progress, scored = score(
        progress,
        DeliverySpec(
            batter_runs=1,
            extra_type="no_ball",
            extra_runs=1,
            wicket_type="run_out",
            dismissed_end="non_striker",
        ),
        new_batter_id=THIRD,
    )
    assert not scored.is_legal
    assert scored.total_runs == 2
    assert next_progress.total_runs == 2
    assert next_progress.extras_no_balls == 1
    assert next_progress.legal_balls == 0
    assert scored.dismissed_batter_id == NON_STRIKER
    assert next_progress.striker_id == THIRD
    assert next_progress.non_striker_id == STRIKER


def test_wicket_on_last_ball_combines_replacement_and_over_swap() -> None:
    progress = make_progress(legal_balls=5, next_batting_order=3)
    next_progress, scored = score(
        progress,
        DeliverySpec(wicket_type="caught", dismissed_end="striker"),
        over_number=1,
        delivery_in_over=6,
        new_batter_id=THIRD,
    )
    assert scored.legal_ball_in_over == 6
    assert next_progress.legal_balls == 6
    assert next_progress.wickets == 1
    # New batter replaced the striker, then the over-end swap put the original
    # non-striker on strike for the next over.
    assert next_progress.striker_id == NON_STRIKER
    assert next_progress.non_striker_id == THIRD
    assert next_progress.next_over_number == 2


def test_wicket_validation_rules() -> None:
    progress = make_progress()
    with pytest.raises(ScoringError):
        score(
            progress,
            DeliverySpec(wicket_type="bowled", dismissed_end="striker"),
            new_batter_id=None,
        )
    with pytest.raises(ScoringError):
        score(
            progress,
            DeliverySpec(batter_runs=1),
            new_batter_id=THIRD,
        )
    with pytest.raises(ScoringError):
        score(
            progress,
            DeliverySpec(wicket_type="bowled", dismissed_end="striker"),
            new_batter_id=STRIKER,
        )
    tenth = make_progress(wickets=MAX_WICKETS - 1, next_batting_order=12)
    with pytest.raises(ScoringError):
        score(
            tenth,
            DeliverySpec(wicket_type="bowled", dismissed_end="striker"),
            new_batter_id=THIRD,
        )


def test_tenth_wicket_completes_innings_without_new_batter() -> None:
    progress = make_progress(wickets=MAX_WICKETS - 1, next_batting_order=12)
    next_progress, scored = score(
        progress,
        DeliverySpec(wicket_type="bowled", dismissed_end="striker"),
        new_batter_id=None,
    )
    assert next_progress.wickets == MAX_WICKETS
    assert next_progress.next_batting_order == 12
    assert scored.innings_completed
    assert next_progress.completed
    with pytest.raises(InningsCompleteError):
        score(next_progress, DeliverySpec(batter_runs=0))


def test_innings_completes_after_120_legal_balls() -> None:
    progress = make_progress(legal_balls=MAX_LEGAL_BALLS - 1)
    next_progress, scored = score(
        progress,
        DeliverySpec(batter_runs=0),
        over_number=20,
        delivery_in_over=6,
    )
    assert scored.legal_ball_in_over == 6
    assert next_progress.legal_balls == MAX_LEGAL_BALLS
    assert next_progress.overs == "20.0"
    assert scored.innings_completed
    assert next_progress.completed
    with pytest.raises(InningsCompleteError):
        score(next_progress, DeliverySpec(batter_runs=1), over_number=21)


def test_second_innings_completes_when_target_is_reached() -> None:
    progress = make_progress(innings_number=2, target=10, total_runs=6, legal_balls=3)
    assert not progress.completed
    next_progress, scored = score(progress, DeliverySpec(batter_runs=4))
    assert next_progress.total_runs == 10
    assert scored.innings_completed
    assert next_progress.completed
    with pytest.raises(InningsCompleteError):
        score(next_progress, DeliverySpec(batter_runs=0), over_number=2)

    chase = make_progress(innings_number=2, target=5, total_runs=2, legal_balls=0)
    next_chase, scored = score(chase, DeliverySpec(extra_type="wide", extra_runs=3))
    assert next_chase.total_runs == 5
    assert scored.innings_completed
    assert next_chase.completed


def test_apply_delivery_rejects_invalid_state() -> None:
    progress = make_progress()
    with pytest.raises(ScoringError):
        apply_delivery(
            progress,
            DeliverySpec(),
            striker_id=None,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            new_batter_id=None,
            over_number=1,
            delivery_in_over=1,
        )
    with pytest.raises(ScoringError):
        apply_delivery(
            progress,
            DeliverySpec(),
            striker_id=STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
            new_batter_id=None,
            over_number=1,
            delivery_in_over=1,
        )
    with pytest.raises(ScoringError):
        apply_delivery(
            progress,
            DeliverySpec(),
            striker_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=None,
            new_batter_id=None,
            over_number=1,
            delivery_in_over=1,
        )
    with pytest.raises(ScoringError):
        score(progress, DeliverySpec(), over_number=2, delivery_in_over=1)
    with pytest.raises(ScoringError):
        score(progress, DeliverySpec(), over_number=1, delivery_in_over=0)


def test_replay_empty_innings() -> None:
    batting = make_players(BATTERS, "Bat")
    bowling = make_players(
        BOWLERS, "Bowl", bowling_orders={index: index for index in range(1, 7)}
    )
    result = replay_innings(
        innings_number=1,
        balls=[],
        batting_players=batting,
        bowling_players=bowling,
    )
    assert result.innings_number == 1
    assert result.status == "in_progress"
    assert not result.completed
    assert result.total_runs == 0
    assert result.wickets == 0
    assert result.legal_balls == 0
    assert result.overs == "0.0"
    assert result.run_rate == 0.0
    assert result.total_deliveries == 0
    assert result.last_seq is None
    assert result.striker_id == STRIKER
    assert result.non_striker_id == NON_STRIKER
    assert result.bowler_id is None
    assert result.needs_new_bowler
    assert result.bowling == []
    assert result.fall_of_wickets == []
    assert result.extras.total == 0
    assert result.current_over.over_number is None
    assert result.current_over.deliveries == []
    assert all(not line.did_bat for line in result.batting)


def test_replay_extras_maidens_and_scorecard_aggregation() -> None:
    batting = make_players(BATTERS, "Bat")
    bowling = make_players(
        BOWLERS, "Bowl", bowling_orders={index: index for index in range(1, 7)}
    )
    balls = [
        make_ball(
            seq=1,
            over_number=1,
            delivery_in_over=1,
            legal_ball_in_over=1,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
        ),
        make_ball(
            seq=2,
            over_number=1,
            delivery_in_over=2,
            legal_ball_in_over=2,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            batter_runs=1,
        ),
        make_ball(
            seq=3,
            over_number=1,
            delivery_in_over=3,
            legal_ball_in_over=3,
            batter_id=NON_STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
            batter_runs=4,
        ),
        make_ball(
            seq=4,
            over_number=1,
            delivery_in_over=4,
            legal_ball_in_over=None,
            batter_id=NON_STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
            extra_type="wide",
            extra_runs=1,
        ),
        make_ball(
            seq=5,
            over_number=1,
            delivery_in_over=5,
            legal_ball_in_over=None,
            batter_id=NON_STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
            batter_runs=1,
            extra_type="no_ball",
            extra_runs=1,
        ),
        make_ball(
            seq=6,
            over_number=1,
            delivery_in_over=6,
            legal_ball_in_over=5,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            extra_type="bye",
            extra_runs=1,
        ),
        make_ball(
            seq=7,
            over_number=1,
            delivery_in_over=7,
            legal_ball_in_over=5,
            batter_id=NON_STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
            extra_type="leg_bye",
            extra_runs=2,
        ),
        make_ball(
            seq=8,
            over_number=1,
            delivery_in_over=8,
            legal_ball_in_over=6,
            batter_id=NON_STRIKER,
            non_striker_id=STRIKER,
            bowler_id=BOWLER_X,
        ),
    ]
    result = replay_innings(
        innings_number=1,
        balls=balls,
        batting_players=batting,
        bowling_players=bowling,
    )
    assert result.total_runs == 11
    assert result.wickets == 0
    assert result.legal_balls == 6
    assert result.overs == "1.0"
    assert result.run_rate == 11.0
    assert result.total_deliveries == 8
    assert result.last_seq == 8
    assert result.extras.wides == 1
    assert result.extras.no_balls == 1
    assert result.extras.byes == 1
    assert result.extras.leg_byes == 2
    assert result.extras.total == 5
    assert result.fall_of_wickets == []
    assert result.current_over.over_number == 1
    assert [ball.seq for ball in result.current_over.deliveries] == [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
    ]
    assert result.striker_id == STRIKER
    assert result.non_striker_id == NON_STRIKER
    assert result.bowler_id == BOWLER_X
    assert result.needs_new_bowler

    batting_by_id = {line.player_id: line for line in result.batting}
    first = batting_by_id[STRIKER]
    assert first.did_bat
    assert first.runs == 1
    assert first.balls_faced == 3
    assert first.fours == 0
    assert first.sixes == 0
    assert first.is_out is False
    assert first.strike_rate == pytest.approx(100 / 3)
    second = batting_by_id[NON_STRIKER]
    assert second.did_bat
    assert second.runs == 5
    assert second.balls_faced == 4
    assert second.fours == 1
    assert second.strike_rate == pytest.approx(500 / 4)

    assert len(result.bowling) == 1
    figures = result.bowling[0]
    assert figures.player_id == BOWLER_X
    assert figures.legal_balls == 6
    assert figures.overs == "1.0"
    assert figures.runs_conceded == 8
    assert figures.economy == 8.0
    assert figures.wides == 1
    assert figures.no_balls == 1
    assert figures.wickets == 0
    assert figures.maidens == 0


def test_replay_wickets_fall_of_wickets_and_bowling_credit() -> None:
    batting = make_players(BATTERS, "Bat")
    bowling = make_players(
        BOWLERS, "Bowl", bowling_orders={index: index for index in range(1, 7)}
    )
    balls = [
        make_ball(
            seq=1,
            over_number=1,
            delivery_in_over=1,
            legal_ball_in_over=1,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            wicket_type="caught",
            dismissed_batter_id=STRIKER,
        ),
        make_ball(
            seq=2,
            over_number=1,
            delivery_in_over=2,
            legal_ball_in_over=2,
            batter_id=THIRD,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            wicket_type="run_out",
            dismissed_batter_id=NON_STRIKER,
        ),
        make_ball(
            seq=3,
            over_number=1,
            delivery_in_over=3,
            legal_ball_in_over=3,
            batter_id=THIRD,
            non_striker_id=FOURTH,
            bowler_id=BOWLER_X,
            batter_runs=4,
        ),
        make_ball(
            seq=4,
            over_number=1,
            delivery_in_over=4,
            legal_ball_in_over=4,
            batter_id=THIRD,
            non_striker_id=FOURTH,
            bowler_id=BOWLER_X,
            batter_runs=1,
            wicket_type="run_out",
            dismissed_batter_id=THIRD,
        ),
        make_ball(
            seq=5,
            over_number=1,
            delivery_in_over=5,
            legal_ball_in_over=5,
            batter_id=FOURTH,
            non_striker_id=FIFTH,
            bowler_id=BOWLER_X,
        ),
        make_ball(
            seq=6,
            over_number=1,
            delivery_in_over=6,
            legal_ball_in_over=6,
            batter_id=FOURTH,
            non_striker_id=FIFTH,
            bowler_id=BOWLER_X,
            wicket_type="bowled",
            dismissed_batter_id=FOURTH,
        ),
        make_ball(
            seq=7,
            over_number=2,
            delivery_in_over=1,
            legal_ball_in_over=1,
            batter_id=FIFTH,
            non_striker_id=SIXTH,
            bowler_id=BOWLER_Y,
        ),
    ]
    result = replay_innings(
        innings_number=1,
        balls=balls,
        batting_players=batting,
        bowling_players=bowling,
    )
    assert result.total_runs == 5
    assert result.wickets == 4
    assert result.legal_balls == 7
    assert result.overs == "1.1"
    assert result.run_rate == pytest.approx(5 * 6 / 7)
    assert result.current_over.over_number == 2
    assert [ball.seq for ball in result.current_over.deliveries] == [7]
    assert result.striker_id == FIFTH
    assert result.non_striker_id == SIXTH
    assert result.bowler_id == BOWLER_Y
    assert not result.needs_new_bowler

    batting_by_id = {line.player_id: line for line in result.batting}
    assert batting_by_id[STRIKER].is_out
    assert batting_by_id[STRIKER].dismissal == "caught"
    assert batting_by_id[STRIKER].dismissal_bowler_id == BOWLER_X
    assert batting_by_id[STRIKER].balls_faced == 1
    assert batting_by_id[NON_STRIKER].is_out
    assert batting_by_id[NON_STRIKER].dismissal == "run_out"
    assert batting_by_id[NON_STRIKER].dismissal_bowler_id is None
    assert batting_by_id[NON_STRIKER].balls_faced == 0
    assert batting_by_id[THIRD].runs == 5
    assert batting_by_id[THIRD].balls_faced == 3
    assert batting_by_id[THIRD].fours == 1
    assert batting_by_id[THIRD].is_out
    assert batting_by_id[THIRD].dismissal == "run_out"
    assert batting_by_id[THIRD].dismissal_bowler_id is None
    assert batting_by_id[FOURTH].balls_faced == 2
    assert batting_by_id[FOURTH].is_out
    assert batting_by_id[FOURTH].dismissal == "bowled"
    assert batting_by_id[FOURTH].dismissal_bowler_id == BOWLER_X
    assert batting_by_id[FIFTH].balls_faced == 1
    assert not batting_by_id[FIFTH].is_out
    assert batting_by_id[SIXTH].did_bat
    assert not batting_by_id[SIXTH].is_out
    assert not batting_by_id[BATTERS[6]].did_bat

    assert len(result.fall_of_wickets) == 4
    dismissal_checks = [
        (1, 0, "0.1", 1, STRIKER, "caught"),
        (2, 0, "0.2", 2, NON_STRIKER, "run_out"),
        (3, 5, "0.4", 4, THIRD, "run_out"),
        (4, 5, "1.0", 6, FOURTH, "bowled"),
    ]
    for fow, (number, runs, over, seq, batter, dismissal) in zip(
        result.fall_of_wickets, dismissal_checks, strict=True
    ):
        assert fow.wicket_number == number
        assert fow.score == runs
        assert fow.over == over
        assert fow.ball_seq == seq
        assert fow.batter_id == batter
        assert fow.dismissal == dismissal
        assert fow.bowler_id == BOWLER_X

    bowling_by_id = {line.player_id: line for line in result.bowling}
    bowler_x = bowling_by_id[BOWLER_X]
    assert bowler_x.legal_balls == 6
    assert bowler_x.overs == "1.0"
    assert bowler_x.runs_conceded == 5
    assert bowler_x.economy == 5.0
    assert bowler_x.wickets == 2
    assert bowler_x.maidens == 0
    bowler_y = bowling_by_id[BOWLER_Y]
    assert bowler_y.legal_balls == 1
    assert bowler_y.overs == "0.1"
    assert bowler_y.runs_conceded == 0
    assert bowler_y.economy == 0.0
    assert bowler_y.wickets == 0
    assert bowler_y.maidens == 0


def test_replay_maiden_counts_byes_as_maiden_but_not_wides() -> None:
    batting = make_players(BATTERS, "Bat")
    bowling = make_players(
        BOWLERS, "Bowl", bowling_orders={index: index for index in range(1, 7)}
    )
    maiden_balls = [
        make_ball(
            seq=index,
            over_number=1,
            delivery_in_over=index,
            legal_ball_in_over=index,
            batter_id=NON_STRIKER if index >= 4 else STRIKER,
            non_striker_id=STRIKER if index >= 4 else NON_STRIKER,
            bowler_id=BOWLER_X,
            **(dict(extra_type="bye", extra_runs=1) if index == 3 else {}),
        )
        for index in range(1, 7)
    ]
    maiden = replay_innings(
        innings_number=1,
        balls=maiden_balls,
        batting_players=batting,
        bowling_players=bowling,
    )
    assert maiden.total_runs == 1
    assert maiden.extras.byes == 1
    figures = maiden.bowling[0]
    assert figures.runs_conceded == 0
    assert figures.maidens == 1
    assert figures.economy == 0.0
    assert maiden.needs_new_bowler

    not_maiden_balls = [
        make_ball(
            seq=1,
            over_number=1,
            delivery_in_over=1,
            legal_ball_in_over=None,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
            extra_type="wide",
            extra_runs=1,
        )
    ] + [
        make_ball(
            seq=index + 1,
            over_number=1,
            delivery_in_over=index + 1,
            legal_ball_in_over=index,
            batter_id=STRIKER,
            non_striker_id=NON_STRIKER,
            bowler_id=BOWLER_X,
        )
        for index in range(1, 7)
    ]
    not_maiden = replay_innings(
        innings_number=1,
        balls=not_maiden_balls,
        batting_players=batting,
        bowling_players=bowling,
    )
    figures = not_maiden.bowling[0]
    assert figures.legal_balls == 6
    assert figures.runs_conceded == 1
    assert figures.wides == 1
    assert figures.maidens == 0
    assert not_maiden.extras.wides == 1


def test_replay_rejects_unknown_players() -> None:
    batting = make_players(BATTERS[:2], "Bat")
    bowling = make_players([BOWLER_X], "Bowl", bowling_orders={1: 1})
    unknown = uuid.uuid4()
    with pytest.raises(ScoringError):
        replay_innings(
            innings_number=1,
            balls=[
                make_ball(
                    seq=1,
                    over_number=1,
                    delivery_in_over=1,
                    legal_ball_in_over=1,
                    batter_id=unknown,
                    non_striker_id=NON_STRIKER,
                    bowler_id=BOWLER_X,
                )
            ],
            batting_players=batting,
            bowling_players=bowling,
        )
    with pytest.raises(ScoringError):
        replay_innings(
            innings_number=1,
            balls=[
                make_ball(
                    seq=1,
                    over_number=1,
                    delivery_in_over=1,
                    legal_ball_in_over=1,
                    batter_id=STRIKER,
                    non_striker_id=NON_STRIKER,
                    bowler_id=unknown,
                )
            ],
            batting_players=batting,
            bowling_players=bowling,
        )
