import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

import { useLogout } from "../../hooks/useLogout";
import { useAuthStore } from "../../store/authStore";
import { cn } from "../../utils/cn";
import { buttonClasses } from "../ui/buttonStyles";
import { CloseIcon, LogoutIcon, MenuIcon, ShieldIcon } from "../ui/icons";
import { Logo } from "../ui/Logo";

const PRIMARY_LINKS = [
  { to: "/", label: "Home", end: true },
  { to: "/matches", label: "Matches", end: false },
  { to: "/predictions", label: "Predictions", end: false },
  { to: "/leaderboard", label: "Leaderboard", end: false },
  { to: "/profile", label: "Profile", end: false },
];

function navLinkClass({ isActive }: { isActive: boolean }): string {
  return cn(
    "rounded-lg px-3 py-2 text-sm font-medium transition-colors",
    isActive
      ? "bg-white/[0.07] text-white"
      : "text-slate-300 hover:bg-white/[0.04] hover:text-white",
  );
}

export function Header() {
  const token = useAuthStore((state) => state.token);
  const user = useAuthStore((state) => state.user);
  const { logout, isPending } = useLogout();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const signedIn = Boolean(token && user);
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  return (
    <header className="sticky top-0 z-50 border-b border-white/[0.06] bg-ink-950/90 backdrop-blur-lg">
      <div className="mx-auto flex h-16 max-w-7xl items-center gap-4 px-4 sm:px-6 lg:px-8">
        <Logo />

        <nav
          aria-label="Primary"
          className="ml-4 hidden items-center gap-0.5 lg:flex"
        >
          {PRIMARY_LINKS.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              end={link.end}
              className={navLinkClass}
            >
              {link.label}
            </NavLink>
          ))}
          {isAdmin && (
            <NavLink to="/admin" className={navLinkClass}>
              <span className="inline-flex items-center gap-1.5">
                <ShieldIcon className="size-3.5 text-buzz-400" />
                Admin
              </span>
            </NavLink>
          )}
        </nav>

        <div className="ml-auto flex items-center gap-1.5 sm:gap-2">
          {signedIn && user ? (
            <>
              <Link
                to="/profile"
                className="hidden items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] py-1 pl-1 pr-3 transition-colors hover:border-white/20 sm:flex lg:hidden xl:flex"
              >
                <span className="flex size-7 items-center justify-center rounded-full bg-buzz-400 font-display text-sm font-bold text-ink-950">
                  {user.name.charAt(0).toUpperCase()}
                </span>
                <span className="max-w-28 truncate text-xs font-semibold text-slate-200">
                  {user.name}
                </span>
                {isAdmin && (
                  <span className="text-[9px] font-bold uppercase tracking-wider text-buzz-300">
                    Admin
                  </span>
                )}
              </Link>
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
            <div className="hidden items-center gap-1.5 sm:flex">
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
            </div>
          )}

          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            className="flex size-10 items-center justify-center rounded-lg border border-white/10 bg-white/[0.04] text-slate-200 transition-colors hover:bg-white/[0.08] lg:hidden"
          >
            {menuOpen ? (
              <CloseIcon className="size-5" />
            ) : (
              <MenuIcon className="size-5" />
            )}
          </button>
        </div>
      </div>

      {menuOpen && (
        <div
          id="mobile-navigation"
          className="border-t border-white/[0.06] bg-ink-950 px-4 pb-5 pt-3 lg:hidden"
        >
          <nav aria-label="Mobile" className="flex flex-col gap-1">
            {PRIMARY_LINKS.map((link) => (
              <NavLink
                key={link.to}
                to={link.to}
                end={link.end}
                className={({ isActive }) =>
                  cn(
                    "rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-white/[0.07] text-white"
                      : "text-slate-300 hover:bg-white/[0.04] hover:text-white",
                  )
                }
              >
                {link.label}
              </NavLink>
            ))}
            {isAdmin && (
              <NavLink
                to="/admin"
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-1.5 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-white/[0.07] text-white"
                      : "text-slate-300 hover:bg-white/[0.04] hover:text-white",
                  )
                }
              >
                <ShieldIcon className="size-4 text-buzz-400" />
                Admin
              </NavLink>
            )}
            {!signedIn && (
              <div className="mt-3 grid grid-cols-2 gap-2 border-t border-white/[0.06] pt-4">
                <Link
                  to="/login"
                  className={buttonClasses({ variant: "secondary", size: "sm" })}
                >
                  Log in
                </Link>
                <Link
                  to="/signup"
                  className={buttonClasses({ variant: "primary", size: "sm" })}
                >
                  Join the stands
                </Link>
              </div>
            )}
          </nav>
        </div>
      )}
    </header>
  );
}
