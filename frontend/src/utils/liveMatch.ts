import type {
  BallItem,
  InningsScorecard,
  MatchScorecard,
} from "../types/api";
import type {
  BallEvent,
  DeliverySource,
  DeliveryView,
  LifecycleEvent,
  LiveInnings,
} from "../types/realtime";

/** Bounded latest-delivery window fetched during initial sync. */
export const INITIAL_BALL_WINDOW = 60;
/** Bounded feed/DOM window; gap recovery still applies every missed ball. */
export const MAX_FEED_DELIVERIES = 200;

export function playerNamesFromScorecard(
  scorecard: MatchScorecard,
  existing: Record<string, string> = {},
): Record<string, string> {
  const names: Record<string, string> = { ...existing };
  for (const innings of scorecard.innings) {
    for (const line of innings.batting) names[line.player_id] = line.name;
    for (const line of innings.bowling) names[line.player_id] = line.name;
  }
  return names;
}

export function currentInningsFromScorecard(
  scorecard: MatchScorecard,
): InningsScorecard | null {
  for (let index = scorecard.innings.length - 1; index >= 0; index -= 1) {
    const innings = scorecard.innings[index];
    if (innings && innings.status === "in_progress") return innings;
  }
  return scorecard.innings[scorecard.innings.length - 1] ?? null;
}

export function liveInningsFromScorecard(
  innings: InningsScorecard,
): LiveInnings {
  return {
    inningsId: innings.innings_id,
    inningsNumber: innings.innings_number,
    battingTeam: innings.batting_team,
    battingTeamShortName: innings.batting_team_short_name,
    bowlingTeam: innings.bowling_team,
    bowlingTeamShortName: innings.bowling_team_short_name,
    status: innings.status,
    completed: innings.completed,
    totalRuns: innings.total_runs,
    wickets: innings.wickets,
    legalBalls: innings.legal_balls,
    overs: innings.overs,
    runRate: innings.run_rate,
    target: innings.target,
    strikerId: innings.current_striker_id,
    strikerName: innings.current_striker_name,
    nonStrikerId: innings.non_striker_id,
    nonStrikerName: innings.non_striker_name,
    bowlerId: innings.current_bowler_id,
    bowlerName: innings.current_bowler_name,
    resultSummary: innings.result_summary,
  };
}

function resolveName(
  names: Record<string, string>,
  id: string | null,
): string | null {
  if (id === null) return null;
  return names[id] ?? null;
}

export function deliveryFromBallItem(
  ball: BallItem,
  source: DeliverySource = "replay",
): DeliveryView {
  return {
    seq: ball.seq,
    matchId: ball.match_id,
    inningsId: ball.innings_id,
    inningsNumber: ball.innings_number,
    overNumber: ball.over_number,
    deliveryInOver: ball.delivery_in_over,
    legalBallInOver: ball.legal_ball_in_over,
    batterId: ball.batter_id,
    batterName: ball.batter_name,
    nonStrikerId: ball.non_striker_id,
    nonStrikerName: ball.non_striker_name,
    bowlerId: ball.bowler_id,
    bowlerName: ball.bowler_name,
    batterRuns: ball.batter_runs,
    extraRuns: ball.extra_runs,
    totalRuns: ball.total_runs,
    extraType: ball.extra_type,
    deliveryType: ball.delivery_type,
    isLegal: ball.is_legal,
    isWicket: ball.is_wicket,
    wicketType: ball.wicket_type,
    dismissedBatterId: ball.dismissed_batter_id,
    dismissedBatterName: ball.dismissed_batter_name,
    source,
  };
}

export function deliveryFromBallEvent(
  event: BallEvent,
  names: Record<string, string>,
  source: DeliverySource = "live",
): DeliveryView {
  return {
    seq: event.seq,
    matchId: event.match_id,
    inningsId: event.innings_id,
    inningsNumber: event.innings_number,
    overNumber: event.over_number,
    deliveryInOver: event.delivery_in_over,
    legalBallInOver: event.legal_ball_in_over,
    batterId: event.batter_id,
    batterName: names[event.batter_id] ?? "Syncing name…",
    nonStrikerId: event.non_striker_id,
    nonStrikerName: names[event.non_striker_id] ?? "Syncing name…",
    bowlerId: event.bowler_id,
    bowlerName: names[event.bowler_id] ?? "Syncing name…",
    batterRuns: event.batter_runs,
    extraRuns: event.extra_runs,
    totalRuns: event.total_runs,
    extraType: event.extra_type,
    deliveryType: event.delivery_type,
    isLegal: event.is_legal,
    isWicket: event.is_wicket,
    wicketType: event.wicket_type,
    dismissedBatterId: event.dismissed_batter_id,
    dismissedBatterName: resolveName(names, event.dismissed_batter_id),
    source,
  };
}

/**
 * Apply authoritative post-delivery fields from a live ball event. Never
 * derives runs, wickets, overs or run rate with local cricket rules.
 */
export function applyBallEventToInnings(
  current: LiveInnings | null,
  event: BallEvent,
  names: Record<string, string>,
): LiveInnings | null {
  if (current === null || current.inningsId !== event.innings_id) {
    return null;
  }
  const state = event.innings_state;
  const next: LiveInnings = {
    ...current,
    totalRuns: event.score.total_runs,
    wickets: event.score.wickets,
    legalBalls: event.score.legal_balls,
    overs: event.score.overs,
  };
  if (state !== undefined) {
    next.runRate = state.run_rate;
    next.strikerId = state.striker_id;
    next.strikerName =
      state.striker_id === current.strikerId && current.strikerName !== null
        ? current.strikerName
        : resolveName(names, state.striker_id);
    next.nonStrikerId = state.non_striker_id;
    next.nonStrikerName =
      state.non_striker_id === current.nonStrikerId &&
      current.nonStrikerName !== null
        ? current.nonStrikerName
        : resolveName(names, state.non_striker_id);
    next.bowlerId = state.bowler_id;
    next.bowlerName =
      state.bowler_id === current.bowlerId && current.bowlerName !== null
        ? current.bowlerName
        : resolveName(names, state.bowler_id);
  }
  return next;
}

export function mergeDeliveries(
  current: DeliveryView[],
  additions: DeliveryView[],
): DeliveryView[] {
  if (additions.length === 0) return current;
  const bySeq = new Map<number, DeliveryView>();
  for (const delivery of current) bySeq.set(delivery.seq, delivery);
  for (const delivery of additions) bySeq.set(delivery.seq, delivery);
  return [...bySeq.values()]
    .sort((left, right) => left.seq - right.seq)
    .slice(-MAX_FEED_DELIVERIES);
}

export interface LatestAppliedBall {
  seq: number;
  cycleId: string;
  cycleNumber: number;
  inningsId: string;
  inningsNumber: number;
}

/**
 * A scorecard response is stale if the live controller already applied a
 * newer delivery than that response reflects. Applying it would roll the
 * displayed score backwards; the caller keeps the live values instead.
 */
export function isScorecardStale(
  scorecard: MatchScorecard,
  latest: LatestAppliedBall | null,
): boolean {
  if (latest === null) return false;
  if (scorecard.cycle_id !== latest.cycleId) {
    return scorecard.cycle_number < latest.cycleNumber;
  }
  if (scorecard.cycle_number < latest.cycleNumber) return true;
  if (scorecard.cycle_number > latest.cycleNumber) return false;
  const sameInnings = scorecard.innings.find(
    (item) => item.innings_id === latest.inningsId,
  );
  if (sameInnings) {
    return sameInnings.last_seq !== null && sameInnings.last_seq < latest.seq;
  }
  // The applied ball belongs to an innings this response does not include.
  // A response with a higher innings number is newer; otherwise it predates
  // the applied delivery.
  const maxInningsNumber = scorecard.innings.reduce(
    (highest, item) => Math.max(highest, item.innings_number),
    0,
  );
  return maxInningsNumber <= latest.inningsNumber;
}

/**
 * True when a scorecard response is behind deliveries already applied to the
 * UI (live or replayed). Sequence numbers are global, so each innings can be
 * compared against its own highest applied sequence.
 */
export function isScorecardBehindApplied(
  scorecard: MatchScorecard,
  appliedSeqs: ReadonlyMap<string, number>,
): boolean {
  return scorecard.innings.some(
    (innings) =>
      innings.last_seq !== null && innings.last_seq < (appliedSeqs.get(innings.innings_id) ?? 0),
  );
}

export function latestDeliveryForInnings(
  deliveries: DeliveryView[],
  inningsId: string | null,
): DeliveryView | null {
  if (inningsId === null) return null;
  for (let index = deliveries.length - 1; index >= 0; index -= 1) {
    const delivery = deliveries[index];
    if (delivery && delivery.inningsId === inningsId) return delivery;
  }
  return null;
}

export function inningsNumberFromLifecycle(
  event: LifecycleEvent,
): number | null {
  return event.innings_number ?? null;
}

export function currentOverDeliveries(
  deliveries: DeliveryView[],
  current: LiveInnings | null,
): DeliveryView[] {
  if (current === null) return [];
  const inningsDeliveries = deliveries.filter(
    (delivery) => delivery.inningsId === current.inningsId,
  );
  const latest = inningsDeliveries[inningsDeliveries.length - 1];
  if (!latest) return [];
  return inningsDeliveries
    .filter((delivery) => delivery.overNumber === latest.overNumber)
    .slice(-18);
}

export function recentSequence(
  deliveries: DeliveryView[],
  count = 8,
): DeliveryView[] {
  return deliveries.slice(-count);
}

export function deliveriesForInnings(
  deliveries: DeliveryView[],
  inningsId: string | null,
): DeliveryView[] {
  if (inningsId === null) return [];
  return deliveries.filter((delivery) => delivery.inningsId === inningsId);
}

const EXTRA_LABELS: Record<string, string> = {
  wide: "Wide",
  no_ball: "No ball",
  bye: "Bye",
  leg_bye: "Leg bye",
};

const DELIVERY_TYPE_LABELS: Record<string, string> = {
  dot: "Dot ball",
  runs: "Runs",
  four: "Four",
  six: "Six",
  wide: "Wide",
  no_ball: "No ball",
  bye: "Bye",
  leg_bye: "Leg bye",
  wicket: "Wicket",
};

const WICKET_LABELS: Record<string, string> = {
  bowled: "Bowled",
  caught: "Caught",
  lbw: "LBW",
  run_out: "Run out",
  stumped: "Stumped",
  hit_wicket: "Hit wicket",
};

function labelFromMap(map: Record<string, string>, raw: string): string {
  return map[raw] ?? raw.replaceAll("_", " ");
}

export function extraTypeLabel(extraType: string | null): string | null {
  return extraType === null ? null : labelFromMap(EXTRA_LABELS, extraType);
}

export function deliveryTypeLabel(deliveryType: string): string {
  return labelFromMap(DELIVERY_TYPE_LABELS, deliveryType);
}

export function wicketTypeLabel(wicketType: string | null): string | null {
  return wicketType === null ? null : labelFromMap(WICKET_LABELS, wicketType);
}

export function deliveryOutcomeLabel(delivery: DeliveryView): string {
  if (delivery.isWicket) {
    const wicket = wicketTypeLabel(delivery.wicketType);
    return wicket ? `Wicket · ${wicket}` : "Wicket";
  }
  const extra = extraTypeLabel(delivery.extraType);
  if (extra) {
    return delivery.totalRuns > 0
      ? `${extra} · ${delivery.totalRuns} run${delivery.totalRuns === 1 ? "" : "s"}`
      : extra;
  }
  return `${delivery.totalRuns} run${delivery.totalRuns === 1 ? "" : "s"}`;
}

export function isBoundary(delivery: DeliveryView): boolean {
  return delivery.deliveryType === "four" || delivery.deliveryType === "six";
}

export function formatDeliveryPosition(delivery: DeliveryView): string {
  return `${delivery.overNumber}.${delivery.deliveryInOver}`;
}
