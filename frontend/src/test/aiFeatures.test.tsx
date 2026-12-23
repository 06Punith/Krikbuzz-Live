import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../store/authStore";
import type {
  AskRequest,
  AskResponse,
  CommentaryResponse,
  InningsSummaryResponse,
} from "../types/api";
import {
  initialBalls,
  makeAskResponse,
  makeCommentaryEvent,
  makeCommentaryItem,
  makeDetail,
  makeScorecard,
  makeSummaryEvent,
  makeSummaryItem,
  streamReady,
} from "./liveFixtures";
import { jsonResponse, renderApp } from "./renderApp";

const ASK_REFUSAL =
  "I can only answer questions about the live match score, batters, bowlers, " +
  "overs and recent deliveries from the stored match facts.";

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

interface CapturedCall {
  path: string;
  pathname: string;
  searchParams: URLSearchParams;
  method: string;
  body: unknown;
  headers: Record<string, string>;
}

type HandlerResult<T> = T | Response | Promise<T | Response>;

interface AiApiOptions {
  commentary?: (params: URLSearchParams) => HandlerResult<CommentaryResponse>;
  summaries?: (params: URLSearchParams) => HandlerResult<InningsSummaryResponse>;
  ask?: (body: AskRequest, call: CapturedCall) => HandlerResult<AskResponse>;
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

function installAiApi(options: AiApiOptions = {}) {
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
        return jsonResponse({
          match_id: "demo",
          cycle_id: "cycle-1",
          cycle_number: 1,
          innings_id: "innings-1",
          innings_number: 1,
          open_over: 2,
          open_over_state: "open",
          my_prediction: null,
          last_settled: null,
          history: [],
          total_points: 0,
        });
      }
      if (parsed.pathname === "/api/matches/demo/leaderboard") {
        return jsonResponse({
          match_id: "demo",
          entries: [],
          total: 0,
          limit: null,
          offset: 0,
          current_user: null,
        });
      }
      if (parsed.pathname === "/api/matches/demo/chat") {
        return jsonResponse({ messages: [], limit: 50, has_more: false });
      }
      if (parsed.pathname === "/api/matches/demo/commentary") {
        if (!options.commentary) {
          return jsonResponse({
            match_id: "demo",
            commentary: [],
            limit: 100,
            has_more: false,
          });
        }
        return respond(options.commentary(parsed.searchParams));
      }
      if (parsed.pathname === "/api/matches/demo/summaries") {
        if (!options.summaries) {
          return jsonResponse({ match_id: "demo", summaries: [], limit: 20 });
        }
        return respond(options.summaries(parsed.searchParams));
      }
      if (parsed.pathname === "/api/matches/demo/ask") {
        if (!options.ask) {
          return jsonResponse({ detail: "Not mocked" }, 500);
        }
        return respond(options.ask(call.body as AskRequest, call));
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });
  return { spy, calls };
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

function commentaryPanel(): HTMLElement {
  return screen.getByTestId("commentary-panel");
}

function summaryPanel(): HTMLElement {
  return screen.getByTestId("innings-summary-panel");
}

function askPanel(): HTMLElement {
  return screen.getByTestId("ask-match-panel");
}

function connectionStatus(): string | null {
  return screen.getByRole("status").getAttribute("data-connection-status");
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

async function openLive(socket: FakeWebSocket): Promise<void> {
  act(() => {
    socket.open();
    socket.serverSend(streamReady(2, 2));
  });
  await waitFor(() => expect(connectionStatus()).toBe("live"));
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

describe("Grounded AI match centre features", () => {
  it("loads commentary and summaries, labels fallbacks honestly, and dedupes live rows", async () => {
    installAiApi({
      commentary: () => ({
        match_id: "demo",
        commentary: [
          makeCommentaryItem({
            seq: 1,
            id: "c-1",
            text: "History AI line",
          }),
          makeCommentaryItem({
            seq: 2,
            delivery_in_over: 2,
            id: "c-2",
            text: "History fallback line",
            provider: "fallback",
            model: null,
            is_fallback: true,
          }),
        ],
        limit: 100,
        has_more: false,
      }),
      summaries: () => ({
        match_id: "demo",
        summaries: [makeSummaryItem()],
        limit: 20,
      }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await within(commentaryPanel()).findByText("History AI line");
    await within(commentaryPanel()).findByText("History fallback line");
    await within(summaryPanel()).findByText(
      "Arjun Mehta top-scored with 58 runs.",
    );

    const historyItems = within(commentaryPanel()).getAllByTestId(
      "commentary-item",
    );
    expect(historyItems).toHaveLength(2);
    const [fallbackItem, aiItem] = historyItems;
    if (!fallbackItem || !aiItem) throw new Error("Commentary items missing");
    expect(fallbackItem).toHaveAttribute("data-provider", "fallback");
    expect(fallbackItem).toHaveAttribute("data-fallback", "true");
    expect(
      within(fallbackItem).getByText("Deterministic fallback"),
    ).toBeInTheDocument();
    expect(within(fallbackItem).queryByText("AI · Gemini")).toBeNull();
    expect(aiItem).toHaveAttribute("data-provider", "gemini");
    expect(aiItem).toHaveAttribute("data-fallback", "false");
    expect(within(aiItem).getByText("AI · Gemini")).toBeInTheDocument();

    const historySummaries = within(summaryPanel()).getAllByTestId(
      "innings-summary-item",
    );
    expect(historySummaries).toHaveLength(1);
    const [historySummary] = historySummaries;
    if (!historySummary) throw new Error("Summary item missing");
    expect(within(historySummary).getByText("AI · Gemini")).toBeInTheDocument();

    const socket = await waitForSocket();
    await openLive(socket);

    act(() => {
      socket.serverSend(
        makeCommentaryEvent(3, { id: "c-3", text: "Live grounded line" }),
      );
      socket.serverSend(
        makeCommentaryEvent(3, { id: "c-3", text: "Live grounded line" }),
      );
      socket.serverSend(
        makeCommentaryEvent(3, {
          id: "c-dup-seq",
          text: "Duplicate seq line",
        }),
      );
    });
    await within(commentaryPanel()).findByText("Live grounded line");
    expect(
      within(commentaryPanel()).queryByText("Duplicate seq line"),
    ).toBeNull();
    expect(
      within(commentaryPanel()).getAllByTestId("commentary-item"),
    ).toHaveLength(3);
    expect(
      within(commentaryPanel()).getAllByText("Live grounded line"),
    ).toHaveLength(1);

    const liveSummary = makeSummaryEvent({
      id: "summary-2",
      innings_id: "innings-2",
      innings_number: 2,
      highlights: [
        "Live highlight one",
        "Live highlight two",
        "Live highlight three",
      ],
      provider: "fallback",
      model: null,
      is_fallback: true,
      created_at: "2026-12-21T10:20:00Z",
    });
    act(() => {
      socket.serverSend(liveSummary);
      socket.serverSend(liveSummary);
    });
    await within(summaryPanel()).findByText("Live highlight one");
    const summaryItems = within(summaryPanel()).getAllByTestId(
      "innings-summary-item",
    );
    expect(summaryItems).toHaveLength(2);
    const [liveItem] = summaryItems;
    if (!liveItem) throw new Error("Live summary missing");
    expect(liveItem).toHaveAttribute("data-provider", "fallback");
    expect(liveItem).toHaveAttribute("data-fallback", "true");
    expect(
      within(liveItem).getByText("Deterministic fallback"),
    ).toBeInTheDocument();
    expect(within(liveItem).queryByText("AI · Gemini")).toBeNull();
    expect(
      within(summaryPanel()).getAllByText("Live highlight one"),
    ).toHaveLength(1);
  });

  it("resyncs commentary and summaries after a live reconnect", async () => {
    let includeMissed = false;
    const { calls } = installAiApi({
      commentary: () => ({
        match_id: "demo",
        commentary: includeMissed
          ? [
              makeCommentaryItem({
                seq: 1,
                id: "c-1",
                text: "Initial AI line",
              }),
              makeCommentaryItem({
                seq: 2,
                delivery_in_over: 2,
                id: "c-2",
                text: "Missed AI line",
              }),
            ]
          : [
              makeCommentaryItem({
                seq: 1,
                id: "c-1",
                text: "Initial AI line",
              }),
            ],
        limit: 100,
        has_more: false,
      }),
      summaries: () => ({
        match_id: "demo",
        summaries: includeMissed
          ? [
              makeSummaryItem({
                id: "summary-missed",
                highlights: [
                  "Missed highlight one",
                  "Missed highlight two",
                  "Missed highlight three",
                ],
              }),
            ]
          : [],
        limit: 20,
      }),
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await within(commentaryPanel()).findByText("Initial AI line");
    await within(summaryPanel()).findByText("No innings summaries yet");

    const firstSocket = await waitForSocket(0);
    await openLive(firstSocket);
    await waitFor(() => {
      expect(
        getCalls(calls, "/api/matches/demo/commentary", "GET").some(
          (call) => call.searchParams.get("limit") === "200",
        ),
      ).toBe(true);
    });
    const resyncBefore = getCalls(
      calls,
      "/api/matches/demo/commentary",
      "GET",
    ).filter((call) => call.searchParams.get("limit") === "200").length;
    const summaryCallsBefore = getCalls(
      calls,
      "/api/matches/demo/summaries",
      "GET",
    ).length;

    includeMissed = true;
    act(() => firstSocket.serverClose(1011));
    await waitFor(() => expect(connectionStatus()).toBe("reconnecting"));
    await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(2), {
      timeout: 4000,
    });
    const secondSocket = FakeWebSocket.instances[1];
    if (!secondSocket) throw new Error("Reconnect socket missing");
    await openLive(secondSocket);

    await within(commentaryPanel()).findByText("Missed AI line");
    await within(summaryPanel()).findByText("Missed highlight one");
    await waitFor(() => {
      const resyncAfter = getCalls(
        calls,
        "/api/matches/demo/commentary",
        "GET",
      ).filter((call) => call.searchParams.get("limit") === "200").length;
      expect(resyncAfter).toBeGreaterThan(resyncBefore);
      expect(
        getCalls(calls, "/api/matches/demo/summaries", "GET").length,
      ).toBeGreaterThan(summaryCallsBefore);
    });
    expect(
      within(commentaryPanel()).getAllByTestId("commentary-item"),
    ).toHaveLength(2);
    expect(
      within(summaryPanel()).getAllByTestId("innings-summary-item"),
    ).toHaveLength(1);
  });

  it("shows loading, error with retry, and empty states for commentary and summaries", async () => {
    const user = userEvent.setup();
    const commentaryGate = deferred<Response>();
    const summariesGate = deferred<Response>();
    let commentaryAttempts = 0;
    let summaryAttempts = 0;
    installAiApi({
      commentary: () => {
        commentaryAttempts += 1;
        if (commentaryAttempts === 1) return commentaryGate.promise;
        return { match_id: "demo", commentary: [], limit: 100, has_more: false };
      },
      summaries: () => {
        summaryAttempts += 1;
        if (summaryAttempts === 1) return summariesGate.promise;
        return { match_id: "demo", summaries: [], limit: 20 };
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    await waitFor(() => {
      expect(
        within(commentaryPanel()).getByText("Loading commentary…"),
      ).toBeInTheDocument();
      expect(
        within(summaryPanel()).getByText("Loading summaries…"),
      ).toBeInTheDocument();
    });

    await act(async () => {
      commentaryGate.resolve(
        jsonResponse({ detail: "Commentary service unavailable" }, 500),
      );
      summariesGate.resolve(
        jsonResponse({ detail: "Summary service unavailable" }, 500),
      );
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(
        within(commentaryPanel()).getByRole("alert"),
      ).toHaveTextContent("Commentary service unavailable");
      expect(
        within(summaryPanel()).getByRole("alert"),
      ).toHaveTextContent("Summary service unavailable");
    });

    await user.click(
      within(commentaryPanel()).getByRole("button", { name: "Try again" }),
    );
    await user.click(
      within(summaryPanel()).getByRole("button", { name: "Try again" }),
    );
    await within(commentaryPanel()).findByText("No commentary yet");
    await within(summaryPanel()).findByText("No innings summaries yet");
    expect(commentaryAttempts).toBe(2);
    expect(summaryAttempts).toBe(2);
  });

  it("prompts unauthenticated fans to log in and never calls ask", async () => {
    const { calls } = installAiApi();
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });

    expect(askPanel()).toHaveAttribute("data-state", "unauthenticated");
    expect(
      within(askPanel()).getByText("Log in to ask the match"),
    ).toBeInTheDocument();
    expect(
      within(askPanel()).getByRole("link", { name: "Log in to ask" }),
    ).toHaveAttribute("href", "/login");
    expect(within(askPanel()).queryByLabelText("Your question")).toBeNull();
    expect(getCalls(calls, "/api/matches/demo/ask", "POST")).toHaveLength(0);
  });

  it("validates empty input and shows loading then an AI-grounded answer", async () => {
    signIn();
    const user = userEvent.setup();
    const gate = deferred<Response>();
    const { calls } = installAiApi({
      ask: () => gate.promise,
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "empty");
    });
    expect(within(askPanel()).getByTestId("ask-empty")).toBeInTheDocument();

    const input = within(askPanel()).getByLabelText("Your question");
    await user.click(within(askPanel()).getByRole("button", { name: "Ask" }));
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "error");
    });
    expect(within(askPanel()).getByRole("alert")).toHaveTextContent(
      "Enter a question about this match.",
    );
    expect(getCalls(calls, "/api/matches/demo/ask", "POST")).toHaveLength(0);

    await user.type(input, "  Who is batting now?  ");
    await user.click(within(askPanel()).getByRole("button", { name: "Ask" }));
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "loading");
    });
    expect(
      within(askPanel()).getByRole("button", { name: /Asking/ }),
    ).toBeDisabled();
    expect(within(askPanel()).getByRole("status")).toHaveTextContent(
      "Checking persisted match facts",
    );
    await waitFor(() => {
      expect(getCalls(calls, "/api/matches/demo/ask", "POST")).toHaveLength(1);
    });
    const askCall = getCalls(calls, "/api/matches/demo/ask", "POST")[0];
    expect(askCall?.body).toEqual({ question: "Who is batting now?" });
    expect(askCall?.headers.authorization).toBe("Bearer fan-token");

    await act(async () => {
      gate.resolve(
        jsonResponse(
          makeAskResponse({
            question: "Who is batting now?",
            answer: "Arjun Mehta is batting on 5 runs.",
          }),
        ),
      );
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "answered");
    });
    const response = within(askPanel()).getByTestId("ask-response");
    expect(response).toHaveAttribute("data-provider", "gemini");
    expect(response).toHaveAttribute("data-fallback", "false");
    expect(response).toHaveAttribute("data-refused", "false");
    expect(within(response).getByText("AI · Gemini")).toBeInTheDocument();
    expect(
      within(response).getByText("Arjun Mehta is batting on 5 runs."),
    ).toBeInTheDocument();
  });

  it("labels fallback and refusal responses honestly and surfaces rate limits", async () => {
    signIn();
    const user = userEvent.setup();
    installAiApi({
      ask: (body) => {
        if (body.question.includes("fallback")) {
          return makeAskResponse({
            question: body.question,
            answer: "Arjun Mehta has 5 runs from persisted facts.",
            provider: "fallback",
            is_fallback: true,
            refused: false,
          });
        }
        if (body.question.includes("unsupported")) {
          return makeAskResponse({
            question: body.question,
            answer: ASK_REFUSAL,
            intent: null,
            provider: "fallback",
            is_fallback: true,
            refused: true,
          });
        }
        if (body.question.includes("rate")) {
          return responseWithHeaders(
            {
              detail:
                "You are asking questions too quickly. Please try again shortly.",
            },
            429,
            { "Retry-After": "9" },
          );
        }
        return makeAskResponse({ question: body.question });
      },
    });
    renderApp({ route: "/matches/demo" });
    await screen.findByRole("heading", {
      level: 1,
      name: "Mumbai Mavericks vs Chennai Chargers",
    });
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "empty");
    });
    const input = within(askPanel()).getByLabelText("Your question");

    await user.type(input, "fallback question");
    await user.click(within(askPanel()).getByRole("button", { name: "Ask" }));
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "fallback");
    });
    let response = within(askPanel()).getByTestId("ask-response");
    expect(response).toHaveAttribute("data-provider", "fallback");
    expect(response).toHaveAttribute("data-fallback", "true");
    expect(response).toHaveAttribute("data-refused", "false");
    expect(
      within(response).getByText("Deterministic fallback"),
    ).toBeInTheDocument();
    expect(within(response).queryByText("AI · Gemini")).toBeNull();
    expect(
      within(response).getByText(/not AI-generated/i),
    ).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "unsupported question");
    await user.click(within(askPanel()).getByRole("button", { name: "Ask" }));
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "refused");
    });
    response = within(askPanel()).getByTestId("ask-response");
    expect(response).toHaveAttribute("data-refused", "true");
    expect(
      within(response).getByText("Refused · outside match data"),
    ).toBeInTheDocument();
    expect(
      within(response).getByText(/no AI-generated answer was produced/i),
    ).toBeInTheDocument();
    expect(within(response).queryByText("AI · Gemini")).toBeNull();

    await user.clear(input);
    await user.type(input, "rate limited question");
    await user.click(within(askPanel()).getByRole("button", { name: "Ask" }));
    await waitFor(() => {
      expect(askPanel()).toHaveAttribute("data-state", "error");
    });
    expect(within(askPanel()).getByRole("alert")).toHaveTextContent(
      "Try again in 9 seconds.",
    );
    expect(
      within(askPanel()).getByRole("button", { name: "Ask" }),
    ).toBeEnabled();
  });
});
