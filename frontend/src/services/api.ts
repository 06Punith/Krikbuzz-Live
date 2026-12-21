import { useAuthStore } from "../store/authStore";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: Record<string, string>;
  readonly retryAfterSeconds: number | null;

  constructor(
    status: number,
    message: string,
    options: {
      fieldErrors?: Record<string, string>;
      retryAfterSeconds?: number | null;
    } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = options.fieldErrors ?? {};
    this.retryAfterSeconds = options.retryAfterSeconds ?? null;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

interface ValidationIssue {
  loc?: Array<string | number>;
  msg?: string;
}

function cleanValidationMessage(message: string): string {
  return message.replace(/^Value error,\s*/i, "").trim();
}

function parseErrorPayload(payload: unknown): {
  detail: string;
  fieldErrors: Record<string, string>;
} {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") {
      return { detail, fieldErrors: {} };
    }
    if (Array.isArray(detail)) {
      const fieldErrors: Record<string, string> = {};
      let firstMessage = "";
      for (const item of detail as ValidationIssue[]) {
        const message = cleanValidationMessage(item.msg ?? "Invalid value.");
        const field = [...(item.loc ?? [])]
          .reverse()
          .find((part) => typeof part === "string" && part !== "body");
        if (typeof field === "string" && !fieldErrors[field]) {
          fieldErrors[field] = message;
        }
        if (!firstMessage) firstMessage = message;
      }
      return {
        detail: firstMessage || "Please check the highlighted fields.",
        fieldErrors,
      };
    }
  }
  return {
    detail: "The server rejected the request. Please try again.",
    fieldErrors: {},
  };
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  /** Explicit token override. When omitted, the stored session token is used. */
  token?: string | null;
  /** Set false for unauthenticated calls (login/signup) so 401 does not clear state. */
  auth?: boolean;
  signal?: AbortSignal;
}

export async function apiFetch<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { method = "GET", body, token, auth = true, signal } = options;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const activeToken =
    token !== undefined ? token : auth ? useAuthStore.getState().token : null;
  if (activeToken) {
    headers.Authorization = `Bearer ${activeToken}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError(
      0,
      "We couldn't reach the Krikbuzz server. Check your connection and try again.",
    );
  }

  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null);
    const parsed = parseErrorPayload(payload);
    const retryAfterHeader = response.headers.get("retry-after");
    const retryAfterSeconds =
      retryAfterHeader && Number.isFinite(Number(retryAfterHeader))
        ? Number(retryAfterHeader)
        : null;

    // An invalid or expired session is cleared only for authenticated calls.
    if (response.status === 401 && auth && token === undefined) {
      useAuthStore.getState().clearSession();
    }

    throw new ApiError(response.status, parsed.detail, {
      fieldErrors: parsed.fieldErrors,
      retryAfterSeconds,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong. Please try again.";
}
