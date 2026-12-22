import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PredictionPanel } from "../components/matches/PredictionPanel";
import { useAuthStore } from "../store/authStore";
import type {
  ChatHistoryResponse,
  ChatMessageItem,
  LeaderboardEntry,
  LeaderboardResponse,
  PredictionItem,
  PredictionRequest,
  PredictionStateResponse,
} from "../types/api";
import {
  initialBalls,
  makeDetail,
  makeScorecard,
  streamReady,
  makeBallEvent,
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

interface CapturedCall {
  path: string;
  pathname: string;
  searchParams: URLSearchParams;
  method: string;
  body: unknown;
  headers: Record<string, string>;
}

type HandlerResult<T> = T | Response | Promise<T | Response>;

interface EngagementApiOptions {
  predictions?: () => HandlerResult<PredictionStateResponse>;
  leaderboard?: () => HandlerResult<LeaderboardResponse>;
  chatHistory?: (
    params: URLSearchParams,
  ) => HandlerResult<ChatHistoryResponse>;
  postPrediction?: (
    body: PredictionRequest,
  ) => HandlerResult<PredictionItem>;
  postChat?: (body: { text: string }) => HandlerResult<ChatMessageItem>;
}

async function respond<T>(value: HandlerResult<T>): Promise<Response> {
  const resolved = await value;
  return resolved instanceof Response ? resolved : jsonResponse(resolved);
}

function responseWithHeaders(
  body: unknown,
  status: number,
  headers: Record<string, string>,
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function installEngagementApi(options: EngagementApiOptions = {}) {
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
        path: `${parsed.pathname}${parsed.search}`,
        pathname: parsed.pathname,
        searchParams: parsed.searchParams,
        method: init?.method ?? "GET",
        body: typeof rawBody === "string" ? JSON.parse(rawBody) : undefined,
        headers,
      };
      calls.push(call);
      const method = call.method;

      if (parsed.pathname === "/api/auth/me") {
        return jsonResponse({
          id: "fan-1",
          email: "fan@example.com",
          name: "Test Fan",
          role: "fan",
        });
      }
      if (parsed.pathname === "/api/matches/demo") {
        return jsonResponse(makeDetail());
      }
      if (parsed.pathname === "/api/matches/demo/balls") {
        const since = Number(parsed.searchParams.get("since") ?? 0);
        return jsonResponse({
          balls: initialBalls().filter((ball) => ball.seq > since),
        });
      }
      if (parsed.pathname === "/api/matches/demo/scorecard") {
        return jsonResponse(makeScorecard());
      }
      if (parsed.pathname === "/api/matches/demo/predictions") {
        if (method === "POST") {
          if (!options.postPrediction) {
            return jsonResponse({ detail: "Not mocked" }, 500);
          }
          return respond(
            options.postPrediction(call.body as PredictionRequest),
          );
        }
        if (!options.predictions) {
          return jsonResponse(makePredictionState({ open_over: 2 }));
        }
        return respond(options.predictions());
      }
      if (parsed.pathname === "/api/matches/demo/leaderboard") {
        if (!options.leaderboard) {
          return jsonResponse(makeLeaderboard());
        }
        return respond(options.leaderboard());
      }
      if (parsed.pathname === "/api/matches/demo/chat") {
        if (method === "POST") {
          if (!options.postChat) {
            return jsonResponse({ detail: "Not mocked" }, 500);
          }
          return respond(options.postChat(call.body as { text: string }));
        }
        if (!options.chatHistory) {
          return jsonResponse({ messages: [], limit: 50, has_more: false });
        }
        return respond(options.chatHistory(parsed.searchParams));
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });
  return { spy, calls };
}

function makePredictionItem(
  overrides: Partial<PredictionItem> = {},
): PredictionItem {
  return {
    id: "pred-1",
    match_id: "demo",
    cycle_id: "cycle-1",
    cycle_number: 1,
    innings_id: "innings-1",
    innings_number: 1,
    over_number: 4,
    bucket: "6-10",
    status: "pending",
    points: null,
    is_exact: null,
    is_correct: null,
    actual_runs: null,
    actual_bucket: null,
    created_at: "2026-12-21T10:00:00Z",
    scored_at: null,
    ...overrides,
  };
}

function makePredictionState(
  overrides: Partial<PredictionStateResponse> = {},
): PredictionStateResponse {
  return {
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
    ...overrides,
  };
}

function makeLeaderboardEntry(
  overrides: Partial<LeaderboardEntry> = {},
): LeaderboardEntry {
  return {
    rank: 1,
    user_id: "u-1",
    name: "Asha Rao",
    total_points: 20,
    predictions_made: 3,
    exact_predictions: 1,
    correct_predictions: 2,
    accuracy: 66.67,
    ...overrides,
  };
}

function makeLeaderboard(
  overrides: Partial<LeaderboardResponse> = {},
): LeaderboardResponse {
  return {
    match_id: "demo",
    entries: [],
    total: 0,
    limit: null,
    offset: 0,
    current_user: null,
    ...overrides,
  };
}

function makeChatMessage(
  overrides: Partial<ChatMessageItem> = {},
): ChatMessageItem {
  return {
    id: "msg-1",
    match_id: "demo",
    user: { name: "Asha Rao" },
    text: "Welcome to the match thread",
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function signIn() {
  useAuthStore.setState({
    token: "fan-token",
    user: {
      id: "fan-1",
      email: "fan@example.com",
      name: "Test Fan",
      role: "fan",
    },
  });
}

async function waitForSocket(index = 0): Promise<FakeWebSocket> {
  await waitFor(() => {
    expect(FakeWebSocket.instances.length).toBeGreaterThan(index);
  });
  const socket = FakeWebSocket.instances[index];
  if (!socket) throw new Error(`WebSocket ${index} was not created`);
  return socket;
}

function getCalls(
  calls: CapturedCall[],
  pathname: string,
  method: string,
): CapturedCall[] {
  return calls.filter(
    (call) => call.pathname === pathname && call.method === method,
  );
}

function chatPanel(): HTMLElement {
  return screen.getByTestId("chat-panel");
}

function leaderboardPanel(): HTMLElement {
  return screen.getByTestId("leaderboard-panel");
}

function predictionPanel(): HTMLElement {
  return screen.getByTestId("prediction-panel");
}

function chatMessagesList(): HTMLElement {
  return within(chatPanel()).getByRole("list", { name: "Fan chat messages" });
}

function chatConnectionState(): string | null {
  return (
    chatPanel()
      .querySelector("[data-chat-connection]")
      ?.getAttribute("data-chat-connection") ?? null
  );
}

beforeEach(() => {
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket as unknown as typeof WebSocket);
  localStorage.clear();
  useAuthStore.setState({ token: null, user: null });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Prediction panel", () => {
  it("shows an unauthenticated prompt and public leaderboard/chat without auth-only calls", async () => {
    const { calls } = installEngagementApi({
      leaderboard: () =>
        makeLeaderboard({
          entries: [makeLeaderboardEntry()],
          total: 1,
        }),
      chatHistory: () => ({
        messages: [makeChatMessage()],
        limit: 50,
        has_more: false,
      }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute(
        "data-state",
        "unauthenticated",
      );
    });
    expect(
      within(predictionPanel()).getByText("Sign in to predict the next over"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByRole("link", { name: "Log in to play" }),
    ).toHaveAttribute("href", "/login");
    expect(
      getCalls(calls, "/api/matches/demo/predictions", "GET"),
    ).toHaveLength(0);

    await within(leaderboardPanel()).findByText("Asha Rao");
    expect(
      within(leaderboardPanel()).getByText(/track your own position/i),
    ).toBeInTheDocument();

    await within(chatPanel()).findByText("Welcome to the match thread");
    expect(
      within(chatPanel()).getByText("Log in to join the fan chat"),
    ).toBeInTheDocument();
    expect(
      within(chatPanel()).queryByLabelText(/^message$/i),
    ).toBeNull();

    const socket = await waitForSocket();
    expect(chatConnectionState()).toBe("connecting");
    act(() => socket.open());
    expect(chatConnectionState()).toBe("syncing");
    act(() => socket.serverSend(streamReady(2, 2)));
    await waitFor(() => expect(chatConnectionState()).toBe("live"));
    expect(within(chatMessagesList()).getAllByRole("listitem")).toHaveLength(1);
  });

  it("submits a prediction for the open over and shows submitting then accepted states", async () => {
    signIn();
    const user = userEvent.setup();
    const gate = deferred<Response>();
    let currentState = makePredictionState({ open_over: 4 });
    let postedBody: PredictionRequest | null = null;
    const { calls } = installEngagementApi({
      predictions: () => currentState,
      postPrediction: (body) => {
        postedBody = body;
        return gate.promise;
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "open");
    });
    expect(
      within(predictionPanel()).getByText("Open · Over 4 · Innings 1"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByTestId("prediction-backend-state"),
    ).toHaveTextContent("Backend state · Cycle 1 · Innings 1 · Open over 4");
    expect(
      within(predictionPanel()).getAllByRole("radio"),
    ).toHaveLength(3);
    expect(
      within(predictionPanel()).getByText(
        "How many runs will Over 4 concede?",
      ),
    ).toBeInTheDocument();

    await user.click(
      within(predictionPanel()).getByRole("radio", { name: "6-10 runs" }),
    );
    const submit = within(predictionPanel()).getByRole("button", {
      name: "Lock in prediction",
    });
    expect(submit).toBeEnabled();
    await user.click(submit);

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "submitting");
    });
    expect(
      within(predictionPanel()).getByRole("button", {
        name: /Submitting prediction/,
      }),
    ).toBeDisabled();
    await waitFor(() => {
      expect(postedBody).toEqual({ innings: 1, over: 4, bucket: "6-10" });
    });
    const postCall = getCalls(
      calls,
      "/api/matches/demo/predictions",
      "POST",
    )[0];
    expect(postCall?.headers.authorization).toBe("Bearer fan-token");
    expect(postCall?.body).toEqual({ innings: 1, over: 4, bucket: "6-10" });

    const accepted = makePredictionItem({
      id: "pred-accepted",
      over_number: 4,
      bucket: "6-10",
    });
    currentState = makePredictionState({
      open_over: 4,
      open_over_state: "submitted",
      my_prediction: accepted,
      history: [accepted],
    });
    await act(async () => {
      gate.resolve(jsonResponse(accepted));
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "accepted");
    });
    expect(
      within(predictionPanel()).getByText(
        /Prediction accepted for Over 4/,
      ),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByText("6–10 runs"),
    ).toBeInTheDocument();
  });

  it("shows an already-submitted prediction and locks the inputs", async () => {
    signIn();
    const existing = makePredictionItem({
      id: "pred-existing",
      over_number: 4,
      bucket: "0-5",
    });
    installEngagementApi({
      predictions: () =>
        makePredictionState({
          open_over: 4,
          open_over_state: "submitted",
          my_prediction: existing,
          history: [existing],
        }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute(
        "data-state",
        "already-submitted",
      );
    });
    expect(
      within(predictionPanel()).getByText("Already submitted · Over 4"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByText("0–5 runs"),
    ).toBeInTheDocument();
    expect(within(predictionPanel()).queryByRole("radio")).toBeNull();
  });

  it("renders locked, calculating, over-completed and revealed states from backend state", () => {
    const props = {
      isLoading: false,
      isFetching: false,
      error: null,
      isAuthenticated: true,
      onSubmit: async () => makePredictionItem(),
      onRefresh: () => undefined,
    };

    const locked = render(
      <PredictionPanel
        {...props}
        state={makePredictionState({
          open_over: null,
          open_over_state: "unavailable",
          innings_number: 1,
        })}
      />,
    );
    expect(predictionPanel()).toHaveAttribute("data-state", "locked");
    expect(
      within(predictionPanel()).getByText("Predictions are locked right now"),
    ).toBeInTheDocument();
    locked.unmount();

    const pending = makePredictionItem({
      id: "pred-pending",
      over_number: 3,
      bucket: "11+",
    });
    const calculating = render(
      <PredictionPanel
        {...props}
        state={makePredictionState({
          open_over: null,
          open_over_state: "unavailable",
          innings_number: 1,
          history: [pending],
        })}
      />,
    );
    expect(predictionPanel()).toHaveAttribute("data-state", "calculating");
    expect(
      within(predictionPanel()).getByText(/Calculating Over 3 result/),
    ).toBeInTheDocument();
    calculating.unmount();

    const settled = makePredictionItem({
      id: "pred-settled",
      over_number: 3,
      bucket: "6-10",
      status: "scored",
      points: 10,
      is_exact: true,
      is_correct: true,
      actual_runs: 8,
      actual_bucket: "6-10",
      scored_at: "2026-12-21T10:03:00Z",
    });
    render(
      <PredictionPanel
        {...props}
        state={makePredictionState({
          open_over: null,
          open_over_state: "unavailable",
          innings_number: 1,
          last_settled: settled,
          history: [settled],
          total_points: 10,
        })}
      />,
    );
    expect(predictionPanel()).toHaveAttribute("data-state", "over-completed");
    expect(
      within(predictionPanel()).getByText("Revealed · Over completed"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByTestId("last-settled-points"),
    ).toHaveTextContent("+10 pts");
    expect(
      within(predictionPanel()).getByText("8 runs (6-10)"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByText("Exact bucket — 10 points"),
    ).toBeInTheDocument();
    expect(
      within(predictionPanel()).getByTestId("prediction-total-points"),
    ).toHaveTextContent("10");
    expect(
      within(predictionPanel()).getByText("Exact · +10 pts"),
    ).toBeInTheDocument();
  });

  it("shows an API error with retry and recovers on refresh", async () => {
    signIn();
    const user = userEvent.setup();
    let attempts = 0;
    installEngagementApi({
      predictions: () => {
        attempts += 1;
        if (attempts === 1) {
          return jsonResponse(
            { detail: "Prediction service unavailable" },
            500,
          );
        }
        return makePredictionState({ open_over: 4 });
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "error");
    });
    const alert = within(predictionPanel()).getByRole("alert");
    expect(alert).toHaveTextContent("Could not load prediction state");
    expect(alert).toHaveTextContent("Prediction service unavailable");

    await user.click(
      within(predictionPanel()).getByRole("button", { name: "Try again" }),
    );
    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "open");
    });
    expect(attempts).toBeGreaterThanOrEqual(2);
  });

  it("handles a late 409 rejection by refreshing backend state and keeping the notice", async () => {
    signIn();
    const user = userEvent.setup();
    let currentState = makePredictionState({ open_over: 4 });
    const { calls } = installEngagementApi({
      predictions: () => currentState,
      postPrediction: () => {
        currentState = makePredictionState({ open_over: 5 });
        return jsonResponse(
          { detail: "Over 4 has already started; predictions are locked." },
          409,
        );
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute("data-state", "open");
    });

    await user.click(
      within(predictionPanel()).getByRole("radio", { name: "11+ runs" }),
    );
    await user.click(
      within(predictionPanel()).getByRole("button", {
        name: "Lock in prediction",
      }),
    );

    await waitFor(() => {
      expect(
        within(predictionPanel()).getByTestId("prediction-late-rejection"),
      ).toHaveTextContent("Over 4 has already started; predictions are locked.");
    });
    expect(
      within(predictionPanel()).getByTestId("prediction-late-rejection"),
    ).toHaveTextContent("Refreshing the latest prediction state.");
    await waitFor(() => {
      expect(
        within(predictionPanel()).getByTestId("prediction-backend-state"),
      ).toHaveTextContent("Open over 5");
    });
    expect(
      getCalls(calls, "/api/matches/demo/predictions", "GET").length,
    ).toBeGreaterThanOrEqual(2);
    expect(
      within(predictionPanel()).getByText("Open · Over 5 · Innings 1"),
    ).toBeInTheDocument();
  });

  it("refreshes prediction state when the live feed starts the open over", async () => {
    signIn();
    const pending = makePredictionItem({
      id: "pred-over-4",
      over_number: 4,
      bucket: "6-10",
    });
    let currentState = makePredictionState({
      open_over: 4,
      open_over_state: "submitted",
      my_prediction: pending,
      history: [pending],
    });
    const { calls } = installEngagementApi({
      predictions: () => currentState,
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await waitFor(() => {
      expect(predictionPanel()).toHaveAttribute(
        "data-state",
        "already-submitted",
      );
    });

    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => {
      expect(
        getCalls(calls, "/api/matches/demo/predictions", "GET").length,
      ).toBeGreaterThanOrEqual(2);
    });

    currentState = makePredictionState({
      open_over: 5,
      open_over_state: "open",
      history: [pending],
    });
    act(() => {
      socket.serverSend(
        makeBallEvent(3, {
          innings_number: 1,
          over_number: 4,
          delivery_in_over: 1,
          legal_ball_in_over: 1,
          score: { total_runs: 11, wickets: 0, legal_balls: 3, overs: "0.3" },
        }),
      );
    });

    await waitFor(() => {
      expect(
        within(predictionPanel()).getByText(/Calculating Over 4 result/),
      ).toBeInTheDocument();
    });
    expect(predictionPanel()).toHaveAttribute("data-state", "open");
    expect(
      within(predictionPanel()).getByText("Open · Over 5 · Innings 1"),
    ).toBeInTheDocument();
  });
});

describe("Leaderboard panel", () => {
  it("shows loading, an API error with retry, and the empty board state", async () => {
    const first = deferred<Response>();
    const user = userEvent.setup();
    let calls = 0;
    installEngagementApi({
      leaderboard: () => {
        calls += 1;
        if (calls === 1) return first.promise;
        return makeLeaderboard();
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(
        within(leaderboardPanel()).getByText("Loading leaderboard…"),
      ).toBeInTheDocument();
    });
    expect(leaderboardPanel()).toHaveAttribute("aria-busy", "true");

    await act(async () => {
      first.resolve(
        jsonResponse({ detail: "Leaderboard unavailable" }, 500),
      );
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(
        within(leaderboardPanel()).getByRole("alert"),
      ).toHaveTextContent("Could not load the leaderboard");
    });
    expect(
      within(leaderboardPanel()).getByRole("alert"),
    ).toHaveTextContent("Leaderboard unavailable");

    await user.click(
      within(leaderboardPanel()).getByRole("button", { name: "Try again" }),
    );
    await waitFor(() => {
      expect(
        within(leaderboardPanel()).getByText("No points on the board yet"),
      ).toBeInTheDocument();
    });
    expect(
      within(leaderboardPanel()).getByText("0 fans"),
    ).toBeInTheDocument();
  });

  it("renders tied ranks, statistics and the current fan's position", async () => {
    signIn();
    const currentFan = makeLeaderboardEntry({
      rank: 3,
      user_id: "fan-1",
      name: "Test Fan",
      total_points: 10,
      predictions_made: 2,
      exact_predictions: 0,
      correct_predictions: 1,
      accuracy: 50,
    });
    installEngagementApi({
      leaderboard: () =>
        makeLeaderboard({
          entries: [
            makeLeaderboardEntry({
              rank: 1,
              user_id: "u-1",
              name: "Asha Rao",
              total_points: 30,
              predictions_made: 4,
              exact_predictions: 2,
              correct_predictions: 3,
              accuracy: 75,
            }),
            makeLeaderboardEntry({
              rank: 1,
              user_id: "u-2",
              name: "Vikram Sen",
              total_points: 30,
              predictions_made: 5,
              exact_predictions: 2,
              correct_predictions: 3,
              accuracy: 60,
            }),
            currentFan,
          ],
          total: 25,
          limit: 20,
          current_user: currentFan,
        }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await within(leaderboardPanel()).findByText("Asha Rao");
    expect(
      within(leaderboardPanel()).getByText("25 fans"),
    ).toBeInTheDocument();
    const table = within(leaderboardPanel()).getByRole("table", {
      name: /Prediction leaderboard ranked by total points/i,
    });
    expect(
      within(table).getAllByRole("row").length,
    ).toBeGreaterThanOrEqual(4);
    for (const label of [
      "Rank",
      "Fan",
      "Points",
      "Made",
      "Correct",
      "Exact",
      "Accuracy",
    ]) {
      expect(
        within(table).getByRole("columnheader", { name: label }),
      ).toBeInTheDocument();
    }

    const ashaRow = within(table).getByText("Asha Rao").closest("tr");
    expect(ashaRow).not.toBeNull();
    if (!ashaRow) throw new Error("Asha row missing");
    expect(within(ashaRow).getByText("30")).toBeInTheDocument();
    expect(within(ashaRow).getByText("4")).toBeInTheDocument();
    expect(within(ashaRow).getByText("75%")).toBeInTheDocument();
    const vikramRow = within(table).getByText("Vikram Sen").closest("tr");
    expect(vikramRow).not.toBeNull();
    if (!vikramRow) throw new Error("Vikram row missing");
    expect(within(vikramRow).getByText("1")).toBeInTheDocument();

    const fanRow = within(table).getByText("Test Fan").closest("tr");
    expect(fanRow).not.toBeNull();
    if (!fanRow) throw new Error("Current fan row missing");
    expect(fanRow).toHaveAttribute("data-current-user", "true");
    expect(within(fanRow).getByText("You")).toBeInTheDocument();
    expect(within(fanRow).getByText("50%")).toBeInTheDocument();

    const position = within(leaderboardPanel()).getByTestId(
      "current-fan-position",
    );
    expect(position).toHaveTextContent("Test Fan");
    expect(position).toHaveTextContent("10 pts · 1/2 correct · 50%");
  });

  it("refreshes from the API on WebSocket leaderboard events without duplicating rows", async () => {
    signIn();
    let updated = false;
    const { calls } = installEngagementApi({
      leaderboard: () =>
        makeLeaderboard({
          entries: [
            makeLeaderboardEntry({
              rank: 1,
              user_id: "u-1",
              name: "Asha Rao",
              total_points: updated ? 30 : 20,
            }),
            makeLeaderboardEntry({
              rank: 2,
              user_id: "u-2",
              name: "Vikram Sen",
              total_points: 3,
            }),
          ],
          total: 2,
          current_user: makeLeaderboardEntry({
            rank: 2,
            user_id: "fan-1",
            name: "Test Fan",
            total_points: 3,
          }),
        }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(leaderboardPanel()).findByText("Asha Rao");

    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => {
      expect(
        getCalls(calls, "/api/matches/demo/leaderboard", "GET").length,
      ).toBeGreaterThanOrEqual(2);
    });
    await waitFor(() => expect(chatConnectionState()).toBe("live"));

    const leaderboardBefore = getCalls(
      calls,
      "/api/matches/demo/leaderboard",
      "GET",
    ).length;
    const predictionsBefore = getCalls(
      calls,
      "/api/matches/demo/predictions",
      "GET",
    ).length;
    updated = true;
    act(() => {
      socket.serverSend({ type: "leaderboard", match_id: "demo" });
      socket.serverSend({ type: "leaderboard", match_id: "demo" });
    });

    await waitFor(() => {
      expect(
        getCalls(calls, "/api/matches/demo/leaderboard", "GET").length,
      ).toBeGreaterThan(leaderboardBefore);
      expect(
        getCalls(calls, "/api/matches/demo/predictions", "GET").length,
      ).toBeGreaterThan(predictionsBefore);
    });
    await waitFor(() => {
      const table = within(leaderboardPanel()).getByRole("table", {
        name: /Prediction leaderboard ranked by total points/i,
      });
      const rows = within(table).getAllByRole("row").slice(1);
      expect(rows).toHaveLength(2);
      expect(rows[0]).toHaveTextContent("Asha Rao");
      expect(rows[0]).toHaveTextContent("30");
    });
    expect(
      within(leaderboardPanel()).getAllByText("Asha Rao"),
    ).toHaveLength(1);
  });
});

describe("Chat panel", () => {
  it("loads history with a loading state, safely renders text, and paginates older messages", async () => {
    const user = userEvent.setup();
    const initial = deferred<Response>();
    const first = makeChatMessage({
      id: "msg-1",
      user: { name: "Asha Rao" },
      text: "<script>alert(\"x\")</script>",
      created_at: "2026-12-21T10:00:00Z",
    });
    const second = makeChatMessage({
      id: "msg-2",
      user: { name: "Vikram Sen" },
      text: "Six!",
      created_at: "2026-12-21T10:01:00Z",
    });
    const older = makeChatMessage({
      id: "msg-0",
      user: { name: "Meera Nair" },
      text: "Earlier message",
      created_at: "2026-12-21T09:59:00Z",
    });
    let historyCalls = 0;
    const { calls } = installEngagementApi({
      chatHistory: (params) => {
        historyCalls += 1;
        if (historyCalls === 1) return initial.promise;
        if (params.get("before") === first.created_at) {
          return { messages: [older], limit: 50, has_more: false };
        }
        return { messages: [first, second], limit: 50, has_more: true };
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(
        within(chatPanel()).getByText("Loading chat history…"),
      ).toBeInTheDocument();
    });
    await act(async () => {
      initial.resolve(
        jsonResponse({
          messages: [first, second],
          limit: 50,
          has_more: true,
        }),
      );
      await Promise.resolve();
    });
    await within(chatPanel()).findByText("Six!");
    const list = chatMessagesList();
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(list.querySelector("script")).toBeNull();
    expect(
      within(list).getByText('<script>alert("x")</script>'),
    ).toBeInTheDocument();
    const times = list.querySelectorAll("time");
    expect(times).toHaveLength(2);
    expect(times[0]).toHaveAttribute("dateTime", first.created_at);
    expect(times[1]).toHaveAttribute("dateTime", second.created_at);

    await user.click(
      within(chatPanel()).getByRole("button", {
        name: "Load older messages",
      }),
    );
    await within(list).findByText("Earlier message");
    const items = within(chatMessagesList()).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Earlier message");
    expect(items[1]).toHaveTextContent("Asha Rao");
    expect(
      within(chatPanel()).queryByRole("button", {
        name: "Load older messages",
      }),
    ).toBeNull();
    const beforeCall = calls.find(
      (call) =>
        call.pathname === "/api/matches/demo/chat" &&
        call.searchParams.get("before") === first.created_at,
    );
    expect(beforeCall?.searchParams.get("limit")).toBe("50");
  });

  it("sends a message and deduplicates the POST response with the live WebSocket echo", async () => {
    signIn();
    const user = userEvent.setup();
    const gate = deferred<Response>();
    const initialMessage = makeChatMessage({ id: "msg-1" });
    let postedBody: { text: string } | null = null;
    const { calls } = installEngagementApi({
      chatHistory: () => ({
        messages: [initialMessage],
        limit: 50,
        has_more: false,
      }),
      postChat: (body) => {
        postedBody = body;
        return gate.promise;
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(chatPanel()).findByText("Welcome to the match thread");

    const socket = await waitForSocket();
    act(() => {
      socket.open();
      socket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => expect(chatConnectionState()).toBe("live"));

    const input = within(chatPanel()).getByLabelText(/^message$/i);
    await user.type(input, "What a shot!");
    expect(
      within(chatPanel()).getByText("12/280"),
    ).toBeInTheDocument();
    await user.click(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    );

    await waitFor(() => {
      expect(postedBody).toEqual({ text: "What a shot!" });
    });
    const postCall = getCalls(calls, "/api/matches/demo/chat", "POST")[0];
    expect(postCall?.headers.authorization).toBe("Bearer fan-token");
    expect(postCall?.body).toEqual({ text: "What a shot!" });
    expect(
      within(chatPanel()).getByRole("button", { name: /Sending/ }),
    ).toBeDisabled();

    const sent = makeChatMessage({
      id: "msg-2",
      user: { name: "Test Fan" },
      text: "What a shot!",
      created_at: "2026-12-21T10:02:00Z",
    });
    act(() => {
      socket.serverSend({ type: "chat", message: sent });
    });
    await waitFor(() => {
      expect(
        chatMessagesList().querySelectorAll('[data-message-id="msg-2"]'),
      ).toHaveLength(1);
    });

    await act(async () => {
      gate.resolve(jsonResponse(sent));
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(within(chatPanel()).getByLabelText(/^message$/i)).toHaveValue("");
    });
    expect(
      chatMessagesList().querySelectorAll('[data-message-id="msg-2"]'),
    ).toHaveLength(1);
    expect(within(chatMessagesList()).getAllByRole("listitem")).toHaveLength(2);

    const liveOnly = makeChatMessage({
      id: "msg-3",
      user: { name: "Vikram Sen" },
      text: "Tense finish!",
      created_at: "2026-12-21T10:03:00Z",
    });
    act(() => {
      socket.serverSend({ type: "chat", message: liveOnly });
    });
    await within(chatMessagesList()).findByText("Tense finish!");
    expect(within(chatMessagesList()).getAllByRole("listitem")).toHaveLength(3);
    expect(
      within(chatMessagesList()).getByText("Vikram Sen"),
    ).toBeInTheDocument();
  });

  it("shows moderation rejection and moderation-unavailable errors while keeping the draft", async () => {
    signIn();
    const user = userEvent.setup();
    let mode: "rejected" | "unavailable" = "rejected";
    installEngagementApi({
      chatHistory: () => ({ messages: [], limit: 50, has_more: false }),
      postChat: () => {
        if (mode === "rejected") {
          return jsonResponse(
            { detail: "Message rejected by moderation (abuse)." },
            422,
          );
        }
        return jsonResponse(
          {
            detail:
              "Chat moderation is temporarily unavailable. Please try again later.",
          },
          503,
        );
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(chatPanel()).findByText("No messages yet");

    const input = within(chatPanel()).getByLabelText(/^message$/i);
    await user.type(input, "You are terrible");
    await user.click(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    );
    await waitFor(() => {
      expect(
        within(chatPanel()).getByRole("alert"),
      ).toHaveTextContent("Message rejected by moderation (abuse).");
    });
    expect(input).toHaveValue("You are terrible");
    expect(chatPanel().querySelectorAll("[data-message-id]")).toHaveLength(0);

    mode = "unavailable";
    await user.click(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    );
    await waitFor(() => {
      expect(
        within(chatPanel()).getByRole("alert"),
      ).toHaveTextContent(
        "Chat moderation is temporarily unavailable. Please try again later.",
      );
    });
    expect(input).toHaveValue("You are terrible");
  });

  it("honours a 429 Retry-After countdown and re-enables sending afterwards", async () => {
    signIn();
    const user = userEvent.setup();
    installEngagementApi({
      chatHistory: () => ({ messages: [], limit: 50, has_more: false }),
      postChat: () =>
        responseWithHeaders(
          { detail: "You are sending messages too quickly." },
          429,
          { "Retry-After": "2" },
        ),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(chatPanel()).findByText("No messages yet");

    const input = within(chatPanel()).getByLabelText(/^message$/i);
    await user.type(input, "Too fast");
    await user.click(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    );
    await waitFor(() => {
      expect(
        within(chatPanel()).getByRole("alert"),
      ).toHaveTextContent("Rate limit reached. Try again in 2 seconds.");
    });
    const sendButton = within(chatPanel()).getByRole("button", {
      name: "Send",
    });
    expect(sendButton).toBeDisabled();
    expect(input).toHaveValue("Too fast");

    await waitFor(
      () => {
        expect(
          within(chatPanel()).getByRole("alert"),
        ).toHaveTextContent("Rate limit reached. Try again in 1 second.");
      },
      { timeout: 1800 },
    );
    expect(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    ).toBeDisabled();

    await waitFor(
      () => {
        expect(within(chatPanel()).queryByRole("alert")).toBeNull();
      },
      { timeout: 1800 },
    );
    expect(
      within(chatPanel()).getByRole("button", { name: "Send" }),
    ).toBeEnabled();
  });

  it("shows connection state, catches up missed history on reconnect, and handles offline feeds", async () => {
    const first = makeChatMessage({ id: "msg-1" });
    const missed = makeChatMessage({
      id: "msg-2",
      user: { name: "Vikram Sen" },
      text: "Back from the break",
      created_at: "2026-12-21T10:05:00Z",
    });
    let includeMissed = false;
    const { calls } = installEngagementApi({
      chatHistory: (params) => ({
        messages: includeMissed ? [first, missed] : [first],
        limit: Number(params.get("limit") ?? "50"),
        has_more: false,
      }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(chatPanel()).findByText("Welcome to the match thread");

    const firstSocket = await waitForSocket();
    expect(chatConnectionState()).toBe("connecting");
    act(() => {
      firstSocket.open();
      firstSocket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => expect(chatConnectionState()).toBe("live"));
    await waitFor(() => {
      expect(
        getCalls(calls, "/api/matches/demo/chat", "GET").some(
          (call) => call.searchParams.get("limit") === "200",
        ),
      ).toBe(true);
    });

    act(() => firstSocket.serverClose(1011));
    await waitFor(() => expect(chatConnectionState()).toBe("reconnecting"));
    expect(
      within(chatPanel()).getByText("Missed chat history will sync on reconnect."),
    ).toBeInTheDocument();

    includeMissed = true;
    const catchUpCallsBefore = getCalls(
      calls,
      "/api/matches/demo/chat",
      "GET",
    ).filter((call) => call.searchParams.get("limit") === "200").length;
    await waitFor(
      () => {
        expect(FakeWebSocket.instances).toHaveLength(2);
      },
      { timeout: 3000 },
    );
    const secondSocket = FakeWebSocket.instances[1];
    if (!secondSocket) throw new Error("Reconnect socket missing");
    act(() => {
      secondSocket.open();
      secondSocket.serverSend(streamReady(2, 2));
    });
    await waitFor(() => expect(chatConnectionState()).toBe("live"));
    await within(chatMessagesList()).findByText("Back from the break");
    expect(
      within(chatMessagesList()).getAllByRole("listitem"),
    ).toHaveLength(2);
    await waitFor(() => {
      const catchUpCallsAfter = getCalls(
        calls,
        "/api/matches/demo/chat",
        "GET",
      ).filter((call) => call.searchParams.get("limit") === "200").length;
      expect(catchUpCallsAfter).toBeGreaterThan(catchUpCallsBefore);
    });

    act(() => secondSocket.serverClose(4404));
    await waitFor(() => expect(chatConnectionState()).toBe("unavailable"));
    expect(within(chatPanel()).getByText("Offline")).toBeInTheDocument();
    expect(
      within(chatPanel()).getByText(
        "Live updates are offline; history stays available.",
      ),
    ).toBeInTheDocument();
    expect(
      within(chatMessagesList()).getByText("Back from the break"),
    ).toBeInTheDocument();
  });
});
