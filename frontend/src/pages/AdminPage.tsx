import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { usePageTitle } from "../hooks/usePageTitle";
import { adminApi } from "../services/admin";
import { getErrorMessage } from "../services/api";
import { useAuthStore } from "../store/authStore";
import { Badge, Card, LoadingBlock } from "../components/ui/Card";
import { ErrorState } from "../components/ui/EmptyState";
import {
  ShieldIcon,
  SignalIcon,
  UsersIcon,
} from "../components/ui/icons";

const UTC_FORMAT = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

export function AdminPage() {
  usePageTitle("Admin console");
  const admin = useAuthStore((state) => state.user);
  const { data, isPending, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: ({ signal }) => adminApi.overview(signal),
    staleTime: 10_000,
    retry: false,
  });

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-12 sm:px-6 sm:py-16 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="max-w-2xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Admin console
          </p>
          <h1 className="mt-2 font-display text-5xl font-extrabold uppercase leading-[0.9] tracking-tight text-white sm:text-6xl">
            Operations <span className="text-buzz-400">deck</span>
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-slate-400 sm:text-base">
            Live account totals read directly from PostgreSQL. Every request to
            this console is authorised against the database role — never the
            browser.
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

      <div className="mt-10">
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

            <div className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
              <Card className="p-6">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                    Platform snapshot
                  </h2>
                  <Badge tone="lime">{data.environment}</Badge>
                </div>
                <dl className="mt-5 divide-y divide-white/[0.06] text-sm">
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

              <Card className="p-6">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                    Simulator controls
                  </h2>
                  <Badge tone="neutral">Next phase</Badge>
                </div>
                <p className="mt-3 text-sm leading-relaxed text-slate-400">
                  Live simulation for match ID{" "}
                  <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-xs text-buzz-300">
                    demo
                  </code>{" "}
                  starts in Phase 2. Controls will appear here once the cricket
                  engine and the admin-only{" "}
                  <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-xs text-buzz-300">
                    POST /api/matches/demo/simulate
                  </code>{" "}
                  endpoint are live.
                </p>
                <p className="mt-3 text-xs leading-relaxed text-slate-500">
                  No emulation buttons are shown before the endpoint exists —
                  every control in this console maps to a real API action.
                </p>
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
