"""Pure T20 cricket scoring rules.

This module holds no database or network access so the same rules can be unit
tested and used independently by persistence, the simulator and scorecard
replay. PostgreSQL rows stay the source of truth: projections are verified by
replaying persisted deliveries through :func:`replay_innings`.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.models.match import Player
    from app.models.scoring import Ball

BALLS_PER_OVER = 6
MAX_LEGAL_BALLS = 120
MAX_WICKETS = 10
BATTER_RUN_VALUES = frozenset({0, 1, 2, 3, 4, 6})

ExtraType = Literal["wide", "no_ball", "bye", "leg_bye"]
WicketType = Literal["bowled", "caught", "lbw", "run_out", "stumped", "hit_wicket"]
DismissedEnd = Literal["striker", "non_striker"]
DeliveryType = Literal[
    "dot", "runs", "four", "six", "wide", "no_ball", "bye", "leg_bye", "wicket"
]

EXTRA_TYPES: tuple[ExtraType, ...] = ("wide", "no_ball", "bye", "leg_bye")
WICKET_TYPES: tuple[WicketType, ...] = (
    "bowled",
    "caught",
    "lbw",
    "run_out",
    "stumped",
    "hit_wicket",
)
ILLEGAL_EXTRA_TYPES = frozenset({"wide", "no_ball"})
# Wides and no-balls are charged to the bowler; byes and leg-byes are not.
BOWLER_CHARGED_EXTRAS = frozenset({"wide", "no_ball"})
# Run-outs are not credited to the bowler.
BOWLER_CREDITED_WICKETS = frozenset(
    {"bowled", "caught", "lbw", "stumped", "hit_wicket"}
)


class ScoringError(ValueError):
    """Raised when a delivery or innings state is not valid cricket input."""


class InningsCompleteError(ScoringError):
    """Raised when a delivery targets an already completed innings."""


@dataclass(frozen=True, slots=True)
class DeliverySpec:
    """Intent for one delivery before striker/bowler/over positions are bound."""

    batter_runs: int = 0
    extra_type: ExtraType | None = None
    extra_runs: int = 0
    wicket_type: WicketType | None = None
    dismissed_end: DismissedEnd | None = None
    bowler_id: uuid.UUID | None = None

    def validate(self) -> None:
        if self.batter_runs not in BATTER_RUN_VALUES:
            raise ScoringError(
                f"batter_runs must be one of {sorted(BATTER_RUN_VALUES)}"
            )
        if self.extra_type is not None and self.extra_type not in EXTRA_TYPES:
            raise ScoringError(f"Unknown extra_type: {self.extra_type!r}")
        if self.extra_type is None and self.extra_runs != 0:
            raise ScoringError("extra_runs requires an extra_type")
        if self.extra_type is not None and self.extra_runs < 1:
            raise ScoringError("extra_type requires at least one extra run")
        if self.extra_type == "wide" and self.batter_runs != 0:
            raise ScoringError("A wide cannot also have batter runs")
        if self.extra_type in ("bye", "leg_bye") and self.batter_runs != 0:
            raise ScoringError("Byes and leg-byes cannot also have batter runs")

        if self.wicket_type is not None:
            if self.wicket_type not in WICKET_TYPES:
                raise ScoringError(f"Unknown wicket_type: {self.wicket_type!r}")
            if self.dismissed_end is None:
                raise ScoringError("A wicket requires dismissed_end")
            if self.wicket_type != "run_out" and self.dismissed_end != "striker":
                raise ScoringError(f"{self.wicket_type} can only dismiss the striker")
            if self.wicket_type != "run_out":
                if self.extra_type is not None:
                    raise ScoringError(f"{self.wicket_type} requires a legal delivery")
                if self.batter_runs != 0:
                    raise ScoringError(f"{self.wicket_type} cannot credit batter runs")
        elif self.dismissed_end is not None:
            raise ScoringError("dismissed_end requires a wicket_type")

    @property
    def is_legal(self) -> bool:
        return self.extra_type not in ILLEGAL_EXTRA_TYPES

    @property
    def is_wicket(self) -> bool:
        return self.wicket_type is not None

    @property
    def total_runs(self) -> int:
        return self.batter_runs + self.extra_runs

    @property
    def delivery_type(self) -> DeliveryType:
        if self.wicket_type is not None:
            return "wicket"
        if self.extra_type is not None:
            return self.extra_type
        if self.batter_runs == 4:
            return "four"
        if self.batter_runs == 6:
            return "six"
        if self.batter_runs == 0:
            return "dot"
        return "runs"

    def strike_changes_for_runs(self) -> bool:
        """Whether the batters crossed for an odd number of running runs.

        The wide/no-ball penalty run is not run by the batters, so it is
        excluded before checking parity.
        """
        if self.extra_type == "wide":
            running_runs = self.extra_runs - 1
        elif self.extra_type == "no_ball":
            running_runs = self.batter_runs + (self.extra_runs - 1)
        elif self.extra_type in ("bye", "leg_bye"):
            running_runs = self.extra_runs
        else:
            running_runs = self.batter_runs
        return running_runs % 2 == 1


def format_overs(legal_balls: int) -> str:
    """Cricket over notation uses legal-ball count, never decimal tenths."""
    if legal_balls < 0:
        raise ScoringError("legal_balls cannot be negative")
    return f"{legal_balls // BALLS_PER_OVER}.{legal_balls % BALLS_PER_OVER}"


def calculate_run_rate(runs: int, legal_balls: int) -> float:
    """Runs per six legal balls: ``runs / (legal_balls / 6)``."""
    if legal_balls <= 0:
        return 0.0
    return runs * BALLS_PER_OVER / legal_balls


@dataclass(slots=True)
class InningsProgress:
    """Mutable score projection for the live innings row."""

    innings_number: int
    total_runs: int = 0
    wickets: int = 0
    legal_balls: int = 0
    extras_wides: int = 0
    extras_no_balls: int = 0
    extras_byes: int = 0
    extras_leg_byes: int = 0
    target: int | None = None
    striker_id: uuid.UUID | None = None
    non_striker_id: uuid.UUID | None = None
    bowler_id: uuid.UUID | None = None
    next_batting_order: int = 3

    @property
    def completed(self) -> bool:
        if self.wickets >= MAX_WICKETS:
            return True
        if self.legal_balls >= MAX_LEGAL_BALLS:
            return True
        return self.target is not None and self.total_runs >= self.target

    @property
    def overs(self) -> str:
        return format_overs(self.legal_balls)

    @property
    def run_rate(self) -> float:
        return calculate_run_rate(self.total_runs, self.legal_balls)

    @property
    def next_over_number(self) -> int:
        return self.legal_balls // BALLS_PER_OVER + 1

    # Whether a new bowler is needed depends on whether the current over has
    # started yet, which only the persistence layer knows from delivery index.

    @property
    def extras_total(self) -> int:
        return (
            self.extras_wides
            + self.extras_no_balls
            + self.extras_byes
            + self.extras_leg_byes
        )


@dataclass(frozen=True, slots=True)
class ScoredDelivery:
    """Ball fields derived by applying a validated delivery to the innings."""

    over_number: int
    delivery_in_over: int
    legal_ball_in_over: int | None
    batter_id: uuid.UUID
    non_striker_id: uuid.UUID
    bowler_id: uuid.UUID
    batter_runs: int
    extra_runs: int
    total_runs: int
    extra_type: ExtraType | None
    delivery_type: DeliveryType
    is_legal: bool
    is_wicket: bool
    wicket_type: WicketType | None
    dismissed_batter_id: uuid.UUID | None
    innings_completed: bool


def apply_delivery(
    progress: InningsProgress,
    spec: DeliverySpec,
    *,
    striker_id: uuid.UUID | None,
    non_striker_id: uuid.UUID | None,
    bowler_id: uuid.UUID | None,
    new_batter_id: uuid.UUID | None,
    over_number: int,
    delivery_in_over: int,
) -> tuple[InningsProgress, ScoredDelivery]:
    """Apply one delivery to a copy of the innings projection.

    The caller (persistence service) is responsible for roster membership and
    row locking. This function owns cricket rules: legality, runs/extras,
    wickets, strike rotation, over completion, new batter placement and
    innings completion conditions.
    """
    spec.validate()
    if progress.completed:
        raise InningsCompleteError("Cannot score a delivery after innings completion")
    if striker_id is None or non_striker_id is None:
        raise ScoringError("Innings has no striker/non-striker pair")
    if striker_id == non_striker_id:
        raise ScoringError("Striker and non-striker must be different players")
    if bowler_id is None:
        raise ScoringError("Delivery requires a bowler")
    if over_number != progress.next_over_number:
        raise ScoringError(
            f"Expected over {progress.next_over_number}, got {over_number}"
        )
    if delivery_in_over < 1:
        raise ScoringError("delivery_in_over must be positive")

    wicket = spec.is_wicket
    dismissed_batter_id: uuid.UUID | None = None
    if wicket:
        dismissed_batter_id = (
            striker_id if spec.dismissed_end == "striker" else non_striker_id
        )
        remaining_wickets = MAX_WICKETS - (progress.wickets + 1)
        if remaining_wickets > 0 and new_batter_id is None:
            raise ScoringError("A wicket before all out requires a new batter")
        if remaining_wickets <= 0 and new_batter_id is not None:
            raise ScoringError("The tenth wicket cannot be followed by a new batter")
        if new_batter_id is not None and new_batter_id in (
            striker_id,
            non_striker_id,
        ):
            raise ScoringError("New batter cannot already be at the crease")
    elif new_batter_id is not None:
        raise ScoringError("new_batter_id is only valid on a wicket")

    legal_ball_in_over = (
        progress.legal_balls % BALLS_PER_OVER + 1 if spec.is_legal else None
    )
    next_progress = InningsProgress(
        innings_number=progress.innings_number,
        total_runs=progress.total_runs + spec.total_runs,
        wickets=progress.wickets + (1 if wicket else 0),
        legal_balls=progress.legal_balls + (1 if spec.is_legal else 0),
        extras_wides=progress.extras_wides
        + (spec.extra_runs if spec.extra_type == "wide" else 0),
        extras_no_balls=progress.extras_no_balls
        + (spec.extra_runs if spec.extra_type == "no_ball" else 0),
        extras_byes=progress.extras_byes
        + (spec.extra_runs if spec.extra_type == "bye" else 0),
        extras_leg_byes=progress.extras_leg_byes
        + (spec.extra_runs if spec.extra_type == "leg_bye" else 0),
        target=progress.target,
        striker_id=striker_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        next_batting_order=progress.next_batting_order,
    )

    over_completed = bool(spec.is_legal and legal_ball_in_over == BALLS_PER_OVER)

    crossed = spec.strike_changes_for_runs()
    next_striker = striker_id
    next_non_striker = non_striker_id
    if wicket:
        # Runs completed before a run-out can cross the batters; apply that
        # swap before placing the incoming batter at the dismissed end.
        if crossed:
            next_striker, next_non_striker = next_non_striker, next_striker
        if new_batter_id is not None:
            # dismissed_end names the batter who was on strike at delivery
            # time. After an odd-numbered completed run that batter is at the
            # other end, so compare after accounting for the crossing.
            dismissed_at_striker_end = (spec.dismissed_end == "striker") != crossed
            if dismissed_at_striker_end:
                next_striker = new_batter_id
            else:
                next_non_striker = new_batter_id
            next_progress.next_batting_order += 1
    elif crossed:
        next_striker, next_non_striker = next_non_striker, next_striker

    # The over-end swap happens after the wicket replacement, so a new batter
    # taking the striker's end on ball six starts the next over at the other end.
    if over_completed:
        next_striker, next_non_striker = next_non_striker, next_striker

    next_progress.striker_id = next_striker
    next_progress.non_striker_id = next_non_striker

    scored = ScoredDelivery(
        over_number=over_number,
        delivery_in_over=delivery_in_over,
        legal_ball_in_over=legal_ball_in_over,
        batter_id=striker_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        batter_runs=spec.batter_runs,
        extra_runs=spec.extra_runs,
        total_runs=spec.total_runs,
        extra_type=spec.extra_type,
        delivery_type=spec.delivery_type,
        is_legal=spec.is_legal,
        is_wicket=wicket,
        wicket_type=spec.wicket_type,
        dismissed_batter_id=dismissed_batter_id,
        innings_completed=next_progress.completed,
    )
    return next_progress, scored


@dataclass(slots=True)
class BattingFigures:
    player_id: uuid.UUID
    name: str
    batting_order: int
    did_bat: bool = False
    runs: int = 0
    balls_faced: int = 0
    fours: int = 0
    sixes: int = 0
    is_out: bool = False
    dismissal: str | None = None
    dismissal_bowler_id: uuid.UUID | None = None

    @property
    def strike_rate(self) -> float | None:
        if self.balls_faced == 0:
            return None
        return self.runs * 100.0 / self.balls_faced


@dataclass(slots=True)
class BowlingFigures:
    player_id: uuid.UUID
    name: str
    bowling_order: int
    legal_balls: int = 0
    maidens: int = 0
    runs_conceded: int = 0
    wickets: int = 0
    wides: int = 0
    no_balls: int = 0

    @property
    def overs(self) -> str:
        return format_overs(self.legal_balls)

    @property
    def economy(self) -> float | None:
        if self.legal_balls == 0:
            return None
        return self.runs_conceded * BALLS_PER_OVER / self.legal_balls


@dataclass(frozen=True, slots=True)
class ExtrasBreakdown:
    wides: int
    no_balls: int
    byes: int
    leg_byes: int

    @property
    def total(self) -> int:
        return self.wides + self.no_balls + self.byes + self.leg_byes


@dataclass(frozen=True, slots=True)
class FallOfWicket:
    wicket_number: int
    score: int
    over: str
    ball_seq: int
    batter_id: uuid.UUID
    batter_name: str
    dismissal: str
    bowler_id: uuid.UUID
    bowler_name: str


@dataclass(frozen=True, slots=True)
class ReplayBall:
    seq: int
    over_number: int
    delivery_in_over: int
    batter_id: uuid.UUID
    bowler_id: uuid.UUID
    batter_runs: int
    extra_runs: int
    total_runs: int
    extra_type: str | None
    delivery_type: str
    is_legal: bool
    is_wicket: bool
    wicket_type: str | None
    dismissed_batter_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class CurrentOver:
    over_number: int | None
    deliveries: list[ReplayBall] = field(default_factory=list)


@dataclass(slots=True)
class ReplayedInnings:
    innings_number: int
    status: str
    completed: bool
    total_runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    target: int | None
    total_deliveries: int
    last_seq: int | None
    batting: list[BattingFigures]
    bowling: list[BowlingFigures]
    extras: ExtrasBreakdown
    fall_of_wickets: list[FallOfWicket]
    current_over: CurrentOver
    striker_id: uuid.UUID | None
    non_striker_id: uuid.UUID | None
    bowler_id: uuid.UUID | None
    needs_new_bowler: bool


def _ball_running_parity(ball: Ball) -> bool:
    if ball.extra_type == "wide":
        return (ball.extra_runs - 1) % 2 == 1
    if ball.extra_type == "no_ball":
        return (ball.batter_runs + (ball.extra_runs - 1)) % 2 == 1
    if ball.extra_type in ("bye", "leg_bye"):
        return ball.extra_runs % 2 == 1
    return ball.batter_runs % 2 == 1


def replay_innings(
    *,
    innings_number: int,
    balls: Sequence[Ball],
    batting_players: Sequence[Player],
    bowling_players: Sequence[Player],
    target: int | None = None,
    status: str | None = None,
) -> ReplayedInnings:
    """Independently recompute a full innings scorecard from persisted balls.

    The only inputs are raw delivery rows and the two rosters, so this can be
    compared against ``innings`` projections to prove persistence correctness.
    """
    ordered_balls = sorted(balls, key=lambda row: row.seq)
    batting_order = sorted(batting_players, key=lambda p: p.batting_order)
    bowling_order = sorted(
        (p for p in bowling_players if p.bowling_order is not None),
        key=lambda p: (p.bowling_order or 0, p.batting_order),
    )
    player_by_id = {p.id: p for p in [*batting_order, *bowling_order]}

    batting = {
        p.id: BattingFigures(
            player_id=p.id,
            name=p.name,
            batting_order=p.batting_order,
        )
        for p in batting_order
    }
    bowling = {
        p.id: BowlingFigures(
            player_id=p.id,
            name=p.name,
            bowling_order=p.bowling_order or 0,
        )
        for p in bowling_order
    }

    total_runs = 0
    wickets = 0
    legal_balls = 0
    wides = 0
    no_balls = 0
    byes = 0
    leg_byes = 0
    fall_of_wickets: list[FallOfWicket] = []
    used_batters: set[uuid.UUID] = set()
    over_bowler_runs: dict[tuple[uuid.UUID, int], int] = {}
    over_legal: dict[tuple[uuid.UUID, int], int] = {}

    # State after the final processed delivery. Starts with the opening pair.
    striker_id: uuid.UUID | None = (
        batting_order[0].id if len(batting_order) > 0 else None
    )
    non_striker_id: uuid.UUID | None = (
        batting_order[1].id if len(batting_order) > 1 else None
    )
    if striker_id is not None:
        used_batters.add(striker_id)
    if non_striker_id is not None:
        used_batters.add(non_striker_id)
    bowler_id: uuid.UUID | None = None
    needs_new_bowler = True
    completed = False

    for ball in ordered_balls:
        batting_id = ball.batter_id
        batting_figures = batting.get(batting_id)
        if batting_figures is None:
            raise ScoringError(f"Ball {ball.seq} has an unknown batter")
        striker_id = ball.batter_id
        non_striker_id = ball.non_striker_id
        if striker_id == non_striker_id:
            raise ScoringError(f"Ball {ball.seq} has the same batter at both ends")
        non_striker_figures = batting.get(non_striker_id)
        if non_striker_figures is None:
            raise ScoringError(f"Ball {ball.seq} has an unknown non-striker")
        used_batters.add(striker_id)
        used_batters.add(non_striker_id)

        total_runs += ball.total_runs
        if ball.is_legal:
            legal_balls += 1
        if ball.extra_type == "wide":
            wides += ball.extra_runs
        elif ball.extra_type == "no_ball":
            no_balls += ball.extra_runs
        elif ball.extra_type == "bye":
            byes += ball.extra_runs
        elif ball.extra_type == "leg_bye":
            leg_byes += ball.extra_runs

        if ball.extra_type != "wide":
            batting_figures.balls_faced += 1
        batting_figures.runs += ball.batter_runs
        if ball.batter_runs == 4:
            batting_figures.fours += 1
        elif ball.batter_runs == 6:
            batting_figures.sixes += 1
        batting_figures.did_bat = True
        non_striker_figures.did_bat = True

        bowler_figures = bowling.get(ball.bowler_id)
        if bowler_figures is None:
            raise ScoringError(f"Ball {ball.seq} has an unknown bowler")
        if ball.is_legal:
            bowler_figures.legal_balls += 1
            key = (ball.bowler_id, ball.over_number)
            over_legal[key] = over_legal.get(key, 0) + 1
        bowler_runs = ball.batter_runs + (
            ball.extra_runs if ball.extra_type in BOWLER_CHARGED_EXTRAS else 0
        )
        bowler_figures.runs_conceded += bowler_runs
        if ball.extra_type == "wide":
            bowler_figures.wides += 1
        elif ball.extra_type == "no_ball":
            bowler_figures.no_balls += 1
        over_key = (ball.bowler_id, ball.over_number)
        over_bowler_runs[over_key] = over_bowler_runs.get(over_key, 0) + bowler_runs

        if ball.is_wicket:
            wickets += 1
            dismissed_id = ball.dismissed_batter_id
            if dismissed_id is None:
                raise ScoringError(f"Wicket ball {ball.seq} lacks dismissed batter")
            used_batters.add(dismissed_id)
            dismissed_figures = batting.get(dismissed_id)
            if dismissed_figures is not None:
                dismissed_figures.is_out = True
                dismissed_figures.dismissal = ball.wicket_type
                if ball.wicket_type in BOWLER_CREDITED_WICKETS:
                    dismissed_figures.dismissal_bowler_id = ball.bowler_id
            if ball.wicket_type in BOWLER_CREDITED_WICKETS:
                bowler_figures.wickets += 1
            fall_of_wickets.append(
                FallOfWicket(
                    wicket_number=wickets,
                    score=total_runs,
                    over=format_overs(legal_balls),
                    ball_seq=ball.seq,
                    batter_id=dismissed_id,
                    batter_name=player_by_id[dismissed_id].name
                    if dismissed_id in player_by_id
                    else "",
                    dismissal=ball.wicket_type or "",
                    bowler_id=ball.bowler_id,
                    bowler_name=bowler_figures.name,
                )
            )

        completed = (
            wickets >= MAX_WICKETS
            or legal_balls >= MAX_LEGAL_BALLS
            or (target is not None and total_runs >= target)
        )

        crossed = _ball_running_parity(ball)
        if ball.is_wicket:
            if crossed:
                striker_id, non_striker_id = non_striker_id, striker_id
            if wickets < MAX_WICKETS:
                incoming = next(
                    (p for p in batting_order if p.id not in used_batters), None
                )
                if incoming is None:
                    raise ScoringError("Wicket requires another batter in the order")
                used_batters.add(incoming.id)
                batting[incoming.id].did_bat = True
                dismissed_was_striker = ball.dismissed_batter_id == ball.batter_id
                dismissed_at_striker_end = dismissed_was_striker != crossed
                if dismissed_at_striker_end:
                    striker_id = incoming.id
                else:
                    non_striker_id = incoming.id
        elif crossed:
            striker_id, non_striker_id = non_striker_id, striker_id

        over_completed = bool(ball.is_legal and ball.legal_ball_in_over == 6)
        if over_completed:
            striker_id, non_striker_id = non_striker_id, striker_id
        bowler_id = ball.bowler_id
        needs_new_bowler = over_completed and not completed

    for key, legal_count in over_legal.items():
        if legal_count == BALLS_PER_OVER and over_bowler_runs.get(key, 0) == 0:
            bowler_figures = bowling.get(key[0])
            if bowler_figures is not None:
                bowler_figures.maidens += 1

    last_over_number = ordered_balls[-1].over_number if ordered_balls else None
    current_over_balls = [
        ReplayBall(
            seq=b.seq,
            over_number=b.over_number,
            delivery_in_over=b.delivery_in_over,
            batter_id=b.batter_id,
            bowler_id=b.bowler_id,
            batter_runs=b.batter_runs,
            extra_runs=b.extra_runs,
            total_runs=b.total_runs,
            extra_type=b.extra_type,
            delivery_type=b.delivery_type,
            is_legal=b.is_legal,
            is_wicket=b.is_wicket,
            wicket_type=b.wicket_type,
            dismissed_batter_id=b.dismissed_batter_id,
        )
        for b in ordered_balls
        if b.over_number == last_over_number
    ]

    return ReplayedInnings(
        innings_number=innings_number,
        status=status or ("completed" if completed else "in_progress"),
        completed=completed,
        total_runs=total_runs,
        wickets=wickets,
        legal_balls=legal_balls,
        overs=format_overs(legal_balls),
        run_rate=calculate_run_rate(total_runs, legal_balls),
        target=target,
        total_deliveries=len(ordered_balls),
        last_seq=ordered_balls[-1].seq if ordered_balls else None,
        batting=[batting[p.id] for p in batting_order],
        bowling=[
            bowling[p.id]
            for p in bowling_order
            if bowling[p.id].legal_balls > 0
            or bowling[p.id].wides > 0
            or bowling[p.id].no_balls > 0
        ],
        extras=ExtrasBreakdown(
            wides=wides, no_balls=no_balls, byes=byes, leg_byes=leg_byes
        ),
        fall_of_wickets=fall_of_wickets,
        current_over=CurrentOver(
            over_number=last_over_number, deliveries=current_over_balls
        ),
        striker_id=striker_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        needs_new_bowler=needs_new_bowler,
    )
