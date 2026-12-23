import type { InningsSummaryItem } from "../../types/api";
import { groundedProviderLabel } from "../../utils/ai";
import { Badge, Card } from "../ui/Card";
import {
  AlertIcon,
  RefreshIcon,
  SparkIcon,
  TrophyIcon,
} from "../ui/icons";

export interface InningsSummaryPanelProps {
  items: InningsSummaryItem[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function InningsSummaryPanel({
  items,
  loading,
  error,
  onRetry,
}: InningsSummaryPanelProps) {
  return (
    <Card
      className="p-5"
      data-testid="innings-summary-panel"
      aria-busy={loading || undefined}
    >
      <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
        Innings summaries
      </p>
      <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
        <TrophyIcon className="size-5 text-gold-400" />
        Three talking points
      </h2>
      <p className="mt-2 text-xs leading-relaxed text-slate-400">
        Each completed innings gets three grounded highlights persisted from
        real scorecard facts.
      </p>

      {loading && items.length === 0 ? (
        <div className="mt-4 space-y-2" aria-busy="true">
          {[0, 1].map((row) => (
            <div key={row} className="animate-shimmer h-20 rounded-xl" />
          ))}
          <p className="text-xs text-slate-400">Loading summaries…</p>
        </div>
      ) : error && items.length === 0 ? (
        <div
          role="alert"
          className="mt-4 rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <AlertIcon className="size-4 text-flare-400" />
            Could not load summaries
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            {error}
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 inline-flex h-9 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.05] px-3.5 text-sm font-semibold text-white transition-colors hover:border-buzz-400/50"
          >
            <RefreshIcon className="size-4" />
            Try again
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="mt-4 rounded-xl border border-dashed border-white/12 bg-ink-900/40 px-4 py-6 text-center">
          <div className="mx-auto flex size-10 items-center justify-center rounded-xl border border-gold-400/25 bg-gold-400/[0.08] text-gold-400">
            <SparkIcon className="size-5" />
          </div>
          <p className="mt-3 font-display text-lg font-bold uppercase tracking-wide text-white">
            No innings summaries yet
          </p>
          <p className="mx-auto mt-1 max-w-xs text-xs leading-relaxed text-slate-400">
            A three-point summary appears here when an innings completes.
          </p>
        </div>
      ) : (
        <>
          {error && (
            <div
              role="alert"
              className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3 py-2 text-xs text-gold-400"
            >
              <span>Summary refresh failed: {error}</span>
              <button
                type="button"
                onClick={onRetry}
                className="font-semibold underline decoration-gold-400/50 underline-offset-2 hover:text-white"
              >
                Retry
              </button>
            </div>
          )}
          <div className="mt-4 space-y-3">
            {items.map((item) => (
              <article
                key={item.id}
                data-testid="innings-summary-item"
                data-provider={item.provider}
                data-fallback={item.is_fallback ? "true" : "false"}
                className="rounded-xl border border-white/[0.07] bg-ink-950/40 p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-bold uppercase tracking-[0.14em] text-buzz-300">
                    Innings {item.innings_number} · Cycle {item.cycle_number}
                  </p>
                  <Badge
                    tone={
                      item.is_fallback || item.provider === "fallback"
                        ? "gold"
                        : "lime"
                    }
                  >
                    {groundedProviderLabel(item)}
                  </Badge>
                </div>
                <ul className="mt-3 space-y-2">
                  {item.highlights.map((highlight, index) => (
                    <li
                      key={`${item.id}-${index}`}
                      className="flex gap-2 text-xs leading-relaxed text-slate-300"
                    >
                      <span
                        aria-hidden="true"
                        className="mt-1 size-1.5 shrink-0 rounded-full bg-buzz-400"
                      />
                      <span>{highlight}</span>
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}
