import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { authApi } from "../services/auth";
import { useAuthStore } from "../store/authStore";

/**
 * Revalidates a persisted session against the API on load. The server response
 * refreshes the user's name/role; a 401 clears the local session inside
 * apiFetch. Network errors leave the stored session intact for retry.
 */
export function useSessionSync(): void {
  const token = useAuthStore((state) => state.token);
  const query = useQuery({
    queryKey: ["auth", "me", token],
    queryFn: ({ signal }) => authApi.me(signal),
    enabled: Boolean(token),
    retry: false,
    staleTime: 30_000,
  });

  useEffect(() => {
    if (token && query.data) {
      useAuthStore.getState().setUser(query.data);
    }
  }, [token, query.data]);
}
