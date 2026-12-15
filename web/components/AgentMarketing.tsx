"use client";

import { useEffect, useRef, useState } from "react";
import { request as apiRequest } from "@/lib/api";
import { Panel, PanelHead, StatusChip } from "./ui";

type Marketing = { html: string };

async function request<T>(url: string, body?: object): Promise<T> {
  return apiRequest<T>(url, body ? { method: "POST", body: JSON.stringify(body) } : undefined);
}

/**
 * The payoff of the whole page: the two documents the agent can actually use.
 * It sits below the evidence that backs them, which is the honest order -- the
 * copy is generated from the data above, so the data is read first.
 */
export function AgentMarketing({ agentId }: { agentId: string }) {
  const [content, setContent] = useState<Marketing | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const active = useRef(true);
  const base = `/api/agents/${encodeURIComponent(agentId)}/marketing`;

  useEffect(() => {
    active.current = true;
    async function load() {
      try {
        const data = await request<{ marketing: Marketing | null; jobId: string | null }>(base);
        if (!active.current) return;
        setContent(data.marketing);
        if (data.jobId) watch(data.jobId);
      } catch (exc) {
        if (active.current) setError(exc instanceof Error ? exc.message : String(exc));
      }
    }
    void load();
    return () => { active.current = false; if (timer.current) clearTimeout(timer.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agentId]);

  function watch(jobId: string) {
    setRunning(true);
    async function poll() {
      try {
        const job = await request<{ status: string; error?: string }>(`/api/jobs/${encodeURIComponent(jobId)}`);
        if (!active.current) return;
        if (job.status === "failed") throw new Error(job.error || "Generation failed. Please try again.");
        if (job.status === "done") {
          const data = await request<{ marketing: Marketing | null }>(base);
          if (!active.current) return;
          setContent(data.marketing); setRunning(false); return;
        }
        timer.current = setTimeout(poll, 2000);
      } catch (exc) {
        if (active.current) { setError(exc instanceof Error ? exc.message : String(exc)); setRunning(false); }
      }
    }
    void poll();
  }

  async function generate() {
    setError(null); setRunning(true);
    try {
      const result = await request<{ jobId: string | null }>(base, { refresh: !!content });
      if (result.jobId) watch(result.jobId);
      else {
        const data = await request<{ marketing: Marketing | null }>(base);
        setContent(data.marketing); setRunning(false);
      }
    } catch (exc) { setError(exc instanceof Error ? exc.message : String(exc)); setRunning(false); }
  }

  const documents = [
    {
      id: "portfolio",
      title: "Portfolio website",
      description: "Your introduction, services, selected closed sales and direct contact links.",
      icon: "◫",
    },
    {
      id: "strategy",
      title: "Marketing strategy",
      description: "Prioritized actions, weekly deliverables, content briefs and a measurement checklist.",
      icon: "◈",
    },
  ] as const;

  return (
    <Panel id="next-step">
      <PanelHead
        title="Your next step"
        description="Two documents built from everything above. Nothing is published automatically."
        meta={
          <button
            className="btn btn-primary h-9 px-4 text-xs"
            disabled={running}
            onClick={generate}
          >
            {running ? "Generating…" : content ? "Regenerate both" : "Generate both"}
          </button>
        }
        className="border-b border-line/70"
      />

      {error && (
        <p role="alert" className="px-5 py-3 text-[12.5px] text-warn">
          {error}
        </p>
      )}

      {running && (
        <div className="px-5 py-4" role="status" aria-live="polite">
          <p className="text-[13px] text-muted">
            Creating your website and tailored strategy. You can leave this page
            and come back.
          </p>
          <div className="mt-3 space-y-2" aria-hidden>
            <div className="shimmer h-3 w-full rounded" />
            <div className="shimmer h-3 w-1/2 rounded" />
          </div>
        </div>
      )}

      {!content && !running && !error && (
        <p className="px-5 py-4 text-[12.5px] leading-relaxed text-muted">
          Uses your saved profile, public record and social presence. Runs in the
          background — a few minutes at most.
        </p>
      )}

      {content && (
        <div className="grid gap-3 p-4 sm:grid-cols-2 sm:p-5">
          {documents.map((doc) => (
            <article
              key={doc.id}
              className="group flex flex-col rounded-xl border border-line bg-card2/40 p-4 transition-colors hover:border-[#3a3a45]"
            >
              <div className="flex items-center gap-2">
                <span aria-hidden className="text-[13px] text-accentsoft/80">
                  {doc.icon}
                </span>
                <h3 className="text-[13px] font-semibold">{doc.title}</h3>
              </div>
              <p className="mt-1.5 flex-1 text-[11.5px] leading-relaxed text-muted">
                {doc.description}
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <a
                  href={`${base}/${doc.id}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn btn-primary h-8 px-3 text-[11px]"
                >
                  Open page ↗
                </a>
                <a
                  href={`${base}/${doc.id}?download=true`}
                  download={`${doc.id}.html`}
                  className="btn btn-ghost h-8 px-3 text-[11px]"
                >
                  Download HTML
                </a>
              </div>
            </article>
          ))}
          <p className="flex items-start gap-2 text-[10.5px] leading-relaxed text-muted sm:col-span-2">
            <StatusChip tone="warn">Draft</StatusChip>
            <span className="pt-px">
              Review facts and required disclosures before publishing. Each
              download opens on its own in a browser.
            </span>
          </p>
        </div>
      )}
    </Panel>
  );
}
