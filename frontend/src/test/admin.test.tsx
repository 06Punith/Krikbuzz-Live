import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import { jsonResponse, renderApp } from "./renderApp";

const FAN = {
  id: "u-fan",
  email: "fan@example.com",
  name: "Fan Account",
  role: "fan" as const,
};

const ADMIN = {
  id: "u-admin",
  email: "admin@example.com",
  name: "Admin Account",
  role: "admin" as const,
};

function mockApi(routes: Record<string, (init?: RequestInit) => Response>) {
  return vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.href
              : input.url;
        const path = url.replace(/^https?:\/\/[^/]+/, "").split("?")[0] ?? "";
        const handler = routes[path];
        return handler
          ? handler(init)
          : jsonResponse({ detail: "Not found" }, 404);
      },
    );
}

beforeEach(() => {
  localStorage.clear();
  useAuthStore.setState({ token: null, user: null });
});

describe("Admin console protection", () => {
  it("redirects signed-out visitors to login", async () => {
    mockApi({});
    renderApp({ route: "/admin" });

    expect(
      await screen.findByRole("heading", { level: 1, name: /back in the stands/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Operations deck")).not.toBeInTheDocument();
  });

  it("trusts the server role over a forged stored admin profile", async () => {
    useAuthStore.setState({ token: "fan-token", user: { ...FAN, role: "admin" } });
    const fetchSpy = mockApi({
      "/api/auth/me": () => jsonResponse(FAN),
      "/api/matches": () => jsonResponse([]),
    });

    renderApp({ route: "/admin" });

    expect(
      await screen.findByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Operations deck")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(
        fetchSpy.mock.calls.some(([input]) =>
          String(input).endsWith("/api/admin/overview"),
        ),
      ).toBe(false);
    });
  });

  it("loads real account counts for a verified administrator", async () => {
    useAuthStore.setState({ token: "admin-token", user: ADMIN });
    const fetchSpy = mockApi({
      "/api/auth/me": () => jsonResponse(ADMIN),
      "/api/admin/overview": () =>
        jsonResponse({
          users: { total: 7, fans: 6, admins: 1 },
          environment: "development",
          server_time_utc: "2026-12-21T11:30:00Z",
        }),
    });

    renderApp({ route: "/admin" });

    expect(
      await screen.findByRole("heading", { name: /operations deck/i }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Total accounts")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();
    expect(screen.getByText("6")).toBeInTheDocument();
    expect(screen.getByText("development")).toBeInTheDocument();

    const overviewCall = fetchSpy.mock.calls.find(([input]) =>
      String(input).endsWith("/api/admin/overview"),
    );
    expect(overviewCall).toBeDefined();
    const headers = new Headers(overviewCall?.[1]?.headers);
    expect(headers.get("Authorization")).toBe("Bearer admin-token");
  });

  it("shows an error with retry when the overview request fails", async () => {
    useAuthStore.setState({ token: "admin-token", user: ADMIN });
    mockApi({
      "/api/auth/me": () => jsonResponse(ADMIN),
      "/api/admin/overview": () =>
        jsonResponse({ detail: "Overview unavailable" }, 500),
    });

    renderApp({ route: "/admin" });

    expect(
      await screen.findByText("Could not load the overview"),
    ).toBeInTheDocument();
    expect(screen.getByText("Overview unavailable")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /try again/i }),
    ).toBeInTheDocument();
  });
});
