import { Link } from "react-router-dom";

import { Button } from "../components/ui/Button";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Badge, Card } from "../components/ui/Card";
import {
  ArrowRightIcon,
  LogoutIcon,
  ShieldIcon,
  TargetIcon,
  TrophyIcon,
  UserIcon,
} from "../components/ui/icons";
import { useLogout } from "../hooks/useLogout";
import { usePageTitle } from "../hooks/usePageTitle";
import { useAuthStore } from "../store/authStore";

export function ProfilePage() {
  usePageTitle("Profile");
  const token = useAuthStore((state) => state.token);
  const user = useAuthStore((state) => state.user);
  const { logout, isPending } = useLogout();
  const signedIn = Boolean(token && user);
  const isAdmin = user?.role === "admin";

  return (
    <section className="mx-auto w-full max-w-5xl px-4 py-10 sm:px-6 sm:py-12 lg:px-8">
      <div className="max-w-2xl">
        <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
          Your account
        </p>
        <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl">
          Profile
        </h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
          Your fan details, quick links and session controls in one place.
        </p>
      </div>

      <div className="mt-8">
        {!signedIn || !user ? (
          <Card className="flex flex-col items-start gap-5 p-6 sm:p-8">
            <span className="flex size-12 items-center justify-center rounded-xl border border-buzz-400/25 bg-buzz-400/[0.08] text-buzz-400">
              <UserIcon className="size-6" />
            </span>
            <div className="max-w-lg">
              <h2 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
                You&apos;re not signed in
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-400">
                Log in or create a fan account to make over predictions, join
                the match chat and track your leaderboard position.
              </p>
            </div>
            <div className="flex flex-wrap gap-2.5">
              <Link to="/login" className={buttonClasses({ size: "md" })}>
                Log in
                <ArrowRightIcon className="size-4" />
              </Link>
              <Link
                to="/signup"
                className={buttonClasses({ variant: "secondary", size: "md" })}
              >
                Create fan account
              </Link>
            </div>
          </Card>
        ) : (
          <div className="space-y-5">
            <Card className="p-6 sm:p-8">
              <div className="flex flex-wrap items-start justify-between gap-5">
                <div className="flex min-w-0 items-center gap-4">
                  <span
                    className="flex size-16 shrink-0 items-center justify-center rounded-2xl bg-buzz-400 font-display text-3xl font-extrabold uppercase text-ink-950"
                    aria-hidden="true"
                  >
                    {user.name.charAt(0).toUpperCase()}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="truncate font-display text-3xl font-bold uppercase tracking-wide text-white">
                        {user.name}
                      </h2>
                      <Badge tone={isAdmin ? "gold" : "lime"}>
                        {isAdmin ? "Administrator" : "Fan"}
                      </Badge>
                    </div>
                    <p className="mt-1 truncate text-sm text-slate-400">
                      {user.email}
                    </p>
                  </div>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  isLoading={isPending}
                  onClick={() => void logout()}
                >
                  <LogoutIcon className="size-4" />
                  {isPending ? "Signing out…" : "Sign out"}
                </Button>
              </div>

              <dl className="mt-7 grid gap-4 border-t border-white/[0.06] pt-5 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Display name
                  </dt>
                  <dd className="mt-1 font-medium text-white">{user.name}</dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Email
                  </dt>
                  <dd className="mt-1 break-all font-medium text-white">
                    {user.email}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Account type
                  </dt>
                  <dd className="mt-1 font-medium text-white">
                    {isAdmin ? "Administrator" : "Fan"}
                  </dd>
                </div>
              </dl>
            </Card>

            <div className="grid gap-4 sm:grid-cols-2">
              <Link
                to="/predictions"
                className="group rounded-xl border border-white/[0.07] bg-ink-850/90 p-5 transition-colors hover:border-buzz-400/35"
              >
                <span className="flex size-10 items-center justify-center rounded-lg border border-buzz-400/25 bg-buzz-400/[0.08] text-buzz-400">
                  <TargetIcon className="size-5" />
                </span>
                <h3 className="mt-4 flex items-center justify-between gap-2 font-display text-xl font-bold uppercase tracking-wide text-white">
                  Predictions
                  <ArrowRightIcon className="size-4 text-slate-500 transition-transform group-hover:translate-x-0.5 group-hover:text-buzz-300" />
                </h3>
                <p className="mt-1 text-sm text-slate-400">
                  Call the run range for the next over.
                </p>
              </Link>

              <Link
                to="/leaderboard"
                className="group rounded-xl border border-white/[0.07] bg-ink-850/90 p-5 transition-colors hover:border-gold-400/35"
              >
                <span className="flex size-10 items-center justify-center rounded-lg border border-gold-400/25 bg-gold-400/[0.08] text-gold-400">
                  <TrophyIcon className="size-5" />
                </span>
                <h3 className="mt-4 flex items-center justify-between gap-2 font-display text-xl font-bold uppercase tracking-wide text-white">
                  Leaderboard
                  <ArrowRightIcon className="size-4 text-slate-500 transition-transform group-hover:translate-x-0.5 group-hover:text-gold-400" />
                </h3>
                <p className="mt-1 text-sm text-slate-400">
                  See where you stand against other fans.
                </p>
              </Link>

              {isAdmin && (
                <Link
                  to="/admin"
                  className="group rounded-xl border border-white/[0.07] bg-ink-850/90 p-5 transition-colors hover:border-flare-500/35 sm:col-span-2"
                >
                  <span className="flex size-10 items-center justify-center rounded-lg border border-flare-500/25 bg-flare-500/[0.08] text-flare-400">
                    <ShieldIcon className="size-5" />
                  </span>
                  <h3 className="mt-4 flex items-center justify-between gap-2 font-display text-xl font-bold uppercase tracking-wide text-white">
                    Operations deck
                    <ArrowRightIcon className="size-4 text-slate-500 transition-transform group-hover:translate-x-0.5 group-hover:text-flare-400" />
                  </h3>
                  <p className="mt-1 text-sm text-slate-400">
                    Account overview and match-day controls.
                  </p>
                </Link>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
