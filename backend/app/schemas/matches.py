"""Pydantic response/request contracts for matches, balls and scorecards."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class MatchTeamSummary(BaseModel):
    name: str
    short_name: str
    runs: int | None = None
    wickets: int | None = None
    overs: str | None = None


class MatchListItem(BaseModel):
    id: str
    name: str
    status: str
    format: str = "T20"
    is_simulated: bool = True
    teams: list[MatchTeamSummary] = Field(default_factory=list)
    current_innings: int | None = None
    run_rate: float | None = None
    last_event_at: datetime | None = None


class InningsBrief(BaseModel):
    innings_id: uuid.UUID
    innings_number: int
    batting_team: str
    batting_team_short_name: str
    bowling_team: str
    bowling_team_short_name: str
    status: str
    total_runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    target: int | None
    result_summary: str | None


class MatchDetail(MatchListItem):
    last_seq: int | None = None
    cycle_id: uuid.UUID | None
    cycle_number: int | None
    cycle_status: str | None
    cycle_result_summary: str | None
    innings: list[InningsBrief] = Field(default_factory=list)


class BallItem(BaseModel):
    id: uuid.UUID
    seq: int
    match_id: str
    cycle_id: uuid.UUID
    innings_id: uuid.UUID
    innings_number: int
    over_number: int
    delivery_in_over: int
    legal_ball_in_over: int | None
    batter_id: uuid.UUID
    batter_name: str
    non_striker_id: uuid.UUID
    non_striker_name: str
    bowler_id: uuid.UUID
    bowler_name: str
    batter_runs: int
    extra_runs: int
    total_runs: int
    extra_type: str | None
    delivery_type: str
    is_legal: bool
    is_wicket: bool
    wicket_type: str | None
    dismissed_batter_id: uuid.UUID | None
    dismissed_batter_name: str | None
    created_at: datetime


class BallListResponse(BaseModel):
    balls: list[BallItem]


class BattingLine(BaseModel):
    player_id: uuid.UUID
    name: str
    batting_order: int
    did_bat: bool
    runs: int
    balls_faced: int
    fours: int
    sixes: int
    strike_rate: float | None
    is_out: bool
    dismissal: str | None
    dismissal_bowler_id: uuid.UUID | None
    dismissal_bowler_name: str | None


class BowlingLine(BaseModel):
    player_id: uuid.UUID
    name: str
    overs: str
    legal_balls: int
    maidens: int
    runs_conceded: int
    wickets: int
    wides: int
    no_balls: int
    economy: float | None


class ExtrasBreakdownResponse(BaseModel):
    wides: int
    no_balls: int
    byes: int
    leg_byes: int
    total: int


class FallOfWicketItem(BaseModel):
    wicket_number: int
    score: int
    over: str
    ball_seq: int
    batter_id: uuid.UUID
    batter_name: str
    dismissal: str
    bowler_id: uuid.UUID
    bowler_name: str


class CurrentOverDelivery(BaseModel):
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


class CurrentOverResponse(BaseModel):
    over_number: int | None
    deliveries: list[CurrentOverDelivery]


class InningsScorecard(BaseModel):
    innings_id: uuid.UUID
    innings_number: int
    batting_team: str
    batting_team_short_name: str
    bowling_team: str
    bowling_team_short_name: str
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
    batting: list[BattingLine]
    bowling: list[BowlingLine]
    extras: ExtrasBreakdownResponse
    fall_of_wickets: list[FallOfWicketItem]
    current_over: CurrentOverResponse
    current_striker_id: uuid.UUID | None
    current_striker_name: str | None
    non_striker_id: uuid.UUID | None
    non_striker_name: str | None
    current_bowler_id: uuid.UUID | None
    current_bowler_name: str | None
    needs_new_bowler: bool
    result_summary: str | None


class MatchScorecard(BaseModel):
    match_id: str
    match_name: str
    status: str
    format: str
    cycle_id: uuid.UUID
    cycle_number: int
    cycle_status: str
    cycle_result_summary: str | None
    innings: list[InningsScorecard]


class InningsStats(BaseModel):
    innings_number: int
    runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    extras: ExtrasBreakdownResponse
    fours: int
    sixes: int
    dot_balls: int
    total_deliveries: int


class MatchStats(BaseModel):
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    cycle_status: str
    cycle_result_summary: str | None
    total_deliveries: int
    total_runs: int
    total_wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    fours: int
    sixes: int
    dot_balls: int
    extras: ExtrasBreakdownResponse
    innings: list[InningsStats]
    last_seq: int | None
    last_event_at: datetime | None
    cycles_completed: int


class SimulateRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=20)


class SimulateResponse(BaseModel):
    match_id: str
    deliveries: int
    last_seq: int | None
    match: MatchDetail
