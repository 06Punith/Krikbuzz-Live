import type {
  BallListResponse,
  MatchDetail,
  MatchScorecard,
  MatchStats,
  MatchSummary,
} from "../types/api";
import { apiFetch } from "./api";

export const matchesApi = {
  list(signal?: AbortSignal): Promise<MatchSummary[]> {
    return apiFetch<MatchSummary[]>("/api/matches", { auth: false, signal });
  },

  detail(matchId: string, signal?: AbortSignal): Promise<MatchDetail> {
    return apiFetch<MatchDetail>(
      `/api/matches/${encodeURIComponent(matchId)}`,
      { auth: false, signal },
    );
  },

  scorecard(matchId: string, signal?: AbortSignal): Promise<MatchScorecard> {
    return apiFetch<MatchScorecard>(
      `/api/matches/${encodeURIComponent(matchId)}/scorecard`,
      { auth: false, signal },
    );
  },

  stats(matchId: string, signal?: AbortSignal): Promise<MatchStats> {
    return apiFetch<MatchStats>(
      `/api/matches/${encodeURIComponent(matchId)}/stats`,
      { auth: false, signal },
    );
  },

  balls(
    matchId: string,
    options: { since?: number; signal?: AbortSignal } = {},
  ): Promise<BallListResponse> {
    const since = options.since ?? 0;
    return apiFetch<BallListResponse>(
      `/api/matches/${encodeURIComponent(matchId)}/balls?since=${since}`,
      { auth: false, signal: options.signal },
    );
  },
};
