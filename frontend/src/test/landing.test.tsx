import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import { jsonResponse, renderApp } from "./renderApp";

function jsonRoute(routes: Record<string, () => Response>) {
  return vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      const path = url.replace(/^https?:\/\/[^/]+/, "").split("?")[0] ?? "";
      const handler = routes[path];
      return handler ? handler() : jsonResponse({ detail: "Not found" }, 404);
    });
}

beforeEach(() => {
  localStorage.clear();
  useAuthStore.setState({ token: null, user: null });
});

describe("Landing page", () => {
  it("renders an honest empty state from the real matches endpoint", async () => {
    const fetchSpy = jsonRoute({
      "/api/matches": () => jsonResponse([]),
    });

    renderApp({ route: "/" });

    expect(
      screen.getByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeInTheDocument();
    expect(await screen.findByText("No match is live right now")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalled();
    });
    const requested = fetchSpy.mock.calls.map(([input]) => String(input));
    expect(requested.some((url) => url.endsWith("/api/matches"))).toBe(true);
  });

  it("renders match cards from the API response", async () => {
    jsonRoute({
      "/api/matches": () =>
        jsonResponse([
          {
            id: "demo",
            name: "India vs Australia",
            status: "live",
            format: "T20",
            is_simulated: true,
            run_rate: 8.42,
            teams: [
              {
                name: "India",
                short_name: "IND",
                runs: 168,
                wickets: 4,
                overs: "19.4",
              },
              {
                name: "Australia",
                short_name: "AUS",
                runs: 164,
                wickets: 8,
                overs: "20.0",
              },
            ],
          },
        ]),
    });

    renderApp({ route: "/" });

    const heading = await screen.findByRole("heading", {
      name: "India vs Australia",
    });
    expect(heading).toBeInTheDocument();
    expect(screen.getByText("168/4")).toBeInTheDocument();
    expect(screen.getByText("(19.4)")).toBeInTheDocument();
    expect(screen.getByText("8.42")).toBeInTheDocument();
    const card = heading.parentElement;
    expect(card).not.toBeNull();
    expect(within(card as HTMLElement).getByText("Simulated")).toBeInTheDocument();
    expect(within(card as HTMLElement).getByText("Live")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /open match centre/i }),
    ).toHaveAttribute("href", "/matches/demo");
  });

  it("shows a retryable error state when the API is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("offline"));

    renderApp({ route: "/" });

    expect(
      await screen.findByText("Could not load matches", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/couldn't reach the krikbuzz server/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /try again/i }),
    ).toBeInTheDocument();
  });
});
