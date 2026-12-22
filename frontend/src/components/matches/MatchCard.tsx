import { Link } from "react-router-dom";

import type { MatchSummary } from "../../types/api";
import { Badge, Card } from "../ui/Card";
import { ArrowRightIcon, BallIcon } from "../ui/icons";

export function MatchCard({ match }: { match: MatchSummary }) {
  const isLive = match.status === "live";
  const teams = match.teams ?? [];

  return (
    <Card className="group relative overflow-hidden p-5 transition-all duration-300 hover:-translate-y-0.5 hover:border-buzz-400/30">
      <div
        className="pointer-events-none absolute -right-16 -top-16 size-40 rounded-full bg-buzz-400/10 blur-2xl transition-opacity duration-300 group-hover:opacity-100 sm:opacity-0"
        aria-hidden="true"
      />
      <div className="relative flex items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {isLive ? (
            <Badge tone="live">
              <span className="size-1.5 animate-pulse rounded-full bg-flare-500" />
              Live
            </Badge>
          ) : (
            <Badge tone="neutral">{match.status}</Badge>
          )}
          {match.is_simulated && <Badge tone="lime">Simulated</Badge>}
        </div>
        <span className="font-mono text-[11px] uppercase tracking-wider text-slate-500">
          {match.format}
        </span>
      </div>

      <h3 className="relative mt-4 font-display text-2xl font-bold uppercase leading-tight tracking-wide text-white">
        {match.name}
      </h3>

      {teams.length > 0 ? (
        <ul className="relative mt-4 space-y-2.5">
          {teams.map((team) => (
            <li
              key={team.short_name}
              className="flex items-center justify-between gap-3 rounded-xl border border-white/[0.06] bg-ink-950/60 px-3.5 py-2.5"
            >
              <span className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                <span className="flex size-7 items-center justify-center rounded-lg bg-white/[0.06] font-display text-xs font-bold uppercase text-buzz-300">
                  {team.short_name}
                </span>
                {team.name}
              </span>
              {typeof team.runs === "number" && (
                <span className="font-display text-xl font-bold tabular-nums text-white">
                  {team.runs}/{team.wickets ?? 0}
                  {team.overs ? (
                    <span className="ml-1.5 font-sans text-xs font-medium text-slate-500">
                      ({team.overs})
                    </span>
                  ) : null}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="relative mt-3 text-sm text-slate-400">
          Scores appear here as the simulator persists deliveries.
        </p>
      )}

      <div className="relative mt-5 flex items-center justify-between border-t border-white/[0.06] pt-3.5 text-[11px] text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <BallIcon className="size-3.5 text-buzz-400" />
          Match ID{" "}
          <code className="rounded bg-white/[0.06] px-1 font-mono text-buzz-300">
            {match.id}
          </code>
        </span>
        {typeof match.run_rate === "number" && (
          <span className="tabular-nums">
            RR{" "}
            <span className="font-semibold text-slate-300">
              {match.run_rate.toFixed(2)}
            </span>
          </span>
        )}
      </div>

      <Link
        to={`/matches/${encodeURIComponent(match.id)}`}
        className="relative mt-4 inline-flex items-center gap-1.5 text-sm font-semibold text-buzz-300 transition-colors hover:text-buzz-200"
      >
        Open match centre
        <ArrowRightIcon className="size-4" />
      </Link>
    </Card>
  );
}
