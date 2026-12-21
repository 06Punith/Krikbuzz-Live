import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { ApiError } from "../../services/api";
import { authApi } from "../../services/auth";
import { useAuthStore } from "../../store/authStore";
import { Button } from "../ui/Button";
import { AlertIcon, ArrowRightIcon, LockIcon } from "../ui/icons";
import { Input, PasswordField } from "../ui/Input";

type Mode = "login" | "signup";
type FieldName = "name" | "email" | "password";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function validateFields(
  mode: Mode,
  fields: Record<FieldName, string>,
): Partial<Record<FieldName, string>> {
  const errors: Partial<Record<FieldName, string>> = {};
  const email = fields.email.trim();
  if (!email) {
    errors.email = "Email is required.";
  } else if (!EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  if (!fields.password) {
    errors.password = "Password is required.";
  } else if (mode === "signup") {
    if (fields.password.length < 8) {
      errors.password = "Use at least 8 characters.";
    } else if (fields.password.length > 128) {
      errors.password = "Use at most 128 characters.";
    } else if (
      !/[A-Za-z]/.test(fields.password) ||
      !/\d/.test(fields.password)
    ) {
      errors.password = "Include at least one letter and one number.";
    }
  }

  if (mode === "signup") {
    const name = fields.name.trim();
    if (name.length < 2) {
      errors.name = "Enter a display name of at least 2 characters.";
    } else if (name.length > 80) {
      errors.name = "Display name must be 80 characters or fewer.";
    }
  }

  return errors;
}

export function AuthForm({ mode }: { mode: Mode }) {
  const isSignup = mode === "signup";
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const token = useAuthStore((state) => state.token);
  const setSession = useAuthStore((state) => state.setSession);

  const redirectTo =
    (location.state as { from?: string } | null)?.from ?? "/";

  const [fields, setFields] = useState<Record<FieldName, string>>({
    name: "",
    email: "",
    password: "",
  });
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (token && !isSubmitting) {
      navigate(redirectTo, { replace: true });
    }
  }, [token, isSubmitting, navigate, redirectTo]);

  function updateField(field: FieldName, value: string) {
    setFields((current) => ({ ...current, [field]: value }));
    setErrors((current) => {
      if (!current[field]) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
    if (formError) setFormError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) return;

    setFormError(null);
    const clientErrors = validateFields(mode, fields);
    setErrors(clientErrors);
    if (Object.keys(clientErrors).length > 0) {
      setFormError("Please fix the highlighted fields and try again.");
      return;
    }

    setIsSubmitting(true);
    try {
      const email = fields.email.trim();
      const session = isSignup
        ? await authApi.signup({
            email,
            password: fields.password,
            name: fields.name.trim(),
          })
        : await authApi.login({ email, password: fields.password });
      setSession(session);
      queryClient.clear();
      navigate(redirectTo, { replace: true });
    } catch (error) {
      if (error instanceof ApiError) {
        setErrors(error.fieldErrors as Partial<Record<FieldName, string>>);
        if (error.status === 409) {
          setErrors({ email: error.message });
          setFormError(error.message);
        } else if (error.status === 401) {
          setFormError("Email or password is incorrect. Please try again.");
        } else if (error.status === 429) {
          setFormError(
            error.retryAfterSeconds
              ? `${error.message} Try again in about ${error.retryAfterSeconds} seconds.`
              : error.message,
          );
        } else {
          setFormError(error.message);
        }
      } else {
        setFormError("Something went wrong. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  const switchState = location.state as { from?: string } | null;

  return (
    <div className="mx-auto w-full max-w-md">
      <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-buzz-400">
        {isSignup ? "Free fan account" : "Welcome back"}
      </p>
      <h1 className="mt-2 font-display text-4xl font-extrabold uppercase leading-[0.95] tracking-tight text-white sm:text-5xl">
        {isSignup ? (
          <>
            Take your <span className="text-buzz-400">seat.</span>
          </>
        ) : (
          <>
            Back in the <span className="text-buzz-400">stands.</span>
          </>
        )}
      </h1>
      <p className="mt-3 text-sm leading-relaxed text-slate-400">
        {isSignup
          ? "Create a fan profile to make over predictions, join match chat and climb the leaderboard."
          : "Log in to pick up your predictions and leaderboard spot where you left off."}
      </p>

      <form
        onSubmit={handleSubmit}
        noValidate
        className="mt-7 space-y-5"
        aria-describedby={formError ? "auth-form-error" : undefined}
      >
        {formError && (
          <div
            id="auth-form-error"
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-flare-500/30 bg-flare-500/10 px-3.5 py-3 text-sm leading-snug text-flare-400"
          >
            <AlertIcon className="mt-0.5 size-4 shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        {isSignup && (
          <Input
            label="Display name"
            name="name"
            autoComplete="name"
            placeholder="Cricket Fan"
            value={fields.name}
            onChange={(event) => updateField("name", event.target.value)}
            error={errors.name}
            required
            maxLength={80}
          />
        )}

        <Input
          label="Email"
          name="email"
          type="email"
          inputMode="email"
          autoComplete="email"
          autoCapitalize="none"
          placeholder="fan@example.com"
          value={fields.email}
          onChange={(event) => updateField("email", event.target.value)}
          error={errors.email}
          required
          maxLength={320}
        />

        <PasswordField
          label="Password"
          name="password"
          autoComplete={isSignup ? "new-password" : "current-password"}
          placeholder={isSignup ? "At least 8 characters" : "Your password"}
          value={fields.password}
          onChange={(event) => updateField("password", event.target.value)}
          error={errors.password}
          hint={
            isSignup
              ? "8+ characters with at least one letter and one number."
              : undefined
          }
          required
          maxLength={128}
        />

        <Button
          type="submit"
          size="lg"
          isLoading={isSubmitting}
          className="w-full"
        >
          {isSubmitting
            ? isSignup
              ? "Creating your account…"
              : "Logging you in…"
            : isSignup
              ? "Create fan account"
              : "Log in"}
          {!isSubmitting && <ArrowRightIcon className="size-4" />}
        </Button>
      </form>

      <p className="mt-6 text-center text-sm text-slate-400">
        {isSignup ? "Already have an account? " : "New to Krikbuzz? "}
        <Link
          to={isSignup ? "/login" : "/signup"}
          state={switchState}
          className="font-semibold text-buzz-300 underline-offset-4 hover:underline"
        >
          {isSignup ? "Log in instead" : "Create a fan account"}
        </Link>
      </p>

      <p className="mt-5 flex items-start justify-center gap-1.5 text-center text-xs leading-relaxed text-slate-500">
        <LockIcon className="mt-0.5 size-3.5 shrink-0" />
        <span>
          Passwords are hashed with Argon2id. Every new account starts with fan
          access.
        </span>
      </p>
    </div>
  );
}
