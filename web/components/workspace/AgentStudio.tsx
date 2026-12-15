"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { request as apiRequest } from "@/lib/api";
import type { AgentPayload } from "@/lib/types";
import { useWorkspace } from "./WorkspaceProvider";
import { workspaceRequest } from "@/lib/workspace-api";
import type { BrandKit, CalendarEvent, CreativeAsset } from "@/lib/workspace-types";
import {
  BusinessCard,
  EmailPreview,
  SocialPreview,
  WebsitePreview,
  directionFor,
  slug,
} from "./BrandStudio";
import {
  GRID_DISCLOSURE,
  buildProposal,
  captionsCsv,
  download,
  escapeHtml,
  presenceRows,
  readableOn,
  type GridPost,
  type PresenceRow,
} from "@/lib/workspace-brand";

/**
 * The agent studio.
 *
 * Three surfaces over the confirmed agent:
 *
 * 1. Copy. A short bio and three channel posts, built from saved facts. The
 *    deterministic template needs no model; "Generate with AI" is the only
 *    action that reaches the text gateway, and only in the live workspace.
 *    Demo answers are labelled fictional templates. The response carries the
 *    facts it stood on so nothing here has to be taken on faith.
 * 2. A nine-post proposed profile grid. Deterministic concept tiles drawn from
 *    the brand kit and saved properties -- never photographs -- which can be
 *    reordered, edited, exported (SVG sheet + CSV captions), saved as a
 *    `design` asset, and scheduled onto the calendar as draft events. Nothing
 *    is published by this app.
 * 3. A presence audit that keeps "not checked" and "not confirmed" distinct
 *    from "not found", and links to the full evidence on `/profile`.
 *
 * Strategy tasks: the saved agent strategy (created on `/profile`, never
 * regenerated here) can be turned into calendar events, one per task, at a
 * proposed date you can change before saving.
 */

/* ------------------------------------------------------------------ types */

type BrandCopy = {
  bio: string;
  shortBio: string;
  posts: Array<{ channel: string; text: string }>;
  source: "demo-template" | "template" | "gateway";
  model: string | null;
  generatedAt: string;
  factsUsed: string[];
  warnings: string[];
  brandKitId: string | null;
};

type Strategy = {
  summary?: string;
  weeklyPlan?: Array<{ week: string; focus: string; tasks: string[] }>;
  priorities?: Array<{ title: string; action: string }>;
};

/* --------------------------------------------------------------- presence */

const PRESENCE_LABEL: Record<PresenceRow["status"], { text: string; color: string }> = {
  found: { text: "Found", color: "var(--ws-accent)" },
  absent: { text: "Not found", color: "var(--ws-muted)" },
  ambiguous: { text: "Not confirmed", color: "var(--ws-warn)" },
  unknown: { text: "Not checked", color: "var(--ws-warn)" },
};

/* ----------------------------------------------------- nine-post proposal */

/* ------------------------------------------------------------- tile drawing */

function tileColors(kit: BrandKit, index: number): { bg: string; ink: string; rule: string } {
  const palette = [kit.primary, kit.secondary, kit.accent];
  const bg = palette[index % palette.length];
  return { bg, ink: readableOn(bg), rule: palette[(index + 1) % palette.length] };
}

export function GridTile({ kit, post, index, small = false }: { kit: BrandKit; post: GridPost; index: number; small?: boolean }) {
  const { bg, ink, rule } = tileColors(kit, index);
  return (
    <div
      role="img"
      aria-label={`Concept tile ${index + 1}: ${post.headline}`}
      style={{
        aspectRatio: "1 / 1",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        gap: 6,
        padding: small ? 8 : 12,
        background: bg,
        color: ink,
        overflow: "hidden",
      }}
    >
      <span style={{ fontFamily: kit.bodyFont, fontSize: small ? 7 : 8.5, letterSpacing: "0.13em", textTransform: "uppercase", opacity: 0.75 }}>
        {post.theme}
      </span>
      <div>
        <div style={{ height: 2, width: small ? 14 : 22, background: rule, borderRadius: 2, marginBottom: small ? 4 : 7 }} />
        <p style={{ margin: 0, fontFamily: kit.headingFont, fontSize: small ? 11 : 16, lineHeight: 1.2, textWrap: "balance" }}>
          {post.headline || "Untitled tile"}
        </p>
      </div>
      <span style={{ fontFamily: kit.bodyFont, fontSize: small ? 6 : 7.5, opacity: 0.7 }}>
        {(kit.brokerage || kit.name || "").slice(0, 34)}
      </span>
    </div>
  );
}

function proposalSvg(kit: BrandKit, posts: GridPost[]): string {
  const cell = 360;
  const gap = 18;
  const width = cell * 3 + gap * 4;
  const tiles = posts.slice(0, 9).map((post, index) => {
    const { bg, ink, rule } = tileColors(kit, index);
    const col = index % 3;
    const row = Math.floor(index / 3);
    const x = gap + col * (cell + gap);
    const y = gap + row * (cell + gap);
    const headline = escapeHtml(post.headline || "Untitled tile");
    const theme = escapeHtml(post.theme);
    return `<g transform="translate(${x} ${y})">
<rect width="${cell}" height="${cell}" fill="${escapeHtml(bg)}"/>
<text x="22" y="40" font-family="${escapeHtml(kit.bodyFont)}" font-size="12" letter-spacing="2" fill="${escapeHtml(ink)}" opacity="0.75">${theme.toUpperCase()}</text>
<rect x="22" y="${cell - 120}" width="34" height="4" fill="${escapeHtml(rule)}" rx="2"/>
<text x="22" y="${cell - 84}" font-family="${escapeHtml(kit.headingFont)}" font-size="30" fill="${escapeHtml(ink)}">${headline}</text>
<text x="22" y="${cell - 34}" font-family="${escapeHtml(kit.bodyFont)}" font-size="11" fill="${escapeHtml(ink)}" opacity="0.7">${escapeHtml((kit.brokerage || kit.name || "").slice(0, 46))}</text>
</g>`;
  }).join("\n");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${width}" viewBox="0 0 ${width} ${width}" role="img" aria-label="Nine-post concept sheet">
<rect width="${width}" height="${width}" fill="#f5f4f0"/>
${tiles}
<text x="${gap}" y="${width - gap / 2}" font-family="system-ui, sans-serif" font-size="12" fill="#6c726b">${escapeHtml(GRID_DISCLOSURE)}</text>
</svg>`;
}

let idCounter = 0;
/** Event-handler id generator: never called during render. */
function eventId(prefix: string): string {
  idCounter += 1;
  return `${prefix}-${Date.now().toString(36)}-${idCounter.toString(36)}`;
}

/* --------------------------------------------------------------- component */

const smallButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 7,
  padding: "4px 9px",
  fontSize: 11,
  background: "var(--ws-surface)",
  cursor: "pointer",
  lineHeight: 1.4,
};

const fieldStyle: React.CSSProperties = {
  width: "100%",
  border: "1px solid var(--ws-line)",
  borderRadius: 8,
  padding: "7px 9px",
  fontSize: 12.5,
  background: "#fff",
  color: "var(--ws-ink)",
};

function Panel({ title, hint, children, actions }: { title: string; hint?: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <section style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 16, display: "grid", gap: 12 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <h2 style={{ margin: 0, fontFamily: "var(--ws-serif)", fontWeight: 400, fontSize: 17 }}>{title}</h2>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          {hint && <span style={{ fontSize: 11.5, color: "var(--ws-muted)" }}>{hint}</span>}
          {actions}
        </div>
      </div>
      {children}
    </section>
  );
}

export function AgentStudio() {
  const { state, mode, save, refresh } = useWorkspace();
  const kit: BrandKit | null = useMemo(() => {
    const found = state.brandKits.find((item) => item.id === state.activeBrandKitId);
    return found ?? state.brandKits[0] ?? null;
  }, [state.brandKits, state.activeBrandKitId]);

  const agentId = state.agent?.id ?? null;
  const [live, setLive] = useState<AgentPayload | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<Strategy | null>(null);
  const [copy, setCopy] = useState<BrandCopy | null>(null);
  const [generating, setGenerating] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);
  const [editableBio, setEditableBio] = useState("");

  const savedGrid = useMemo<CreativeAsset | null>(
    () => state.assets.find((asset) => asset.kind === "design" && asset.metadata?.grid === "instagram-profile") ?? null,
    [state.assets],
  );
  const [gridNotice, setGridNotice] = useState<string | null>(null);
  const [gridFailure, setGridFailure] = useState<string | null>(null);
  const [savingGrid, setSavingGrid] = useState(false);
  const [scheduleDate, setScheduleDate] = useState<string>(() => new Date().toISOString().slice(0, 10));
  const [scheduling, setScheduling] = useState(false);

  const props = state.properties;
  const closedOk = Boolean(live?.portfolio?.matchedKey);

  // The grid is derived, not copied into state: the saved asset and the
  // proposal recompute from current inputs, and only edits/reorders are held
  // as an override keyed by the inputs that produced them. A refresh with the
  // same inputs therefore keeps the edit; a new saved grid, brand or portfolio
  // resets it without an effect.
  const signature = `${savedGrid?.updatedAt ?? "proposed"}:${kit?.primary ?? ""}:${props.length}:${closedOk}`;
  const [override, setOverride] = useState<{ signature: string; posts: GridPost[] } | null>(null);
  const basePosts = useMemo<GridPost[] | null>(() => {
    const stored = savedGrid?.metadata?.posts;
    if (Array.isArray(stored) && stored.length === 9) return stored as GridPost[];
    return kit ? buildProposal(kit, props, closedOk) : null;
  }, [savedGrid, kit, props, closedOk]);
  const posts = override && override.signature === signature ? override.posts : basePosts;
  const setPosts = (next: GridPost[]) => setOverride({ signature, posts: next });

  // Read-only agent evidence and saved strategy. GETs only: no billed call,
  // no regeneration -- generation stays an explicit action.
  useEffect(() => {
    let cancelled = false;
    if (!agentId || mode !== "live") {
      // Deferred so the effect body itself never calls setState.
      void Promise.resolve().then(() => {
        if (cancelled) return;
        setLive(null);
        setLiveError(null);
        setStrategy(null);
      });
      return () => { cancelled = true; };
    }
    void (async () => {
      try {
        const current = await apiRequest<{ agent: AgentPayload | null }>("/api/agents/current");
        if (!cancelled) { setLive(current.agent); setLiveError(current.agent ? null : "No confirmed agent profile is saved."); }
        if (current.agent) {
          const marketing = await apiRequest<{ marketing: { strategy?: Strategy } | null }>(
            `/api/agents/${encodeURIComponent(current.agent.id)}/marketing`,
          );
          if (!cancelled) setStrategy(marketing.marketing?.strategy ?? null);
        }
      } catch (exc) {
        if (!cancelled) setLiveError(exc instanceof Error ? exc.message : String(exc));
      }
    })();
    return () => { cancelled = true; };
  }, [agentId, mode]);

  const presence = useMemo(() => presenceRows(live?.social ?? null), [live]);

  async function generate(useAI: boolean) {
    if (!kit) return;
    setGenerating(true);
    setCopyError(null);
    try {
      const result = await workspaceRequest<BrandCopy>("/brand/generate", mode, {
        method: "POST",
        body: JSON.stringify({ brandKitId: kit.id === "brand-draft" ? null : kit.id, useAI }),
      });
      setCopy(result);
      setEditableBio(result.bio);
    } catch (exc) {
      setCopyError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setGenerating(false);
    }
  }

  function move(index: number, delta: number) {
    if (!posts) return;
    const next = [...posts];
    const target = index + delta;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setPosts(next);
  }

  function editPost(id: string, key: "headline" | "caption", value: string) {
    if (!posts) return;
    setPosts(posts.map((post) => (post.id === id ? { ...post, [key]: value } : post)));
  }

  function regenerateProposal() {
    if (!kit) return;
    setOverride(null);
    setGridNotice("Proposal rebuilt from the current brand kit and saved properties. Save it to keep the new order.");
  }

  async function saveGrid() {
    if (!posts || !kit) return;
    setSavingGrid(true);
    setGridFailure(null);
    try {
      const now = new Date().toISOString();
      const record: CreativeAsset = {
        id: savedGrid?.id ?? eventId("asset-grid"),
        name: `${kit.name || "Brand"} — nine-post profile proposal`,
        kind: "design",
        agentId: agentId,
        propertyId: null,
        campaignId: null,
        brandKitId: kit.id,
        status: "draft",
        url: null,
        thumbnailUrl: null,
        content: posts.map((post, index) => `${index + 1}. ${post.headline}\n${post.caption}`).join("\n\n"),
        metadata: {
          grid: "instagram-profile",
          posts,
          disclosure: GRID_DISCLOSURE,
          template: "brand-palette-tile",
          concepts: true,
        },
        favorite: false,
        sourceAssetId: null,
        version: (savedGrid?.version ?? 0) + 1,
        createdAt: savedGrid?.createdAt ?? now,
        updatedAt: now,
        isDemo: mode === "demo",
      };
      await save("assets", record);
      await refresh();
      setGridNotice("Grid saved as a draft design asset. It appears in the asset library and campaigns can reference it.");
    } catch (exc) {
      setGridFailure(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setSavingGrid(false);
    }
  }

  async function schedulePosts(selected: GridPost[]) {
    if (selected.length === 0) return;
    setScheduling(true);
    setGridFailure(null);
    try {
      for (const [index, post] of selected.entries()) {
        const date = new Date(scheduleDate);
        date.setDate(date.getDate() + index * 2);
        const record: CalendarEvent = {
          id: eventId(`event-grid-${post.id}`),
          title: post.headline.slice(0, 200) || "Profile post",
          date: date.toISOString().slice(0, 10),
          channel: post.channel,
          status: "draft",
          caption: post.caption,
          assetId: savedGrid?.id ?? null,
          propertyId: post.propertyId,
          campaignId: null,
          isDemo: mode === "demo",
        };
        await save("events", record);
      }
      await refresh();
      setGridNotice(
        `${selected.length} draft event${selected.length === 1 ? "" : "s"} added to the calendar, one every two days from ${scheduleDate}. Nothing is published.`,
      );
    } catch (exc) {
      setGridFailure(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setScheduling(false);
    }
  }

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const toggleSelected = (id: string) =>
    setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);

  const [taskDates, setTaskDates] = useState<Record<string, string>>({});
  const [savingTasks, setSavingTasks] = useState(false);
  const [taskNotice, setTaskNotice] = useState<string | null>(null);
  const [taskFailure, setTaskFailure] = useState<string | null>(null);

  async function saveStrategyTasks(rows: Array<{ key: string; title: string; week: string }>) {
    if (rows.length === 0) return;
    setSavingTasks(true);
    setTaskFailure(null);
    try {
      for (const row of rows) {
        const record: CalendarEvent = {
          id: eventId("event-task"),
          title: row.title.slice(0, 200),
          date: taskDates[row.key] ?? new Date().toISOString().slice(0, 10),
          channel: "planning",
          status: "draft",
          caption: `From the saved presence strategy, ${row.week}. Planning task, not a publication.`,
          assetId: null,
          propertyId: null,
          campaignId: null,
          isDemo: mode === "demo",
        };
        await save("events", record);
      }
      await refresh();
      setTaskNotice(`${rows.length} planning task${rows.length === 1 ? "" : "s"} added to the calendar.`);
    } catch (exc) {
      setTaskFailure(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setSavingTasks(false);
    }
  }

  if (!kit || !posts) {
    return (
      <div className="ws-dash" role="status">
        <p className="ws-dash-lede">Preparing the agent studio…</p>
      </div>
    );
  }

  const chosen = posts.filter((post) => selectedIds.includes(post.id));
  const brandDirection = directionFor(kit);
  const savedStrategyJobs = (strategy?.weeklyPlan ?? []).flatMap((week) =>
    week.tasks.map((task, index) => ({
      key: `${week.week}-${index}`,
      title: task,
      week: week.week,
    })),
  );

  return (
    <div className="ws-dash" style={{ display: "grid", gap: 20 }}>
      <header className="ws-dash-head">
        <div className="ws-overline">Agent studio</div>
        <h1>
          The agent, <em>in print and in the feed</em>
        </h1>
        <p className="ws-dash-lede">
          Bio and post copy grounded in saved facts, a proposed nine-post profile grid you can rearrange, export and
          schedule, and the evidence behind it. Everything saves to the workspace; nothing is published.
        </p>
      </header>

      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, fontSize: 11.5, color: "var(--ws-muted)" }}>
        <span className="ws-mode-chip" style={{ textTransform: "capitalize" }}>{mode}</span>
        <span>{brandDirection ? `Brand direction: ${brandDirection.name}` : "Brand direction: custom colours"}</span>
        <Link href={`/profile`} style={{ color: "var(--ws-accent)" }}>Open the full agent profile →</Link>
      </div>

      {/* -------------------------------------------------------------- copy */}
      <Panel
        title="Bio & social copy"
        hint={
          copy
            ? copy.source === "gateway"
              ? `AI copy · ${copy.model}`
              : copy.source === "demo-template"
                ? "Demo template copy — fictional, no model called"
                : "Template copy — deterministic, saved facts only"
            : "Template needs no model"
        }
        actions={
          <>
            <button type="button" onClick={() => void generate(false)} disabled={generating} style={smallButton}>Fill from template</button>
            <button
              type="button"
              onClick={() => void generate(true)}
              disabled={generating || mode === "demo"}
              className="ws-btn-primary"
              style={{ padding: "6px 12px", borderRadius: 7, fontSize: 11.5 }}
              title={mode === "demo" ? "Demo never calls a model; copy stays a labelled template." : "Calls the text gateway with saved facts only"}
            >
              {generating ? "Generating…" : "Generate with AI"}
            </button>
          </>
        }
      >
        {mode === "demo" && (
          <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-muted)" }}>
            Demo: the agent is fictional, so the copy is a deterministic template and model generation is disabled.
          </p>
        )}
        {copyError && <p role="alert" style={{ margin: 0, fontSize: 12, color: "var(--ws-danger)" }}>{copyError}</p>}

        {!copy && (
          <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6, color: "var(--ws-muted)" }}>
            Nothing generated yet. “Fill from template” writes copy from the saved agent, portfolio and brand kit with no
            external call; “Generate with AI” is the explicit, gateway-backed option.
          </p>
        )}

        {copy && (
          <>
            {copy.warnings.length > 0 && (
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-warn)" }}>
                {copy.warnings.map((warning) => <li key={warning}>{warning}</li>)}
              </ul>
            )}
            <label style={{ display: "grid", gap: 3, fontSize: 11.5, color: "var(--ws-muted)" }}>
              <span>Short bio</span>
              <input value={copy.shortBio} readOnly style={{ ...fieldStyle, background: "var(--ws-paper)" }} />
            </label>
            <label style={{ display: "grid", gap: 3, fontSize: 11.5, color: "var(--ws-muted)" }}>
              <span>Bio (editable before you export)</span>
              <textarea value={editableBio} onChange={(e) => setEditableBio(e.target.value)} rows={5} style={{ ...fieldStyle, resize: "vertical", lineHeight: 1.6 }} />
            </label>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              <button
                type="button"
                onClick={() => download(`${slug(kit.name)}-copy.txt`, `${copy.shortBio}\n\n${editableBio}\n\n${copy.posts.map((post) => `[${post.channel}] ${post.text}`).join("\n\n")}`, "text/plain")}
                style={smallButton}
              >
                Download copy (.txt)
              </button>
              <button type="button" onClick={() => void navigator.clipboard?.writeText(editableBio)} style={smallButton}>Copy bio</button>
            </div>
            <div style={{ display: "grid", gap: 6 }}>
              {copy.posts.map((post, index) => (
                <div key={`${post.channel}-${index}`} style={{ border: "1px solid var(--ws-line)", borderRadius: 8, padding: "8px 10px" }}>
                  <strong style={{ display: "block", fontSize: 10.5, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ws-muted)" }}>{post.channel}</strong>
                  <p style={{ margin: "3px 0 0", fontSize: 12.5, lineHeight: 1.6 }}>{post.text}</p>
                </div>
              ))}
            </div>
            <div>
              <strong style={{ fontSize: 11, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ws-muted)" }}>Facts used</strong>
              {copy.factsUsed.length > 0 ? (
                <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 12, lineHeight: 1.6, color: "var(--ws-muted)" }}>
                  {copy.factsUsed.map((fact) => <li key={fact}>{fact}</li>)}
                </ul>
              ) : (
                <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--ws-muted)" }}>
                  No saved facts were available, so the copy stays generic rather than inventing details.
                </p>
              )}
            </div>
            <div style={{ display: "grid", gap: 6 }}>
              <strong style={{ fontSize: 11, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--ws-muted)" }}>Where the copy will appear</strong>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 12, background: "var(--ws-paper)", borderRadius: 10, padding: 12 }}>
                <BusinessCard kit={kit} />
                <SocialPreview kit={kit} caption={copy.posts[0]?.text ?? ""} />
                <EmailPreview kit={kit} body={copy.posts[1]?.text ?? editableBio} />
                <WebsitePreview kit={kit} intro={copy.shortBio} />
              </div>
            </div>
          </>
        )}
      </Panel>

      {/* -------------------------------------------------------------- grid */}
      <Panel
        title="Nine-post profile proposal"
        hint={`${posts.length} concept tiles · drag-free reorder with ↑↓`}
        actions={
          <>
            <button type="button" onClick={regenerateProposal} style={smallButton}>Rebuild proposal</button>
            <button type="button" onClick={() => void saveGrid()} disabled={savingGrid} className="ws-btn-primary" style={{ padding: "6px 12px", borderRadius: 7, fontSize: 11.5 }}>
              {savingGrid ? "Saving…" : savedGrid ? "Save grid (new version)" : "Save grid"}
            </button>
            <button type="button" onClick={() => download(`nine-post-${slug(kit.name)}.svg`, proposalSvg(kit, posts), "image/svg+xml")} style={smallButton}>Export sheet (SVG)</button>
            <button type="button" onClick={() => download(`nine-post-${slug(kit.name)}.csv`, `﻿${captionsCsv(posts)}`, "text/csv")} style={smallButton}>Export captions (CSV)</button>
          </>
        }
      >
        <p style={{ margin: 0, fontSize: 11.5, lineHeight: 1.55, color: "var(--ws-muted)" }}>
          {GRID_DISCLOSURE} Each tile uses the active brand palette and headline type; captions are drafts grounded in
          saved facts, with placeholders where a fact is missing rather than an invented one.
        </p>
        {gridNotice && <p role="status" style={{ margin: 0, fontSize: 12, color: "var(--ws-accent)" }}>{gridNotice}</p>}
        {gridFailure && <p role="alert" style={{ margin: 0, fontSize: 12, color: "var(--ws-danger)" }}>{gridFailure}</p>}

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(200px, 100%), 1fr))", gap: 10, maxWidth: 760 }}>
          {posts.map((post, index) => {
            const savedPost = savedGrid && Array.isArray(savedGrid.metadata?.posts)
              ? (savedGrid.metadata.posts as GridPost[])[index]
              : undefined;
            const isSaved = Boolean(savedPost && savedPost.id === post.id && savedPost.caption === post.caption);
            // Three honest states: kept in a saved grid, an edit on top of one,
            // and a proposal that has never been saved at all.
            const tileState = isSaved ? "Saved" : savedGrid ? "Unsaved edit" : "Not saved yet";
            return (
              <div key={`${post.id}-${index}`} style={{ border: `1px solid ${selectedIds.includes(post.id) ? "var(--ws-accent)" : "var(--ws-line)"}`, borderRadius: 10, overflow: "hidden", background: "var(--ws-surface)" }}>
                <button
                  type="button"
                  onClick={() => toggleSelected(post.id)}
                  aria-pressed={selectedIds.includes(post.id)}
                  aria-label={`Select tile ${index + 1}: ${post.headline || "untitled"}`}
                  style={{ display: "block", width: "100%", padding: 0, border: 0, background: "none", cursor: "pointer" }}
                >
                  <GridTile kit={kit} post={post} index={index} />
                </button>
                <div style={{ padding: "7px 8px", display: "grid", gap: 5 }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 4 }}>
                    <span style={{ fontSize: 10, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--ws-muted)" }}>#{index + 1} {post.theme}</span>
                    <span style={{ display: "flex", gap: 3 }}>
                      <button type="button" onClick={() => move(index, -1)} disabled={index === 0} style={smallButton} aria-label={`Move tile ${index + 1} earlier`}>↑</button>
                      <button type="button" onClick={() => move(index, 1)} disabled={index === posts.length - 1} style={smallButton} aria-label={`Move tile ${index + 1} later`}>↓</button>
                    </span>
                  </div>
                  <input value={post.headline} onChange={(e) => editPost(post.id, "headline", e.target.value)} style={{ ...fieldStyle, fontSize: 11.5, padding: "4px 6px" }} maxLength={80} aria-label={`Headline for tile ${index + 1}`} />
                  <textarea value={post.caption} onChange={(e) => editPost(post.id, "caption", e.target.value)} rows={3} style={{ ...fieldStyle, fontSize: 11, padding: "4px 6px", resize: "vertical" }} maxLength={800} aria-label={`Caption for tile ${index + 1}`} />
                  <span style={{ fontSize: 10, color: isSaved ? "var(--ws-accent)" : "var(--ws-warn)" }}>{tileState}</span>
                </div>
              </div>
            );
          })}
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, borderTop: "1px solid var(--ws-line)", paddingTop: 10 }}>
          <span style={{ fontSize: 11.5, color: "var(--ws-muted)" }}>
            {chosen.length === 0 ? "Select tiles above to schedule them." : `${chosen.length} selected`}
          </span>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11.5, color: "var(--ws-muted)" }}>
            <span>First date</span>
            <input type="date" value={scheduleDate} onChange={(e) => setScheduleDate(e.target.value)} style={{ ...fieldStyle, width: "auto", padding: "4px 6px" }} />
          </label>
          <button type="button" onClick={() => void schedulePosts(chosen)} disabled={scheduling || chosen.length === 0} style={smallButton}>
            {scheduling ? "Adding…" : "Add selected to calendar"}
          </button>
          <button type="button" onClick={() => setSelectedIds([])} disabled={chosen.length === 0} style={smallButton}>Clear selection</button>
          {savedGrid && (
            <Link href={`/workspace/assets${mode === "demo" ? "?mode=demo" : ""}`} style={{ marginLeft: "auto", fontSize: 11.5, color: "var(--ws-accent)" }}>
              Open the saved grid in the asset library →
            </Link>
          )}
        </div>
      </Panel>

      {/* --------------------------------------------------------- presence */}
      <Panel
        title="Presence audit"
        hint={presence ? `${presence.filter((row) => row.status !== "unknown").length}/${presence.length} sources answered` : "No saved presence check"}
        actions={<Link href="/profile" style={{ fontSize: 12, color: "var(--ws-accent)" }}>Full evidence on the profile →</Link>}
      >
        <p style={{ margin: 0, fontSize: 11.5, lineHeight: 1.55, color: "var(--ws-muted)" }}>
          “Not checked” means the source never answered; “Not confirmed” means it answered but could not prove an
          account is yours. Neither is “no account”, and the copy above never turns either into an absence.
        </p>
        {liveError && mode === "live" && (
          <p role="status" style={{ margin: 0, fontSize: 12, color: "var(--ws-warn)" }}>{liveError} Presence is only shown from a saved profile, not guessed.</p>
        )}
        {mode === "demo" && (
          <p style={{ margin: 0, fontSize: 12, lineHeight: 1.6 }}>
            The demo agent is fictional, so there is no real presence to audit. In the live workspace this panel shows
            what each source actually answered, including the ones that could not be checked.
          </p>
        )}
        {presence && (
          <ul style={{ margin: 0, padding: 0, listStyle: "none", border: "1px solid var(--ws-line)", borderRadius: 10, overflow: "hidden" }}>
            {presence.map((row, index) => {
              const label = PRESENCE_LABEL[row.status];
              return (
                <li key={row.key} style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: 8, padding: "9px 12px", borderTop: index === 0 ? 0 : "1px solid var(--ws-line)" }}>
                  <strong style={{ width: 82, flexShrink: 0, fontSize: 12, textTransform: "capitalize" }}>{row.key === "ads" ? "Live ads" : row.key}</strong>
                  <span style={{ flex: 1, minWidth: 140, fontSize: 12.5, overflowWrap: "anywhere" }}>{row.value ?? "—"}</span>
                  <span style={{ borderRadius: 999, border: `1px solid ${label.color}44`, padding: "2px 8px", fontSize: 10.5, color: label.color }}>{label.text}</span>
                  {row.note && row.status !== "found" && (
                    <span style={{ flexBasis: "100%", fontSize: 11, color: "var(--ws-muted)" }}>{row.note}</span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {live?.social && live.social.failures.length > 0 && (
          <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-warn)" }}>
            {live.social.failures.length} source{live.social.failures.length === 1 ? "" : "s"} could not be checked — shown as “Not checked”, never as “none”.
          </p>
        )}
        {live?.portfolio && (
          <p style={{ margin: 0, fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-muted)" }}>
            {live.portfolio.matchedKey
              ? `Portfolio matched by ${{ email: "email", mls_code: "MLS code", phone: "phone" }[live.portfolio.matchedKey]}; ${live.portfolio.stats.sampleSize} sampled closings.`
              : "The saved portfolio could not be matched to this agent, so no sales history is used in any copy or tile."}
          </p>
        )}
        {live?.dossier && (
          <p style={{ margin: 0, fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-muted)" }}>
            Public record: {live.dossier.sources.length} cited source{live.dossier.sources.length === 1 ? "" : "s"}
            {live.dossier.failed.length > 0 && `, ${live.dossier.failed.length} page${live.dossier.failed.length === 1 ? "" : "s"} could not be read`}
            {live.dossier.unattributed.length > 0 && `, ${live.dossier.unattributed.length} named the agent but nothing else (a namesake)`}.
            Read the cited write-up on the <Link href="/profile" style={{ color: "var(--ws-accent)" }}>profile</Link>.
          </p>
        )}
      </Panel>

      {/* ---------------------------------------------------- strategy tasks */}
      <Panel
        title="Strategy tasks → calendar"
        hint={strategy ? `${savedStrategyJobs.length} saved task${savedStrategyJobs.length === 1 ? "" : "s"}` : "No saved strategy yet"}
        actions={<Link href="/profile" style={{ fontSize: 12, color: "var(--ws-accent)" }}>View the strategy document →</Link>}
      >
        <p style={{ margin: 0, fontSize: 11.5, lineHeight: 1.55, color: "var(--ws-muted)" }}>
          The strategy is generated on the agent profile page, not here. This panel reads the saved one and turns chosen
          tasks into draft calendar events at dates you set; it never regenerates or republishes anything.
        </p>
        {!strategy && (
          <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6 }}>
            {mode === "demo"
              ? "The demo workspace has no saved strategy; the calendar already holds its seeded events."
              : "No strategy is saved yet. Generate one from the agent profile, then come back to schedule its tasks."}
          </p>
        )}
        {strategy && savedStrategyJobs.length > 0 && (
          <>
            {strategy.summary && <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.6 }}>{strategy.summary}</p>}
            <div style={{ display: "grid", gap: 6 }}>
              {savedStrategyJobs.map((task) => (
                <div key={task.key} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, border: "1px solid var(--ws-line)", borderRadius: 8, padding: "7px 9px" }}>
                  <span style={{ fontSize: 10.5, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--ws-muted)", width: 60, flexShrink: 0 }}>{task.week}</span>
                  <span style={{ flex: 1, minWidth: 160, fontSize: 12, lineHeight: 1.5 }}>{task.title}</span>
                  <input
                    type="date"
                    aria-label={`Date for ${task.title.slice(0, 40)}`}
                    value={taskDates[task.key] ?? scheduleDate}
                    onChange={(e) => setTaskDates((current) => ({ ...current, [task.key]: e.target.value }))}
                    style={{ ...fieldStyle, width: "auto", padding: "4px 6px", fontSize: 11.5 }}
                  />
                  <button
                    type="button"
                    onClick={() => void saveStrategyTasks([task])}
                    disabled={savingTasks}
                    style={smallButton}
                  >
                    Add to calendar
                  </button>
                </div>
              ))}
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              <button type="button" onClick={() => void saveStrategyTasks(savedStrategyJobs)} disabled={savingTasks} className="ws-btn-primary" style={{ padding: "6px 12px", borderRadius: 7, fontSize: 11.5 }}>
                {savingTasks ? "Adding…" : `Add all ${savedStrategyJobs.length} tasks to calendar`}
              </button>
            </div>
          </>
        )}
        {taskNotice && <p role="status" style={{ margin: 0, fontSize: 12, color: "var(--ws-accent)" }}>{taskNotice}</p>}
        {taskFailure && <p role="alert" style={{ margin: 0, fontSize: 12, color: "var(--ws-danger)" }}>{taskFailure}</p>}
      </Panel>
    </div>
  );
}

export default AgentStudio;
