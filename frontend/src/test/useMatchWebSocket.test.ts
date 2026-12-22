import { describe, expect, it } from "vitest";

import {
  RECONNECT_BASE_DELAY_MS,
  RECONNECT_MAX_DELAY_MS,
  computeReconnectDelay,
} from "../hooks/useMatchWebSocket";

describe("computeReconnectDelay", () => {
  it("uses exponential backoff capped at the max delay", () => {
    expect(RECONNECT_BASE_DELAY_MS).toBe(500);
    expect(RECONNECT_MAX_DELAY_MS).toBe(10_000);
    expect(computeReconnectDelay(0, () => 1)).toBe(500);
    expect(computeReconnectDelay(1, () => 1)).toBe(1000);
    expect(computeReconnectDelay(2, () => 1)).toBe(2000);
    expect(computeReconnectDelay(50, () => 1)).toBe(10_000);
  });

  it("applies 50%-100% jitter and clamps the random sample", () => {
    expect(computeReconnectDelay(0, () => 0)).toBe(250);
    expect(computeReconnectDelay(0, () => 0.5)).toBe(375);
    expect(computeReconnectDelay(50, () => 0)).toBe(5000);
    expect(computeReconnectDelay(0, () => -2)).toBe(250);
    expect(computeReconnectDelay(0, () => 2)).toBe(500);
  });
});
