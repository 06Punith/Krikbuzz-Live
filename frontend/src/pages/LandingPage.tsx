import { Link } from "react-router-dom";

import { LiveMatchesSection } from "../components/matches/LiveMatchesSection";
import { buttonClasses } from "../components/ui/buttonStyles";
import { Card } from "../components/ui/Card";
import {
  ArrowRightIcon,
  BallIcon,
  ChatIcon,
  CheckIcon,
  MicrophoneIcon,
  SparkIcon,
  TargetIcon,
  TrophyIcon,
} from "../components/ui/icons";
import { usePageTitle } from "../hooks/usePageTitle";
import { useAuthStore } from "../store/authStore";

const MATCH_CENTRE_POINTS = [
  {
    title: "Live scoreboard",
    body: "Scores, run rate, current batters and the ball-by-ball feed.",
    icon: BallIcon,
  },
  {
    title: "Over predictions",
    body: "Call the run range for the next over and track your points.",
    icon: TargetIcon,
  },
  {
    title: "Fan chat & Ask the Match",
    body: "Talk cricket with other fans and ask questions about the game.",
    icon: ChatIcon,
  },
];

const FAN_FEATURES = [
  {
    title: "Follow every ball",
    body: "Live scores, recent deliveries and full scorecards that update as the match unfolds.",
    icon: BallIcon,
  },
  {
    title: "Call the next over",
    body: "Lock in your run-range prediction before the over starts, then watch the leaderboard settle.",
    icon: TrophyIcon,
  },
  {
    title: "Join the conversation",
    body: "Moderated fan chat, grounded AI commentary and instant answers about the match.",
    icon: SparkIcon,
  },
];

export function LandingPage() {
  usePageTitle("Live Cricket Match Centre");
  const signedIn = useAuthStore((state) => Boolean(state.token));

  return (
    <>
      {/* ---------------------------------------------------------------- Hero */}
      <section className="relative overflow-hidden border-b border-white/[0.06]">
        <div
          className="stadium-grid pointer-events-none absolute inset-0 opacity-50"
          aria-hidden="true"
        />

        <div className="relative mx-auto grid max-w-7xl grid-cols-1 gap-10 px-4 pb-14 pt-12 sm:px-6 sm:pb-16 sm:pt-16 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:items-center lg:px-8 lg:pt-20">
          <div className="animate-rise">
            <p className="inline-flex items-center gap-2 rounded-full border border-buzz-400/25 bg-buzz-400/[0.07] px-3 py-1 text-[11px] font-bold uppercase tracking-[0.18em] text-buzz-300">
              <span
                className="size-1.5 rounded-full bg-buzz-400"
                aria-hidden="true"
              />
              Live cricket match centre
            </p>

            <h1 className="mt-5 font-display text-[3.4rem] font-extrabold uppercase leading-[0.86] tracking-[-0.01em] text-white sm:text-7xl lg:text-[5.25rem]">
              Every ball.
              <br />
              <span className="text-buzz-400">Called live.</span>
            </h1>

            <p className="mt-5 max-w-xl text-base leading-relaxed text-slate-300 sm:text-lg">
              Live scores, ball-by-ball updates, over predictions and match-day
              conversation — all in one place.
            </p>

            <div className="mt-7 flex flex-wrap items-center gap-3">
              <a href="#live-matches" className={buttonClasses({ size: "lg" })}>
                View live matches
                <ArrowRightIcon className="size-4" />
              </a>
              {signedIn ? (
                <Link
                  to="/predictions"
                  className={buttonClasses({
                    variant: "secondary",
                    size: "lg",
                  })}
                >
                  Make a prediction
                </Link>
              ) : (
                <Link
                  to="/signup"
                  className={buttonClasses({
                    variant: "secondary",
                    size: "lg",
                  })}
                >
                  Join the stands
                </Link>
              )}
            </div>

            <ul className="mt-8 flex flex-wrap gap-x-6 gap-y-2 border-t border-white/[0.08] pt-5 text-sm text-slate-400">
              {["Live scores", "Ball-by-ball updates", "Fan predictions"].map(
                (item) => (
                  <li key={item} className="flex items-center gap-2">
                    <CheckIcon className="size-3.5 text-buzz-400" />
                    {item}
                  </li>
                ),
              )}
            </ul>
          </div>

          <div className="animate-rise-late">
            <Card className="p-5 sm:p-6">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-[0.2em] text-buzz-400">
                    Match centre
                  </p>
                  <h2 className="mt-1 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
                    Inside every match
                  </h2>
                </div>
                <MicrophoneIcon className="size-5 shrink-0 text-buzz-400" />
              </div>

              <ul className="mt-5 space-y-3">
                {MATCH_CENTRE_POINTS.map((point) => {
                  const Icon = point.icon;
                  return (
                    <li
                      key={point.title}
                      className="flex gap-3 rounded-xl border border-white/[0.06] bg-ink-950/45 p-3.5"
                    >
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-buzz-400/20 bg-buzz-400/[0.07] text-buzz-400">
                        <Icon className="size-4.5" />
                      </span>
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-white">
                          {point.title}
                        </p>
                        <p className="mt-0.5 text-xs leading-relaxed text-slate-400">
                          {point.body}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ul>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] pt-4">
                <p className="text-xs text-slate-400">
                  Follow every match as it happens.
                </p>
                <Link
                  to="/matches"
                  className="inline-flex items-center gap-1.5 text-sm font-semibold text-buzz-300 transition-colors hover:text-buzz-200"
                >
                  Browse matches
                  <ArrowRightIcon className="size-4" />
                </Link>
              </div>
            </Card>
          </div>
        </div>
      </section>

      <LiveMatchesSection />

      {/* ------------------------------------------------------------ Fan guide */}
      <section
        id="fan-features"
        aria-labelledby="fan-features-title"
        className="border-y border-white/[0.06] bg-ink-900/40"
      >
        <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="max-w-2xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
              For the fans
            </p>
            <h2
              id="fan-features-title"
              className="mt-2 font-display text-4xl font-extrabold uppercase leading-none tracking-tight text-white sm:text-5xl"
            >
              More than a score
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
              Follow the action, back your cricket brain and talk the game with
              other fans.
            </p>
          </div>

          <div className="mt-9 grid gap-4 md:grid-cols-3">
            {FAN_FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <article
                  key={feature.title}
                  className="rounded-xl border border-white/[0.07] bg-ink-850/80 p-6 transition-colors hover:border-buzz-400/30"
                >
                  <span className="flex size-10 items-center justify-center rounded-lg border border-buzz-400/20 bg-buzz-400/[0.07] text-buzz-400">
                    <Icon className="size-5" />
                  </span>
                  <h3 className="mt-4 font-display text-2xl font-bold uppercase tracking-wide text-white">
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

      {/* ------------------------------------------------------------------ CTA */}
      <section className="mx-auto w-full max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
        <div className="flex flex-col gap-6 rounded-2xl border border-buzz-400/20 bg-ink-850/90 p-7 sm:p-9 lg:flex-row lg:items-center lg:justify-between lg:gap-10">
          <div className="max-w-xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-300">
              Your seat is waiting
            </p>
            <h2 className="mt-2 font-display text-4xl font-extrabold uppercase leading-[0.92] tracking-tight text-white sm:text-5xl">
              The next over is yours to call.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-300 sm:text-base">
              Join the stands to make predictions, chat with fans and climb the
              leaderboard.
            </p>
          </div>
          <div className="flex flex-wrap gap-3 lg:shrink-0">
            {signedIn ? (
              <Link to="/matches" className={buttonClasses({ size: "lg" })}>
                Open matches
                <ArrowRightIcon className="size-4" />
              </Link>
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
