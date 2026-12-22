import { Link } from "react-router-dom";

import { getErrorMessage } from "../../services/api";
import type { LeaderboardResponse } from "../../types/api";
import { cn } from "../../utils/cn";
import { formatAccuracy } from "../../utils/engagement";
import { Card } from "../ui/Card";
import {
  AlertIcon,
  RefreshIcon,
  TrophyIcon,
  UsersIcon,
} from "../ui/icons";

export interface LeaderboardPanelProps {
  data: LeaderboardResponse | undefined;
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  isAuthenticated: boolean;
  onRefresh: () => void;
}

function RankBadge({ rank }: { rank: number }) {
  const tone =
    rank === 1
      ? "border-gold-400/50 bg-gold-400/[0.14] text-gold-400"
      : rank === 2
        ? "border-slate-300/35 bg-slate-300/[0.1] text-slate-200"
        : rank === 3
          ? "border-amber-600/40 bg-amber-600/[0.12] text-amber-300"
          : "border-white/10 bg-white/[0.04] text-slate-300";
  return (
    <span
      className={cn(
        "inline-flex size-8 items-center justify-center rounded-lg border font-mono text-xs font-bold",
        tone,
      )}
    >
      {rank}
    </span>
  );
}

export function LeaderboardPanel({
  data,
  isLoading,
  isFetching,
  error,
  isAuthenticated,
  onRefresh,
}: LeaderboardPanelProps) {
  const entries = data?.entries ?? [];
  const currentUser = data?.current_user ?? null;

  return (
    <Card
      className="p-5 sm:p-6"
      data-testid="leaderboard-panel"
      aria-busy={isLoading || undefined}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Leaderboard
          </p>
          <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
            <TrophyIcon className="size-5 text-gold-400" />
            Top callers
          </h2>
        </div>
        <div className="flex items-center gap-2">
          {data && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-300">
              <UsersIcon className="size-3.5" />
              {data.total} fan{data.total === 1 ? "" : "s"}
            </span>
          )}
          <button
            type="button"
            onClick={onRefresh}
            aria-label="Refresh leaderboard"
            title="Refresh leaderboard"
            className="flex size-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.03] text-slate-400 transition-colors hover:border-buzz-400/40 hover:text-buzz-300"
          >
            <RefreshIcon
              className={cn("size-4", isFetching && "animate-spin")}
            />
          </button>
        </div>
      </div>

      <div className="mt-4 rounded-xl border border-white/[0.07] bg-white/[0.025] px-3 py-2.5 text-xs">
        {!isAuthenticated ? (
          <p className="text-slate-400">
            <Link
              to="/login"
              className="font-semibold text-buzz-300 underline decoration-buzz-400/40 underline-offset-2 hover:text-buzz-200"
            >
              Log in
            </Link>{" "}
            to track your own position on the board.
          </p>
        ) : currentUser ? (
          <div
            className="flex flex-wrap items-center justify-between gap-2"
            aria-live="polite"
            data-testid="current-fan-position"
          >
            <span className="flex items-center gap-2 text-slate-300">
              <span className="font-bold uppercase tracking-[0.14em] text-buzz-300">
                Your position
              </span>
              <RankBadge rank={currentUser.rank} />
              <span className="font-semibold text-white">{currentUser.name}</span>
            </span>
            <span className="font-mono text-[11px] text-slate-300">
              {currentUser.total_points} pts · {currentUser.correct_predictions}/
              {currentUser.predictions_made} correct ·{" "}
              {formatAccuracy(currentUser.accuracy)}
            </span>
          </div>
        ) : (
          <p className="text-slate-400">
            {data && data.total > 0
              ? "You are not on the board yet. Score a prediction to claim your position."
              : "Make and score a prediction to appear on the leaderboard."}
          </p>
        )}
      </div>

      {isLoading ? (
        <div className="mt-4 space-y-2" aria-busy="true">
          {[0, 1, 2, 3].map((row) => (
            <div key={row} className="animate-shimmer h-11 rounded-xl" />
          ))}
          <p className="text-xs text-slate-400">Loading leaderboard…</p>
        </div>
      ) : error && !data ? (
        <div
          role="alert"
          className="mt-4 rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <AlertIcon className="size-4 text-flare-400" />
            Could not load the leaderboard
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            {getErrorMessage(error)}
          </p>
          <button
            type="button"
            onClick={onRefresh}
            className="mt-3 inline-flex h-9 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.05] px-3.5 text-sm font-semibold text-white transition-colors hover:border-buzz-400/50"
          >
            <RefreshIcon className="size-4" />
            Try again
          </button>
        </div>
      ) : (
        <>
          {error && (
            <div
              role="alert"
              className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3 py-2 text-xs text-gold-400"
            >
              <span>
                Leaderboard refresh failed: {getErrorMessage(error)}
              </span>
              <button
                type="button"
                onClick={onRefresh}
                className="font-semibold underline decoration-gold-400/50 underline-offset-2 hover:text-white"
              >
                Retry
              </button>
            </div>
          )}

          {entries.length === 0 ? (
            <div className="mt-4 rounded-xl border border-dashed border-white/12 bg-ink-900/40 px-4 py-8 text-center">
              <div className="mx-auto flex size-11 items-center justify-center rounded-xl border border-gold-400/25 bg-gold-400/[0.08] text-gold-400">
                <TrophyIcon className="size-5" />
              </div>
              <p className="mt-3 font-display text-xl font-bold uppercase tracking-wide text-white">
                No points on the board yet
              </p>
              <p className="mx-auto mt-1 max-w-sm text-xs leading-relaxed text-slate-400">
                The table opens as soon as a completed over with predictions is
                scored in backend state.
              </p>
            </div>
          ) : (
            <div className="-mx-1 mt-4 overflow-x-auto px-1 pb-1">
              <table className="w-full min-w-[540px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Prediction leaderboard ranked by total points
                </caption>
                <thead>
                  <tr className="border-b border-white/[0.08] text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                    <th scope="col" className="px-2 py-2">
                      Rank
                    </th>
                    <th scope="col" className="px-2 py-2">
                      Fan
                    </th>
                    <th scope="col" className="px-2 py-2 text-right">
                      Points
                    </th>
                    <th scope="col" className="px-2 py-2 text-right">
                      Made
                    </th>
                    <th scope="col" className="px-2 py-2 text-right">
                      Correct
                    </th>
                    <th scope="col" className="px-2 py-2 text-right">
                      Exact
                    </th>
                    <th scope="col" className="px-2 py-2 text-right">
                      Accuracy
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => {
                    const isCurrent = currentUser?.user_id === entry.user_id;
                    return (
                      <tr
                        key={entry.user_id}
                        data-current-user={isCurrent ? "true" : undefined}
                        className={cn(
                          "border-b border-white/[0.05] transition-colors last:border-b-0",
                          isCurrent
                            ? "bg-buzz-400/[0.07]"
                            : "hover:bg-white/[0.025]",
                        )}
                      >
                        <td className="px-2 py-2.5">
                          <RankBadge rank={entry.rank} />
                        </td>
                        <td className="max-w-[10rem] px-2 py-2.5">
                          <span className="flex items-center gap-2">
                            <span className="truncate font-semibold text-white">
                              {entry.name}
                            </span>
                            {isCurrent && (
                              <span className="shrink-0 rounded-full border border-buzz-400/35 bg-buzz-400/10 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.12em] text-buzz-300">
                                You
                              </span>
                            )}
                          </span>
                        </td>
                        <td className="px-2 py-2.5 text-right font-mono font-bold text-buzz-300">
                          {entry.total_points}
                        </td>
                        <td className="px-2 py-2.5 text-right font-mono text-slate-300">
                          {entry.predictions_made}
                        </td>
                        <td className="px-2 py-2.5 text-right font-mono text-slate-300">
                          {entry.correct_predictions}
                        </td>
                        <td className="px-2 py-2.5 text-right font-mono text-slate-300">
                          {entry.exact_predictions}
                        </td>
                        <td className="px-2 py-2.5 text-right font-mono text-slate-200">
                          {formatAccuracy(entry.accuracy)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3 flex items-center justify-between gap-2 text-[10px] text-slate-500">
            <span>Persisted scores only · updates live when overs complete</span>
            {isFetching && <span>Updating…</span>}
          </p>
        </>
      )}
    </Card>
  );
}
