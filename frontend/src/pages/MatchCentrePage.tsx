import { useEffect, useState, type KeyboardEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { AskMatchPanel } from "../components/matches/AskMatchPanel";
import { BallByBallFeed } from "../components/matches/BallByBallFeed";
import { ChatPanel } from "../components/matches/ChatPanel";
import { CommentaryFeed } from "../components/matches/CommentaryFeed";
import { InningsSummaryPanel } from "../components/matches/InningsSummaryPanel";
import { LeaderboardPanel } from "../components/matches/LeaderboardPanel";
import { LiveConnectionIndicator } from "../components/matches/LiveConnectionIndicator";
import { LiveScoreboard } from "../components/matches/LiveScoreboard";
import { MatchStatsPanel } from "../components/matches/MatchStatsPanel";
import { PredictionPanel } from "../components/matches/PredictionPanel";
import { RecentDeliveries } from "../components/matches/RecentDeliveries";
import { ScorecardPanel } from "../components/matches/ScorecardPanel";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState } from "../components/ui/EmptyState";
import { ArrowRightIcon, BallIcon } from "../components/ui/icons";
import { useLiveMatch } from "../hooks/useLiveMatch";
import { useMatchEngagement } from "../hooks/useMatchEngagement";
import { usePageTitle } from "../hooks/usePageTitle";
import { useAuthStore } from "../store/authStore";
import { cn } from "../utils/cn";

type MatchTab = "overview" | "scorecard" | "commentary" | "stats";

const TABS: Array<{ id: MatchTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "scorecard", label: "Scorecard" },
  { id: "commentary", label: "Commentary" },
  { id: "stats", label: "Stats" },
];

function MatchCentreSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading match centre"
      className="space-y-5"
    >
      <div className="rounded-xl border border-white/[0.07] bg-ink-900/70 p-5">
        <div className="animate-shimmer h-5 w-40 rounded-full" />
        <div className="animate-shimmer mt-3 h-3 w-72 max-w-full rounded-full" />
      </div>
      <Card className="p-5 sm:p-7">
        <div className="animate-shimmer h-5 w-28 rounded-full" />
        <div className="animate-shimmer mt-3 h-10 w-72 max-w-full rounded-xl" />
        <div className="mt-5 grid gap-3 sm:grid-cols-2">
          <div className="animate-shimmer h-20 rounded-xl" />
          <div className="animate-shimmer h-20 rounded-xl" />
        </div>
        <div className="animate-shimmer mt-5 h-48 rounded-2xl" />
      </Card>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,0.7fr)]">
        <div className="animate-shimmer h-72 rounded-2xl" />
        <div className="animate-shimmer h-72 rounded-2xl" />
      </div>
      <span className="sr-only">Loading match centre…</span>
    </div>
  );
}

export function MatchCentrePage() {
  const params = useParams<{ matchId: string }>();
  const matchId = params.matchId ?? "";
  const token = useAuthStore((state) => state.token);
  const [activeTab, setActiveTab] = useState<MatchTab>("overview");
  const engagement = useMatchEngagement(matchId, token);
  const {
    predictionsQuery,
    submitPrediction,
    refreshPredictions,
    leaderboardQuery,
    refreshLeaderboard,
    chat,
    commentary,
    summaries,
    askMatch,
    liveHandlers,
  } = engagement;
  const live = useLiveMatch(matchId, {
    onChatMessage: liveHandlers.onChatMessage,
    onLeaderboardEvent: liveHandlers.onLeaderboardEvent,
    onLiveBall: liveHandlers.onLiveBall,
    onLifecycleEvent: liveHandlers.onLifecycleEvent,
    onCommentary: liveHandlers.onCommentary,
    onInningsSummary: liveHandlers.onInningsSummary,
  });
  const { onRealtimeLive } = liveHandlers;
  useEffect(() => {
    // Every transition to live (including reconnects) catches up on chat
    // history, leaderboard scores and the open prediction over from REST.
    if (live.connectionStatus === "live") onRealtimeLive();
  }, [live.connectionStatus, onRealtimeLive]);
  useEffect(() => {
    setActiveTab("overview");
  }, [matchId]);
  usePageTitle(
    live.detail ? `${live.detail.name} · Match centre` : "Match centre",
  );

  function handleTabKeyDown(
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") {
      nextIndex = (index + 1) % TABS.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (index - 1 + TABS.length) % TABS.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = TABS.length - 1;
    }
    if (nextIndex === null) return;
    event.preventDefault();
    const nextTab = TABS[nextIndex];
    if (!nextTab) return;
    setActiveTab(nextTab.id);
    document.getElementById(`match-tab-${nextTab.id}`)?.focus();
  }

  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 sm:py-10 lg:px-8">
      <Link
        to="/matches"
        className="inline-flex items-center gap-2 text-sm font-medium text-slate-400 transition-colors hover:text-buzz-300"
      >
        <span aria-hidden="true">←</span>
        All matches
      </Link>

      <div className="mt-5 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Match centre
          </p>
          <h1 className="mt-2 break-words font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
            {live.detail?.name ?? "Live cricket match"}
          </h1>
          <p className="mt-3 max-w-2xl text-sm leading-relaxed text-slate-400">
            Live scores, ball-by-ball updates, fan predictions and match-day
            conversation.
          </p>
        </div>
      </div>

      <div className="mt-7">
        {live.phase === "loading" ? (
          <MatchCentreSkeleton />
        ) : live.phase === "error" ? (
          live.notFound ? (
            <EmptyState
              icon={<BallIcon className="size-7" />}
              title="Match not found"
              description="That match does not exist or is no longer available."
              action={
                <Link to="/" className={buttonClasses({ variant: "secondary" })}>
                  Back to live matches
                  <ArrowRightIcon className="size-4" />
                </Link>
              }
            />
          ) : (
            <ErrorState
              title="Could not load match centre"
              message={
                live.errorMessage ?? "The match centre could not be loaded."
              }
              onRetry={live.retry}
            />
          )
        ) : live.detail ? (
          <div className="space-y-5">
            <LiveConnectionIndicator
              status={live.connectionStatus}
              attempt={live.reconnectAttempt}
              lastCloseCode={live.lastCloseCode}
              lastAppliedSeq={live.lastAppliedSeq}
              recovering={live.recovering}
              recoveryError={live.recoveryError}
              scorecardSyncing={live.scorecardSyncing}
              refreshError={live.refreshError}
            />

            <div
              role="tablist"
              aria-label="Match centre sections"
              className="grid grid-cols-2 gap-1 rounded-xl border border-white/[0.07] bg-ink-900/70 p-1 sm:flex"
            >
              {TABS.map((tab, index) => {
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    id={`match-tab-${tab.id}`}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls={`match-panel-${tab.id}`}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => setActiveTab(tab.id)}
                    onKeyDown={(event) => handleTabKeyDown(event, index)}
                    className={cn(
                      "flex-1 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-buzz-400",
                      selected
                        ? "bg-white/[0.08] text-white"
                        : "text-slate-400 hover:bg-white/[0.04] hover:text-white",
                    )}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div
              id={`match-panel-${activeTab}`}
              role="tabpanel"
              aria-labelledby={`match-tab-${activeTab}`}
              className="space-y-5"
            >
              {activeTab === "overview" && (
                <>
                  <LiveScoreboard
                    detail={live.detail}
                    scorecard={live.scorecard}
                    innings={live.innings}
                    deliveries={live.deliveries}
                  />

                  <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:items-start">
                    <PredictionPanel
                      state={predictionsQuery.data}
                      isLoading={predictionsQuery.isLoading}
                      isFetching={predictionsQuery.isFetching}
                      error={
                        predictionsQuery.isError ? predictionsQuery.error : null
                      }
                      isAuthenticated={Boolean(token)}
                      onSubmit={submitPrediction}
                      onRefresh={refreshPredictions}
                    />
                    <LeaderboardPanel
                      data={leaderboardQuery.data}
                      isLoading={leaderboardQuery.isLoading}
                      isFetching={leaderboardQuery.isFetching}
                      error={
                        leaderboardQuery.isError
                          ? leaderboardQuery.error
                          : null
                      }
                      isAuthenticated={Boolean(token)}
                      onRefresh={refreshLeaderboard}
                    />
                  </div>

                  <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:items-start">
                    <CommentaryFeed
                      items={commentary.items}
                      loading={commentary.loading}
                      error={commentary.error}
                      onRetry={commentary.retry}
                    />
                    <AskMatchPanel
                      isAuthenticated={Boolean(token)}
                      onAsk={askMatch}
                    />
                  </div>

                  <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,0.7fr)] lg:items-start">
                    <div className="min-w-0 space-y-5">
                      <BallByBallFeed
                        deliveries={live.deliveries}
                        innings={live.innings}
                        scorecardSyncing={live.scorecardSyncing}
                      />
                      <ChatPanel
                        messages={chat.messages}
                        hasMore={chat.hasMore}
                        initialLoading={chat.initialLoading}
                        olderLoading={chat.olderLoading}
                        error={chat.error}
                        onRetry={chat.retry}
                        onLoadOlder={chat.loadOlder}
                        onSend={chat.sendMessage}
                        connectionStatus={live.connectionStatus}
                        isAuthenticated={Boolean(token)}
                      />
                    </div>

                    <aside className="min-w-0 space-y-5">
                      <RecentDeliveries
                        deliveries={live.deliveries}
                        innings={live.innings}
                      />
                      <InningsSummaryPanel
                        items={summaries.items}
                        loading={summaries.loading}
                        error={summaries.error}
                        onRetry={summaries.retry}
                      />
                    </aside>
                  </div>
                </>
              )}

              {activeTab === "scorecard" && (
                <ScorecardPanel
                  scorecard={live.scorecard}
                  syncing={live.scorecardSyncing}
                  refreshError={live.refreshError}
                />
              )}

              {activeTab === "commentary" && (
                <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:items-start">
                  <CommentaryFeed
                    items={commentary.items}
                    loading={commentary.loading}
                    error={commentary.error}
                    onRetry={commentary.retry}
                  />
                  <InningsSummaryPanel
                    items={summaries.items}
                    loading={summaries.loading}
                    error={summaries.error}
                    onRetry={summaries.retry}
                  />
                </div>
              )}

              {activeTab === "stats" && <MatchStatsPanel matchId={matchId} />}
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
