import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { LeaderboardPanel } from "../components/matches/LeaderboardPanel";
import { MatchSelector } from "../components/matches/MatchSelector";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState } from "../components/ui/EmptyState";
import { BallIcon } from "../components/ui/icons";
import { useMatches } from "../hooks/useMatches";
import { usePageTitle } from "../hooks/usePageTitle";
import { getErrorMessage } from "../services/api";
import { engagementApi } from "../services/engagement";
import { useAuthStore } from "../store/authStore";

export function LeaderboardPage() {
  usePageTitle("Leaderboard");
  const token = useAuthStore((state) => state.token);
  const queryClient = useQueryClient();
  const matchesQuery = useMatches();
  const matches = matchesQuery.data ?? [];
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const selectedMatch =
    matches.find((match) => match.id === selectedId) ??
    matches.find((match) => match.status.trim().toLowerCase() === "live") ??
    matches[0] ??
    null;
  const matchId = selectedMatch?.id ?? "";

  const leaderboardQuery = useQuery({
    queryKey: ["leaderboard", matchId, token ?? "anon"],
    queryFn: ({ signal }) => engagementApi.leaderboard(matchId, signal),
    enabled: Boolean(matchId),
    retry: false,
    refetchInterval: matchId ? 15_000 : false,
  });

  function refreshLeaderboard() {
    if (!matchId) return;
    void queryClient.invalidateQueries({ queryKey: ["leaderboard", matchId] });
  }

  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 sm:py-12 lg:px-8">
      <div className="max-w-2xl">
        <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-gold-400">
          Fan standings
        </p>
        <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
          Leaderboard
        </h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
          Every settled over reshapes the table. See who is reading the match
          best.
        </p>
      </div>

      <div className="mt-8">
        {matchesQuery.isPending ? (
          <Card className="p-6">
            <div className="animate-shimmer h-5 w-32 rounded-full" />
            <div className="animate-shimmer mt-4 h-11 w-full max-w-md rounded-lg" />
            <p className="mt-4 text-xs text-slate-400">Loading matches…</p>
          </Card>
        ) : matchesQuery.isError && !matchesQuery.data ? (
          <ErrorState
            title="Could not load matches"
            message={getErrorMessage(matchesQuery.error)}
            onRetry={() => void matchesQuery.refetch()}
          />
        ) : matches.length === 0 ? (
          <EmptyState
            icon={<BallIcon className="size-7" />}
            title="No matches available right now"
            description="The leaderboard opens as soon as a match is available."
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
          <div className="space-y-6">
            <MatchSelector
              matches={matches}
              value={matchId}
              onChange={setSelectedId}
            />
            <LeaderboardPanel
              data={leaderboardQuery.data}
              isLoading={leaderboardQuery.isLoading}
              isFetching={leaderboardQuery.isFetching}
              error={
                leaderboardQuery.isError ? leaderboardQuery.error : null
              }
              isAuthenticated={Boolean(token)}
              onRefresh={refreshLeaderboard}
            />
          </div>
        )}
      </div>
    </section>
  );
}
