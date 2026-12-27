import type {
  InningsScorecard,
  MatchDetail,
  MatchScorecard,
  MatchSummary,
  MatchTeamSummary,
} from "../types/api";
import type { ConnectionStatus, LiveInnings } from "../types/realtime";
import { currentInningsFromScorecard } from "./liveMatch";

export interface MatchCardLiveData {
  detail?: MatchDetail | null;
  scorecard?: MatchScorecard | null;
  innings?: LiveInnings | null;
}

export interface MatchCardTeamView {
  key: string;
  name: string;
  shortName: string;
  runs: number | null;
  wickets: number | null;
  overs: string | null;
}

export interface MatchCardView {
  id: string;
  name: string;
  status: string;
  format: string;
  isSimulated: boolean;
  teams: MatchCardTeamView[];
  runRate: number | null;
}

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function nonEmptyString(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function findInningsForTeam(
  innings: InningsScorecard[],
  name: string,
  shortName: string,
): InningsScorecard | null {
  const byName = innings.find((item) => item.batting_team === name);
  if (byName) return byName;
  if (shortName === "") return null;
  return (
    innings.find((item) => item.batting_team_short_name === shortName) ?? null
  );
}

function isBattingTeam(
  name: string,
  shortName: string,
  innings: LiveInnings,
): boolean {
  return (
    innings.battingTeam === name ||
    (shortName !== "" && innings.battingTeamShortName === shortName)
  );
}

function scorecardTeams(scorecard: MatchScorecard): MatchTeamSummary[] {
  const seen = new Set<string>();
  const teams: MatchTeamSummary[] = [];
  for (const item of scorecard.innings) {
    const key = `${item.batting_team_short_name}|${item.batting_team}`;
    if (seen.has(key)) continue;
    seen.add(key);
    teams.push({
      name: item.batting_team,
      short_name: item.batting_team_short_name,
    });
  }
  return teams;
}

/**
 * Merge the list summary with authoritative live state. Live detail,
 * scorecard and ball-projected innings always win over the list response, and
 * a team without an innings in the current scorecard is rendered as yet to bat
 * instead of keeping a stale score.
 */
export function buildMatchCardView(
  match: MatchSummary,
  live?: MatchCardLiveData,
): MatchCardView {
  const liveDetail = live?.detail ?? null;
  const detailMatches =
    liveDetail === null || liveDetail.id === match.id;
  const detail = detailMatches ? liveDetail : null;
  const scorecard =
    detailMatches &&
    live?.scorecard &&
    live.scorecard.match_id === match.id
      ? live.scorecard
      : null;
  const liveInnings = detailMatches ? (live?.innings ?? null) : null;

  const baseTeams =
    detail?.teams && detail.teams.length > 0
      ? detail.teams
      : (match.teams ?? []);
  const sourceTeams =
    baseTeams.length > 0
      ? baseTeams
      : scorecard
        ? scorecardTeams(scorecard)
        : [];

  const teams: MatchCardTeamView[] = sourceTeams.map((team, index) => {
    const name = nonEmptyString(team.name) ?? "Unnamed team";
    const shortName = nonEmptyString(team.short_name) ?? "";
    let runs = finiteNumber(team.runs);
    let wickets = finiteNumber(team.wickets);
    let overs = nonEmptyString(team.overs);

    if (scorecard) {
      const innings = findInningsForTeam(scorecard.innings, name, shortName);
      if (innings) {
        runs = innings.total_runs;
        wickets = innings.wickets;
        overs = nonEmptyString(innings.overs);
      } else {
        runs = null;
        wickets = null;
        overs = null;
      }
    }

    if (liveInnings && isBattingTeam(name, shortName, liveInnings)) {
      runs = liveInnings.totalRuns;
      wickets = liveInnings.wickets;
      overs = nonEmptyString(liveInnings.overs);
    }

    return {
      key: `${shortName || name}-${index}`,
      name,
      shortName: shortName || "—",
      runs,
      wickets,
      overs,
    };
  });

  let runRate: number | null = liveInnings
    ? finiteNumber(liveInnings.runRate)
    : null;
  if (runRate === null && scorecard) {
    const current = currentInningsFromScorecard(scorecard);
    if (current) runRate = finiteNumber(current.run_rate);
  }
  if (runRate === null && detail) runRate = finiteNumber(detail.run_rate);
  if (runRate === null) runRate = finiteNumber(match.run_rate);

  // Fail closed: a match is real only when at least one payload explicitly
  // says so and neither payload says simulated. An omitted flag is treated as
  // simulated, and conflicting payloads stay simulated.
  const isSimulated =
    detail?.is_simulated === true ||
    match.is_simulated === true ||
    (detail?.is_simulated !== false && match.is_simulated !== false);

  return {
    id: match.id,
    name: nonEmptyString(detail?.name) ?? nonEmptyString(match.name) ?? "Unnamed match",
    status: nonEmptyString(detail?.status) ?? nonEmptyString(match.status) ?? "",
    format: nonEmptyString(detail?.format) ?? nonEmptyString(match.format) ?? "",
    isSimulated,
    teams,
    runRate,
  };
}

export function matchStatusLabel(status: string): string {
  const normalized = status.trim().toLowerCase();
  if (normalized === "") return "Unknown";
  const known: Record<string, string> = {
    live: "Live",
    completed: "Completed",
    upcoming: "Upcoming",
    scheduled: "Scheduled",
    cancelled: "Cancelled",
    abandoned: "Abandoned",
  };
  const label = known[normalized];
  if (label) return label;
  return normalized
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export type MatchBadgeTone = "neutral" | "lime" | "live" | "gold" | "ice";

export interface MatchStatusBadgeView {
  label: string;
  tone: MatchBadgeTone;
  pulse: boolean;
  isSimulated: boolean;
  isLive: boolean;
}

/**
 * A simulated live match gets its own combined badge so it is never shown as a
 * plain real-time "Live" fixture. Real live matches keep the flare live badge.
 */
export function matchStatusBadge(
  status: string,
  isSimulated: boolean,
): MatchStatusBadgeView {
  const isLive = status.trim().toLowerCase() === "live";
  if (isSimulated) {
    return isLive
      ? {
          label: "Simulated live",
          tone: "gold",
          pulse: true,
          isSimulated: true,
          isLive: true,
        }
      : {
          label: `Simulated · ${matchStatusLabel(status)}`,
          tone: "lime",
          pulse: false,
          isSimulated: true,
          isLive: false,
        };
  }
  if (isLive) {
    return {
      label: "Live",
      tone: "live",
      pulse: true,
      isSimulated: false,
      isLive: true,
    };
  }
  return {
    label: matchStatusLabel(status),
    tone: "neutral",
    pulse: false,
    isSimulated: false,
    isLive: false,
  };
}

export type MatchFeedState =
  | "loading"
  | "connecting"
  | "syncing"
  | "recovering"
  | "live"
  | "reconnecting"
  | "unavailable"
  | "idle";

export interface LiveFeedPresentation {
  state: MatchFeedState;
  label: string;
  detail: string;
  dotClass: string;
}

export function liveFeedPresentation(input: {
  phase: "loading" | "ready" | "error";
  connectionStatus: ConnectionStatus;
  recovering: boolean;
  attempt: number;
  lastCloseCode: number | null;
}): LiveFeedPresentation {
  if (input.phase === "loading") {
    return {
      state: "loading",
      label: "Connecting feed…",
      detail: "Loading match data and opening the live feed.",
      dotClass: "bg-slate-500 animate-pulse",
    };
  }
  if (input.phase === "error") {
    return {
      state: "unavailable",
      label: "Live feed unavailable",
      detail:
        "The live feed could not connect. Scores fall back to the periodic API sync.",
      dotClass: "bg-flare-500",
    };
  }
  if (input.recovering) {
    return {
      state: "recovering",
      label: "Catching up…",
      detail:
        "Recovering persisted deliveries after the last applied sequence. Scores refresh once the replay finishes.",
      dotClass: "bg-gold-400 animate-pulse",
    };
  }
  switch (input.connectionStatus) {
    case "live":
      return {
        state: "live",
        label: "Realtime connected",
        detail:
          "Realtime WebSocket connection active. Scores update from persisted deliveries.",
        dotClass: "bg-buzz-400",
      };
    case "connecting":
      return {
        state: "connecting",
        label: "Connecting feed…",
        detail: "Opening the live match feed and subscribing to updates.",
        dotClass: "bg-ice-400 animate-pulse",
      };
    case "syncing":
      return {
        state: "syncing",
        label: "Syncing feed…",
        detail:
          "Connected. Waiting for the server to finish replaying persisted deliveries.",
        dotClass: "bg-ice-400 animate-pulse",
      };
    case "reconnecting":
      return {
        state: "reconnecting",
        label:
          input.attempt > 0
            ? `Reconnecting (attempt ${input.attempt})…`
            : "Reconnecting…",
        detail:
          "Live updates are paused. Reconnecting with exponential backoff and replaying missed deliveries from the last applied sequence.",
        dotClass: "bg-gold-400 animate-pulse",
      };
    case "unavailable":
      return {
        state: "unavailable",
        label:
          input.lastCloseCode === 4404 ? "Feed closed" : "Feed unavailable",
        detail:
          input.lastCloseCode === 4404
            ? "The live feed closed because this match does not exist on the server."
            : "The live feed closed and will not retry automatically. Scores fall back to the periodic API sync.",
        dotClass: "bg-flare-500",
      };
    case "idle":
      return {
        state: "idle",
        label: "Feed idle",
        detail: "The live feed is not connected.",
        dotClass: "bg-slate-500",
      };
  }
}
