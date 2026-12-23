import type { CommentaryItem } from "../../types/api";
import { groundedProviderLabel } from "../../utils/ai";
import { cn } from "../../utils/cn";
import { Badge, Card } from "../ui/Card";
import {
  AlertIcon,
  MicrophoneIcon,
  RefreshIcon,
  SparkIcon,
} from "../ui/icons";

export interface CommentaryFeedProps {
  items: CommentaryItem[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

function providerTone(item: CommentaryItem): "lime" | "gold" {
  return item.is_fallback || item.provider === "fallback" ? "gold" : "lime";
}

export function CommentaryFeed({
  items,
  loading,
  error,
  onRetry,
}: CommentaryFeedProps) {
  const ordered = items
    .slice()
    .sort((left, right) => right.seq - left.seq || right.id.localeCompare(left.id));

  return (
    <Card
      className="p-5"
      data-testid="commentary-panel"
      aria-busy={loading || undefined}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Grounded AI
          </p>
          <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
            <MicrophoneIcon className="size-5 text-buzz-400" />
            Ball-by-ball commentary
          </h2>
        </div>
        {items.length > 0 && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-300">
            {items.length} update{items.length === 1 ? "" : "s"}
          </span>
        )}
      </div>
      <p className="mt-2 text-xs leading-relaxed text-slate-400">
        Written from persisted delivery facts after each ball. Output the model
        did not generate is clearly labelled as a deterministic fallback.
      </p>

      {loading && items.length === 0 ? (
        <div className="mt-4 space-y-2" aria-busy="true">
          {[0, 1, 2].map((row) => (
            <div key={row} className="animate-shimmer h-16 rounded-xl" />
          ))}
          <p className="text-xs text-slate-400">Loading commentary…</p>
        </div>
      ) : error && items.length === 0 ? (
        <div
          role="alert"
          className="mt-4 rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <AlertIcon className="size-4 text-flare-400" />
            Could not load commentary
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
        <div className="mt-4 rounded-xl border border-dashed border-white/12 bg-ink-900/40 px-4 py-8 text-center">
          <div className="mx-auto flex size-11 items-center justify-center rounded-xl border border-buzz-400/25 bg-buzz-400/[0.08] text-buzz-400">
            <SparkIcon className="size-5" />
          </div>
          <p className="mt-3 font-display text-xl font-bold uppercase tracking-wide text-white">
            No commentary yet
          </p>
          <p className="mx-auto mt-1 max-w-sm text-xs leading-relaxed text-slate-400">
            Grounded commentary appears here as soon as a persisted delivery has
            been processed by the AI worker.
          </p>
        </div>
      ) : (
        <>
          {error && (
            <div
              role="alert"
              className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3 py-2 text-xs text-gold-400"
            >
              <span>Commentary refresh failed: {error}</span>
              <button
                type="button"
                onClick={onRetry}
                className="font-semibold underline decoration-gold-400/50 underline-offset-2 hover:text-white"
              >
                Retry
              </button>
            </div>
          )}

          <ol
            className="mt-4 max-h-[28rem] space-y-2.5 overflow-y-auto pr-1"
            aria-label="Grounded ball-by-ball commentary"
          >
            {ordered.map((item) => (
              <li
                key={item.id}
                data-testid="commentary-item"
                data-provider={item.provider}
                data-fallback={item.is_fallback ? "true" : "false"}
                className={cn(
                  "rounded-xl border px-3.5 py-3",
                  item.is_fallback
                    ? "border-gold-400/20 bg-gold-400/[0.04]"
                    : "border-white/[0.07] bg-ink-950/40",
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold text-buzz-300">
                    Over {item.over_number}.{item.delivery_in_over} · #{item.seq}
                  </span>
                  <Badge tone={providerTone(item)}>
                    {groundedProviderLabel(item)}
                  </Badge>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-slate-200">
                  {item.text}
                </p>
              </li>
            ))}
          </ol>
        </>
      )}
    </Card>
  );
}
