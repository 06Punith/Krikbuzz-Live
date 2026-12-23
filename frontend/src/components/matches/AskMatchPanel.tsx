import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ApiError, getErrorMessage } from "../../services/api";
import type { AskResponse } from "../../types/api";
import { cn } from "../../utils/cn";
import { Button } from "../ui/Button";
import { buttonClasses } from "../ui/buttonStyles";
import { Badge, Card } from "../ui/Card";
import { AlertIcon, ChatIcon, ShieldIcon, SparkIcon } from "../ui/icons";

export const ASK_MAX_QUESTION_LENGTH = 500;

export interface AskMatchPanelProps {
  isAuthenticated: boolean;
  onAsk: (question: string) => Promise<AskResponse>;
}

type AskPanelState =
  | "unauthenticated"
  | "empty"
  | "loading"
  | "error"
  | "refused"
  | "fallback"
  | "answered";

function errorMessageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      if (error.retryAfterSeconds !== null) {
        const seconds = Math.max(1, Math.ceil(error.retryAfterSeconds));
        return `You are asking questions too quickly. Try again in ${seconds} second${seconds === 1 ? "" : "s"}.`;
      }
      return error.message;
    }
    if (error.status === 401) {
      return "Your session expired. Log in again to ask the match.";
    }
    return error.message;
  }
  return getErrorMessage(error);
}

export function AskMatchPanel({
  isAuthenticated,
  onAsk,
}: AskMatchPanelProps) {
  const inputId = useId();
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<AskResponse | null>(null);

  const panelState: AskPanelState = !isAuthenticated
    ? "unauthenticated"
    : pending
      ? "loading"
      : error
        ? "error"
        : response?.refused
          ? "refused"
          : response?.is_fallback
            ? "fallback"
            : response
              ? "answered"
              : "empty";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isAuthenticated || pending) return;
    const trimmed = question.trim();
    if (!trimmed) {
      setError("Enter a question about this match.");
      setResponse(null);
      return;
    }
    if (trimmed.length > ASK_MAX_QUESTION_LENGTH) {
      setError(
        `Question must be at most ${ASK_MAX_QUESTION_LENGTH} characters.`,
      );
      setResponse(null);
      return;
    }
    setPending(true);
    setError(null);
    setResponse(null);
    try {
      const answer = await onAsk(trimmed);
      setResponse(answer);
    } catch (caught: unknown) {
      setError(errorMessageFor(caught));
    } finally {
      setPending(false);
    }
  }

  const remaining = ASK_MAX_QUESTION_LENGTH - question.length;

  return (
    <Card
      className="p-5"
      data-testid="ask-match-panel"
      data-state={panelState}
      aria-busy={pending || undefined}
    >
      <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
        Grounded AI
      </p>
      <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
        <ChatIcon className="size-5 text-buzz-400" />
        Ask the match
      </h2>
      <p className="mt-2 text-xs leading-relaxed text-slate-400">
        Answers are built only from persisted match facts in PostgreSQL.
        Unsupported questions are refused instead of invented.
      </p>

      {!isAuthenticated ? (
        <div
          className="mt-4 rounded-xl border border-white/[0.07] bg-white/[0.025] px-4 py-5"
          data-testid="ask-unauthenticated"
        >
          <p className="flex items-center gap-2 text-sm font-semibold text-white">
            <ShieldIcon className="size-4 text-buzz-400" />
            Log in to ask the match
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
            Asking is tied to your fan account and rate-limited per user.
          </p>
          <Link
            to="/login"
            className={buttonClasses({
              variant: "secondary",
              size: "sm",
              className: "mt-3",
            })}
          >
            Log in to ask
          </Link>
        </div>
      ) : (
        <>
          <form className="mt-4 space-y-3" onSubmit={handleSubmit}>
            <label
              htmlFor={inputId}
              className="block text-xs font-semibold uppercase tracking-[0.14em] text-slate-400"
            >
              Your question
            </label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                id={inputId}
                type="text"
                value={question}
                onChange={(event) => {
                  setQuestion(event.target.value);
                  if (error) setError(null);
                }}
                maxLength={ASK_MAX_QUESTION_LENGTH}
                placeholder="Who is batting now?"
                disabled={pending}
                autoComplete="off"
                className="h-11 min-w-0 flex-1 rounded-xl border border-white/10 bg-ink-950/70 px-3.5 text-sm text-white placeholder:text-slate-500 focus:border-buzz-400/60 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-buzz-400 disabled:opacity-60"
              />
              <Button type="submit" isLoading={pending} disabled={pending}>
                {pending ? "Asking…" : "Ask"}
              </Button>
            </div>
            <p className="text-[11px] text-slate-500">
              {remaining} of {ASK_MAX_QUESTION_LENGTH} characters left
            </p>
          </form>

          {pending ? (
            <div
              className="mt-4 flex items-center gap-2.5 rounded-xl border border-buzz-400/25 bg-buzz-400/[0.06] px-4 py-3 text-xs text-buzz-200"
              role="status"
            >
              <SparkIcon className="size-4 animate-pulse" />
              Checking persisted match facts…
            </div>
          ) : error ? (
            <div
              role="alert"
              className="mt-4 rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
              data-testid="ask-error"
            >
              <p className="flex items-center gap-2 text-sm font-semibold text-white">
                <AlertIcon className="size-4 text-flare-400" />
                Could not answer that question
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                {error}
              </p>
            </div>
          ) : response ? (
            <div
              className={cn(
                "mt-4 rounded-xl border p-4",
                response.refused
                  ? "border-gold-400/30 bg-gold-400/[0.05]"
                  : response.is_fallback
                    ? "border-gold-400/30 bg-gold-400/[0.05]"
                    : "border-buzz-400/25 bg-buzz-400/[0.05]",
              )}
              data-testid="ask-response"
              data-provider={response.provider}
              data-fallback={response.is_fallback ? "true" : "false"}
              data-refused={response.refused ? "true" : "false"}
              aria-live="polite"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold text-slate-300">
                  {response.question}
                </p>
                {response.refused ? (
                  <Badge tone="gold">Refused · outside match data</Badge>
                ) : response.is_fallback ? (
                  <Badge tone="gold">Deterministic fallback</Badge>
                ) : (
                  <Badge tone="lime">AI · Gemini</Badge>
                )}
              </div>
              <p className="mt-2.5 text-sm leading-relaxed text-white">
                {response.answer}
              </p>
              {response.refused ? (
                <p className="mt-3 border-t border-white/[0.08] pt-2.5 text-[11px] leading-relaxed text-slate-400">
                  This question cannot be answered from persisted match facts, so
                  no AI-generated answer was produced.
                </p>
              ) : response.is_fallback ? (
                <p className="mt-3 border-t border-white/[0.08] pt-2.5 text-[11px] leading-relaxed text-slate-400">
                  The AI provider was unavailable or returned invalid output.
                  This is deterministic fallback text generated from match facts,
                  not AI-generated.
                </p>
              ) : (
                <p className="mt-3 border-t border-white/[0.08] pt-2.5 text-[11px] leading-relaxed text-slate-400">
                  Grounded AI answer · facts retrieved from persisted match data.
                </p>
              )}
            </div>
          ) : (
            <div
              className="mt-4 rounded-xl border border-dashed border-white/12 bg-ink-900/40 px-4 py-4 text-xs leading-relaxed text-slate-400"
              data-testid="ask-empty"
            >
              Try “Who is batting now?”, “How many runs did the top batter
              score?” or “What happened in the last over?”.
            </div>
          )}
        </>
      )}
    </Card>
  );
}
