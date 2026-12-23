import type {
  BallItem,
  ChatMessageItem,
  CommentaryItem,
  InningsSummaryItem,
} from "../types/api";
import type {
  BallEvent,
  LifecycleEvent,
  MatchRealtimeEvent,
} from "../types/realtime";
import { ApiError } from "./api";

export interface MatchReplayHooks {
  fetchBallsAfter(since: number, signal: AbortSignal): Promise<BallItem[]>;
  onLiveBall: (event: BallEvent) => void;
  onReplayedBall: (ball: BallItem) => void;
  onLifecycle: (event: LifecycleEvent) => void;
  onChat?: (message: ChatMessageItem) => void;
  onLeaderboard?: () => void;
  onCommentary?: (item: CommentaryItem) => void;
  onInningsSummary?: (item: InningsSummaryItem) => void;
  onRecoveryChange?: (recovering: boolean) => void;
  onRecoveryComplete?: () => void;
  onRecoveryError?: (error: unknown) => void;
}

const RECOVERY_RETRY_BASE_MS = 300;
const RECOVERY_RETRY_MAX_MS = 5_000;

/**
 * Client errors other than timeout/rate limiting will not fix themselves by
 * retrying (e.g. 404 after a match was removed), so recovery pauses until new
 * data arrives instead of hammering the API forever.
 */
function isPermanentRecoveryError(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.status >= 400 &&
    error.status < 500 &&
    error.status !== 408 &&
    error.status !== 429
  );
}

/**
 * Serializes live ball events with gap recovery via PostgreSQL-backed REST.
 *
 * - Duplicate/old ball sequences are ignored.
 * - A detected gap buffers live frames and starts one recovery at a time.
 * - Every persisted ball returned by `GET /balls?since=lastSeq` is applied in
 *   ascending order; buffered live frames are then drained in order without
 *   duplicates. If draining reveals another gap, recovery runs again instead
 *   of skipping a frame.
 */
export class MatchReplayController {
  readonly matchId: string;
  private readonly hooks: MatchReplayHooks;
  private lastSeqValue: number;
  private readonly buffer: BallEvent[] = [];
  private readonly bufferedSeqs = new Set<number>();
  private recovering = false;
  private recoveryPromise: Promise<void> | null = null;
  private knownHead: number | null = null;
  private disposed = false;
  private pausedPermanently = false;
  private abortController: AbortController | null = null;

  constructor(matchId: string, initialSeq: number, hooks: MatchReplayHooks) {
    if (!Number.isSafeInteger(initialSeq) || initialSeq < 0) {
      throw new RangeError("initialSeq must be a non-negative safe integer");
    }
    this.matchId = matchId;
    this.lastSeqValue = initialSeq;
    this.hooks = hooks;
  }

  get lastAppliedSeq(): number {
    return this.lastSeqValue;
  }

  get isRecovering(): boolean {
    return this.recovering;
  }

  ingest(event: MatchRealtimeEvent): void {
    if (this.disposed) return;
    // Chat and leaderboard events are non-sequenced live notifications. They
    // are applied immediately and never participate in ball gap recovery.
    if (event.type === "chat") {
      if (event.message.match_id !== this.matchId) return;
      this.hooks.onChat?.(event.message);
      return;
    }
    if (event.type === "leaderboard") {
      if (event.match_id !== this.matchId) return;
      this.hooks.onLeaderboard?.();
      return;
    }
    // Grounded AI rows are persisted asynchronously by the worker and have no
    // ball sequence. They are applied immediately and never trigger gap replay.
    if (event.type === "commentary") {
      if (event.match_id !== this.matchId) return;
      this.hooks.onCommentary?.(event);
      return;
    }
    if (event.type === "innings_summary") {
      if (event.match_id !== this.matchId) return;
      this.hooks.onInningsSummary?.(event);
      return;
    }
    if (event.match_id !== this.matchId) return;
    if (event.type === "stream_ready") {
      // The marker reports the server's replayed head after subscribing. If
      // it knows about persisted balls we have not applied, recover from REST
      // instead of assuming the stream is already complete.
      if (event.last_seq > this.lastSeqValue) {
        this.knownHead = Math.max(this.knownHead ?? 0, event.last_seq);
        if (!this.recovering) this.beginRecovery();
      }
      return;
    }
    if (event.type !== "ball") {
      this.hooks.onLifecycle(event);
      return;
    }
    if (event.seq <= this.lastSeqValue) return;
    if (this.recovering || event.seq > this.lastSeqValue + 1) {
      this.bufferLive(event);
      if (!this.recovering) this.beginRecovery();
      return;
    }
    this.applyLive(event);
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.abortController?.abort();
    this.abortController = null;
    this.buffer.length = 0;
    this.bufferedSeqs.clear();
    this.knownHead = null;
  }

  /**
   * Force a REST reconciliation from the last applied sequence, e.g. after the
   * frame parser rejected a frame whose sequence can no longer be trusted.
   */
  resync(): void {
    if (this.disposed || this.recovering) return;
    this.pausedPermanently = false;
    this.beginRecovery();
  }

  /** Resolves when the controller is idle between recovery passes (for tests). */
  async whenIdle(): Promise<void> {
    while (this.recoveryPromise !== null) {
      await this.recoveryPromise;
    }
  }

  private bufferLive(event: BallEvent): void {
    if (this.bufferedSeqs.has(event.seq)) return;
    this.bufferedSeqs.add(event.seq);
    this.buffer.push(event);
  }

  private shiftBuffer(): BallEvent | undefined {
    const next = this.buffer.shift();
    if (next) this.bufferedSeqs.delete(next.seq);
    return next;
  }

  private applyLive(event: BallEvent): void {
    this.lastSeqValue = event.seq;
    this.hooks.onLiveBall(event);
  }

  private beginRecovery(): void {
    if (this.recovering || this.disposed) return;
    this.pausedPermanently = false;
    this.recovering = true;
    this.hooks.onRecoveryChange?.(true);
    const controller = new AbortController();
    this.abortController = controller;
    this.recoveryPromise = this.runRecovery(controller.signal).finally(() => {
      if (this.abortController === controller) this.abortController = null;
      this.recovering = false;
      this.recoveryPromise = null;
      if (this.disposed || controller.signal.aborted) return;
      this.hooks.onRecoveryChange?.(false);
      if (this.pausedPermanently) {
        // Wait for new data or an explicit resync instead of a hot retry loop.
        return;
      }
      if (this.buffer.length === 0 && !this.hasPendingKnownHead()) {
        this.hooks.onRecoveryComplete?.();
      } else {
        // A frame or newer head arrived after the loop exited. Never leave it
        // buffered or silently ignore a known persisted sequence.
        this.beginRecovery();
      }
    });
  }

  private hasPendingKnownHead(): boolean {
    return this.knownHead !== null && this.knownHead > this.lastSeqValue;
  }

  private async runRecovery(signal: AbortSignal): Promise<void> {
    let attempt = 0;
    while (!this.disposed && !signal.aborted) {
      try {
        const balls = await this.hooks.fetchBallsAfter(
          this.lastSeqValue,
          signal,
        );
        if (this.disposed || signal.aborted) return;
        const sorted = balls
          .filter(
            (ball) =>
              ball.match_id === this.matchId &&
              Number.isSafeInteger(ball.seq) &&
              ball.seq > 0,
          )
          .sort((left, right) => left.seq - right.seq);
        let progressed = false;
        for (const ball of sorted) {
          if (this.disposed || signal.aborted) return;
          if (ball.seq <= this.lastSeqValue) continue;
          this.lastSeqValue = ball.seq;
          progressed = true;
          this.hooks.onReplayedBall(ball);
        }

        let blockedOnGap = false;
        while (this.buffer.length > 0) {
          const next = this.buffer[0];
          if (!next) break;
          if (next.seq <= this.lastSeqValue) {
            this.shiftBuffer();
            continue;
          }
          if (next.seq === this.lastSeqValue + 1) {
            this.shiftBuffer();
            this.applyLive(next);
            progressed = true;
            continue;
          }
          blockedOnGap = true;
          break;
        }
        if (!blockedOnGap) {
          if (this.hasPendingKnownHead()) {
            blockedOnGap = true;
          } else {
            this.knownHead = null;
            return;
          }
        }
        if (blockedOnGap && progressed) {
          attempt = 0;
          continue;
        }
        attempt += 1;
        await this.sleep(this.retryDelay(attempt), signal);
      } catch (error) {
        if (this.disposed || signal.aborted) return;
        this.hooks.onRecoveryError?.(error);
        if (isPermanentRecoveryError(error)) {
          this.pausedPermanently = true;
          return;
        }
        attempt += 1;
        await this.sleep(this.retryDelay(attempt), signal);
      }
    }
  }

  private retryDelay(attempt: number): number {
    return Math.min(
      RECOVERY_RETRY_MAX_MS,
      RECOVERY_RETRY_BASE_MS * 2 ** Math.min(attempt - 1, 4),
    );
  }

  private sleep(ms: number, signal: AbortSignal): Promise<void> {
    return new Promise((resolve) => {
      if (signal.aborted) {
        resolve();
        return;
      }
      const timer = window.setTimeout(() => {
        signal.removeEventListener("abort", onAbort);
        resolve();
      }, ms);
      const onAbort = () => {
        window.clearTimeout(timer);
        resolve();
      };
      signal.addEventListener("abort", onAbort, { once: true });
    });
  }
}
