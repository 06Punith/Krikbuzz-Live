import type { DeliveryView, LiveInnings } from "../../types/realtime";
import { cn } from "../../utils/cn";
import {
  deliveriesForInnings,
  deliveryOutcomeLabel,
  deliveryTypeLabel,
  extraTypeLabel,
  formatDeliveryPosition,
  isBoundary,
  wicketTypeLabel,
} from "../../utils/liveMatch";
import { Badge, Card } from "../ui/Card";

const SOURCE_LABEL: Record<DeliveryView["source"], string> = {
  initial: "Initial window",
  live: "Live",
  replay: "Replay",
};

function rowTone(delivery: DeliveryView): string {
  if (delivery.isWicket) {
    return "border-flare-500/35 bg-flare-500/[0.06]";
  }
  if (isBoundary(delivery)) {
    return "border-buzz-400/30 bg-buzz-400/[0.05]";
  }
  return "border-white/[0.06] bg-ink-950/40";
}

export function BallByBallFeed({
  deliveries,
  innings,
  scorecardSyncing = false,
}: {
  deliveries: DeliveryView[];
  innings: LiveInnings | null;
  scorecardSyncing?: boolean;
}) {
  const inningsId = innings?.inningsId ?? null;
  const ordered = deliveriesForInnings(deliveries, inningsId)
    .slice()
    .sort((left, right) => right.seq - left.seq);

  return (
    <Card className="p-5 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Ball-by-ball
          </p>
          <h2 className="mt-1 font-display text-3xl font-extrabold uppercase leading-none tracking-wide text-white">
            Delivery feed
          </h2>
          <p className="mt-2 text-xs text-slate-400">
            Newest persisted delivery first. Each row comes from a stored ball row
            or its replayed WebSocket event.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {scorecardSyncing && <Badge tone="ice">Syncing scorecard</Badge>}
          <Badge tone="neutral">
            {ordered.length} {ordered.length === 1 ? "delivery" : "deliveries"}
          </Badge>
        </div>
      </div>

      {ordered.length === 0 ? (
        <div className="mt-5 rounded-2xl border border-dashed border-white/10 bg-ink-950/40 px-4 py-8 text-center">
          <p className="text-sm font-medium text-slate-300">
            {innings === null
              ? "Waiting for the authoritative scorecard…"
              : "No deliveries in this innings yet."}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            New persisted deliveries will appear here as soon as they are applied.
          </p>
        </div>
      ) : (
        <ol
          className="mt-5 space-y-2.5"
          aria-label="Ball-by-ball delivery feed, newest first"
        >
          {ordered.map((delivery, index) => (
            <li
              key={delivery.seq}
              data-seq={delivery.seq}
              data-delivery-type={delivery.deliveryType}
              data-wicket={delivery.isWicket ? "true" : "false"}
              data-source={delivery.source}
              aria-label={`Delivery ${delivery.seq}, over ${formatDeliveryPosition(delivery)}, ${delivery.batterName} facing ${delivery.bowlerName}, ${deliveryOutcomeLabel(delivery)}, ${deliveryTypeLabel(delivery.deliveryType)}`}
              className={cn(
                "rounded-2xl border p-3.5 sm:p-4",
                rowTone(delivery),
                index === 0 && delivery.source !== "initial" && "animate-score-pop",
              )}
            >
              <div className="flex items-start gap-3">
                <div className="flex w-14 shrink-0 flex-col items-center rounded-xl border border-white/[0.07] bg-ink-950/60 px-1.5 py-2 text-center">
                  <span className="font-mono text-xs font-bold text-buzz-300">
                    #{delivery.seq}
                  </span>
                  <span className="mt-1 font-mono text-[10px] text-slate-500">
                    {formatDeliveryPosition(delivery)}
                  </span>
                </div>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="text-sm font-semibold text-white">
                      {delivery.batterName}
                    </span>
                    <span className="text-xs text-slate-500">vs</span>
                    <span className="text-sm font-medium text-slate-300">
                      {delivery.bowlerName}
                    </span>
                    {isBoundary(delivery) && (
                      <span className="rounded-full border border-buzz-400/35 bg-buzz-400/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em] text-buzz-300">
                        {delivery.deliveryType === "six" ? "Six" : "Four"}
                      </span>
                    )}
                    {delivery.isWicket && (
                      <span className="rounded-full border border-flare-500/40 bg-flare-500/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em] text-flare-400">
                        Wicket
                      </span>
                    )}
                  </div>

                  <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                    Over {delivery.overNumber} · Ball {delivery.deliveryInOver} ·{" "}
                    {deliveryTypeLabel(delivery.deliveryType)} · Batter runs{" "}
                    {delivery.batterRuns} · Extras {delivery.extraRuns}
                    {delivery.extraType
                      ? ` (${extraTypeLabel(delivery.extraType)})`
                      : ""}
                  </p>

                  {delivery.isWicket && (
                    <p className="mt-1.5 text-xs font-medium text-flare-400">
                      {wicketTypeLabel(delivery.wicketType) ?? "Wicket"}
                      {delivery.dismissedBatterName
                        ? ` · ${delivery.dismissedBatterName} dismissed`
                        : ""}
                    </p>
                  )}
                  {!delivery.isLegal && (
                    <p className="mt-1 text-[11px] text-gold-400">Not a legal ball</p>
                  )}
                </div>

                <div className="shrink-0 text-right">
                  <p className="font-display text-3xl font-bold leading-none text-white tabular-nums">
                    {delivery.totalRuns}
                    <span className="ml-1 font-sans text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                      runs
                    </span>
                  </p>
                  <p className="mt-1 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-400">
                    {deliveryOutcomeLabel(delivery)}
                  </p>
                  <span
                    className={cn(
                      "mt-2 inline-block rounded-md border px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.1em]",
                      delivery.source === "live"
                        ? "border-buzz-400/30 bg-buzz-400/10 text-buzz-300"
                        : delivery.source === "replay"
                          ? "border-gold-400/30 bg-gold-400/10 text-gold-400"
                          : "border-white/10 bg-white/[0.04] text-slate-400",
                    )}
                  >
                    {SOURCE_LABEL[delivery.source]}
                  </span>
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
