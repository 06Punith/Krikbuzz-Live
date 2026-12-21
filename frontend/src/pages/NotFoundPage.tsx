import { Link } from "react-router-dom";

import { buttonClasses } from "../components/ui/buttonStyles";
import { ArrowRightIcon } from "../components/ui/icons";
import { usePageTitle } from "../hooks/usePageTitle";

export function NotFoundPage() {
  usePageTitle("Page not found");
  return (
    <section className="mx-auto flex max-w-3xl flex-col items-center px-4 py-24 text-center sm:px-6">
      <p className="font-display text-8xl font-extrabold leading-none text-buzz-400 sm:text-9xl">
        404
      </p>
      <h1 className="mt-4 font-display text-4xl font-extrabold uppercase tracking-tight text-white sm:text-5xl">
        Out of the ground
      </h1>
      <p className="mt-3 max-w-md text-sm leading-relaxed text-slate-400 sm:text-base">
        That page isn&apos;t part of the match centre. Head back to the live
        scores and rejoin the action.
      </p>
      <Link to="/" className={buttonClasses({ size: "lg", className: "mt-8" })}>
        Back to match centre
        <ArrowRightIcon className="size-4" />
      </Link>
    </section>
  );
}
