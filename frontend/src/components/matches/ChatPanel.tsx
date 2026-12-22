import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { Link } from "react-router-dom";

import { ApiError, getErrorMessage } from "../../services/api";
import type { ChatMessageItem } from "../../types/api";
import type { ConnectionStatus } from "../../types/realtime";
import { cn } from "../../utils/cn";
import { Button } from "../ui/Button";
import { buttonClasses } from "../ui/buttonStyles";
import { Card } from "../ui/Card";
import {
  AlertIcon,
  ChatIcon,
  RefreshIcon,
  ShieldIcon,
} from "../ui/icons";

export const CHAT_MAX_LENGTH = 280;

function connectionView(status: ConnectionStatus): {
  label: string;
  tone: string;
  dot: string;
  detail: string;
} {
  switch (status) {
    case "live":
      return {
        label: "Live",
        tone: "border-buzz-400/35 bg-buzz-400/[0.08] text-buzz-300",
        dot: "bg-buzz-400 animate-pulse",
        detail: "New messages arrive instantly.",
      };
    case "connecting":
      return {
        label: "Connecting",
        tone: "border-ice-400/30 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
        detail: "Opening the live chat stream.",
      };
    case "syncing":
      return {
        label: "Syncing",
        tone: "border-ice-400/30 bg-ice-400/[0.08] text-ice-300",
        dot: "bg-ice-400 animate-pulse",
        detail: "Catching up on live updates.",
      };
    case "reconnecting":
      return {
        label: "Reconnecting",
        tone: "border-gold-400/35 bg-gold-400/[0.08] text-gold-400",
        dot: "bg-gold-400 animate-pulse",
        detail: "Missed chat history will sync on reconnect.",
      };
    case "unavailable":
      return {
        label: "Offline",
        tone: "border-flare-500/35 bg-flare-500/[0.08] text-flare-400",
        dot: "bg-flare-500",
        detail: "Live updates are offline; history stays available.",
      };
    case "idle":
      return {
        label: "Not connected",
        tone: "border-white/10 bg-white/[0.04] text-slate-400",
        dot: "bg-slate-600",
        detail: "The live feed is not connected.",
      };
  }
}

function formatMessageTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function formatMessageTitle(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

export interface ChatPanelProps {
  messages: ChatMessageItem[];
  hasMore: boolean;
  initialLoading: boolean;
  olderLoading: boolean;
  error: string | null;
  onRetry: () => void;
  onLoadOlder: () => void;
  onSend: (text: string) => Promise<ChatMessageItem>;
  connectionStatus: ConnectionStatus;
  isAuthenticated: boolean;
}

export function ChatPanel({
  messages,
  hasMore,
  initialLoading,
  olderLoading,
  error,
  onRetry,
  onLoadOlder,
  onSend,
  connectionStatus,
  isAuthenticated,
}: ChatPanelProps) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [rateLimitRemaining, setRateLimitRemaining] = useState(0);
  const inputId = useId();
  const counterId = `${inputId}-count`;
  const errorId = `${inputId}-error`;
  const listRef = useRef<HTMLDivElement | null>(null);

  const lastMessageId =
    messages.length > 0 ? (messages[messages.length - 1]?.id ?? null) : null;

  useEffect(() => {
    const node = listRef.current;
    if (!node || lastMessageId === null) return;
    node.scrollTop = node.scrollHeight;
  }, [lastMessageId]);

  useEffect(() => {
    if (rateLimitRemaining <= 0) return;
    const timer = window.setTimeout(() => {
      setRateLimitRemaining((current) => Math.max(0, current - 1));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [rateLimitRemaining]);

  const connection = connectionView(connectionStatus);
  const trimmedDraft = draft.trim();
  const displayError =
    rateLimitRemaining > 0
      ? `Rate limit reached. Try again in ${rateLimitRemaining} second${rateLimitRemaining === 1 ? "" : "s"}.`
      : sendError;
  const canSend =
    isAuthenticated &&
    !sending &&
    rateLimitRemaining === 0 &&
    trimmedDraft.length > 0 &&
    draft.length <= CHAT_MAX_LENGTH;

  async function handleSend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSend) return;
    setSending(true);
    setSendError(null);
    try {
      await onSend(trimmedDraft);
      setDraft("");
    } catch (caught) {
      if (caught instanceof ApiError) {
        if (caught.status === 429) {
          const seconds =
            caught.retryAfterSeconds !== null && caught.retryAfterSeconds > 0
              ? Math.ceil(caught.retryAfterSeconds)
              : 10;
          setRateLimitRemaining(seconds);
        } else if (caught.status === 401) {
          setSendError("Your session has expired. Sign in again to chat.");
        } else if (caught.status === 422) {
          // Moderation rejection or validation message from the backend.
          setSendError(caught.message);
        } else {
          setSendError(caught.message);
        }
      } else {
        setSendError(getErrorMessage(caught));
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <Card className="p-5 sm:p-6" data-testid="chat-panel">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
            Fan chat
          </p>
          <h2 className="mt-1 flex items-center gap-2 font-display text-2xl font-extrabold uppercase leading-none tracking-wide text-white">
            <ChatIcon className="size-5 text-buzz-400" />
            In the stands
          </h2>
        </div>
        <div
          className="flex flex-col items-end gap-1"
          data-chat-connection={connectionStatus}
        >
          <span
            className={cn(
              "inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em]",
              connection.tone,
            )}
          >
            <span
              className={cn("size-1.5 rounded-full", connection.dot)}
              aria-hidden="true"
            />
            {connection.label}
          </span>
          <span
            className="text-[10px] text-slate-500"
            aria-live="polite"
          >
            {connection.detail}
          </span>
        </div>
      </div>

      <div className="mt-4">
        <div
          ref={listRef}
          className="max-h-[340px] min-h-[8rem] overflow-y-auto rounded-xl border border-white/[0.07] bg-ink-950/45 p-2.5"
          aria-busy={initialLoading || undefined}
        >
          {initialLoading && messages.length === 0 ? (
            <div className="space-y-2.5 p-1">
              <div className="animate-shimmer h-12 rounded-xl" />
              <div className="animate-shimmer h-10 w-4/5 rounded-xl" />
              <div className="animate-shimmer h-12 w-11/12 rounded-xl" />
              <p className="text-xs text-slate-400">Loading chat history…</p>
            </div>
          ) : error && messages.length === 0 ? (
            <div
              role="alert"
              className="rounded-xl border border-flare-500/30 bg-flare-500/[0.06] p-4"
            >
              <p className="flex items-center gap-2 text-sm font-semibold text-white">
                <AlertIcon className="size-4 text-flare-400" />
                Could not load chat history
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                {error}
              </p>
              <button
                type="button"
                onClick={onRetry}
                className="mt-3 inline-flex h-9 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.05] px-3.5 text-sm font-semibold text-white transition-colors hover:border-buzz-400/50"
              >
                <RefreshIcon className="size-4" />
                Try again
              </button>
            </div>
          ) : messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center px-4 py-8 text-center">
              <ChatIcon className="size-6 text-slate-600" />
              <p className="mt-2 text-sm font-semibold text-slate-300">
                No messages yet
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Start the conversation before the next ball.
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {hasMore && (
                <div className="flex justify-center pb-1">
                  <button
                    type="button"
                    onClick={onLoadOlder}
                    disabled={olderLoading}
                    className={buttonClasses({
                      variant: "ghost",
                      size: "sm",
                      className: "h-8 text-xs",
                    })}
                  >
                    <RefreshIcon
                      className={cn(
                        "size-3.5",
                        olderLoading && "animate-spin",
                      )}
                    />
                    {olderLoading
                      ? "Loading older messages…"
                      : "Load older messages"}
                  </button>
                </div>
              )}
              <ol
                aria-label="Fan chat messages"
                aria-live="polite"
                aria-relevant="additions"
                className="space-y-2"
              >
                {messages.map((message) => (
                  <li
                    key={message.id}
                    data-message-id={message.id}
                    className="rounded-xl border border-white/[0.06] bg-white/[0.03] px-3 py-2"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                      <span className="text-xs font-bold text-buzz-300">
                        {message.user.name}
                      </span>
                      <time
                        dateTime={message.created_at}
                        title={formatMessageTitle(message.created_at)}
                        className="font-mono text-[10px] text-slate-500"
                      >
                        {formatMessageTime(message.created_at)}
                      </time>
                    </div>
                    <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-200">
                      {message.text}
                    </p>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>

        {error && messages.length > 0 && (
          <div
            role="alert"
            className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gold-400/30 bg-gold-400/[0.07] px-3 py-2 text-xs text-gold-400"
          >
            <span>Chat history refresh failed: {error}</span>
            <button
              type="button"
              onClick={onRetry}
              className="font-semibold underline decoration-gold-400/50 underline-offset-2 hover:text-white"
            >
              Retry
            </button>
          </div>
        )}

        {!isAuthenticated ? (
          <div className="mt-4 rounded-xl border border-white/[0.08] bg-white/[0.03] p-4">
            <p className="text-sm font-semibold text-white">
              Log in to join the fan chat
            </p>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              Messages are checked by AI moderation before they are stored and
              broadcast.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Link
                to="/login"
                className={buttonClasses({ variant: "primary", size: "sm" })}
              >
                Log in to chat
              </Link>
              <Link
                to="/signup"
                className={buttonClasses({ variant: "secondary", size: "sm" })}
              >
                Create fan account
              </Link>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSend} className="mt-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor={inputId}
                className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400"
              >
                Message
              </label>
              <span
                id={counterId}
                className={cn(
                  "font-mono text-[10px]",
                  draft.length > CHAT_MAX_LENGTH
                    ? "text-flare-400"
                    : "text-slate-500",
                )}
              >
                {draft.length}/{CHAT_MAX_LENGTH}
              </span>
            </div>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                id={inputId}
                type="text"
                value={draft}
                maxLength={CHAT_MAX_LENGTH}
                onChange={(event) => {
                  setDraft(event.target.value);
                  if (sendError) setSendError(null);
                }}
                placeholder="Share your take on the match…"
                autoComplete="off"
                aria-describedby={
                  displayError ? `${counterId} ${errorId}` : counterId
                }
                aria-invalid={displayError ? true : undefined}
                disabled={sending}
                className="h-11 min-w-0 flex-1 rounded-xl border border-white/10 bg-ink-950/70 px-3.5 text-sm text-white placeholder:text-slate-600 transition-colors hover:border-white/20 focus:border-buzz-400 disabled:opacity-60"
              />
              <Button
                type="submit"
                isLoading={sending}
                disabled={!canSend}
                className="sm:w-auto"
              >
                {sending ? "Sending…" : "Send"}
              </Button>
            </div>
            {displayError && (
              <p
                id={errorId}
                role="alert"
                className="rounded-xl border border-flare-500/30 bg-flare-500/[0.06] px-3 py-2 text-xs leading-relaxed text-flare-400"
              >
                {displayError}
              </p>
            )}
            <p className="flex items-start gap-1.5 text-[10px] leading-relaxed text-slate-500">
              <ShieldIcon className="mt-0.5 size-3.5 shrink-0 text-buzz-400/80" />
              Every message is screened by real AI moderation before it is
              persisted or broadcast. Up to 5 messages per 10 seconds.
            </p>
          </form>
        )}
      </div>
    </Card>
  );
}
