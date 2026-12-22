import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ApiError, getErrorMessage } from "../../services/api";
import type {
  PredictionBucket,
  PredictionItem,
  PredictionRequest,
  PredictionStateResponse,
} from "../../types/api";
import { cn } from "../../utils/cn";
import {
  bucketLabel,
  findCalculatingPrediction,
  PREDICTION_BUCKETS,
} from "../../utils/engagement";
import { Button } from "../ui/Button";
import { buttonClasses } from "../ui/buttonStyles";
import { Card } from "../ui/Card";
import {
  AlertIcon,
  CheckIcon,
  LockIcon,
  RefreshIcon,
  TargetIcon,
} from "../ui/icons";

function outcomeLabel(item: PredictionItem): string {
  if (item.status === "pending") return "Pending";
  if (item.is_exact) return "Exact · +10";
  if (item.is_correct) return "Adjacent · +3";
  return "Missed · 0";
}

export interface PredictionPanelProps {
  state: PredictionStateResponse | undefined;
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  isAuthenticated: boolean;
  onSubmit: (input: PredictionRequest) => Promise<PredictionItem>;
  onRefresh: () => void;
}

export function PredictionPanel({
  state,
  isLoading,
  isFetching,
  error,
  isAuthenticated,
  onSubmit,
  onRefresh,
}: PredictionPanelProps) {
  const [selectedBucket, setSelectedBucket] = useState<PredictionBucket | null>(
    null,
  );
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [lateRejection, setLateRejection] = useState<string | null>(null);
  const [acceptedNotice, setAcceptedNotice] = useState<string | null>(null);

  const openOver = state?.open_over ?? null;
  const inningsNumber = state?.innings_number ?? null;
  const cycleId = state?.cycle_id ?? null;

  useEffect(() => {
    setSelectedBucket(null);
    setSubmitError(null);
    setAcceptedNotice(null);
  }, [openOver, inningsNumber, cycleId]);

  const pendingEarlier = state ? findCalculatingPrediction(state) : null;
  const openState = state?.open_over_state;
  const canPredict =
    isAuthenticated &&
    openState === "open" &&
    openOver !== null &&
    inningsNumber !== null;
  const submittedPrediction =
    openState === "submitted" ? (state?.my_prediction ?? null) : null;
  const lastSettled = state?.last_settled ?? null;
  const history = state?.history ?? [];

  let panelState = "loading";
  if (!isAuthenticated) panelState = "unauthenticated";
  else if (isLoading) panelState = "loading";
  else if (error && !state) panelState = "error";
  else if (submitting) panelState = "submitting";
  else if (submittedPrediction) {
    panelState = acceptedNotice ? "accepted" : "already-submitted";
  } else if (pendingEarlier && openState === "unavailable") {
    panelState = "calculating";
  } else if (openState === "unavailable") {
    panelState = lastSettled ? "over-completed" : "locked";
  } else if (canPredict) {
    panelState = "open";
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (
      !canPredict ||
      !selectedBucket ||
      openOver === null ||
      inningsNumber === null ||
      submitting
    ) {
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    setLateRejection(null);
    setAcceptedNotice(null);
    try {
      await onSubmit({
        innings: inningsNumber,
        over: openOver,
        bucket: selectedBucket,
      });
      setAcceptedNotice(
        `Prediction accepted for Over ${openOver}. It locks when the first ball is bowled.`,
      );
      setSelectedBucket(null);
    } catch (caught) {
      if (caught instanceof ApiError) {
        if (caught.status === 409) {
          // Late rejection (the over started or a duplicate won a race):
          // immediately reconcile with backend state instead of trusting the
          // local form's idea of the open over. Keep this notice outside the
          // per-over reset so the reason stays visible after the refresh.
          setLateRejection(
            `${caught.message} Refreshing the latest prediction state.`,
          );
          onRefresh();
        } else if (caught.status === 401) {
          setSubmitError("Your session has expired. Sign in again to predict.");
        } else {
          setSubmitError(caught.message);
        }
      } else {
        setSubmitError(getErrorMessage(caught));
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card
      className="p-5 sm:p-6"
      data-testid="prediction-panel"
      data-state={panelState}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Over prediction
          </p>
          <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
            <TargetIcon className="size-5 text-buzz-400" />
            Call the next over
          </h2>
        </div>
        {isAuthenticated && state && (
          <div
            className="rounded-xl border border-buzz-400/25 bg-buzz-400/[0.08] px-3 py-1.5 text-right"
            data-testid="prediction-total-points"
          >
            <p className="font-mono text-lg font-bold leading-none text-buzz-300">
              {state.total_points}
            </p>
            <p className="mt-1 text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">
              Total points
            </p>
          </div>
        )}
      </div>

      {!isAuthenticated ? (
        <div
          className="mt-5 rounded-xl border border-white/[0.08] bg-white/[0.03] p-4"
          data-state="unauthenticated"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <LockIcon className="size-4 text-buzz-400" />
            Sign in to predict the next over
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
            Predict the run bucket before the first ball of the upcoming over is
            bowled. Exact calls earn 10 points, adjacent buckets earn 3.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link
              to="/login"
              className={buttonClasses({ variant: "primary", size: "sm" })}
            >
              Log in to play
            </Link>
            <Link
              to="/signup"
              className={buttonClasses({ variant: "secondary", size: "sm" })}
            >
              Create fan account
            </Link>
          </div>
        </div>
      ) : isLoading ? (
        <div className="mt-5 space-y-3" aria-busy="true">
          <div className="animate-shimmer h-16 rounded-xl" />
          <div className="grid gap-2 sm:grid-cols-3">
            <div className="animate-shimmer h-20 rounded-xl" />
            <div className="animate-shimmer h-20 rounded-xl" />
            <div className="animate-shimmer h-20 rounded-xl" />
          </div>
          <p className="text-xs text-slate-400">
            Loading your prediction state…
          </p>
        </div>
      ) : error && !state ? (
        <div
          className="mt-5 rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
          role="alert"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <AlertIcon className="size-4 text-flare-400" />
            Could not load prediction state
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            {getErrorMessage(error)}
          </p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-3"
            onClick={onRefresh}
          >
            <RefreshIcon className="size-4" />
            Try again
          </Button>
        </div>
      ) : state ? (
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-slate-500">
            <span data-testid="prediction-backend-state">
              Backend state · Cycle {state.cycle_number ?? "—"} · Innings{" "}
              {state.innings_number ?? "—"} · Open over{" "}
              {state.open_over ?? "none"}
            </span>
            <span>{isFetching ? "Syncing…" : "Live from server"}</span>
          </div>

          {error ? (
            <div
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3 py-2 text-xs text-gold-400"
              role="alert"
            >
              <span>
                Prediction state refresh failed: {getErrorMessage(error)}
              </span>
              <button
                type="button"
                onClick={onRefresh}
                className="font-semibold underline decoration-gold-400/50 underline-offset-2 hover:text-white"
              >
                Retry
              </button>
            </div>
          ) : null}

          {lateRejection ? (
            <p
              role="alert"
              data-testid="prediction-late-rejection"
              className="rounded-xl border border-gold-400/35 bg-gold-400/[0.08] px-3 py-2 text-xs leading-relaxed text-gold-300"
            >
              {lateRejection}
            </p>
          ) : null}

          {pendingEarlier && (
            <div
              className="flex items-start gap-2.5 rounded-xl border border-ice-400/25 bg-ice-400/[0.06] p-3 text-xs leading-relaxed text-ice-300"
              data-state="calculating"
              aria-live="polite"
            >
              <RefreshIcon className="mt-0.5 size-4 shrink-0 animate-spin" />
              <span>
                Calculating Over {pendingEarlier.over_number} result: Over{" "}
                {pendingEarlier.over_number} is in progress. Actual runs and
                points are revealed from persisted backend state when it
                completes.
              </span>
            </div>
          )}

          {acceptedNotice && (
            <p
              className="flex items-center gap-2 rounded-xl border border-buzz-400/30 bg-buzz-400/[0.08] px-3 py-2 text-xs font-medium text-buzz-200"
              aria-live="polite"
            >
              <CheckIcon className="size-4 shrink-0 text-buzz-400" />
              {acceptedNotice}
            </p>
          )}

          {canPredict && openOver !== null && inningsNumber !== null ? (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-buzz-400/25 bg-buzz-400/[0.06] px-3 py-2.5"
                data-lock-indicator
              >
                <div className="flex items-center gap-2">
                  <span className="relative flex size-2" aria-hidden="true">
                    <span className="absolute inline-flex size-full animate-ping rounded-full bg-buzz-400 opacity-70" />
                    <span className="relative inline-flex size-2 rounded-full bg-buzz-400" />
                  </span>
                  <span className="text-[11px] font-bold uppercase tracking-[0.16em] text-buzz-300">
                    Open · Over {openOver} · Innings {inningsNumber}
                  </span>
                </div>
                <span className="text-[11px] text-slate-400">
                  Locks on the first ball of Over {openOver}
                </span>
              </div>

              <fieldset disabled={submitting}>
                <legend className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                  How many runs will Over {openOver} concede?
                </legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-3">
                  {PREDICTION_BUCKETS.map((bucket) => {
                    const selected = selectedBucket === bucket.value;
                    return (
                      <label
                        key={bucket.value}
                        className={cn(
                          "relative flex cursor-pointer flex-col rounded-xl border p-3 transition-colors",
                          selected
                            ? "border-buzz-400/70 bg-buzz-400/[0.12]"
                            : "border-white/10 bg-white/[0.03] hover:border-white/25 hover:bg-white/[0.05]",
                          submitting && "cursor-wait opacity-60",
                        )}
                      >
                        <input
                          type="radio"
                          name="prediction-bucket"
                          value={bucket.value}
                          aria-label={`${bucket.value} runs`}
                          checked={selected}
                          onChange={() => setSelectedBucket(bucket.value)}
                          className="sr-only"
                        />
                        <span className="font-display text-xl font-extrabold leading-none tracking-wide text-white">
                          {bucket.label}
                        </span>
                        <span className="mt-1.5 text-[11px] text-slate-400">
                          {bucket.hint}
                        </span>
                        {selected && (
                          <CheckIcon className="absolute right-2.5 top-2.5 size-4 text-buzz-400" />
                        )}
                      </label>
                    );
                  })}
                </div>
              </fieldset>

              {submitError && (
                <p
                  role="alert"
                  className="rounded-xl border border-flare-500/30 bg-flare-500/[0.06] px-3 py-2 text-xs leading-relaxed text-flare-400"
                >
                  {submitError}
                </p>
              )}

              <Button
                type="submit"
                className="w-full sm:w-auto"
                isLoading={submitting}
                disabled={!selectedBucket}
              >
                {submitting ? "Submitting prediction…" : "Lock in prediction"}
              </Button>
            </form>
          ) : submittedPrediction ? (
            <div
              className="rounded-xl border border-buzz-400/30 bg-buzz-400/[0.07] p-4"
              data-state="locked-in"
            >
              <p className="flex items-center gap-2 text-sm font-semibold text-buzz-200">
                <LockIcon className="size-4 text-buzz-400" />
                {acceptedNotice ? "Prediction accepted" : "Already submitted"} ·
                Over {submittedPrediction.over_number}
              </p>
              <p className="mt-2 font-display text-2xl font-extrabold uppercase tracking-wide text-white">
                {bucketLabel(submittedPrediction.bucket)} runs
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                Innings {submittedPrediction.innings_number}. Your call is
                locked in backend state and the result is revealed when Over{" "}
                {submittedPrediction.over_number} completes.
              </p>
            </div>
          ) : (
            <div
              className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-4"
              data-state="locked"
            >
              <p className="flex items-center gap-2 text-sm font-semibold text-white">
                <LockIcon className="size-4 text-buzz-400" />
                {pendingEarlier
                  ? "Scores are being calculated"
                  : "Predictions are locked right now"}
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                {pendingEarlier
                  ? `Over ${pendingEarlier.over_number} has started or completed. Wait for the revealed result before the next over opens.`
                  : state.cycle_id
                    ? "The next over has not opened yet or this innings has ended. The panel refreshes automatically from backend state."
                    : "No live innings is in progress yet. Predictions open with the first upcoming over."}
              </p>
            </div>
          )}

          {submitError && !canPredict && (
            <p
              role="alert"
              className="rounded-xl border border-flare-500/30 bg-flare-500/[0.06] px-3 py-2 text-xs leading-relaxed text-flare-400"
            >
              {submitError}
            </p>
          )}

          {lastSettled && (
            <div
              className="rounded-xl border border-buzz-400/25 bg-buzz-400/[0.05] p-4"
              data-state="revealed"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-buzz-400">
                    Revealed · Over completed
                  </p>
                  <p className="mt-1 text-sm font-semibold text-white">
                    Over {lastSettled.over_number} · Innings{" "}
                    {lastSettled.innings_number}
                  </p>
                </div>
                <span
                  className="rounded-full border border-buzz-400/30 bg-buzz-400/10 px-2.5 py-1 font-mono text-xs font-bold text-buzz-300"
                  data-testid="last-settled-points"
                >
                  +{lastSettled.points ?? 0} pts
                </span>
              </div>
              <div className="mt-3 grid gap-2 text-xs text-slate-300 sm:grid-cols-2">
                <p>
                  Your call:{" "}
                  <strong className="text-white">
                    {bucketLabel(lastSettled.bucket)}
                  </strong>
                </p>
                <p>
                  Actual:{" "}
                  <strong className="text-white">
                    {lastSettled.actual_runs ?? "—"} runs (
                    {lastSettled.actual_bucket ?? "—"})
                  </strong>
                </p>
              </div>
              <p className="mt-2 text-xs font-semibold text-buzz-200">
                {lastSettled.is_exact
                  ? "Exact bucket — 10 points"
                  : lastSettled.is_correct
                    ? "Adjacent bucket — 3 points"
                    : "Outside the adjacent bucket — 0 points"}
              </p>
            </div>
          )}

          <div>
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                This cycle&apos;s history
              </h3>
              <span className="font-mono text-[10px] text-slate-500">
                {history.length} prediction{history.length === 1 ? "" : "s"}
              </span>
            </div>
            {history.length === 0 ? (
              <p className="mt-2 rounded-xl border border-dashed border-white/10 px-3 py-3 text-xs text-slate-400">
                No predictions yet this cycle. Pick a bucket before the next
                over starts to get on the board.
              </p>
            ) : (
              <ul
                aria-label="Prediction history"
                className="mt-2 max-h-60 space-y-2 overflow-y-auto pr-0.5"
              >
                {history.map((item) => {
                  const isCalculating = pendingEarlier?.id === item.id;
                  return (
                    <li
                      key={item.id}
                      data-status={item.status}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.07] bg-white/[0.025] px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="font-semibold text-white">
                          Innings {item.innings_number} · Over{" "}
                          {item.over_number} · called{" "}
                          {bucketLabel(item.bucket)}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {item.status === "scored"
                            ? `Actual ${item.actual_runs ?? "—"} runs (${item.actual_bucket ?? "—"})`
                            : isCalculating
                              ? "Calculating result…"
                              : "Waiting for the over to start"}
                        </p>
                      </div>
                      <span
                        className={cn(
                          "shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em]",
                          item.status === "scored"
                            ? item.is_exact
                              ? "border-buzz-400/35 bg-buzz-400/10 text-buzz-300"
                              : item.is_correct
                                ? "border-ice-400/30 bg-ice-400/10 text-ice-300"
                                : "border-white/10 bg-white/[0.04] text-slate-400"
                            : "border-gold-400/30 bg-gold-400/[0.08] text-gold-400",
                        )}
                      >
                        {item.status === "scored"
                          ? `${outcomeLabel(item)} pts`
                          : outcomeLabel(item)}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <p className="border-t border-white/[0.06] pt-3 text-[10px] leading-relaxed text-slate-500">
            Predictions lock in backend state on the first ball of the upcoming
            over. Exact bucket = 10 pts, adjacent bucket = 3 pts, otherwise 0.
            Actual over runs include all extras.
          </p>
        </div>
      ) : null}
    </Card>
  );
}
