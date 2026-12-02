"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import {
  Card,
  ErrorMessage,
  Notice,
  buttonClass,
  inputClass,
  labelClass,
} from "@/components/ui";
import { api, withReference } from "@/lib/api";
import { forgetFragmentToken, readFragmentToken } from "@/lib/fragment-token";

// The emailed link looks like /reset-password#token=... (see lib/fragment-token).
const STORAGE_KEY = "sms.password_reset_token";
const MIN_PASSWORD = 12;
const MAX_PASSWORD = 128;

type State =
  | { kind: "loading" }
  | { kind: "invalid" }
  | { kind: "ready"; token: string }
  | { kind: "done"; message: string };

export function ResetPassword() {
  const [state, setState] = useState<State>({ kind: "loading" });

  // Runs in the browser, where the address and session storage are available.
  useEffect(() => {
    const token = readFragmentToken(STORAGE_KEY);
    // Read once on arrival; the address bar no longer holds the token.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState(token ? { kind: "ready", token } : { kind: "invalid" });
  }, []);

  if (state.kind === "loading") {
    return (
      <Card title="Choose a new password">
        <p role="status">Loading...</p>
      </Card>
    );
  }
  if (state.kind === "invalid") {
    return (
      <Card title="This link is not valid">
        <p className="mb-6">
          Password reset links work once, for 30 minutes, and only the newest one works. Ask for a
          new link.
        </p>
        <Link href="/forgot-password" className={buttonClass}>
          Ask for a new link
        </Link>
      </Card>
    );
  }
  if (state.kind === "done") {
    return (
      <Card title="Password changed">
        <Notice>{state.message}</Notice>
        <p className="mb-6">You have been logged out on every device.</p>
        <Link href="/login" className={buttonClass}>
          Log in
        </Link>
      </Card>
    );
  }
  return (
    <Card title="Choose a new password">
      <NewPasswordForm
        token={state.token}
        onInvalid={() => {
          forgetFragmentToken(STORAGE_KEY);
          setState({ kind: "invalid" });
        }}
        onDone={(message) => {
          forgetFragmentToken(STORAGE_KEY);
          setState({ kind: "done", message });
        }}
      />
    </Card>
  );
}

function NewPasswordForm({
  token,
  onInvalid,
  onDone,
}: {
  token: string;
  onInvalid: () => void;
  onDone: (message: string) => void;
}) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (password.length < MIN_PASSWORD || password.length > MAX_PASSWORD) {
      setError(`Choose a password of ${MIN_PASSWORD} to ${MAX_PASSWORD} characters.`);
      return;
    }
    if (password !== confirm) {
      setError("The two passwords do not match.");
      return;
    }
    setPending(true);
    const result = await api<{ message: string }>("/auth/password-reset/confirm", {
      method: "POST",
      body: { token, password },
    });
    // This page stays, hidden, in the tab: do not leave the password in it.
    setPassword("");
    setConfirm("");
    setPending(false);
    if (result.ok) {
      onDone(result.data.message);
      return;
    }
    if (result.status === 404) {
      onInvalid();
      return;
    }
    const fieldMessages = result.error.details?.map((detail) => detail.message) ?? [];
    setError(fieldMessages.length > 0 ? fieldMessages.join(" ") : withReference(result.error));
  }

  return (
    <form onSubmit={onSubmit} noValidate>
      <ErrorMessage message={error} />
      <p className="mb-4">Choosing a new password logs you out on every device.</p>
      <div className="mb-4">
        <label htmlFor="new-password" className={labelClass}>
          New password
        </label>
        <input
          id="new-password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={MIN_PASSWORD}
          maxLength={MAX_PASSWORD}
          aria-describedby="password-hint"
          className={inputClass}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <p id="password-hint" className="mt-1 text-sm text-muted">
          {MIN_PASSWORD} to {MAX_PASSWORD} characters. A short sentence is easy to remember.
        </p>
      </div>
      <div className="mb-6">
        <label htmlFor="confirm-password" className={labelClass}>
          Type the password again
        </label>
        <input
          id="confirm-password"
          type="password"
          autoComplete="new-password"
          required
          className={inputClass}
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
        />
      </div>
      <button type="submit" className={buttonClass} disabled={pending}>
        {pending ? "Saving..." : "Save new password"}
      </button>
    </form>
  );
}
