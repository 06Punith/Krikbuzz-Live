import type { AdminOverview, SimulateResponse } from "../types/api";
import { apiFetch } from "./api";

export const adminApi = {
  overview(signal?: AbortSignal): Promise<AdminOverview> {
    return apiFetch<AdminOverview>("/api/admin/overview", { signal });
  },

  simulate(matchId: string, count = 1): Promise<SimulateResponse> {
    return apiFetch<SimulateResponse>(
      `/api/matches/${encodeURIComponent(matchId)}/simulate`,
      { method: "POST", body: { count } },
    );
  },
};
