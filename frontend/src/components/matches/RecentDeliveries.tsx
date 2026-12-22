import type { DeliveryView, LiveInnings } from "../../types/realtime";
import { cn } from "../../utils/cn";
import {
  deliveriesForInnings,
  deliveryOutcomeLabel,
  formatDeliveryPosition,
  isBoundary,
} from "../../utils/liveMatch";
import { Badge, Card } from "../ui/Card";

export function RecentDeliveries({
  deliveries,
  innings,
}: {
  deliveries: DeliveryView[];
  innings: LiveInnings | null;
}) {
  const inningsId = innings?.inningsId ?? null;
  const recent = deliveriesForInnings(deliveries, inningsId)
    .slice()
    .sort((left, right) => right.seq - left.seq)
    .slice(0, 12);

  return (
    <Card className="p-5">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Sequence strip
          </p>
          <h2 className="mt-1 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
            Recent deliveries
          </h2>
        </div>
        <Badge tone="neutral">{recent.length} latest</Badge>
      </div>
      <p className="mt-2 text-xs text-slate-400">
        Latest sequence numbers first, straight from applied persisted deliveries.
      </p>

      {recent.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-white/10 bg-ink-950/40 px-3 py-5 text-center text-xs text-slate-500">
          {innings === null
            ? "Scorecard pending."
            : "No deliveries yet in this innings."}
        </p>
      ) : (
        <ol
          className="mt-4 max-h-[25rem] space-y-2 overflow-y-auto pr-1"
          aria-label="Recent deliveries"
          tabIndex={0}
        >
          {recent.map((delivery) => (
            <li
              key={delivery.seq}
              data-seq={delivery.seq}
              className={cn(
                "flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5",
                delivery.isWicket
                  ? "border-flare-500/35 bg-flare-500/[0.06]"
                  : isBoundary(delivery)
                    ? "border-buzz-400/30 bg-buzz-400/[0.05]"
                    : "border-white/[0.06] bg-ink-950/40",
              )}
            >
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="font-mono text-[11px] font-bold text-buzz-300">
                  #{delivery.seq}
                </span>
                <span className="font-mono text-[10px] text-slate-500">
                  {formatDeliveryPosition(delivery)}
                </span>
                <span className="truncate text-xs font-medium text-slate-200">
                  {delivery.batterName}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={cn(
                    "rounded-md border px-2 py-0.5 font-display text-sm font-bold tabular-nums",
                    delivery.isWicket
                      ? "border-flare-500/40 bg-flare-500/15 text-flare-400"
                      : isBoundary(delivery)
                        ? "border-buzz-400/40 bg-buzz-400/15 text-buzz-300"
                        : "border-white/10 bg-white/[0.04] text-slate-200",
                  )}
                >
                  {delivery.isWicket ? "W" : delivery.totalRuns}
                </span>
                <span className="hidden w-20 truncate text-right text-[10px] uppercase tracking-wide text-slate-500 sm:block">
                  {deliveryOutcomeLabel(delivery)}
                </span>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
