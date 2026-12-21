"use client";

import { useEffect } from "react";
import Link from "next/link";

/**
 * The page-level error boundary. A failed server render or an uncaught client
 * error lands here instead of a raw Next error screen, with a way back that
 * does not require the user to know the URL.
 */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Keep the message visible in the console for a developer; never invent one.
    console.error(error);
  }, [error]);

  return (
    <main className="flex min-h-dvh flex-1 items-center justify-center px-4 py-16">
      <div className="panel max-w-lg p-6 sm:p-8">
        <p className="text-eyebrow tracking-[0.16em] text-muted uppercase">
          Something went wrong
        </p>
        <h1 className="mt-2 text-title font-semibold tracking-tight">
          This screen could not be shown
        </h1>
        <p className="mt-3 text-body leading-relaxed text-muted">
          Your saved work is not affected. Try again, or return to the start.
        </p>
        {error.message && (
          <p className="mt-3 rounded-control border border-line bg-card2/60 px-3 py-2 font-mono text-meta break-words text-bad">
            {error.message}
          </p>
        )}
        <div className="mt-5 flex flex-wrap gap-2">
          <button type="button" onClick={reset} className="btn btn-primary h-11 px-4 text-body">
            Try again
          </button>
          <Link href="/" className="btn btn-ghost h-11 px-4 text-body">
            Back to the start
          </Link>
        </div>
      </div>
    </main>
  );
}
