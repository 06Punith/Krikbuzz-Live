import { Link } from "react-router-dom";

import { useLogout } from "../../hooks/useLogout";
import { useAuthStore } from "../../store/authStore";
import { buttonClasses } from "../ui/buttonStyles";
import { LogoutIcon } from "../ui/icons";
import { Logo } from "../ui/Logo";

export function Header() {
  const token = useAuthStore((state) => state.token);
  const user = useAuthStore((state) => state.user);
  const { logout, isPending } = useLogout();
  const signedIn = Boolean(token && user);

  return (
    <header className="sticky top-0 z-50 border-b border-white/[0.06] bg-ink-950/85 backdrop-blur-xl">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
        <Logo />

        <nav aria-label="Primary" className="hidden items-center gap-1 md:flex">
          <Link
            to="/#live-matches"
            className="rounded-lg px-3 py-2 text-sm font-medium text-slate-300 transition-colors hover:bg-white/[0.04] hover:text-white"
          >
            Live matches
          </Link>
          {user?.role === "admin" && (
            <Link
              to="/admin"
              className="rounded-lg px-3 py-2 text-sm font-medium text-slate-300 transition-colors hover:bg-white/[0.04] hover:text-white"
            >
              Admin console
            </Link>
          )}
          <Link
            to="/#how-it-works"
            className="rounded-lg px-3 py-2 text-sm font-medium text-slate-300 transition-colors hover:bg-white/[0.04] hover:text-white"
          >
            How it works
          </Link>
        </nav>

        <div className="flex items-center gap-1.5 sm:gap-2">
          {signedIn && user ? (
            <>
              <div className="hidden items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] py-1 pl-1 pr-3 sm:flex">
                <span className="flex size-7 items-center justify-center rounded-full bg-buzz-400 font-display text-sm font-bold text-ink-950">
                  {user.name.charAt(0).toUpperCase()}
                </span>
                <span className="max-w-28 truncate text-xs font-semibold text-slate-200">
                  {user.name}
                </span>
                {user.role === "admin" && (
                  <span className="text-[9px] font-bold uppercase tracking-wider text-buzz-300">
                    Admin
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => void logout()}
                disabled={isPending}
                aria-label="Sign out"
                className={buttonClasses({
                  variant: "secondary",
                  size: "sm",
                  className: "px-3",
                })}
              >
                <LogoutIcon className="size-4" />
                <span className="hidden md:inline">
                  {isPending ? "Signing out…" : "Sign out"}
                </span>
              </button>
            </>
          ) : (
            <>
              <Link
                to="/login"
                className={buttonClasses({ variant: "ghost", size: "sm" })}
              >
                Log in
              </Link>
              <Link
                to="/signup"
                className={buttonClasses({ variant: "primary", size: "sm" })}
              >
                Join the stands
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
