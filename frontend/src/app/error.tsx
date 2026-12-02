"use client";

import Link from "next/link";
import { useEffect } from "react";

import { buttonClass, Card } from "@/components/ui";

// Shown when a page fails while it is being displayed (a bug, not a refused
// request: API errors are shown on the page itself). The error's own message
// is never displayed, since it could contain details meant for developers;
// the reference matches the server's log for errors from the server.
export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const reference = error instanceof Error && "digest" in error ? String(error.digest) : null;

  return (
    <Card title="Something went wrong">
      <p className="mb-4">
        This page could not be shown. Your saved work is safe. Try again, and if it keeps
        happening, tell your school administrator
        {reference ? " and quote the reference below" : ""}.
      </p>
      {reference ? <p className="mb-6 text-sm text-muted">Reference: {reference}</p> : null}
      <button type="button" className={`${buttonClass} mb-4`} onClick={() => retry()}>
        Try again
      </button>
      <Link href="/" className="font-semibold text-link underline underline-offset-4">
        Go to the home page
      </Link>
    </Card>
  );
}
