import { describe, expect, it } from "vitest";

import {
  buildMatchWebSocketUrl,
  parseMatchRealtimeEvent,
} from "../services/liveEvents";
import {
  initialBalls,
  makeBallEvent,
  makeCommentaryEvent,
  makeScorecard,
  makeSummaryEvent,
  streamReady,
} from "./liveFixtures";

describe("parseMatchRealtimeEvent", () => {
  it("parses a valid ball event including optional innings_state", () => {
    const event = makeBallEvent(7);
    const parsed = parseMatchRealtimeEvent(JSON.stringify(event), "demo");
    expect(parsed).toEqual(event);
    const raw = JSON.parse(JSON.stringify(event)) as Record<string, unknown>;
    expect(raw.type).toBe("ball");
  });

  it("tolerates older outbox payloads without innings_state", () => {
    const event = JSON.parse(
      JSON.stringify(makeBallEvent(7)),
    ) as Record<string, unknown>;
    delete event.innings_state;
    const parsed = parseMatchRealtimeEvent(JSON.stringify(event), "demo");
    expect(parsed?.type).toBe("ball");
    if (parsed?.type === "ball") {
      expect(parsed.innings_state).toBeUndefined();
    }
  });

  it("rejects malformed, cross-match and unknown frames", () => {
    expect(parseMatchRealtimeEvent("not-json")).toBeNull();
    expect(parseMatchRealtimeEvent("null")).toBeNull();
    expect(parseMatchRealtimeEvent(JSON.stringify({ type: "mystery" }))).toBeNull();
    expect(
      parseMatchRealtimeEvent(JSON.stringify(makeBallEvent(3)), "other-match"),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify(makeBallEvent(3, { seq: 0 })),
        "demo",
      ),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify(makeBallEvent(3, { delivery_type: "" })),
        "demo",
      ),
    ).toBeNull();
  });

  it("parses live chat and leaderboard events and rejects invalid payloads", () => {
    const chat = {
      type: "chat",
      message: {
        id: "msg-1",
        match_id: "demo",
        user: { name: "Test Fan" },
        text: "What an over!",
        created_at: "2026-12-21T10:05:00Z",
      },
    };
    expect(parseMatchRealtimeEvent(JSON.stringify(chat), "demo")).toEqual(chat);
    expect(parseMatchRealtimeEvent(JSON.stringify(chat), "other")).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({
          ...chat,
          message: { ...chat.message, created_at: "not-a-date" },
        }),
        "demo",
      ),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({
          ...chat,
          message: { ...chat.message, user: {} },
        }),
        "demo",
      ),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({
          ...chat,
          message: { ...chat.message, text: "" },
        }),
        "demo",
      ),
    ).toBeNull();

    const leaderboard = { type: "leaderboard", match_id: "demo" };
    expect(parseMatchRealtimeEvent(JSON.stringify(leaderboard), "demo")).toEqual(
      leaderboard,
    );
    expect(
      parseMatchRealtimeEvent(JSON.stringify(leaderboard), "other"),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({ type: "leaderboard" }),
        "demo",
      ),
    ).toBeNull();
  });

  it("parses grounded commentary and innings summary events and rejects invalid payloads", () => {
    const commentary = makeCommentaryEvent(4);
    expect(
      parseMatchRealtimeEvent(JSON.stringify(commentary), "demo"),
    ).toEqual(commentary);
    expect(
      parseMatchRealtimeEvent(JSON.stringify(commentary), "other"),
    ).toBeNull();

    const fallbackCommentary = makeCommentaryEvent(5, {
      provider: "fallback",
      model: null,
      is_fallback: true,
      text: "Deterministic commentary.",
    });
    expect(
      parseMatchRealtimeEvent(JSON.stringify(fallbackCommentary), "demo"),
    ).toEqual(fallbackCommentary);

    const badCommentary: Array<Record<string, unknown>> = [
      { ...commentary, seq: 0 },
      { ...commentary, text: "" },
      { ...commentary, provider: "mystery" },
      { ...commentary, model: undefined },
      { ...commentary, is_fallback: "false" },
      { ...commentary, created_at: "not-a-date" },
      { ...commentary, cycle_number: 0 },
    ];
    for (const payload of badCommentary) {
      expect(parseMatchRealtimeEvent(JSON.stringify(payload), "demo")).toBeNull();
    }

    const summary = makeSummaryEvent();
    expect(parseMatchRealtimeEvent(JSON.stringify(summary), "demo")).toEqual(
      summary,
    );
    expect(parseMatchRealtimeEvent(JSON.stringify(summary), "other")).toBeNull();

    const fallbackSummary = makeSummaryEvent({
      id: "summary-fallback",
      provider: "fallback",
      model: null,
      is_fallback: true,
    });
    expect(
      parseMatchRealtimeEvent(JSON.stringify(fallbackSummary), "demo"),
    ).toEqual(fallbackSummary);

    const badSummary: Array<Record<string, unknown>> = [
      { ...summary, highlights: [] },
      { ...summary, highlights: ["ok", ""] },
      { ...summary, highlights: "not-a-list" },
      { ...summary, provider: "mystery" },
      { ...summary, is_fallback: 1 },
      { ...summary, created_at: "not-a-date" },
      { ...summary, innings_number: 0 },
    ];
    for (const payload of badSummary) {
      expect(parseMatchRealtimeEvent(JSON.stringify(payload), "demo")).toBeNull();
    }
  });

  it("parses stream_ready markers and lifecycle events with match scoping", () => {
    expect(
      parseMatchRealtimeEvent(JSON.stringify(streamReady(2, 5)), "demo"),
    ).toEqual(streamReady(2, 5));
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify(streamReady(2, -1)),
        "demo",
      ),
    ).toBeNull();
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({
          type: "innings_completed",
          match_id: "demo",
          cycle_id: "cycle-1",
          innings_number: 1,
          result_summary: "Mumbai Mavericks 142/10 (14.2 overs)",
        }),
        "demo",
      ),
    ).toEqual({
      type: "innings_completed",
      match_id: "demo",
      cycle_id: "cycle-1",
      innings_number: 1,
      result_summary: "Mumbai Mavericks 142/10 (14.2 overs)",
    });
    expect(
      parseMatchRealtimeEvent(
        JSON.stringify({
          type: "cycle_completed",
          match_id: "other",
        }),
        "demo",
      ),
    ).toBeNull();
  });
});

describe("buildMatchWebSocketUrl", () => {
  it("builds the same-origin ws URL with matchId, since and ready marker", () => {
    const url = new URL(buildMatchWebSocketUrl("demo", 42));
    expect(url.protocol).toBe("ws:");
    expect(url.pathname).toBe("/ws");
    expect(url.searchParams.get("matchId")).toBe("demo");
    expect(url.searchParams.get("since")).toBe("42");
    expect(url.searchParams.get("ready")).toBe("1");
  });

  it("supports omitting ready and clamps invalid since to zero", () => {
    const legacy = new URL(
      buildMatchWebSocketUrl("demo", 5, { ready: false }),
    );
    expect(legacy.searchParams.has("ready")).toBe(false);
    expect(legacy.searchParams.get("since")).toBe("5");

    const unsafe = new URL(buildMatchWebSocketUrl("demo", -10));
    expect(unsafe.searchParams.get("since")).toBe("0");
  });
});

describe("fixtures sanity", () => {
  it("keeps the default scorecard aligned with initial balls", () => {
    const card = makeScorecard();
    expect(card.innings[0]?.last_seq).toBe(2);
    expect(initialBalls().map((ball) => ball.seq)).toEqual([1, 2]);
  });
});
