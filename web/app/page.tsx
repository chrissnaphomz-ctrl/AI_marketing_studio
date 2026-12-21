"use client";

import { useEffect, useRef, useState } from "react";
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
  const searchRef = useRef<HTMLInputElement | null>(null);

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

  // Focus the address box on a pointer device so typing starts immediately, but
  // never on a phone: an autofocus there opens the keyboard and scroll-jumps the
  // hero before the page has settled.
  useEffect(() => {
    if (window.matchMedia("(min-width: 640px) and (pointer: fine)").matches) {
      searchRef.current?.focus({ preventScroll: true });
    }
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
    <main className="flex min-h-dvh flex-1 flex-col">
      <div className="mx-auto w-full max-w-[1000px] px-4 pt-14 pb-16 sm:px-6 sm:pt-20 lg:px-8">
        <div className="mb-3 flex items-center gap-2 text-eyebrow tracking-[0.16em] text-muted uppercase">
          <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
          AI Marketing Studio
        </div>

        <h1 className="text-hero font-semibold tracking-tight text-balance">
          Property marketing.
          <br />
          <span className="text-muted">Agent advertising.</span>
        </h1>

        <p className="mt-5 max-w-[58ch] text-body leading-relaxed text-muted">
          Two ways to get started: find a property on the MLS and create its
          marketing materials, or build your agent portfolio and advertising strategy.
        </p>

        <nav
          aria-label="Marketing workflows"
          className="mt-7 grid gap-3 sm:grid-cols-2"
        >
          <a
            href="#property-search"
            className="panel flex h-full flex-col p-4 transition-colors hover:border-accent sm:p-6"
          >
            <h2 className="text-body font-semibold">Market a Property</h2>
            <p className="mt-2 text-meta leading-relaxed text-muted">
              MLS search, listing copy, photo editing and video.
            </p>
          </a>
          <Link
            href="/profile"
            className="panel flex h-full flex-col p-4 transition-colors hover:border-accent sm:p-6"
          >
            <h2 className="text-body font-semibold">Advertise the Agent</h2>
            <p className="mt-2 text-meta leading-relaxed text-muted">
              Your professional profile, portfolio website and marketing strategy.
            </p>
          </Link>
        </nav>

        <form id="property-search" onSubmit={submit} className="mt-8">
          <label
            htmlFor="mls-query"
            className="mb-3 block text-body font-medium"
          >
            Find a property by address or MLS listing ID
          </label>
          <div className="panel flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
            <input
              id="mls-query"
              ref={searchRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Street address, or MLS listing id"
              className="field h-11 min-w-0 flex-1 px-4 text-body"
              disabled={busy}
            />
            <button
              type="submit"
              disabled={busy || !query.trim()}
              className="btn btn-primary h-11 px-6 text-body"
            >
              {busy ? "Searching MLS…" : "Find property"}
            </button>
          </div>
        </form>

        {busy && (
          <p className="mt-3 text-meta text-muted">
            Searching the MLS, fetching detail, downloading photos. Usually 5–20
            seconds.
          </p>
        )}

        {error && (
          <div className="panel-2 mt-4 border-bad/40 bg-bad/5 p-4 text-meta text-bad">
            {error}
          </div>
        )}

        {/* Wraps rather than shrinking: at 390 a long brokerage used to squeeze
            "Acting as" and the name onto two lines each, mid-phrase. */}
        <div className="mt-3 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-meta">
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
                className="-mx-2 -my-3.5 shrink-0 px-2 py-3.5 text-accentsoft hover:underline lg:mx-0 lg:my-0 lg:px-0 lg:py-0"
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

        <div className="mt-4 flex flex-wrap items-center gap-2 text-meta">
          <span className="text-muted">Try:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => setQuery(example)}
              className="chip max-w-full px-3 py-1 text-left break-words whitespace-normal"
            >
              {example}
            </button>
          ))}
        </div>

        {recent.length > 0 && (
          <section className="mt-16">
            <h2 className="mb-3 text-eyebrow tracking-[0.16em] text-muted uppercase">
              Recent
            </h2>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {recent.map((item) => (
                <a
                  key={item.id}
                  href={`/l/${item.id}`}
                  className="panel-2 group flex items-center gap-3 p-2 transition-colors hover:border-[#3a3a45]"
                >
                  <div className="h-12 w-16 shrink-0 overflow-hidden rounded-control bg-card">
                    {item.thumb ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={toMediaUrl(item.thumb)}
                        alt=""
                        width={96}
                        height={64}
                        loading="lazy"
                        decoding="async"
                        className="h-full w-full object-cover"
                      />
                    ) : null}
                  </div>
                  <div className="min-w-0">
                    <div className="truncate text-body">
                      {item.headline ?? item.id}
                    </div>
                    <div className="text-meta text-muted">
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
