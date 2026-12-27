import type {
  AskResponse,
  BallItem,
  BattingLine,
  BowlingLine,
  CommentaryItem,
  InningsBrief,
  InningsScorecard,
  InningsSummaryItem,
  MatchDetail,
  MatchScorecard,
  MatchStats,
} from "../types/api";
import type {
  BallEvent,
  CommentaryEvent,
  InningsSummaryEvent,
} from "../types/realtime";

const BATTING_LINES: BattingLine[] = [
  {
    player_id: "p1",
    name: "Arjun Mehta",
    batting_order: 1,
    did_bat: true,
    runs: 5,
    balls_faced: 2,
    fours: 1,
    sixes: 0,
    strike_rate: 250,
    is_out: false,
    dismissal: null,
    dismissal_bowler_id: null,
    dismissal_bowler_name: null,
  },
  {
    player_id: "p2",
    name: "Rohan Iyer",
    batting_order: 2,
    did_bat: true,
    runs: 0,
    balls_faced: 0,
    fours: 0,
    sixes: 0,
    strike_rate: null,
    is_out: false,
    dismissal: null,
    dismissal_bowler_id: null,
    dismissal_bowler_name: null,
  },
  {
    player_id: "p3",
    name: "Kabir Singh",
    batting_order: 3,
    did_bat: false,
    runs: 0,
    balls_faced: 0,
    fours: 0,
    sixes: 0,
    strike_rate: null,
    is_out: false,
    dismissal: null,
    dismissal_bowler_id: null,
    dismissal_bowler_name: null,
  },
];

const BOWLING_LINES: BowlingLine[] = [
  {
    player_id: "p7",
    name: "Suresh Babu",
    overs: "0.2",
    legal_balls: 2,
    maidens: 0,
    runs_conceded: 5,
    wickets: 0,
    wides: 0,
    no_balls: 0,
    economy: 15,
  },
  {
    player_id: "p8",
    name: "Ajay Deshpande",
    overs: "0.0",
    legal_balls: 0,
    maidens: 0,
    runs_conceded: 0,
    wickets: 0,
    wides: 0,
    no_balls: 0,
    economy: null,
  },
];

export function makeInnings(
  overrides: Partial<InningsScorecard> = {},
): InningsScorecard {
  return {
    innings_id: "innings-1",
    innings_number: 1,
    batting_team: "Mumbai Mavericks",
    batting_team_short_name: "MUM",
    bowling_team: "Chennai Chargers",
    bowling_team_short_name: "CHE",
    status: "in_progress",
    completed: false,
    total_runs: 5,
    wickets: 0,
    legal_balls: 2,
    overs: "0.2",
    run_rate: 15,
    target: null,
    total_deliveries: 2,
    last_seq: 2,
    batting: BATTING_LINES,
    bowling: BOWLING_LINES,
    extras: { wides: 0, no_balls: 0, byes: 0, leg_byes: 0, total: 0 },
    fall_of_wickets: [],
    current_over: { over_number: 1, deliveries: [] },
    current_striker_id: "p2",
    current_striker_name: "Rohan Iyer",
    non_striker_id: "p1",
    non_striker_name: "Arjun Mehta",
    current_bowler_id: "p7",
    current_bowler_name: "Suresh Babu",
    needs_new_bowler: false,
    result_summary: null,
    ...overrides,
  };
}

export function makeScorecard(
  overrides: Partial<MatchScorecard> = {},
): MatchScorecard {
  return {
    match_id: "demo",
    match_name: "Mumbai Mavericks vs Chennai Chargers",
    status: "live",
    format: "T20",
    cycle_id: "cycle-1",
    cycle_number: 1,
    cycle_status: "live",
    cycle_result_summary: null,
    innings: [makeInnings()],
    ...overrides,
  };
}

export function makeDetail(
  overrides: Partial<MatchDetail> = {},
): MatchDetail {
  const brief: InningsBrief = {
    innings_id: "innings-1",
    innings_number: 1,
    batting_team: "Mumbai Mavericks",
    batting_team_short_name: "MUM",
    bowling_team: "Chennai Chargers",
    bowling_team_short_name: "CHE",
    status: "in_progress",
    total_runs: 5,
    wickets: 0,
    legal_balls: 2,
    overs: "0.2",
    run_rate: 15,
    target: null,
    result_summary: null,
  };
  return {
    id: "demo",
    name: "Mumbai Mavericks vs Chennai Chargers",
    status: "live",
    format: "T20",
    is_simulated: true,
    teams: [
      {
        name: "Mumbai Mavericks",
        short_name: "MUM",
        runs: 5,
        wickets: 0,
        overs: "0.2",
      },
      {
        name: "Chennai Chargers",
        short_name: "CHE",
      },
    ],
    current_innings: 1,
    run_rate: 15,
    last_event_at: "2026-12-21T10:00:00Z",
    last_seq: 2,
    cycle_id: "cycle-1",
    cycle_number: 1,
    cycle_status: "live",
    cycle_result_summary: null,
    innings: [brief],
    ...overrides,
  };
}

export function makeStats(overrides: Partial<MatchStats> = {}): MatchStats {
  return {
    match_id: "demo",
    cycle_id: "cycle-1",
    cycle_number: 1,
    cycle_status: "live",
    cycle_result_summary: null,
    total_deliveries: 2,
    total_runs: 5,
    total_wickets: 0,
    legal_balls: 2,
    overs: "0.2",
    run_rate: 15,
    fours: 1,
    sixes: 0,
    dot_balls: 0,
    extras: { wides: 0, no_balls: 0, byes: 0, leg_byes: 0, total: 0 },
    innings: [
      {
        innings_number: 1,
        runs: 5,
        wickets: 0,
        legal_balls: 2,
        overs: "0.2",
        run_rate: 15,
        extras: { wides: 0, no_balls: 0, byes: 0, leg_byes: 0, total: 0 },
        fours: 1,
        sixes: 0,
        dot_balls: 0,
        total_deliveries: 2,
      },
    ],
    last_seq: 2,
    last_event_at: "2026-12-21T10:00:00Z",
    cycles_completed: 0,
    ...overrides,
  };
}

export function makeBallItem(
  seq: number,
  overrides: Partial<BallItem> = {},
): BallItem {
  return {
    id: `ball-${seq}`,
    seq,
    match_id: "demo",
    cycle_id: "cycle-1",
    innings_id: "innings-1",
    innings_number: 1,
    over_number: 1,
    delivery_in_over: seq,
    legal_ball_in_over: seq,
    batter_id: "p1",
    batter_name: "Arjun Mehta",
    non_striker_id: "p2",
    non_striker_name: "Rohan Iyer",
    bowler_id: "p7",
    bowler_name: "Suresh Babu",
    batter_runs: 4,
    extra_runs: 0,
    total_runs: 4,
    extra_type: null,
    delivery_type: "four",
    is_legal: true,
    is_wicket: false,
    wicket_type: null,
    dismissed_batter_id: null,
    dismissed_batter_name: null,
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  };
}

export function initialBalls(): BallItem[] {
  return [
    makeBallItem(1, {
      delivery_in_over: 1,
      legal_ball_in_over: 1,
      batter_runs: 4,
      total_runs: 4,
      delivery_type: "four",
    }),
    makeBallItem(2, {
      delivery_in_over: 2,
      legal_ball_in_over: 2,
      batter_id: "p1",
      batter_name: "Arjun Mehta",
      batter_runs: 1,
      total_runs: 1,
      delivery_type: "runs",
    }),
  ];
}

export function makeBallEvent(
  seq: number,
  overrides: Partial<BallEvent> = {},
): BallEvent {
  return {
    type: "ball",
    match_id: "demo",
    cycle_id: "cycle-1",
    cycle_number: 1,
    ball_id: `ball-${seq}`,
    seq,
    innings_id: "innings-1",
    innings_number: 1,
    over_number: 1,
    delivery_in_over: seq,
    legal_ball_in_over: seq,
    batter_id: "p2",
    non_striker_id: "p1",
    bowler_id: "p7",
    batter_runs: 6,
    extra_runs: 0,
    total_runs: 6,
    extra_type: null,
    delivery_type: "six",
    is_legal: true,
    is_wicket: false,
    wicket_type: null,
    dismissed_batter_id: null,
    score: {
      total_runs: 11,
      wickets: 0,
      legal_balls: 3,
      overs: "0.3",
    },
    innings_state: {
      striker_id: "p2",
      non_striker_id: "p1",
      bowler_id: "p7",
      run_rate: 22,
    },
    ...overrides,
  };
}

export function streamReady(
  since: number,
  lastSeq: number,
): {
  type: "stream_ready";
  match_id: string;
  since: number;
  last_seq: number;
} {
  return {
    type: "stream_ready",
    match_id: "demo",
    since,
    last_seq: lastSeq,
  };
}

export function makeCommentaryItem(
  overrides: Partial<CommentaryItem> = {},
): CommentaryItem {
  const seq = overrides.seq ?? 1;
  return {
    id: `commentary-${seq}`,
    match_id: "demo",
    cycle_id: "cycle-1",
    cycle_number: 1,
    ball_id: `ball-${seq}`,
    innings_id: "innings-1",
    innings_number: 1,
    over_number: 1,
    delivery_in_over: seq,
    seq,
    text: `Grounded commentary for delivery ${seq}.`,
    provider: "gemini",
    model: "scripted-gemini",
    is_fallback: false,
    created_at: "2026-12-21T10:01:00Z",
    ...overrides,
  };
}

export function makeCommentaryEvent(
  seq: number,
  overrides: Partial<CommentaryItem> = {},
): CommentaryEvent {
  return { type: "commentary", ...makeCommentaryItem({ seq, ...overrides }) };
}

export function makeSummaryItem(
  overrides: Partial<InningsSummaryItem> = {},
): InningsSummaryItem {
  return {
    id: "summary-1",
    match_id: "demo",
    cycle_id: "cycle-1",
    cycle_number: 1,
    innings_id: "innings-1",
    innings_number: 1,
    highlights: [
      "Mumbai Mavericks posted 142/10 in 14.2 overs.",
      "Arjun Mehta top-scored with 58 runs.",
      "Ajay Deshpande took 3 wickets.",
    ],
    provider: "gemini",
    model: "scripted-gemini",
    is_fallback: false,
    created_at: "2026-12-21T10:10:00Z",
    ...overrides,
  };
}

export function makeSummaryEvent(
  overrides: Partial<InningsSummaryItem> = {},
): InningsSummaryEvent {
  return { type: "innings_summary", ...makeSummaryItem(overrides) };
}

export function makeAskResponse(
  overrides: Partial<AskResponse> = {},
): AskResponse {
  return {
    match_id: "demo",
    question: "Who is batting now?",
    answer: "Arjun Mehta is batting on 5 runs.",
    intent: "current_batter",
    provider: "gemini",
    is_fallback: false,
    refused: false,
    ...overrides,
  };
}
