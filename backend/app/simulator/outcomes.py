"""State-aware delivery outcome generator for the autonomous demo match.

This module only chooses cricket outcomes (runs, extras, wickets, next bowler).
It never writes rows; the scoring service validates and persists each choice.
"""

from __future__ import annotations

import random
import uuid
from typing import cast

from app.services.cricket_engine import (
    DeliverySpec,
    DismissedEnd,
    ScoringError,
    WicketType,
)
from app.services.scoring_service import MAX_BALLS_PER_BOWLER, DeliveryContext

_OUTCOMES: tuple[str, ...] = (
    "dot",
    "one",
    "two",
    "three",
    "four",
    "six",
    "wide",
    "no_ball",
    "bye",
    "leg_bye",
    "wicket",
)

_BASE_WEIGHTS: dict[str, float] = {
    "dot": 0.29,
    "one": 0.28,
    "two": 0.09,
    "three": 0.015,
    "four": 0.12,
    "six": 0.055,
    "wide": 0.035,
    "no_ball": 0.015,
    "bye": 0.015,
    "leg_bye": 0.025,
    "wicket": 0.06,
}

_WICKET_WEIGHTS: list[tuple[WicketType, float]] = [
    ("bowled", 0.22),
    ("caught", 0.42),
    ("lbw", 0.13),
    ("run_out", 0.08),
    ("stumped", 0.08),
    ("hit_wicket", 0.07),
]

_RUN_VALUES: dict[str, int] = {
    "dot": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "six": 6,
}


class DemoOutcomeGenerator:
    """Produces realistic T20 deliveries from the locked match state."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()

    def choose(self, context: DeliveryContext) -> DeliverySpec:
        bowler_id = self._choose_bowler_id(context)
        outcome = self._choose_outcome(context)

        if outcome in _RUN_VALUES:
            return DeliverySpec(
                batter_runs=_RUN_VALUES[outcome],
                bowler_id=bowler_id,
            )
        if outcome == "wide":
            extra_runs = 1 if self.rng.random() < 0.92 else 5
            return DeliverySpec(
                extra_type="wide",
                extra_runs=extra_runs,
                bowler_id=bowler_id,
            )
        if outcome == "no_ball":
            # No-ball penalty plus runs that may be scored off the bat.
            batter_runs = self.rng.choices([0, 1, 4, 6], weights=[55, 30, 10, 5], k=1)[
                0
            ]
            return DeliverySpec(
                batter_runs=batter_runs,
                extra_type="no_ball",
                extra_runs=1,
                bowler_id=bowler_id,
            )
        if outcome == "bye":
            extra_runs = self.rng.choices([1, 2, 4], weights=[85, 12, 3], k=1)[0]
            return DeliverySpec(
                extra_type="bye",
                extra_runs=extra_runs,
                bowler_id=bowler_id,
            )
        if outcome == "leg_bye":
            extra_runs = self.rng.choices([1, 2, 4], weights=[85, 12, 3], k=1)[0]
            return DeliverySpec(
                extra_type="leg_bye",
                extra_runs=extra_runs,
                bowler_id=bowler_id,
            )

        wicket_type = self.rng.choices(
            [item[0] for item in _WICKET_WEIGHTS],
            weights=[item[1] for item in _WICKET_WEIGHTS],
            k=1,
        )[0]
        dismissed_end: DismissedEnd = (
            cast(DismissedEnd, self.rng.choice(["striker", "non_striker"]))
            if wicket_type == "run_out"
            else "striker"
        )
        return DeliverySpec(
            wicket_type=wicket_type,
            dismissed_end=dismissed_end,
            bowler_id=bowler_id,
        )

    def _choose_outcome(self, context: DeliveryContext) -> str:
        weights = dict(_BASE_WEIGHTS)
        if context.runs_needed is not None and context.balls_remaining > 0:
            required_rate = context.runs_needed * 6 / context.balls_remaining
            if required_rate > 10:
                weights["six"] *= 1.4
                weights["four"] *= 1.25
                weights["wicket"] *= 1.15
                weights["dot"] *= 0.85
            elif required_rate < 6:
                weights["dot"] *= 1.1
                weights["one"] *= 1.1
                weights["wicket"] *= 0.9
        if context.legal_balls < 36:
            # Powerplay: fielding restrictions reward boundaries.
            weights["four"] *= 1.15
            weights["six"] *= 1.1
            weights["dot"] *= 0.95
        if context.wickets >= 8:
            # Tailenders swing harder and are more likely to be dismissed.
            weights["six"] *= 0.85
            weights["wicket"] *= 1.1
        return self.rng.choices(
            list(weights.keys()), weights=list(weights.values()), k=1
        )[0]

    def _choose_bowler_id(self, context: DeliveryContext) -> uuid.UUID | None:
        if not context.needs_new_bowler:
            return None
        eligible = [
            player
            for player in context.bowling_players
            if player.bowling_order is not None
            and player.id != context.previous_over_bowler_id
            and player.legal_balls_bowled < MAX_BALLS_PER_BOWLER
        ]
        if not eligible:
            raise ScoringError("No eligible bowler available for the next over")
        weights = []
        for player in eligible:
            order = player.bowling_order or 6
            upfront = max(1.0, 7.0 - order)
            balls_left = max(MAX_BALLS_PER_BOWLER - player.legal_balls_bowled, 1)
            weights.append(upfront * balls_left)
        chosen = self.rng.choices(eligible, weights=weights, k=1)[0]
        return chosen.id
