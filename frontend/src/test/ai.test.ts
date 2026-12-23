import { describe, expect, it } from "vitest";

import {
  groundedProviderLabel,
  mergeCommentary,
  mergeInningsSummaries,
} from "../utils/ai";
import {
  makeCommentaryItem,
  makeSummaryItem,
} from "./liveFixtures";

describe("mergeCommentary", () => {
  it("deduplicates by id and seq and keeps ascending sequence order", () => {
    const first = makeCommentaryItem({ seq: 1, text: "First" });
    const third = makeCommentaryItem({ seq: 3, text: "Third" });
    const second = makeCommentaryItem({ seq: 2, text: "Second" });
    const duplicateId = makeCommentaryItem({ seq: 4, id: first.id });
    const duplicateSeq = makeCommentaryItem({ seq: 2, id: "other-id" });

    const merged = mergeCommentary(
      [first, third],
      [second, duplicateId, duplicateSeq],
    );

    expect(merged.map((item) => item.id)).toEqual([first.id, second.id, third.id]);
    expect(merged.map((item) => item.seq)).toEqual([1, 2, 3]);
    expect(merged[1]?.text).toBe("Second");
  });

  it("returns the existing array when nothing new arrives", () => {
    const existing = [makeCommentaryItem({ seq: 1 })];
    const duplicate = makeCommentaryItem({ seq: 1 });
    expect(mergeCommentary(existing, [duplicate])).toBe(existing);
    expect(mergeCommentary(existing, [])).toBe(existing);
  });
});

describe("mergeInningsSummaries", () => {
  it("deduplicates by id and innings id and sorts newest first", () => {
    const first = makeSummaryItem({
      id: "summary-1",
      innings_id: "innings-1",
      innings_number: 1,
      cycle_number: 1,
    });
    const second = makeSummaryItem({
      id: "summary-2",
      innings_id: "innings-2",
      innings_number: 2,
      cycle_number: 1,
      created_at: "2026-12-21T10:20:00Z",
    });
    const nextCycle = makeSummaryItem({
      id: "summary-3",
      innings_id: "innings-3",
      innings_number: 1,
      cycle_number: 2,
      created_at: "2026-12-21T11:00:00Z",
    });
    const duplicateId = makeSummaryItem({
      id: first.id,
      innings_id: "innings-9",
      innings_number: 9,
    });
    const duplicateInnings = makeSummaryItem({
      id: "summary-other",
      innings_id: "innings-2",
      innings_number: 2,
      cycle_number: 2,
    });

    const merged = mergeInningsSummaries(
      [first],
      [second, nextCycle, duplicateId, duplicateInnings],
    );

    expect(merged.map((item) => item.id)).toEqual([
      "summary-3",
      "summary-2",
      "summary-1",
    ]);
    expect(merged[0]?.cycle_number).toBe(2);
  });

  it("returns the existing array when nothing new arrives", () => {
    const existing = [makeSummaryItem()];
    const duplicate = makeSummaryItem();
    expect(mergeInningsSummaries(existing, [duplicate])).toBe(existing);
  });
});

describe("groundedProviderLabel", () => {
  it("never labels deterministic fallbacks as AI-generated", () => {
    expect(
      groundedProviderLabel({ provider: "gemini", is_fallback: false }),
    ).toBe("AI · Gemini");
    expect(
      groundedProviderLabel({ provider: "fallback", is_fallback: true }),
    ).toBe("Deterministic fallback");
    expect(
      groundedProviderLabel({ provider: "fallback", is_fallback: false }),
    ).toBe("Deterministic fallback");
    expect(
      groundedProviderLabel({ provider: "gemini", is_fallback: true }),
    ).toBe("Deterministic fallback");
  });
});
