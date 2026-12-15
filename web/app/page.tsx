"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import type { AgentPayload, RecentListing } from "@/lib/types";

const EXAMPLES = [
  "2303 East Side Dr, Austin, TX 78704",
  "4211 Ventura Canyon Ave, Sherman Oaks, CA",
];

export default function Home() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recent, setRecent] = useState<RecentListing[]>([]);
  const [acting, setActing] = useState<AgentPayload | null>(null);

  useEffect(() => {
    api
      .recent()
      .then((r) => setRecent(r.listings))
      .catch(() => setRecent([]));
    // Additive: an unset or unreachable profile must not block the address flow.
    api
      .currentAgent()
      .then((r) => setActing(r.agent))
      .catch(() => setActing(null));
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.lookup(query.trim());
      router.push(`/l/${result.listingId}`);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Something went wrong on lookup.",
      );
      setBusy(false);
    }
  }

  return (
    <main className="flex-1">
      <div className="mx-auto w-full max-w-3xl px-6 pt-24 pb-16">
        <div className="mb-3 flex items-center gap-2 text-xs tracking-widest text-muted uppercase">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          AI Marketing Studio
        </div>

        <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
          Property marketing.
          <br />
          <span className="text-muted">Agent advertising.</span>
        </h1>

        <p className="mt-5 max-w-xl text-sm leading-relaxed text-muted">
          Two ways to get started: find a property on the MLS and create its
          marketing materials, or build your agent portfolio and advertising strategy.
        </p>

        <nav aria-label="Marketing workflows" className="mt-7 grid gap-3 sm:grid-cols-2">
          <a href="#property-search" className="panel p-5 transition-colors hover:border-accent">
            <h2 className="text-base font-semibold">Market a Property</h2>
            <p className="mt-2 text-sm text-muted">MLS search, listing copy, photo editing and video.</p>
          </a>
          <Link href="/profile" className="panel p-5 transition-colors hover:border-accent">
            <h2 className="text-base font-semibold">Advertise the Agent</h2>
            <p className="mt-2 text-sm text-muted">Your professional profile, portfolio website and marketing strategy.</p>
          </Link>
        </nav>

        <form id="property-search" onSubmit={submit} className="mt-8">
          <label htmlFor="mls-query" className="mb-3 block text-sm font-medium">Find a property by address or MLS listing ID</label>
          <div className="panel flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
            <input
              id="mls-query"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Street address, or MLS listing id"
              className="field h-11 flex-1 px-4 text-sm"
              disabled={busy}
              autoFocus
            />
            <button
              type="submit"
              disabled={busy || !query.trim()}
              className="btn btn-primary h-11 px-6 text-sm"
            >
              {busy ? "Searching MLS…" : "Find property"}
            </button>
          </div>
        </form>

        {busy && (
          <p className="mt-3 text-xs text-muted">
            Searching the MLS, fetching detail, downloading photos. Usually 5–20
            seconds.
          </p>
        )}

        {error && (
          <div className="panel-2 mt-4 border-bad/40 bg-bad/5 p-4 text-sm text-bad">
            {error}
          </div>
        )}

        {/* Wraps rather than shrinking: at 390 a long brokerage used to squeeze
            "Acting as" and the name onto two lines each, mid-phrase. */}
        <div className="mt-3 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
          {acting ? (
            <>
              <span className="min-w-0">
                <span className="text-muted">Acting as </span>
                {acting.name}
                {acting.brokerage && (
                  <span className="text-muted"> · {acting.brokerage}</span>
                )}
              </span>
              <Link
                href="/profile"
                className="shrink-0 text-accentsoft hover:underline"
              >
                change
              </Link>
            </>
          ) : (
            <Link href="/profile" className="text-muted hover:text-foreground">
              Set up your agent profile → copy and reels get your name, not the
              listing agent&apos;s.
            </Link>
          )}
        </div>

        <div className="mt-4 flex flex-wrap gap-2 text-xs">
          <span className="text-muted">Try:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => setQuery(example)}
              className="chip px-3 py-1"
            >
              {example}
            </button>
          ))}
        </div>

        {recent.length > 0 && (
          <section className="mt-16">
            <h2 className="mb-3 text-xs tracking-widest text-muted uppercase">
              Recent
            </h2>
            <div className="grid gap-2 sm:grid-cols-2">
              {recent.map((item) => (
                <a
                  key={item.id}
                  href={`/l/${item.id}`}
                  className="panel-2 group flex items-center gap-3 p-2 transition-colors hover:border-[#3a3a45]"
                >
                  <div className="h-12 w-16 shrink-0 overflow-hidden rounded-md bg-card">
                    {item.thumb ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={toMediaUrl(item.thumb)}
                        alt=""
                        className="h-full w-full object-cover"
                      />
                    ) : null}
                  </div>
                  <div className="min-w-0">
                    <div className="truncate text-sm">
                      {item.headline ?? item.id}
                    </div>
                    <div className="text-xs text-muted">
                      {new Date(item.created_at * 1000).toLocaleDateString()}
                    </div>
                  </div>
                </a>
              ))}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}

/** The API stores absolute paths; the browser needs the /media URL. */
function toMediaUrl(path: string): string {
  const marker = "/media/";
  const at = path.indexOf(marker);
  return at >= 0 ? path.slice(at) : path;
}
