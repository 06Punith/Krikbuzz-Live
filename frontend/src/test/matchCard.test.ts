import { describe, expect, it } from "vitest";

import type { MatchSummary } from "../types/api";
import { liveInningsFromScorecard } from "../utils/liveMatch";
import {
  buildMatchCardView,
  liveFeedPresentation,
  matchStatusBadge,
  matchStatusLabel,
} from "../utils/matchCard";
import { makeDetail, makeInnings, makeScorecard } from "./liveFixtures";

const summary: MatchSummary = {
  id: "demo",
  name: "Mumbai Mavericks vs Chennai Chargers",
  status: "live",
  format: "T20",
  is_simulated: true,
  run_rate: 15,
  teams: [
    {
      name: "Mumbai Mavericks",
      short_name: "MUM",
      runs: 5,
      wickets: 0,
      overs: "0.2",
    },
    { name: "Chennai Chargers", short_name: "CHE" },
  ],
};

describe("match card view", () => {
  it("merges scorecard rows with the ball-projected live innings", () => {
    const chennaiInnings = makeInnings({
      innings_id: "innings-1",
      innings_number: 1,
      batting_team: "Chennai Chargers",
      batting_team_short_name: "CHE",
      bowling_team: "Mumbai Mavericks",
      bowling_team_short_name: "MUM",
      status: "completed",
      completed: true,
      total_runs: 183,
      wickets: 10,
      legal_balls: 120,
      overs: "20.0",
      run_rate: 9.15,
      last_seq: 120,
    });
    const staleMumbaiInnings = makeInnings({
      innings_id: "innings-2",
      innings_number: 2,
      total_runs: 9,
      wickets: 0,
      legal_balls: 2,
      overs: "0.2",
      run_rate: 27,
      last_seq: 121,
    });
    const liveMumbaiInnings = makeInnings({
      innings_id: "innings-2",
      innings_number: 2,
      total_runs: 11,
      wickets: 0,
      legal_balls: 3,
      overs: "0.3",
      run_rate: 22,
      last_seq: 122,
    });
    const scorecard = makeScorecard({
      cycle_number: 2,
      innings: [chennaiInnings, staleMumbaiInnings],
    });

    const view = buildMatchCardView(
      { ...summary, teams: [...(summary.teams ?? [])] },
      {
        detail: makeDetail({
          teams: [...(summary.teams ?? [])],
          run_rate: 15,
        }),
        scorecard,
        innings: liveInningsFromScorecard(liveMumbaiInnings),
      },
    );

    expect(view.id).toBe("demo");
    expect(view.name).toBe("Mumbai Mavericks vs Chennai Chargers");
    expect(view.status).toBe("live");
    expect(view.isSimulated).toBe(true);
    expect(view.runRate).toBe(22);
    expect(view.teams[0]).toMatchObject({
      name: "Mumbai Mavericks",
      shortName: "MUM",
      runs: 11,
      wickets: 0,
      overs: "0.3",
    });
    expect(view.teams[1]).toMatchObject({
      name: "Chennai Chargers",
      shortName: "CHE",
      runs: 183,
      wickets: 10,
      overs: "20.0",
    });
  });

  it("marks a team without a current-cycle innings as yet to bat", () => {
    const scorecard = makeScorecard({ innings: [makeInnings()] });
    const view = buildMatchCardView(summary, {
      scorecard,
      detail: makeDetail({ teams: [...(summary.teams ?? [])] }),
      innings: null,
    });

    expect(view.teams[0]).toMatchObject({ shortName: "MUM", runs: 5, overs: "0.2" });
    expect(view.teams[1]).toMatchObject({
      shortName: "CHE",
      runs: null,
      wickets: null,
      overs: null,
    });
    expect(view.runRate).toBe(15);
  });

  it("derives team rows from the scorecard when list and detail teams are missing", () => {
    const scorecard = makeScorecard({
      innings: [
        makeInnings({
          innings_id: "innings-1",
          batting_team: "Chennai Chargers",
          batting_team_short_name: "CHE",
          total_runs: 183,
          wickets: 10,
          overs: "20.0",
        }),
        makeInnings({
          innings_id: "innings-2",
          innings_number: 2,
          total_runs: 11,
          overs: "0.3",
        }),
      ],
    });
    const view = buildMatchCardView(
      { ...summary, teams: [], run_rate: undefined },
      { scorecard, innings: null },
    );

    expect(view.teams.map((team) => team.shortName)).toEqual(["CHE", "MUM"]);
    expect(view.teams[0]?.runs).toBe(183);
    expect(view.teams[1]?.runs).toBe(11);
    expect(view.runRate).toBe(15);
  });

  it("falls back from live state to detail and list run rate", () => {
    const noScorecard = buildMatchCardView(summary, {
      detail: makeDetail({ run_rate: 7.5 }),
      scorecard: null,
      innings: null,
    });
    expect(noScorecard.runRate).toBe(7.5);

    const listOnly = buildMatchCardView({ ...summary, run_rate: 8.42 });
    expect(listOnly.runRate).toBe(8.42);
    expect(listOnly.teams[1]?.runs).toBeNull();

    const invalidRate = buildMatchCardView({
      ...summary,
      run_rate: Number.NaN,
    });
    expect(invalidRate.runRate).toBeNull();
  });

  it("treats an omitted simulated flag as simulated", () => {
    const view = buildMatchCardView({
      ...summary,
      is_simulated: undefined as unknown as boolean,
    });
    expect(view.isSimulated).toBe(true);

    const realView = buildMatchCardView({
      ...summary,
      is_simulated: false,
    });
    expect(realView.isSimulated).toBe(false);
  });

  it("keeps conflicting simulated flags simulated", () => {
    const listSaysSimulated = buildMatchCardView(
      { ...summary, is_simulated: true },
      { detail: makeDetail({ is_simulated: false }) },
    );
    expect(listSaysSimulated.isSimulated).toBe(true);

    const detailSaysSimulated = buildMatchCardView(
      { ...summary, is_simulated: false },
      { detail: makeDetail({ is_simulated: true }) },
    );
    expect(detailSaysSimulated.isSimulated).toBe(true);

    const onlyDetailExplicit = buildMatchCardView(
      { ...summary, is_simulated: undefined as unknown as boolean },
      { detail: makeDetail({ is_simulated: false }) },
    );
    expect(onlyDetailExplicit.isSimulated).toBe(false);
  });

  it("ignores live payloads from another match", () => {
    const view = buildMatchCardView(summary, {
      detail: makeDetail({ id: "other", name: "Other match" }),
      scorecard: makeScorecard({ match_id: "other" }),
      innings: liveInningsFromScorecard(makeInnings({ total_runs: 99, overs: "9.9" })),
    });
    expect(view.name).toBe("Mumbai Mavericks vs Chennai Chargers");
    expect(view.teams[0]?.runs).toBe(5);
  });
});

describe("match status badges", () => {
  it("labels simulated live matches distinctly from real live matches", () => {
    expect(matchStatusBadge("live", true)).toMatchObject({
      label: "Simulated live",
      tone: "gold",
      pulse: true,
      isSimulated: true,
      isLive: true,
    });
    expect(matchStatusBadge("live", false)).toMatchObject({
      label: "Live",
      tone: "live",
      pulse: true,
      isSimulated: false,
      isLive: true,
    });
  });

  it("does not show a live badge for non-live matches", () => {
    expect(matchStatusBadge("completed", true)).toMatchObject({
      label: "Simulated · Completed",
      tone: "lime",
      pulse: false,
      isLive: false,
    });
    expect(matchStatusBadge("completed", false)).toMatchObject({
      label: "Completed",
      tone: "neutral",
      pulse: false,
      isLive: false,
    });
  });

  it("formats unknown statuses without inventing state", () => {
    expect(matchStatusLabel("rain_delay")).toBe("Rain Delay");
    expect(matchStatusLabel("")).toBe("Unknown");
    expect(matchStatusBadge("", false).label).toBe("Unknown");
  });
});

describe("live feed presentation", () => {
  const ready = {
    phase: "ready" as const,
    connectionStatus: "live" as const,
    recovering: false,
    attempt: 0,
    lastCloseCode: null,
  };

  it("reports connection, replay and recovery states honestly", () => {
    expect(
      liveFeedPresentation({ ...ready, phase: "loading", connectionStatus: "idle" }),
    ).toMatchObject({ state: "loading", label: "Connecting feed…" });
    expect(
      liveFeedPresentation({ ...ready, phase: "error", connectionStatus: "idle" }),
    ).toMatchObject({ state: "unavailable", label: "Live feed unavailable" });
    expect(liveFeedPresentation(ready)).toMatchObject({
      state: "live",
      label: "Realtime connected",
    });
    expect(
      liveFeedPresentation({ ...ready, connectionStatus: "syncing" }),
    ).toMatchObject({ state: "syncing", label: "Syncing feed…" });
    expect(
      liveFeedPresentation({ ...ready, recovering: true }),
    ).toMatchObject({ state: "recovering", label: "Catching up…" });
    expect(
      liveFeedPresentation({
        ...ready,
        connectionStatus: "reconnecting",
        attempt: 2,
      }),
    ).toMatchObject({
      state: "reconnecting",
      label: "Reconnecting (attempt 2)…",
    });
    expect(
      liveFeedPresentation({
        ...ready,
        connectionStatus: "unavailable",
        lastCloseCode: 4404,
      }),
    ).toMatchObject({ state: "unavailable", label: "Feed closed" });
  });
});
