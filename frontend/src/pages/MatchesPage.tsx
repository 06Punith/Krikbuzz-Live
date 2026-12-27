import { Link } from "react-router-dom";

import { MatchCard } from "../components/matches/MatchCard";
import { buttonClasses } from "../components/ui/buttonStyles";
import { AlertIcon, BallIcon, RefreshIcon } from "../components/ui/icons";
import { EmptyState, ErrorState } from "../components/ui/EmptyState";
import { useMatches } from "../hooks/useMatches";
import { usePageTitle } from "../hooks/usePageTitle";
import { getErrorMessage } from "../services/api";
import type { MatchSummary } from "../types/api";

function MatchGrid({ matches }: { matches: MatchSummary[] }) {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {matches.map((match, index) => (
        <MatchCard key={match.id || `match-${index}`} match={match} />
      ))}
    </div>
  );
}

export function MatchesPage() {
  usePageTitle("Matches");
  const { data, isPending, isError, error, refetch, isFetching } = useMatches();
  const matches = data ?? [];
  const hasData = data !== undefined;

  const live = matches.filter(
    (match) => match.status.trim().toLowerCase() === "live",
  );
  const completed = matches.filter(
    (match) => match.status.trim().toLowerCase() === "completed",
  );
  const other = matches.filter((match) => {
    const status = match.status.trim().toLowerCase();
    return status !== "live" && status !== "completed";
  });

  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 sm:py-12 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-5">
        <div className="max-w-2xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Match centre
          </p>
          <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
            Matches
          </h1>
          <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
            Follow live cricket as it unfolds and catch up on completed matches.
          </p>
        </div>
        <div
          className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-slate-400"
          aria-live="polite"
        >
          <span
            className={`size-1.5 rounded-full ${
              isError
                ? "bg-flare-500"
                : isFetching
                  ? "animate-pulse bg-buzz-400"
                  : "bg-slate-600"
            }`}
            aria-hidden="true"
          />
          {isPending
            ? "Loading matches…"
            : isError
              ? hasData
                ? "Showing last known scores"
                : "Matches unavailable"
              : isFetching
                ? "Updating matches…"
                : "Scores update automatically"}
        </div>
      </div>

      <div className="mt-8">
        {isPending ? (
          <div
            className="grid gap-4 md:grid-cols-2 xl:grid-cols-3"
            role="status"
            aria-label="Loading matches"
          >
            {[0, 1, 2].map((index) => (
              <div
                key={index}
                className="rounded-xl border border-white/[0.06] bg-ink-850/60 p-5"
              >
                <div className="animate-shimmer h-5 w-24 rounded-full" />
                <div className="animate-shimmer mt-4 h-7 w-3/4 rounded-lg" />
                <div className="animate-shimmer mt-4 h-12 w-full rounded-xl" />
                <div className="animate-shimmer mt-3 h-12 w-full rounded-xl" />
              </div>
            ))}
            <span className="sr-only">Loading matches…</span>
          </div>
        ) : isError && !hasData ? (
          <ErrorState
            title="Could not load matches"
            message={getErrorMessage(error)}
            onRetry={() => void refetch()}
          />
        ) : matches.length === 0 ? (
          <EmptyState
            icon={<BallIcon className="size-7" />}
            title="No matches available right now"
            description="Check back soon for the next fixture."
            action={
              <Link
                to="/"
                className={buttonClasses({ variant: "secondary", size: "md" })}
              >
                Back to home
              </Link>
            }
          />
        ) : (
          <div className="space-y-10">
            {isError && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-flare-500/25 bg-flare-500/[0.08] px-4 py-3 text-sm text-slate-200"
              >
                <span className="flex min-w-0 items-start gap-2">
                  <AlertIcon className="mt-0.5 size-4 shrink-0 text-flare-400" />
                  <span className="min-w-0 break-words">
                    Could not refresh matches. Showing the last known scores.{" "}
                    {getErrorMessage(error)}
                  </span>
                </span>
                <button
                  type="button"
                  onClick={() => void refetch()}
                  className={buttonClasses({ variant: "secondary", size: "sm" })}
                >
                  <RefreshIcon className="size-4" />
                  Try again
                </button>
              </div>
            )}

            {live.length > 0 && (
              <div>
                <div className="mb-4 flex items-center gap-2.5">
                  <span
                    className="size-2 animate-pulse rounded-full bg-flare-500"
                    aria-hidden="true"
                  />
                  <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                    Live now
                  </h2>
                </div>
                <MatchGrid matches={live} />
              </div>
            )}

            {live.length === 0 && (
              <p className="rounded-xl border border-dashed border-white/10 bg-ink-900/40 px-4 py-4 text-sm text-slate-400">
                No matches are live right now.
              </p>
            )}

            {completed.length > 0 && (
              <div>
                <h2 className="mb-4 font-display text-2xl font-bold uppercase tracking-wide text-white">
                  Completed
                </h2>
                <MatchGrid matches={completed} />
              </div>
            )}

            {other.length > 0 && (
              <div>
                <h2 className="mb-4 font-display text-2xl font-bold uppercase tracking-wide text-white">
                  More matches
                </h2>
                <MatchGrid matches={other} />
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
