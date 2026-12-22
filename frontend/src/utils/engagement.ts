import type {
  ChatMessageItem,
  PredictionBucket,
  PredictionItem,
  PredictionStateResponse,
} from "../types/api";

export const PREDICTION_BUCKETS: ReadonlyArray<{
  value: PredictionBucket;
  label: string;
  hint: string;
}> = [
  { value: "0-5", label: "0–5", hint: "Quiet over" },
  { value: "6-10", label: "6–10", hint: "Steady scoring" },
  { value: "11+", label: "11+", hint: "Big over" },
];

export function bucketLabel(bucket: string): string {
  if (bucket === "0-5") return "0–5";
  if (bucket === "6-10") return "6–10";
  if (bucket === "11+") return "11+";
  return bucket;
}

/**
 * Merge REST history, POST responses and WebSocket chat frames by message ID.
 * The same accepted message can arrive through both POST and the live feed, so
 * identity-based de-duplication keeps exactly one row regardless of order.
 */
export function mergeChatMessages(
  existing: ChatMessageItem[],
  incoming: ChatMessageItem[],
): ChatMessageItem[] {
  if (incoming.length === 0) return existing;
  const byId = new Map<string, ChatMessageItem>();
  for (const message of existing) byId.set(message.id, message);
  for (const message of incoming) byId.set(message.id, message);
  return [...byId.values()].sort((left, right) => {
    const leftTime = Date.parse(left.created_at);
    const rightTime = Date.parse(right.created_at);
    if (
      Number.isFinite(leftTime) &&
      Number.isFinite(rightTime) &&
      leftTime !== rightTime
    ) {
      return leftTime - rightTime;
    }
    return left.id.localeCompare(right.id);
  });
}

/** Format backend accuracy (rounded to 2 dp) without noisy trailing zeros. */
export function formatAccuracy(accuracy: number): string {
  if (!Number.isFinite(accuracy)) return "0%";
  const fixed = accuracy.toFixed(2).replace(/\.?0+$/, "");
  return `${fixed}%`;
}

/**
 * A pending prediction that is no longer the open upcoming over: its over has
 * started (or the innings ended) and the backend is calculating/revealing it.
 */
export function findCalculatingPrediction(
  state: PredictionStateResponse,
): PredictionItem | null {
  for (const item of state.history) {
    if (item.status !== "pending") continue;
    const isOpenOver =
      state.open_over !== null &&
      item.innings_number === state.innings_number &&
      item.over_number === state.open_over;
    if (!isOpenOver) return item;
  }
  return null;
}
