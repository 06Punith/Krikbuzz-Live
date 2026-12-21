import { Link } from "react-router-dom";

import { useMatches } from "../../hooks/useMatches";
import { getErrorMessage } from "../../services/api";
import { buttonClasses } from "../ui/buttonStyles";
import { BallIcon } from "../ui/icons";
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
          className="rounded-2xl border border-white/[0.06] bg-ink-850/60 p-5"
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

export function LiveMatchesSection() {
  const { data, isPending, isError, error, refetch, isFetching } = useMatches();

  return (
    <section
      id="live-matches"
      aria-labelledby="live-matches-title"
      className="mx-auto w-full max-w-7xl scroll-mt-24 px-4 py-16 sm:px-6 sm:py-20 lg:px-8"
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
            Every score on this page comes from the backend scorecard. Demo
            matches are simulated and always labelled.
          </p>
        </div>
        <div
          className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-slate-400"
          aria-live="polite"
        >
          <span
            className={`size-1.5 rounded-full ${isFetching ? "animate-pulse bg-buzz-400" : "bg-slate-600"}`}
            aria-hidden="true"
          />
          {isFetching ? "Checking for matches…" : "Auto-refreshing every 15s"}
        </div>
      </div>

      <div className="mt-8">
        {isPending ? (
          <MatchSkeletons />
        ) : isError ? (
          <ErrorState
            title="Could not load matches"
            message={getErrorMessage(error)}
            onRetry={() => void refetch()}
          />
        ) : data.length === 0 ? (
          <EmptyState
            icon={<BallIcon className="size-7" />}
            title="No match is live right now"
            description="The autonomous simulator publishes every delivery under match ID demo. When the next cycle starts, the live card will appear here automatically."
            action={
              <Link
                to="/signup"
                className={buttonClasses({ variant: "secondary", size: "md" })}
              >
                Create a fan profile
              </Link>
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.map((match) => (
              <MatchCard key={match.id} match={match} />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
