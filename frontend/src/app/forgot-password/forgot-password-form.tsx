"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ErrorMessage, Notice, buttonClass, inputClass, labelClass } from "@/components/ui";
import { api, withReference } from "@/lib/api";

// Asks the API to email a reset link. The answer is the same whether or not
// the address has an account, so this page never says which it is.
export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (!email.trim()) {
      setError("Enter your email address.");
      return;
    }
    setPending(true);
    const result = await api<{ message: string }>("/auth/password-reset", {
      method: "POST",
      body: { email },
    });
    setPending(false);
    if (result.ok) {
      setSent(result.data.message);
      return;
    }
    if (result.status === 429) {
      const minutes = Math.max(1, Math.ceil((result.retryAfter ?? 60) / 60));
      setError(
        `Too many requests. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`,
      );
    } else if (result.status === 422) {
      setError("Enter a valid email address.");
    } else {
      setError(withReference(result.error));
    }
  }

  if (sent) {
    return (
      <>
        <Notice>{sent}</Notice>
        <p className="mb-6">
          The link works once, for 30 minutes. If nothing arrives, check the address and ask
          again, or ask your school administrator for help.
        </p>
        <Link href="/login" className="font-semibold text-link underline underline-offset-4">
          Back to log in
        </Link>
      </>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate>
      <ErrorMessage message={error} />
      <p className="mb-4">
        Enter the email address you log in with. We will email you a link to choose a new
        password.
      </p>
      <div className="mb-6">
        <label htmlFor="email" className={labelClass}>
          Email address
        </label>
        <input
          id="email"
          name="email"
          type="email"
          inputMode="email"
          autoComplete="username"
          required
          maxLength={254}
          className={inputClass}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <button type="submit" className={buttonClass} disabled={pending}>
        {pending ? "Sending..." : "Email me a link"}
      </button>
      <p className="mt-4 text-sm">
        <Link href="/login" className="font-medium text-link underline underline-offset-4">
          Back to log in
        </Link>
      </p>
    </form>
  );
}
