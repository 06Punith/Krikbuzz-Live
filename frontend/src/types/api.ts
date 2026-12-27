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

export interface InningsStats {
  innings_number: number;
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
  extras: ExtrasBreakdown;
  fours: number;
  sixes: number;
  dot_balls: number;
  total_deliveries: number;
}

export interface MatchStats {
  match_id: string;
  cycle_id: string;
  cycle_number: number;
  cycle_status: string;
  cycle_result_summary: string | null;
  total_deliveries: number;
  total_runs: number;
  total_wickets: number;
  legal_balls: number;
  overs: string;
  run_rate: number;
  fours: number;
  sixes: number;
  dot_balls: number;
  extras: ExtrasBreakdown;
  innings: InningsStats[];
  last_seq: number | null;
  last_event_at: string | null;
  cycles_completed: number;
}

export interface SimulateResponse {
  match_id: string;
  deliveries: number;
  last_seq: number | null;
  match: MatchDetail;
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

export type PredictionBucket = "0-5" | "6-10" | "11+";
export type PredictionStatus = "pending" | "scored";
export type PredictionOpenState = "open" | "submitted" | "unavailable";

export interface PredictionRequest {
  innings: number;
  over: number;
  bucket: PredictionBucket;
}

export interface PredictionItem {
  id: string;
  match_id: string;
  cycle_id: string;
  cycle_number: number;
  innings_id: string;
  innings_number: number;
  over_number: number;
  bucket: PredictionBucket;
  status: PredictionStatus;
  points: number | null;
  is_exact: boolean | null;
  is_correct: boolean | null;
  actual_runs: number | null;
  actual_bucket: string | null;
  created_at: string;
  scored_at: string | null;
}

export interface PredictionStateResponse {
  match_id: string;
  cycle_id: string | null;
  cycle_number: number | null;
  innings_id: string | null;
  innings_number: number | null;
  open_over: number | null;
  open_over_state: PredictionOpenState;
  my_prediction: PredictionItem | null;
  last_settled: PredictionItem | null;
  history: PredictionItem[];
  total_points: number;
}

export interface LeaderboardEntry {
  rank: number;
  user_id: string;
  name: string;
  total_points: number;
  predictions_made: number;
  exact_predictions: number;
  correct_predictions: number;
  accuracy: number;
}

export interface LeaderboardResponse {
  match_id: string;
  entries: LeaderboardEntry[];
  total: number;
  limit: number | null;
  offset: number;
  current_user: LeaderboardEntry | null;
}

export interface ChatMessageInput {
  text: string;
}

export interface ChatMessageItem {
  id: string;
  match_id: string;
  user: {
    name: string;
  };
  text: string;
  created_at: string;
}

export interface ChatHistoryResponse {
  messages: ChatMessageItem[];
  limit: number;
  has_more: boolean;
}

export type AiProvider = "gemini" | "groq" | "fallback";

export interface CommentaryItem {
  id: string;
  match_id: string;
  cycle_id: string;
  cycle_number: number;
  ball_id: string;
  innings_id: string;
  innings_number: number;
  over_number: number;
  delivery_in_over: number;
  seq: number;
  text: string;
  provider: AiProvider;
  model: string | null;
  is_fallback: boolean;
  created_at: string;
}

export interface CommentaryResponse {
  match_id: string;
  commentary: CommentaryItem[];
  limit: number;
  has_more: boolean;
}

export interface InningsSummaryItem {
  id: string;
  match_id: string;
  cycle_id: string;
  cycle_number: number;
  innings_id: string;
  innings_number: number;
  highlights: string[];
  provider: AiProvider;
  model: string | null;
  is_fallback: boolean;
  created_at: string;
}

export interface InningsSummaryResponse {
  match_id: string;
  summaries: InningsSummaryItem[];
  limit: number;
}

export interface AskRequest {
  question: string;
}

export interface AskResponse {
  match_id: string;
  question: string;
  answer: string;
  intent: string | null;
  provider: AiProvider;
  is_fallback: boolean;
  refused: boolean;
}
