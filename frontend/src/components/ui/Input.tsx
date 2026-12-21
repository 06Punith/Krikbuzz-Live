import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

import { cn } from "../../utils/cn";
import { EyeIcon, EyeOffIcon } from "./icons";

export interface InputProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "className"> {
  label: string;
  error?: string;
  hint?: string;
  trailing?: ReactNode;
  className?: string;
}

export function Input({
  label,
  error,
  hint,
  trailing,
  id,
  className,
  ...props
}: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const errorId = `${inputId}-error`;
  const hintId = `${inputId}-hint`;
  const describedBy =
    [error ? errorId : null, !error && hint ? hintId : null]
      .filter(Boolean)
      .join(" ") || undefined;

  return (
    <div className="space-y-1.5">
      <label
        htmlFor={inputId}
        className="block text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400"
      >
        {label}
      </label>
      <div className="relative">
        <input
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(
            "h-12 w-full rounded-xl border bg-ink-950/70 px-4 text-[15px] text-white placeholder:text-slate-600 transition-colors",
            trailing ? "pr-12" : undefined,
            error
              ? "border-flare-500/70 hover:border-flare-400 focus:border-flare-400"
              : "border-white/10 hover:border-white/20 focus:border-buzz-400",
            className,
          )}
          {...props}
        />
        {trailing && (
          <div className="absolute inset-y-0 right-2 flex items-center">
            {trailing}
          </div>
        )}
      </div>
      {error ? (
        <p
          id={errorId}
          role="alert"
          className="text-xs font-medium leading-relaxed text-flare-400"
        >
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="text-xs leading-relaxed text-slate-500">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function PasswordField(
  props: Omit<InputProps, "type" | "trailing">,
) {
  const [visible, setVisible] = useState(false);
  return (
    <Input
      {...props}
      type={visible ? "text" : "password"}
      autoCapitalize="none"
      autoCorrect="off"
      spellCheck={false}
      trailing={
        <button
          type="button"
          onClick={() => setVisible((current) => !current)}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          className="flex size-9 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-white/5 hover:text-white"
        >
          {visible ? (
            <EyeOffIcon className="size-5" />
          ) : (
            <EyeIcon className="size-5" />
          )}
        </button>
      }
    />
  );
}
