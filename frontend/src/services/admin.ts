import type { AdminOverview } from "../types/api";
import { apiFetch } from "./api";

export const adminApi = {
  overview(signal?: AbortSignal): Promise<AdminOverview> {
    return apiFetch<AdminOverview>("/api/admin/overview", { signal });
  },
};
