import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useState } from "react";

import { usePageTitle } from "../hooks/usePageTitle";
import { adminApi } from "../services/admin";
import { getErrorMessage } from "../services/api";
import { useAuthStore } from "../store/authStore";
import { Button } from "../components/ui/Button";
import { Badge, Card, LoadingBlock } from "../components/ui/Card";
import { ErrorState } from "../components/ui/EmptyState";
import {
  AlertIcon,
  BallIcon,
  BoltIcon,
  CheckIcon,
  ShieldIcon,
  SignalIcon,
  UsersIcon,
} from "../components/ui/icons";

const UTC_FORMAT = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

const DELIVERY_COUNTS = [1, 2, 5, 10, 20];

export function AdminPage() {
  usePageTitle("Admin console");
  const admin = useAuthStore((state) => state.user);
  const queryClient = useQueryClient();
  const [matchId, setMatchId] = useState("demo");
  const [count, setCount] = useState(1);
  const { data, isPending, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: ({ signal }) => adminApi.overview(signal),
    staleTime: 10_000,
    retry: false,
  });

  const simulateMutation = useMutation({
    mutationFn: () => adminApi.simulate(matchId.trim(), count),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["matches"] });
      void queryClient.invalidateQueries({ queryKey: ["match"] });
    },
  });

  function handleSimulate() {
    if (!matchId.trim() || simulateMutation.isPending) return;
    simulateMutation.mutate();
  }

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 sm:py-14 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="max-w-2xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Admin console
          </p>
          <h1 className="mt-2 font-display text-5xl font-extrabold uppercase leading-[0.9] tracking-tight text-white sm:text-6xl">
            Operations <span className="text-buzz-400">deck</span>
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-slate-400 sm:text-base">
            Protected match operations. Account totals and simulator actions are
            authorised against your database role on every request.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-400">
          <Badge tone="lime">
            <ShieldIcon className="size-3.5" />
            Verified admin
          </Badge>
          {admin && (
            <span className="rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 font-medium">
              {admin.email}
            </span>
          )}
        </div>
      </div>

      <div className="mt-9">
        {isPending ? (
          <Card>
            <LoadingBlock label="Loading operations overview" />
          </Card>
        ) : isError ? (
          <ErrorState
            title="Could not load the overview"
            message={getErrorMessage(error)}
            onRetry={() => void refetch()}
          />
        ) : (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span
                className="inline-flex items-center gap-2"
                aria-live="polite"
              >
                <span
                  className={`size-1.5 rounded-full ${isFetching ? "animate-pulse bg-buzz-400" : "bg-slate-600"}`}
                  aria-hidden="true"
                />
                {isFetching ? "Refreshing…" : "Live figures from the database"}
              </span>
              <span className="font-mono">
                Server time (UTC){" "}
                <span className="text-slate-300">
                  {UTC_FORMAT.format(new Date(data.server_time_utc))}
                </span>
              </span>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <StatCard
                label="Total accounts"
                value={data.users.total}
                icon={<UsersIcon className="size-5" />}
                accent="lime"
              />
              <StatCard
                label="Fan accounts"
                value={data.users.fans}
                icon={<SignalIcon className="size-5" />}
                accent="ice"
              />
              <StatCard
                label="Administrators"
                value={data.users.admins}
                icon={<ShieldIcon className="size-5" />}
                accent="gold"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
              <Card className="p-6">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                    Simulator controls
                  </h2>
                  <Badge tone="lime">
                    <BoltIcon className="size-3.5" />
                    Admin action
                  </Badge>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">
                  Trigger real simulated deliveries for a match. Each run
                  persists the deliveries and publishes them to the live feed.
                </p>

                <div className="mt-5 grid gap-3 sm:grid-cols-[1fr_auto]">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="simulate-match-id"
                      className="block text-xs font-semibold uppercase tracking-wider text-slate-400"
                    >
                      Match ID
                    </label>
                    <input
                      id="simulate-match-id"
                      value={matchId}
                      onChange={(event) => setMatchId(event.target.value)}
                      className="w-full rounded-lg border border-white/10 bg-ink-950/70 px-3 py-2 text-sm text-white outline-none transition-colors placeholder:text-slate-500 focus:border-buzz-400/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-buzz-400"
                      placeholder="demo"
                      maxLength={64}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label
                      htmlFor="simulate-count"
                      className="block text-xs font-semibold uppercase tracking-wider text-slate-400"
                    >
                      Deliveries
                    </label>
                    <select
                      id="simulate-count"
                      value={count}
                      onChange={(event) => setCount(Number(event.target.value))}
                      className="w-full rounded-lg border border-white/10 bg-ink-950/70 px-3 py-2 text-sm text-white outline-none focus:border-buzz-400/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-buzz-400"
                    >
                      {DELIVERY_COUNTS.map((option) => (
                        <option key={option} value={option}>
                          {option}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <Button
                  className="mt-4"
                  onClick={handleSimulate}
                  isLoading={simulateMutation.isPending}
                  disabled={!matchId.trim()}
                >
                  <BallIcon className="size-4" />
                  Simulate deliveries
                </Button>

                {simulateMutation.isError && (
                  <p
                    role="alert"
                    className="mt-3 flex items-start gap-2 rounded-lg border border-flare-500/30 bg-flare-500/[0.08] px-3 py-2.5 text-xs text-flare-400"
                  >
                    <AlertIcon className="mt-0.5 size-3.5 shrink-0" />
                    {getErrorMessage(simulateMutation.error)}
                  </p>
                )}

                {simulateMutation.isSuccess && (
                  <p
                    role="status"
                    className="mt-3 flex items-start gap-2 rounded-lg border border-buzz-400/25 bg-buzz-400/[0.07] px-3 py-2.5 text-xs text-buzz-200"
                  >
                    <CheckIcon className="mt-0.5 size-3.5 shrink-0" />
                    <span>
                      Simulated {simulateMutation.data.deliveries}{" "}
                      {simulateMutation.data.deliveries === 1
                        ? "delivery"
                        : "deliveries"}{" "}
                      for {simulateMutation.data.match_id}. Latest sequence:{" "}
                      {simulateMutation.data.last_seq}.
                    </span>
                  </p>
                )}
              </Card>

              <Card className="p-6">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                    Platform snapshot
                  </h2>
                  <Badge tone="lime">{data.environment}</Badge>
                </div>
                <dl className="mt-4 divide-y divide-white/[0.06] text-sm">
                  <div className="flex items-center justify-between gap-4 py-3">
                    <dt className="text-slate-400">API health endpoint</dt>
                    <dd className="font-mono text-xs text-buzz-300">
                      {"{"}
                      &quot;status&quot;:&quot;ok&quot;{"}"}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-4 py-3">
                    <dt className="text-slate-400">Session enforcement</dt>
                    <dd className="font-medium text-slate-200">
                      Server role reload per request
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-4 py-3">
                    <dt className="text-slate-400">Score source of truth</dt>
                    <dd className="font-medium text-slate-200">PostgreSQL</dd>
                  </div>
                </dl>
              </Card>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function StatCard({
  label,
  value,
  icon,
  accent,
}: {
  label: string;
  value: number;
  icon: ReactNode;
  accent: "lime" | "ice" | "gold";
}) {
  const accents: Record<typeof accent, string> = {
    lime: "border-buzz-400/25 bg-buzz-400/10 text-buzz-400",
    ice: "border-ice-400/25 bg-ice-400/10 text-ice-300",
    gold: "border-gold-400/25 bg-gold-400/10 text-gold-400",
  };
  return (
    <Card className="relative overflow-hidden p-6">
      <div className="flex items-center justify-between gap-3">
        <span
          className={`flex size-11 items-center justify-center rounded-xl border ${accents[accent]}`}
        >
          {icon}
        </span>
        <span className="font-display text-5xl font-extrabold tabular-nums leading-none text-white">
          {value}
        </span>
      </div>
      <p className="mt-4 text-[11px] font-bold uppercase tracking-[0.2em] text-slate-400">
        {label}
      </p>
    </Card>
  );
}
