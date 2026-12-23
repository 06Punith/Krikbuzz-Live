import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { engagementApi } from "../services/engagement";
import { getErrorMessage } from "../services/api";
import type {
  AskResponse,
  ChatMessageItem,
  CommentaryItem,
  InningsSummaryItem,
  PredictionItem,
  PredictionRequest,
  PredictionStateResponse,
} from "../types/api";
import type { BallEvent } from "../types/realtime";
import {
  mergeCommentary,
  mergeInningsSummaries,
} from "../utils/ai";
import { mergeChatMessages } from "../utils/engagement";

const PREDICTIONS_KEY = "predictions";
const LEADERBOARD_KEY = "leaderboard";
const CHAT_PAGE_SIZE = 50;
const COMMENTARY_PAGE_SIZE = 100;
const COMMENTARY_RESYNC_LIMIT = 200;
const SUMMARY_PAGE_SIZE = 20;

/**
 * Fan engagement orchestration for the match centre:
 * - Predictions query is server-derived and enabled only while signed in.
 * - Leaderboard refreshes when the backend emits a persisted `leaderboard`
 *   WebSocket event, replacing rows atomically so entries never duplicate.
 * - Chat merges REST history, POST responses and live WS frames by message ID,
 *   re-fetches missed history when the live feed reconnects, and exposes older
 *   page loading.
 */
export function useMatchEngagement(matchId: string, token: string | null) {
  const queryClient = useQueryClient();

  const predictionsQuery = useQuery({
    queryKey: [PREDICTIONS_KEY, matchId, token],
    queryFn: ({ signal }) => engagementApi.predictions(matchId, signal),
    enabled: Boolean(matchId && token),
    retry: false,
  });

  const leaderboardQuery = useQuery({
    queryKey: [LEADERBOARD_KEY, matchId, token ?? "anon"],
    queryFn: ({ signal }) => engagementApi.leaderboard(matchId, signal),
    enabled: Boolean(matchId),
    retry: false,
  });

  const predictionsDataRef = useRef<PredictionStateResponse | null>(null);
  predictionsDataRef.current = predictionsQuery.data ?? null;

  const refreshPredictions = useCallback(() => {
    if (!matchId || !token) return;
    void queryClient.invalidateQueries({
      queryKey: [PREDICTIONS_KEY, matchId],
    });
  }, [matchId, token, queryClient]);

  const refreshLeaderboard = useCallback(() => {
    if (!matchId) return;
    void queryClient.invalidateQueries({
      queryKey: [LEADERBOARD_KEY, matchId],
    });
  }, [matchId, queryClient]);

  const submitPrediction = useCallback(
    async (input: PredictionRequest): Promise<PredictionItem> => {
      const item = await engagementApi.submitPrediction(matchId, input);
      queryClient.setQueryData<PredictionStateResponse>(
        [PREDICTIONS_KEY, matchId, token],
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
      void queryClient.invalidateQueries({
        queryKey: [PREDICTIONS_KEY, matchId],
      });
      return item;
    },
    [matchId, token, queryClient],
  );

  // ---- Chat state (history + live + POST merged by message ID) ----
  const [chatMessages, setChatMessages] = useState<ChatMessageItem[]>([]);
  const [chatHasMore, setChatHasMore] = useState(false);
  const [chatInitialLoading, setChatInitialLoading] = useState(true);
  const [chatOlderLoading, setChatOlderLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const chatGenerationRef = useRef(0);
  const chatOlderLoadingRef = useRef(false);
  chatOlderLoadingRef.current = chatOlderLoading;
  const chatMessagesRef = useRef<ChatMessageItem[]>([]);
  chatMessagesRef.current = chatMessages;

  useEffect(() => {
    chatGenerationRef.current += 1;
    const generation = chatGenerationRef.current;
    const controller = new AbortController();
    setChatMessages([]);
    setChatHasMore(false);
    setChatError(null);
    setChatOlderLoading(false);
    setChatInitialLoading(true);
    if (!matchId) {
      setChatInitialLoading(false);
      return () => controller.abort();
    }
    engagementApi
      .chatHistory(matchId, { limit: CHAT_PAGE_SIZE, signal: controller.signal })
      .then((response) => {
        if (
          generation !== chatGenerationRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        setChatMessages((previous) =>
          mergeChatMessages(
            previous.filter((message) => message.match_id === matchId),
            response.messages,
          ),
        );
        setChatHasMore(response.has_more);
        setChatError(null);
      })
      .catch((error: unknown) => {
        if (
          generation !== chatGenerationRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        setChatError(getErrorMessage(error));
      })
      .finally(() => {
        if (generation !== chatGenerationRef.current || controller.signal.aborted) {
          return;
        }
        setChatInitialLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [matchId]);

  const retryChat = useCallback(async () => {
    if (!matchId) return;
    const generation = chatGenerationRef.current;
    setChatInitialLoading(true);
    setChatError(null);
    try {
      const response = await engagementApi.chatHistory(matchId, {
        limit: CHAT_PAGE_SIZE,
      });
      if (generation !== chatGenerationRef.current) return;
      setChatMessages((previous) => mergeChatMessages(previous, response.messages));
      setChatHasMore(response.has_more);
    } catch (error) {
      if (generation !== chatGenerationRef.current) return;
      setChatError(getErrorMessage(error));
    } finally {
      if (generation === chatGenerationRef.current) {
        setChatInitialLoading(false);
      }
    }
  }, [matchId]);

  const resyncChat = useCallback(async () => {
    if (!matchId) return;
    const generation = chatGenerationRef.current;
    try {
      const response = await engagementApi.chatHistory(matchId, {
        limit: 200,
      });
      if (generation !== chatGenerationRef.current) return;
      setChatMessages((previous) => mergeChatMessages(previous, response.messages));
      setChatHasMore((previous) => previous || response.has_more);
      setChatError(null);
    } catch {
      // Reconnect resync is best-effort; existing messages stay visible and
      // the next reconnect (or manual retry) tries again.
    }
  }, [matchId]);

  const loadOlderChat = useCallback(async () => {
    if (!matchId || chatOlderLoadingRef.current) return;
    const oldest = chatMessagesRef.current[0];
    if (!oldest) return;
    const generation = chatGenerationRef.current;
    setChatOlderLoading(true);
    try {
      const response = await engagementApi.chatHistory(matchId, {
        limit: CHAT_PAGE_SIZE,
        before: oldest.created_at,
      });
      if (generation !== chatGenerationRef.current) return;
      setChatMessages((previous) => mergeChatMessages(previous, response.messages));
      setChatHasMore(response.has_more);
    } catch (error) {
      if (generation !== chatGenerationRef.current) return;
      setChatError(getErrorMessage(error));
    } finally {
      if (generation === chatGenerationRef.current) {
        setChatOlderLoading(false);
      }
    }
  }, [matchId]);

  const addLiveChatMessage = useCallback(
    (message: ChatMessageItem) => {
      if (!matchId || message.match_id !== matchId) return;
      setChatMessages((previous) => mergeChatMessages(previous, [message]));
    },
    [matchId],
  );

  const sendChatMessage = useCallback(
    async (text: string): Promise<ChatMessageItem> => {
      const message = await engagementApi.sendChatMessage(matchId, { text });
      if (message.match_id === matchId) {
        setChatMessages((previous) => mergeChatMessages(previous, [message]));
      }
      return message;
    },
    [matchId],
  );

  // ---- WebSocket-driven refreshes ----
  const onLeaderboardEvent = useCallback(() => {
    refreshLeaderboard();
    refreshPredictions();
  }, [refreshLeaderboard, refreshPredictions]);

  const onLifecycleEvent = useCallback(() => {
    refreshPredictions();
  }, [refreshPredictions]);

  const onLiveBall = useCallback(
    (event: BallEvent) => {
      if (!token) return;
      const data = predictionsDataRef.current;
      if (!data) return;
      const openOverStarted =
        data.open_over !== null &&
        data.innings_number === event.innings_number &&
        event.over_number === data.open_over;
      const inningsChanged =
        data.innings_number !== null &&
        event.innings_number !== data.innings_number;
      const cycleChanged =
        data.cycle_number !== null && event.cycle_number !== data.cycle_number;
      const overEnded = event.legal_ball_in_over === 6;
      if (openOverStarted || inningsChanged || cycleChanged || overEnded) {
        refreshPredictions();
      }
    },
    [token, refreshPredictions],
  );

  // ---- Grounded AI commentary and innings summaries (history + live) ----
  const [commentaryItems, setCommentaryItems] = useState<CommentaryItem[]>([]);
  const [commentaryLoading, setCommentaryLoading] = useState(true);
  const [commentaryError, setCommentaryError] = useState<string | null>(null);
  const commentaryGenerationRef = useRef(0);

  const [summaryItems, setSummaryItems] = useState<InningsSummaryItem[]>([]);
  const [summariesLoading, setSummariesLoading] = useState(true);
  const [summariesError, setSummariesError] = useState<string | null>(null);
  const summariesGenerationRef = useRef(0);

  useEffect(() => {
    commentaryGenerationRef.current += 1;
    const generation = commentaryGenerationRef.current;
    const controller = new AbortController();
    setCommentaryItems([]);
    setCommentaryError(null);
    setCommentaryLoading(true);
    if (!matchId) {
      setCommentaryLoading(false);
      return () => controller.abort();
    }
    engagementApi
      .commentary(matchId, {
        limit: COMMENTARY_PAGE_SIZE,
        signal: controller.signal,
      })
      .then((response) => {
        if (
          generation !== commentaryGenerationRef.current ||
          controller.signal.aborted ||
          response.match_id !== matchId
        ) {
          return;
        }
        setCommentaryItems((previous) =>
          mergeCommentary(previous, response.commentary),
        );
        setCommentaryError(null);
      })
      .catch((error: unknown) => {
        if (
          generation !== commentaryGenerationRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        setCommentaryError(getErrorMessage(error));
      })
      .finally(() => {
        if (generation !== commentaryGenerationRef.current || controller.signal.aborted) {
          return;
        }
        setCommentaryLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [matchId]);

  useEffect(() => {
    summariesGenerationRef.current += 1;
    const generation = summariesGenerationRef.current;
    const controller = new AbortController();
    setSummaryItems([]);
    setSummariesError(null);
    setSummariesLoading(true);
    if (!matchId) {
      setSummariesLoading(false);
      return () => controller.abort();
    }
    engagementApi
      .summaries(matchId, { limit: SUMMARY_PAGE_SIZE, signal: controller.signal })
      .then((response) => {
        if (
          generation !== summariesGenerationRef.current ||
          controller.signal.aborted ||
          response.match_id !== matchId
        ) {
          return;
        }
        setSummaryItems((previous) =>
          mergeInningsSummaries(previous, response.summaries),
        );
        setSummariesError(null);
      })
      .catch((error: unknown) => {
        if (
          generation !== summariesGenerationRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        setSummariesError(getErrorMessage(error));
      })
      .finally(() => {
        if (generation !== summariesGenerationRef.current || controller.signal.aborted) {
          return;
        }
        setSummariesLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [matchId]);

  const retryCommentary = useCallback(async () => {
    if (!matchId) return;
    const generation = commentaryGenerationRef.current;
    setCommentaryLoading(true);
    setCommentaryError(null);
    try {
      const response = await engagementApi.commentary(matchId, {
        limit: COMMENTARY_PAGE_SIZE,
      });
      if (generation !== commentaryGenerationRef.current) return;
      if (response.match_id === matchId) {
        setCommentaryItems((previous) =>
          mergeCommentary(previous, response.commentary),
        );
      }
    } catch (error) {
      if (generation !== commentaryGenerationRef.current) return;
      setCommentaryError(getErrorMessage(error));
    } finally {
      if (generation === commentaryGenerationRef.current) {
        setCommentaryLoading(false);
      }
    }
  }, [matchId]);

  const retrySummaries = useCallback(async () => {
    if (!matchId) return;
    const generation = summariesGenerationRef.current;
    setSummariesLoading(true);
    setSummariesError(null);
    try {
      const response = await engagementApi.summaries(matchId, {
        limit: SUMMARY_PAGE_SIZE,
      });
      if (generation !== summariesGenerationRef.current) return;
      if (response.match_id === matchId) {
        setSummaryItems((previous) =>
          mergeInningsSummaries(previous, response.summaries),
        );
      }
    } catch (error) {
      if (generation !== summariesGenerationRef.current) return;
      setSummariesError(getErrorMessage(error));
    } finally {
      if (generation === summariesGenerationRef.current) {
        setSummariesLoading(false);
      }
    }
  }, [matchId]);

  const resyncCommentary = useCallback(async () => {
    if (!matchId) return;
    const generation = commentaryGenerationRef.current;
    try {
      const response = await engagementApi.commentary(matchId, {
        limit: COMMENTARY_RESYNC_LIMIT,
      });
      if (
        generation !== commentaryGenerationRef.current ||
        response.match_id !== matchId
      ) {
        return;
      }
      setCommentaryItems((previous) =>
        mergeCommentary(previous, response.commentary),
      );
      setCommentaryError(null);
    } catch {
      // Reconnect resync is best-effort; live and existing rows stay visible.
    }
  }, [matchId]);

  const resyncSummaries = useCallback(async () => {
    if (!matchId) return;
    const generation = summariesGenerationRef.current;
    try {
      const response = await engagementApi.summaries(matchId, {
        limit: SUMMARY_PAGE_SIZE,
      });
      if (
        generation !== summariesGenerationRef.current ||
        response.match_id !== matchId
      ) {
        return;
      }
      setSummaryItems((previous) =>
        mergeInningsSummaries(previous, response.summaries),
      );
      setSummariesError(null);
    } catch {
      // Reconnect resync is best-effort; live and existing rows stay visible.
    }
  }, [matchId]);

  const addLiveCommentary = useCallback(
    (item: CommentaryItem) => {
      if (!matchId || item.match_id !== matchId) return;
      setCommentaryItems((previous) => mergeCommentary(previous, [item]));
    },
    [matchId],
  );

  const addLiveInningsSummary = useCallback(
    (item: InningsSummaryItem) => {
      if (!matchId || item.match_id !== matchId) return;
      setSummaryItems((previous) => mergeInningsSummaries(previous, [item]));
    },
    [matchId],
  );

  const askMatch = useCallback(
    (question: string, signal?: AbortSignal): Promise<AskResponse> =>
      engagementApi.askMatch(matchId, { question }, signal),
    [matchId],
  );

  const onRealtimeLive = useCallback(() => {
    void resyncChat();
    void resyncCommentary();
    void resyncSummaries();
    refreshLeaderboard();
    refreshPredictions();
  }, [
    resyncChat,
    resyncCommentary,
    resyncSummaries,
    refreshLeaderboard,
    refreshPredictions,
  ]);

  return {
    predictionsQuery,
    submitPrediction,
    refreshPredictions,
    leaderboardQuery,
    refreshLeaderboard,
    chat: {
      messages: chatMessages,
      hasMore: chatHasMore,
      initialLoading: chatInitialLoading,
      olderLoading: chatOlderLoading,
      error: chatError,
      retry: retryChat,
      loadOlder: loadOlderChat,
      sendMessage: sendChatMessage,
    },
    commentary: {
      items: commentaryItems,
      loading: commentaryLoading,
      error: commentaryError,
      retry: retryCommentary,
    },
    summaries: {
      items: summaryItems,
      loading: summariesLoading,
      error: summariesError,
      retry: retrySummaries,
    },
    askMatch,
    liveHandlers: {
      onChatMessage: addLiveChatMessage,
      onLeaderboardEvent,
      onLiveBall,
      onLifecycleEvent,
      onCommentary: addLiveCommentary,
      onInningsSummary: addLiveInningsSummary,
      onRealtimeLive,
    },
  };
}
