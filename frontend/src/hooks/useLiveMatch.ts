import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, getErrorMessage } from "../services/api";
import { matchesApi } from "../services/matches";
import type {
  BallItem,
  ChatMessageItem,
  CommentaryItem,
  InningsSummaryItem,
  MatchDetail,
  MatchScorecard,
} from "../types/api";
import type {
  BallEvent,
  ConnectionStatus,
  DeliveryView,
  LiveInnings,
} from "../types/realtime";
import {
  INITIAL_BALL_WINDOW,
  applyBallEventToInnings,
  currentInningsFromScorecard,
  deliveryFromBallEvent,
  deliveryFromBallItem,
  isScorecardBehindApplied,
  isScorecardStale,
  liveInningsFromScorecard,
  mergeDeliveries,
  playerNamesFromScorecard,
  type LatestAppliedBall,
} from "../utils/liveMatch";
import { useBallReplay } from "./useBallReplay";
import { useMatchWebSocket } from "./useMatchWebSocket";

export type SyncPhase = "loading" | "ready" | "error";

const SCORECARD_RETRY_DELAY_MS = 600;
const SCORECARD_MAX_RETRIES = 3;

function namesFromBallItem(ball: BallItem): Array<[string, string]> {
  const pairs: Array<[string, string]> = [
    [ball.batter_id, ball.batter_name],
    [ball.non_striker_id, ball.non_striker_name],
    [ball.bowler_id, ball.bowler_name],
  ];
  if (ball.dismissed_batter_id !== null && ball.dismissed_batter_name !== null) {
    pairs.push([ball.dismissed_batter_id, ball.dismissed_batter_name]);
  }
  return pairs.filter(([, name]) => name.length > 0);
}

function applyNamesToDeliveries(
  deliveries: DeliveryView[],
  names: Record<string, string>,
): DeliveryView[] {
  let changed = false;
  const updated = deliveries.map((delivery) => {
    const batterName = names[delivery.batterId] ?? delivery.batterName;
    const nonStrikerName =
      delivery.nonStrikerId === null
        ? null
        : (names[delivery.nonStrikerId] ?? delivery.nonStrikerName);
    const bowlerName = names[delivery.bowlerId] ?? delivery.bowlerName;
    const dismissedBatterName =
      delivery.dismissedBatterId === null
        ? null
        : (names[delivery.dismissedBatterId] ??
          delivery.dismissedBatterName);
    if (
      batterName === delivery.batterName &&
      nonStrikerName === delivery.nonStrikerName &&
      bowlerName === delivery.bowlerName &&
      dismissedBatterName === delivery.dismissedBatterName
    ) {
      return delivery;
    }
    changed = true;
    return {
      ...delivery,
      batterName,
      nonStrikerName,
      bowlerName,
      dismissedBatterName,
    };
  });
  return changed ? updated : deliveries;
}

export interface UseLiveMatchOptions {
  /** Accepted live chat messages from the replay-safe WebSocket feed. */
  onChatMessage?: (message: ChatMessageItem) => void;
  /** Backend persisted new prediction scores; refresh the leaderboard. */
  onLeaderboardEvent?: () => void;
  /** Live persisted delivery applied in sequence order. */
  onLiveBall?: (event: BallEvent) => void;
  /** Lifecycle event (innings/cycle transitions) from the live feed. */
  onLifecycleEvent?: () => void;
  /** Live grounded commentary persisted by the AI worker for one ball. */
  onCommentary?: (item: CommentaryItem) => void;
  /** Live grounded innings summary persisted when an innings completes. */
  onInningsSummary?: (item: InningsSummaryItem) => void;
}

export interface UseLiveMatchResult {
  phase: SyncPhase;
  errorMessage: string | null;
  notFound: boolean;
  retry: () => void;
  detail: MatchDetail | null;
  scorecard: MatchScorecard | null;
  innings: LiveInnings | null;
  deliveries: DeliveryView[];
  connectionStatus: ConnectionStatus;
  reconnectAttempt: number;
  lastCloseCode: number | null;
  lastAppliedSeq: number;
  recovering: boolean;
  recoveryError: string | null;
  scorecardSyncing: boolean;
  refreshError: string | null;
}

/**
 * Match-centre orchestration:
 * 1. Initial sync: match detail (head seq), bounded latest-delivery window,
 *    and scorecard replay. Only this window enters browser memory.
 * 2. Live: `/ws` starts at the safe cursor; persisted events apply in order.
 * 3. Recovery: gaps, `stream_ready` heads and reconnects replay via REST.
 * 4. Scorecard refresh on lifecycle/innings/cycle/recovery changes, guarded
 *    against stale responses rolling live values backwards.
 */
export function useLiveMatch(
  matchId: string,
  options: UseLiveMatchOptions = {},
): UseLiveMatchResult {
  const optionsRef = useRef(options);
  optionsRef.current = options;
  const [phase, setPhase] = useState<SyncPhase>("loading");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [detail, setDetail] = useState<MatchDetail | null>(null);
  const [scorecard, setScorecard] = useState<MatchScorecard | null>(null);
  const [innings, setInnings] = useState<LiveInnings | null>(null);
  const [deliveries, setDeliveries] = useState<DeliveryView[]>([]);
  const [initialSeq, setInitialSeq] = useState<number | null>(null);
  const [scorecardSyncing, setScorecardSyncing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const mountedRef = useRef(false);
  const matchIdRef = useRef(matchId);
  matchIdRef.current = matchId;
  const generationRef = useRef(0);
  const cycleIdRef = useRef<string | null>(null);
  const inningsRef = useRef<LiveInnings | null>(null);
  const namesRef = useRef<Record<string, string>>({});
  const snapshotSeqsRef = useRef<Map<string, number>>(new Map());
  const appliedSeqsRef = useRef<Map<string, number>>(new Map());
  const latestAppliedRef = useRef<LatestAppliedBall | null>(null);

  // Highest applied sequence per innings, updated for live AND replayed balls
  // so a scorecard response that predates either is rejected as stale.
  const trackAppliedSeq = useCallback((inningsId: string, seq: number) => {
    const applied = appliedSeqsRef.current;
    if ((applied.get(inningsId) ?? 0) < seq) applied.set(inningsId, seq);
  }, []);

  // `seq` is globally monotonic, so the staleness guard must never move
  // backwards: a replay started below the scorecard snapshot still applies
  // lower seqs after a higher one was already reflected on screen.
  const trackLatestApplied = useCallback((candidate: LatestAppliedBall) => {
    const current = latestAppliedRef.current;
    if (current === null || candidate.seq >= current.seq) {
      latestAppliedRef.current = candidate;
    }
  }, []);

  const refreshAbortRef = useRef<AbortController | null>(null);
  const refreshInFlightRef = useRef(false);
  const refreshQueuedRef = useRef(false);
  const refreshRetryTimerRef = useRef<number | null>(null);
  const refreshRetriesRef = useRef(0);
  const refreshRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      refreshAbortRef.current?.abort();
      refreshAbortRef.current = null;
      if (refreshRetryTimerRef.current !== null) {
        window.clearTimeout(refreshRetryTimerRef.current);
        refreshRetryTimerRef.current = null;
      }
    };
  }, []);

  const refreshScorecard = useCallback(() => {
    if (!mountedRef.current) return;
    const currentMatchId = matchIdRef.current;
    if (currentMatchId === "") return;
    if (refreshInFlightRef.current) {
      refreshQueuedRef.current = true;
      return;
    }

    const generation = generationRef.current;
    const controller = new AbortController();
    refreshAbortRef.current = controller;
    refreshInFlightRef.current = true;
    setScorecardSyncing(true);

    matchesApi
      .scorecard(currentMatchId, controller.signal)
      .then((next) => {
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          generation !== generationRef.current ||
          next.match_id !== currentMatchId
        ) {
          return;
        }

        const mergedNames = playerNamesFromScorecard(
          next,
          namesRef.current,
        );
        namesRef.current = mergedNames;
        setDeliveries((prev) => applyNamesToDeliveries(prev, mergedNames));

        for (const item of next.innings) {
          if (item.last_seq !== null) {
            const existing =
              snapshotSeqsRef.current.get(item.innings_id) ?? 0;
            snapshotSeqsRef.current.set(
              item.innings_id,
              Math.max(existing, item.last_seq),
            );
          }
        }

        if (
          isScorecardStale(next, latestAppliedRef.current) ||
          isScorecardBehindApplied(next, appliedSeqsRef.current)
        ) {
          // Another live event landed after this query started. Keep live
          // values and retry a bounded number of times for new innings/cycle.
          refreshRetriesRef.current += 1;
          if (
            refreshRetriesRef.current <= SCORECARD_MAX_RETRIES &&
            refreshRetryTimerRef.current === null
          ) {
            refreshRetryTimerRef.current = window.setTimeout(() => {
              refreshRetryTimerRef.current = null;
              refreshRef.current?.();
            }, SCORECARD_RETRY_DELAY_MS);
          } else {
            setRefreshError(
              "The scorecard is still behind live deliveries. Live values are kept and the scorecard will be retried on the next update.",
            );
          }
          return;
        }

        refreshRetriesRef.current = 0;
        if (refreshRetryTimerRef.current !== null) {
          window.clearTimeout(refreshRetryTimerRef.current);
          refreshRetryTimerRef.current = null;
        }
        setRefreshError(null);
        cycleIdRef.current = next.cycle_id;
        setScorecard(next);
        for (const item of next.innings) {
          if (item.last_seq !== null) trackAppliedSeq(item.innings_id, item.last_seq);
        }
        const current = currentInningsFromScorecard(next);
        const nextInnings = current
          ? liveInningsFromScorecard(current)
          : null;
        inningsRef.current = nextInnings;
        setInnings(nextInnings);
        if (current && current.last_seq !== null) {
          trackLatestApplied({
            seq: current.last_seq,
            cycleId: next.cycle_id,
            cycleNumber: next.cycle_number,
            inningsId: current.innings_id,
            inningsNumber: current.innings_number,
          });
        }
      })
      .catch((error: unknown) => {
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          generation !== generationRef.current
        ) {
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        // No cycle exists yet before the simulator starts its first innings.
        if (error instanceof ApiError && error.status === 404) {
          return;
        }
        setRefreshError(getErrorMessage(error));
      })
      .finally(() => {
        if (refreshAbortRef.current !== controller) return;
        refreshAbortRef.current = null;
        refreshInFlightRef.current = false;
        if (!mountedRef.current || generation !== generationRef.current) {
          return;
        }
        setScorecardSyncing(false);
        if (refreshQueuedRef.current) {
          refreshQueuedRef.current = false;
          refreshRef.current?.();
        }
      });
  }, [trackAppliedSeq, trackLatestApplied]);
  refreshRef.current = refreshScorecard;

  useEffect(() => {
    const currentMatchId = matchId;
    const generation = generationRef.current + 1;
    generationRef.current = generation;
    const controller = new AbortController();
    let cancelled = false;

    refreshAbortRef.current?.abort();
    refreshAbortRef.current = null;
    refreshInFlightRef.current = false;
    refreshQueuedRef.current = false;
    refreshRetriesRef.current = 0;
    if (refreshRetryTimerRef.current !== null) {
      window.clearTimeout(refreshRetryTimerRef.current);
      refreshRetryTimerRef.current = null;
    }
    cycleIdRef.current = null;
    inningsRef.current = null;
    namesRef.current = {};
    snapshotSeqsRef.current = new Map();
    appliedSeqsRef.current = new Map();
    latestAppliedRef.current = null;

    setPhase("loading");
    setErrorMessage(null);
    setNotFound(false);
    setDetail(null);
    setScorecard(null);
    setInnings(null);
    setDeliveries([]);
    setInitialSeq(null);
    setScorecardSyncing(false);
    setRefreshError(null);

    async function loadInitial() {
      if (currentMatchId === "") {
        setNotFound(true);
        setErrorMessage("No match ID was provided.");
        setPhase("error");
        return;
      }
      try {
        const nextDetail = await matchesApi.detail(
          currentMatchId,
          controller.signal,
        );
        if (cancelled || controller.signal.aborted) return;
        cycleIdRef.current = nextDetail.cycle_id;
        const head =
          typeof nextDetail.last_seq === "number" ? nextDetail.last_seq : 0;
        const windowSince = Math.max(0, head - INITIAL_BALL_WINDOW);
        const ballsResponse = await matchesApi.balls(currentMatchId, {
          since: windowSince,
          signal: controller.signal,
        });
        if (cancelled || controller.signal.aborted) return;

        let nextScorecard: MatchScorecard | null = null;
        try {
          nextScorecard = await matchesApi.scorecard(
            currentMatchId,
            controller.signal,
          );
        } catch (error) {
          if (cancelled || controller.signal.aborted) return;
          if (!(error instanceof ApiError && error.status === 404)) {
            throw error;
          }
        }
        if (cancelled || controller.signal.aborted) return;

        const validBalls = ballsResponse.balls
          .filter(
            (ball) =>
              ball.match_id === currentMatchId &&
              Number.isSafeInteger(ball.seq) &&
              ball.seq > 0,
          )
          .sort((left, right) => left.seq - right.seq);

        const initialNames = nextScorecard
          ? playerNamesFromScorecard(nextScorecard)
          : {};
        namesRef.current = initialNames;
        const initialDeliveries = validBalls.map((ball) =>
          deliveryFromBallItem(ball, "initial"),
        );

        let nextLive: LiveInnings | null = null;
        let snapshotSeq: number | null = null;
        if (nextScorecard) {
          for (const item of nextScorecard.innings) {
            if (item.last_seq !== null) {
              snapshotSeqsRef.current.set(item.innings_id, item.last_seq);
              trackAppliedSeq(item.innings_id, item.last_seq);
            }
          }
          const current = currentInningsFromScorecard(nextScorecard);
          if (current) {
            nextLive = liveInningsFromScorecard(current);
            snapshotSeq = current.last_seq;
            if (current.last_seq !== null) {
              trackLatestApplied({
                seq: current.last_seq,
                cycleId: nextScorecard.cycle_id,
                cycleNumber: nextScorecard.cycle_number,
                inningsId: current.innings_id,
                inningsNumber: current.innings_number,
              });
            }
          }
        }

        const feedMax = validBalls.reduce(
          (highest, ball) => Math.max(highest, ball.seq),
          0,
        );
        let cursor = Math.max(head, feedMax);
        if (snapshotSeq !== null && snapshotSeq < cursor) {
          // The scorecard response predates the latest known delivery in the
          // window. Start replay at its snapshot so the scoreboard catches up
          // through ordered WS frames; feed merging de-duplicates by seq.
          cursor = snapshotSeq;
        }

        inningsRef.current = nextLive;
        if (nextScorecard) cycleIdRef.current = nextScorecard.cycle_id;
        setDetail(nextDetail);
        setScorecard(nextScorecard);
        setInnings(nextLive);
        setDeliveries(initialDeliveries);
        setInitialSeq(cursor);
        setPhase("ready");
      } catch (error) {
        if (cancelled || controller.signal.aborted) return;
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        if (error instanceof ApiError && error.status === 404) {
          setNotFound(true);
        }
        setErrorMessage(getErrorMessage(error));
        setPhase("error");
      }
    }

    void loadInitial();

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [matchId, reloadKey, trackAppliedSeq, trackLatestApplied]);

  const retry = useCallback(() => {
    setReloadKey((value) => value + 1);
  }, []);

  const handleLiveBall = useCallback((event: BallEvent) => {
    if (!mountedRef.current) return;
    const names = namesRef.current;
    const delivery = deliveryFromBallEvent(event, names, "live");
    setDeliveries((prev) => mergeDeliveries(prev, [delivery]));

    const latest: LatestAppliedBall = {
      seq: event.seq,
      cycleId: event.cycle_id,
      cycleNumber: event.cycle_number,
      inningsId: event.innings_id,
      inningsNumber: event.innings_number,
    };
    trackLatestApplied(latest);
    trackAppliedSeq(event.innings_id, event.seq);

    const currentInnings = inningsRef.current;
    const snapshotSeq = snapshotSeqsRef.current.get(event.innings_id);
    if (
      currentInnings === null ||
      currentInnings.inningsId !== event.innings_id
    ) {
      refreshRef.current?.();
      return;
    }

    if (snapshotSeq === undefined || event.seq > snapshotSeq) {
      const next = applyBallEventToInnings(currentInnings, event, names);
      if (next) {
        inningsRef.current = next;
        setInnings(next);
      }
    }

    const cycleChanged =
      cycleIdRef.current !== null && cycleIdRef.current !== event.cycle_id;
    const missingName = [
      event.batter_id,
      event.non_striker_id,
      event.bowler_id,
      event.dismissed_batter_id,
    ].some(
      (playerId): playerId is string =>
        playerId !== null && names[playerId] === undefined,
    );
    if (cycleChanged || missingName) {
      refreshRef.current?.();
    }
    optionsRef.current.onLiveBall?.(event);
  }, [trackAppliedSeq, trackLatestApplied]);

  const handleReplayedBall = useCallback((ball: BallItem) => {
    if (!mountedRef.current) return;
    trackAppliedSeq(ball.innings_id, ball.seq);
    const delivery = deliveryFromBallItem(ball, "replay");
    setDeliveries((prev) => mergeDeliveries(prev, [delivery]));
    const names = namesRef.current;
    let namesChanged = false;
    for (const [playerId, name] of namesFromBallItem(ball)) {
      if (names[playerId] !== name) {
        names[playerId] = name;
        namesChanged = true;
      }
    }
    if (namesChanged) {
      setDeliveries((prev) => applyNamesToDeliveries(prev, names));
    }
  }, [trackAppliedSeq]);

  const handleLifecycle = useCallback(() => {
    refreshRef.current?.();
    optionsRef.current.onLifecycleEvent?.();
  }, []);

  const handleRecoveryComplete = useCallback(() => {
    refreshRef.current?.();
  }, []);

  const {
    lastAppliedSeq,
    recovering,
    recoveryError,
    ingestEvent,
    resync,
    getLastAppliedSeq,
  } = useBallReplay({
    matchId,
    initialSeq,
    onLiveBall: handleLiveBall,
    onReplayedBall: handleReplayedBall,
    onLifecycle: handleLifecycle,
    onChatMessage: (message) => optionsRef.current.onChatMessage?.(message),
    onLeaderboardEvent: () => optionsRef.current.onLeaderboardEvent?.(),
    onCommentary: (item) => optionsRef.current.onCommentary?.(item),
    onInningsSummary: (item) => optionsRef.current.onInningsSummary?.(item),
    onRecoveryComplete: handleRecoveryComplete,
  });

  const {
    status: connectionStatus,
    attempt: reconnectAttempt,
    lastCloseCode,
  } = useMatchWebSocket({
    enabled: phase === "ready" && initialSeq !== null,
    matchId,
    getSince: getLastAppliedSeq,
    onEvent: ingestEvent,
    onInvalidFrame: resync,
  });

  return {
    phase,
    errorMessage,
    notFound,
    retry,
    detail,
    scorecard,
    innings,
    deliveries,
    connectionStatus,
    reconnectAttempt,
    lastCloseCode,
    lastAppliedSeq,
    recovering,
    recoveryError,
    scorecardSyncing,
    refreshError,
  };
}
