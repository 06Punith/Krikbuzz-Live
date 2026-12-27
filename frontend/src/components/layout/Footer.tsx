import { Link } from "react-router-dom";

import { Logo } from "../ui/Logo";

const FOOTER_LINKS = [
  { to: "/matches", label: "Matches" },
  { to: "/predictions", label: "Predictions" },
  { to: "/leaderboard", label: "Leaderboard" },
  { to: "/profile", label: "Profile" },
];

export function Footer() {
  return (
    <footer className="mt-auto border-t border-white/[0.06] bg-ink-950/70">
      <div className="mx-auto flex max-w-7xl flex-col gap-8 px-4 py-10 sm:px-6 md:flex-row md:items-start md:justify-between lg:px-8">
        <div className="max-w-sm space-y-3">
          <Logo />
          <p className="text-sm leading-relaxed text-slate-400">
            Live cricket scores, ball-by-ball updates, fan predictions and
            match-day conversation — all in one place.
          </p>
        </div>

        <nav
          aria-label="Footer"
          className="grid grid-cols-2 gap-x-10 gap-y-2 text-sm sm:flex sm:flex-wrap sm:gap-x-7"
        >
          {FOOTER_LINKS.map((link) => (
            <Link
              key={link.to}
              to={link.to}
              className="text-slate-400 transition-colors hover:text-buzz-300"
            >
              {link.label}
            </Link>
          ))}
        </nav>
      </div>
      <div className="border-t border-white/[0.05]">
        <div className="mx-auto flex max-w-7xl flex-col gap-1.5 px-4 py-5 text-xs text-slate-500 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <p>© 2026 Krikbuzz Live. All rights reserved.</p>
          <p>Live cricket, as it happens.</p>
        </div>
      </div>
    </footer>
  );
}
