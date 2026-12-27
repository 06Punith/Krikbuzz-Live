import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { MatchSelector } from "../components/matches/MatchSelector";
import { PredictionPanel } from "../components/matches/PredictionPanel";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState } from "../components/ui/EmptyState";
import { ArrowRightIcon, BallIcon, TargetIcon, TrophyIcon } from "../components/ui/icons";
import { useMatches } from "../hooks/useMatches";
import { usePageTitle } from "../hooks/usePageTitle";
import { getErrorMessage } from "../services/api";
import { engagementApi } from "../services/engagement";
import { useAuthStore } from "../store/authStore";
import type {
  PredictionItem,
  PredictionRequest,
  PredictionStateResponse,
} from "../types/api";

const SCORING_RULES = [
  {
    title: "Exact bucket",
    points: "10 pts",
    detail: "Call the exact run range for the over.",
  },
  {
    title: "Adjacent bucket",
    points: "3 pts",
    detail: "Land one bucket away from the actual total.",
  },
  {
    title: "Missed",
    points: "0 pts",
    detail: "No points if the over lands further away.",
  },
];

export function PredictionsPage() {
  usePageTitle("Predictions");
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

  const predictionsQuery = useQuery({
    queryKey: ["predictions", matchId, token],
    queryFn: ({ signal }) => engagementApi.predictions(matchId, signal),
    enabled: Boolean(matchId && token),
    retry: false,
    refetchInterval: matchId && token ? 15_000 : false,
  });

  function refreshPredictions() {
    if (!matchId || !token) return;
    void queryClient.invalidateQueries({ queryKey: ["predictions", matchId] });
  }

  async function submitPrediction(
    input: PredictionRequest,
  ): Promise<PredictionItem> {
    if (!matchId) throw new Error("No match is selected.");
    const item = await engagementApi.submitPrediction(matchId, input);
    queryClient.setQueryData<PredictionStateResponse>(
      ["predictions", matchId, token],
      (previous) => {
        if (!previous || previous.match_id !== matchId) return previous;
        return {
          ...previous,
          open_over_state: "submitted",
          my_prediction: item,
          history: [
            item,
            ...previous.history.filter((existing) => existing.id !== item.id),
          ],
        };
      },
    );
    void queryClient.invalidateQueries({ queryKey: ["predictions", matchId] });
    return item;
  }

  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 sm:py-12 lg:px-8">
      <div className="max-w-2xl">
        <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
          Over predictions
        </p>
        <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
          Predictions
        </h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
          Back your read of the match. Pick the run range for the next over and
          earn points every time your call lands.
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
            description="Predictions open as soon as a match is available."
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

            <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:items-start">
              <PredictionPanel
                state={predictionsQuery.data}
                isLoading={predictionsQuery.isLoading}
                isFetching={predictionsQuery.isFetching}
                error={predictionsQuery.isError ? predictionsQuery.error : null}
                isAuthenticated={Boolean(token)}
                onSubmit={submitPrediction}
                onRefresh={refreshPredictions}
              />

              <aside className="space-y-5">
                <Card className="p-5 sm:p-6">
                  <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
                    Scoring
                  </p>
                  <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
                    <TargetIcon className="size-5 text-buzz-400" />
                    How points work
                  </h2>
                  <ul className="mt-4 divide-y divide-white/[0.06]">
                    {SCORING_RULES.map((rule) => (
                      <li
                        key={rule.title}
                        className="flex items-start justify-between gap-4 py-3 first:pt-0 last:pb-0"
                      >
                        <div>
                          <p className="text-sm font-semibold text-white">
                            {rule.title}
                          </p>
                          <p className="mt-0.5 text-xs text-slate-400">
                            {rule.detail}
                          </p>
                        </div>
                        <span className="shrink-0 font-display text-xl font-bold text-buzz-300">
                          {rule.points}
                        </span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-4 border-t border-white/[0.06] pt-4 text-xs leading-relaxed text-slate-400">
                    One pick per over. Your call locks when the first ball of the
                    over is bowled, and points are confirmed when the over ends.
                  </p>
                </Card>

                <Card className="p-5 sm:p-6">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-gold-400">
                        Leaderboard
                      </p>
                      <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
                        <TrophyIcon className="size-5 text-gold-400" />
                        See the standings
                      </h2>
                    </div>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-400">
                    Check where you sit against other fans after each over is
                    scored.
                  </p>
                  <Link
                    to="/leaderboard"
                    className={buttonClasses({
                      variant: "secondary",
                      size: "sm",
                      className: "mt-4",
                    })}
                  >
                    View leaderboard
                    <ArrowRightIcon className="size-4" />
                  </Link>
                </Card>
              </aside>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
