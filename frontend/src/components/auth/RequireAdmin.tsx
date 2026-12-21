import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { ApiError, getErrorMessage } from "../../services/api";
import { authApi } from "../../services/auth";
import { useAuthStore } from "../../store/authStore";
import { LoadingBlock } from "../ui/Card";
import { ErrorState } from "../ui/EmptyState";

/**
 * UX guard for the admin area. It re-checks the session with the API so a
 * stale persisted profile cannot reveal admin screens. Real authorization is
 * always enforced server-side on every admin endpoint.
 */
export function RequireAdmin() {
  const token = useAuthStore((state) => state.token);
  const location = useLocation();

  const me = useQuery({
    queryKey: ["auth", "me", token],
    queryFn: ({ signal }) => authApi.me(signal),
    enabled: Boolean(token),
    retry: false,
    staleTime: 30_000,
  });

  if (!token) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  if (me.isPending) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <LoadingBlock label="Verifying administrator access" />
      </div>
    );
  }

  if (me.isError) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return (
        <Navigate to="/login" replace state={{ from: location.pathname }} />
      );
    }
    return (
      <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
        <ErrorState
          message={getErrorMessage(me.error)}
          onRetry={() => void me.refetch()}
        />
      </div>
    );
  }

  if (me.data?.role !== "admin") {
    return <Navigate to="/" replace />;
  }

  return <Outlet />;
}
