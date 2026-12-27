import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import type { MatchSummary } from "../types/api";
import { initialBalls, makeDetail, makeScorecard, makeStats } from "./liveFixtures";
import { jsonResponse, renderApp } from "./renderApp";

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  url: string;
  readyState = 0;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  close(): void {
    this.readyState = 3;
  }
}

const FAN = {
  id: "fan-1",
  email: "fan@example.com",
  name: "Test Fan",
  role: "fan" as const,
};

const ADMIN = {
  id: "admin-1",
  email: "admin@example.com",
  name: "Admin Account",
  role: "admin" as const,
};

const COMPLETED_MATCH: MatchSummary = {
  id: "finished",
  name: "Delhi Capitals vs Punjab Kings",
  status: "completed",
  format: "T20",
  is_simulated: false,
  run_rate: 8.5,
  teams: [
    {
      name: "Delhi Capitals",
      short_name: "DEL",
      runs: 170,
      wickets: 8,
      overs: "20.0",
    },
    { name: "Punjab Kings", short_name: "PBK" },
  ],
};

interface CapturedCall {
  pathname: string;
  method: string;
  body: unknown;
  headers: Record<string, string>;
}

function installApi(
  overrides: Record<
    string,
    (call: CapturedCall) => Response | Promise<Response>
  > = {},
) {
  const calls: CapturedCall[] = [];
  const spy = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      const parsed = new URL(url, "http://localhost");
      const headers: Record<string, string> = {};
      new Headers(init?.headers).forEach((value, key) => {
        headers[key] = value;
      });
      const rawBody = init?.body;
      const call: CapturedCall = {
        pathname: parsed.pathname,
        method: init?.method ?? "GET",
        body: typeof rawBody === "string" ? JSON.parse(rawBody) : undefined,
        headers,
      };
      calls.push(call);

      const override = overrides[parsed.pathname];
      if (override) return override(call);

      switch (parsed.pathname) {
        case "/api/matches":
          return jsonResponse([]);
        case "/api/matches/demo":
          return jsonResponse(makeDetail());
        case "/api/matches/demo/scorecard":
          return jsonResponse(makeScorecard());
        case "/api/matches/demo/balls": {
          const since = Number(parsed.searchParams.get("since") ?? 0);
          return jsonResponse({
            balls: initialBalls().filter((ball) => ball.seq > since),
          });
        }
        case "/api/matches/demo/stats":
          return jsonResponse(makeStats());
        case "/api/matches/demo/leaderboard":
          return jsonResponse({
            match_id: "demo",
            entries: [],
            total: 0,
            limit: null,
            offset: 0,
            current_user: null,
          });
        case "/api/auth/me":
          return jsonResponse(FAN);
        case "/api/auth/logout":
          return new Response(null, { status: 204 });
        default:
          return jsonResponse({ detail: "Not found" }, 404);
      }
    });
  return { spy, calls };
}

function signIn(user: typeof FAN | typeof ADMIN) {
  useAuthStore.setState({
    token: user.role === "admin" ? "admin-token" : "fan-token",
    user,
  });
}

beforeEach(() => {
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket as unknown as typeof WebSocket);
  localStorage.clear();
  useAuthStore.setState({ token: null, user: null });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Primary navigation", () => {
  it("renders the five primary links, footer links and signed-out actions", async () => {
    installApi();
    renderApp({ route: "/" });

    const primary = screen.getByRole("navigation", { name: "Primary" });
    const expected = [
      { name: "Home", href: "/" },
      { name: "Matches", href: "/matches" },
      { name: "Predictions", href: "/predictions" },
      { name: "Leaderboard", href: "/leaderboard" },
      { name: "Profile", href: "/profile" },
    ];
    for (const item of expected) {
      expect(
        within(primary).getByRole("link", { name: item.name }),
      ).toHaveAttribute("href", item.href);
    }
    expect(within(primary).queryByRole("link", { name: /admin/i })).toBeNull();

    const footer = screen.getByRole("navigation", { name: "Footer" });
    for (const item of expected.filter((item) => item.name !== "Home")) {
      expect(
        within(footer).getByRole("link", { name: item.name }),
      ).toHaveAttribute("href", item.href);
    }

    const banner = screen.getByRole("banner");
    expect(
      within(banner).getByRole("link", { name: "Log in" }),
    ).toHaveAttribute("href", "/login");
    expect(
      within(banner).getByRole("link", { name: "Join the stands" }),
    ).toHaveAttribute("href", "/signup");
    expect(screen.queryByText(/phase \d/i)).toBeNull();
    expect(screen.queryByText(/match_id = demo/i)).toBeNull();

    expect(
      await screen.findByText("No match is live right now"),
    ).toBeInTheDocument();
  });

  it("navigates through every primary destination", async () => {
    installApi();
    const user = userEvent.setup();
    renderApp({ route: "/" });

    const primary = screen.getByRole("navigation", { name: "Primary" });

    await user.click(within(primary).getByRole("link", { name: "Matches" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Matches" }),
    ).toBeInTheDocument();

    await user.click(within(primary).getByRole("link", { name: "Predictions" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Predictions" }),
    ).toBeInTheDocument();

    await user.click(
      within(primary).getByRole("link", { name: "Leaderboard" }),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "Leaderboard" }),
    ).toBeInTheDocument();

    await user.click(within(primary).getByRole("link", { name: "Profile" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Profile" }),
    ).toBeInTheDocument();
    expect(screen.getByText("You're not signed in")).toBeInTheDocument();

    await user.click(within(primary).getByRole("link", { name: "Home" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeInTheDocument();
  });

  it("opens the mobile navigation, navigates, and closes it", async () => {
    installApi();
    const user = userEvent.setup();
    renderApp({ route: "/" });

    const toggle = screen.getByRole("button", {
      name: "Open navigation menu",
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("navigation", { name: "Mobile" })).toBeNull();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveAccessibleName("Close navigation menu");
    const mobile = screen.getByRole("navigation", { name: "Mobile" });
    expect(within(mobile).getByRole("link", { name: "Home" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(
      within(mobile).getByRole("link", { name: "Join the stands" }),
    ).toHaveAttribute("href", "/signup");

    await user.click(
      within(mobile).getByRole("link", { name: "Matches" }),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "Matches" }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.queryByRole("navigation", { name: "Mobile" }),
      ).toBeNull();
    });
  });

  it("hides admin navigation from fans and shows it to verified admins", async () => {
    signIn(FAN);
    installApi({ "/api/auth/me": () => jsonResponse(FAN) });
    const { unmount } = renderApp({ route: "/" });

    const primary = screen.getByRole("navigation", { name: "Primary" });
    expect(within(primary).queryByRole("link", { name: /admin/i })).toBeNull();
    await waitFor(() => {
      expect(screen.getByRole("banner")).toHaveTextContent("Test Fan");
    });
    unmount();

    useAuthStore.setState({ token: null, user: null });
    signIn(ADMIN);
    installApi({ "/api/auth/me": () => jsonResponse(ADMIN) });
    renderApp({ route: "/" });

    const adminNav = screen.getByRole("navigation", { name: "Primary" });
    expect(
      within(adminNav).getByRole("link", { name: /admin/i }),
    ).toHaveAttribute("href", "/admin");
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: "Open navigation menu" }),
    );
    const mobile = screen.getByRole("navigation", { name: "Mobile" });
    expect(
      within(mobile).getByRole("link", { name: /admin/i }),
    ).toHaveAttribute("href", "/admin");
  });
});

describe("Matches page", () => {
  it("splits live and completed matches from the real API", async () => {
    const { calls } = installApi({
      "/api/matches": () =>
        jsonResponse([makeDetail(), COMPLETED_MATCH]),
    });
    renderApp({ route: "/matches" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Matches" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "Live now" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: "Completed" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", {
        name: "Mumbai Mavericks vs Chennai Chargers",
      }),
    ).toBeInTheDocument();
    const completedHeading = screen.getByRole("heading", {
      name: "Delhi Capitals vs Punjab Kings",
    });
    const completedCard = completedHeading.closest("a");
    expect(completedCard).not.toBeNull();
    expect(within(completedCard as HTMLElement).getByText("170/8")).toBeInTheDocument();
    expect(
      within(completedCard as HTMLElement).getByText("Completed"),
    ).toBeInTheDocument();
    expect(calls.some((call) => call.pathname === "/api/matches")).toBe(true);
  });

  it("shows a retryable error when matches cannot load", async () => {
    installApi({
      "/api/matches": () =>
        jsonResponse({ detail: "Matches service unavailable" }, 503),
    });
    renderApp({ route: "/matches" });

    expect(
      await screen.findByText("Could not load matches", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Matches service unavailable")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /try again/i }),
    ).toBeInTheDocument();
  });
});

describe("Predictions page", () => {
  it("prompts signed-out fans to log in and explains scoring", async () => {
    installApi({ "/api/matches": () => jsonResponse([makeDetail()]) });
    renderApp({ route: "/predictions" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Predictions" }),
    ).toBeInTheDocument();
    const selector = await screen.findByLabelText("Match");
    expect(
      within(selector).getByRole("option", {
        name: "Mumbai Mavericks vs Chennai Chargers · Live",
      }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("prediction-panel")).getByText(
        "Sign in to predict the next over",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("How points work")).toBeInTheDocument();
    expect(screen.getByText("10 pts")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /view leaderboard/i }),
    ).toHaveAttribute("href", "/leaderboard");
  });

  it("loads the open over for a signed-in fan and follows match selection", async () => {
    signIn(FAN);
    installApi({
      "/api/auth/me": () => jsonResponse(FAN),
      "/api/matches": () =>
        jsonResponse([makeDetail(), COMPLETED_MATCH]),
      "/api/matches/demo/predictions": () =>
        jsonResponse({
          match_id: "demo",
          cycle_id: "cycle-1",
          cycle_number: 1,
          innings_id: "innings-1",
          innings_number: 1,
          open_over: 4,
          open_over_state: "open",
          my_prediction: null,
          last_settled: null,
          history: [],
          total_points: 0,
        }),
      "/api/matches/finished/predictions": () =>
        jsonResponse({
          match_id: "finished",
          cycle_id: null,
          cycle_number: null,
          innings_id: null,
          innings_number: null,
          open_over: null,
          open_over_state: "unavailable",
          my_prediction: null,
          last_settled: null,
          history: [],
          total_points: 0,
        }),
    });
    const user = userEvent.setup();
    renderApp({ route: "/predictions" });

    const panel = await screen.findByTestId("prediction-panel");
    await waitFor(() => {
      expect(panel).toHaveAttribute("data-state", "open");
    });
    expect(
      within(panel).getByText("Open · Over 4 · Innings 1"),
    ).toBeInTheDocument();

    const selector = screen.getByLabelText("Match");
    expect(
      within(selector).getByRole("option", {
        name: "Delhi Capitals vs Punjab Kings · Completed",
      }),
    ).toBeInTheDocument();
    await user.selectOptions(selector, "finished");

    await waitFor(() => {
      expect(panel).toHaveAttribute("data-state", "locked");
    });
    expect(
      within(panel).getByText("Predictions are locked right now"),
    ).toBeInTheDocument();
  });
});

describe("Leaderboard page", () => {
  it("loads the real leaderboard for the selected match", async () => {
    const { calls } = installApi({
      "/api/matches": () => jsonResponse([makeDetail()]),
      "/api/matches/demo/leaderboard": () =>
        jsonResponse({
          match_id: "demo",
          entries: [
            {
              rank: 1,
              user_id: "u-1",
              name: "Asha Rao",
              total_points: 30,
              predictions_made: 4,
              exact_predictions: 2,
              correct_predictions: 3,
              accuracy: 0.75,
            },
          ],
          total: 25,
          limit: null,
          offset: 0,
          current_user: null,
        }),
    });
    renderApp({ route: "/leaderboard" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Leaderboard" }),
    ).toBeInTheDocument();
    const panel = await screen.findByTestId("leaderboard-panel");
    expect(await within(panel).findByText("Asha Rao")).toBeInTheDocument();
    expect(within(panel).getByText("25 fans")).toBeInTheDocument();
    expect(within(panel).getByText(/track your own position/i)).toBeInTheDocument();
    expect(
      calls.some(
        (call) =>
          call.pathname === "/api/matches/demo/leaderboard" &&
          call.method === "GET",
      ),
    ).toBe(true);
  });
});

describe("Profile page", () => {
  it("shows a signed-out prompt", async () => {
    installApi();
    renderApp({ route: "/profile" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Profile" }),
    ).toBeInTheDocument();
    expect(screen.getByText("You're not signed in")).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(within(main).getByRole("link", { name: /log in/i })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("shows account details and signs out through the API", async () => {
    signIn(FAN);
    const { calls } = installApi({
      "/api/auth/me": () => jsonResponse(FAN),
    });
    const user = userEvent.setup();
    renderApp({ route: "/profile" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Profile" }),
    ).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(within(main).getAllByText("Test Fan").length).toBeGreaterThan(0);
    expect(within(main).getAllByText("fan@example.com").length).toBeGreaterThan(0);
    expect(within(main).getByRole("link", { name: /predictions/i })).toHaveAttribute(
      "href",
      "/predictions",
    );
    expect(
      within(main).getByRole("link", { name: /leaderboard/i }),
    ).toHaveAttribute("href", "/leaderboard");
    expect(
      within(main).queryByRole("link", { name: /operations deck/i }),
    ).toBeNull();

    await user.click(
      within(main).getByRole("button", { name: /sign out/i }),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(useAuthStore.getState().token).toBeNull();
    });
    const logoutCall = calls.find(
      (call) => call.pathname === "/api/auth/logout",
    );
    expect(logoutCall?.method).toBe("POST");
    expect(logoutCall?.headers.authorization).toBe("Bearer fan-token");
  });
});
