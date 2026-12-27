import { Link } from "react-router-dom";

import { useLiveMatch, type UseLiveMatchResult } from "../../hooks/useLiveMatch";
import type { MatchSummary } from "../../types/api";
import { cn } from "../../utils/cn";
import {
  buildMatchCardView,
  liveFeedPresentation,
  matchStatusBadge,
} from "../../utils/matchCard";
import { Badge, Card } from "../ui/Card";
import { ArrowRightIcon } from "../ui/icons";

function MatchCardFrame({
  match,
  live,
}: {
  match: MatchSummary;
  live?: UseLiveMatchResult;
}) {
  const view = buildMatchCardView(
    match,
    live
      ? {
          detail: live.detail,
          scorecard: live.scorecard,
          innings: live.innings,
        }
      : undefined,
  );
  const status = matchStatusBadge(view.status, view.isSimulated);
  const feed = live
    ? liveFeedPresentation({
        phase: live.phase,
        connectionStatus: live.connectionStatus,
        recovering: live.recovering,
        attempt: live.reconnectAttempt,
        lastCloseCode: live.lastCloseCode,
      })
    : null;
  const hasId = view.id.trim().length > 0;
  const href = `/matches/${encodeURIComponent(view.id)}`;
  const showMeta = Boolean(feed) || view.runRate !== null;

  const card = (
    <Card
      className={cn(
        "relative h-full overflow-hidden p-4 sm:p-5 transition-all duration-200",
        hasId &&
          "group-hover:-translate-y-0.5 group-hover:border-buzz-400/30 group-hover:bg-ink-850 group-focus-visible:border-buzz-400/40",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <Badge tone={status.tone}>
            {status.pulse && (
              <span
                className={cn(
                  "size-1.5 animate-pulse rounded-full",
                  view.isSimulated ? "bg-gold-400" : "bg-flare-500",
                )}
                aria-hidden="true"
              />
            )}
            {status.label}
          </Badge>
        </div>
        <span className="shrink-0 pt-0.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          {view.format || "—"}
        </span>
      </div>

      <h3 className="mt-3 font-display text-xl font-bold uppercase leading-tight tracking-wide text-white sm:text-2xl">
        {view.name}
      </h3>

      {view.teams.length > 0 ? (
        <ul className="mt-3.5 space-y-2">
          {view.teams.map((team) => (
            <li
              key={team.key}
              className="flex items-center justify-between gap-3 rounded-lg border border-white/[0.06] bg-ink-950/55 px-3 py-2"
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <span
                  className="flex size-7 shrink-0 items-center justify-center rounded-md bg-white/[0.06] font-display text-xs font-bold uppercase text-buzz-300"
                  aria-hidden="true"
                >
                  {team.shortName}
                </span>
                <span
                  className="min-w-0 truncate text-sm font-semibold text-slate-200"
                  title={team.name}
                >
                  {team.name}
                </span>
              </span>
              <span className="shrink-0 text-right">
                {team.runs !== null ? (
                  <span className="font-display text-xl font-bold tabular-nums text-white">
                    {team.runs}
                    {team.wickets !== null ? `/${team.wickets}` : ""}
                    {team.overs ? (
                      <span className="ml-1.5 font-sans text-xs font-medium text-slate-500">
                        ({team.overs})
                      </span>
                    ) : null}
                  </span>
                ) : (
                  <span className="text-xs font-medium text-slate-500">
                    Yet to bat
                  </span>
                )}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3.5 rounded-lg border border-dashed border-white/10 bg-ink-950/40 px-3 py-3 text-sm text-slate-400">
          {view.isSimulated
            ? "Team scores are not available yet. They appear here as the match unfolds."
            : "Team scores are not available yet."}
        </p>
      )}

      {showMeta && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-t border-white/[0.06] pt-3 text-[11px] text-slate-500">
          <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            {feed && (
              <span
                data-live-feed-status={feed.state}
                title={feed.detail}
                className="inline-flex items-center gap-1.5"
              >
                <span
                  className={cn("size-1.5 rounded-full", feed.dotClass)}
                  aria-hidden="true"
                />
                {feed.label}
              </span>
            )}
          </span>
          {view.runRate !== null && (
            <span className="shrink-0 tabular-nums">
              RR{" "}
              <span className="font-semibold text-slate-300">
                {view.runRate.toFixed(2)}
              </span>
            </span>
          )}
        </div>
      )}

      {hasId ? (
        <span className="mt-3.5 inline-flex items-center gap-1.5 text-sm font-semibold text-buzz-300 transition-colors group-hover:text-buzz-200">
          Open match centre
          <ArrowRightIcon
            className="size-4 transition-transform duration-200 group-hover:translate-x-0.5"
            aria-hidden="true"
          />
        </span>
      ) : (
        <span className="mt-3.5 inline-flex items-center gap-1.5 text-sm font-medium text-slate-500">
          Match centre unavailable
        </span>
      )}
    </Card>
  );

  if (!hasId) {
    return (
      <div
        data-match-id={view.id}
        data-match-status={view.status}
        data-simulated={view.isSimulated ? "true" : "false"}
        className="h-full"
      >
        {card}
      </div>
    );
  }

  return (
    <Link
      to={href}
      aria-label={`Open match centre: ${view.name}`}
      data-match-id={view.id}
      data-match-status={view.status}
      data-simulated={view.isSimulated ? "true" : "false"}
      className="group block h-full touch-manipulation rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-buzz-400"
    >
      {card}
    </Link>
  );
}

function LiveMatchCard({ match }: { match: MatchSummary }) {
  // Landing cards consume the same replay-safe live hook as the match centre,
  // so scores, overs and run rate update from persisted deliveries without
  // duplicating realtime logic or inventing client-side cricket maths.
  const live = useLiveMatch(match.id);
  return <MatchCardFrame match={match} live={live} />;
}

export function MatchCard({ match }: { match: MatchSummary }) {
  const isLive =
    match.status.trim().toLowerCase() === "live" && match.id.trim() !== "";
  if (isLive) return <LiveMatchCard match={match} />;
  return <MatchCardFrame match={match} />;
}
