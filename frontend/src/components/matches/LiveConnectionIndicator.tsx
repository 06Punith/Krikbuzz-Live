import type { ConnectionStatus } from "../../types/realtime";
import { cn } from "../../utils/cn";

interface StatusPresentation {
  label: string;
  detail: string;
  tone: string;
  dot: string;
}

function presentation(
  status: ConnectionStatus,
  recovering: boolean,
  attempt: number,
  lastCloseCode: number | null,
): StatusPresentation {
  if (recovering) {
    return {
      label: "Catching up",
      detail:
        "Recovering persisted deliveries after the last applied sequence. Live updates are paused until the replay finishes.",
      tone: "border-gold-400/35 bg-gold-400/[0.08] text-gold-400",
      dot: "bg-gold-400 animate-pulse",
    };
  }
  switch (status) {
    case "live":
      return {
        label: "Live",
        detail: "Realtime connection active. Scores update from persisted deliveries.",
        tone: "border-buzz-400/35 bg-buzz-400/[0.08] text-buzz-300",
        dot: "bg-buzz-400 animate-pulse",
      };
    case "syncing":
      return {
        label: "Syncing replay",
        detail: "Connected. Waiting for the server to finish replaying persisted deliveries.",
        tone: "border-ice-400/35 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
      };
    case "connecting":
      return {
        label: "Connecting",
        detail: "Opening the live match feed and subscribing to updates.",
        tone: "border-ice-400/35 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
      };
    case "reconnecting":
      return {
        label: "Reconnecting",
        detail:
          attempt > 0
            ? `Live updates are paused. Reconnect attempt ${attempt} uses exponential backoff with jitter.`
            : "Live updates are paused while the connection is re-established.",
        tone: "border-gold-400/35 bg-gold-400/[0.08] text-gold-400",
        dot: "bg-gold-400 animate-pulse",
      };
    case "unavailable":
      return {
        label: "Feed unavailable",
        detail:
          lastCloseCode === 4404
            ? "The live feed closed because this match does not exist on the server."
            : "The live feed closed and will not retry automatically. Check the match URL and reload.",
        tone: "border-flare-500/40 bg-flare-500/[0.08] text-flare-400",
        dot: "bg-flare-500",
      };
    case "idle":
      return {
        label: "Not connected",
        detail: "The live feed is not connected.",
        tone: "border-white/10 bg-white/[0.04] text-slate-400",
        dot: "bg-slate-600",
      };
  }
}

export function LiveConnectionIndicator({
  status,
  attempt,
  lastCloseCode,
  lastAppliedSeq,
  recovering,
  recoveryError,
  scorecardSyncing,
  refreshError,
}: {
  status: ConnectionStatus;
  attempt: number;
  lastCloseCode: number | null;
  lastAppliedSeq: number;
  recovering: boolean;
  recoveryError: string | null;
  scorecardSyncing: boolean;
  refreshError: string | null;
}) {
  const view = presentation(status, recovering, attempt, lastCloseCode);
  const showCloseCode =
    (status === "reconnecting" || status === "unavailable") &&
    lastCloseCode !== null;

  return (
    <div className="rounded-2xl border border-white/[0.08] bg-ink-900/70 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="status"
          aria-live="polite"
          data-connection-status={recovering ? "recovering" : status}
          className="flex min-w-0 items-center gap-3"
        >
          <span
            className={cn(
              "flex items-center gap-2 rounded-full border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.16em]",
              view.tone,
            )}
          >
            <span className={cn("size-1.5 rounded-full", view.dot)} aria-hidden="true" />
            {view.label}
          </span>
          <p className="min-w-0 text-xs leading-relaxed text-slate-400 sm:text-sm">
            {view.detail}
          </p>
        </div>
        {/* The applied sequence changes on every delivery; keep it visible but
            out of the polite live region so screen readers are not spammed. */}
        <div
          aria-hidden="true"
          className="flex shrink-0 items-center gap-2 font-mono text-[11px] text-slate-400"
        >
          <span className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1">
            seq #{lastAppliedSeq}
          </span>
          {showCloseCode && (
            <span className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1">
              close {lastCloseCode}
            </span>
          )}
        </div>
      </div>

      {(recoveryError || scorecardSyncing || refreshError) && (
        <div className="mt-3 space-y-1.5 border-t border-white/[0.06] pt-3 text-xs">
          {recoveryError && (
            <p role="alert" className="text-flare-400">
              Gap recovery hit an error and is retrying automatically: {recoveryError}
            </p>
          )}
          {refreshError && (
            <p role="alert" className="text-flare-400">
              Scorecard refresh failed: {refreshError} Live values are kept until the
              next successful refresh.
            </p>
          )}
          {scorecardSyncing && (
            <p className="text-slate-400">Refreshing the authoritative scorecard…</p>
          )}
        </div>
      )}
    </div>
  );
}
