import { Link } from "react-router-dom";

import { cn } from "../../utils/cn";

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      className={cn("size-9 shrink-0", className)}
      aria-hidden="true"
    >
      <rect width="64" height="64" rx="16" fill="#C6F53C" />
      <path
        d="M12 32c6-12 14-18 22-18s14 5 18 13"
        fill="none"
        stroke="#050910"
        strokeWidth="5"
        strokeLinecap="round"
      />
      <path
        d="M15 39c6 9 13 14 21 14 7 0 12-4 16-10"
        fill="none"
        stroke="#050910"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray="2 6"
      />
      <path
        d="M32 20v28"
        stroke="#050910"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function Logo({
  className,
  withWordmark = true,
}: {
  className?: string;
  withWordmark?: boolean;
}) {
  return (
    <Link
      to="/"
      className={cn(
        "group inline-flex items-center gap-2.5 rounded-xl",
        className,
      )}
      aria-label="Krikbuzz Live home"
    >
      <LogoMark className="size-9 transition-transform duration-300 group-hover:-rotate-6" />
      {withWordmark && (
        <span className="flex items-baseline gap-1.5">
          <span className="font-display text-[26px] font-extrabold uppercase leading-none tracking-[0.02em] text-white">
            Krikbuzz
          </span>
          <span className="rounded-md bg-buzz-400 px-1.5 py-0.5 font-display text-sm font-extrabold uppercase leading-none tracking-[0.08em] text-ink-950">
            Live
          </span>
        </span>
      )}
    </Link>
  );
}
