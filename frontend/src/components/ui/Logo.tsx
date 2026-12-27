import { Link } from "react-router-dom";

import { cn } from "../../utils/cn";

export function Logo({ className }: { className?: string }) {
  return (
    <Link
      to="/"
      className={cn("inline-flex shrink-0 items-center", className)}
      aria-label="Krikbuzz Live home"
    >
      <img
        src="/brand/krikbuzz-logo.png"
        alt="Krikbuzz Live"
        className="block h-[38px] w-auto object-contain sm:h-11"
        draggable={false}
      />
    </Link>
  );
}
