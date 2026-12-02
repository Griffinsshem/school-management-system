"use client";

import "@fontsource-variable/atkinson-hyperlegible-next";
import { useEffect } from "react";

import "./globals.css";

// The last resort: shown when the root layout itself fails, so it replaces
// the whole document and brings its own <html>, styles and font. Kept
// deliberately plain (no shared components) so it cannot fail the same way.
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const reference = error instanceof Error && "digest" in error ? String(error.digest) : null;

  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <title>Something went wrong | School Management System</title>
        <main className="flex flex-1 items-start justify-center px-4 py-12 sm:items-center">
          <div className="w-full max-w-md rounded-lg border border-rule border-t-4 border-t-band bg-surface p-6 sm:p-8">
            <p className="mb-1 text-sm text-muted">School Management System</p>
            <h1 className="mb-6 text-[1.9375rem] leading-tight font-bold tracking-tight">
              Something went wrong
            </h1>
            <p className="mb-4">
              The site could not be shown. Your saved work is safe. Try again, or reload the page.
            </p>
            {reference ? <p className="mb-6 text-sm text-muted">Reference: {reference}</p> : null}
            <button
              type="button"
              className="inline-flex w-full items-center justify-center rounded-md bg-action px-4 py-2 font-semibold text-on-action hover:bg-action-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-action"
              onClick={() => retry()}
            >
              Try again
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}
