import { useId } from "react";

import type { MatchSummary } from "../../types/api";
import { matchStatusLabel } from "../../utils/matchCard";

export function MatchSelector({
  matches,
  value,
  onChange,
  label = "Match",
}: {
  matches: MatchSummary[];
  value: string;
  onChange: (matchId: string) => void;
  label?: string;
}) {
  const id = useId();
  return (
    <div className="w-full sm:max-w-md">
      <label
        htmlFor={id}
        className="block text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400"
      >
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1.5 h-11 w-full rounded-lg border border-white/10 bg-ink-950/70 px-3 text-sm font-medium text-white transition-colors hover:border-white/20 focus:border-buzz-400"
      >
        {matches.map((match) => {
          const status = matchStatusLabel(match.status);
          return (
            <option
              key={match.id}
              value={match.id}
              className="bg-ink-900 text-white"
            >
              {match.name}
              {status ? ` · ${status}` : ""}
            </option>
          );
        })}
      </select>
    </div>
  );
}
