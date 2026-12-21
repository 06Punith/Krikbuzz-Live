import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { authApi } from "../services/auth";
import { useAuthStore } from "../store/authStore";

export function useLogout() {
  const clearSession = useAuthStore((state) => state.clearSession);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [isPending, setIsPending] = useState(false);

  async function logout() {
    if (isPending) return;
    setIsPending(true);
    try {
      await authApi.logout();
    } catch {
      // The token may already be expired or the server unreachable. The local
      // session is still cleared; the token remains short-lived on the server.
    } finally {
      clearSession();
      queryClient.clear();
      setIsPending(false);
      navigate("/", { replace: true });
    }
  }

  return { logout, isPending };
}
