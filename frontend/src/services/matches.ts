import type { MatchSummary } from "../types/api";
import { apiFetch } from "./api";

export const matchesApi = {
  list(signal?: AbortSignal): Promise<MatchSummary[]> {
    return apiFetch<MatchSummary[]>("/api/matches", { auth: false, signal });
  },
};
