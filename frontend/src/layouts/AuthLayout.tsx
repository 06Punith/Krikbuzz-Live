import { Link, Outlet } from "react-router-dom";

import { BallIcon, CheckIcon } from "../components/ui/icons";
import { Logo } from "../components/ui/Logo";

const HIGHLIGHTS = [
  "Ball-by-ball scoring from a real cricket engine",
  "Predictions and a leaderboard that settle every over",
  "AI commentary grounded in persisted match facts",
];

export function AuthLayout() {
  return (
    <div className="relative flex min-h-dvh flex-col overflow-x-clip">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-5 sm:px-6 lg:px-8">
        <Logo />
        <Link
          to="/"
          className="rounded-lg px-3 py-2 text-sm font-medium text-slate-400 transition-colors hover:bg-white/[0.04] hover:text-white"
        >
          ← Back to match centre
        </Link>
      </header>

      <main
        id="main-content"
        className="flex flex-1 items-center justify-center px-4 py-6 sm:px-6 lg:px-8"
      >
        <div className="grid w-full max-w-5xl overflow-hidden rounded-3xl border border-white/[0.08] bg-ink-900/70 shadow-[0_40px_100px_-40px_rgba(0,0,0,0.9)] backdrop-blur lg:grid-cols-[1.02fr_0.98fr]">
          <section className="p-6 sm:p-10">
            <Outlet />
          </section>

          <aside className="relative hidden overflow-hidden border-l border-white/[0.06] bg-ink-950 p-10 lg:flex lg:flex-col lg:justify-between">
            <div
              className="stadium-grid pointer-events-none absolute inset-0 opacity-80"
              aria-hidden="true"
            />
            <div
              className="pointer-events-none absolute -right-24 -top-24 size-72 rounded-full bg-buzz-400/15 blur-3xl"
              aria-hidden="true"
            />

            <div className="relative">
              <span className="inline-flex items-center gap-2 rounded-full border border-buzz-400/25 bg-buzz-400/10 px-3 py-1 text-[10px] font-bold uppercase tracking-[0.2em] text-buzz-300">
                <BallIcon className="size-3.5" />
                Match centre access
              </span>
              <h2 className="mt-6 font-display text-5xl font-extrabold uppercase leading-[0.92] tracking-tight text-white">
                The game,
                <br />
                <span className="text-buzz-400">as it happens.</span>
              </h2>
              <p className="mt-4 max-w-sm text-sm leading-relaxed text-slate-400">
                One account takes you from the toss to the final ball:
                scorecards, fan calls and grounded AI answers.
              </p>
            </div>

            {/* Decorative pitch illustration — no fabricated match data. */}
            <div className="relative my-8 flex items-center justify-center">
              <svg
                viewBox="0 0 360 220"
                className="w-full max-w-sm drop-shadow-[0_20px_40px_rgba(0,0,0,0.5)]"
                role="img"
                aria-label="Illustration of a cricket pitch with a glowing ball trajectory"
              >
                <defs>
                  <linearGradient id="pitch" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#16273f" />
                    <stop offset="100%" stopColor="#0b1524" />
                  </linearGradient>
                  <linearGradient id="trail" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0%" stopColor="#c6f53c" stopOpacity="0" />
                    <stop offset="100%" stopColor="#c6f53c" />
                  </linearGradient>
                </defs>
                <ellipse
                  cx="180"
                  cy="110"
                  rx="168"
                  ry="96"
                  fill="none"
                  stroke="rgba(148,163,184,0.16)"
                  strokeDasharray="4 8"
                />
                <ellipse
                  cx="180"
                  cy="110"
                  rx="108"
                  ry="62"
                  fill="none"
                  stroke="rgba(148,163,184,0.12)"
                />
                <rect
                  x="154"
                  y="42"
                  width="52"
                  height="136"
                  rx="4"
                  fill="url(#pitch)"
                  stroke="rgba(198,245,60,0.28)"
                />
                <line
                  x1="154"
                  y1="58"
                  x2="206"
                  y2="58"
                  stroke="rgba(248,250,252,0.55)"
                  strokeWidth="2"
                />
                <line
                  x1="154"
                  y1="162"
                  x2="206"
                  y2="162"
                  stroke="rgba(248,250,252,0.55)"
                  strokeWidth="2"
                />
                <path
                  d="M168 62c-14 30 22 48 6 96"
                  fill="none"
                  stroke="url(#trail)"
                  strokeWidth="2"
                  strokeDasharray="3 5"
                />
                <circle cx="168" cy="58" r="22" fill="rgba(198,245,60,0.14)" />
                <circle cx="168" cy="58" r="9" fill="#c6f53c" />
                <path
                  d="M164 54c3 2.5 3 5.5 0 8"
                  fill="none"
                  stroke="#050910"
                  strokeWidth="1.4"
                />
              </svg>
            </div>

            <ul className="relative space-y-3">
              {HIGHLIGHTS.map((item) => (
                <li
                  key={item}
                  className="flex items-start gap-2.5 text-sm leading-snug text-slate-300"
                >
                  <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-buzz-400/15 text-buzz-400">
                    <CheckIcon className="size-3.5" />
                  </span>
                  {item}
                </li>
              ))}
            </ul>
          </aside>
        </div>
      </main>

      <footer className="px-4 pb-5 text-center text-xs text-slate-600">
        Simulated T20 match centre · Krikbuzz Live
      </footer>
    </div>
  );
}
