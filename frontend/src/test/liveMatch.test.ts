import { describe, expect, it } from "vitest";

import {
  INITIAL_BALL_WINDOW,
  applyBallEventToInnings,
  currentOverDeliveries,
  deliveryFromBallEvent,
  deliveryFromBallItem,
  deliveryOutcomeLabel,
  isScorecardBehindApplied,
  isScorecardStale,
  liveInningsFromScorecard,
  mergeDeliveries,
  playerNamesFromScorecard,
  recentSequence,
} from "../utils/liveMatch";
import type { LiveInnings } from "../types/realtime";
import {
  initialBalls,
  makeBallEvent,
  makeBallItem,
  makeInnings,
  makeScorecard,
} from "./liveFixtures";

describe("live match utilities", () => {
  it("builds live innings and player names only from scorecard data", () => {
    const scorecard = makeScorecard();
    const names = playerNamesFromScorecard(scorecard);
    expect(names.p1).toBe("Arjun Mehta");
    expect(names.p7).toBe("Suresh Babu");
    const live = liveInningsFromScorecard(scorecard.innings[0]!);
    expect(live.totalRuns).toBe(5);
    expect(live.overs).toBe("0.2");
    expect(live.strikerName).toBe("Rohan Iyer");
    expect(INITIAL_BALL_WINDOW).toBe(60);
  });

  it("maps persisted ball items and live events into delivery views", () => {
    const [first] = initialBalls();
    const initial = deliveryFromBallItem(first!, "initial");
    expect(initial).toMatchObject({
      seq: 1,
      batterName: "Arjun Mehta",
      bowlerName: "Suresh Babu",
      totalRuns: 4,
      source: "initial",
    });
    const replayed = deliveryFromBallItem(first!);
    expect(replayed.source).toBe("replay");
    const live = deliveryFromBallEvent(makeBallEvent(3), {
      p1: "Arjun Mehta",
      p2: "Rohan Iyer",
      p7: "Suresh Babu",
      p8: "Ajay Deshpande",
    });
    expect(live).toMatchObject({
      seq: 3,
      batterName: "Rohan Iyer",
      bowlerName: "Suresh Babu",
      deliveryType: "six",
      source: "live",
    });
  });

  it("applies authoritative event score and innings_state without local cricket rules", () => {
    const scorecard = makeScorecard();
    const live = liveInningsFromScorecard(scorecard.innings[0]!);
    const event = makeBallEvent(3, {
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
    const names = playerNamesFromScorecard(scorecard);
    const next = applyBallEventToInnings(live, event, names);
    expect(next).toMatchObject({
      totalRuns: 17,
      wickets: 1,
      legalBalls: 3,
      overs: "0.3",
      runRate: 34,
      strikerId: "p3",
      strikerName: "Kabir Singh",
      nonStrikerId: "p2",
      nonStrikerName: "Rohan Iyer",
      bowlerId: "p8",
      bowlerName: "Ajay Deshpande",
    });

    const legacy = makeBallEvent(4, {
      score: {
        total_runs: 18,
        wickets: 1,
        legal_balls: 4,
        overs: "0.4",
      },
      innings_state: undefined,
    });
    const afterLegacy = applyBallEventToInnings(next, legacy, names);
    expect(afterLegacy).toMatchObject({
      totalRuns: 18,
      wickets: 1,
      legalBalls: 4,
      overs: "0.4",
      runRate: 34,
      strikerId: "p3",
      bowlerId: "p8",
    });
    expect(
      applyBallEventToInnings(live, makeBallEvent(5, { innings_id: "other" }), names),
    ).toBeNull();
  });

  it("merges deliveries by seq, sorts ascending and bounds the feed window", () => {
    const initial = initialBalls().map((ball) =>
      deliveryFromBallItem(ball, "initial"),
    );
    const live = [makeBallEvent(3), makeBallEvent(3), makeBallEvent(2)].map(
      (event) => deliveryFromBallEvent(event, {}),
    );
    const merged = mergeDeliveries(initial, live);
    expect(merged.map((delivery) => delivery.seq)).toEqual([1, 2, 3]);
    expect(merged[2]?.source).toBe("live");

    const many = Array.from({ length: 205 }, (_, index) => {
      const seq = index + 1;
      return deliveryFromBallItem(makeBallItem(seq), "initial");
    });
    const bounded = mergeDeliveries([], many);
    expect(bounded).toHaveLength(200);
    expect(bounded[0]?.seq).toBe(6);
    expect(bounded[199]?.seq).toBe(205);
  });

  it("detects stale scorecards using cycle and innings sequence bounds", () => {
    const latest = {
      seq: 10,
      cycleId: "cycle-1",
      cycleNumber: 1,
      inningsId: "innings-1",
      inningsNumber: 1,
    };
    expect(isScorecardStale(makeScorecard(), null)).toBe(false);
    expect(isScorecardStale(makeScorecard(), latest)).toBe(true);
    expect(
      isScorecardStale(
        makeScorecard({
          innings: [makeInnings({ last_seq: 10 })],
        }),
        latest,
      ),
    ).toBe(false);
    expect(
      isScorecardStale(
        makeScorecard({
          innings: [makeInnings({ last_seq: 9 })],
        }),
        latest,
      ),
    ).toBe(true);
    expect(
      isScorecardStale(
        makeScorecard({
          cycle_id: "cycle-0",
          cycle_number: 0,
        }),
        latest,
      ),
    ).toBe(true);
    const secondInnings = makeScorecard({
      innings: [
        makeInnings(),
        makeInnings({
          innings_id: "innings-2",
          innings_number: 2,
          last_seq: 4,
        }),
      ],
    });
    expect(isScorecardStale(secondInnings, latest)).toBe(true);
    expect(
      isScorecardStale(secondInnings, {
        ...latest,
        inningsId: "innings-2",
        inningsNumber: 2,
        seq: 4,
      }),
    ).toBe(false);
    expect(
      isScorecardStale(
        makeScorecard({
          innings: [makeInnings({ last_seq: 9 })],
        }),
        {
          seq: 10,
          cycleId: "cycle-1",
          cycleNumber: 1,
          inningsId: "innings-2",
          inningsNumber: 2,
        },
      ),
    ).toBe(true);
  });

  it("rejects scorecards that are behind already applied deliveries", () => {
    const applied = new Map([["innings-1", 10]]);
    expect(isScorecardBehindApplied(makeScorecard(), applied)).toBe(true);
    expect(
      isScorecardBehindApplied(
        makeScorecard({ innings: [makeInnings({ last_seq: 10 })] }),
        applied,
      ),
    ).toBe(false);
    expect(
      isScorecardBehindApplied(
        makeScorecard({ innings: [makeInnings({ last_seq: null })] }),
        applied,
      ),
    ).toBe(false);
    expect(isScorecardBehindApplied(makeScorecard(), new Map())).toBe(false);
  });

  it("selects current-over deliveries and formats outcomes from stored fields", () => {
    const live: LiveInnings = liveInningsFromScorecard(makeInnings());
    const deliveries = [
      deliveryFromBallItem(makeBallItem(1, { over_number: 1 }), "initial"),
      deliveryFromBallItem(makeBallItem(2, { over_number: 1 }), "initial"),
      deliveryFromBallItem(makeBallItem(3, { over_number: 2 }), "initial"),
      deliveryFromBallItem(
        makeBallItem(4, { over_number: 2, innings_id: "old-innings" }),
        "initial",
      ),
    ];
    expect(
      currentOverDeliveries(deliveries, live).map((delivery) => delivery.seq),
    ).toEqual([3]);
    expect(recentSequence(deliveries, 2).map((delivery) => delivery.seq)).toEqual([
      3,
      4,
    ]);

    const boundary = deliveryFromBallItem(
      makeBallItem(5, { delivery_type: "six", total_runs: 6 }),
    );
    expect(deliveryOutcomeLabel(boundary)).toBe("6 runs");
    const wide = deliveryFromBallItem(
      makeBallItem(6, {
        delivery_type: "wide",
        extra_type: "wide",
        total_runs: 1,
        extra_runs: 1,
        is_legal: false,
      }),
    );
    expect(deliveryOutcomeLabel(wide)).toBe("Wide · 1 run");
    const wicket = deliveryFromBallItem(
      makeBallItem(7, {
        delivery_type: "wicket",
        is_wicket: true,
        wicket_type: "bowled",
        total_runs: 0,
      }),
    );
    expect(deliveryOutcomeLabel(wicket)).toBe("Wicket · Bowled");
  });
});
