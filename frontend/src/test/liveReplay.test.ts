import { describe, expect, it, vi } from "vitest";

import { MatchReplayController } from "../services/liveReplay";
import { ApiError } from "../services/api";
import type { BallItem, CommentaryItem, InningsSummaryItem } from "../types/api";
import type { BallEvent, LifecycleEvent } from "../types/realtime";
import {
  makeBallEvent,
  makeBallItem,
  makeCommentaryEvent,
  makeSummaryEvent,
  streamReady,
} from "./liveFixtures";

function createHarness(
  initialSeq: number,
  fetchBallsAfter: (
    since: number,
    signal: AbortSignal,
  ) => Promise<BallItem[]>,
) {
  const live: BallEvent[] = [];
  const replayed: BallItem[] = [];
  const lifecycle: LifecycleEvent[] = [];
  const recoveryChanges: boolean[] = [];
  let recoveryComplete = 0;
  const errors: unknown[] = [];
  const controller = new MatchReplayController("demo", initialSeq, {
    fetchBallsAfter,
    onLiveBall: (event) => live.push(event),
    onReplayedBall: (ball) => replayed.push(ball),
    onLifecycle: (event) => lifecycle.push(event),
    onRecoveryChange: (value) => recoveryChanges.push(value),
    onRecoveryComplete: () => {
      recoveryComplete += 1;
    },
    onRecoveryError: (error) => errors.push(error),
  });
  return {
    controller,
    live,
    replayed,
    lifecycle,
    recoveryChanges,
    get recoveryComplete() {
      return recoveryComplete;
    },
    errors,
  };
}

describe("MatchReplayController", () => {
  it("applies in-order balls, ignores duplicates and other matches", async () => {
    const fetchBallsAfter = vi.fn(async () => []);
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(makeBallEvent(3));
    harness.controller.ingest(makeBallEvent(3));
    harness.controller.ingest(makeBallEvent(2));
    harness.controller.ingest(makeBallEvent(4, { match_id: "other" }));
    harness.controller.ingest({
      type: "innings_completed",
      match_id: "demo",
      innings_number: 1,
    });
    harness.controller.ingest({
      type: "innings_completed",
      match_id: "other",
      innings_number: 1,
    });

    expect(harness.live.map((event) => event.seq)).toEqual([3]);
    expect(harness.lifecycle).toEqual([
      { type: "innings_completed", match_id: "demo", innings_number: 1 },
    ]);
    expect(harness.controller.lastAppliedSeq).toBe(3);
    expect(fetchBallsAfter).not.toHaveBeenCalled();
  });

  it("dispatches chat and leaderboard events without touching ball sequencing", () => {
    const fetchBallsAfter = vi.fn(async () => []);
    const chat: string[] = [];
    let leaderboard = 0;
    const lifecycle: LifecycleEvent[] = [];
    const controller = new MatchReplayController("demo", 2, {
      fetchBallsAfter,
      onLiveBall: vi.fn(),
      onReplayedBall: vi.fn(),
      onLifecycle: (event) => lifecycle.push(event),
      onChat: (message) => chat.push(message.id),
      onLeaderboard: () => {
        leaderboard += 1;
      },
    });

    controller.ingest({
      type: "chat",
      message: {
        id: "msg-1",
        match_id: "demo",
        user: { name: "Test Fan" },
        text: "Hello",
        created_at: "2026-12-21T10:05:00Z",
      },
    });
    controller.ingest({
      type: "chat",
      message: {
        id: "msg-other",
        match_id: "other",
        user: { name: "Someone" },
        text: "Elsewhere",
        created_at: "2026-12-21T10:05:00Z",
      },
    });
    controller.ingest({ type: "leaderboard", match_id: "demo" });
    controller.ingest({ type: "leaderboard", match_id: "other" });

    expect(chat).toEqual(["msg-1"]);
    expect(leaderboard).toBe(1);
    expect(lifecycle).toEqual([]);
    expect(controller.lastAppliedSeq).toBe(2);
    expect(fetchBallsAfter).not.toHaveBeenCalled();

    // Ball sequencing resumes normally after non-ball notifications.
    controller.ingest(makeBallEvent(3));
    expect(controller.lastAppliedSeq).toBe(3);
  });

  it("dispatches commentary and summary events without touching ball sequencing", () => {
    const fetchBallsAfter = vi.fn(async () => []);
    const commentary: CommentaryItem[] = [];
    const summaries: InningsSummaryItem[] = [];
    const lifecycle: LifecycleEvent[] = [];
    const controller = new MatchReplayController("demo", 2, {
      fetchBallsAfter,
      onLiveBall: vi.fn(),
      onReplayedBall: vi.fn(),
      onLifecycle: (event) => lifecycle.push(event),
      onCommentary: (item) => commentary.push(item),
      onInningsSummary: (item) => summaries.push(item),
    });

    controller.ingest(makeCommentaryEvent(2, { text: "Persisted row" }));
    controller.ingest(
      makeCommentaryEvent(3, { match_id: "other", text: "Elsewhere" }),
    );
    controller.ingest(makeSummaryEvent({ id: "summary-live" }));
    controller.ingest(makeSummaryEvent({ id: "summary-other", match_id: "other" }));

    expect(commentary.map((item) => item.text)).toEqual(["Persisted row"]);
    expect(summaries.map((item) => item.id)).toEqual(["summary-live"]);
    expect(lifecycle).toEqual([]);
    expect(controller.lastAppliedSeq).toBe(2);
    expect(fetchBallsAfter).not.toHaveBeenCalled();
    expect(controller.isRecovering).toBe(false);
  });

  it("buffers the gap and later live events, replays REST ascending, drains without duplicates", async () => {
    let resolveFetch: ((balls: BallItem[]) => void) | null = null;
    const fetchSince: number[] = [];
    const fetchBallsAfter = vi.fn((since: number) => {
      fetchSince.push(since);
      return new Promise<BallItem[]>((resolve) => {
        resolveFetch = resolve;
      });
    });
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(makeBallEvent(6));
    harness.controller.ingest(makeBallEvent(7));
    harness.controller.ingest(makeBallEvent(8));
    harness.controller.ingest(makeBallEvent(7));

    expect(fetchBallsAfter).toHaveBeenCalledTimes(1);
    expect(fetchSince).toEqual([2]);
    expect(harness.controller.isRecovering).toBe(true);
    expect(harness.recoveryChanges).toEqual([true]);
    expect(harness.live).toEqual([]);
    expect(resolveFetch).not.toBeNull();

    (
      resolveFetch as unknown as (balls: BallItem[]) => void
    )([
      makeBallItem(5),
      makeBallItem(3),
      makeBallItem(4),
    ]);
    await harness.controller.whenIdle();

    expect(harness.replayed.map((ball) => ball.seq)).toEqual([3, 4, 5]);
    expect(harness.live.map((event) => event.seq)).toEqual([6, 7, 8]);
    expect(harness.controller.lastAppliedSeq).toBe(8);
    expect(harness.controller.isRecovering).toBe(false);
    expect(harness.recoveryChanges).toEqual([true, false]);
    expect(harness.recoveryComplete).toBe(1);
    expect(fetchSince).toEqual([2]);
  });

  it("runs another recovery pass when draining still leaves a gap", async () => {
    const responses: Record<number, BallItem[]> = {
      2: [makeBallItem(3)],
      3: [makeBallItem(4)],
    };
    const fetchBallsAfter = vi.fn(async (since: number) =>
      since in responses ? (responses[since] ?? []) : [],
    );
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(makeBallEvent(5));
    harness.controller.ingest(makeBallEvent(6));
    await harness.controller.whenIdle();

    expect(fetchBallsAfter.mock.calls.map(([since]) => since)).toEqual([2, 3]);
    expect(harness.replayed.map((ball) => ball.seq)).toEqual([3, 4]);
    expect(harness.live.map((event) => event.seq)).toEqual([5, 6]);
    expect(harness.controller.lastAppliedSeq).toBe(6);
  });

  it("recovers when stream_ready advertises a persisted head beyond applied seq", async () => {
    const fetchBallsAfter = vi.fn(async () => [
      makeBallItem(3),
      makeBallItem(4),
      makeBallItem(5),
    ]);
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(streamReady(2, 2));
    expect(fetchBallsAfter).not.toHaveBeenCalled();

    harness.controller.ingest(streamReady(2, 5));
    await harness.controller.whenIdle();

    expect(fetchBallsAfter).toHaveBeenCalledWith(2, expect.any(AbortSignal));
    expect(harness.replayed.map((ball) => ball.seq)).toEqual([3, 4, 5]);
    expect(harness.controller.lastAppliedSeq).toBe(5);
    expect(harness.recoveryComplete).toBe(1);
  });

  it("retries failed recovery fetches and stops on dispose", async () => {
    let attempts = 0;
    const fetchBallsAfter = vi.fn(async () => {
      attempts += 1;
      if (attempts === 1) throw new Error("temporary outage");
      return [makeBallItem(3)];
    });
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(makeBallEvent(4));
    await vi.waitFor(
      () => {
        expect(harness.controller.lastAppliedSeq).toBe(4);
      },
      { timeout: 2500 },
    );
    await harness.controller.whenIdle();

    expect(fetchBallsAfter).toHaveBeenCalledTimes(2);
    expect(harness.errors).toHaveLength(1);
    expect(harness.replayed.map((ball) => ball.seq)).toEqual([3]);
    expect(harness.live.map((event) => event.seq)).toEqual([4]);
    expect(harness.recoveryComplete).toBe(1);

    let abortedSignal: AbortSignal | null = null;
    const pending = createHarness(
      2,
      (_since, signal) =>
        new Promise<BallItem[]>(() => {
          abortedSignal = signal;
        }),
    );
    pending.controller.ingest(makeBallEvent(5));
    expect(abortedSignal).not.toBeNull();
    pending.controller.dispose();
    expect((abortedSignal as unknown as AbortSignal).aborted).toBe(true);
    pending.controller.ingest(makeBallEvent(6));
    expect(pending.live).toEqual([]);
    expect(pending.replayed).toEqual([]);
  });

  it("pauses on permanent client errors but retries on new data or resync", async () => {
    const fetchBallsAfter = vi.fn(async () => {
      throw new ApiError(404, "Match not found");
    });
    const harness = createHarness(2, fetchBallsAfter);

    harness.controller.ingest(makeBallEvent(5));
    await harness.controller.whenIdle();

    expect(fetchBallsAfter).toHaveBeenCalledTimes(1);
    expect(harness.controller.isRecovering).toBe(false);
    expect(harness.errors).toHaveLength(1);

    // A newly arrived frame gives recovery one more chance instead of an
    // endless retry loop against a permanently failing endpoint.
    harness.controller.ingest(makeBallEvent(6));
    await harness.controller.whenIdle();
    expect(fetchBallsAfter).toHaveBeenCalledTimes(2);

    // An explicit resync (e.g. after a rejected frame) also retries.
    harness.controller.resync();
    await harness.controller.whenIdle();
    expect(fetchBallsAfter).toHaveBeenCalledTimes(3);
  });
});
