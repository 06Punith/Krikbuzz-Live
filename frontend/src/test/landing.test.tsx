import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import type {
  BallItem,
  MatchDetail,
  MatchScorecard,
} from "../types/api";
import {
  initialBalls,
  makeBallEvent,
  makeBallItem,
  makeDetail,
  makeInnings,
  makeScorecard,
  streamReady,
} from "./liveFixtures";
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

  open(): void {
    this.readyState = 1;
    this.onopen?.(new Event("open"));
  }

  serverSend(payload: unknown): void {
    this.onmessage?.({
      data: JSON.stringify(payload),
    } as MessageEvent);
  }

  serverClose(code: number): void {
    this.readyState = 3;
    this.onclose?.({ code } as CloseEvent);
  }

  close(): void {
    this.readyState = 3;
  }
}

async function waitForSocket(index = 0): Promise<FakeWebSocket> {
  await waitFor(
    () => {
      expect(FakeWebSocket.instances.length).toBeGreaterThan(index);
    },
    { timeout: 2500 },
  );
  const socket = FakeWebSocket.instances[index];
  if (!socket) throw new Error(`WebSocket ${index} was not created`);
  return socket;
}

interface LandingApiOptions {
  matches?: () => unknown[];
  detail?: (matchId: string) => MatchDetail | null;
  scorecard?: (matchId: string) => MatchScorecard | null;
  balls?: (
    matchId: string,
    since: number,
  ) => BallItem[] | Promise<BallItem[]>;
}

function installLandingApi(options: LandingApiOptions = {}) {
  const calls: string[] = [];
  const resolveDetail = (matchId: string): MatchDetail | null => {
    if (options.detail) return options.detail(matchId);
    return matchId === "demo" ? makeDetail() : null;
  };
  const resolveScorecard = (matchId: string): MatchScorecard | null => {
    if (options.scorecard) return options.scorecard(matchId);
    return matchId === "demo" ? makeScorecard() : null;
  };
  const resolveBalls = async (
    matchId: string,
    since: number,
  ): Promise<BallItem[]> => {
    if (options.balls) return options.balls(matchId, since);
    if (matchId !== "demo") return [];
    return initialBalls().filter((ball) => ball.seq > since);
  };

  const spy = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      calls.push(url);
      const parsed = new URL(url, "http://localhost");
      if (parsed.pathname === "/api/matches") {
        return jsonResponse(options.matches ? options.matches() : [makeDetail()]);
      }
      const detailMatch = parsed.pathname.match(/^\/api\/matches\/([^/]+)$/);
      if (detailMatch) {
        const matchId = decodeURIComponent(detailMatch[1] ?? "");
        const detail = resolveDetail(matchId);
        return detail
          ? jsonResponse(detail)
          : jsonResponse({ detail: "Match not found" }, 404);
      }
      const ballsMatch = parsed.pathname.match(
        /^\/api\/matches\/([^/]+)\/balls$/,
      );
      if (ballsMatch) {
        const matchId = decodeURIComponent(ballsMatch[1] ?? "");
        const since = Number(parsed.searchParams.get("since") ?? 0);
        return jsonResponse({ balls: await resolveBalls(matchId, since) });
      }
      const scorecardMatch = parsed.pathname.match(
        /^\/api\/matches\/([^/]+)\/scorecard$/,
      );
      if (scorecardMatch) {
        const matchId = decodeURIComponent(scorecardMatch[1] ?? "");
        const scorecard = resolveScorecard(matchId);
        return scorecard
          ? jsonResponse(scorecard)
          : jsonResponse({ detail: "No match cycle" }, 404);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });
  return { spy, calls };
}

function cardLinkFor(name: string): HTMLElement {
  const link = screen.getByRole("link", {
    name: new RegExp(`open match centre[\\s\\S]*${name}|${name}[\\s\\S]*open match centre`, "i"),
  });
  return link;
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

describe("Landing page", () => {
  it("renders an honest empty state from the real matches endpoint", async () => {
    const { spy: fetchSpy } = installLandingApi({ matches: () => [] });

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

  it("renders match cards from the real API and labels simulated live honestly", async () => {
    installLandingApi();

    renderApp({ route: "/" });

    const heading = await screen.findByRole("heading", {
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    expect(heading).toBeInTheDocument();
    expect(screen.getByText("5/0")).toBeInTheDocument();
    expect(screen.getByText("(0.2)")).toBeInTheDocument();
    expect(screen.getByText("15.00")).toBeInTheDocument();
    expect(screen.getByText("Yet to bat")).toBeInTheDocument();

    const link = cardLinkFor("Mumbai Mavericks vs Chennai Chargers");
    expect(link).toContainElement(heading);
    expect(link).toHaveAttribute("href", "/matches/demo");
    expect(link).toHaveAttribute("data-match-id", "demo");
    expect(link).toHaveAttribute("data-match-status", "live");
    expect(link).toHaveAttribute("data-simulated", "true");
    expect(within(link).getByText("Simulated live")).toBeInTheDocument();
    expect(within(link).queryByText("Live")).toBeNull();
    expect(within(link).getByText("Mumbai Mavericks")).toBeInTheDocument();
    expect(within(link).getByText("MUM")).toBeInTheDocument();
    expect(within(link).getByText("Chennai Chargers")).toBeInTheDocument();
    expect(within(link).getByText("CHE")).toBeInTheDocument();
    expect(within(link).getByText("Open match centre")).toBeInTheDocument();
  });

  it("navigates to the match centre when anywhere on the card is clicked", async () => {
    installLandingApi();
    const user = userEvent.setup();

    renderApp({ route: "/" });

    expect(
      await screen.findByRole("heading", {
        name: "Mumbai Mavericks vs Chennai Chargers",
      }),
    ).toBeInTheDocument();
    await user.click(screen.getByText("5/0"));

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Mumbai Mavericks vs Chennai Chargers",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tablist", { name: "Match centre sections" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("/matches/demo")).toBeNull();
    expect(
      screen.queryByRole("heading", { level: 1, name: /every ball/i }),
    ).toBeNull();
  });

  it("applies live WebSocket score updates and resumes after reconnect", async () => {
    installLandingApi();
    renderApp({ route: "/" });

    expect(await screen.findByText("5/0")).toBeInTheDocument();
    const socket = await waitForSocket();
    const wsUrl = new URL(socket.url);
    expect(wsUrl.pathname).toBe("/ws");
    expect(wsUrl.searchParams.get("matchId")).toBe("demo");
    expect(wsUrl.searchParams.get("since")).toBe("2");
    expect(wsUrl.searchParams.get("ready")).toBe("1");

    act(() => socket.open());
    expect(screen.getByText("Syncing feed…")).toBeInTheDocument();
    act(() => socket.serverSend(streamReady(2, 2)));
    await waitFor(() => {
      expect(
        document.querySelector('[data-live-feed-status="live"]'),
      ).not.toBeNull();
    });

    act(() => socket.serverSend(makeBallEvent(3)));
    await waitFor(() => {
      expect(screen.getByText("11/0")).toBeInTheDocument();
      expect(screen.getByText("(0.3)")).toBeInTheDocument();
      expect(screen.getByText("22.00")).toBeInTheDocument();
    });
    expect(screen.getByText("Realtime connected")).toBeInTheDocument();

    // Duplicate and stale sequences never move the card backwards.
    act(() => {
      socket.serverSend(makeBallEvent(3));
      socket.serverSend(makeBallEvent(2));
    });
    expect(screen.getByText("11/0")).toBeInTheDocument();
    expect(screen.queryByText("5/0")).toBeNull();

    act(() => socket.serverClose(1011));
    await waitFor(() => {
      expect(
        document.querySelector('[data-live-feed-status="reconnecting"]'),
      ).not.toBeNull();
    });
    expect(screen.getByText("Reconnecting (attempt 1)…")).toBeInTheDocument();
    expect(screen.queryByText("Realtime connected")).toBeNull();

    const secondSocket = await waitForSocket(1);
    const reconnectUrl = new URL(secondSocket.url);
    expect(reconnectUrl.searchParams.get("since")).toBe("3");
    expect(reconnectUrl.searchParams.get("ready")).toBe("1");

    act(() => {
      secondSocket.open();
      secondSocket.serverSend(
        makeBallEvent(4, {
          delivery_in_over: 4,
          legal_ball_in_over: 4,
          score: {
            total_runs: 17,
            wickets: 0,
            legal_balls: 4,
            overs: "0.4",
          },
          innings_state: {
            striker_id: "p2",
            non_striker_id: "p1",
            bowler_id: "p7",
            run_rate: 25.5,
          },
        }),
      );
      secondSocket.serverSend(streamReady(3, 4));
    });

    await waitFor(() => {
      expect(screen.getByText("17/0")).toBeInTheDocument();
      expect(screen.getByText("(0.4)")).toBeInTheDocument();
      expect(screen.getByText("25.50")).toBeInTheDocument();
      expect(
        document.querySelector('[data-live-feed-status="live"]'),
      ).not.toBeNull();
    });
  });

  it("recovers a sequence gap through REST replay and refreshes the card", async () => {
    let currentScorecard = makeScorecard();
    let resolveGap: ((balls: BallItem[]) => void) | null = null;
    const ballRequests: number[] = [];
    const { calls } = installLandingApi({
      scorecard: () => currentScorecard,
      balls: (_matchId, since) => {
        ballRequests.push(since);
        if (since === 0) return initialBalls();
        if (since === 2) {
          return new Promise<BallItem[]>((resolve) => {
            resolveGap = resolve;
          });
        }
        return [];
      },
    });
    renderApp({ route: "/" });

    expect(await screen.findByText("5/0")).toBeInTheDocument();
    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => {
      expect(
        document.querySelector('[data-live-feed-status="live"]'),
      ).not.toBeNull();
    });

    currentScorecard = makeScorecard({
      innings: [
        makeInnings({
          total_runs: 17,
          wickets: 1,
          legal_balls: 4,
          overs: "0.4",
          run_rate: 25.5,
          total_deliveries: 4,
          last_seq: 4,
        }),
      ],
    });

    act(() => {
      socket.serverSend(
        makeBallEvent(4, {
          delivery_in_over: 4,
          legal_ball_in_over: 4,
          score: {
            total_runs: 17,
            wickets: 1,
            legal_balls: 4,
            overs: "0.4",
          },
          innings_state: {
            striker_id: "p2",
            non_striker_id: "p1",
            bowler_id: "p7",
            run_rate: 25.5,
          },
        }),
      );
    });

    await waitFor(() => {
      expect(
        document.querySelector('[data-live-feed-status="recovering"]'),
      ).not.toBeNull();
    });
    expect(screen.getByText("Catching up…")).toBeInTheDocument();
    expect(ballRequests).toContain(2);
    // The buffered gap frame is not applied until the missing delivery replays.
    expect(screen.getByText("5/0")).toBeInTheDocument();
    expect(resolveGap).not.toBeNull();

    await act(async () => {
      (
        resolveGap as unknown as (balls: BallItem[]) => void
      )([
        makeBallItem(3, {
          delivery_in_over: 3,
          legal_ball_in_over: 3,
          batter_runs: 6,
          total_runs: 6,
          delivery_type: "six",
        }),
        makeBallItem(4, {
          delivery_in_over: 4,
          legal_ball_in_over: 4,
          batter_runs: 0,
          total_runs: 6,
          delivery_type: "six",
          is_wicket: true,
          wicket_type: "run_out",
          dismissed_batter_id: "p1",
          dismissed_batter_name: "Arjun Mehta",
        }),
      ]);
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.getByText("17/1")).toBeInTheDocument();
      expect(screen.getByText("(0.4)")).toBeInTheDocument();
      expect(screen.getByText("25.50")).toBeInTheDocument();
      expect(
        document.querySelector('[data-live-feed-status="live"]'),
      ).not.toBeNull();
    });
    expect(ballRequests.filter((since) => since === 2)).toHaveLength(1);
    expect(
      calls.filter((url) => url.endsWith("/api/matches/demo/scorecard")),
    ).toHaveLength(2);
  });

  it("distinguishes real live matches from simulated live matches", async () => {
    installLandingApi({
      matches: () => [
        makeDetail(),
        {
          id: "real",
          name: "India vs Australia",
          status: "live",
          format: "T20",
          is_simulated: false,
          run_rate: 6.5,
          teams: [
            {
              name: "India",
              short_name: "IND",
              runs: 120,
              wickets: 2,
              overs: "12.0",
            },
            { name: "Australia", short_name: "AUS" },
          ],
        },
      ],
    });
    renderApp({ route: "/" });

    expect(
      await screen.findByRole("heading", { name: "India vs Australia" }),
    ).toBeInTheDocument();

    const realLink = cardLinkFor("India vs Australia");
    expect(realLink).toHaveAttribute("data-simulated", "false");
    expect(within(realLink).getByText("Live")).toBeInTheDocument();
    expect(within(realLink).queryByText("Simulated live")).toBeNull();
    expect(within(realLink).getByText("120/2")).toBeInTheDocument();
    expect(within(realLink).getByText("(12.0)")).toBeInTheDocument();
    expect(within(realLink).getByText("Yet to bat")).toBeInTheDocument();
    expect(within(realLink).getByText("6.50")).toBeInTheDocument();

    const simulatedLink = cardLinkFor(
      "Mumbai Mavericks vs Chennai Chargers",
    );
    expect(simulatedLink).toHaveAttribute("data-simulated", "true");
    expect(within(simulatedLink).getByText("Simulated live")).toBeInTheDocument();
    expect(within(simulatedLink).queryByText("Live")).toBeNull();
  });

  it("handles missing teams and non-live statuses honestly", async () => {
    installLandingApi({
      matches: () => [
        {
          id: "finished",
          name: "Completed Simulated Match",
          status: "completed",
          format: "T20",
          is_simulated: true,
          teams: [
            {
              name: "Alpha",
              short_name: "ALP",
              runs: 150,
              wickets: 8,
              overs: "20.0",
            },
            { name: "Beta", short_name: "BET" },
          ],
        },
        {
          id: "empty",
          name: "No Squads Yet",
          status: "completed",
          format: "T20",
          is_simulated: false,
          teams: [],
        },
      ],
    });
    renderApp({ route: "/" });

    expect(
      await screen.findByRole("heading", {
        name: "Completed Simulated Match",
      }),
    ).toBeInTheDocument();
    const finished = cardLinkFor("Completed Simulated Match");
    expect(within(finished).getByText("Simulated · Completed")).toBeInTheDocument();
    expect(within(finished).queryByText("Live")).toBeNull();
    expect(within(finished).getByText("150/8")).toBeInTheDocument();
    expect(within(finished).getByText("Yet to bat")).toBeInTheDocument();
    expect(finished.querySelector("[data-live-feed-status]")).toBeNull();

    const empty = cardLinkFor("No Squads Yet");
    expect(within(empty).getByText("Completed")).toBeInTheDocument();
    expect(
      within(empty).getByText("Team scores are not available yet."),
    ).toBeInTheDocument();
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

  it("keeps live cards mounted when a later match list refresh fails", async () => {
    let matchesAvailable = true;
    const { spy } = installLandingApi();
    const baseImpl = spy.getMockImplementation();
    spy.mockImplementation(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      if (!matchesAvailable && url.includes("/api/matches")) {
        return jsonResponse({ detail: "Service unavailable" }, 503);
      }
      if (!baseImpl) throw new Error("base fetch mock missing");
      return baseImpl(input);
    });
    const user = userEvent.setup();
    const { queryClient } = renderApp({ route: "/" });

    expect(await screen.findByText("5/0")).toBeInTheDocument();
    await waitForSocket();

    matchesAvailable = false;
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["matches"] });
    });

    await waitFor(
      () => {
        expect(
          within(
            screen.getByRole("link", {
              name: /open match centre: mumbai mavericks vs chennai chargers/i,
            }),
          ).getByText("5/0"),
        ).toBeInTheDocument();
      },
      { timeout: 4000 },
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      /could not refresh matches\. showing the last known scores/i,
    );
    expect(screen.getByText(/match list sync failed/i)).toBeInTheDocument();
    expect(FakeWebSocket.instances).toHaveLength(1);

    matchesAvailable = true;
    await user.click(screen.getByRole("button", { name: /try again/i }));
    await waitFor(() => {
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.getByText(/realtime cards/i)).toBeInTheDocument();
    });
  });
});
