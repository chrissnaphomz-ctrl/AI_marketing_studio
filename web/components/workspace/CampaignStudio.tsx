"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "@/lib/api";
import { useWorkspace } from "./WorkspaceProvider";
import { CAMPAIGN_CSS } from "./campaignStyles";
import type { Campaign, CampaignBrief, CreativeAsset } from "@/lib/workspace-types";

/**
 * Campaign studio.
 *
 * A campaign is a brief plus a set of generated assets. Everything on this page
 * is read from `useWorkspace()` or from `/api/workspace/campaigns/{id}/preview`,
 * which returns the server's own validation and channel plan. A property without
 * a price prints "not recorded"; a channel with no template is labelled, never
 * faked.
 *
 * Generation is a background job announced by `POST /campaigns/generate` and
 * polled through the existing `GET /api/jobs/{id}` every two seconds. The job id
 * is mirrored into `localStorage`, so a reload reattaches to the same run. Each
 * asset is saved the moment the server writes it, which is why a partly built
 * campaign still shows the pieces that succeeded, and retrying rebuilds exactly
 * one of them.
 */

type Issue = { level: "error" | "warning"; field: string; message: string };

type Planned = {
  channel: string;
  label: string;
  kind: string;
  template: string;
  ratio: string | null;
  status: string;
  assetId: string | null;
};

type Preview = {
  campaign: Campaign;
  issues: Issue[];
  assets: CreativeAsset[];
  planned: Planned[];
  brief: CampaignBrief;
  schedule: Array<{ day: number; channel: string; note: string }>;
  facts: Record<string, unknown> | null;
  brand: { name?: string; primary?: string; secondary?: string; accent?: string } | null;
  exportUrl: string;
};

type JobPayload = {
  status: "queued" | "running" | "done" | "failed";
  error: string | null;
  result: {
    stage?: string;
    progress?: number;
    status?: string;
    failed?: string[];
    aiError?: string | null;
    ai?: { model?: string; applied?: number } | null;
  } | null;
};

const CHANNEL_OPTIONS = [
  { id: "instagram", label: "Instagram" },
  { id: "facebook", label: "Facebook" },
  { id: "linkedin", label: "LinkedIn" },
  { id: "story", label: "Story" },
  { id: "carousel", label: "Carousel" },
  { id: "email", label: "Email" },
  { id: "print", label: "Print flyer" },
  { id: "website", label: "Website section" },
  { id: "presentation", label: "Presentation" },
  { id: "video", label: "Video" },
];

const CHANNEL_LABEL = Object.fromEntries(CHANNEL_OPTIONS.map((c) => [c.id, c.label]));

const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  generating: "Generating",
  partial: "Partly built",
  ready: "Ready",
  failed: "Stopped",
  stale: "Out of date",
};

const KIND_LABEL: Record<string, string> = {
  design: "Design",
  image: "Image",
  video: "Video",
  copy: "Copy",
  website: "Website",
  print: "Print",
  presentation: "Presentation",
};

const JOB_KEY = "ws.campaign.job";
const JOB_CAMPAIGN_KEY = "ws.campaign.job.campaign";

function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return "";
  const seconds = Math.round((Date.now() - at) / 1000);
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return new Date(at).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function newCampaignId(): string {
  return `camp-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

function emptyBrief(): CampaignBrief {
  return {
    message: "",
    headline: "",
    sellingPoints: [],
    concept: "",
    schedule: [],
    requirements: [],
  };
}

function factParts(facts: Record<string, unknown> | null): string[] {
  if (!facts) return [];
  const parts: string[] = [];
  const beds = facts.beds as number | null | undefined;
  const baths = facts.baths as number | null | undefined;
  const sqft = facts.sqft as number | null | undefined;
  const price = facts.price as number | null | undefined;
  if (beds !== null && beds !== undefined) parts.push(`${beds} bed`);
  if (baths !== null && baths !== undefined) parts.push(`${baths} bath`);
  if (sqft !== null && sqft !== undefined) parts.push(`${Number(sqft).toLocaleString()} sq ft`);
  if (price !== null && price !== undefined) parts.push(`$${Number(price).toLocaleString()}`);
  return parts;
}

export function CampaignStudio() {
  const { state, loading, mode, refresh, save, remove, activePropertyId, setActivePropertyId } =
    useWorkspace();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [job, setJob] = useState<{ id: string; campaignId: string } | null>(null);
  const [progress, setProgress] = useState<{ stage?: string; progress?: number }>({});
  const [retrying, setRetrying] = useState<Record<string, string>>({});
  const [rebranding, setRebranding] = useState(false);
  const [openAsset, setOpenAsset] = useState<string | null>(null);

  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // The unsaved edit. Null means "mirror whatever the workspace holds".
  const [draftEdit, setDraft] = useState<Campaign | null>(null);
  const [saving, setSaving] = useState(false);

  const campaigns = useMemo(
    () => [...state.campaigns].sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1)),
    [state.campaigns],
  );
  const selected = campaigns.find((item) => item.id === selectedId) ?? campaigns[0] ?? null;
  const activeProperty =
    state.properties.find((item) => item.id === activePropertyId) ?? state.properties[0] ?? null;

  // Deriving the form from the saved record means there is no sync effect and
  // no stale copy: a refresh that lands while the person is typing shows up the
  // moment they save or switch campaigns.
  const form = draftEdit && draftEdit.id === selected?.id ? draftEdit : selected;
  const dirty = Boolean(draftEdit && selected && draftEdit.id === selected.id);

  const loadPreview = useCallback(
    async (id: string) => {
      try {
        const data = await request<Preview>(
          `/api/workspace/campaigns/${id}/preview?mode=${mode}`,
        );
        setPreview(data);
      } catch (err) {
        setPreview(null);
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [mode],
  );

  useEffect(() => {
    const id = selected?.id;
    if (!id) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) return loadPreview(id);
    });
    return () => {
      cancelled = true;
    };
  }, [selected?.id, loadPreview, state.campaigns]);

  // --- job polling -------------------------------------------------------

  const poll = useCallback(
    (jobId: string, campaignId: string) => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
      const tick = async () => {
        try {
          const result = await request<JobPayload>(`/api/jobs/${jobId}`);
          setProgress(result.result ?? {});
          if (result.status === "done" || result.status === "failed") {
            window.localStorage.removeItem(JOB_KEY);
            window.localStorage.removeItem(JOB_CAMPAIGN_KEY);
            setJob(null);
            await refresh();
            await loadPreview(campaignId);
            const failed = result.result?.failed ?? [];
            if (result.status === "failed") {
              setError(result.error || "The generation job stopped before it finished.");
            } else if (failed.length) {
              setNotice(
                `Most pieces built. These need a retry: ${failed.join("; ")}.`,
              );
            } else {
              setNotice("Generation finished. Every piece is saved in this workspace.");
            }
            if (result.result?.aiError) setNotice(result.result.aiError);
            return;
          }
          pollTimer.current = setTimeout(tick, 2000);
        } catch {
          // A single failed poll says nothing about the job; keep polling.
          pollTimer.current = setTimeout(tick, 3000);
        }
      };
      void tick();
    },
    [loadPreview, refresh],
  );

  useEffect(() => {
    // Reading storage is deferred a turn so hydration renders the server's empty
    // state first; reattaching to a running job is what a reload means.
    let cancelled = false;
    const reattach = async () => {
      await Promise.resolve();
      if (cancelled) return;
      const stored = window.localStorage.getItem(JOB_KEY);
      const campaignId = window.localStorage.getItem(JOB_CAMPAIGN_KEY);
      if (!stored || !campaignId) return;
      setJob({ id: stored, campaignId });
      setSelectedId(campaignId);
      poll(stored, campaignId);
    };
    void reattach();
    return () => {
      cancelled = true;
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- editing -----------------------------------------------------------

  function patchForm(patch: Partial<Campaign>) {
    setDraft((current) => {
      const base = current ?? selected;
      return base ? { ...base, ...patch } : null;
    });
    setNotice(null);
  }

  function patchBrief(patch: Partial<CampaignBrief>) {
    setDraft((current) => {
      const base = current ?? selected;
      return base ? { ...base, brief: { ...base.brief, ...patch } } : null;
    });
  }

  async function saveForm() {
    if (!form) return;
    setSaving(true);
    setError(null);
    try {
      const saved = (await save("campaigns", {
        ...form,
        updatedAt: new Date().toISOString(),
      })) as Campaign;
      setDraft(null);
      setSelectedId(saved.id);
      await loadPreview(saved.id);
      setNotice("Campaign saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  async function createCampaign() {
    const property = activeProperty ?? state.properties[0] ?? null;
    const brand =
      state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0];
    const record: Campaign = {
      id: newCampaignId(),
      name: property ? `${property.city || property.address} launch` : "New campaign",
      agentId: state.agent?.id ?? null,
      propertyId: property?.id ?? null,
      brandKitId: brand?.id ?? "",
      objective: "",
      direction: "",
      language: "en",
      channels: ["instagram", "facebook", "email"],
      duration: 14,
      cta: "Book a private walkthrough",
      brief: emptyBrief(),
      status: "draft",
      assetIds: [],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      isDemo: mode === "demo",
    };
    setError(null);
    try {
      const saved = (await save("campaigns", record)) as Campaign;
      setDraft(null);
      setSelectedId(saved.id);
      await loadPreview(saved.id);
      setNotice("New draft ready. Write the objective, then generate.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function deleteCampaign() {
    if (!selected) return;
    if (
      !window.confirm(
        `Delete “${selected.name}”? Its generated pieces stay in the asset library.`,
      )
    )
      return;
    try {
      await remove("campaigns", selected.id);
      setSelectedId(null);
      setDraft(null);
      setPreview(null);
      setNotice("Campaign deleted. Its assets remain in the library.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  // --- generation ---------------------------------------------------------

  async function generate(options: { video: boolean; ai: boolean }) {
    if (!selected) return;
    setError(null);
    setNotice(null);
    setProgress({ stage: "Starting", progress: 0 });
    try {
      if (dirty) await saveForm();
      const started = await request<{
        jobId: string;
        aiEnabled: boolean;
        aiNotice?: string;
      }>(`/api/workspace/campaigns/generate?mode=${mode}`, {
        method: "POST",
        body: JSON.stringify({
          campaignId: selected.id,
          renderVideo: options.video,
          useAI: options.ai,
        }),
      });
      window.localStorage.setItem(JOB_KEY, started.jobId);
      window.localStorage.setItem(JOB_CAMPAIGN_KEY, selected.id);
      setJob({ id: started.jobId, campaignId: selected.id });
      if (started.aiNotice) setNotice(started.aiNotice);
      poll(started.jobId, selected.id);
    } catch (err) {
      setProgress({});
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function retry(asset: CreativeAsset) {
    if (!selected) return;
    setError(null);
    try {
      const started = await request<{ jobId: string }>(
        `/api/workspace/campaigns/${selected.id}/assets/${asset.id}/retry?mode=${mode}`,
        { method: "POST" },
      );
      setRetrying((current) => ({ ...current, [asset.id]: started.jobId }));
      // The retry is its own job with the same polling shape.
      const check = async (): Promise<void> => {
        const result = await request<JobPayload>(`/api/jobs/${started.jobId}`);
        if (result.status === "done" || result.status === "failed") {
          setRetrying((current) => {
            const next = { ...current };
            delete next[asset.id];
            return next;
          });
          await refresh();
          await loadPreview(selected.id);
          if (result.status === "failed")
            setError(result.error || "That piece could not be rebuilt.");
          return;
        }
        setTimeout(() => void check(), 1500);
      };
      void check();
    } catch (err) {
      setRetrying((current) => {
        const next = { ...current };
        delete next[asset.id];
        return next;
      });
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function rebrand(brandKitId: string) {
    if (!selected) return;
    setRebranding(true);
    setError(null);
    try {
      const result = await request<{
        updated: string[];
        kept: string[];
        stale: string[];
        note: string;
      }>(`/api/workspace/campaigns/${selected.id}/rebrand?mode=${mode}`, {
        method: "POST",
        body: JSON.stringify({ brandKitId }),
      });
      await refresh();
      await loadPreview(selected.id);
      const summary = [
        result.updated.length ? `${result.updated.length} rebuilt` : "",
        result.kept.length ? `${result.kept.length} already current` : "",
        result.stale.length ? `${result.stale.length} kept as edited and marked out of date` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      setNotice(summary ? `Rebrand: ${summary}. ${result.note}`.trim() : "Nothing needed rebuilding.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRebranding(false);
    }
  }

  // --- render ------------------------------------------------------------

  if (loading) {
    return (
      <div className="ws-camp">
        <p className="ws-note" role="status">
          Opening campaigns…
        </p>
      </div>
    );
  }

  const busy = job !== null;
  const issues = preview?.issues ?? [];
  const errors = issues.filter((issue) => issue.level === "error");
  const warnings = issues.filter((issue) => issue.level === "warning");
  const assets = preview?.assets ?? [];
  const generated = assets.filter(
    (asset) => (asset.metadata as { engine?: string } | undefined)?.engine === "campaign",
  );
  const library = assets.filter(
    (asset) => (asset.metadata as { engine?: string } | undefined)?.engine !== "campaign",
  );

  return (
    <div className="ws-camp">
      <style>{CAMPAIGN_CSS}</style>
      <header className="ws-dash-head">
        <p className="ws-overline">
          {mode === "demo" ? "Demo workspace · fictional data" : "Campaigns"}
        </p>
        <h1>
          Build one campaign, <em>ship every channel.</em>
        </h1>
        <p className="ws-dash-lede">
          A campaign is a brief plus the pieces you need. Generated copy and artwork are
          saved as assets you can reuse anywhere; nothing is published by this app, and a
          demo run is template output, not a model call.
        </p>
      </header>

      {error && (
        <div className="ws-note ws-note-warn" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="ws-note" role="status">
          {notice}
        </div>
      )}

      <div className="ws-camp-layout">
        {/* -------------------------------------------------- campaign list */}
        <aside className="ws-camp-list" aria-label="Campaigns">
          <div className="ws-camp-list-head">
            <span className="ws-overline">Campaigns</span>
            <button type="button" className="ws-btn-quiet" onClick={() => void createCampaign()}>
              New campaign
            </button>
          </div>
          {campaigns.length === 0 ? (
            <p className="ws-note">
              No campaigns yet. Create one from{" "}
              {activeProperty ? <strong>{activeProperty.address}</strong> : "a saved property"}.
            </p>
          ) : (
            <ul>
              {campaigns.map((campaign) => (
                <li key={campaign.id}>
                  <button
                    type="button"
                    aria-current={selected?.id === campaign.id ? "true" : undefined}
                    className="ws-camp-item"
                    onClick={() => {
                      setSelectedId(campaign.id);
                      setNotice(null);
                      setError(null);
                    }}
                  >
                    <span className="ws-camp-item-name">{campaign.name}</span>
                    <span className="ws-camp-item-meta">
                      <span data-status={campaign.status}>{STATUS_LABEL[campaign.status]}</span>
                      <span>{campaign.channels.length} channels</span>
                      <span>{timeAgo(campaign.updatedAt)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        {/* ------------------------------------------------------ the editor */}
        <div className="ws-camp-main">
          {!form ? (
            <section className="ws-note">
              <p>Choose a campaign on the left, or create a new one.</p>
            </section>
          ) : (
            <>
              <section className="ws-section ws-camp-brief" aria-labelledby="ws-brief-heading">
                <div className="ws-section-head">
                  <h2 id="ws-brief-heading">The brief</h2>
                  <span className="ws-camp-status" data-status={form.status}>
                    {STATUS_LABEL[form.status]}
                  </span>
                </div>

                <div className="ws-camp-grid">
                  <label className="ws-camp-field">
                    <span>Campaign name</span>
                    <input
                      value={form.name}
                      onChange={(event) => patchForm({ name: event.target.value })}
                      maxLength={160}
                    />
                  </label>
                  <label className="ws-camp-field">
                    <span>Property</span>
                    <select
                      value={form.propertyId ?? ""}
                      onChange={(event) => {
                        patchForm({ propertyId: event.target.value || null });
                        setActivePropertyId(event.target.value || null);
                      }}
                    >
                      <option value="">Choose a property</option>
                      {state.properties.map((property) => (
                        <option key={property.id} value={property.id}>
                          {property.address || property.city || property.id}
                          {property.isDemo ? " (demo)" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="ws-camp-field ws-camp-wide">
                    <span>Objective — what should happen?</span>
                    <input
                      value={form.objective}
                      onChange={(event) => patchForm({ objective: event.target.value })}
                      maxLength={500}
                      placeholder="Fill the first weekend of private showings."
                    />
                  </label>
                  <label className="ws-camp-field ws-camp-wide">
                    <span>Direction — how should it feel?</span>
                    <input
                      value={form.direction}
                      onChange={(event) => patchForm({ direction: event.target.value })}
                      maxLength={300}
                      placeholder="Calm and editorial. Describe the home, not the street."
                    />
                  </label>
                  <label className="ws-camp-field">
                    <span>Language</span>
                    <select
                      value={form.language}
                      onChange={(event) =>
                        patchForm({ language: event.target.value === "es" ? "es" : "en" })
                      }
                    >
                      <option value="en">English</option>
                      <option value="es">Español</option>
                    </select>
                  </label>
                  <label className="ws-camp-field">
                    <span>Duration (days)</span>
                    <input
                      type="number"
                      min={1}
                      max={365}
                      value={form.duration}
                      onChange={(event) =>
                        patchForm({ duration: Number(event.target.value) || 1 })
                      }
                    />
                  </label>
                  <label className="ws-camp-field ws-camp-wide">
                    <span>Call to action</span>
                    <input
                      value={form.cta}
                      onChange={(event) => patchForm({ cta: event.target.value })}
                      maxLength={300}
                      placeholder="Book a private walkthrough"
                    />
                  </label>
                </div>

                <fieldset className="ws-camp-channels">
                  <legend>Channels this campaign produces</legend>
                  <div className="ws-camp-chips">
                    {CHANNEL_OPTIONS.map((option) => {
                      const checked = form.channels.includes(option.id);
                      return (
                        <label key={option.id} data-checked={checked ? "true" : "false"}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              patchForm({
                                channels: checked
                                  ? form.channels.filter((item) => item !== option.id)
                                  : [...form.channels, option.id],
                              })
                            }
                          />
                          <span>{option.label}</span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>

                <details className="ws-camp-details">
                  <summary>Headline, message and selling points</summary>
                  <div className="ws-camp-grid">
                    <label className="ws-camp-field ws-camp-wide">
                      <span>Headline (left blank, one is built from the facts)</span>
                      <input
                        value={form.brief.headline}
                        onChange={(event) => patchBrief({ headline: event.target.value })}
                        maxLength={200}
                      />
                    </label>
                    <label className="ws-camp-field ws-camp-wide">
                      <span>Message</span>
                      <textarea
                        value={form.brief.message}
                        rows={3}
                        onChange={(event) => patchBrief({ message: event.target.value })}
                      />
                    </label>
                    <label className="ws-camp-field ws-camp-wide">
                      <span>Selling points (one per line)</span>
                      <textarea
                        value={form.brief.sellingPoints.join("\n")}
                        rows={3}
                        onChange={(event) =>
                          patchBrief({
                            sellingPoints: event.target.value
                              .split("\n")
                              .map((line) => line.trim())
                              .filter(Boolean),
                          })
                        }
                      />
                    </label>
                  </div>
                </details>

                <div className="ws-camp-actions">
                  <button
                    type="button"
                    className="ws-btn-primary"
                    disabled={saving}
                    onClick={() => void saveForm()}
                  >
                    {saving ? "Saving…" : dirty ? "Save brief" : "Saved"}
                  </button>
                  <button
                    type="button"
                    className="ws-btn-quiet"
                    disabled={busy || errors.length > 0 || saving}
                    onClick={() => void generate({ video: false, ai: false })}
                  >
                    {busy ? "Generating…" : "Generate template assets"}
                  </button>
                  <button
                    type="button"
                    className="ws-btn-quiet"
                    disabled={busy || errors.length > 0 || mode === "demo" || saving}
                    title={
                      mode === "demo"
                        ? "Demo mode never calls the model."
                        : "Uses the gateway twice: one draft, one fair-housing audit."
                    }
                    onClick={() => void generate({ video: false, ai: true })}
                  >
                    Generate with AI copy
                  </button>
                  <a
                    className="ws-btn-quiet"
                    href={preview?.exportUrl}
                    aria-disabled={!generated.some((asset) => asset.status === "ready")}
                    onClick={(event) => {
                      if (!generated.some((asset) => asset.status === "ready")) {
                        event.preventDefault();
                        setNotice("Generate at least one piece before exporting.");
                      }
                    }}
                  >
                    Download ZIP
                  </a>
                  <button
                    type="button"
                    className="ws-btn-quiet ws-btn-danger"
                    onClick={() => void deleteCampaign()}
                  >
                    Delete
                  </button>
                </div>

                {busy && (
                  <div className="ws-camp-progress" role="status">
                    <div
                      className="ws-camp-bar"
                      aria-hidden
                      style={{ width: `${Math.round((progress.progress ?? 0) * 100)}%` }}
                    />
                    <span>
                      {progress.stage || "Working"} ·{" "}
                      {Math.round((progress.progress ?? 0) * 100)}%
                    </span>
                  </div>
                )}
              </section>

              {(errors.length > 0 || warnings.length > 0) && (
                <section className="ws-section" aria-labelledby="ws-checks-heading">
                  <div className="ws-section-head">
                    <h2 id="ws-checks-heading">Before you generate</h2>
                    <p>
                      {errors.length} blocking · {warnings.length} to review
                    </p>
                  </div>
                  <ul className="ws-camp-issues">
                    {[...errors, ...warnings].map((issue, index) => (
                      <li key={`${issue.field}-${index}`} data-level={issue.level}>
                        <strong>{issue.level === "error" ? "Blocker" : "Review"}</strong>
                        <span>{issue.message}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section className="ws-section" aria-labelledby="ws-plan-heading">
                <div className="ws-section-head">
                  <h2 id="ws-plan-heading">The plan</h2>
                  <p>{factParts(preview?.facts ?? null).join(" · ") || "No facts recorded"}</p>
                </div>

                <div className="ws-camp-plan">
                  <div>
                    <p className="ws-overline">Message</p>
                    <p>{preview?.brief.message || form.brief.message || "Generated from the property facts."}</p>
                    {(preview?.brief.sellingPoints ?? form.brief.sellingPoints).length > 0 && (
                      <ul className="ws-camp-points">
                        {(preview?.brief.sellingPoints ?? form.brief.sellingPoints).map((point) => (
                          <li key={point}>{point}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div>
                    <p className="ws-overline">Touchpoints</p>
                    {(preview?.schedule ?? []).length === 0 ? (
                      <p className="ws-note">The schedule is generated with the brief.</p>
                    ) : (
                      <ol className="ws-camp-schedule">
                        {(preview?.schedule ?? []).map((entry) => (
                          <li key={`${entry.day}-${entry.channel}`}>
                            <strong>Day {entry.day}</strong>
                            <span>{CHANNEL_LABEL[entry.channel] ?? entry.channel}</span>
                            <span>{entry.note}</span>
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                </div>
              </section>

              <section className="ws-section" aria-labelledby="ws-assets-heading">
                <div className="ws-section-head">
                  <h2 id="ws-assets-heading">Pieces</h2>
                  <span className="ws-camp-meta">
                    {generated.length} saved · {preview?.planned.length ?? 0} planned
                  </span>
                </div>

                <div className="ws-camp-assets">
                  {(preview?.planned ?? []).map((planned) => {
                    const asset = generated.find(
                      (item) => (item.metadata as { channel?: string }).channel === planned.channel,
                    );
                    const isRetrying = asset && retrying[asset.id];
                    const metadata = (asset?.metadata ?? {}) as {
                      disclosure?: string;
                      template?: string;
                      generator?: string;
                      error?: string;
                    };
                    return (
                      <article key={planned.channel} className="ws-camp-card">
                        <div className="ws-camp-card-media" aria-hidden>
                          {asset?.thumbnailUrl ? (
                            /* eslint-disable-next-line @next/next/no-img-element */
                            <img src={asset.thumbnailUrl} alt="" />
                          ) : (
                            <span className="ws-camp-card-empty">
                              {planned.ratio ?? "text"}
                            </span>
                          )}
                        </div>
                        <div className="ws-camp-card-body">
                          <div className="ws-camp-card-head">
                            <strong>{planned.label}</strong>
                            <span data-status={asset?.status ?? "planned"}>
                              {asset ? STATUS_LABEL[asset.status] ?? asset.status : "Planned"}
                            </span>
                          </div>
                          <p className="ws-camp-card-meta">
                            {KIND_LABEL[planned.kind] ?? planned.kind}
                            {planned.ratio ? ` · ${planned.ratio}` : ""}
                            {metadata.generator === "ai" ? " · AI copy, audited" : ""}
                          </p>
                          {metadata.error && (
                            <p className="ws-camp-card-error">{metadata.error}</p>
                          )}
                          <div className="ws-camp-card-actions">
                            {asset?.url && (
                              <button
                                type="button"
                                className="ws-btn-quiet"
                                onClick={() =>
                                  setOpenAsset((current) =>
                                    current === asset.id ? null : asset.id,
                                  )
                                }
                              >
                                {openAsset === asset.id ? "Hide preview" : "Preview"}
                              </button>
                            )}
                            {asset?.kind === "video" && asset.url && (
                              <a className="ws-btn-quiet" href={asset.url} target="_blank" rel="noreferrer">
                                Play MP4
                              </a>
                            )}
                            {asset && (
                              <button
                                type="button"
                                className="ws-btn-quiet"
                                disabled={Boolean(isRetrying)}
                                onClick={() => void retry(asset)}
                              >
                                {isRetrying ? "Rebuilding…" : "Rebuild this"}
                              </button>
                            )}
                          </div>
                        </div>
                        {asset && openAsset === asset.id && asset.url && (
                          <div className="ws-camp-frame">
                            <iframe
                              title={`${planned.label} preview`}
                              src={asset.url}
                              sandbox="allow-same-origin"
                              loading="lazy"
                            />
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>

                {library.length > 0 && (
                  <>
                    <p className="ws-note" style={{ marginTop: 18 }}>
                      Also attached to this campaign from the asset library:
                    </p>
                    <ul className="ws-camp-library">
                      {library.map((asset) => (
                        <li key={asset.id}>
                          <strong>{asset.name}</strong>
                          <span>{(asset.metadata as { disclosure?: string }).disclosure ?? ""}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </section>

              <section className="ws-section" aria-labelledby="ws-rebrand-heading">
                <div className="ws-section-head">
                  <h2 id="ws-rebrand-heading">Brand</h2>
                  <p>
                    {state.brandKits.find((kit) => kit.id === form.brandKitId)?.name ??
                      "No brand kit attached"}
                  </p>
                </div>
                <p className="ws-note">
                  Rebranding rebuilds pieces nobody edited. Anything you rewrote, or that the
                  model wrote, is kept exactly as it is and marked out of date so you can
                  decide.
                </p>
                <div className="ws-camp-brand-actions">
                  {state.brandKits.map((kit) => (
                    <button
                      key={kit.id}
                      type="button"
                      className="ws-btn-quiet"
                      disabled={rebranding || busy || kit.id === form.brandKitId}
                      onClick={() => void rebrand(kit.id)}
                    >
                      <span
                        aria-hidden
                        className="ws-camp-swatch"
                        style={{ background: kit.primary }}
                      />
                      Rebrand in {kit.name}
                    </button>
                  ))}
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
