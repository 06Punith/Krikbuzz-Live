import { Link } from "react-router-dom";

import { useMatches } from "../../hooks/useMatches";
import { getErrorMessage } from "../../services/api";
import { buttonClasses } from "../ui/buttonStyles";
import { AlertIcon, BallIcon, RefreshIcon } from "../ui/icons";
import { MatchCard } from "../matches/MatchCard";
import { EmptyState, ErrorState } from "../ui/EmptyState";

function MatchSkeletons() {
  return (
    <div
      className="grid gap-4 md:grid-cols-2 xl:grid-cols-3"
      role="status"
      aria-label="Loading live matches"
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
          <div className="animate-shimmer mt-6 h-3 w-1/2 rounded-full" />
        </div>
      ))}
      <span className="sr-only">Loading matches…</span>
    </div>
  );
}

function MatchSyncNotice({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-flare-500/25 bg-flare-500/[0.08] px-4 py-3 text-sm text-slate-200"
    >
      <span className="flex min-w-0 items-start gap-2">
        <AlertIcon className="mt-0.5 size-4 shrink-0 text-flare-400" />
        <span className="min-w-0 break-words">
          Could not refresh matches. Showing the last known scores. {message}
        </span>
      </span>
      <button
        type="button"
        onClick={onRetry}
        className={buttonClasses({ variant: "secondary", size: "sm" })}
      >
        <RefreshIcon className="size-4" />
        Try again
      </button>
    </div>
  );
}

export function LiveMatchesSection() {
  const { data, isPending, isError, error, refetch, isFetching } = useMatches();
  const matches = data ?? [];
  const hasData = data !== undefined;
  const syncLabel = isError
    ? hasData
      ? "Match list sync failed · showing last scores"
      : "Match list unavailable"
    : isFetching
      ? "Syncing matches…"
      : "Realtime cards · 15s sync";

  return (
    <section
      id="live-matches"
      aria-labelledby="live-matches-title"
      className="mx-auto w-full max-w-7xl scroll-mt-24 px-4 py-14 sm:px-6 sm:py-16 lg:px-8"
    >
      <div className="flex flex-wrap items-end justify-between gap-5">
        <div className="max-w-2xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Match centre
          </p>
          <h2
            id="live-matches-title"
            className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl"
          >
            Live matches
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
            Follow the action as it unfolds. Live cards update ball by ball, and
            simulated matches are always labelled.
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
          {syncLabel}
        </div>
      </div>

      <div className="mt-7">
        {isPending ? (
          <MatchSkeletons />
        ) : isError && !hasData ? (
          <ErrorState
            title="Could not load matches"
            message={getErrorMessage(error)}
            onRetry={() => void refetch()}
          />
        ) : (
          <>
            {isError && (
              <MatchSyncNotice
                message={getErrorMessage(error)}
                onRetry={() => void refetch()}
              />
            )}
            {matches.length === 0 ? (
              <EmptyState
                icon={<BallIcon className="size-7" />}
                title="No match is live right now"
                description="The next match will appear here as soon as it begins. Check the matches page for completed games."
                action={
                  <Link
                    to="/matches"
                    className={buttonClasses({ variant: "secondary", size: "md" })}
                  >
                    Browse matches
                  </Link>
                }
              />
            ) : (
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                {matches.map((match, index) => (
                  <MatchCard key={match.id || `match-${index}`} match={match} />
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
