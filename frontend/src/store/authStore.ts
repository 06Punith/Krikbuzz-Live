import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

import type { AuthResponse, AuthUser } from "../types/api";

export interface AuthState {
  token: string | null;
  user: AuthUser | null;
  setSession: (session: Pick<AuthResponse, "token" | "user">) => void;
  setUser: (user: AuthUser) => void;
  clearSession: () => void;
}

/**
 * Persisted session (token + public profile). The token is validated and the
 * role is reloaded from the API on refresh; UI role checks are never trusted
 * as authorization — FastAPI enforces every admin action.
 */
export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      setSession: ({ token, user }) => set({ token, user }),
      setUser: (user) => set({ user }),
      clearSession: () => set({ token: null, user: null }),
    }),
    {
      name: "krikbuzz.auth.v1",
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({ token: state.token, user: state.user }),
    },
  ),
);
