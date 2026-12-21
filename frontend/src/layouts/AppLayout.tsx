import { useEffect } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { useSessionSync } from "../hooks/useSessionSync";
import { Footer } from "../components/layout/Footer";
import { Header } from "../components/layout/Header";

/**
 * Scrolls to in-page anchors (e.g. /#live-matches) and restores the top on
 * normal route changes. Honours reduced-motion preferences.
 */
function useRouteScroll(): void {
  const location = useLocation();

  useEffect(() => {
    if (location.hash) {
      const id = decodeURIComponent(location.hash.slice(1));
      const frame = window.requestAnimationFrame(() => {
        const element = document.getElementById(id);
        if (element) {
          const reduce = window.matchMedia(
            "(prefers-reduced-motion: reduce)",
          ).matches;
          element.scrollIntoView({
            behavior: reduce ? "auto" : "smooth",
            block: "start",
          });
        }
      });
      return () => window.cancelAnimationFrame(frame);
    }
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [location.pathname, location.hash]);
}

export function AppLayout() {
  useSessionSync();
  useRouteScroll();

  return (
    <div className="relative flex min-h-dvh flex-col overflow-x-clip">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-buzz-400 focus:px-4 focus:py-2 focus:font-semibold focus:text-ink-950"
      >
        Skip to content
      </a>
      <Header />
      <main id="main-content" className="flex-1">
        <Outlet />
      </main>
      <Footer />
    </div>
  );
}
