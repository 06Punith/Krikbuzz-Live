import type {
  ChatMessageItem,
  CommentaryItem,
  InningsSummaryItem,
} from "./api";

export interface BallEventScore {
  total_runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
}

/**
 * Post-delivery projection written by newer backends. Older persisted outbox
 * rows omit this object, so the UI treats it as optional and reconciles with
 * the scorecard instead of deriving cricket rules in the browser.
 */
export interface BallInningsState {
  striker_id: string | null;
  non_striker_id: string | null;
  bowler_id: string | null;
  run_rate: number;
}

export interface BallEvent {
  type: "ball";
  match_id: string;
  cycle_id: string;
  cycle_number: number;
  ball_id: string;
  seq: number;
  innings_id: string;
  innings_number: number;
  over_number: number;
  delivery_in_over: number;
  legal_ball_in_over: number | null;
  batter_id: string;
  non_striker_id: string;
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
  score: BallEventScore;
  innings_state?: BallInningsState;
}

export const LIFECYCLE_EVENT_TYPES = [
  "match_started",
  "cycle_started",
  "innings_started",
  "innings_completed",
  "cycle_completed",
] as const;

export type LifecycleEventType = (typeof LIFECYCLE_EVENT_TYPES)[number];

export interface LifecycleEvent {
  type: LifecycleEventType;
  match_id: string;
  cycle_id?: string;
  cycle_number?: number;
  innings_id?: string;
  innings_number?: number;
  result_summary?: string | null;
}

export interface StreamReadyEvent {
  type: "stream_ready";
  match_id: string;
  since: number;
  last_seq: number;
}

/** Live chat event; the embedded message matches POST /chat response shape. */
export interface ChatEvent {
  type: "chat";
  message: ChatMessageItem;
}

/** Signals that persisted prediction scores changed and the board must refresh. */
export interface LeaderboardEvent {
  type: "leaderboard";
  match_id: string;
}

/** Live commentary row persisted by the worker for one delivery. */
export interface CommentaryEvent extends CommentaryItem {
  type: "commentary";
}

/** Live innings summary row persisted when an innings completes. */
export interface InningsSummaryEvent extends InningsSummaryItem {
  type: "innings_summary";
}

export type MatchRealtimeEvent =
  | BallEvent
  | LifecycleEvent
  | StreamReadyEvent
  | ChatEvent
  | LeaderboardEvent
  | CommentaryEvent
  | InningsSummaryEvent;

export type ConnectionStatus =
  | "idle"
  | "connecting"
  | "syncing"
  | "live"
  | "reconnecting"
  | "unavailable";

export type DeliverySource = "initial" | "live" | "replay";

/** Normalized delivery rendered by the feed and recent-deliveries strip. */
export interface DeliveryView {
  seq: number;
  matchId: string;
  inningsId: string;
  inningsNumber: number;
  overNumber: number;
  deliveryInOver: number;
  legalBallInOver: number | null;
  batterId: string;
  batterName: string;
  nonStrikerId: string | null;
  nonStrikerName: string | null;
  bowlerId: string;
  bowlerName: string;
  batterRuns: number;
  extraRuns: number;
  totalRuns: number;
  extraType: string | null;
  deliveryType: string;
  isLegal: boolean;
  isWicket: boolean;
  wicketType: string | null;
  dismissedBatterId: string | null;
  dismissedBatterName: string | null;
  source: DeliverySource;
}

/** Current innings state assembled from authoritative API/event fields. */
export interface LiveInnings {
  inningsId: string;
  inningsNumber: number;
  battingTeam: string;
  battingTeamShortName: string;
  bowlingTeam: string;
  bowlingTeamShortName: string;
  status: string;
  completed: boolean;
  totalRuns: number;
  wickets: number;
  legalBalls: number;
  overs: string;
  runRate: number;
  target: number | null;
  strikerId: string | null;
  strikerName: string | null;
  nonStrikerId: string | null;
  nonStrikerName: string | null;
  bowlerId: string | null;
  bowlerName: string | null;
  resultSummary: string | null;
}
