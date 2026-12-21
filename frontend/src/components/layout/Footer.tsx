import { Link } from "react-router-dom";

import { Logo } from "../ui/Logo";

export function Footer() {
  return (
    <footer className="mt-auto border-t border-white/[0.06] bg-ink-950/60">
      <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-10 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-8">
        <div className="max-w-md space-y-3">
          <Logo />
          <p className="text-sm leading-relaxed text-slate-400">
            A live T20 cricket match centre with autonomous simulation,
            replay-safe realtime delivery and AI that stays grounded in
            persisted match data.
          </p>
        </div>

        <nav aria-label="Footer" className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          <Link
            to="/#live-matches"
            className="text-slate-400 transition-colors hover:text-buzz-300"
          >
            Live matches
          </Link>
          <Link
            to="/signup"
            className="text-slate-400 transition-colors hover:text-buzz-300"
          >
            Create account
          </Link>
          <Link
            to="/login"
            className="text-slate-400 transition-colors hover:text-buzz-300"
          >
            Log in
          </Link>
        </nav>
      </div>
      <div className="border-t border-white/[0.04]">
        <div className="mx-auto flex max-w-7xl flex-col gap-1.5 px-4 py-5 text-xs text-slate-500 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <p>© 2026 Krikbuzz Live · Built for India AI Open Round 2</p>
          <p>
            Demo matches are simulated · Match ID{" "}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[11px] text-buzz-300">
              demo
            </code>{" "}
            · No real-money play
          </p>
        </div>
      </div>
    </footer>
  );
}
