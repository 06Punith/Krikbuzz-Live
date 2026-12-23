import { useEffect } from "react";
import { Link, useParams } from "react-router-dom";

import { AskMatchPanel } from "../components/matches/AskMatchPanel";
import { BallByBallFeed } from "../components/matches/BallByBallFeed";
import { ChatPanel } from "../components/matches/ChatPanel";
import { CommentaryFeed } from "../components/matches/CommentaryFeed";
import { InningsSummaryPanel } from "../components/matches/InningsSummaryPanel";
import { LeaderboardPanel } from "../components/matches/LeaderboardPanel";
import { LiveConnectionIndicator } from "../components/matches/LiveConnectionIndicator";
import { LiveScoreboard } from "../components/matches/LiveScoreboard";
import { PredictionPanel } from "../components/matches/PredictionPanel";
import { RecentDeliveries } from "../components/matches/RecentDeliveries";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState } from "../components/ui/EmptyState";
import {
  ArrowRightIcon,
  BallIcon,
  BroadcastIcon,
  ShieldIcon,
  SparkIcon,
} from "../components/ui/icons";
import { useLiveMatch } from "../hooks/useLiveMatch";
import { useMatchEngagement } from "../hooks/useMatchEngagement";
import { usePageTitle } from "../hooks/usePageTitle";
import { useAuthStore } from "../store/authStore";

function MatchCentreSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading match centre"
      className="space-y-5"
    >
      <div className="rounded-2xl border border-white/[0.08] bg-ink-900/70 p-5">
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
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,0.7fr)]">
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
  usePageTitle(
    live.detail ? `${live.detail.name} · Match centre` : "Match centre",
  );

  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 sm:py-10 lg:px-8">
      <Link
        to="/#live-matches"
        className="inline-flex items-center gap-2 text-sm font-medium text-slate-400 transition-colors hover:text-buzz-300"
      >
        <span aria-hidden="true">←</span>
        All live matches
      </Link>

      <div className="mt-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Match centre
          </p>
          <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
            {live.detail?.name ?? "Live cricket match"}
          </h1>
          <p className="mt-3 max-w-2xl text-sm leading-relaxed text-slate-400">
            Authoritative scores and ball-by-ball deliveries from PostgreSQL, streamed
            over the replay-safe WebSocket feed. No scores are calculated in the
            browser.
          </p>
        </div>
        <code className="rounded-xl border border-white/[0.08] bg-white/[0.03] px-3 py-1.5 font-mono text-xs text-buzz-300">
          /matches/{matchId || "…"}
        </code>
      </div>

      <div className="mt-7">
        {live.phase === "loading" ? (
          <MatchCentreSkeleton />
        ) : live.phase === "error" ? (
          live.notFound ? (
            <EmptyState
              icon={<BallIcon className="size-7" />}
              title="Match not found"
              description={
                live.errorMessage ??
                "That match ID does not exist on the server yet."
              }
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
              message={live.errorMessage ?? "The match centre could not be loaded."}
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

            <LiveScoreboard
              detail={live.detail}
              scorecard={live.scorecard}
              innings={live.innings}
              deliveries={live.deliveries}
            />

            <div className="grid gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:items-start">
              <PredictionPanel
                state={predictionsQuery.data}
                isLoading={predictionsQuery.isLoading}
                isFetching={predictionsQuery.isFetching}
                error={predictionsQuery.isError ? predictionsQuery.error : null}
                isAuthenticated={Boolean(token)}
                onSubmit={submitPrediction}
                onRefresh={refreshPredictions}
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

            <div className="grid gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:items-start">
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

            <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,0.7fr)] lg:items-start">
              <div className="space-y-5">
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

              <aside className="space-y-5">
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

                <Card className="p-5">
                  <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
                    How this feed works
                  </p>
                  <h2 className="mt-1 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
                    Replay-safe live data
                  </h2>
                  <ul className="mt-4 space-y-3 text-xs leading-relaxed text-slate-400">
                    <li className="flex gap-2.5">
                      <ShieldIcon className="mt-0.5 size-4 shrink-0 text-buzz-400" />
                      <span>
                        Team scores, overs, batters and the current over are shown
                        only from persisted backend state. Sequences are
                        de-duplicated and gaps replay from{" "}
                        <code className="rounded bg-white/[0.06] px-1 font-mono text-[10px] text-buzz-300">
                          /balls?since=
                        </code>
                        .
                      </span>
                    </li>
                    <li className="flex gap-2.5">
                      <BroadcastIcon className="mt-0.5 size-4 shrink-0 text-buzz-400" />
                      <span>
                        The WebSocket only distributes; reconnect uses exponential
                        backoff with jitter and never skips a persisted delivery.
                      </span>
                    </li>
                    <li className="flex gap-2.5">
                      <BallIcon className="mt-0.5 size-4 shrink-0 text-buzz-400" />
                      <span>
                        {live.detail.is_simulated
                          ? "This demo match is simulated by the autonomous backend simulator. Every score shown is still produced by the real scoring engine and stored in PostgreSQL."
                          : "Every score shown is produced by the real scoring engine and stored in PostgreSQL."}
                      </span>
                    </li>
                    <li className="flex gap-2.5">
                      <SparkIcon className="mt-0.5 size-4 shrink-0 text-buzz-400" />
                      <span>
                        Commentary, innings summaries and Ask-the-Match answers
                        are grounded in persisted match facts. Deterministic
                        fallbacks are labelled and never presented as AI output.
                      </span>
                    </li>
                  </ul>
                  <p className="mt-4 border-t border-white/[0.06] pt-3 font-mono text-[10px] text-slate-500">
                    last applied seq #{live.lastAppliedSeq}
                  </p>
                </Card>
              </aside>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
