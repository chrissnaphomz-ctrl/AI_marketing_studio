"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { AgentCandidate, AgentPayload } from "@/lib/types";
import { DossierPanel } from "./AgentDossier";
import { AgentMarketing } from "./AgentMarketing";
import {
  Alert,
  Disclosure,
  Monogram,
  Panel,
  PanelHead,
  StatTile,
  StatusChip,
} from "./ui";

type Phase =
  | { step: "search" }
  | {
      step: "candidates";
      searchId: string;
      candidates: AgentCandidate[];
      /** Non-null when only one side of the deal answered. */
      partialError?: string | null;
    }
  | { step: "profile"; agent: AgentPayload };

/**
 * Three states, one discriminated union. There is no wizard precedent in this
 * app and this does not need one -- the MLS does the disambiguating, so the
 * whole flow is search -> pick -> read.
 */
export function AgentProfile({ initial }: { initial: AgentPayload | null }) {
  const [phase, setPhase] = useState<Phase>(
    initial ? { step: "profile", agent: initial } : { step: "search" },
  );
  const [name, setName] = useState("");
  const [zip, setZip] = useState("");
  const [brokerage, setBrokerage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  // Focus on a pointer device only: a phone autofocus opens the keyboard and
  // pushes the page around before the user has read anything.
  useEffect(() => {
    if (window.matchMedia("(min-width: 640px) and (pointer: fine)").matches) {
      searchRef.current?.focus({ preventScroll: true });
    }
  }, []);

  // A profile can be replaced in another tab (or while the API restarts with a
  // different data directory). Without this check, this mounted page keeps the
  // old agent id forever: the profile cards still look valid, but every child
  // route correctly answers 404 "agent not found". Reconcile on mount and when
  // the user returns to the tab; a failed check leaves the visible profile alone.
  useEffect(() => {
    let cancelled = false;

    async function syncCurrentAgent() {
      try {
        const { agent } = await api.currentAgent();
        if (cancelled) return;
        setPhase((current) => {
          if (current.step !== "profile") return current;
          if (!agent) return { step: "search" };
          if (agent.id === current.agent.id) return current;
          return { step: "profile", agent };
        });
      } catch {
        // The existing profile is more useful than replacing it with an outage.
      }
    }

    function syncWhenVisible() {
      if (document.visibilityState === "visible") void syncCurrentAgent();
    }

    void syncCurrentAgent();
    window.addEventListener("focus", syncCurrentAgent);
    document.addEventListener("visibilitychange", syncWhenVisible);
    return () => {
      cancelled = true;
      window.removeEventListener("focus", syncCurrentAgent);
      document.removeEventListener("visibilitychange", syncWhenVisible);
    };
  }, []);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.searchAgent({
        name: name.trim(),
        zip: zip.trim() || undefined,
        brokerage: brokerage.trim() || undefined,
      });
      if (res.candidates.length === 0) {
        // A side that failed is not "you do not exist": the search only saw
        // half the deals, so say that instead of blaming the spelling.
        setError(
          res.mlsError
            ? `The MLS search only half-answered (${res.mlsError}), so this list may be incomplete. Try again in a moment.`
            : "No agent by that name on the MLS. Check the spelling, or add a ZIP.",
        );
        return;
      }
      setPhase({
        step: "candidates",
        searchId: res.searchId,
        candidates: res.candidates,
        partialError: res.mlsError ?? null,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The agent search failed.");
    } finally {
      setBusy(false);
    }
  }

  async function pick(index: number) {
    if (phase.step !== "candidates" || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.confirmAgent(phase.searchId, index);
      setPhase({ step: "profile", agent: res.agent });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save that agent.");
    } finally {
      setBusy(false);
    }
  }

  async function startOver() {
    if (busy) return;
    setBusy(true);
    try {
      await api.clearAgent();
      setPhase({ step: "search" });
      setName("");
      setZip("");
      setBrokerage("");
    } catch {
      /* a failed clear leaves the old profile in place, which is safe */
    } finally {
      setBusy(false);
    }
  }

  // Backing out of the results keeps what was typed, so a typo is one edit away
  // instead of a retype. Nothing is stored server-side until a candidate is picked.
  function backToSearch() {
    setPhase({ step: "search" });
    setError(null);
  }

  if (phase.step === "profile") {
    return (
      <ProfileView
        agent={phase.agent}
        onStartOver={startOver}
        onUpdate={(agent) => setPhase({ step: "profile", agent })}
      />
    );
  }

  const searching = phase.step === "search";
  const count = phase.step === "candidates" ? phase.candidates.length : 0;
  // The button is disabled until the name has two words; only then is the
  // reason worth showing. An always-on hint reads like an error in a valid form.
  const needsFullName =
    name.trim().length > 0 && name.trim().split(/\s+/).length < 2;

  /* --------------------------------------------------------------- search -- */
  if (searching) {
    return (
      <div className="mx-auto w-full max-w-[720px] py-6 sm:py-10">
        <div className="text-center">
          <div className="mb-3 flex items-center justify-center gap-2 text-eyebrow tracking-[0.16em] text-muted uppercase">
            <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
            Your profile
          </div>
          <h1 className="text-title leading-tight font-semibold tracking-tight">
            Find yourself on the MLS
          </h1>
          <p className="mx-auto mt-2.5 max-w-sm text-meta leading-relaxed text-muted">
            We look you up by name, then pull your closed sales and your online
            presence.
          </p>
        </div>

        <form onSubmit={search} className="panel mt-6 p-4 sm:p-5">
          <div className="space-y-3.5">
            <label className="block">
              <span className="mb-1.5 block text-meta font-medium text-foreground/80">
                Full name
              </span>
              <input
                ref={searchRef}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Kristie Bryant"
                autoComplete="name"
                className="field h-11 w-full px-3.5 text-body"
                disabled={busy}
              />
            </label>

            <div className="grid gap-3.5 sm:grid-cols-2">
              <label className="block">
                <span className="mb-1.5 block text-meta font-medium text-foreground/80">
                  ZIP <span className="font-normal text-muted">optional</span>
                </span>
                <input
                  value={zip}
                  onChange={(e) => setZip(e.target.value)}
                  placeholder="78704"
                  inputMode="numeric"
                  autoComplete="postal-code"
                  maxLength={5}
                  className="field h-11 w-full px-3.5 text-body"
                  disabled={busy}
                />
              </label>
              <label className="block">
                <span className="mb-1.5 block text-meta font-medium text-foreground/80">
                  Brokerage <span className="font-normal text-muted">optional</span>
                </span>
                <input
                  value={brokerage}
                  onChange={(e) => setBrokerage(e.target.value)}
                  placeholder="Keller Williams"
                  autoComplete="organization"
                  className="field h-11 w-full px-3.5 text-body"
                  disabled={busy}
                />
              </label>
            </div>
          </div>

          <button
            type="submit"
            disabled={busy || name.trim().split(/\s+/).length < 2}
            className="btn btn-primary mt-4 h-11 w-full px-5 text-body"
          >
            {busy ? "Searching the MLS…" : "Find me"}
          </button>

          <p
            className={`mt-2.5 min-h-[16px] text-center text-meta ${needsFullName ? "text-warn" : "text-muted"}`}
            aria-live="polite"
          >
            {needsFullName
              ? "Use your first and last name."
              : "The ZIP and brokerage only narrow the list — they never hide a match."}
          </p>
        </form>

        {error && (
          <div className="mt-3">
            <Alert>{error}</Alert>
          </div>
        )}
      </div>
    );
  }

  /* ------------------------------------------------------------ candidates -- */
  const query = [
    name.trim(),
    zip.trim() && `ZIP ${zip.trim()}`,
    brokerage.trim(),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="mx-auto w-full max-w-[720px]">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="mb-2 flex items-center gap-2 text-eyebrow tracking-[0.16em] text-muted uppercase">
            <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full bg-accent" />
            Your profile
          </div>
          <h1 className="text-title leading-tight font-semibold tracking-tight">
            Which one is you?
          </h1>
          <p className="mt-1.5 text-meta text-muted">
            <span className="tabular-nums">{count}</span> agent
            {count === 1 ? "" : "s"} match{" "}
            <span className="text-foreground/80">{query}</span> — pick yourself,
            nothing is preselected.
          </p>
        </div>
        <button
          onClick={backToSearch}
          disabled={busy}
          className="btn btn-ghost h-11 lg:h-9 shrink-0 px-3 text-meta"
        >
          ← Edit search
        </button>
      </div>

      {phase.step === "candidates" && phase.partialError && (
        <div className="mt-4">
          <Alert tone="warn" role="status">
            Only one side of the MLS answered ({phase.partialError}), so this list
            may be missing agents.
          </Alert>
        </div>
      )}

      {error && (
        <div className="mt-4">
          <Alert>{error}</Alert>
        </div>
      )}

      <ul className="mt-4 space-y-2">
        {phase.candidates.map((c, i) => (
          <li key={`${c.mlsCode}-${i}`}>
            <button
              onClick={() => pick(i)}
              disabled={busy}
              aria-label={`This is me — ${c.name}${c.brokerage ? `, ${c.brokerage}` : ""}`}
              className="group panel-2 flex w-full items-center gap-3 p-3.5 text-left transition-colors hover:border-[#3a3a45] hover:bg-card2 focus-visible:ring-2 focus-visible:ring-accent/50 focus-visible:outline-none disabled:opacity-50"
            >
              <Monogram name={c.name} size="sm" />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                  <span className="truncate text-body font-medium">{c.name}</span>
                  <span className="shrink-0 font-mono text-eyebrow text-muted">
                    {c.mlsCode}
                  </span>
                </div>
                <div className="mt-0.5 truncate text-meta text-muted">
                  {[
                    c.brokerage,
                    [c.city, c.state].filter(Boolean).join(", "),
                  ]
                    .filter(Boolean)
                    .join(" · ") || "—"}
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <StatusChip tone="muted">
                    {c.listingSideCount} listing
                    {c.listingSideCount === 1 ? "" : "s"}
                  </StatusChip>
                  {c.buyerSideCount > 0 && (
                    <StatusChip tone="muted">
                      {c.buyerSideCount} buyer-side
                    </StatusChip>
                  )}
                  {c.boards?.map((b) => (
                    <StatusChip key={b} tone="muted">
                      {b}
                    </StatusChip>
                  ))}
                </div>
              </div>
              <span
                aria-hidden
                className="shrink-0 text-body text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-foreground"
              >
                →
              </span>
            </button>
          </li>
        ))}
      </ul>

      <p className="mt-4 text-center text-meta text-muted">
        A row is not a person until you pick it — nothing is saved yet.
      </p>
    </div>
  );
}

/* -------------------------------------------------------------------------- */

function ProfileView({
  agent,
  onStartOver,
  onUpdate,
}: {
  agent: AgentPayload;
  onStartOver: () => void;
  onUpdate: (agent: AgentPayload) => void;
}) {
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const source = useRef<EventSource | null>(null);
  const streamFallback = useRef<ReturnType<typeof setTimeout> | null>(null);

  // The dossier is its own job and its own poll: it costs nothing to run, so it
  // runs on demand and can be rebuilt without re-buying the presence scrape.
  const [dossierRunning, setDossierRunning] = useState(false);
  const [dossierStage, setDossierStage] = useState<string | null>(null);
  const [dossierError, setDossierError] = useState<string | null>(null);
  const dossierTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const dossierSource = useRef<EventSource | null>(null);
  const dossierFallback = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stop = useCallback(() => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    source.current?.close();
    source.current = null;
    if (streamFallback.current) clearTimeout(streamFallback.current);
    streamFallback.current = null;
    setRunning(false);
    setStage(null);
  }, []);

  // Enrichment publishes the whole profile after each source settles. Apply
  // those partial snapshots immediately so closed sales can appear while the
  // slower public-web lookup is still running.
  const watch = useCallback((jobId: string) => {
    setRunning(true);
    const consume = async (job: Awaited<ReturnType<typeof api.job>>) => {
      const result = job.result as { stage?: string; agent?: AgentPayload } | null;
      if (result?.stage) setStage(result.stage);
      if (result?.agent) onUpdate(result.agent);
      if (job.status === "done") {
        stop();
        if (!result?.agent) {
          const fresh = (await api.currentAgent()).agent;
          if (fresh) onUpdate(fresh);
        }
      } else if (job.status === "failed") {
        stop();
        setError(job.error ?? "Enrichment failed.");
      }
    };
    const poll = () => {
      if (timer.current) return;
      timer.current = setInterval(async () => {
        try {
          await consume(await api.job(jobId));
        } catch {
          stop();
          setError("Lost track of the job. Refresh the page.");
        }
      }, 1500);
    };
    if (typeof window.EventSource !== "function") {
      poll();
      return;
    }
    source.current?.close();
    const events = new EventSource(api.jobStreamUrl(jobId));
    source.current = events;
    let received = false;
    events.addEventListener("job", (event) => {
      received = true;
      if (streamFallback.current) clearTimeout(streamFallback.current);
      streamFallback.current = null;
      try {
        void consume(JSON.parse((event as MessageEvent<string>).data));
      } catch {
        // A later durable frame contains the complete current state.
      }
    });
    streamFallback.current = setTimeout(() => {
      if (!received) {
        events.close();
        source.current = null;
        poll();
      }
    }, 10000);
  }, [onUpdate, stop]);

  const enrich = useCallback(async () => {
    if (running) return;
    setRunning(true);
    setError(null);
    try {
      const { jobId } = await api.enrichAgent(agent.id);
      watch(jobId);
    } catch (err) {
      setRunning(false);
      setError(err instanceof ApiError ? err.message : "Could not start enrichment.");
    }
  }, [agent.id, running, watch]);

  const stopDossier = useCallback(() => {
    if (dossierTimer.current) clearInterval(dossierTimer.current);
    dossierTimer.current = null;
    dossierSource.current?.close();
    dossierSource.current = null;
    if (dossierFallback.current) clearTimeout(dossierFallback.current);
    dossierFallback.current = null;
    setDossierRunning(false);
    setDossierStage(null);
  }, []);

  // The dossier job's `result.agent` is the whole profile, so finishing it and
  // finishing an enrichment update state the same way.
  const watchDossier = useCallback((jobId: string) => {
    setDossierRunning(true);
    const consume = async (job: Awaited<ReturnType<typeof api.job>>) => {
      const result = job.result as { stage?: string; agent?: AgentPayload } | null;
      if (result?.stage) setDossierStage(result.stage);
      if (result?.agent) onUpdate(result.agent);
      if (job.status === "done") {
        stopDossier();
        if (!result?.agent) {
          const fresh = (await api.currentAgent()).agent;
          if (fresh) onUpdate(fresh);
        }
      } else if (job.status === "failed") {
        stopDossier();
        setDossierError(job.error ?? "The public record could not be built.");
      }
    };
    const poll = () => {
      if (dossierTimer.current) return;
      dossierTimer.current = setInterval(async () => {
        try {
          await consume(await api.job(jobId));
        } catch {
          stopDossier();
          setDossierError("Lost track of the job. Refresh the page.");
        }
      }, 1500);
    };
    if (typeof window.EventSource !== "function") {
      poll();
      return;
    }
    dossierSource.current?.close();
    const events = new EventSource(api.jobStreamUrl(jobId));
    dossierSource.current = events;
    let received = false;
    events.addEventListener("job", (event) => {
      received = true;
      if (dossierFallback.current) clearTimeout(dossierFallback.current);
      dossierFallback.current = null;
      try {
        void consume(JSON.parse((event as MessageEvent<string>).data));
      } catch {
        // A later durable frame contains the complete current state.
      }
    });
    dossierFallback.current = setTimeout(() => {
      if (!received) {
        events.close();
        dossierSource.current = null;
        poll();
      }
    }, 10000);
  }, [onUpdate, stopDossier]);

  const buildDossier = useCallback(async (refresh: boolean) => {
    if (dossierRunning) return;
    setDossierError(null);
    try {
      const res = await api.makeDossier(agent.id, refresh);
      if (res.jobId) {
        watchDossier(res.jobId);
      } else {
        // Cached: the server declined to start a job because one is stored.
        const fresh = await api.currentAgent();
        if (fresh.agent) onUpdate(fresh.agent);
      }
    } catch (err) {
      setDossierError(
        err instanceof ApiError ? err.message : "Could not start the public record.",
      );
    }
  }, [agent.id, dossierRunning, onUpdate, watchDossier]);

  // Adopt a job that was already running when this page loaded. Without this a
  // reload mid-pull showed an idle "Pull my profile" button over a live job.
  useEffect(() => {
    let cancelled = false;
    api
      .currentAgent()
      .then((res) => {
        if (cancelled) return;
        if (res.job?.jobId) watch(res.job.jobId);
        if (res.dossierJob?.jobId) watchDossier(res.dossierJob.jobId);
      })
      .catch(() => {
        /* no job is the normal case; nothing to adopt */
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- adopt once, on mount
  }, []);

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
    if (dossierTimer.current) clearInterval(dossierTimer.current);
    source.current?.close();
    dossierSource.current?.close();
    if (streamFallback.current) clearTimeout(streamFallback.current);
    if (dossierFallback.current) clearTimeout(dossierFallback.current);
  }, []);

  const p = agent.portfolio;
  const s = agent.social;
  const never = !p && !s;

  // A failed half is a warning about the data, not an error in the app: the
  // other half is still readable. It sits under the identity card because that
  // is where the missing numbers would have been.
  const partial = [
    agent.mlsError && `Closed sales could not be pulled (${agent.mlsError}).`,
    agent.socialError && `Online presence could not be checked (${agent.socialError}).`,
  ].filter(Boolean) as string[];

  // Only the two MLS-record counts live here. Closed sales and median sold
  // are portfolio results with their own panel a few lines below, and stating
  // them twice in one screen makes the second reading look like new evidence.
  const tiles: Array<{ label: string; value: string; title?: string }> = [];
  if (agent.listingSideCount != null)
    tiles.push({ label: "Listing-side", value: num(agent.listingSideCount) });
  if (agent.buyerSideCount != null)
    tiles.push({ label: "Buyer-side", value: num(agent.buyerSideCount) });

  const location = [agent.city, agent.state].filter(Boolean).join(", ");

  return (
    <div className="space-y-4">
      {/* Identity ---------------------------------------------------------- */}
      <Panel className="relative">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-44 bg-[radial-gradient(120%_100%_at_0%_0%,rgba(109,92,255,0.16),transparent_68%)]"
        />
        <div className="relative px-4 pt-5 pb-4 sm:px-6 sm:pt-6">
          <div className="relative flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className="flex min-w-0 items-start gap-4">
              <Monogram name={agent.name} size="lg" />

              <div className="min-w-0 flex-1">
                <h1 className="text-title leading-tight font-semibold tracking-tight sm:text-[2rem]">
                  {agent.name}
                </h1>
                <p className="mt-1 text-meta text-muted">
                {agent.brokerage || "Brokerage not on file"}
                {location && (
                  <span className="text-muted/70"> · {location}</span>
                )}
                {agent.zip && (
                  <span className="text-muted/70"> {agent.zip}</span>
                )}
              </p>

              {(agent.phone || agent.email) && (
                <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-meta">
                  {agent.phone && (
                    <a
                      href={`tel:${agent.phone.replace(/[^\d+]/g, "")}`}
                      className="inline-flex min-h-11 items-center gap-1.5 text-muted transition-colors hover:text-foreground lg:min-h-0"
                    >
                      <span aria-hidden className="text-eyebrow">☏</span>
                      <span className="tabular-nums">{prettyPhone(agent.phone)}</span>
                    </a>
                  )}
                  {agent.email && (
                    <a
                      href={`mailto:${agent.email}`}
                      className="inline-flex min-h-11 min-w-0 items-center gap-1.5 text-muted transition-colors hover:text-foreground lg:min-h-0"
                    >
                      <span aria-hidden className="text-eyebrow">✉</span>
                      <span className="truncate">{agent.email}</span>
                    </a>
                  )}
                </div>
              )}

              {(agent.mlsCode || agent.boards.length > 0) && (
                <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                  {agent.mlsCode && (
                    <StatusChip tone="accent" title="MLS agent ID">
                      MLS {agent.mlsCode}
                    </StatusChip>
                  )}
                  {agent.boards.map((b) => (
                    <StatusChip key={b} tone="muted">
                      {b}
                    </StatusChip>
                  ))}
                </div>
              )}
            </div>
            </div>

            {/* A normal secondary action in the header row: top-right from sm,
                full-width under the facts on a phone. No absolute positioning. */}
            <button
              onClick={onStartOver}
              disabled={running || dossierRunning}
              className="btn btn-ghost h-11 w-full shrink-0 px-3 text-meta sm:ml-auto sm:w-auto lg:h-10"
              title="Clear this profile and search the MLS again"
            >
              Change profile
            </button>
          </div>

          {tiles.length > 0 && (
            <div className="mt-4 grid w-full max-w-sm grid-cols-2 gap-2 min-[360px]:grid-cols-3">
              {tiles.map((t) => (
                <StatTile key={t.label} label={t.label} value={t.value} title={t.title} />
              ))}
            </div>
          )}
        </div>
      </Panel>

      {partial.length > 0 && (
        <Alert tone="warn" role="status">
          {partial.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </Alert>
      )}

      {error && <Alert>{error}</Alert>}

      {/* First-run --------------------------------------------------------- */}
      {never && (
        <Panel>
          <PanelHead
            title={running ? "Pulling your data" : "Nothing pulled yet"}
            description={
              running
                ? undefined
                : "Two halves, pulled separately. You can rebuild either one later without redoing the other."
            }
            meta={
              running ? undefined : (
                <StatusChip tone="muted">30–90 s · a few cents</StatusChip>
              )
            }
          />
          {running ? (
            <div className="px-5 pb-5" aria-live="polite">
              <p className="text-meta font-medium">{stage ?? "Working…"}</p>
              <div className="mt-3 space-y-2" aria-hidden>
                <div className="shimmer h-3 w-full rounded" />
                <div className="shimmer h-3 w-2/3 rounded" />
              </div>
            </div>
          ) : (
            <div className="px-5 pb-5">
              <ul className="grid gap-2 sm:grid-cols-2">
                {[
                  {
                    title: "Closed sales",
                    body: "Every closed deal the MLS can tie to you — prices, days on market, buyer vs. seller side.",
                  },
                  {
                    title: "Online presence",
                    body: "Website, Instagram, TikTok, Facebook, LinkedIn and live ads — only where the match is verified.",
                  },
                ].map((item) => (
                  <li key={item.title} className="panel-2 p-3.5">
                    <div className="text-meta font-medium">{item.title}</div>
                    <p className="mt-1 text-meta leading-relaxed text-muted">
                      {item.body}
                    </p>
                  </li>
                ))}
              </ul>
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <button
                  onClick={enrich}
                  disabled={running}
                  className="btn btn-primary h-11 lg:h-10 px-5 text-body"
                >
                  Pull my profile
                </button>
                <span className="text-meta text-muted">
                  Nothing is published; this only fills the page.
                </span>
              </div>
            </div>
          )}
        </Panel>
      )}

      {/* Body -------------------------------------------------------------- */}
      {(p || s) && (
        <div
          className={`grid items-start gap-4 ${
            s ? "xl:grid-cols-[minmax(0,1fr)_340px]" : "grid-cols-1"
          }`}
        >
          <div className="min-w-0 space-y-4">
            <DossierPanel
              dossier={agent.dossier}
              running={dossierRunning}
              stage={dossierStage}
              error={dossierError ?? agent.dossierError}
              onBuild={buildDossier}
            />
            {p && <Portfolio p={p} />}
          </div>

          {s && (
            <div className="min-w-0 space-y-4 xl:sticky xl:top-[calc(var(--header-h)+16px)]">
              <Presence s={s} />
            </div>
          )}
        </div>
      )}

      {agent.dossier || p || s ? <AgentMarketing key={agent.id} agent={agent} /> : null}

      {/* Provenance -------------------------------------------------------- */}
      {!never && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line/70 pt-4">
          <button
            onClick={enrich}
            disabled={running}
            className="btn btn-ghost h-11 lg:h-8 px-3 text-meta"
            aria-live="polite"
          >
            {running ? (stage ?? "Refreshing…") : "Refresh data"}
          </button>
          <p className="text-eyebrow text-muted">
            {[
              p?.callsMade ? `${p.callsMade} MLS calls` : null,
              when(agent.mlsFetchedAt) && `sales ${when(agent.mlsFetchedAt)}`,
              when(agent.socialFetchedAt) && `presence ${when(agent.socialFetchedAt)}`,
              when(agent.dossierFetchedAt) && `public record ${when(agent.dossierFetchedAt)}`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
      )}
    </div>
  );
}

/* --------------------------------------------------------------------------
 * Presentation helpers
 * ------------------------------------------------------------------------ */

const nf = new Intl.NumberFormat("en-US");

function num(value: number): string {
  return nf.format(value);
}

function money(value: number | null): string {
  if (value == null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

function prettyPhone(raw: string): string {
  const digits = raw.replace(/\D/g, "");
  if (digits.length === 10)
    return `(${digits.slice(0, 3)}) ${digits.slice(3, 6)}-${digits.slice(6)}`;
  if (digits.length === 11 && digits.startsWith("1"))
    return `(${digits.slice(1, 4)}) ${digits.slice(4, 7)}-${digits.slice(7)}`;
  return raw;
}

/**
 * A side is unknown (null) when it was never counted, and a lower bound
 * (floor) when its number came from the sample instead of a headline. Both
 * get a "+", because both understate a real total -- and neither can be
 * inferred from the value: a sampled side is legitimately 0 sometimes.
 */
function isFloor(p: NonNullable<AgentPayload["portfolio"]>): boolean {
  return (
    (p.floors ?? []).length > 0 ||
    p.counts?.seller == null ||
    p.counts?.buyer == null
  );
}

function host(url: string): string {
  // A full URL wraps badly in a narrow row; the host is what identifies the site.
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function when(at: number | null): string | null {
  // Both timestamps are stored as epoch seconds (REAL in SQLite), not ISO.
  if (at == null) return null;
  const ms = at < 1e12 ? at * 1000 : at;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return null;
  const mins = Math.round((Date.now() - ms) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/* -------------------------------------------------------------------------- */

function Portfolio({ p }: { p: NonNullable<AgentPayload["portfolio"]> }) {
  const [allOpen, setAllOpen] = useState(false);
  // matchedKey null is the "we could not match you" state -- it must never
  // render as a confident zero. That is the one thing this feature must not do.
  //
  // But "null" has more than one cause, and they are not the same sentence: a
  // confirmed empty record, a shared phone line whose results we threw away, a
  // call cap that stopped the search, and a key we never got to try. The
  // backend already says which in `warnings`; the old copy printed "no closed
  // sales matched" over all four, which turned every one of them into a verdict
  // about the agent. So the reason comes from the backend and the flat sentence
  // is only the fallback.
  if (p.matchedKey === null) {
    const reasons = (p.warnings ?? []).filter(
      (w) => !/^Co-listed and co-sold/.test(w),
    );
    const verdict = reasons.some((w) => /unknown, not absent/i.test(w))
      ? "unknown"
      : reasons.some((w) => /shared office line/i.test(w))
        ? "shared"
        : "empty";
    const headline =
      verdict === "unknown"
        ? "Your closed sales are unknown, not zero."
        : verdict === "shared"
          ? "The phone search matched more than one agent."
          : "No closed sales matched your MLS records.";
    return (
      <Panel>
        <PanelHead
          icon="▤"
          title="Closed sales"
          meta={<StatusChip tone="warn">Unmatched</StatusChip>}
        />
        <div className="border-t border-line/70 px-4 py-4 sm:px-6">
          <p className="max-w-[72ch] text-body font-medium">{headline}</p>
          <p className="mt-1 max-w-[72ch] text-meta leading-relaxed text-muted">
            This is a limit of the lookup, not a verdict about you. Rebuilding the
            profile re-runs the match.
          </p>
          {reasons.length > 0 && (
            <ul className="mt-2.5 space-y-1 border-t border-line/60 pt-2.5 text-meta leading-snug text-muted">
              {reasons.map((w, i) => (
                <li key={i} className="flex gap-2">
                  <span aria-hidden className="text-muted/60">·</span>
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Panel>
    );
  }

  const closed = p.counts ? (p.counts.seller ?? 0) + (p.counts.buyer ?? 0) : null;
  const floored = isFloor(p);
  const recent = p.recentClosings;
  const shown = allOpen ? recent : recent.slice(0, 5);
  const hidden = recent.length - shown.length;

  // Warnings are grouped rather than stacked: the first explains the numbers,
  // the rest are provenance. Only the first is printed outside the disclosure.
  const [primaryWarning, ...restWarnings] = p.warnings ?? [];

  return (
    <Panel id="closed-sales">
      <PanelHead
        icon="▤"
        title="Closed sales"
        description="Matched to your MLS identity, not to your name."
        meta={
          <StatusChip
            tone="muted"
            title="How the closed-sales record was matched to this agent"
          >
            by {p.matchedKey.replace("_", " ")}
          </StatusChip>
        }
        className="border-b border-line/70"
      />

      <div className="px-5 pt-4">
        <div className="grid grid-cols-3 gap-2.5">
          <StatTile
            label="Closed"
            value={closed == null ? "—" : `${num(closed)}${floored ? "+" : ""}`}
            title={
              floored
                ? "A lower bound: at least one side is a sampled figure, not a headline count."
                : undefined
            }
          />
          <StatTile
            label="Median sold"
            value={money(p.stats.medianSoldPrice)}
          />
          <StatTile
            label="Median days"
            value={p.stats.medianDom == null ? "—" : String(p.stats.medianDom)}
            title="Days on market, median across the sampled closings"
          />
        </div>

        {p.stats.priceRange && (
          <div className="mt-2.5 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 rounded-panel border border-line bg-card2/60 px-3 py-2.5">
            <span className="text-eyebrow tracking-[0.12em] text-muted uppercase">
              Price range
            </span>
            <span className="text-meta tabular-nums">
              {money(p.stats.priceRange[0])}
              <span className="px-1 text-muted">–</span>
              {money(p.stats.priceRange[1])}
            </span>
          </div>
        )}
      </div>

      {recent.length > 0 && (
        <div className="px-5 pt-5 pb-2">
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-eyebrow tracking-[0.13em] text-muted uppercase">
              Recent closings
            </h3>
            <span className="text-eyebrow text-muted">newest first</span>
          </div>

          <ul className="mt-1.5 divide-y divide-line/60">
            {shown.map((r, i) => {
              const detail = [
                r.beds != null && `${r.beds} bd`,
                r.baths != null && `${r.baths} ba`,
                r.sqft != null && `${num(r.sqft)} sqft`,
              ]
                .filter(Boolean)
                .join(" · ");
              return (
                <li
                  key={`${r.address}-${i}`}
                  className="flex items-start justify-between gap-3 py-2.5"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-meta font-medium">
                        {r.address}
                      </span>
                      <span className="shrink-0 text-meta text-muted">
                        {[r.city, r.state].filter(Boolean).join(", ")}
                      </span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-eyebrow text-muted">
                      <span
                        className={`rounded px-1 py-px text-eyebrow tracking-wide uppercase ${
                          r.side === "seller"
                            ? "bg-accent/15 text-accentsoft"
                            : "bg-good/10 text-good"
                        }`}
                      >
                        {r.side === "seller" ? "Listed" : "Buyer"}
                      </span>
                      {detail && <span className="tabular-nums">{detail}</span>}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="text-meta tabular-nums">
                      {money(r.soldPrice)}
                    </div>
                    {r.soldDate && (
                      <div className="mt-0.5 text-eyebrow text-muted">
                        {r.soldDate.slice(0, 7)}
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>

          {hidden > 0 && (
            <button
              onClick={() => setAllOpen(true)}
              className="mt-1 min-h-11 w-full rounded-control border border-line/70 py-2 text-meta text-muted transition-colors hover:border-[#3a3a45] hover:text-foreground lg:min-h-9"
            >
              Show {hidden} more closing{hidden === 1 ? "" : "s"}
            </button>
          )}
          {allOpen && recent.length > 5 && (
            <button
              onClick={() => setAllOpen(false)}
              className="mt-1 min-h-11 w-full rounded-control border border-line/70 py-2 text-meta text-muted transition-colors hover:border-[#3a3a45] hover:text-foreground lg:min-h-9"
            >
              Show fewer
            </button>
          )}
        </div>
      )}

      <div className="px-5 pt-2 pb-4">
        {primaryWarning && (
          <p className="border-t border-line/60 pt-2.5 text-eyebrow leading-relaxed text-muted">
            {primaryWarning}
          </p>
        )}
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2">
          {p.stats.sampleSize > 0 && (
            <span className="text-eyebrow text-muted">
              Medians across {p.stats.sampleSize} sampled closings
            </span>
          )}
          {/* The "+" is only visible as a glyph on the tile, so say what it
              means in words too — otherwise a floor reads as a precise total. */}
          {floored && (
            <span className="text-eyebrow text-muted">
              Closed is at least that figure: one side was counted from a sample,
              not a headline total.
            </span>
          )}
          {restWarnings.length > 0 && (
            <Disclosure summary="Notes" meta={`${restWarnings.length}`}>
              <ul className="space-y-1 text-eyebrow leading-relaxed text-muted">
                {restWarnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </Disclosure>
          )}
        </div>
      </div>
    </Panel>
  );
}

/* -------------------------------------------------------------------------- */

function Presence({ s }: { s: NonNullable<AgentPayload["social"]> }) {
  const note = (k: string) => s.notes?.[k];
  const failed = (k: string) => s.failures.some((f) => f.source === k);

  // social.py keeps the handle when only the follower pull fails and records
  // "Couldn't check" as the note. Dropping the note once a handle exists makes
  // an unreadable count look like an account with none.
  const handle = (h: string, followers: number | null, key: string) =>
    `@${h}${
      followers != null
        ? ` · ${num(followers)} followers`
        : note(key)
          ? ` · ${note(key)}`
          : ""
    }`;

  // null = not checked, 0 = genuinely zero. The two must read differently or a
  // blocked scraper looks like an agent with no online presence. A third case
  // sits between them: the source answered but the accounts it found could not
  // be attributed to this agent (social.py writes "Not confirmed — same-named
  // accounts exist…"). Calling that "Not checked" is false; calling it
  // "Not found" would claim an absence the search never established.
  const state = (
    value: string | null,
    key: string,
    fallbackWhy?: string,
  ): "found" | "absent" | "ambiguous" | "unknown" => {
    if (value) return "found";
    const why = note(key) ?? fallbackWhy ?? "Not checked";
    if (/not confirmed|same-named|ambiguous|could not (confirm|attribute)/i.test(why))
      return "ambiguous";
    if (/not found|no active|no (page|profile|account)|none found/i.test(why))
      return "absent";
    return "unknown";
  };

  const rows: Array<{
    key: string;
    label: string;
    value: string | null;
    why?: string;
    href?: string | null;
  }> = [
    {
      key: "website",
      label: "Website",
      value: s.website ? host(s.website) : null,
      // social.py writes this note itself (social.py:608). Prefer it; the
      // failure check is only the fallback. The sources are "website"/
      // "instagram"/"tiktok"/"facebook"/"linkedin"/"ads" — "website_search"
      // never existed and made an unchecked site read as "Not found".
      why:
        note("website") ??
        (failed("website") ? "Couldn't check" : "Not found"),
      href: s.website,
    },
    {
      key: "instagram",
      label: "Instagram",
      value: s.instagramHandle
        ? handle(s.instagramHandle, s.instagramFollowers, "instagram")
        : null,
      why: note("instagram"),
    },
    {
      key: "tiktok",
      label: "TikTok",
      value: s.tiktokHandle
        ? handle(s.tiktokHandle, s.tiktokFollowers, "tiktok")
        : null,
      why: note("tiktok"),
    },
    {
      key: "facebook",
      label: "Facebook",
      value: s.facebookUrl
        ? s.facebookFollowers != null
          ? `${num(s.facebookFollowers)} followers`
          : // A page URL with no count means the follower pull failed. The
            // page itself is established, so name it and let the note ride
            // underneath as a caveat — as LinkedIn does (social.py:1059).
            "Facebook page"
        : null,
      why: note("facebook"),
      href: s.facebookUrl,
    },
    {
      key: "linkedin",
      label: "LinkedIn",
      value: s.linkedinUrl ? "LinkedIn profile" : null,
      why: note("linkedin"),
      href: s.linkedinUrl,
    },
    {
      key: "ads",
      label: "Live ads",
      value:
        s.activeAdCount != null
          ? `${s.activeAdCount} active${s.adLinks.length > 0 ? ` · ${s.adLinks.length} link${s.adLinks.length === 1 ? "" : "s"}` : ""}`
          : null,
      why: note("ads") ?? (failed("ads") ? "Couldn't check" : "Not checked"),
    },
  ];

  const found = rows.filter((r) => r.value).length;

  return (
    <Panel>
      <PanelHead
        icon="◍"
        title="Online presence"
        description="Only accounts matched to you — a namesake is not counted."
        meta={
          <StatusChip tone={found > 0 ? "good" : "muted"}>
            {found}/{rows.length}
          </StatusChip>
        }
        className="border-b border-line/70"
      />

      <ul className="divide-y divide-line/60">
        {rows.map((r) => {
          const tone = state(r.value, r.key, r.why);
          // Several values already spell the note out ("@handle · Couldn't
          // check", or the note used as the value itself); printing it again
          // underneath reads as two separate problems.
          const caveat = r.value ? note(r.key) : undefined;
          const showsCaveat =
            !!caveat &&
            !r.value?.includes(caveat) &&
            /couldn't check|not confirmed|no count/i.test(caveat);

          const row = (
            <>
              <div className="flex items-baseline justify-between gap-3">
                <span className="shrink-0 text-meta text-muted">
                  {r.label}
                </span>
                {r.value ? (
                  <span className="min-w-0 text-right text-meta">
                    {r.href ? (
                      <span className="break-all text-accentsoft underline decoration-accentsoft/30 underline-offset-2">
                        {r.value}
                      </span>
                    ) : (
                      r.value
                    )}
                  </span>
                ) : tone === "ambiguous" ? (
                  <StatusChip tone="muted" title={r.why}>
                    Not confirmed
                  </StatusChip>
                ) : tone === "unknown" ? (
                  <StatusChip tone="warn" title={r.why}>
                    Not checked
                  </StatusChip>
                ) : (
                  <StatusChip tone="muted" title={r.why}>
                    Not found
                  </StatusChip>
                )}
              </div>
              {showsCaveat && (
                <p className="mt-1 text-right text-eyebrow leading-snug text-warn/80">
                  {caveat}
                </p>
              )}
              {!r.value && r.why && tone !== "absent" && (
                <p className="mt-1 text-right text-eyebrow leading-snug text-muted/80">
                  {r.why}
                </p>
              )}
            </>
          );

          // A linked channel is one target for the whole row: a right-aligned
          // URL on its own is a 17 px-tall tap on a phone.
          return (
            <li key={r.label}>
              {r.href ? (
                <a
                  href={r.href}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="flex min-h-11 flex-col justify-center px-4 py-2.5 transition-colors hover:bg-card2/40"
                >
                  {row}
                </a>
              ) : (
                <div className="flex min-h-11 flex-col justify-center px-4 py-2.5">
                  {row}
                </div>
              )}
            </li>
          );
        })}
      </ul>

      <div className="border-t border-line/60 bg-card2/30 px-4 py-3">
        {s.instagramHandle && s.instagramPosts30d != null && (
          <p className="text-eyebrow leading-snug text-muted">
            <span className="text-foreground/80">
              {s.instagramPosts30d}
              {s.instagramPosts30dIsFloor ? "+" : ""}
            </span>{" "}
            Instagram post{s.instagramPosts30d === 1 ? "" : "s"} in the last 30 days
            {s.instagramLastPostAt &&
              ` · last ${new Date(s.instagramLastPostAt).toLocaleDateString()}`}
          </p>
        )}

        {s.failures.length > 0 ? (
          <p className="mt-1.5 text-eyebrow leading-snug text-warn/90">
            {s.failures.length} source{s.failures.length === 1 ? "" : "s"} could not
            be checked — shown as “Not checked”, never as “none”.
          </p>
        ) : (
          <p className="text-eyebrow leading-snug text-muted">
            Every source answered.
          </p>
        )}
        {rows.some((r) => !r.value && state(r.value, r.key, r.why) === "ambiguous") && (
          <p className="mt-1.5 text-eyebrow leading-snug text-muted/80">
            “Not confirmed” means the source answered but only found accounts it
            could not prove are yours — also not the same as having none.
          </p>
        )}
      </div>
    </Panel>
  );
}
