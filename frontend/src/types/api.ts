export type UserRole = "fan" | "admin";

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  role: UserRole;
}

export interface AuthResponse {
  token: string;
  token_type: string;
  expires_in: number;
  user: AuthUser;
}

export interface SignupInput {
  email: string;
  password: string;
  name: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface MatchTeamSummary {
  name: string;
  short_name: string;
  runs?: number;
  wickets?: number;
  overs?: string;
}

/**
 * Shape returned by GET /api/matches and GET /api/matches/{id}. Live score
 * fields are optional because a newly created match has no deliveries yet.
 */
export interface MatchSummary {
  id: string;
  name: string;
  status: string;
  format: string;
  is_simulated: boolean;
  teams?: MatchTeamSummary[];
  current_innings?: number;
  run_rate?: number;
  last_event_at?: string | null;
}

export interface InningsBrief {
  innings_id: string;
  innings_number: number;
  batting_team: string;
  batting_team_short_name: string;
  bowling_team: string;
  bowling_team_short_name: string;
  status: string;
  total_runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
  target: number | null;
  result_summary: string | null;
}

export interface MatchDetail extends MatchSummary {
  /** Highest persisted ball seq for the match across all cycles (or null). */
  last_seq?: number | null;
  cycle_id: string | null;
  cycle_number: number | null;
  cycle_status: string | null;
  cycle_result_summary: string | null;
  innings?: InningsBrief[];
}

export interface BallItem {
  id: string;
  seq: number;
  match_id: string;
  cycle_id: string;
  innings_id: string;
  innings_number: number;
  over_number: number;
  delivery_in_over: number;
  legal_ball_in_over: number | null;
  batter_id: string;
  batter_name: string;
  non_striker_id: string;
  non_striker_name: string;
  bowler_id: string;
  bowler_name: string;
  batter_runs: number;
  extra_runs: number;
  total_runs: number;
  extra_type: string | null;
  delivery_type: string;
  is_legal: boolean;
  is_wicket: boolean;
  wicket_type: string | null;
  dismissed_batter_id: string | null;
  dismissed_batter_name: string | null;
  created_at: string;
}

export interface BallListResponse {
  balls: BallItem[];
}

export interface BattingLine {
  player_id: string;
  name: string;
  batting_order: number;
  did_bat: boolean;
  runs: number;
  balls_faced: number;
  fours: number;
  sixes: number;
  strike_rate: number | null;
  is_out: boolean;
  dismissal: string | null;
  dismissal_bowler_id: string | null;
  dismissal_bowler_name: string | null;
}

export interface BowlingLine {
  player_id: string;
  name: string;
  overs: string;
  legal_balls: number;
  maidens: number;
  runs_conceded: number;
  wickets: number;
  wides: number;
  no_balls: number;
  economy: number | null;
}

export interface ExtrasBreakdown {
  wides: number;
  no_balls: number;
  byes: number;
  leg_byes: number;
  total: number;
}

export interface FallOfWicketItem {
  wicket_number: number;
  score: number;
  over: string;
  ball_seq: number;
  batter_id: string;
  batter_name: string;
  dismissal: string;
  bowler_id: string;
  bowler_name: string;
}

export interface CurrentOverDelivery {
  seq: number;
  over_number: number;
  delivery_in_over: number;
  batter_id: string;
  bowler_id: string;
  batter_runs: number;
  extra_runs: number;
  total_runs: number;
  extra_type: string | null;
  delivery_type: string;
  is_legal: boolean;
  is_wicket: boolean;
  wicket_type: string | null;
  dismissed_batter_id: string | null;
}

export interface CurrentOverResponse {
  over_number: number | null;
  deliveries: CurrentOverDelivery[];
}

export interface InningsScorecard {
  innings_id: string;
  innings_number: number;
  batting_team: string;
  batting_team_short_name: string;
  bowling_team: string;
  bowling_team_short_name: string;
  status: string;
  completed: boolean;
  total_runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
  target: number | null;
  total_deliveries: number;
  last_seq: number | null;
  batting: BattingLine[];
  bowling: BowlingLine[];
  extras: ExtrasBreakdown;
  fall_of_wickets: FallOfWicketItem[];
  current_over: CurrentOverResponse;
  current_striker_id: string | null;
  current_striker_name: string | null;
  non_striker_id: string | null;
  non_striker_name: string | null;
  current_bowler_id: string | null;
  current_bowler_name: string | null;
  needs_new_bowler: boolean;
  result_summary: string | null;
}

export interface MatchScorecard {
  match_id: string;
  match_name: string;
  status: string;
  format: string;
  cycle_id: string;
  cycle_number: number;
  cycle_status: string;
  cycle_result_summary: string | null;
  innings: InningsScorecard[];
}

export interface UserRoleCounts {
  total: number;
  fans: number;
  admins: number;
}

export interface AdminOverview {
  users: UserRoleCounts;
  environment: string;
  server_time_utc: string;
}
