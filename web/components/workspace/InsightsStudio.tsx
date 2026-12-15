"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { useWorkspace } from "./WorkspaceProvider";
import { workspaceRequest } from "@/lib/workspace-api";
import type { AgentPayload } from "@/lib/types";
import type { WorkspaceState } from "@/lib/workspace-types";
import {
  computeBudget,
  coverageOf,
  newId,
  todayISO,
  type EvidenceState,
} from "@/lib/workspace-planning";

/**
 * Insights.
 *
 * Three panels, one rule: nothing here invents a number.
 *
 * 1. Evidence — a fixed checklist over what the workspace actually holds and,
 *    in live mode, over the confirmed agent profile the profile page already
 *    read. Each check is available, confirmably absent, or unchecked; every
 *    one cites where it came from. The coverage score is printed with its
 *    equation and unchecked evidence is excluded from it, never treated as a
 *    zero or as an absence.
 *
 * 2. Competitors — a comparison over observations a person entered by hand
 *    from a source they link. There is no scraping and no estimate. A pair
 *    with a missing side is reported as not comparable.
 *
 * 3. Budget — a hypothetical CPM/CTR/conversion calculator whose equation is
 *    printed line by line. It is arithmetic over the numbers typed in; it is
 *    not a forecast, and the panel says so.
 */

type Evidence = {
  id: string;
  label: string;
  state: EvidenceState;
  detail: string;
  citation: { label: string; url?: string };
};

type CompetitorRecord = {
  id: string;
  name: string;
  channel: string;
  followers: number | null;
  postsLast30d: number | null;
  note: string;
  sourceUrl: string;
  observedAt: string;
  confirmedByHand: boolean;
  updatedAt: string;
};

type ScenarioRecord = {
  id: string;
  name: string;
  budget: number | null;
  cpm: number | null;
  ctr: number | null;
  conversionRate: number | null;
  showRate: number | null;
  note: string;
  hypothetical: boolean;
  updatedAt: string;
};

type InsightsPayload = {
  competitors: CompetitorRecord[];
  scenarios: ScenarioRecord[];
};

/** `null` is "not checked" and prints as a dash with a reason, never a zero. */
function fact(value: number | null | undefined, suffix = ""): string {
  return value === null || value === undefined ? "—" : `${value.toLocaleString()}${suffix}`;
}

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function percent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function socialState(social: AgentPayload["social"], key: string): { state: EvidenceState; detail: string } {
  if (!social) return { state: "unchecked", detail: "Profile presence was never fetched." };
  const value = (social as unknown as Record<string, unknown>)[key];
  const note = social.notes?.[key] ?? "";
  if (value !== null && value !== undefined && value !== "") {
    return { state: "available", detail: String(value) };
  }
  if (/^not found/i.test(note)) return { state: "absent", detail: note || "Checked; nothing found." };
  if (/^not searched/i.test(note)) return { state: "unchecked", detail: note };
  if (/couldn.?t check/i.test(note)) return { state: "unchecked", detail: note };
  return { state: "unchecked", detail: note || "Not checked." };
}

function socialNumber(social: AgentPayload["social"], key: string): number | null {
  if (!social) return null;
  const value = (social as unknown as Record<string, unknown>)[key];
  return typeof value === "number" ? value : null;
}

function buildEvidence(state: WorkspaceState, agent: AgentPayload | null, mode: "live" | "demo"): Evidence[] {
  const items: Evidence[] = [];
  const kit = state.brandKits.find((item) => item.id === state.activeBrandKitId) ?? state.brandKits[0] ?? null;
  const property = state.properties[0] ?? null;
  const campaign = state.campaigns[0] ?? null;
  const readyAssets = state.assets.filter((asset) => asset.status === "ready");

  items.push(
    kit
      ? {
          id: "brand",
          label: "Brand kit",
          state: "available",
          detail: `${kit.name} · palette ${kit.primary} / ${kit.secondary} / ${kit.accent}, fonts ${kit.headingFont.split(",")[0]} + ${kit.bodyFont.split(",")[0]}`,
          citation: { label: `Workspace brand kit`, url: `/workspace/brand${mode === "demo" ? "?mode=demo" : ""}` },
        }
      : {
          id: "brand",
          label: "Brand kit",
          state: "absent",
          detail: "No brand kit is stored yet; designs and copy have no colour or type system to follow.",
          citation: { label: "Workspace brand studio" },
        },
    property
      ? {
          id: "property",
          label: "Property with listed facts",
          state: "available",
          detail: `${property.address} · price ${property.price === null ? "not listed" : money.format(property.price)}, ${property.beds ?? "—"} bed / ${property.baths ?? "—"} bath / ${property.sqft === null ? "—" : property.sqft.toLocaleString()} sq ft`,
          citation: { label: property.isDemo ? "Demo property record" : "Property record" },
        }
      : {
          id: "property",
          label: "Property with listed facts",
          state: "absent",
          detail: "No property is imported, so no listing facts exist to build material from.",
          citation: { label: "Workspace properties" },
        },
    property && property.photos.length
      ? {
          id: "photos",
          label: "Photography",
          state: "available",
          detail: `${property.photos.length} photos, ${property.photos.filter((photo) => photo.editedUrl).length} edited.`,
          citation: { label: "Property photo set" },
        }
      : {
          id: "photos",
          label: "Photography",
          state: "absent",
          detail: "No photos are attached to the property record.",
          citation: { label: "Property photo set" },
        },
    campaign
      ? {
          id: "campaign",
          label: "Campaign brief",
          state: "available",
          detail: `"${campaign.name}" · ${campaign.channels.join(", ") || "no channels"} · ${campaign.brief.schedule.length} scheduled lines · CTA ${campaign.cta ? `"${campaign.cta}"` : "missing"}`,
          citation: { label: "Campaign record", url: `/workspace/campaigns${mode === "demo" ? "?mode=demo" : ""}` },
        }
      : {
          id: "campaign",
          label: "Campaign brief",
          state: "absent",
          detail: "No campaign is stored, so there is no message, concept or schedule to measure against.",
          citation: { label: "Campaign studio" },
        },
    readyAssets.length
      ? {
          id: "assets",
          label: "Ready creative",
          state: "available",
          detail: `${readyAssets.length} asset${readyAssets.length === 1 ? "" : "s"} marked ready (${Array.from(new Set(readyAssets.map((asset) => asset.kind))).join(", ")}).`,
          citation: { label: "Asset library", url: `/workspace/library${mode === "demo" ? "?mode=demo" : ""}` },
        }
      : {
          id: "assets",
          label: "Ready creative",
          state: "absent",
          detail: `${state.assets.length} assets stored, none marked ready.`,
          citation: { label: "Asset library" },
        },
    state.events.length
      ? {
          id: "calendar",
          label: "Published cadence",
          state: "available",
          detail: `${state.events.filter((event) => event.status === "published_manual").length} manually published, ${state.events.filter((event) => event.status !== "published_manual").length} still planned or in progress.`,
          citation: { label: "Calendar", url: `/workspace/calendar${mode === "demo" ? "?mode=demo" : ""}` },
        }
      : {
          id: "calendar",
          label: "Published cadence",
          state: "absent",
          detail: "Nothing is on the calendar, so there is no posting history in this workspace.",
          citation: { label: "Calendar" },
        },
  );

  if (mode !== "live") {
    items.push({
      id: "profile",
      label: "Confirmed agent profile",
      state: "unchecked",
      detail: "The demo workspace has a fictional agent and never reads a live profile, so profile and public-record evidence are excluded here.",
      citation: { label: "Demo mode" },
    });
    return items;
  }

  if (!agent) {
    items.push({
      id: "profile",
      label: "Confirmed agent profile",
      state: "unchecked",
      detail: "No agent has been confirmed on this machine, so there is no profile evidence to read.",
      citation: { label: "Profile page", url: "/profile" },
    });
    return items;
  }

  const portfolio = agent.portfolio;
  const floorSides = portfolio?.floors ?? [];
  items.push({
    id: "portfolio",
    label: "MLS closed sides",
    state: portfolio?.counts ? "available" : "unchecked",
    detail: portfolio?.counts
      ? `Listing ${portfolio.counts.seller === null ? "not counted (call cap)" : `${portfolio.counts.seller}${floorSides.includes("seller") ? "+" : ""}`} · Buyer ${portfolio.counts.buyer === null ? "not counted (call cap)" : `${portfolio.counts.buyer}${floorSides.includes("buyer") ? "+" : ""}`} · matched on ${portfolio.matchedKey ?? "—"}`
      : agent.mlsError
        ? `Could not read the MLS portfolio: ${agent.mlsError}`
        : "The MLS portfolio was not fetched for this profile.",
    citation: { label: "Agent profile · MLS", url: "/profile" },
  });
  items.push({
    id: "prices",
    label: "Sold-price sample",
    state: portfolio?.stats?.sampleSize ? "available" : "unchecked",
    detail: portfolio?.stats?.sampleSize
      ? `${portfolio.stats.sampleSize} sales in the sample · median ${portfolio.stats.medianSoldPrice === null ? "not computable" : money.format(portfolio.stats.medianSoldPrice)} · median ${fact(portfolio.stats.medianDom)} days. These describe this agent's sample, not the market.`
      : "No closed-sale sample was read, so no price or days-on-market figure exists.",
    citation: { label: "Agent profile · MLS", url: "/profile" },
  });

  const website = socialState(agent.social, "website");
  items.push({
    id: "website",
    label: "Agent website",
    state: website.state,
    detail: website.state === "available" ? `Found: ${agent.social?.website}` : website.detail,
    citation: { label: "Agent profile · online presence", url: "/profile" },
  });
  for (const [key, label] of [
    ["instagramHandle", "Instagram account"],
    ["facebookUrl", "Facebook page"],
    ["linkedinUrl", "LinkedIn profile"],
  ] as const) {
    const found = socialState(agent.social, key);
    items.push({
      id: key,
      label,
      state: found.state,
      detail: found.state === "available" ? found.detail : found.detail,
      citation: {
        label: "Agent profile · online presence",
        url: key === "instagramHandle" && agent.social?.instagramHandle
          ? `https://www.instagram.com/${agent.social.instagramHandle.replace(/^@/, "")}/`
          : "/profile",
      },
    });
  }

  const dossier = agent.dossier;
  items.push({
    id: "dossier",
    label: "Cited public record",
    state: dossier?.sources?.length ? "available" : "unchecked",
    detail: dossier?.sources?.length
      ? `${dossier.sources.length} cited source${dossier.sources.length === 1 ? "" : "s"} read; ${dossier.failed.length} page${dossier.failed.length === 1 ? "" : "s"} could not be read and ${dossier.unattributed.length} named the agent only incidentally. Neither is an absence of record.`
      : agent.dossierError
        ? `Could not read: ${agent.dossierError}`
        : "No public-record write-up has been made for this profile.",
    citation: { label: "Agent profile · dossier", url: "/profile" },
  });

  items.push({
    id: "contact",
    label: "Contact details",
    state: agent.email || agent.phone ? "available" : "absent",
    detail:
      agent.email || agent.phone
        ? [agent.email, agent.phone].filter(Boolean).join(" · ")
        : "The agent record holds neither an email nor a phone number.",
    citation: { label: "Agent profile", url: "/profile" },
  });

  return items;
}

const STATE_LABEL: Record<EvidenceState, string> = {
  available: "Available",
  absent: "Confirmed absent",
  unchecked: "Not checked",
};

const STATE_STYLE: Record<EvidenceState, CSSProperties> = {
  available: { background: "#e7f0e9", borderColor: "#a9c4b2", color: "#21492f" },
  absent: { background: "#f4f4f1", borderColor: "#dcded6", color: "#5d645c" },
  unchecked: { background: "#f6ecdc", borderColor: "#dcbf8f", color: "#6d4415" },
};

export function InsightsStudio() {
  const { state, mode } = useWorkspace();
  const [agent, setAgent] = useState<AgentPayload | null>(null);
  const [agentState, setAgentState] = useState<"idle" | "loaded" | "none" | "error">("idle");
  const [insights, setInsights] = useState<InsightsPayload>({ competitors: [], scenarios: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [competitorDraft, setCompetitorDraft] = useState<CompetitorRecord | null>(null);
  const [scenarioDraft, setScenarioDraft] = useState<ScenarioRecord | null>(null);
  const [busy, setBusy] = useState(false);

  const loadInsights = useCallback(async () => {
    try {
      const payload = await workspaceRequest<InsightsPayload>("/insights", mode);
      setInsights({ competitors: payload.competitors ?? [], scenarios: payload.scenarios ?? [] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Insights records could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [mode]);

  useEffect(() => {
    // `loadInsights` owns its own setState calls, and nothing runs until its
    // request settles — the deferral keeps the effect body free of setState.
    void Promise.resolve().then(() => loadInsights());
  }, [loadInsights]);

  // Reading the confirmed profile is free: it is what the profile page already
  // stored. It is never regenerated here.
  useEffect(() => {
    let alive = true;
    if (mode !== "live") {
      // Deferred so the effect body itself never calls setState.
      void Promise.resolve().then(() => {
        if (!alive) return;
        setAgent(null);
        setAgentState("none");
      });
      return () => {
        alive = false;
      };
    }
    fetch("/api/agents/current", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: { agent: AgentPayload | null } | null) => {
        if (!alive) return;
        setAgent(payload?.agent ?? null);
        setAgentState(payload?.agent ? "loaded" : "none");
      })
      .catch(() => {
        if (alive) setAgentState("error");
      });
    return () => {
      alive = false;
    };
  }, [mode]);

  const evidence = useMemo(() => buildEvidence(state, agent, mode), [state, agent, mode]);
  const coverage = useMemo(() => coverageOf(evidence), [evidence]);
  const citations = useMemo(() => {
    const list: Array<{ label: string; url?: string }> = [];
    evidence.forEach((item) => list.push(item.citation));
    (agent?.dossier?.sources ?? []).forEach((source) =>
      list.push({ label: source.title || source.host, url: source.url }),
    );
    const seen = new Set<string>();
    return list.filter((item) => {
      const key = `${item.label}|${item.url ?? ""}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [evidence, agent]);

  async function persistCompetitor(record: CompetitorRecord) {
    setBusy(true);
    setError(null);
    try {
      const saved = await workspaceRequest<{ record: CompetitorRecord }>(
        `/insights/competitor/${encodeURIComponent(record.id)}`,
        mode,
        { method: "PUT", body: JSON.stringify(record) },
      );
      await loadInsights();
      setCompetitorDraft(null);
      setNotice(`Saved the observation for "${saved.record.name}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The observation could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function removeCompetitor(record: CompetitorRecord) {
    setBusy(true);
    setError(null);
    try {
      await workspaceRequest(`/insights/competitor/${encodeURIComponent(record.id)}`, mode, { method: "DELETE" });
      await loadInsights();
      setNotice(`Removed the observation for "${record.name}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The observation could not be removed.");
    } finally {
      setBusy(false);
    }
  }

  async function persistScenario(record: ScenarioRecord) {
    setBusy(true);
    setError(null);
    try {
      const saved = await workspaceRequest<{ record: ScenarioRecord }>(
        `/insights/scenario/${encodeURIComponent(record.id)}`,
        mode,
        { method: "PUT", body: JSON.stringify(record) },
      );
      await loadInsights();
      setScenarioDraft(null);
      setNotice(`Saved the hypothetical "${saved.record.name}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The scenario could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function removeScenario(record: ScenarioRecord) {
    setBusy(true);
    setError(null);
    try {
      await workspaceRequest(`/insights/scenario/${encodeURIComponent(record.id)}`, mode, { method: "DELETE" });
      await loadInsights();
      setNotice(`Deleted the hypothetical "${record.name}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The scenario could not be deleted.");
    } finally {
      setBusy(false);
    }
  }

  const own = agent?.social ?? null;
  const ownFollowers = socialNumber(own, "instagramFollowers");
  const ownPosts = socialNumber(own, "instagramPosts30d");

  const activeScenario = scenarioDraft ?? insights.scenarios[0] ?? null;
  const result = activeScenario
    ? computeBudget({
        budget: activeScenario.budget,
        cpm: activeScenario.cpm,
        ctr: activeScenario.ctr,
        conversionRate: activeScenario.conversionRate,
        showRate: activeScenario.showRate,
      })
    : null;

  return (
    <div style={{ maxWidth: 1120, margin: "0 auto", paddingBottom: 88 }}>
      <header>
        <p className="ws-overline">{mode === "demo" ? "Demo workspace · fictional" : "Intelligence"}</p>
        <h1 style={styles.h1}>Insights</h1>
        <p style={styles.lede}>
          What the workspace actually knows, where each fact came from, and what a
          hypothetical budget would mean in arithmetic. No scraped analytics and no
          forecasts: every figure below is either a stored record or a number you typed.
        </p>
      </header>

      {(error || notice) && (
        <div
          role={error ? "alert" : "status"}
          style={{
            ...styles.banner,
            borderColor: error ? "#d6a9a1" : "#b9cdbf",
            background: error ? "#f9eeec" : "#eef4ef",
            color: error ? "var(--ws-danger)" : "var(--ws-ink-soft)",
          }}
        >
          {error ?? notice}
          <button
            type="button"
            aria-label="Dismiss message"
            onClick={() => {
              setError(null);
              setNotice(null);
            }}
            style={styles.bannerClose}
          >
            ×
          </button>
        </div>
      )}

      {loading && <p style={{ ...styles.small, marginTop: 14 }}>Reading saved observations…</p>}

      {/* ---------------------------------------------------------------- evidence */}
      <section style={{ ...styles.panel, marginTop: 20 }} aria-label="Evidence coverage">
        <div style={styles.panelHead}>
          <div>
            <h2 style={styles.h2}>Evidence coverage</h2>
            <p style={styles.small}>
              A fixed checklist, not a score of quality. &ldquo;Not checked&rdquo; is excluded from
              both figures below — an unread source is not evidence of absence.
            </p>
          </div>
          <span style={styles.coveragePill}>
            {coverage.answered} of {coverage.checks} answered
          </span>
        </div>
        <div style={styles.coverageGrid}>
          <div style={styles.coverageCell}>
            <span style={styles.coverageValue}>{coverage.answered}/{coverage.checks}</span>
            <span style={styles.small}>Answer rate = answered ÷ checks</span>
            <span style={styles.equation}>
              {coverage.answered} ÷ {coverage.checks} = {percent(coverage.answerRate)}
            </span>
          </div>
          <div style={styles.coverageCell}>
            <span style={styles.coverageValue}>{coverage.available}/{coverage.answered}</span>
            <span style={styles.small}>Evidence rate = available ÷ answered (unknown excluded)</span>
            <span style={styles.equation}>
              {coverage.available} ÷ {coverage.answered || "—"} ={" "}
              {coverage.answered ? percent(coverage.evidenceRate) : "—"}
            </span>
          </div>
          <div style={styles.coverageCell}>
            <span style={styles.coverageValue}>{coverage.unknown}</span>
            <span style={styles.small}>Not checked — excluded from both rates</span>
            <span style={styles.equation}>counted separately, never as zero</span>
          </div>
        </div>

        <ul style={styles.evidenceList}>
          {evidence.map((item) => (
            <li key={item.id} style={styles.evidenceRow}>
              <span style={{ ...styles.stateChip, ...STATE_STYLE[item.state] }}>{STATE_LABEL[item.state]}</span>
              <span style={styles.evidenceBody}>
                <strong style={styles.evidenceLabel}>{item.label}</strong>
                <span style={styles.small}>{item.detail}</span>
              </span>
              {item.citation.url ? (
                item.citation.url.startsWith("/") ? (
                  <a style={styles.citation} href={item.citation.url}>
                    {item.citation.label}
                  </a>
                ) : (
                  <a style={styles.citation} href={item.citation.url} target="_blank" rel="noopener noreferrer">
                    {item.citation.label} ↗
                  </a>
                )
              ) : (
                <span style={{ ...styles.citation, color: "var(--ws-muted)", textDecoration: "none" }}>
                  {item.citation.label}
                </span>
              )}
            </li>
          ))}
        </ul>
        {mode === "live" && agentState === "idle" && (
          <p style={{ ...styles.small, margin: "0 16px 14px" }}>Reading the confirmed profile…</p>
        )}
        {mode === "live" && agentState === "error" && (
          <p style={{ ...styles.small, margin: "0 16px 14px" }}>
            The profile could not be read just now; profile evidence is shown as not checked.
          </p>
        )}
      </section>

      {/* ------------------------------------------------------------- competitors */}
      <section style={{ ...styles.panel, marginTop: 22 }} aria-label="Competitor comparison">
        <div style={styles.panelHead}>
          <div>
            <h2 style={styles.h2}>Competitor observations</h2>
            <p style={styles.small}>
              You enter each figure by hand and link where you saw it. The comparison
              prints a difference only when both sides have a confirmed reading; a missing
              side is &ldquo;not comparable&rdquo;, never a zero.
            </p>
          </div>
          <button
            type="button"
            className="ws-btn-quiet"
            onClick={() =>
              setCompetitorDraft({
                id: newId("comp"),
                name: "",
                channel: "instagram",
                followers: null,
                postsLast30d: null,
                note: "",
                sourceUrl: "",
                observedAt: todayISO(),
                confirmedByHand: true,
                updatedAt: "",
              })
            }
          >
            Add observation
          </button>
        </div>

        {competitorDraft && (
          <form
            style={styles.inlineForm}
            onSubmit={(event) => {
              event.preventDefault();
              if (!competitorDraft.name.trim() || busy) return;
              void persistCompetitor(competitorDraft);
            }}
          >
            <div style={styles.formGrid}>
              <Field label="Who (public name)">
                <input
                  value={competitorDraft.name}
                  onChange={(event) => setCompetitorDraft({ ...competitorDraft, name: event.target.value })}
                  required
                  maxLength={120}
                  style={styles.input}
                  placeholder="Not a client's private data"
                />
              </Field>
              <Field label="Channel">
                <input
                  value={competitorDraft.channel}
                  onChange={(event) => setCompetitorDraft({ ...competitorDraft, channel: event.target.value })}
                  required
                  maxLength={40}
                  style={styles.input}
                  list="ws-insight-channels"
                />
                <datalist id="ws-insight-channels">
                  {["instagram", "facebook", "linkedin", "tiktok", "website", "email"].map((channel) => (
                    <option key={channel} value={channel} />
                  ))}
                </datalist>
              </Field>
              <Field label="Followers (blank = not observed)">
                <input
                  type="number"
                  min={0}
                  step={1}
                  value={competitorDraft.followers ?? ""}
                  onChange={(event) =>
                    setCompetitorDraft({
                      ...competitorDraft,
                      followers: event.target.value === "" ? null : Number(event.target.value),
                    })
                  }
                  style={styles.input}
                />
              </Field>
              <Field label="Posts in last 30 days (blank = not observed)">
                <input
                  type="number"
                  min={0}
                  step={1}
                  value={competitorDraft.postsLast30d ?? ""}
                  onChange={(event) =>
                    setCompetitorDraft({
                      ...competitorDraft,
                      postsLast30d: event.target.value === "" ? null : Number(event.target.value),
                    })
                  }
                  style={styles.input}
                />
              </Field>
              <Field label="Source link (http/https)">
                <input
                  type="url"
                  value={competitorDraft.sourceUrl}
                  onChange={(event) => setCompetitorDraft({ ...competitorDraft, sourceUrl: event.target.value })}
                  style={styles.input}
                  placeholder="https://…"
                />
              </Field>
              <Field label="Observed on">
                <input
                  type="date"
                  value={competitorDraft.observedAt}
                  onChange={(event) => setCompetitorDraft({ ...competitorDraft, observedAt: event.target.value })}
                  style={styles.input}
                />
              </Field>
            </div>
            <Field label="What you saw (optional)">
              <textarea
                rows={3}
                maxLength={2000}
                value={competitorDraft.note}
                onChange={(event) => setCompetitorDraft({ ...competitorDraft, note: event.target.value })}
                style={{ ...styles.input, resize: "vertical", lineHeight: 1.5 }}
              />
            </Field>
            <div style={styles.formActions}>
              <button type="submit" className="ws-btn-primary" disabled={busy || !competitorDraft.name.trim()}>
                {busy ? "Saving…" : "Save observation"}
              </button>
              <button type="button" className="ws-btn-quiet" onClick={() => setCompetitorDraft(null)}>
                Cancel
              </button>
            </div>
          </form>
        )}

        {insights.competitors.length === 0 ? (
          <p style={styles.empty}>
            No hand-entered observations yet. Nothing is inferred from these pages:
            without a confirmed reading, there is no competitor finding to show.
          </p>
        ) : (
          <div style={styles.compareTableWrap}>
            <table style={styles.table}>
              <caption style={{ ...styles.small, textAlign: "left", padding: "0 0 8px" }}>
                Your figures come from the confirmed profile; theirs from your readings on the
                linked page. Both are counts, not analytics.
              </caption>
              <thead>
                <tr>
                  <th style={styles.th}>Competitor</th>
                  <th style={styles.th}>Channel</th>
                  <th style={styles.th}>Followers</th>
                  <th style={styles.th}>Posts / 30 d</th>
                  <th style={styles.th}>Versus you</th>
                  <th style={styles.th}>Source</th>
                  <th style={styles.th} aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {insights.competitors.map((record) => {
                  const sameChannel = record.channel.toLowerCase() === "instagram";
                  const mine = sameChannel ? ownFollowers : null;
                  const minePosts = sameChannel ? ownPosts : null;
                  const followersLine =
                    record.followers === null
                      ? "not observed"
                      : mine === null
                        ? "not comparable — your figure is not checked"
                        : `${record.followers.toLocaleString()} vs ${mine.toLocaleString()} (${record.followers - mine >= 0 ? "+" : ""}${(record.followers - mine).toLocaleString()})`;
                  const postsLine =
                    record.postsLast30d === null
                      ? "not observed"
                      : minePosts === null
                        ? "not comparable — your figure is not checked"
                        : `${record.postsLast30d} vs ${minePosts} (${record.postsLast30d - minePosts >= 0 ? "+" : ""}${record.postsLast30d - minePosts})`;
                  return (
                    <tr key={record.id}>
                      <td style={styles.td}>
                        <strong>{record.name}</strong>
                        {record.note ? <div style={styles.small}>{record.note}</div> : null}
                      </td>
                      <td style={styles.td}>{record.channel}</td>
                      <td style={styles.td}>{fact(record.followers)}</td>
                      <td style={styles.td}>{fact(record.postsLast30d)}</td>
                      <td style={{ ...styles.td, fontSize: 11.5 }}>
                        <div>Followers: {followersLine}</div>
                        <div>Posts: {postsLine}</div>
                      </td>
                      <td style={styles.td}>
                        {record.sourceUrl ? (
                          <a href={record.sourceUrl} target="_blank" rel="noopener noreferrer" style={styles.citation}>
                            {new URL(record.sourceUrl).host} ↗
                          </a>
                        ) : (
                          <span style={styles.small}>No link</span>
                        )}
                        <div style={styles.small}>Seen {record.observedAt || "date not given"}</div>
                      </td>
                      <td style={styles.td}>
                        <div style={{ display: "flex", gap: 6 }}>
                          <button type="button" style={styles.linkBtn} onClick={() => setCompetitorDraft({ ...record })}>
                            Edit
                          </button>
                          <button type="button" style={styles.linkBtn} onClick={() => void removeCompetitor(record)} disabled={busy}>
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ------------------------------------------------------------------ budget */}
      <section style={{ ...styles.panel, marginTop: 22 }} aria-label="Budget scenario">
        <div style={styles.panelHead}>
          <div>
            <h2 style={styles.h2}>Hypothetical budget</h2>
            <p style={styles.small}>
              Arithmetic over the numbers you type — not a forecast, not this agent&rsquo;s
              history. Click a saved scenario to edit it, or start a new one.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="ws-btn-quiet"
              onClick={() =>
                setScenarioDraft({
                  id: newId("scenario"),
                  name: "New scenario",
                  budget: 1500,
                  cpm: 12,
                  ctr: 0.012,
                  conversionRate: 0.03,
                  showRate: 0.6,
                  note: "",
                  hypothetical: true,
                  updatedAt: "",
                })
              }
            >
              New scenario
            </button>
          </div>
        </div>

        {insights.scenarios.length > 0 && (
          <div style={styles.scenarioChips}>
            {insights.scenarios.map((scenario) => (
              <button
                key={scenario.id}
                type="button"
                onClick={() => setScenarioDraft({ ...scenario })}
                style={{
                  ...styles.scenarioChip,
                  borderColor: activeScenario?.id === scenario.id ? "var(--ws-accent)" : "var(--ws-line)",
                  background: activeScenario?.id === scenario.id ? "var(--ws-soft)" : "var(--ws-surface)",
                }}
              >
                {scenario.name}
              </button>
            ))}
          </div>
        )}

        {!activeScenario ? (
          <p style={styles.empty}>
            No scenario saved yet. Start one to see how a budget turns into impressions,
            clicks and leads — the equations are printed with the result.
          </p>
        ) : (
          <div style={styles.budgetGrid}>
            <form
              style={styles.budgetForm}
              onSubmit={(event) => {
                event.preventDefault();
                if (busy) return;
                void persistScenario(activeScenario);
              }}
            >
              <Field label="Scenario name">
                <input
                  value={activeScenario.name}
                  onChange={(event) => setScenarioDraft({ ...activeScenario, name: event.target.value })}
                  maxLength={120}
                  style={styles.input}
                />
              </Field>
              <div style={styles.formGrid}>
                <Field label="Budget ($)">
                  <input
                    type="number"
                    min={0}
                    step={50}
                    value={activeScenario.budget ?? ""}
                    onChange={(event) =>
                      setScenarioDraft({
                        ...activeScenario,
                        budget: event.target.value === "" ? null : Number(event.target.value),
                      })
                    }
                    style={styles.input}
                  />
                </Field>
                <Field label="CPM ($ per 1,000 impressions)">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={activeScenario.cpm ?? ""}
                    onChange={(event) =>
                      setScenarioDraft({
                        ...activeScenario,
                        cpm: event.target.value === "" ? null : Number(event.target.value),
                      })
                    }
                    style={styles.input}
                  />
                </Field>
                <Field label="CTR (%)">
                  <input
                    type="number"
                    min={0}
                    step={0.1}
                    value={activeScenario.ctr === null ? "" : +(activeScenario.ctr * 100).toFixed(3)}
                    onChange={(event) =>
                      setScenarioDraft({
                        ...activeScenario,
                        ctr: event.target.value === "" ? null : Number(event.target.value) / 100,
                      })
                    }
                    style={styles.input}
                  />
                </Field>
                <Field label="Click → lead (%)">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={activeScenario.conversionRate === null ? "" : +(activeScenario.conversionRate * 100).toFixed(3)}
                    onChange={(event) =>
                      setScenarioDraft({
                        ...activeScenario,
                        conversionRate: event.target.value === "" ? null : Number(event.target.value) / 100,
                      })
                    }
                    style={styles.input}
                  />
                </Field>
                <Field label="Lead → appointment (%)">
                  <input
                    type="number"
                    min={0}
                    step={5}
                    value={activeScenario.showRate === null ? "" : +(activeScenario.showRate * 100).toFixed(3)}
                    onChange={(event) =>
                      setScenarioDraft({
                        ...activeScenario,
                        showRate: event.target.value === "" ? null : Number(event.target.value) / 100,
                      })
                    }
                    style={styles.input}
                  />
                </Field>
              </div>
              <Field label="Note (optional)">
                <textarea
                  rows={2}
                  maxLength={2000}
                  value={activeScenario.note}
                  onChange={(event) => setScenarioDraft({ ...activeScenario, note: event.target.value })}
                  style={{ ...styles.input, resize: "vertical", lineHeight: 1.5 }}
                />
              </Field>
              <div style={styles.formActions}>
                <button type="submit" className="ws-btn-primary" disabled={busy}>
                  {busy ? "Saving…" : "Save scenario"}
                </button>
                <button type="button" className="ws-btn-quiet" onClick={() => setScenarioDraft(null)}>
                  Reset view
                </button>
                <button
                  type="button"
                  style={styles.dangerBtn}
                  onClick={() => void removeScenario(activeScenario)}
                  disabled={busy}
                  title="Deletes this saved hypothetical"
                >
                  Delete
                </button>
              </div>
            </form>

            <div style={styles.budgetResult} aria-live="polite">
              <p style={styles.resultTag}>Hypothetical — arithmetic only</p>
              {!result ? (
                <p style={styles.small}>
                  Enter a budget above zero and a CPM above zero to see the arithmetic.
                </p>
              ) : (
                <ul style={styles.equationList}>
                  <Equation
                    label="Impressions"
                    value={result.impressions.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    equation={`budget ÷ CPM × 1,000 = ${activeScenario.budget} ÷ ${activeScenario.cpm} × 1,000`}
                  />
                  <Equation
                    label="Clicks"
                    value={result.clicks === null ? "—" : result.clicks.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    equation={
                      result.clicks === null
                        ? "needs a CTR"
                        : `impressions × CTR = ${result.impressions.toLocaleString(undefined, { maximumFractionDigits: 0 })} × ${percent(activeScenario.ctr ?? 0)}`
                    }
                  />
                  <Equation
                    label="Cost per click"
                    value={
                      result.clicks
                        ? money.format((activeScenario.budget ?? 0) / result.clicks)
                        : "—"
                    }
                    equation={result.clicks ? `budget ÷ clicks = ${money.format(activeScenario.budget ?? 0)} ÷ ${result.clicks.toFixed(1)}` : "needs a CTR"}
                  />
                  <Equation
                    label="Leads"
                    value={result.leads === null ? "—" : result.leads.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    equation={
                      result.leads === null || result.clicks === null
                        ? "needs a CTR and a lead rate"
                        : `clicks × click→lead = ${result.clicks.toFixed(1)} × ${percent(activeScenario.conversionRate ?? 0)}`
                    }
                  />
                  <Equation
                    label="Cost per lead"
                    value={result.leads ? money.format((activeScenario.budget ?? 0) / result.leads) : "—"}
                    equation={result.leads ? `budget ÷ leads` : "needs leads"}
                  />
                  <Equation
                    label="Appointments"
                    value={result.appointments === null ? "—" : result.appointments.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    equation={
                      result.appointments === null || result.leads === null
                        ? "needs a lead→appointment rate"
                        : `leads × lead→appointment = ${result.leads.toFixed(1)} × ${percent(activeScenario.showRate ?? 0)}`
                    }
                  />
                </ul>
              )}
              <p style={{ ...styles.small, marginTop: 12 }}>
                Revenue and return are deliberately not computed: this workspace holds no
                sale price, commission or conversion history, so any figure would be
                invented. These are the numbers you put in, run through the stated
                formula.
              </p>
            </div>
          </div>
        )}
      </section>

      <section style={{ ...styles.panel, marginTop: 22 }} aria-label="Sources">
        <div style={styles.panelHead}>
          <h2 style={styles.h2}>Sources</h2>
        </div>
        {citations.length === 0 ? (
          <p style={styles.empty}>No sources attached to the current evidence.</p>
        ) : (
          <ul style={styles.citationList}>
            {citations.map((citation, index) => (
              <li key={`${citation.label}-${index}`} style={styles.citationRow}>
                <span style={styles.citationIndex}>S{index + 1}</span>
                {citation.url ? (
                  <a
                    style={styles.citation}
                    href={citation.url}
                    target={citation.url.startsWith("/") ? undefined : "_blank"}
                    rel={citation.url.startsWith("/") ? undefined : "noopener noreferrer"}
                  >
                    {citation.label}
                    {citation.url.startsWith("/") ? "" : " ↗"}
                  </a>
                ) : (
                  <span style={{ ...styles.small }}>{citation.label}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label style={styles.field}>
      <span style={styles.label}>{label}</span>
      {children}
    </label>
  );
}

function Equation({ label, value, equation }: { label: string; value: string; equation: string }) {
  return (
    <li style={styles.equationRow}>
      <span style={styles.equationLabel}>{label}</span>
      <span style={styles.equationValue}>{value}</span>
      <span style={styles.equationFormula}>{equation}</span>
    </li>
  );
}

const styles: Record<string, CSSProperties> = {
  h1: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 32, fontWeight: 400, letterSpacing: "-0.01em" },
  h2: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 18, fontWeight: 400 },
  lede: { margin: "8px 0 0", maxWidth: 660, color: "var(--ws-muted)", fontSize: 13, lineHeight: 1.6 },
  banner: { display: "flex", alignItems: "center", gap: 10, marginTop: 14, border: "1px solid", borderRadius: 10, padding: "9px 12px", fontSize: 12.5, lineHeight: 1.5 },
  bannerClose: { marginLeft: "auto", border: 0, background: "none", color: "inherit", fontSize: 18, lineHeight: 1, cursor: "pointer" },
  panel: { border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-surface)", overflow: "hidden" },
  panelHead: { display: "flex", flexWrap: "wrap", alignItems: "flex-start", justifyContent: "space-between", gap: 12, padding: "15px 16px 10px" },
  small: { margin: 0, color: "var(--ws-muted)", fontSize: 11.5, lineHeight: 1.55 },
  empty: { margin: 0, padding: "4px 16px 18px", color: "var(--ws-muted)", fontSize: 12.5, lineHeight: 1.6 },
  coveragePill: { border: "1px solid var(--ws-line)", borderRadius: 999, padding: "4px 11px", color: "var(--ws-ink-soft)", fontSize: 11.5, background: "var(--ws-paper)" },
  coverageGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 1, margin: "0 16px 14px", border: "1px solid var(--ws-line)", borderRadius: 10, overflow: "hidden", background: "var(--ws-line)" },
  coverageCell: { display: "grid", gap: 3, background: "var(--ws-surface)", padding: "12px 14px" },
  coverageValue: { fontFamily: "var(--ws-serif)", fontSize: 24, lineHeight: 1.1 },
  equation: { color: "var(--ws-ink-soft)", fontSize: 10.5, fontVariantNumeric: "tabular-nums" },
  evidenceList: { listStyle: "none", margin: 0, padding: 0, borderTop: "1px solid var(--ws-line)" },
  evidenceRow: { display: "flex", flexWrap: "wrap", alignItems: "flex-start", gap: 10, borderBottom: "1px solid var(--ws-line)", padding: "10px 16px" },
  stateChip: { flexShrink: 0, border: "1px solid", borderRadius: 999, padding: "2px 9px", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.07em", textTransform: "uppercase", marginTop: 1 },
  evidenceBody: { display: "grid", gap: 2, flex: "1 1 260px", minWidth: 0 },
  evidenceLabel: { fontSize: 12.5, fontWeight: 600 },
  citation: { color: "var(--ws-accent)", fontSize: 11, textDecoration: "underline", alignSelf: "center" },
  inlineForm: { display: "grid", gap: 10, padding: "4px 16px 16px", borderBottom: "1px solid var(--ws-line)" },
  formGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 },
  field: { display: "grid", gap: 4 },
  label: { color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.13em", textTransform: "uppercase" },
  input: { width: "100%", border: "1px solid var(--ws-line)", borderRadius: 9, background: "var(--ws-surface)", color: "var(--ws-ink)", padding: "8px 10px", fontSize: 12.5, outline: "none" },
  formActions: { display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" },
  compareTableWrap: { padding: "0 16px 16px", overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", minWidth: 620 },
  th: { textAlign: "left", padding: "7px 8px", borderBottom: "1px solid var(--ws-line)", color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.1em", textTransform: "uppercase", verticalAlign: "bottom" },
  td: { padding: "9px 8px", borderBottom: "1px solid var(--ws-line)", fontSize: 12, verticalAlign: "top" },
  linkBtn: { border: 0, background: "none", color: "var(--ws-accent)", fontSize: 11.5, padding: 0, cursor: "pointer", textDecoration: "underline" },
  dangerBtn: { border: "1px solid #d6a9a1", borderRadius: 9, background: "#fbf4f2", color: "var(--ws-danger)", padding: "8px 12px", fontSize: 12.5, cursor: "pointer" },
  scenarioChips: { display: "flex", flexWrap: "wrap", gap: 8, padding: "0 16px 14px" },
  scenarioChip: { border: "1px solid var(--ws-line)", borderRadius: 999, padding: "5px 12px", fontSize: 11.5, cursor: "pointer", color: "var(--ws-ink-soft)" },
  budgetGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 20, padding: "0 16px 16px", alignItems: "start" },
  budgetForm: { display: "grid", gap: 10 },
  budgetResult: { border: "1px dashed var(--ws-tan-deep)", borderRadius: "var(--ws-radius)", background: "var(--ws-paper)", padding: "14px 16px" },
  resultTag: { margin: "0 0 10px", color: "var(--ws-warn)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.13em", textTransform: "uppercase" },
  equationList: { listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 2 },
  equationRow: { display: "grid", gridTemplateColumns: "minmax(0, 1fr) auto", columnGap: 12, rowGap: 1, padding: "7px 0", borderTop: "1px solid var(--ws-line)" },
  equationLabel: { fontSize: 12, color: "var(--ws-ink-soft)" },
  equationValue: { fontSize: 13, fontWeight: 600, fontVariantNumeric: "tabular-nums", textAlign: "right" },
  equationFormula: { gridColumn: "1 / -1", color: "var(--ws-muted)", fontSize: 10.5, fontVariantNumeric: "tabular-nums" },
  citationList: { listStyle: "none", margin: 0, padding: "0 16px 16px", display: "grid", gap: 6 },
  citationRow: { display: "flex", alignItems: "baseline", gap: 10 },
  citationIndex: { color: "var(--ws-muted)", fontSize: 10.5, fontVariantNumeric: "tabular-nums", minWidth: 24 },
};

export default InsightsStudio;
