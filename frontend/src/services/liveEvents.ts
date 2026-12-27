import type { AiProvider } from "../types/api";
import type {
  BallEvent,
  BallEventScore,
  BallInningsState,
  ChatEvent,
  CommentaryEvent,
  InningsSummaryEvent,
  LeaderboardEvent,
  LifecycleEvent,
  LifecycleEventType,
  MatchRealtimeEvent,
  StreamReadyEvent,
} from "../types/realtime";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonNegativeInt(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value >= 0
  );
}

function isPositiveInt(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value > 0
  );
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isLifecycleType(value: string): value is LifecycleEventType {
  return (
    value === "match_started" ||
    value === "cycle_started" ||
    value === "innings_started" ||
    value === "innings_completed" ||
    value === "cycle_completed"
  );
}

function parseScore(value: unknown): BallEventScore | null {
  if (!isRecord(value)) return null;
  if (
    !isNonNegativeInt(value.total_runs) ||
    !isNonNegativeInt(value.wickets) ||
    !isNonNegativeInt(value.legal_balls) ||
    !isNonEmptyString(value.overs)
  ) {
    return null;
  }
  return {
    total_runs: value.total_runs,
    wickets: value.wickets,
    legal_balls: value.legal_balls,
    overs: value.overs,
  };
}

function parseInningsState(value: unknown): BallInningsState | undefined | null {
  if (value === undefined) return undefined;
  if (!isRecord(value)) return null;
  if (
    !isNullableString(value.striker_id) ||
    !isNullableString(value.non_striker_id) ||
    !isNullableString(value.bowler_id) ||
    typeof value.run_rate !== "number" ||
    !Number.isFinite(value.run_rate) ||
    value.run_rate < 0
  ) {
    return null;
  }
  return {
    striker_id: value.striker_id,
    non_striker_id: value.non_striker_id,
    bowler_id: value.bowler_id,
    run_rate: value.run_rate,
  };
}

function parseBallEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): BallEvent | null {
  const matchId = value.match_id;
  if (!isNonEmptyString(matchId)) return null;
  if (expectedMatchId !== undefined && matchId !== expectedMatchId) return null;
  if (
    !isNonEmptyString(value.cycle_id) ||
    !isPositiveInt(value.cycle_number) ||
    !isNonEmptyString(value.ball_id) ||
    !isPositiveInt(value.seq) ||
    !isNonEmptyString(value.innings_id) ||
    !isPositiveInt(value.innings_number) ||
    !isPositiveInt(value.over_number) ||
    !isPositiveInt(value.delivery_in_over) ||
    !(value.legal_ball_in_over === null || isPositiveInt(value.legal_ball_in_over)) ||
    !isNonEmptyString(value.batter_id) ||
    !isNonEmptyString(value.non_striker_id) ||
    !isNonEmptyString(value.bowler_id) ||
    !isNonNegativeInt(value.batter_runs) ||
    !isNonNegativeInt(value.extra_runs) ||
    !isNonNegativeInt(value.total_runs) ||
    !isNullableString(value.extra_type) ||
    !isNonEmptyString(value.delivery_type) ||
    typeof value.is_legal !== "boolean" ||
    typeof value.is_wicket !== "boolean" ||
    !isNullableString(value.wicket_type) ||
    !isNullableString(value.dismissed_batter_id)
  ) {
    return null;
  }
  const score = parseScore(value.score);
  if (score === null) return null;
  const inningsState = parseInningsState(value.innings_state);
  if (inningsState === null) return null;

  return {
    type: "ball",
    match_id: matchId,
    cycle_id: value.cycle_id,
    cycle_number: value.cycle_number,
    ball_id: value.ball_id,
    seq: value.seq,
    innings_id: value.innings_id,
    innings_number: value.innings_number,
    over_number: value.over_number,
    delivery_in_over: value.delivery_in_over,
    legal_ball_in_over: value.legal_ball_in_over,
    batter_id: value.batter_id,
    non_striker_id: value.non_striker_id,
    bowler_id: value.bowler_id,
    batter_runs: value.batter_runs,
    extra_runs: value.extra_runs,
    total_runs: value.total_runs,
    extra_type: value.extra_type,
    delivery_type: value.delivery_type,
    is_legal: value.is_legal,
    is_wicket: value.is_wicket,
    wicket_type: value.wicket_type,
    dismissed_batter_id: value.dismissed_batter_id,
    score,
    ...(inningsState !== undefined ? { innings_state: inningsState } : {}),
  };
}

function parseStreamReady(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): StreamReadyEvent | null {
  if (
    !isNonEmptyString(value.match_id) ||
    (expectedMatchId !== undefined && value.match_id !== expectedMatchId) ||
    !isNonNegativeInt(value.since) ||
    !isNonNegativeInt(value.last_seq)
  ) {
    return null;
  }
  return {
    type: "stream_ready",
    match_id: value.match_id,
    since: value.since,
    last_seq: value.last_seq,
  };
}

function parseLifecycleEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): LifecycleEvent | null {
  const rawType = value.type;
  if (typeof rawType !== "string" || !isLifecycleType(rawType)) return null;
  const matchId = value.match_id;
  if (!isNonEmptyString(matchId)) return null;
  if (expectedMatchId !== undefined && matchId !== expectedMatchId) return null;

  const event: LifecycleEvent = { type: rawType, match_id: matchId };
  if (typeof value.cycle_id === "string") event.cycle_id = value.cycle_id;
  if (isPositiveInt(value.cycle_number)) event.cycle_number = value.cycle_number;
  if (typeof value.innings_id === "string") event.innings_id = value.innings_id;
  if (isPositiveInt(value.innings_number)) {
    event.innings_number = value.innings_number;
  }
  if (isNullableString(value.result_summary)) {
    event.result_summary = value.result_summary;
  }
  return event;
}

function parseChatEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): ChatEvent | null {
  const message = value.message;
  if (!isRecord(message)) return null;
  if (
    !isNonEmptyString(message.id) ||
    !isNonEmptyString(message.match_id) ||
    (expectedMatchId !== undefined && message.match_id !== expectedMatchId) ||
    !isNonEmptyString(message.text) ||
    !isNonEmptyString(message.created_at) ||
    Number.isNaN(Date.parse(message.created_at))
  ) {
    return null;
  }
  const user = message.user;
  if (!isRecord(user) || !isNonEmptyString(user.name)) return null;
  return {
    type: "chat",
    message: {
      id: message.id,
      match_id: message.match_id,
      user: { name: user.name },
      text: message.text,
      created_at: message.created_at,
    },
  };
}

function parseLeaderboardEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): LeaderboardEvent | null {
  if (!isNonEmptyString(value.match_id)) return null;
  if (expectedMatchId !== undefined && value.match_id !== expectedMatchId) {
    return null;
  }
  return { type: "leaderboard", match_id: value.match_id };
}

function isProvider(value: unknown): value is AiProvider {
  return value === "gemini" || value === "groq" || value === "fallback";
}

function isTimestamp(value: unknown): value is string {
  return (
    isNonEmptyString(value) && !Number.isNaN(Date.parse(value))
  );
}

function parseCommentaryEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): CommentaryEvent | null {
  if (!isNonEmptyString(value.match_id)) return null;
  if (expectedMatchId !== undefined && value.match_id !== expectedMatchId) {
    return null;
  }
  if (
    !isNonEmptyString(value.id) ||
    !isNonEmptyString(value.cycle_id) ||
    !isPositiveInt(value.cycle_number) ||
    !isNonEmptyString(value.ball_id) ||
    !isNonEmptyString(value.innings_id) ||
    !isPositiveInt(value.innings_number) ||
    !isNonNegativeInt(value.over_number) ||
    !isPositiveInt(value.delivery_in_over) ||
    !isPositiveInt(value.seq) ||
    !isNonEmptyString(value.text) ||
    !isProvider(value.provider) ||
    !isNullableString(value.model) ||
    typeof value.is_fallback !== "boolean" ||
    !isTimestamp(value.created_at)
  ) {
    return null;
  }
  return {
    type: "commentary",
    id: value.id,
    match_id: value.match_id,
    cycle_id: value.cycle_id,
    cycle_number: value.cycle_number,
    ball_id: value.ball_id,
    innings_id: value.innings_id,
    innings_number: value.innings_number,
    over_number: value.over_number,
    delivery_in_over: value.delivery_in_over,
    seq: value.seq,
    text: value.text,
    provider: value.provider,
    model: value.model,
    is_fallback: value.is_fallback,
    created_at: value.created_at,
  };
}

function parseInningsSummaryEvent(
  value: Record<string, unknown>,
  expectedMatchId: string | undefined,
): InningsSummaryEvent | null {
  if (!isNonEmptyString(value.match_id)) return null;
  if (expectedMatchId !== undefined && value.match_id !== expectedMatchId) {
    return null;
  }
  const highlights = value.highlights;
  if (
    !isNonEmptyString(value.id) ||
    !isNonEmptyString(value.cycle_id) ||
    !isPositiveInt(value.cycle_number) ||
    !isNonEmptyString(value.innings_id) ||
    !isPositiveInt(value.innings_number) ||
    !Array.isArray(highlights) ||
    highlights.length === 0 ||
    !highlights.every(isNonEmptyString) ||
    !isProvider(value.provider) ||
    !isNullableString(value.model) ||
    typeof value.is_fallback !== "boolean" ||
    !isTimestamp(value.created_at)
  ) {
    return null;
  }
  return {
    type: "innings_summary",
    id: value.id,
    match_id: value.match_id,
    cycle_id: value.cycle_id,
    cycle_number: value.cycle_number,
    innings_id: value.innings_id,
    innings_number: value.innings_number,
    highlights: [...highlights],
    provider: value.provider,
    model: value.model,
    is_fallback: value.is_fallback,
    created_at: value.created_at,
  };
}

/**
 * Parse and validate one live WebSocket frame. Malformed, unknown or
 * cross-match payloads return null so the caller can ignore them safely.
 */
export function parseMatchRealtimeEvent(
  raw: unknown,
  expectedMatchId?: string,
): MatchRealtimeEvent | null {
  if (typeof raw !== "string") return null;
  let decoded: unknown;
  try {
    decoded = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecord(decoded)) return null;
  const type = decoded.type;
  if (typeof type !== "string") return null;
  if (type === "ball") return parseBallEvent(decoded, expectedMatchId);
  if (type === "stream_ready") {
    return parseStreamReady(decoded, expectedMatchId);
  }
  if (type === "chat") return parseChatEvent(decoded, expectedMatchId);
  if (type === "leaderboard") {
    return parseLeaderboardEvent(decoded, expectedMatchId);
  }
  if (type === "commentary") {
    return parseCommentaryEvent(decoded, expectedMatchId);
  }
  if (type === "innings_summary") {
    return parseInningsSummaryEvent(decoded, expectedMatchId);
  }
  if (isLifecycleType(type)) {
    return parseLifecycleEvent(decoded, expectedMatchId);
  }
  return null;
}

/**
 * Same-origin WebSocket URL with http(s) -> ws(s) derivation for deployments
 * where VITE_API_BASE_URL points at a separate API origin.
 */
export function buildMatchWebSocketUrl(
  matchId: string,
  since: number,
  options: { ready?: boolean } = {},
): string {
  const apiBase = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");
  let origin: string;
  if (/^https?:\/\//i.test(apiBase)) {
    origin = apiBase.replace(/^http/i, "ws");
  } else {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    origin = `${protocol}//${window.location.host}`;
  }
  const safeSince = Number.isSafeInteger(since) && since >= 0 ? since : 0;
  const params = new URLSearchParams({
    matchId,
    since: String(safeSince),
  });
  if (options.ready !== false) {
    params.set("ready", "1");
  }
  return `${origin}/ws?${params.toString()}`;
}
