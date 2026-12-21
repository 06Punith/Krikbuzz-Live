import type {
  AuthResponse,
  AuthUser,
  LoginInput,
  SignupInput,
} from "../types/api";
import { apiFetch } from "./api";

export const authApi = {
  signup(input: SignupInput, signal?: AbortSignal): Promise<AuthResponse> {
    return apiFetch<AuthResponse>("/api/auth/signup", {
      method: "POST",
      body: input,
      auth: false,
      signal,
    });
  },

  login(input: LoginInput, signal?: AbortSignal): Promise<AuthResponse> {
    return apiFetch<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: input,
      auth: false,
      signal,
    });
  },

  me(signal?: AbortSignal): Promise<AuthUser> {
    return apiFetch<AuthUser>("/api/auth/me", { signal });
  },

  logout(): Promise<void> {
    return apiFetch<void>("/api/auth/logout", { method: "POST" });
  },
};
