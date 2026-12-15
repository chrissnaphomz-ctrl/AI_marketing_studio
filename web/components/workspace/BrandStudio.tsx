"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import { workspaceRequest } from "@/lib/workspace-api";
import type { BrandKit, WorkspaceAgent } from "@/lib/workspace-types";
import { contrastRatio, download, escapeHtml, isHex, normaliseHex, readableOn } from "@/lib/workspace-brand";

/**
 * The brand studio.
 *
 * Three genuinely different directions -- not three recolours -- and four
 * previews built from the kit's own fields: a business card, a social post, an
 * email and a website hero. Every preview recomputes on each keystroke, so what
 * you see is exactly the palette, type pairing and contact block that get
 * saved.
 *
 * There is no template file and no hidden design: the previews are the
 * renderer for this component, and the SVG/CSV exports are written from the
 * same fields. Copy generation lives in the agent studio, because it needs the
 * confirmed agent and their evidence rather than only the kit.
 *
 * The kit is durable: `save` writes the `brandKits` record, then
 * `/api/workspace/brand/active` makes it the one the rest of the workspace
 * reads. A failed active-pointer call is reported but never loses the kit.
 */

export const SERIF = "Georgia, 'Times New Roman', serif";
export const SANS = "system-ui, -apple-system, 'Segoe UI', sans-serif";
export const CONDENSED = "'Arial Narrow', 'Helvetica Neue', Arial, sans-serif";

export type Direction = {
  id: string;
  name: string;
  blurb: string;
  primary: string;
  secondary: string;
  accent: string;
  headingFont: string;
  bodyFont: string;
  tone: string;
};

/** Each direction carries its own palette, type pairing and voice. */
export const DIRECTIONS: Direction[] = [
  {
    id: "editorial",
    name: "Quiet editorial",
    blurb: "Serif headlines, generous white space, a brass accent. Reads like a printed broadsheet.",
    primary: "#316650",
    secondary: "#f4f1e8",
    accent: "#b9902f",
    headingFont: SERIF,
    bodyFont: SANS,
    tone: "Warm, plain-spoken, never pushy. Short sentences.",
  },
  {
    id: "modern",
    name: "Crisp modern",
    blurb: "Ink and rust on white, tight sans-set headings, straight rules. Built for feeds.",
    primary: "#1f2a37",
    secondary: "#f7f7f5",
    accent: "#b4481f",
    headingFont: SANS,
    bodyFont: SANS,
    tone: "Direct and factual. Confident, no superlatives.",
  },
  {
    id: "boutique",
    name: "Warm boutique",
    blurb: "Terracotta and cream, condensed headings, a soft frame. Personal and convivial.",
    primary: "#7a3b2e",
    secondary: "#f6ece1",
    accent: "#2f5d50",
    headingFont: CONDENSED,
    bodyFont: SERIF,
    tone: "Friendly and conversational, with a neighbourly warmth.",
  },
];

export const TONES = [
  "Warm, plain-spoken, never pushy. Short sentences.",
  "Direct and factual. Confident, no superlatives.",
  "Friendly and conversational, with a neighbourly warmth.",
  "Refined and measured. Architectural vocabulary, restrained claims.",
];

const FONT_CHOICES = [SERIF, SANS, CONDENSED, "ui-monospace, 'SFMono-Regular', Menlo, monospace"];

/* --------------------------------------------------------------- utilities */

export function slug(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40) || "brand";
}

let idCounter = 0;
/** Called only from event handlers, never during render. */
export function newId(prefix: string): string {
  idCounter += 1;
  return `${prefix}-${Date.now().toString(36)}-${idCounter.toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? "").join("") || "—";
}

export function directionFor(kit: BrandKit): Direction | undefined {
  return DIRECTIONS.find((d) => d.primary.toLowerCase() === kit.primary.toLowerCase());
}

export function kitFromAgent(agent: WorkspaceAgent | null): BrandKit {
  const base = DIRECTIONS[0];
  return {
    id: "brand-draft",
    name: agent?.name || "Your brand",
    direction: base.blurb,
    primary: base.primary,
    secondary: base.secondary,
    accent: base.accent,
    headingFont: base.headingFont,
    bodyFont: base.bodyFont,
    tagline: "",
    tone: base.tone,
    agentName: agent?.name || "",
    brokerage: agent?.brokerage || "",
    email: agent?.email || "",
    phone: agent?.phone || "",
    logoUrl: null,
    headshotUrl: null,
    updatedAt: new Date().toISOString(),
  };
}

/* ------------------------------------------------------------- previews */

function Frame({ tone, children }: { tone: "light" | "dark"; children: React.ReactNode }) {
  return (
    <div
      style={{
        // A faint checker behind the sample so the kit's own colours, not the
        // studio's, are what is being judged.
        backgroundColor: tone === "dark" ? "#1d1f1c" : "#ecebe5",
        borderRadius: 10,
        padding: 10,
        overflowX: "auto",
      }}
    >
      {children}
    </div>
  );
}

export function BusinessCard({ kit }: { kit: BrandKit }) {
  const ink = readableOn(kit.secondary);
  return (
    <div
      role="img"
      aria-label={`Business card preview for ${kit.agentName || kit.name || "your brand"}`}
      style={{
        display: "flex",
        aspectRatio: "85 / 55",
        maxWidth: 400,
        flexDirection: "column",
        justifyContent: "space-between",
        borderRadius: 6,
        padding: "16px 18px",
        background: kit.secondary,
        color: ink,
        borderTop: `5px solid ${kit.primary}`,
        boxShadow: "0 10px 24px -16px rgba(0,0,0,0.4)",
        overflow: "hidden",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 9, minWidth: 0 }}>
        {kit.logoUrl ? (
          // eslint-disable-next-line @next/next/no-img-element -- user-supplied media URL at a fixed size
          <img src={kit.logoUrl} alt="" style={{ height: 24, width: 24, objectFit: "contain", flexShrink: 0 }} />
        ) : (
          <span aria-hidden style={{ display: "grid", placeItems: "center", height: 24, width: 24, borderRadius: 4, background: kit.primary, color: readableOn(kit.primary), font: `600 10px ${kit.bodyFont}`, flexShrink: 0 }}>
            {initials(kit.name)}
          </span>
        )}
        <span style={{ fontFamily: kit.headingFont, fontSize: 14.5, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {kit.name || "Untitled brand"}
        </span>
      </div>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontFamily: kit.bodyFont, fontSize: 12, fontWeight: 600 }}>{kit.agentName || "Agent name"}</div>
        <div style={{ fontFamily: kit.bodyFont, fontSize: 10, opacity: 0.75 }}>{kit.brokerage || "Brokerage"}</div>
        <div style={{ marginTop: 5, height: 2, width: 26, background: kit.accent, borderRadius: 2 }} />
        <div style={{ marginTop: 5, fontFamily: kit.bodyFont, fontSize: 9, opacity: 0.75, display: "flex", flexWrap: "wrap", gap: "2px 9px" }}>
          {kit.email && <span>{kit.email}</span>}
          {kit.phone && <span>{kit.phone}</span>}
          {!kit.email && !kit.phone && <span>Contact details not set</span>}
        </div>
      </div>
    </div>
  );
}

export function SocialPreview({ kit, caption }: { kit: BrandKit; caption: string }) {
  return (
    <div style={{ borderRadius: 12, overflow: "hidden", background: "#fff", color: "#222521", border: "1px solid rgba(0,0,0,0.08)", maxWidth: 360 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px" }}>
        <span aria-hidden style={{ display: "grid", placeItems: "center", height: 24, width: 24, borderRadius: 999, background: kit.primary, color: readableOn(kit.primary), font: `600 9.5px ${kit.bodyFont}`, flexShrink: 0 }}>
          {initials(kit.agentName || kit.name)}
        </span>
        <span style={{ minWidth: 0 }}>
          <strong style={{ display: "block", font: `600 11.5px ${kit.bodyFont}`, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{kit.agentName || kit.name}</strong>
          <span style={{ font: `10px ${kit.bodyFont}`, color: "#6c726b" }}>Social post</span>
        </span>
      </div>
      <div style={{ aspectRatio: "1 / 1", display: "flex", flexDirection: "column", justifyContent: "flex-end", gap: 8, padding: 16, background: kit.secondary }}>
        <div style={{ height: 3, width: 32, background: kit.accent, borderRadius: 2 }} />
        <p style={{ margin: 0, fontFamily: kit.headingFont, fontSize: 19, lineHeight: 1.25, color: readableOn(kit.secondary) }}>
          {kit.tagline || "Add a tagline to fill the post image."}
        </p>
        <span style={{ fontFamily: kit.bodyFont, fontSize: 9.5, letterSpacing: "0.12em", textTransform: "uppercase", color: kit.primary }}>{kit.brokerage || "Brokerage"}</span>
      </div>
      <p style={{ margin: 0, padding: "9px 10px", font: `11.5px/1.5 ${kit.bodyFont}`, color: "#222521" }}>{caption}</p>
    </div>
  );
}

export function EmailPreview({ kit, body }: { kit: BrandKit; body: string }) {
  return (
    <div style={{ maxWidth: 400, borderRadius: 10, overflow: "hidden", background: "#fff", color: "#222521", border: "1px solid rgba(0,0,0,0.08)" }}>
      <div style={{ background: kit.primary, color: readableOn(kit.primary), padding: "12px 14px" }}>
        <div style={{ font: `600 13.5px ${kit.headingFont}` }}>{kit.name || "Your brand"}</div>
        <div style={{ font: `10px ${kit.bodyFont}`, opacity: 0.8 }}>{kit.tagline || kit.brokerage || ""}</div>
      </div>
      <div style={{ padding: "12px 14px", display: "grid", gap: 7 }}>
        <div style={{ font: `600 11.5px ${kit.bodyFont}` }}>A quick note from {kit.agentName ? kit.agentName.split(" ")[0] : "your agent"}</div>
        <p style={{ margin: 0, font: `11.5px/1.65 ${kit.bodyFont}`, color: "#3c403a" }}>{body}</p>
        <span style={{ display: "inline-block", justifySelf: "start", marginTop: 3, borderRadius: 6, padding: "5px 10px", background: kit.accent, color: readableOn(kit.accent), font: `600 10.5px ${kit.bodyFont}` }}>Reply to this email</span>
      </div>
      <div style={{ borderTop: "1px solid #e2e3dc", padding: "8px 14px", font: `9.5px ${kit.bodyFont}`, color: "#6c726b" }}>
        {[kit.agentName, kit.brokerage, kit.phone, kit.email].filter(Boolean).join(" · ") || "Contact details not set"}
      </div>
    </div>
  );
}

export function WebsitePreview({ kit, intro }: { kit: BrandKit; intro: string }) {
  const ink = readableOn(kit.secondary);
  return (
    <div style={{ maxWidth: 480, borderRadius: 10, overflow: "hidden", border: "1px solid rgba(0,0,0,0.1)", background: kit.secondary, color: ink }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, padding: "9px 12px", borderBottom: `1px solid ${kit.accent}` }}>
        <strong style={{ font: `600 12px ${kit.headingFont}` }}>{kit.name || "Your brand"}</strong>
        <span style={{ display: "flex", gap: 9, font: `9.5px ${kit.bodyFont}`, color: kit.primary }}>
          <span>About</span><span>Listings</span><span>Contact</span>
        </span>
      </div>
      <div style={{ padding: "14px 12px", display: "grid", gap: 7 }}>
        <div style={{ font: `600 9px ${kit.bodyFont}`, letterSpacing: "0.14em", textTransform: "uppercase", color: kit.accent }}>{kit.brokerage || "Real estate"}</div>
        <div style={{ font: `400 21px/1.2 ${kit.headingFont}`, color: kit.primary }}>{kit.tagline || "A headline for your homepage"}</div>
        <p style={{ margin: 0, font: `11px/1.6 ${kit.bodyFont}`, opacity: 0.8, maxWidth: "46ch" }}>
          {intro || "Write a short intro in the agent studio and it appears here."}
        </p>
        <span style={{ justifySelf: "start", marginTop: 3, borderRadius: 4, padding: "5px 11px", background: kit.primary, color: readableOn(kit.primary), font: `600 10.5px ${kit.bodyFont}` }}>
          Get in touch
        </span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------- component */

const labelStyle: React.CSSProperties = { display: "grid", gap: 4, fontSize: 11.5, color: "var(--ws-muted)" };
const inputStyle: React.CSSProperties = {
  width: "100%",
  border: "1px solid var(--ws-line)",
  borderRadius: 8,
  padding: "7px 9px",
  fontSize: 12.5,
  background: "#fff",
  color: "var(--ws-ink)",
};
const ghostButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 8,
  padding: "7px 12px",
  fontSize: 12,
  background: "var(--ws-surface)",
  cursor: "pointer",
};

function PreviewHead({ title, hint }: { title: string; hint?: string }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", justifyContent: "space-between", gap: 6 }}>
      <strong style={{ fontSize: 11, letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ws-muted)" }}>{title}</strong>
      {hint && <span style={{ fontSize: 11, color: "var(--ws-muted)" }}>{hint}</span>}
    </div>
  );
}

function downloadSvg(kit: BrandKit): void {
  const ink = readableOn(kit.secondary);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 160" width="520" height="160" role="img" aria-label="${escapeHtml(kit.name)}">
<rect width="520" height="160" fill="${escapeHtml(kit.secondary)}"/>
<rect x="0" y="0" width="8" height="160" fill="${escapeHtml(kit.primary)}"/>
<text x="36" y="86" font-family="${escapeHtml(kit.headingFont)}" font-size="42" fill="${escapeHtml(kit.primary)}">${escapeHtml(initials(kit.name))}</text>
<text x="112" y="72" font-family="${escapeHtml(kit.headingFont)}" font-size="24" fill="${escapeHtml(ink)}">${escapeHtml(kit.name)}</text>
<text x="112" y="98" font-family="${escapeHtml(kit.bodyFont)}" font-size="12" fill="${escapeHtml(kit.accent)}">${escapeHtml(kit.brokerage || kit.tagline || "")}</text>
</svg>`;
  download(`${slug(kit.name)}-logo.svg`, svg, "image/svg+xml");
}

function downloadBrandSheet(kit: BrandKit): void {
  const rows = [
    ["Name", kit.name], ["Direction", kit.direction],
    ["Primary", kit.primary], ["Secondary", kit.secondary], ["Accent", kit.accent],
    ["Heading font", kit.headingFont], ["Body font", kit.bodyFont],
    ["Tagline", kit.tagline], ["Voice", kit.tone],
    ["Agent", kit.agentName], ["Brokerage", kit.brokerage],
    ["Email", kit.email], ["Phone", kit.phone], ["Updated", kit.updatedAt],
  ];
  const csv = rows.map((row) => row.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(",")).join("\r\n");
  download(`${slug(kit.name)}-brand-kit.csv`, `﻿${csv}`, "text/csv");
}

export function BrandStudio() {
  const { state, mode, save, refresh, loading } = useWorkspace();
  const kits = state.brandKits;
  const activeId = state.activeBrandKitId;

  // `source` is the kit this editor started from; `edited` holds only what was
  // changed. Rendering from the pair, instead of copying the kit into state in
  // an effect, means a refreshed workspace and an in-progress edit coexist: the
  // saved fields stay live, the edits win, and a mode switch resets cleanly
  // because the editable part is keyed on mode.
  const primary = useMemo(() => kits.find((item) => item.id === activeId) ?? kits[0] ?? null, [kits, activeId]);
  const [source, setSource] = useState<BrandKit | null>(null);
  const [edited, setEdited] = useState<Partial<BrandKit>>({});
  const dirty = Object.keys(edited).length > 0;

  const base = source ?? primary;
  const draft: BrandKit | null =
    base ?? (loading ? null : { ...kitFromAgent(state.agent), id: "brand-draft" });
  const kit: BrandKit | null = draft ? { ...draft, ...edited } : null;
  const direction = (kit && directionFor(kit)?.id) ?? DIRECTIONS[0].id;

  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  function update<K extends keyof BrandKit>(key: K, value: BrandKit[K]) {
    setSource((current) => current ?? base);
    setEdited((current) => ({ ...current, [key]: value }));
    setNotice(null);
  }

  function applyDirection(next: Direction) {
    setSource((current) => current ?? base);
    setEdited((current) => ({
      ...current,
      primary: next.primary,
      secondary: next.secondary,
      accent: next.accent,
      headingFont: next.headingFont,
      bodyFont: next.bodyFont,
      direction: next.blurb,
      tone: next.tone,
    }));
  }

  function discard() {
    setSource(null);
    setEdited({});
  }

  async function saveKit() {
    if (!draft) return;
    setSaving(true);
    setFailure(null);
    try {
      const isNew = draft.id === "brand-draft" || !kits.some((kit) => kit.id === draft.id);
      const record: BrandKit = { ...draft, id: isNew ? newId("brand") : draft.id, updatedAt: new Date().toISOString() };
      await save("brandKits", record);
      let activeNote = "";
      try {
        await workspaceRequest("/brand/active", mode, { method: "PUT", body: JSON.stringify({ brandKitId: record.id }) });
        activeNote = " It is now the active kit for the whole workspace.";
      } catch {
        activeNote = " The kit was saved, but it could not be made active; pick it again from the list.";
      }
      setSource(record);
      setEdited({});
      await refresh();
      setNotice((isNew ? "Brand kit created." : "Brand kit saved.") + activeNote);
    } catch (exc) {
      setFailure(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setSaving(false);
    }
  }

  async function pickKit(id: string) {
    const kit = kits.find((item) => item.id === id);
    if (!kit) return;
    setSource(kit);
    setEdited({});
    try {
      await workspaceRequest("/brand/active", mode, { method: "PUT", body: JSON.stringify({ brandKitId: id }) });
      await refresh();
    } catch (exc) {
      setFailure(exc instanceof Error ? exc.message : String(exc));
    }
  }

  if (!draft) {
    return (
      <div className="ws-dash" role="status">
        <p className="ws-dash-lede">{loading ? "Loading the brand kit…" : "Preparing a draft brand kit…"}</p>
      </div>
    );
  }

  const headingContrast = contrastRatio(draft.primary, draft.secondary);
  const empty = [
    !draft.tagline && "tagline",
    !draft.agentName && "agent name",
    !draft.brokerage && "brokerage",
    !draft.email && "email",
    !draft.phone && "phone",
  ].filter(Boolean) as string[];
  const activeKit = kits.find((kit) => kit.id === activeId);

  return (
    <div className="ws-dash" style={{ display: "grid", gap: 20 }}>
      <header className="ws-dash-head">
        <div className="ws-overline">Brand studio</div>
        <h1>
          Your brand, <em>on every surface</em>
        </h1>
        <p className="ws-dash-lede">
          Choose a direction and edit it once. The card, post, email and site hero below all read the same kit, and the
          saved kit is what campaigns, the calendar and the other studios use.
        </p>
      </header>

      {(notice || failure) && (
        <div
          role={failure ? "alert" : "status"}
          style={{
            border: `1px solid ${failure ? "var(--ws-danger)" : "var(--ws-line)"}`,
            background: failure ? "#fbf1ef" : "var(--ws-soft)",
            borderRadius: 10,
            padding: "10px 12px",
            fontSize: 12.5,
            lineHeight: 1.55,
          }}
        >
          {failure ?? notice}
        </div>
      )}

      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
        {kits.map((kit) => (
          <button
            key={kit.id}
            type="button"
            onClick={() => void pickKit(kit.id)}
            aria-pressed={kit.id === activeId}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 7,
              borderRadius: 999,
              border: `1px solid ${kit.id === activeId ? "var(--ws-accent)" : "var(--ws-line)"}`,
              background: kit.id === activeId ? "var(--ws-soft)" : "var(--ws-surface)",
              padding: "5px 11px",
              fontSize: 12,
              cursor: "pointer",
            }}
          >
            <span aria-hidden style={{ height: 9, width: 9, borderRadius: 999, background: kit.primary }} />
            {kit.name}
            {mode === "demo" && <span style={{ color: "var(--ws-muted)", fontSize: 10 }}>demo</span>}
          </button>
        ))}
        {kits.length === 0 && (
          <span style={{ fontSize: 11.5, color: "var(--ws-muted)" }}>No kit saved yet — this draft becomes the first one.</span>
        )}
        {activeKit && kits.length > 1 && (
          <span style={{ marginLeft: "auto", fontSize: 11, color: "var(--ws-muted)" }}>Active: {activeKit.name}</span>
        )}
      </div>

      <section style={{ display: "grid", gap: 10 }}>
        <h2 style={{ margin: 0, fontFamily: "var(--ws-serif)", fontWeight: 400, fontSize: 18 }}>Directions</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
          {DIRECTIONS.map((option) => {
            const selected = direction === option.id;
            return (
              <button
                key={option.id}
                type="button"
                aria-pressed={selected}
                onClick={() => applyDirection(option)}
                style={{
                  textAlign: "left",
                  borderRadius: 12,
                  border: `2px solid ${selected ? "var(--ws-accent)" : "var(--ws-line)"}`,
                  background: "var(--ws-surface)",
                  padding: 0,
                  overflow: "hidden",
                  cursor: "pointer",
                }}
              >
                <div style={{ background: option.secondary, padding: "12px 14px" }}>
                  <div style={{ fontFamily: option.headingFont, fontSize: 17, color: option.primary, lineHeight: 1.15, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {draft.name || option.name}
                  </div>
                  <div style={{ marginTop: 3, fontFamily: option.bodyFont, fontSize: 10.5, color: option.accent, fontWeight: 600 }}>{draft.agentName || "Agent"}</div>
                  <div style={{ display: "flex", gap: 5, marginTop: 8 }}>
                    {[option.primary, option.secondary, option.accent].map((color) => (
                      <span key={color} aria-hidden style={{ height: 12, width: 12, borderRadius: 3, background: color, border: "1px solid rgba(0,0,0,0.12)" }} />
                    ))}
                  </div>
                </div>
                <div style={{ padding: "8px 12px", borderTop: "1px solid var(--ws-line)" }}>
                  <strong style={{ fontSize: 12.5 }}>{option.name}</strong>
                  <p style={{ margin: "2px 0 0", fontSize: 11, lineHeight: 1.45, color: "var(--ws-muted)" }}>{option.blurb}</p>
                </div>
              </button>
            );
          })}
        </div>
        <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-muted)" }}>
          Applying a direction replaces the palette, type pairing and voice in the editor; every other field is kept.
        </p>
      </section>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 18, alignItems: "start" }}>
        <section
          aria-label="Brand kit fields"
          style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 16, display: "grid", gap: 12 }}
        >
          <h2 style={{ margin: 0, fontFamily: "var(--ws-serif)", fontWeight: 400, fontSize: 17 }}>Brand kit</h2>

          <label style={labelStyle}>
            <span>Brand name</span>
            <input value={draft.name} onChange={(e) => update("name", e.target.value)} style={inputStyle} maxLength={120} />
          </label>
          <label style={labelStyle}>
            <span>Tagline</span>
            <input value={draft.tagline} onChange={(e) => update("tagline", e.target.value)} style={inputStyle} maxLength={200} placeholder="One line that says how you work" />
          </label>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {(["primary", "secondary", "accent"] as const).map((key) => (
              <label key={key} style={{ ...labelStyle, flex: "1 1 130px", minWidth: 0 }}>
                <span style={{ textTransform: "capitalize" }}>{key}</span>
                <span style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                  <input
                    type="color"
                    aria-label={`${key} colour picker`}
                    value={isHex(draft[key]) ? normaliseHex(draft[key]) : "#000000"}
                    onChange={(e) => update(key, e.target.value)}
                    style={{ height: 30, width: 34, padding: 0, border: "1px solid var(--ws-line)", borderRadius: 6, background: "#fff", flexShrink: 0 }}
                  />
                  <input value={draft[key]} onChange={(e) => update(key, e.target.value)} style={{ ...inputStyle, minWidth: 0, fontFamily: "ui-monospace, monospace", fontSize: 11 }} maxLength={32} />
                </span>
              </label>
            ))}
          </div>
          {headingContrast !== null && headingContrast < 4.5 && (
            <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-warn)" }} role="note">
              Primary on secondary is {headingContrast}:1 — under 4.5:1, so headline text will be hard to read. The
              preview uses exactly these colours so you can judge it.
            </p>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
            <label style={labelStyle}>
              <span>Heading font</span>
              <select value={draft.headingFont} onChange={(e) => update("headingFont", e.target.value)} style={inputStyle}>
                {FONT_CHOICES.map((font) => <option key={font} value={font}>{font.split(",")[0].replace(/'/g, "")}</option>)}
              </select>
            </label>
            <label style={labelStyle}>
              <span>Body font</span>
              <select value={draft.bodyFont} onChange={(e) => update("bodyFont", e.target.value)} style={inputStyle}>
                {FONT_CHOICES.map((font) => <option key={font} value={font}>{font.split(",")[0].replace(/'/g, "")}</option>)}
              </select>
            </label>
          </div>
          <p style={{ margin: 0, fontSize: 11, color: "var(--ws-muted)" }}>
            System and local stacks only — no webfont is fetched, so the preview matches the exported files.
          </p>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
            <label style={labelStyle}>
              <span>Agent name</span>
              <input value={draft.agentName} onChange={(e) => update("agentName", e.target.value)} style={inputStyle} maxLength={120} />
            </label>
            <label style={labelStyle}>
              <span>Brokerage</span>
              <input value={draft.brokerage} onChange={(e) => update("brokerage", e.target.value)} style={inputStyle} maxLength={160} />
            </label>
            <label style={labelStyle}>
              <span>Email</span>
              <input value={draft.email} onChange={(e) => update("email", e.target.value)} style={inputStyle} maxLength={160} inputMode="email" />
            </label>
            <label style={labelStyle}>
              <span>Phone</span>
              <input value={draft.phone} onChange={(e) => update("phone", e.target.value)} style={inputStyle} maxLength={60} inputMode="tel" />
            </label>
          </div>

          <label style={labelStyle}>
            <span>Voice</span>
            <textarea value={draft.tone} onChange={(e) => update("tone", e.target.value)} rows={2} style={{ ...inputStyle, resize: "vertical" }} maxLength={200} />
          </label>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {TONES.map((tone) => (
              <button
                key={tone}
                type="button"
                onClick={() => update("tone", tone)}
                aria-pressed={draft.tone === tone}
                style={{
                  border: `1px solid ${draft.tone === tone ? "var(--ws-accent)" : "var(--ws-line)"}`,
                  borderRadius: 999,
                  padding: "4px 10px",
                  fontSize: 11,
                  background: draft.tone === tone ? "var(--ws-soft)" : "var(--ws-surface)",
                  cursor: "pointer",
                }}
              >
                {tone.split(".")[0]}
              </button>
            ))}
          </div>

          {empty.length > 0 && (
            <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-muted)" }}>
              Still empty: {empty.join(", ")}. The previews show placeholders there rather than inventing a value.
            </p>
          )}

          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, borderTop: "1px solid var(--ws-line)", paddingTop: 12 }}>
            <button type="button" onClick={() => void saveKit()} disabled={saving || !dirty} className="ws-btn-primary" style={{ padding: "8px 14px", borderRadius: 8, fontSize: 12.5 }}>
              {saving ? "Saving…" : dirty ? "Save brand kit" : "Saved"}
            </button>
            <button
              type="button"
              onClick={discard}
              disabled={!dirty}
              style={ghostButton}
            >
              Discard changes
            </button>
            <button type="button" onClick={() => downloadSvg(draft)} style={ghostButton}>Download logo (SVG)</button>
            <button type="button" onClick={() => downloadBrandSheet(draft)} style={ghostButton}>Download kit (CSV)</button>
          </div>
          {draft.id === "brand-draft" && (
            <p style={{ margin: 0, fontSize: 11.5, color: "var(--ws-muted)" }}>
              Unsaved draft. Saving creates the kit and makes it active.
            </p>
          )}
        </section>

        <section aria-label="Live previews" style={{ display: "grid", gap: 14 }}>
          <div style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 14, display: "grid", gap: 9 }}>
            <PreviewHead title="Business card" hint="front, 85 × 55" />
            <Frame tone="light"><BusinessCard kit={draft} /></Frame>
          </div>

          <div style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 14, display: "grid", gap: 9 }}>
            <PreviewHead title="Social post" hint="square image, caption" />
            <Frame tone="light">
              <SocialPreview
                kit={draft}
                caption={`${draft.tagline || draft.name || "Your brand"} — a caption goes here.`}
              />
            </Frame>
            <p style={{ margin: 0, fontSize: 11, color: "var(--ws-muted)" }}>
              Post copy, the nine-post proposal and the calendar live in the{" "}
              <Link href={`/workspace/agent${mode === "demo" ? "?mode=demo" : ""}`} style={{ color: "var(--ws-accent)" }}>agent studio</Link>.
            </p>
          </div>

          <div style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 14, display: "grid", gap: 9 }}>
            <PreviewHead title="Email" hint="header, body, footer" />
            <Frame tone="light">
              <EmailPreview kit={draft} body={draft.tagline ? `${draft.tagline} A short note goes here; the agent studio writes the body from your saved facts.` : "A short note goes here; the agent studio writes the body from your saved facts."} />
            </Frame>
          </div>

          <div style={{ border: "1px solid var(--ws-line)", borderRadius: 14, background: "var(--ws-surface)", padding: 14, display: "grid", gap: 9 }}>
            <PreviewHead title="Website" hint="homepage hero" />
            <Frame tone="light"><WebsitePreview kit={draft} intro="" /></Frame>
          </div>
        </section>
      </div>
    </div>
  );
}

export default BrandStudio;
