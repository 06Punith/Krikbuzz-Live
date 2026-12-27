import { useQuery } from "@tanstack/react-query";

import { getErrorMessage } from "../../services/api";
import { matchesApi } from "../../services/matches";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { AlertIcon, RefreshIcon } from "../ui/icons";

interface StatCellProps {
  label: string;
  value: string | number;
}

function StatCell({ label, value }: StatCellProps) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-ink-950/45 p-4">
      <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
        {label}
      </p>
      <p className="mt-1.5 font-display text-3xl font-extrabold uppercase leading-none tracking-tight text-white tabular-nums">
        {value}
      </p>
    </div>
  );
}

export function MatchStatsPanel({ matchId }: { matchId: string }) {
  const statsQuery = useQuery({
    queryKey: ["match", matchId, "stats"],
    queryFn: ({ signal }) => matchesApi.stats(matchId, signal),
    enabled: Boolean(matchId),
    staleTime: 5_000,
    refetchInterval: 15_000,
    retry: 1,
  });

  if (statsQuery.isPending) {
    return (
      <Card className="p-5 sm:p-6" aria-busy="true">
        <div className="animate-shimmer h-6 w-36 rounded-full" />
        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((index) => (
            <div key={index} className="animate-shimmer h-24 rounded-xl" />
          ))}
        </div>
        <p className="mt-4 text-xs text-slate-400">Loading match stats…</p>
      </Card>
    );
  }

  if (statsQuery.isError && !statsQuery.data) {
    return (
      <Card className="p-5 sm:p-6">
        <div
          role="alert"
          className="rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <AlertIcon className="size-4 text-flare-400" />
            Could not load match stats
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            {getErrorMessage(statsQuery.error)}
          </p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-3"
            onClick={() => void statsQuery.refetch()}
          >
            <RefreshIcon className="size-4" />
            Try again
          </Button>
        </div>
      </Card>
    );
  }

  const stats = statsQuery.data;
  if (!stats) return null;

  return (
    <div className="space-y-4" data-testid="match-stats-panel">
      <Card className="p-5 sm:p-6" aria-busy={statsQuery.isFetching || undefined}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
              Match stats
            </p>
            <h2 className="mt-1 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
              Numbers from the middle
            </h2>
          </div>
          {statsQuery.isFetching && (
            <span className="text-xs text-slate-400" aria-live="polite">
              Updating…
            </span>
          )}
        </div>

        {stats.cycle_result_summary && (
          <p className="mt-4 rounded-xl border border-buzz-400/25 bg-buzz-400/[0.06] px-4 py-3 text-sm font-medium text-buzz-200">
            {stats.cycle_result_summary}
          </p>
        )}

        <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatCell label="Runs" value={stats.total_runs} />
          <StatCell label="Wickets" value={stats.total_wickets} />
          <StatCell label="Overs" value={stats.overs} />
          <StatCell label="Run rate" value={stats.run_rate.toFixed(2)} />
          <StatCell label="Fours" value={stats.fours} />
          <StatCell label="Sixes" value={stats.sixes} />
          <StatCell label="Dot balls" value={stats.dot_balls} />
          <StatCell label="Deliveries" value={stats.total_deliveries} />
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
        <Card className="p-5 sm:p-6">
          <h3 className="font-display text-xl font-bold uppercase tracking-wide text-white">
            Innings breakdown
          </h3>
          {stats.innings.length === 0 ? (
            <p className="mt-3 rounded-xl border border-dashed border-white/10 px-4 py-5 text-sm text-slate-400">
              Innings figures will appear once batting starts.
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto rounded-xl border border-white/[0.06]">
              <table className="w-full min-w-[540px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Innings-by-innings match statistics
                </caption>
                <thead>
                  <tr className="border-b border-white/[0.07] bg-white/[0.02] text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                    <th scope="col" className="px-3 py-2.5">
                      Innings
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      Runs
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      Overs
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      RR
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      4s
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      6s
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      Dots
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {stats.innings.map((innings) => (
                    <tr
                      key={innings.innings_number}
                      className="border-b border-white/[0.05] last:border-b-0"
                    >
                      <td className="px-3 py-2.5 font-semibold text-white">
                        Innings {innings.innings_number}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-bold tabular-nums text-white">
                        {innings.runs}/{innings.wickets}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {innings.overs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {innings.run_rate.toFixed(2)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {innings.fours}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {innings.sixes}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {innings.dot_balls}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card className="p-5 sm:p-6">
          <h3 className="font-display text-xl font-bold uppercase tracking-wide text-white">
            Extras
          </h3>
          <dl className="mt-4 divide-y divide-white/[0.06] text-sm">
            <div className="flex items-center justify-between gap-4 py-2.5">
              <dt className="text-slate-400">Total extras</dt>
              <dd className="font-mono font-bold text-buzz-300 tabular-nums">
                {stats.extras.total}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-2.5">
              <dt className="text-slate-400">Wides</dt>
              <dd className="font-mono text-slate-200 tabular-nums">
                {stats.extras.wides}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-2.5">
              <dt className="text-slate-400">No-balls</dt>
              <dd className="font-mono text-slate-200 tabular-nums">
                {stats.extras.no_balls}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-2.5">
              <dt className="text-slate-400">Byes</dt>
              <dd className="font-mono text-slate-200 tabular-nums">
                {stats.extras.byes}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-2.5">
              <dt className="text-slate-400">Leg-byes</dt>
              <dd className="font-mono text-slate-200 tabular-nums">
                {stats.extras.leg_byes}
              </dd>
            </div>
          </dl>
        </Card>
      </div>
    </div>
  );
}
