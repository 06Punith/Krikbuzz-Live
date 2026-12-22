import { useEffect, useRef, useState } from "react";

import {
  buildMatchWebSocketUrl,
  parseMatchRealtimeEvent,
} from "../services/liveEvents";
import type {
  ConnectionStatus,
  MatchRealtimeEvent,
} from "../types/realtime";

export const RECONNECT_BASE_DELAY_MS = 500;
export const RECONNECT_MAX_DELAY_MS = 10_000;

const NON_RETRYABLE_CLOSE_CODES = new Set([4400, 4401, 4404]);

/**
 * Exponential backoff capped at RECONNECT_MAX_DELAY_MS with equal jitter
 * (50%-100% of the capped delay) so a herd of clients does not reconnect in
 * lockstep after a Redis interruption.
 */
export function computeReconnectDelay(
  attempt: number,
  random: () => number = Math.random,
): number {
  const exponent = Math.max(0, Math.min(attempt, 10));
  const capped = Math.min(
    RECONNECT_MAX_DELAY_MS,
    RECONNECT_BASE_DELAY_MS * 2 ** exponent,
  );
  const sample = Math.min(1, Math.max(0, random()));
  return Math.round(capped * (0.5 + 0.5 * sample));
}

export interface UseMatchWebSocketOptions {
  enabled: boolean;
  matchId: string;
  getSince: () => number;
  onEvent: (event: MatchRealtimeEvent) => void;
  /** A frame was rejected by the parser; the applied sequence is uncertain. */
  onInvalidFrame?: () => void;
}

export interface MatchWebSocketState {
  status: ConnectionStatus;
  attempt: number;
  lastCloseCode: number | null;
}

export function useMatchWebSocket({
  enabled,
  matchId,
  getSince,
  onEvent,
  onInvalidFrame,
}: UseMatchWebSocketOptions): MatchWebSocketState {
  const [status, setStatus] = useState<ConnectionStatus>("idle");
  const [attempt, setAttempt] = useState(0);
  const [lastCloseCode, setLastCloseCode] = useState<number | null>(null);
  const getSinceRef = useRef(getSince);
  getSinceRef.current = getSince;
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;
  const onInvalidFrameRef = useRef(onInvalidFrame);
  onInvalidFrameRef.current = onInvalidFrame;

  useEffect(() => {
    if (!enabled) {
      setStatus("idle");
      setAttempt(0);
      setLastCloseCode(null);
      return;
    }

    let disposed = false;
    let timer: number | null = null;
    let socket: WebSocket | null = null;
    let attemptCount = 0;

    const clearSocket = () => {
      if (!socket) return;
      const stale = socket;
      socket = null;
      stale.onopen = null;
      stale.onmessage = null;
      stale.onerror = null;
      stale.onclose = null;
      try {
        stale.close(1000, "Leaving match centre");
      } catch {
        // The socket may already be closed or still connecting.
      }
    };

    const scheduleReconnect = (code: number | null) => {
      if (disposed) return;
      const delay = computeReconnectDelay(attemptCount);
      attemptCount += 1;
      setAttempt(attemptCount);
      setLastCloseCode(code);
      setStatus("reconnecting");
      timer = window.setTimeout(() => {
        timer = null;
        if (!disposed) connect();
      }, delay);
    };

    const markLive = () => {
      if (disposed) return;
      setLastCloseCode(null);
      setStatus("live");
    };

    // Only real deliveries reset the backoff. A connection that reaches
    // stream_ready and then fails immediately must keep backing off instead of
    // reconnecting every few hundred milliseconds.
    const resetBackoff = () => {
      attemptCount = 0;
      setAttempt(0);
    };

    const connect = () => {
      if (disposed) return;
      const since = Math.max(0, Math.floor(getSinceRef.current()));
      let nextSocket: WebSocket;
      try {
        nextSocket = new WebSocket(
          buildMatchWebSocketUrl(matchId, since, { ready: true }),
        );
      } catch {
        scheduleReconnect(null);
        return;
      }
      socket = nextSocket;

      nextSocket.onopen = () => {
        if (disposed || socket !== nextSocket) return;
        setStatus("syncing");
      };

      nextSocket.onmessage = (message: MessageEvent) => {
        if (disposed || socket !== nextSocket) return;
        const event = parseMatchRealtimeEvent(message.data, matchId);
        if (!event) {
          // A rejected frame may have carried the next sequence; ask the
          // replay controller to reconcile from its last applied sequence
          // rather than silently dropping a persisted delivery.
          onInvalidFrameRef.current?.();
          return;
        }
        // The server emits stream_ready only after its Redis subscription is
        // confirmed and persisted replay has finished. Until then (including
        // while replay frames are arriving) the feed is syncing, not live.
        if (event.type === "stream_ready") markLive();
        if (event.type === "ball") resetBackoff();
        onEventRef.current(event);
      };

      nextSocket.onerror = () => {
        // The browser always follows error with close; reconnect is scheduled
        // in onclose so no timer is leaked on transient errors.
      };

      nextSocket.onclose = (closeEvent: CloseEvent) => {
        if (disposed || socket !== nextSocket) return;
        socket = null;
        const code =
          typeof closeEvent.code === "number" ? closeEvent.code : null;
        if (code !== null && NON_RETRYABLE_CLOSE_CODES.has(code)) {
          attemptCount = 0;
          setAttempt(0);
          setLastCloseCode(code);
          setStatus("unavailable");
          return;
        }
        scheduleReconnect(code);
      };
    };

    attemptCount = 0;
    setAttempt(0);
    setLastCloseCode(null);
    setStatus("connecting");
    connect();

    return () => {
      disposed = true;
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      clearSocket();
    };
  }, [enabled, matchId]);

  return { status, attempt, lastCloseCode };
}
