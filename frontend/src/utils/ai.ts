import type {
  AiProvider,
  CommentaryItem,
  InningsSummaryItem,
} from "../types/api";

/**
 * Merge persisted commentary history with live WebSocket rows. A row can
 * arrive through REST and WS (or be replayed after reconnect), so identity is
 * de-duplicated by both row id and global ball sequence.
 */
export function mergeCommentary(
  existing: CommentaryItem[],
  incoming: CommentaryItem[],
): CommentaryItem[] {
  if (incoming.length === 0) return existing;
  const byId = new Map<string, CommentaryItem>();
  const seenSeqs = new Set<number>();
  for (const item of existing) {
    byId.set(item.id, item);
    seenSeqs.add(item.seq);
  }
  let changed = false;
  for (const item of incoming) {
    if (byId.has(item.id) || seenSeqs.has(item.seq)) continue;
    byId.set(item.id, item);
    seenSeqs.add(item.seq);
    changed = true;
  }
  if (!changed) return existing;
  return [...byId.values()].sort(
    (left, right) => left.seq - right.seq || left.id.localeCompare(right.id),
  );
}

/**
 * Merge innings summaries newest first. There is one summary per innings, so
 * de-duplication uses both row id and innings id.
 */
export function mergeInningsSummaries(
  existing: InningsSummaryItem[],
  incoming: InningsSummaryItem[],
): InningsSummaryItem[] {
  if (incoming.length === 0) return existing;
  const byId = new Map<string, InningsSummaryItem>();
  const seenInnings = new Set<string>();
  for (const item of existing) {
    byId.set(item.id, item);
    seenInnings.add(item.innings_id);
  }
  let changed = false;
  for (const item of incoming) {
    if (byId.has(item.id) || seenInnings.has(item.innings_id)) continue;
    byId.set(item.id, item);
    seenInnings.add(item.innings_id);
    changed = true;
  }
  if (!changed) return existing;
  return [...byId.values()].sort(compareSummariesNewestFirst);
}

function compareSummariesNewestFirst(
  left: InningsSummaryItem,
  right: InningsSummaryItem,
): number {
  if (left.cycle_number !== right.cycle_number) {
    return right.cycle_number - left.cycle_number;
  }
  if (left.innings_number !== right.innings_number) {
    return right.innings_number - left.innings_number;
  }
  const leftTime = Date.parse(left.created_at);
  const rightTime = Date.parse(right.created_at);
  if (leftTime !== rightTime) return rightTime - leftTime;
  return right.id.localeCompare(left.id);
}

/**
 * Label grounded AI content honestly. Deterministic fallbacks must never be
 * presented as AI-generated output.
 */
export function groundedProviderLabel(item: {
  provider: AiProvider;
  is_fallback: boolean;
}): string {
  if (item.is_fallback || item.provider === "fallback") {
    return "Deterministic fallback";
  }
  return item.provider === "groq" ? "AI · Groq" : "AI · Gemini";
}
