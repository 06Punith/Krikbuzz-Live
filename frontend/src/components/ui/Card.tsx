import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "../../utils/cn";

export function Card({
  className,
  children,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-xl border border-white/[0.07] bg-ink-850/90 shadow-[0_1px_0_0_rgba(255,255,255,0.03)_inset,0_18px_45px_-30px_rgba(0,0,0,0.85)]",
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: "neutral" | "lime" | "live" | "gold" | "ice";
  className?: string;
}) {
  const tones: Record<string, string> = {
    neutral: "border-white/10 bg-white/[0.04] text-slate-300",
    lime: "border-buzz-400/25 bg-buzz-400/[0.08] text-buzz-300",
    live: "border-flare-500/35 bg-flare-500/[0.08] text-flare-400",
    gold: "border-gold-400/30 bg-gold-400/[0.08] text-gold-400",
    ice: "border-ice-400/25 bg-ice-400/[0.08] text-ice-300",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.12em]",
        tones[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Spinner({
  className,
  label = "Loading",
}: {
  className?: string;
  label?: string;
}) {
  return (
    <span role="status" aria-live="polite" className="inline-flex items-center gap-2">
      <svg
        className={cn("size-5 animate-spin text-buzz-400", className)}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <circle
          cx="12"
          cy="12"
          r="9"
          stroke="currentColor"
          strokeWidth="3"
          strokeOpacity="0.2"
        />
        <path
          d="M21 12a9 9 0 0 0-9-9"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
        />
      </svg>
      <span className="sr-only">{label}</span>
    </span>
  );
}

export function LoadingBlock({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
      <Spinner label={label} />
      <p className="text-sm text-slate-400">{label}…</p>
    </div>
  );
}
