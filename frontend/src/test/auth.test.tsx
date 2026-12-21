import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import { jsonResponse, renderApp } from "./renderApp";

interface CapturedCall {
  path: string;
  method: string;
  body: unknown;
  headers: Record<string, string>;
}

function mockFetch(
  handler: (call: CapturedCall) => Response | Promise<Response>,
): CapturedCall[] {
  const calls: CapturedCall[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      const path = url.replace(/^https?:\/\/[^/]+/, "");
      const headers: Record<string, string> = {};
      new Headers(init?.headers).forEach((value, key) => {
        headers[key] = value;
      });
      const rawBody = init?.body;
      const call: CapturedCall = {
        path,
        method: init?.method ?? "GET",
        body: typeof rawBody === "string" ? JSON.parse(rawBody) : undefined,
        headers,
      };
      calls.push(call);
      return handler(call);
    },
  );
  return calls;
}

beforeEach(() => {
  localStorage.clear();
  useAuthStore.setState({ token: null, user: null });
});

describe("Authentication", () => {
  it("validates signup fields before calling the API", async () => {
    const user = userEvent.setup();
    const calls = mockFetch(() => jsonResponse({ detail: "unexpected" }, 500));
    renderApp({ route: "/signup" });

    await user.click(
      screen.getByRole("button", { name: /create fan account/i }),
    );

    expect(screen.getByText("Email is required.")).toBeInTheDocument();
    expect(screen.getByText("Password is required.")).toBeInTheDocument();
    expect(
      screen.getByText("Enter a display name of at least 2 characters."),
    ).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("creates a fan account, persists the token, and opens the match centre", async () => {
    const user = userEvent.setup();
    const calls = mockFetch((call) => {
      if (call.path === "/api/auth/signup" && call.method === "POST") {
        return jsonResponse({
          token: "fan-token",
          token_type: "bearer",
          expires_in: 3600,
          user: {
            id: "u-1",
            email: "fan@example.com",
            name: "Test Fan",
            role: "fan",
          },
        });
      }
      if (call.path === "/api/matches") {
        return jsonResponse([]);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    renderApp({ route: "/signup" });

    await user.type(screen.getByLabelText(/display name/i), "Test Fan");
    await user.type(screen.getByLabelText(/email/i), "fan@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "Cricket123");
    await user.click(
      screen.getByRole("button", { name: /create fan account/i }),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeInTheDocument();

    const signupCall = calls.find((call) => call.path === "/api/auth/signup");
    expect(signupCall?.body).toEqual({
      email: "fan@example.com",
      password: "Cricket123",
      name: "Test Fan",
    });
    expect(signupCall?.body).not.toHaveProperty("role");
    await waitFor(() => {
      expect(useAuthStore.getState().token).toBe("fan-token");
    });
    expect(localStorage.getItem("krikbuzz.auth.v1")).toContain("fan-token");
  });

  it("shows a clear message for invalid credentials", async () => {
    const user = userEvent.setup();
    mockFetch(() => jsonResponse({ detail: "Invalid email or password" }, 401));
    renderApp({ route: "/login" });

    await user.type(screen.getByLabelText(/email/i), "fan@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "WrongPassword1");
    await user.click(screen.getByRole("button", { name: /^log in$/i }));

    expect(
      await screen.findByText(
        "Email or password is incorrect. Please try again.",
      ),
    ).toBeInTheDocument();
    expect(useAuthStore.getState().token).toBeNull();
  });

  it("explains rate limiting using the Retry-After value", async () => {
    const user = userEvent.setup();
    mockFetch(
      () =>
        new Response(
          JSON.stringify({ detail: "Too many login attempts. Try again later." }),
          {
            status: 429,
            headers: {
              "Content-Type": "application/json",
              "Retry-After": "42",
            },
          },
        ),
    );
    renderApp({ route: "/login" });

    await user.type(screen.getByLabelText(/email/i), "fan@example.com");
    await user.type(screen.getByLabelText(/^password$/i), "Cricket123");
    await user.click(screen.getByRole("button", { name: /^log in$/i }));

    expect(
      await screen.findByText(/try again in about 42 seconds/i),
    ).toBeInTheDocument();
  });
});
