import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import type {
  BallItem,
  MatchDetail,
  MatchScorecard,
  MatchStats,
} from "../types/api";
import {
  initialBalls,
  makeBallEvent,
  makeBallItem,
  makeDetail,
  makeInnings,
  makeScorecard,
  makeStats,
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

  close(code = 1000): void {
    this.readyState = 3;
    this.onclose?.({ code } as CloseEvent);
  }
}

interface ApiMockOptions {
  matchId?: string;
  detail?: MatchDetail | null | (() => MatchDetail | null);
  scorecard?: MatchScorecard | null | (() => MatchScorecard | null);
  stats?: MatchStats | null | (() => MatchStats | null);
  balls?: (since: number) => BallItem[] | Promise<BallItem[]>;
}

function installApi(options: ApiMockOptions = {}) {
  const matchId = options.matchId ?? "demo";
  const calls: string[] = [];
  const resolveDetail = () =>
    options.detail === undefined ? makeDetail() : typeof options.detail === "function" ? options.detail() : options.detail;
  const resolveScorecard = () =>
    options.scorecard === undefined
      ? makeScorecard()
      : typeof options.scorecard === "function"
        ? options.scorecard()
        : options.scorecard;
  const resolveStats = () =>
    options.stats === undefined
      ? makeStats()
      : typeof options.stats === "function"
        ? options.stats()
        : options.stats;
  const balls =
    options.balls ??
    ((since: number) => initialBalls().filter((ball) => ball.seq > since));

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
      if (parsed.pathname === `/api/matches/${matchId}`) {
        const detail = resolveDetail();
        return detail
          ? jsonResponse(detail)
          : jsonResponse({ detail: "Match not found" }, 404);
      }
      if (parsed.pathname === `/api/matches/${matchId}/balls`) {
        const since = Number(parsed.searchParams.get("since") ?? 0);
        return jsonResponse({ balls: await balls(since) });
      }
      if (parsed.pathname === `/api/matches/${matchId}/scorecard`) {
        const scorecard = resolveScorecard();
        return scorecard
          ? jsonResponse(scorecard)
          : jsonResponse({ detail: "No match cycle" }, 404);
      }
      if (parsed.pathname === `/api/matches/${matchId}/stats`) {
        const stats = resolveStats();
        return stats
          ? jsonResponse(stats)
          : jsonResponse({ detail: "No match cycle" }, 404);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });
  return { spy, calls, matchId };
}

async function waitForSocket(index = 0): Promise<FakeWebSocket> {
  await waitFor(() => {
    expect(FakeWebSocket.instances.length).toBeGreaterThan(index);
  });
  const socket = FakeWebSocket.instances[index];
  if (!socket) throw new Error(`WebSocket ${index} was not created`);
  return socket;
}

function connectionStatus(): string | null {
  return screen.getByRole("status").getAttribute("data-connection-status");
}

function connectionRegion(): HTMLElement {
  return screen.getByRole("status");
}

function feedList(): HTMLElement {
  return screen.getByRole("list", {
    name: /ball-by-ball delivery feed/i,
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

describe("Match centre", () => {
  it("initial syncs, connects with stream_ready, and applies authoritative live events", async () => {
    const { calls } = installApi();
    renderApp({ route: "/matches/demo" });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Mumbai Mavericks vs Chennai Chargers",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    expect(screen.getAllByText("5/0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Simulated demo").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Rohan Iyer").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Arjun Mehta").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Suresh Babu").length).toBeGreaterThan(0);

    const feed = feedList();
    expect(within(feed).getAllByRole("listitem")).toHaveLength(2);
    expect(within(feed).getByText("#2")).toBeInTheDocument();
    expect(within(feed).getByText("#1")).toBeInTheDocument();
    expect(within(feed).getAllByText("Four").length).toBeGreaterThan(0);

    expect(calls).toContain("/api/matches/demo");
    expect(calls).toContain("/api/matches/demo/balls?since=0");
    expect(calls).toContain("/api/matches/demo/scorecard");
    expect(calls.indexOf("/api/matches/demo")).toBeLessThan(
      calls.indexOf("/api/matches/demo/balls?since=0"),
    );

    const socket = await waitForSocket();
    const wsUrl = new URL(socket.url);
    expect(wsUrl.pathname).toBe("/ws");
    expect(wsUrl.searchParams.get("matchId")).toBe("demo");
    expect(wsUrl.searchParams.get("since")).toBe("2");
    expect(wsUrl.searchParams.get("ready")).toBe("1");
    expect(connectionStatus()).toBe("connecting");

    act(() => socket.open());
    expect(connectionStatus()).toBe("syncing");
    act(() => socket.serverSend(streamReady(2, 2)));
    expect(connectionStatus()).toBe("live");
    expect(within(connectionRegion()).getByText("Live")).toBeInTheDocument();

    const liveEvent = makeBallEvent(3, {
      score: {
        total_runs: 17,
        wickets: 1,
        legal_balls: 3,
        overs: "0.3",
      },
      innings_state: {
        striker_id: "p3",
        non_striker_id: "p2",
        bowler_id: "p8",
        run_rate: 34,
      },
    });
    act(() => socket.serverSend(liveEvent));

    expect(screen.getAllByText("17/1").length).toBeGreaterThan(0);
    expect(screen.getByText(/0\.3 overs · RR 34\.00/)).toBeInTheDocument();
    expect(screen.getByText("Kabir Singh")).toBeInTheDocument();
    expect(screen.getByText("Ajay Deshpande")).toBeInTheDocument();
    expect(screen.queryByText(/persisted delivery/)).toBeNull();
    const updatedFeed = feedList();
    expect(within(updatedFeed).getAllByRole("listitem")).toHaveLength(3);
    expect(within(updatedFeed).getByText("#3")).toBeInTheDocument();
    expect(within(updatedFeed).getByText("Six")).toBeInTheDocument();

    // Duplicate and stale sequence numbers never change score or feed order.
    act(() => {
      socket.serverSend(liveEvent);
      socket.serverSend(makeBallEvent(2));
    });
    expect(within(feedList()).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getAllByText("17/1").length).toBeGreaterThan(0);
    expect(connectionStatus()).toBe("live");
  });

  it("fetches only a bounded window and replays deliveries newer than the window", async () => {
    const windowBalls = [
      makeBallItem(99, {
        over_number: 17,
        delivery_in_over: 1,
        legal_ball_in_over: 97,
      }),
      makeBallItem(100, {
        over_number: 17,
        delivery_in_over: 2,
        legal_ball_in_over: 98,
      }),
    ];
    const { calls } = installApi({
      detail: makeDetail({ last_seq: 100 }),
      scorecard: makeScorecard({
        innings: [
          makeInnings({
            total_runs: 20,
            legal_balls: 5,
            overs: "0.5",
            run_rate: 24,
            total_deliveries: 5,
            last_seq: 103,
          }),
        ],
      }),
      balls: (since) => (since === 40 ? windowBalls : []),
    });
    renderApp({ route: "/matches/demo" });

    expect(await screen.findByText(/0\.5 overs · RR 24\.00/)).toBeInTheDocument();
    expect(calls).toContain("/api/matches/demo/balls?since=40");
    expect(
      calls.some((url) => url.includes("/balls?since=0")),
    ).toBe(false);

    const socket = await waitForSocket();
    const wsUrl = new URL(socket.url);
    expect(wsUrl.searchParams.get("since")).toBe("100");
    expect(within(feedList()).getAllByRole("listitem")).toHaveLength(2);

    act(() => {
      socket.open();
      socket.serverSend(
        makeBallEvent(101, {
          innings_id: "innings-1",
          score: { total_runs: 20, wickets: 0, legal_balls: 5, overs: "0.5" },
          innings_state: {
            striker_id: "p2",
            non_striker_id: "p1",
            bowler_id: "p7",
            run_rate: 24,
          },
        }),
      );
      socket.serverSend(
        makeBallEvent(102, {
          innings_id: "innings-1",
          score: { total_runs: 20, wickets: 0, legal_balls: 5, overs: "0.5" },
          innings_state: {
            striker_id: "p2",
            non_striker_id: "p1",
            bowler_id: "p7",
            run_rate: 24,
          },
        }),
      );
      socket.serverSend(
        makeBallEvent(103, {
          innings_id: "innings-1",
          score: { total_runs: 20, wickets: 0, legal_balls: 5, overs: "0.5" },
          innings_state: {
            striker_id: "p2",
            non_striker_id: "p1",
            bowler_id: "p7",
            run_rate: 24,
          },
        }),
      );
      socket.serverSend(streamReady(100, 103));
    });

    const feed = feedList();
    expect(within(feed).getAllByRole("listitem")).toHaveLength(5);
    for (const seq of [99, 100, 101, 102, 103]) {
      expect(within(feed).getByText(`#${seq}`)).toBeInTheDocument();
    }
    // The scorecard snapshot already reflects seq 103, so replayed frames
    // after it never roll the authoritative score backwards.
    expect(screen.getAllByText("20/0").length).toBeGreaterThan(0);
    expect(connectionStatus()).toBe("live");
  });

  it("buffers a gap, shows recovery, replays missing balls once and refreshes the scorecard", async () => {
    let currentScorecard = makeScorecard();
    let resolveGap: ((balls: BallItem[]) => void) | null = null;
    const ballRequests: number[] = [];
    installApi({
      scorecard: () => currentScorecard,
      balls: (since) => {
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
    renderApp({ route: "/matches/demo" });
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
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
        }),
      );
    });

    await waitFor(() => {
      expect(connectionStatus()).toBe("recovering");
    });
    expect(within(connectionRegion()).getByText("Catching up")).toBeInTheDocument();
    expect(ballRequests).toContain(2);
    expect(within(feedList()).getAllByRole("listitem")).toHaveLength(2);
    expect(resolveGap).not.toBeNull();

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
    await act(async () => {
      (
        resolveGap as unknown as (balls: BallItem[]) => void
      )([
        makeBallItem(3, {
          delivery_in_over: 3,
          legal_ball_in_over: 3,
          batter_runs: 1,
          total_runs: 1,
          delivery_type: "runs",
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
      expect(connectionStatus()).toBe("live");
      expect(screen.getAllByText("17/1").length).toBeGreaterThan(0);
    });
    const feed = feedList();
    expect(within(feed).getAllByRole("listitem")).toHaveLength(4);
    for (const seq of [1, 2, 3, 4]) {
      expect(
        within(feed).getAllByText(`#${seq}`).length,
      ).toBe(1);
    }
    expect(screen.getByText(/0\.4 overs · RR 25\.50/)).toBeInTheDocument();
    expect(ballRequests.filter((since) => since === 2)).toHaveLength(1);
  });

  it("shows reconnecting (never live) and resumes with since on close 1011", async () => {
    installApi();
    renderApp({ route: "/matches/demo" });
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const firstSocket = await waitForSocket();
    act(() => {
      firstSocket.open();
      firstSocket.serverSend(streamReady(2, 2));
      firstSocket.serverSend(makeBallEvent(3));
    });
    expect(connectionStatus()).toBe("live");
    expect(screen.getAllByText("11/0").length).toBeGreaterThan(0);

    act(() => firstSocket.serverClose(1011));
    expect(connectionStatus()).toBe("reconnecting");
    expect(within(connectionRegion()).queryByText("Live")).toBeNull();
    expect(within(connectionRegion()).getByText("Reconnecting")).toBeInTheDocument();
    expect(screen.getByText("close 1011")).toBeInTheDocument();

    await waitFor(
      () => {
        expect(FakeWebSocket.instances).toHaveLength(2);
      },
      { timeout: 2500 },
    );
    const secondSocket = FakeWebSocket.instances[1];
    if (!secondSocket) throw new Error("Reconnect socket missing");
    const wsUrl = new URL(secondSocket.url);
    expect(wsUrl.searchParams.get("since")).toBe("3");
    expect(wsUrl.searchParams.get("ready")).toBe("1");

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
      expect(connectionStatus()).toBe("live");
      expect(screen.getAllByText("17/0").length).toBeGreaterThan(0);
    });
    const feed = feedList();
    expect(within(feed).getAllByRole("listitem")).toHaveLength(4);
    expect(within(feed).getAllByText("#3")).toHaveLength(1);
    expect(within(feed).getByText("#4")).toBeInTheDocument();
  });

  it("does not show live until stream_ready is received", async () => {
    installApi();
    renderApp({ route: "/matches/demo" });
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const socket = await waitForSocket();

    act(() => socket.open());
    expect(connectionStatus()).toBe("syncing");
    act(() => socket.serverSend(makeBallEvent(3)));
    // A replay frame alone is not proof that replay finished.
    expect(connectionStatus()).toBe("syncing");
    expect(within(connectionRegion()).queryByText("Live")).toBeNull();

    act(() => socket.serverSend(streamReady(2, 3)));
    expect(connectionStatus()).toBe("live");
    expect(within(connectionRegion()).getByText("Live")).toBeInTheDocument();
  });

  it("forces a REST resync when a WebSocket frame fails validation", async () => {
    const { calls } = installApi();
    renderApp({ route: "/matches/demo" });
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
    });
    expect(connectionStatus()).toBe("live");

    act(() => {
      // Missing score/innings fields: the parser rejects it, so the client
      // cannot know whether it carried seq 3. It must reconcile over REST.
      socket.serverSend({ type: "ball", match_id: "demo", seq: 3 });
    });

    await waitFor(() => {
      expect(calls).toContain("/api/matches/demo/balls?since=2");
    });
  });

  it("stops retrying on a non-retryable close code", async () => {
    installApi();
    renderApp({ route: "/matches/demo" });
    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
      socket.serverClose(4404);
    });
    expect(connectionStatus()).toBe("unavailable");
    expect(within(connectionRegion()).getByText("Feed unavailable")).toBeInTheDocument();
    expect(within(connectionRegion()).queryByText("Live")).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 700));
    expect(FakeWebSocket.instances).toHaveLength(1);
  });

  it("renders a not-found state without opening a socket", async () => {
    installApi({ matchId: "missing", detail: null });
    renderApp({ route: "/matches/missing" });

    expect(
      await screen.findByRole("heading", { name: "Match not found" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /back to live matches/i })).toHaveAttribute(
      "href",
      "/",
    );
    expect(FakeWebSocket.instances).toHaveLength(0);
  });

  it("switches between Overview, Scorecard, Commentary and Stats tabs with real data", async () => {
    const user = userEvent.setup();
    const { calls } = installApi();
    renderApp({ route: "/matches/demo" });

    expect(await screen.findByText(/0\.2 overs · RR 15\.00/)).toBeInTheDocument();
    const tablist = screen.getByRole("tablist", {
      name: "Match centre sections",
    });
    const overviewTab = within(tablist).getByRole("tab", { name: "Overview" });
    const scorecardTab = within(tablist).getByRole("tab", { name: "Scorecard" });
    const commentaryTab = within(tablist).getByRole("tab", { name: "Commentary" });
    const statsTab = within(tablist).getByRole("tab", { name: "Stats" });

    expect(overviewTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("prediction-panel")).toBeInTheDocument();
    expect(screen.getByTestId("chat-panel")).toBeInTheDocument();
    expect(calls).not.toContain("/api/matches/demo/stats");

    await user.click(scorecardTab);
    expect(scorecardTab).toHaveAttribute("aria-selected", "true");
    expect(overviewTab).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tabpanel")).toHaveAttribute(
      "aria-labelledby",
      "match-tab-scorecard",
    );
    expect(
      screen.getByRole("table", {
        name: /batting card for mumbai mavericks/i,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("table", {
        name: /bowling card for chennai chargers/i,
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Suresh Babu")).toBeInTheDocument();

    await user.click(commentaryTab);
    expect(screen.getByTestId("commentary-panel")).toBeInTheDocument();
    expect(screen.getByTestId("innings-summary-panel")).toBeInTheDocument();
    expect(screen.queryByTestId("prediction-panel")).toBeNull();

    await user.click(statsTab);
    const statsPanel = await screen.findByTestId("match-stats-panel");
    expect(within(statsPanel).getByText("Numbers from the middle")).toBeInTheDocument();
    expect(within(statsPanel).getByText("Runs", { selector: "p" })).toBeInTheDocument();
    expect(within(statsPanel).getByText("Run rate", { selector: "p" })).toBeInTheDocument();
    expect(within(statsPanel).getAllByText("15.00").length).toBeGreaterThan(0);
    expect(within(statsPanel).getByText("Innings 1")).toBeInTheDocument();
    expect(calls).toContain("/api/matches/demo/stats");

    // Keyboard navigation moves to the next tab (wrapping back to Overview).
    await user.keyboard("{ArrowRight}");
    expect(overviewTab).toHaveAttribute("aria-selected", "true");
    expect(overviewTab).toHaveFocus();
    expect(screen.getByTestId("prediction-panel")).toBeInTheDocument();
  });

  it("shows a retryable error on the Stats tab when stats cannot load", async () => {
    const user = userEvent.setup();
    let statsAvailable = false;
    installApi({
      stats: () => {
        if (!statsAvailable) return null;
        return makeStats({ total_runs: 42, overs: "4.1", run_rate: 10.08 });
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByText(/0\.2 overs · RR 15\.00/);

    await user.click(screen.getByRole("tab", { name: "Stats" }));
    expect(
      await screen.findByText("Could not load match stats", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("No match cycle")).toBeInTheDocument();

    statsAvailable = true;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await within(await screen.findByTestId("match-stats-panel")).findByText(
        "10.08",
      ),
    ).toBeInTheDocument();
  });
});
