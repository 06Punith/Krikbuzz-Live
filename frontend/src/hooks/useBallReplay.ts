import { useCallback, useEffect, useRef, useState } from "react";

import { getErrorMessage } from "../services/api";
import { matchesApi } from "../services/matches";
import { MatchReplayController } from "../services/liveReplay";
import type {
  BallItem,
  ChatMessageItem,
  CommentaryItem,
  InningsSummaryItem,
} from "../types/api";
import type {
  BallEvent,
  LifecycleEvent,
  MatchRealtimeEvent,
} from "../types/realtime";

export interface UseBallReplayOptions {
  matchId: string;
  initialSeq: number | null;
  onLiveBall: (event: BallEvent) => void;
  onReplayedBall: (ball: BallItem) => void;
  onLifecycle: (event: LifecycleEvent) => void;
  onChatMessage?: (message: ChatMessageItem) => void;
  onLeaderboardEvent?: () => void;
  onCommentary?: (item: CommentaryItem) => void;
  onInningsSummary?: (item: InningsSummaryItem) => void;
  onRecoveryComplete?: () => void;
}

export interface UseBallReplayResult {
  lastAppliedSeq: number;
  recovering: boolean;
  recoveryError: string | null;
  ingestEvent: (event: MatchRealtimeEvent) => void;
  resync: () => void;
  getLastAppliedSeq: () => number;
}

export function useBallReplay({
  matchId,
  initialSeq,
  onLiveBall,
  onReplayedBall,
  onLifecycle,
  onChatMessage,
  onLeaderboardEvent,
  onCommentary,
  onInningsSummary,
  onRecoveryComplete,
}: UseBallReplayOptions): UseBallReplayResult {
  const hooksRef = useRef({
    onLiveBall,
    onReplayedBall,
    onLifecycle,
    onChatMessage,
    onLeaderboardEvent,
    onCommentary,
    onInningsSummary,
    onRecoveryComplete,
  });
  hooksRef.current = {
    onLiveBall,
    onReplayedBall,
    onLifecycle,
    onChatMessage,
    onLeaderboardEvent,
    onCommentary,
    onInningsSummary,
    onRecoveryComplete,
  };
  const controllerRef = useRef<MatchReplayController | null>(null);
  const initialSeqRef = useRef<number | null>(initialSeq);
  initialSeqRef.current = initialSeq;
  const [lastAppliedSeq, setLastAppliedSeq] = useState(initialSeq ?? 0);
  const [recovering, setRecovering] = useState(false);
  const [recoveryError, setRecoveryError] = useState<string | null>(null);

  useEffect(() => {
    if (initialSeq === null) return;
    setLastAppliedSeq(initialSeq);
    setRecovering(false);
    setRecoveryError(null);
    const controller = new MatchReplayController(matchId, initialSeq, {
      fetchBallsAfter: async (since, signal) => {
        const response = await matchesApi.balls(matchId, { since, signal });
        return response.balls;
      },
      onLiveBall: (event) => {
        hooksRef.current.onLiveBall(event);
        setLastAppliedSeq(controller.lastAppliedSeq);
      },
      onReplayedBall: (ball) => {
        hooksRef.current.onReplayedBall(ball);
        setLastAppliedSeq(controller.lastAppliedSeq);
      },
      onLifecycle: (event) => {
        hooksRef.current.onLifecycle(event);
      },
      onChat: (message) => {
        hooksRef.current.onChatMessage?.(message);
      },
      onLeaderboard: () => {
        hooksRef.current.onLeaderboardEvent?.();
      },
      onCommentary: (item) => {
        hooksRef.current.onCommentary?.(item);
      },
      onInningsSummary: (item) => {
        hooksRef.current.onInningsSummary?.(item);
      },
      onRecoveryChange: (value) => {
        setRecovering(value);
      },
      onRecoveryError: (error) => {
        setRecoveryError(getErrorMessage(error));
      },
      onRecoveryComplete: () => {
        setRecoveryError(null);
        hooksRef.current.onRecoveryComplete?.();
      },
    });
    controllerRef.current = controller;
    return () => {
      controller.dispose();
      if (controllerRef.current === controller) controllerRef.current = null;
    };
  }, [matchId, initialSeq]);

  const ingestEvent = useCallback((event: MatchRealtimeEvent) => {
    controllerRef.current?.ingest(event);
  }, []);

  const resync = useCallback(() => {
    controllerRef.current?.resync();
  }, []);

  const getLastAppliedSeq = useCallback(() => {
    return controllerRef.current?.lastAppliedSeq ?? initialSeqRef.current ?? 0;
  }, []);

  return {
    lastAppliedSeq,
    recovering,
    recoveryError,
    ingestEvent,
    resync,
    getLastAppliedSeq,
  };
}
