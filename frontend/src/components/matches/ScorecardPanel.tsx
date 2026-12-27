import type { InningsScorecard, MatchScorecard } from "../../types/api";
import { Card } from "../ui/Card";
import { BallIcon } from "../ui/icons";

function statusText(status: string): string {
  if (status === "in_progress") return "Batting";
  if (status === "completed") return "Completed";
  if (status === "yet_to_bat") return "Yet to bat";
  return status.replaceAll("_", " ");
}

function formatDismissal(
  line: InningsScorecard["batting"][number],
): string {
  if (!line.did_bat) return "—";
  if (line.is_out) {
    const dismissal = line.dismissal?.trim();
    if (dismissal) return dismissal;
    if (line.dismissal_bowler_name) {
      return `out (${line.dismissal_bowler_name})`;
    }
    return "out";
  }
  return "not out";
}

function InningsCard({
  innings,
  matchName,
}: {
  innings: InningsScorecard;
  matchName: string;
}) {
  const batters = innings.batting.filter(
    (line) => line.did_bat || line.is_out,
  );
  const didNotBat = innings.batting.filter(
    (line) => !line.did_bat && !line.is_out,
  );
  const extras = innings.extras;

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-white/[0.06] p-5 sm:p-6">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-buzz-400">
            Innings {innings.innings_number}
          </p>
          <h3 className="mt-1 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white sm:text-3xl">
            {innings.batting_team}
          </h3>
          <p className="mt-1.5 text-xs text-slate-400">
            vs {innings.bowling_team} · {statusText(innings.status)}
            {typeof innings.target === "number" ? ` · Target ${innings.target}` : ""}
          </p>
        </div>
        <div className="text-right">
          <p className="font-display text-4xl font-extrabold tabular-nums leading-none text-white">
            {innings.total_runs}
            <span className="text-buzz-400">/{innings.wickets}</span>
          </p>
          <p className="mt-1.5 text-xs text-slate-400 tabular-nums">
            {innings.overs} overs · RR {innings.run_rate.toFixed(2)}
          </p>
        </div>
      </div>

      {innings.result_summary && (
        <p className="border-b border-white/[0.06] bg-buzz-400/[0.05] px-5 py-3 text-sm font-medium text-buzz-200 sm:px-6">
          {innings.result_summary}
        </p>
      )}

      <div className="p-5 sm:p-6">
        <h4 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">
          Batting
        </h4>
        {batters.length === 0 ? (
          <p className="mt-3 rounded-xl border border-dashed border-white/10 px-4 py-5 text-sm text-slate-400">
            No batters have faced a ball yet.
          </p>
        ) : (
          <>
            <div className="mt-3 overflow-x-auto rounded-xl border border-white/[0.06]">
              <table className="w-full min-w-[600px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Batting card for {innings.batting_team} in {matchName}
                </caption>
                <thead>
                  <tr className="border-b border-white/[0.07] bg-white/[0.02] text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                    <th scope="col" className="px-3 py-2.5">
                      Batter
                    </th>
                    <th scope="col" className="px-3 py-2.5">
                      Dismissal
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      R
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      B
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      4s
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      6s
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      SR
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {batters.map((line) => (
                    <tr
                      key={line.player_id}
                      className="border-b border-white/[0.05] last:border-b-0"
                    >
                      <td className="px-3 py-2.5 font-semibold text-white">
                        {line.name}
                      </td>
                      <td className="px-3 py-2.5 text-xs text-slate-400">
                        {formatDismissal(line)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-bold tabular-nums text-white">
                        {line.runs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.balls_faced}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.fours}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.sixes}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.strike_rate === null
                          ? "—"
                          : line.strike_rate.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
              <p>
                Extras{" "}
                <span className="font-semibold text-slate-200">
                  {extras.total}
                </span>{" "}
                <span className="text-slate-500">
                  (b {extras.byes}, lb {extras.leg_byes}, w {extras.wides}, nb{" "}
                  {extras.no_balls})
                </span>
              </p>
              <p className="font-medium text-slate-300 tabular-nums">
                Total {innings.total_runs}/{innings.wickets} ({innings.overs} ov)
              </p>
            </div>

            {didNotBat.length > 0 && (
              <p className="mt-3 text-xs text-slate-500">
                Did not bat:{" "}
                <span className="text-slate-400">
                  {didNotBat.map((line) => line.name).join(", ")}
                </span>
              </p>
            )}
          </>
        )}

        {innings.fall_of_wickets.length > 0 && (
          <div className="mt-5">
            <h4 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">
              Fall of wickets
            </h4>
            <ul className="mt-2.5 flex flex-wrap gap-2">
              {innings.fall_of_wickets.map((item) => (
                <li
                  key={`${item.wicket_number}-${item.ball_seq}`}
                  className="rounded-lg border border-white/[0.07] bg-ink-950/50 px-2.5 py-1.5 text-xs text-slate-300 tabular-nums"
                >
                  <span className="font-semibold text-white">
                    {item.score}/{item.wicket_number}
                  </span>{" "}
                  {item.batter_name} ({item.over})
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="mt-6">
          <h4 className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">
            Bowling
          </h4>
          {innings.bowling.length === 0 ? (
            <p className="mt-3 rounded-xl border border-dashed border-white/10 px-4 py-5 text-sm text-slate-400">
              Bowling figures will appear once a ball is bowled.
            </p>
          ) : (
            <div className="mt-3 overflow-x-auto rounded-xl border border-white/[0.06]">
              <table className="w-full min-w-[480px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Bowling card for {innings.bowling_team} in {matchName}
                </caption>
                <thead>
                  <tr className="border-b border-white/[0.07] bg-white/[0.02] text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                    <th scope="col" className="px-3 py-2.5">
                      Bowler
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      O
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      M
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      R
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      W
                    </th>
                    <th scope="col" className="px-3 py-2.5 text-right">
                      Econ
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {innings.bowling.map((line) => (
                    <tr
                      key={line.player_id}
                      className="border-b border-white/[0.05] last:border-b-0"
                    >
                      <td className="px-3 py-2.5 font-semibold text-white">
                        {line.name}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.overs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.maidens}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.runs_conceded}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono font-bold tabular-nums text-buzz-300">
                        {line.wickets}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-300">
                        {line.economy === null ? "—" : line.economy.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

export function ScorecardPanel({
  scorecard,
  syncing = false,
  refreshError = null,
}: {
  scorecard: MatchScorecard | null;
  syncing?: boolean;
  refreshError?: string | null;
}) {
  if (!scorecard) {
    return (
      <Card className="flex flex-col items-center px-5 py-10 text-center">
        <span className="flex size-12 items-center justify-center rounded-xl border border-buzz-400/20 bg-buzz-400/[0.07] text-buzz-400">
          <BallIcon className="size-6" />
        </span>
        <h2 className="mt-4 font-display text-2xl font-bold uppercase tracking-wide text-white">
          Scorecard loading
        </h2>
        <p className="mt-1.5 max-w-sm text-sm text-slate-400">
          The full batting and bowling card will appear as soon as the innings
          starts.
        </p>
      </Card>
    );
  }

  const innings = scorecard.innings
    .slice()
    .sort((left, right) => left.innings_number - right.innings_number);

  return (
    <div className="space-y-4">
      {syncing && (
        <p className="text-xs text-slate-400" aria-live="polite">
          Refreshing scorecard…
        </p>
      )}
      {refreshError && (
        <p
          role="alert"
          className="rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3.5 py-2.5 text-xs text-gold-400"
        >
          Scorecard refresh failed: {refreshError}. Showing the latest available
          figures.
        </p>
      )}
      {scorecard.cycle_result_summary && (
        <p className="rounded-xl border border-buzz-400/25 bg-buzz-400/[0.06] px-4 py-3 text-sm font-medium text-buzz-200">
          {scorecard.cycle_result_summary}
        </p>
      )}
      {innings.length === 0 ? (
        <Card className="px-5 py-10 text-center">
          <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
            No innings yet
          </h2>
          <p className="mt-1.5 text-sm text-slate-400">
            The scorecard will fill in once the first ball is bowled.
          </p>
        </Card>
      ) : (
        innings.map((item) => (
          <InningsCard
            key={item.innings_id}
            innings={item}
            matchName={scorecard.match_name}
          />
        ))
      )}
    </div>
  );
}
