import { Link } from "react-router-dom";

import { LiveMatchesSection } from "../components/matches/LiveMatchesSection";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Badge } from "../components/ui/Card";
import {
  ArrowRightIcon,
  BallIcon,
  BroadcastIcon,
  ChatIcon,
  CheckIcon,
  ShieldIcon,
  SparkIcon,
  TargetIcon,
  TrophyIcon,
} from "../components/ui/icons";
import { usePageTitle } from "../hooks/usePageTitle";
import { useAuthStore } from "../store/authStore";

const PIPELINE = [
  {
    step: "01",
    title: "Deliver",
    body: "The T20 engine scores dots, boundaries, extras and wickets with valid strike rotation.",
    icon: BallIcon,
  },
  {
    step: "02",
    title: "Commit",
    body: "Ball, score projection, outbox event and AI job land in a single PostgreSQL transaction.",
    icon: ShieldIcon,
  },
  {
    step: "03",
    title: "Fan out",
    body: "The outbox publishes through Redis Pub/Sub to every API instance and open socket.",
    icon: BroadcastIcon,
  },
  {
    step: "04",
    title: "Replay",
    body: "Reconnecting fans catch up from persisted deliveries after their last sequence — no gaps.",
    icon: TargetIcon,
  },
];

const FEATURES = [
  {
    number: "01",
    phase: "Phase 2",
    title: "Complete cricket engine",
    icon: BallIcon,
    body: "Legal-ball counts, wides, no-balls, byes, leg-byes and dismissals scored exactly. Overs read 5.1, never 5.10, and run rate uses legal deliveries only.",
  },
  {
    number: "02",
    phase: "Phase 4",
    title: "Over predictions",
    icon: TargetIcon,
    body: "Call the run bucket for the next over: 0-5, 6-10 or 11+. One locked call per fan per over. Exact calls earn 10 points, adjacent buckets earn 3.",
  },
  {
    number: "03",
    phase: "Phase 4",
    title: "Live leaderboard",
    icon: TrophyIcon,
    body: "Rank, points, correct calls and accuracy refresh as each over is settled — scoring happens exactly once per prediction.",
  },
  {
    number: "04",
    phase: "Phase 5",
    title: "Moderated fan chat",
    icon: ChatIcon,
    body: "Realtime match chat with a Redis rolling-window rate limit and AI moderation that runs before any message is saved or broadcast.",
  },
  {
    number: "05",
    phase: "Phase 5",
    title: "Ask the Match",
    icon: SparkIcon,
    body: "Top scorer, current run rate, last over or bowling figures. Answers come from controlled retrieval of recorded match data — never invented stats.",
  },
  {
    number: "06",
    phase: "Phase 5",
    title: "Grounded AI commentary",
    icon: BroadcastIcon,
    body: "A factual call for every delivery and three-highlight innings summaries. If the model fails, deterministic fallback text is stored and clearly labelled.",
  },
];

const RULES = [
  {
    title: "PostgreSQL is the source of truth",
    body: "Scores, history, predictions, chat and AI results survive restarts. Redis only distributes and coordinates.",
  },
  {
    title: "No gaps on reconnect",
    body: "Each socket subscribes first, replays persisted deliveries after its last sequence, then resumes live — duplicates are ignored.",
  },
  {
    title: "Access enforced on the server",
    body: "Roles live in the database and are checked on every request. Admin controls never rely on the browser.",
  },
  {
    title: "Simulated is always labelled",
    body: "The demo match is marked simulated wherever it appears. No fabricated scores, teams or live feeds.",
  },
  {
    title: "AI is optional, the game is not",
    body: "The live feed never waits for a language model, and every provider failure is recorded as a factual fallback.",
  },
];

export function LandingPage() {
  usePageTitle("Live Cricket Match Centre");
  const signedIn = useAuthStore((state) => Boolean(state.token));
  const isAdmin = useAuthStore((state) => state.user?.role === "admin");

  return (
    <>
      {/* ---------------------------------------------------------------- Hero */}
      <section className="relative overflow-hidden border-b border-white/[0.06]">
        <div
          className="stadium-grid pointer-events-none absolute inset-0"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -top-44 left-1/2 h-96 w-[56rem] -translate-x-1/2 rounded-full bg-buzz-400/10 blur-3xl"
          aria-hidden="true"
        />

        <div className="relative mx-auto grid max-w-7xl gap-12 px-4 pb-16 pt-12 sm:px-6 sm:pb-20 sm:pt-16 lg:grid-cols-[1.08fr_0.92fr] lg:items-center lg:gap-10 lg:px-8 lg:pt-20">
          <div className="animate-rise">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="lime">
                <span className="size-1.5 rounded-full bg-buzz-400" />
                India AI Open · Round 2
              </Badge>
              <Badge tone="neutral">Simulated T20 · Match ID demo</Badge>
            </div>

            <h1 className="mt-6 font-display text-[3.4rem] font-extrabold uppercase leading-[0.86] tracking-[-0.01em] text-white sm:text-7xl lg:text-[5.5rem]">
              Every ball.
              <br />
              <span className="text-buzz-400">Called live.</span>
            </h1>

            <p className="mt-6 max-w-xl text-base leading-relaxed text-slate-300 sm:text-lg">
              Krikbuzz Live turns a running T20 into a full match centre:
              authoritative ball-by-ball scoring, replay-safe realtime updates,
              fan predictions, moderated chat and AI calls grounded in persisted
              match data.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <a href="#live-matches" className={buttonClasses({ size: "lg" })}>
                Enter the match centre
                <ArrowRightIcon className="size-4" />
              </a>
              <Link
                to={signedIn ? "/#how-it-works" : "/signup"}
                className={buttonClasses({
                  variant: "secondary",
                  size: "lg",
                })}
              >
                {signedIn ? "See how it's built" : "Create your fan profile"}
              </Link>
            </div>

            <dl className="mt-10 grid max-w-lg grid-cols-3 gap-4 border-t border-white/[0.08] pt-6">
              <div>
                <dt className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">
                  Realtime path
                </dt>
                <dd className="mt-1 font-display text-lg font-bold uppercase leading-tight text-white">
                  Persist, then publish
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">
                  Score truth
                </dt>
                <dd className="mt-1 font-display text-lg font-bold uppercase leading-tight text-white">
                  PostgreSQL
                </dd>
              </div>
              <div>
                <dt className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">
                  AI grounding
                </dt>
                <dd className="mt-1 font-display text-lg font-bold uppercase leading-tight text-white">
                  Retrieved facts
                </dd>
              </div>
            </dl>
          </div>

          {/* Broadcast signal-path panel: explains the real architecture. */}
          <div className="relative animate-rise-late">
            <div
              className="pointer-events-none absolute -inset-8 rounded-[3rem] bg-buzz-400/[0.07] blur-3xl"
              aria-hidden="true"
            />
            <div className="corner-cut relative overflow-hidden rounded-3xl border border-white/10 bg-ink-900/85 p-5 shadow-[0_40px_90px_-40px_rgba(0,0,0,0.95)] backdrop-blur sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Badge tone="lime">
                  <span className="size-1.5 animate-pulse rounded-full bg-buzz-400" />
                  Target signal path
                </Badge>
                <span className="font-mono text-[11px] text-slate-500">
                  match_id = <span className="text-buzz-300">demo</span>
                </span>
              </div>

              <ol className="relative mt-6 space-y-5">
                <span
                  className="absolute bottom-6 left-[22px] top-6 w-px bg-gradient-to-b from-buzz-400/50 via-white/10 to-transparent"
                  aria-hidden="true"
                />
                {PIPELINE.map((item) => {
                  const Icon = item.icon;
                  return (
                    <li key={item.step} className="relative flex gap-4">
                      <span className="relative z-10 flex size-11 shrink-0 items-center justify-center rounded-xl border border-buzz-400/25 bg-ink-950 text-buzz-400 shadow-[0_0_24px_-8px_rgba(198,245,60,0.5)]">
                        <Icon className="size-5" />
                      </span>
                      <div className="min-w-0 pt-0.5">
                        <div className="flex items-baseline gap-2">
                          <span className="font-mono text-[10px] font-semibold text-buzz-400/80">
                            {item.step}
                          </span>
                          <h2 className="font-display text-xl font-bold uppercase tracking-wide text-white">
                            {item.title}
                          </h2>
                        </div>
                        <p className="mt-1 text-sm leading-relaxed text-slate-400">
                          {item.body}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ol>

              <div className="mt-6 flex flex-wrap gap-1.5 border-t border-white/[0.06] pt-5">
                {[
                  "Persist before publish",
                  "Replay by sequence",
                  "AI off the hot path",
                ].map((label) => (
                  <span
                    key={label}
                    className="rounded-lg border border-white/[0.07] bg-white/[0.03] px-2.5 py-1 text-[11px] font-medium text-slate-400"
                  >
                    {label}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <LiveMatchesSection />

      {/* ------------------------------------------------------------ Features */}
      <section
        id="features"
        aria-labelledby="features-title"
        className="scroll-mt-24 border-y border-white/[0.06] bg-ink-900/40"
      >
        <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="max-w-2xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
              Product blueprint · Phase roadmap
            </p>
            <h2
              id="features-title"
              className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl"
            >
              Built for every ball
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
              Accounts, sign-up, login and the admin overview are live today
              against the real API. The match-day features below arrive as their
              backend phases ship and are never previewed with fake data.
            </p>
          </div>

          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <article
                  key={feature.number}
                  className="group relative overflow-hidden rounded-2xl border border-white/[0.07] bg-ink-850/70 p-6 transition-all duration-300 hover:-translate-y-0.5 hover:border-buzz-400/30 hover:bg-ink-850"
                >
                  <div
                    className="pointer-events-none absolute -right-10 -top-10 size-28 rounded-full bg-buzz-400/10 blur-2xl opacity-0 transition-opacity duration-300 group-hover:opacity-100"
                    aria-hidden="true"
                  />
                  <div className="flex items-center justify-between">
                    <span className="flex size-11 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.04] text-buzz-400 transition-colors group-hover:border-buzz-400/30 group-hover:bg-buzz-400/10">
                      <Icon className="size-5" />
                    </span>
                    <div className="text-right">
                      <span className="block font-mono text-xs font-semibold text-slate-600">
                        {feature.number}
                      </span>
                      <span className="mt-1 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">
                        {feature.phase}
                      </span>
                    </div>
                  </div>
                  <h3 className="mt-5 font-display text-2xl font-bold uppercase tracking-wide text-white">
                    {feature.title}
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">
                    {feature.body}
                  </p>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      {/* ---------------------------------------------------------- How it works */}
      <section
        id="how-it-works"
        aria-labelledby="how-title"
        className="mx-auto w-full max-w-7xl scroll-mt-24 px-4 py-16 sm:px-6 sm:py-20 lg:px-8"
      >
        <div className="grid gap-10 lg:grid-cols-[0.9fr_1.1fr] lg:items-start">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
              Engineering the roar
            </p>
            <h2
              id="how-title"
              className="mt-2 font-display text-4xl font-extrabold uppercase leading-[0.92] tracking-tight text-white sm:text-5xl"
            >
              Trustworthy by
              <br />
              <span className="text-buzz-400">construction.</span>
            </h2>
            <p className="mt-4 max-w-md text-sm leading-relaxed text-slate-400 sm:text-base">
              A live cricket score is only useful if it survives dropped
              connections, restarts and model failures. These are the rules the
              system is built on.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              {signedIn ? (
                <a
                  href="#live-matches"
                  className={buttonClasses({ variant: "primary" })}
                >
                  Open match centre
                  <ArrowRightIcon className="size-4" />
                </a>
              ) : (
                <Link to="/signup" className={buttonClasses({ variant: "primary" })}>
                  Create fan account
                  <ArrowRightIcon className="size-4" />
                </Link>
              )}
              {isAdmin && (
                <Link
                  to="/admin"
                  className={buttonClasses({ variant: "secondary" })}
                >
                  Admin console
                </Link>
              )}
            </div>
          </div>

          <div className="divide-y divide-white/[0.06] rounded-2xl border border-white/[0.08] bg-ink-850/60">
            {RULES.map((rule) => (
              <div key={rule.title} className="flex gap-4 p-5 sm:p-6">
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border border-buzz-400/25 bg-buzz-400/10 text-buzz-400">
                  <CheckIcon className="size-4" />
                </span>
                <div>
                  <h3 className="text-[15px] font-semibold text-white">
                    {rule.title}
                  </h3>
                  <p className="mt-1 text-sm leading-relaxed text-slate-400">
                    {rule.body}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------------ CTA */}
      <section className="mx-auto w-full max-w-7xl px-4 pb-20 sm:px-6 lg:px-8">
        <div className="relative overflow-hidden rounded-3xl border border-buzz-400/20 bg-gradient-to-br from-buzz-400/[0.12] via-ink-900 to-ink-900 p-7 sm:p-10 lg:flex lg:items-center lg:justify-between lg:gap-10">
          <div
            className="pointer-events-none absolute -right-20 -top-24 size-72 rounded-full bg-buzz-400/15 blur-3xl"
            aria-hidden="true"
          />
          <div className="relative max-w-xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-300">
              Your seat is waiting
            </p>
            <h2 className="mt-2 font-display text-4xl font-extrabold uppercase leading-[0.92] tracking-tight text-white sm:text-5xl">
              The next over is yours to call.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-300 sm:text-base">
              Create a fan account to make predictions, join the match chat and
              climb the leaderboard — or log in if you already have a seat.
            </p>
          </div>
          <div className="relative mt-7 flex flex-wrap gap-3 lg:mt-0 lg:shrink-0">
            {signedIn ? (
              <a href="#live-matches" className={buttonClasses({ size: "lg" })}>
                Open match centre
                <ArrowRightIcon className="size-4" />
              </a>
            ) : (
              <>
                <Link to="/signup" className={buttonClasses({ size: "lg" })}>
                  Join the stands
                  <ArrowRightIcon className="size-4" />
                </Link>
                <Link
                  to="/login"
                  className={buttonClasses({ variant: "secondary", size: "lg" })}
                >
                  Log in
                </Link>
              </>
            )}
          </div>
        </div>
      </section>
    </>
  );
}
