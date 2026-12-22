import type { MatchDetail, MatchScorecard } from "../../types/api";
import type { DeliveryView, LiveInnings } from "../../types/realtime";
import { cn } from "../../utils/cn";
import {
  currentOverDeliveries,
  deliveriesForInnings,
  deliveryOutcomeLabel,
  extraTypeLabel,
  formatDeliveryPosition,
  isBoundary,
  latestDeliveryForInnings,
  wicketTypeLabel,
} from "../../utils/liveMatch";
import { Badge, Card } from "../ui/Card";

interface ScoreRow {
  key: string;
  teamName: string;
  shortName: string;
  runs: number | null;
  wickets: number | null;
  overs: string | null;
  runRate: number | null;
  status: string | null;
  isCurrent: boolean;
}

function buildRows(
  detail: MatchDetail,
  scorecard: MatchScorecard | null,
  innings: LiveInnings | null,
): ScoreRow[] {
  const rows: ScoreRow[] = [];
  if (scorecard) {
    for (const item of scorecard.innings) {
      const isCurrent = innings?.inningsId === item.innings_id;
      rows.push({
        key: item.innings_id,
        teamName: item.batting_team,
        shortName: item.batting_team_short_name,
        runs: isCurrent && innings ? innings.totalRuns : item.total_runs,
        wickets: isCurrent && innings ? innings.wickets : item.wickets,
        overs: isCurrent && innings ? innings.overs : item.overs,
        runRate: isCurrent && innings ? innings.runRate : item.run_rate,
        status: isCurrent && innings ? innings.status : item.status,
        isCurrent,
      });
    }
  } else {
    for (const team of detail.teams ?? []) {
      rows.push({
        key: `team-${team.short_name}`,
        teamName: team.name,
        shortName: team.short_name,
        runs: team.runs ?? null,
        wickets: team.wickets ?? null,
        overs: team.overs ?? null,
        runRate: null,
        status: null,
        isCurrent: false,
      });
    }
  }

  if (innings) {
    const hasBattingRow = rows.some(
      (row) => row.teamName === innings.battingTeam,
    );
    if (!hasBattingRow) {
      rows.push({
        key: innings.inningsId,
        teamName: innings.battingTeam,
        shortName: innings.battingTeamShortName,
        runs: innings.totalRuns,
        wickets: innings.wickets,
        overs: innings.overs,
        runRate: innings.runRate,
        status: innings.status,
        isCurrent: true,
      });
    }
    const hasBowlingRow = rows.some(
      (row) => row.teamName === innings.bowlingTeam,
    );
    if (!hasBowlingRow) {
      rows.push({
        key: `bowling-${innings.inningsId}`,
        teamName: innings.bowlingTeam,
        shortName: innings.bowlingTeamShortName,
        runs: null,
        wickets: null,
        overs: null,
        runRate: null,
        status: "yet_to_bat",
        isCurrent: false,
      });
    }
  }
  return rows;
}

function statusLabel(status: string | null): string | null {
  if (status === null) return null;
  if (status === "in_progress") return "Batting";
  if (status === "completed") return "Completed";
  if (status === "yet_to_bat") return "Yet to bat";
  return status.replaceAll("_", " ");
}

function playerLabel(name: string | null, id: string | null): string {
  if (name) return name;
  return id ? "Syncing name…" : "—";
}

function deliveryChipClasses(delivery: DeliveryView): string {
  if (delivery.isWicket) {
    return "border-flare-500/50 bg-flare-500/15 text-flare-400";
  }
  if (isBoundary(delivery)) {
    return "border-buzz-400/50 bg-buzz-400/15 text-buzz-300";
  }
  if (delivery.deliveryType === "dot") {
    return "border-white/10 bg-white/[0.03] text-slate-400";
  }
  return "border-ice-400/30 bg-ice-400/10 text-ice-300";
}

export function LiveScoreboard({
  detail,
  scorecard,
  innings,
  deliveries,
}: {
  detail: MatchDetail;
  scorecard: MatchScorecard | null;
  innings: LiveInnings | null;
  deliveries: DeliveryView[];
}) {
  const rows = buildRows(detail, scorecard, innings);
  const currentOver = currentOverDeliveries(deliveries, innings);
  const latestDelivery = latestDeliveryForInnings(
    deliveries,
    innings?.inningsId ?? null,
  );
  const recentSeqs = innings
    ? deliveriesForInnings(deliveries, innings.inningsId).slice(-8)
    : [];
  const cycleNumber = scorecard?.cycle_number ?? detail.cycle_number;

  return (
    <Card className="scoreboard-grid relative overflow-hidden p-5 sm:p-7">
      <div
        className="pointer-events-none absolute -right-24 -top-28 size-72 rounded-full bg-buzz-400/10 blur-3xl"
        aria-hidden="true"
      />

      <div className="relative flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Live scoreboard
          </p>
          <h2 className="mt-1 font-display text-3xl font-extrabold uppercase leading-none tracking-wide text-white sm:text-4xl">
            {detail.name}
          </h2>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {detail.is_simulated && (
              <Badge tone="gold">Simulated demo</Badge>
            )}
            <Badge tone={detail.status === "live" ? "live" : "neutral"}>
              {detail.status === "live" && (
                <span className="size-1.5 animate-pulse rounded-full bg-flare-500" />
              )}
              {detail.status}
            </Badge>
            <Badge tone="neutral">{detail.format}</Badge>
            {typeof cycleNumber === "number" && (
              <Badge tone="neutral">Cycle {cycleNumber}</Badge>
            )}
            <Badge tone="neutral">Match ID {detail.id}</Badge>
          </div>
        </div>

        {innings && (
          <div className="text-right">
            <p className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">
              {innings.battingTeamShortName} · {statusLabel(innings.status)}
            </p>
            <p
              key={latestDelivery?.seq ?? "snapshot"}
              className="animate-score-pop mt-1 font-display text-5xl font-extrabold leading-none tracking-tight text-white tabular-nums sm:text-6xl"
            >
              {innings.totalRuns}
              <span className="text-buzz-400">/{innings.wickets}</span>
            </p>
            <p className="mt-2 text-sm font-medium text-slate-300 tabular-nums">
              {innings.overs} overs · RR {innings.runRate.toFixed(2)}
            </p>
          </div>
        )}
      </div>

      <div className="relative mt-6 grid gap-3 sm:grid-cols-2">
        {rows.length === 0 ? (
          <p className="rounded-xl border border-dashed border-white/10 bg-ink-950/40 px-4 py-4 text-sm text-slate-400 sm:col-span-2">
            Waiting for the scorecard to arrive from the backend.
          </p>
        ) : (
          rows.map((row) => (
            <div
              key={row.key}
              data-current-batting={row.isCurrent ? "true" : "false"}
              className={cn(
                "flex items-center justify-between gap-3 rounded-xl border px-4 py-3 transition-colors",
                row.isCurrent
                  ? "border-buzz-400/35 bg-buzz-400/[0.06]"
                  : "border-white/[0.06] bg-ink-950/50",
              )}
            >
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-white/[0.06] font-display text-xs font-bold uppercase text-buzz-300">
                  {row.shortName}
                </span>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-slate-100">
                    {row.teamName}
                  </p>
                  {statusLabel(row.status) && (
                    <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                      {statusLabel(row.status)}
                    </p>
                  )}
                </div>
              </div>
              <div className="shrink-0 text-right">
                {row.runs !== null ? (
                  <p className="font-display text-2xl font-bold leading-none text-white tabular-nums">
                    {row.runs}/{row.wickets ?? 0}
                  </p>
                ) : (
                  <p className="text-xs font-medium text-slate-500">—</p>
                )}
                <p className="mt-1 text-[11px] text-slate-400 tabular-nums">
                  {row.overs ? `${row.overs} ov` : "—"}
                  {typeof row.runRate === "number" && (
                    <span className="ml-2">RR {row.runRate.toFixed(2)}</span>
                  )}
                </p>
              </div>
            </div>
          ))
        )}
      </div>

      {innings ? (
        <div className="relative mt-5 grid gap-4 lg:grid-cols-[1.05fr_0.95fr]">
          <div className="rounded-2xl border border-white/[0.07] bg-ink-950/50 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">
                At the crease
              </h3>
              {typeof innings.target === "number" && (
                <span className="rounded-full border border-ice-400/30 bg-ice-400/10 px-2.5 py-0.5 text-[11px] font-semibold text-ice-300 tabular-nums">
                  Target {innings.target}
                </span>
              )}
            </div>
            <dl className="mt-3 grid gap-2.5 sm:grid-cols-3">
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-buzz-400">
                  Striker
                </dt>
                <dd className="mt-1 truncate text-sm font-semibold text-white">
                  {playerLabel(innings.strikerName, innings.strikerId)}
                </dd>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                  Non-striker
                </dt>
                <dd className="mt-1 truncate text-sm font-semibold text-white">
                  {playerLabel(innings.nonStrikerName, innings.nonStrikerId)}
                </dd>
              </div>
              <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
                <dt className="text-[10px] font-bold uppercase tracking-[0.14em] text-ice-300">
                  Bowler
                </dt>
                <dd className="mt-1 truncate text-sm font-semibold text-white">
                  {playerLabel(innings.bowlerName, innings.bowlerId)}
                </dd>
              </div>
            </dl>

            {innings.resultSummary && (
              <p className="mt-3 rounded-xl border border-buzz-400/20 bg-buzz-400/[0.06] px-3 py-2 text-sm font-medium text-buzz-200">
                {innings.resultSummary}
              </p>
            )}

            <div className="mt-4 border-t border-white/[0.06] pt-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">
                  Recent ball sequence
                </h3>
                <span className="font-mono text-[10px] text-slate-500">
                  seq #{latestDelivery?.seq ?? "—"}
                </span>
              </div>
              {recentSeqs.length === 0 ? (
                <p className="mt-2 text-xs text-slate-500">
                  No persisted deliveries in this innings yet.
                </p>
              ) : (
                <ol className="mt-2 flex flex-wrap gap-1.5" aria-label="Recent ball sequence">
                  {recentSeqs.map((delivery) => (
                    <li
                      key={delivery.seq}
                      aria-label={`Sequence ${delivery.seq}, over ${formatDeliveryPosition(delivery)}, ${deliveryOutcomeLabel(delivery)}`}
                      className={cn(
                        "rounded-lg border px-2 py-1 font-mono text-[11px] font-semibold tabular-nums",
                        deliveryChipClasses(delivery),
                      )}
                    >
                      #{delivery.seq}
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </div>

          <div className="space-y-4">
            <div className="rounded-2xl border border-white/[0.07] bg-ink-950/50 p-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">
                  Current over
                </h3>
                {latestDelivery && (
                  <span className="font-mono text-[10px] text-slate-500">
                    over {latestDelivery.overNumber}
                  </span>
                )}
              </div>
              {currentOver.length === 0 ? (
                <p className="mt-2 text-xs text-slate-500">
                  No deliveries in the current over yet.
                </p>
              ) : (
                <ol
                  className="mt-3 flex flex-wrap items-center gap-2"
                  aria-label="Current over deliveries"
                >
                  {currentOver.map((delivery) => (
                    <li
                      key={delivery.seq}
                      title={`Seq #${delivery.seq}: ${deliveryOutcomeLabel(delivery)}`}
                      aria-label={`Seq ${delivery.seq}, over ${formatDeliveryPosition(delivery)}, ${deliveryOutcomeLabel(delivery)}`}
                      className={cn(
                        "flex size-9 items-center justify-center rounded-full border font-display text-base font-bold tabular-nums",
                        deliveryChipClasses(delivery),
                      )}
                    >
                      {delivery.isWicket ? "W" : delivery.totalRuns}
                    </li>
                  ))}
                  <li className="ml-1 font-mono text-[10px] text-slate-500">
                    seq #{latestDelivery?.seq ?? "—"}
                  </li>
                </ol>
              )}
            </div>

            <div className="rounded-2xl border border-white/[0.07] bg-ink-950/50 p-4">
              <h3 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">
                Last delivery
              </h3>
              {latestDelivery ? (
                <div className="mt-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        "rounded-lg border px-2 py-0.5 font-display text-lg font-bold tabular-nums",
                        deliveryChipClasses(latestDelivery),
                      )}
                    >
                      {deliveryOutcomeLabel(latestDelivery)}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      #{latestDelivery.seq} · {formatDeliveryPosition(latestDelivery)}
                    </span>
                  </div>
                  <p className="mt-2 text-sm text-slate-300">
                    <span className="font-semibold text-white">
                      {latestDelivery.bowlerName}
                    </span>{" "}
                    to{" "}
                    <span className="font-semibold text-white">
                      {latestDelivery.batterName}
                    </span>
                    {latestDelivery.extraType && (
                      <span className="ml-2 rounded border border-white/10 bg-white/[0.04] px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-300">
                        {extraTypeLabel(latestDelivery.extraType)}
                      </span>
                    )}
                  </p>
                  {latestDelivery.isWicket && (
                    <p className="mt-1.5 text-xs font-medium text-flare-400">
                      {wicketTypeLabel(latestDelivery.wicketType) ?? "Wicket"}
                      {latestDelivery.dismissedBatterName
                        ? ` · ${latestDelivery.dismissedBatterName} out`
                        : ""}
                    </p>
                  )}
                  <p className="mt-1 text-[11px] text-slate-500">
                    Source: {latestDelivery.source} · persisted delivery #
                    {latestDelivery.seq}
                  </p>
                </div>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  No delivery has been persisted for this innings yet.
                </p>
              )}
            </div>
          </div>
        </div>
      ) : (
        <p className="relative mt-5 rounded-2xl border border-dashed border-white/10 bg-ink-950/40 px-4 py-5 text-sm text-slate-400">
          The scorecard is syncing. The live scoreboard will populate as soon as the
          authoritative innings snapshot arrives.
        </p>
      )}
    </Card>
  );
}
