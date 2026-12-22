import type {
  ChatHistoryResponse,
  ChatMessageInput,
  ChatMessageItem,
  LeaderboardResponse,
  PredictionItem,
  PredictionRequest,
  PredictionStateResponse,
} from "../types/api";
import { apiFetch } from "./api";

function matchPath(matchId: string): string {
  return `/api/matches/${encodeURIComponent(matchId)}`;
}

export interface ChatHistoryOptions {
  limit?: number;
  before?: string;
  after?: string;
  signal?: AbortSignal;
}

export const engagementApi = {
  predictions(
    matchId: string,
    signal?: AbortSignal,
  ): Promise<PredictionStateResponse> {
    return apiFetch<PredictionStateResponse>(
      `${matchPath(matchId)}/predictions`,
      { signal },
    );
  },

  submitPrediction(
    matchId: string,
    input: PredictionRequest,
    signal?: AbortSignal,
  ): Promise<PredictionItem> {
    return apiFetch<PredictionItem>(`${matchPath(matchId)}/predictions`, {
      method: "POST",
      body: input,
      signal,
    });
  },

  /**
   * Public board. When a stored token exists apiFetch attaches it so the
   * backend can include `current_user` even outside a requested page.
   */
  leaderboard(
    matchId: string,
    signal?: AbortSignal,
  ): Promise<LeaderboardResponse> {
    return apiFetch<LeaderboardResponse>(
      `${matchPath(matchId)}/leaderboard`,
      { signal },
    );
  },

  chatHistory(
    matchId: string,
    options: ChatHistoryOptions = {},
  ): Promise<ChatHistoryResponse> {
    const params = new URLSearchParams();
    if (options.limit !== undefined) params.set("limit", String(options.limit));
    if (options.before !== undefined) params.set("before", options.before);
    if (options.after !== undefined) params.set("after", options.after);
    const query = params.toString();
    return apiFetch<ChatHistoryResponse>(
      `${matchPath(matchId)}/chat${query ? `?${query}` : ""}`,
      // History is public; sending an expired session here must not clear it.
      { auth: false, signal: options.signal },
    );
  },

  sendChatMessage(
    matchId: string,
    input: ChatMessageInput,
    signal?: AbortSignal,
  ): Promise<ChatMessageItem> {
    return apiFetch<ChatMessageItem>(`${matchPath(matchId)}/chat`, {
      method: "POST",
      body: input,
      signal,
    });
  },
};
