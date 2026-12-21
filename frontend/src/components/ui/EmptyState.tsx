import type { ReactNode } from "react";

import { cn } from "../../utils/cn";
import { AlertIcon, RefreshIcon } from "./icons";

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-dashed border-white/12 bg-ink-900/50 px-6 py-12 text-center sm:py-16",
        className,
      )}
    >
      {icon && (
        <div className="mb-4 flex size-14 items-center justify-center rounded-2xl border border-buzz-400/20 bg-buzz-400/[0.07] text-buzz-400">
          {icon}
        </div>
      )}
      <h3 className="font-display text-2xl font-bold uppercase tracking-wide text-white">
        {title}
      </h3>
      <p className="mt-2 max-w-md text-sm leading-relaxed text-slate-400">
        {description}
      </p>
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}

export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
  className,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl border border-flare-500/25 bg-flare-500/[0.06] px-6 py-10 text-center",
        className,
      )}
    >
      <div className="mb-3 flex size-12 items-center justify-center rounded-2xl border border-flare-500/30 bg-flare-500/10 text-flare-400">
        <AlertIcon className="size-6" />
      </div>
      <h3 className="font-display text-xl font-bold uppercase tracking-wide text-white">
        {title}
      </h3>
      <p className="mt-1.5 max-w-md text-sm leading-relaxed text-slate-300">
        {message}
      </p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-5 inline-flex h-10 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.05] px-4 text-sm font-semibold text-white transition-colors hover:border-buzz-400/50 hover:bg-white/[0.09]"
        >
          <RefreshIcon className="size-4" />
          Try again
        </button>
      )}
    </div>
  );
}
