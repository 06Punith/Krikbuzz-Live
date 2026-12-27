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
  lastCloseCode: number | null,
): StatusPresentation {
  if (recovering) {
    return {
      label: "Catching up",
      detail: "Updating the score with balls you missed. Live updates resume in a moment.",
      tone: "border-gold-400/35 bg-gold-400/[0.08] text-gold-400",
      dot: "bg-gold-400 animate-pulse",
    };
  }
  switch (status) {
    case "live":
      return {
        label: "Live",
        detail: "Scores update as each ball is bowled.",
        tone: "border-buzz-400/35 bg-buzz-400/[0.08] text-buzz-300",
        dot: "bg-buzz-400 animate-pulse",
      };
    case "syncing":
      return {
        label: "Catching up",
        detail: "Connected. Loading the latest score.",
        tone: "border-ice-400/35 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
      };
    case "connecting":
      return {
        label: "Connecting",
        detail: "Joining the live match feed.",
        tone: "border-ice-400/35 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
      };
    case "reconnecting":
      return {
        label: "Reconnecting",
        detail: "Live updates are paused while the connection is restored.",
        tone: "border-gold-400/35 bg-gold-400/[0.08] text-gold-400",
        dot: "bg-gold-400 animate-pulse",
      };
    case "unavailable":
      return {
        label: "Feed unavailable",
        detail:
          lastCloseCode === 4404
            ? "This match is no longer available on the live feed."
            : "The live feed closed and will not reconnect automatically. Check the match page and reload.",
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
  lastCloseCode,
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
  const view = presentation(status, recovering, lastCloseCode);
  const showCloseCode =
    (status === "reconnecting" || status === "unavailable") &&
    lastCloseCode !== null;

  return (
    <div className="rounded-xl border border-white/[0.07] bg-ink-900/60 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="status"
          aria-live="polite"
          data-connection-status={recovering ? "recovering" : status}
          className="flex min-w-0 items-center gap-3"
        >
          <span
            className={cn(
              "flex shrink-0 items-center gap-2 rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em]",
              view.tone,
            )}
          >
            <span className={cn("size-1.5 rounded-full", view.dot)} aria-hidden="true" />
            {view.label}
          </span>
          <p className="min-w-0 text-xs leading-snug text-slate-400">
            {view.detail}
          </p>
        </div>
        {showCloseCode && (
          <span className="shrink-0 rounded-md border border-white/[0.08] bg-white/[0.03] px-2 py-1 font-mono text-[10px] text-slate-400">
            close {lastCloseCode}
          </span>
        )}
      </div>

      {(recoveryError || scorecardSyncing || refreshError) && (
        <div className="mt-2.5 space-y-1.5 border-t border-white/[0.06] pt-2.5 text-xs">
          {recoveryError && (
            <p role="alert" className="text-flare-400">
              Could not load missed updates. Retrying automatically: {recoveryError}
            </p>
          )}
          {refreshError && (
            <p role="alert" className="text-flare-400">
              Scorecard refresh failed: {refreshError} Showing the latest scores
              until the next update.
            </p>
          )}
          {scorecardSyncing && (
            <p className="text-slate-400">Refreshing scorecard…</p>
          )}
        </div>
      )}
    </div>
  );
}
