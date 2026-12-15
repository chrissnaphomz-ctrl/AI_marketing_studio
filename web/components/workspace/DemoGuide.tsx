"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import { workspaceRequest } from "@/lib/workspace-api";
import type { WorkspaceMode, WorkspaceState } from "@/lib/workspace-types";

/**
 * A guided five-minute tour of the workspace.
 *
 * Every step is a real destination with real data behind it: the tour reads
 * the loaded workspace state to say which listing, brand and campaign you will
 * be looking at, and it links to the actual tool routes rather than describing
 * them. In demo mode it also offers the one state change a tour needs — a
 * demo-only reset — and says plainly what the demo cannot do.
 *
 * Progress is kept in memory for the visit; nothing is written to storage and
 * no call is made until the person asks for the reset.
 */

type Step = {
  id: string;
  title: string;
  minutes: number;
  href: string;
  action: string;
  detail: string;
  look: string;
  /** A grounded line from the current workspace state, or null. */
  present: (state: WorkspaceState, mode: WorkspaceMode) => string | null;
};

const STEPS: Step[] = [
  {
    id: "dashboard",
    title: "Start at the dashboard",
    minutes: 0.5,
    href: "/workspace",
    action: "Open the dashboard",
    detail:
      "Three studio cards and the activity feed. Counts and dates here come straight from the saved records — a missing fact prints as a dash, never a zero.",
    look: "The lede sentence names the property in focus; the cards show its brand, price and campaign.",
    present: (state) => {
      const property = state.properties[0];
      if (!property) return null;
      return `“${property.address}” is the listing in focus right now.`;
    },
  },
  {
    id: "brand",
    title: "Read the brand kit",
    minutes: 0.5,
    href: "/workspace/brand",
    action: "Open the brand studio",
    detail:
      "Colour, type and voice live in one kit, and everything else inherits it. Change the accent colour here and the design, site and deck follow.",
    look: "Three swatches, two font stacks and a tone line. All local or system fonts — no webfont download.",
    present: (state) => {
      const kit =
        state.brandKits.find((item) => item.id === state.activeBrandKitId) ??
        state.brandKits[0];
      if (!kit) return null;
      return `Active kit: ${kit.name} — ${kit.primary} · ${kit.secondary} · ${kit.accent}.`;
    },
  },
  {
    id: "property",
    title: "Walk the property record",
    minutes: 1,
    href: "/workspace/properties",
    action: "Open the property studio",
    detail:
      "This is where the facts live: address, price, beds, baths, square footage, features and the photo set. Every other surface reads from here, so correcting a number once fixes it everywhere.",
    look: "The fact strip and the photo grid. A field that was never saved stays empty instead of becoming a zero.",
    present: (state) => {
      const property = state.properties[0];
      if (!property) return null;
      const facts = [
        property.price === null ? null : `$${property.price.toLocaleString()}`,
        property.beds === null ? null : `${property.beds} bd`,
        property.baths === null ? null : `${property.baths} ba`,
        property.sqft === null ? null : `${property.sqft.toLocaleString()} sq ft`,
      ].filter(Boolean);
      return `${property.photos.length} photo${property.photos.length === 1 ? "" : "s"} on record${facts.length ? ` · ${facts.join(" · ")}` : ""}.`;
    },
  },
  {
    id: "content",
    title: "Draft the words",
    minutes: 0.5,
    href: "/workspace/content",
    action: "Open the content studio",
    detail:
      "Channel copy is built from the property facts in a template. The AI option is a separate, explicit choice; template output is never presented as generated text.",
    look: "The fair-housing screen on each draft, and the clear label saying whether a template or a model wrote it.",
    present: (state) => {
      const copies = state.assets.filter((asset) => asset.kind === "copy");
      return copies.length === 0
        ? "No copy saved yet — this step is where the first one is made."
        : `${copies.length} copy asset${copies.length === 1 ? "" : "s"} already in the library.`;
    },
  },
  {
    id: "design",
    title: "See the artwork",
    minutes: 0.5,
    href: "/workspace/design",
    action: "Open the design studio",
    detail:
      "Designs are drawn in the browser from the brand kit. In the demo, the property pictures are locally generated illustrations — labelled as such on every image.",
    look: "The brand colours in the layout, and the disclosure line on the picture inside the design.",
    present: (state) => {
      const designs = state.assets.filter((asset) => asset.kind === "design");
      return designs.length
        ? `${designs.length} design asset${designs.length === 1 ? "" : "s"} ready to edit.`
        : null;
    },
  },
  {
    id: "campaign",
    title: "Assemble the launch",
    minutes: 0.5,
    href: "/workspace/campaigns",
    action: "Open the campaign studio",
    detail:
      "A campaign ties a brief, a channel list and the assets that carry it. In demo and template mode it renders deterministically; the AI route is opt-in and never runs in demo.",
    look: "The brief fields — message, headline, selling points — and the asset slots that reuse them.",
    present: (state) => {
      const campaign = state.campaigns[0];
      if (!campaign) return null;
      return `“${campaign.name}” · ${campaign.channels.length} channel${campaign.channels.length === 1 ? "" : "s"} · status ${campaign.status}.`;
    },
  },
  {
    id: "calendar",
    title: "Lay it on a calendar",
    minutes: 0.25,
    href: "/workspace/calendar",
    action: "Open the calendar",
    detail:
      "Dates, channels and captions in one place. Status is a local label — “planned” means scheduled here, not published anywhere.",
    look: "The status column: draft, review, approved, planned, published_manual. Nothing posts itself.",
    present: (state) => {
      const events = state.events;
      if (events.length === 0) return null;
      const next = events
        .map((event) => event.date)
        .filter(Boolean)
        .sort()[0];
      return `${events.length} entr${events.length === 1 ? "y" : "ies"}${next ? `, earliest ${next}` : ""}.`;
    },
  },
  {
    id: "present",
    title: "Present it to the seller",
    minutes: 0.75,
    href: "/workspace/presentation",
    action: "Open the presentation",
    detail:
      "The last step is the seller conversation: a deck built from the same facts, editable slide by slide, presentable fullscreen and downloadable as one printable HTML file.",
    look: "Arrow keys and Space move slides, N shows speaker notes, Esc leaves the seller view.",
    present: (state) => {
      const decks = state.assets.filter((asset) => asset.kind === "presentation");
      return decks.length
        ? `${decks.length} deck${decks.length === 1 ? "" : "s"} saved in the library.`
        : "No deck built yet — the studio assembles a starter one from the property record.";
    },
  },
];

function withMode(href: string, mode: WorkspaceMode): string {
  if (mode !== "demo" || !href.startsWith("/workspace")) return href;
  return `${href}${href.includes("?") ? "&" : "?"}mode=demo`;
}

export function DemoGuide() {
  const { state, mode, refresh, loading } = useWorkspace();
  const [done, setDone] = useState<Set<string>>(() => new Set());
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const total = useMemo(
    () => STEPS.reduce((sum, step) => sum + step.minutes, 0),
    [],
  );
  const finished = STEPS.filter((step) => done.has(step.id)).length;
  const nextStep = STEPS.find((step) => !done.has(step.id)) ?? null;

  function toggle(id: string) {
    setDone((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function resetDemo() {
    if (resetting) return;
    const confirmed =
      typeof window === "undefined" ||
      window.confirm(
        "Reset the demo workspace? This deletes demo records and rebuilds the fictional seed. Live properties, brands and assets are not touched.",
      );
    if (!confirmed) return;
    setResetting(true);
    setError(null);
    setNotice(null);
    try {
      await workspaceRequest("/demo/reset", "demo", { method: "POST" });
      await refresh();
      setDone(new Set());
      setNotice("Demo rebuilt from the fictional seed. Live records were not touched.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setResetting(false);
    }
  }

  return (
    <div style={{ maxWidth: 960 }}>
      <p className="ws-overline">
        {mode === "demo" ? "Demo tour · fictional data" : "Guided tour"}
      </p>
      <h1 style={titleStyle}>
        {mode === "demo"
          ? "Five minutes, one fictional listing."
          : "A short tour of the studios."}
      </h1>
      <p style={ledeStyle}>
        {mode === "demo"
          ? "Eight stops through the workspace, in the order a launch actually happens. Every screen is populated with the fictional demo listing, so nothing you open is empty and nothing you see is real."
          : "The same eight stops, on your own data. The demo version of this tour is fully populated with a fictional listing if you would rather look before you pull anything in."}{" "}
        About {total.toFixed(2).replace(/0$/, "").replace(/\.$/, "")} minutes total
        {finished > 0 ? ` · ${finished} of ${STEPS.length} marked done` : ""}.
      </p>

      <div style={modeBarStyle}>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          {mode === "demo" ? (
            <span style={chipStyle}>Demo mode · deterministic templates, no provider calls</span>
          ) : (
            <Link href="/demo" style={primaryLink}>
              Open the fictional demo
            </Link>
          )}
          {mode === "demo" && (
            <button type="button" onClick={() => void resetDemo()} disabled={resetting} style={quietButton}>
              {resetting ? "Rebuilding…" : "Rebuild the demo data"}
            </button>
          )}
          {nextStep && (
            <Link href={withMode(nextStep.href, mode)} style={quietLink}>
              Continue with “{nextStep.title}” →
            </Link>
          )}
        </div>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }} aria-hidden>
          {STEPS.map((step) => (
            <span
              key={step.id}
              style={{
                width: 22,
                height: 4,
                borderRadius: 999,
                background: done.has(step.id) ? "var(--ws-accent)" : "var(--ws-line)",
              }}
            />
          ))}
        </div>
      </div>

      {error && <p style={errorStyle}>{error}</p>}
      {notice && <p style={noticeStyle}>{notice}</p>}

      {loading && (
        <p style={{ ...mutedStyle, marginTop: 16 }}>Loading the workspace state…</p>
      )}

      <ol style={listStyle}>
        {STEPS.map((step, index) => {
          const isDone = done.has(step.id);
          const grounded = loading ? null : step.present(state, mode);
          return (
            <li key={step.id} style={{ ...cardStyle, opacity: isDone ? 0.72 : 1 }}>
              <div style={cardHead}>
                <span style={{ ...stepNumber, background: isDone ? "var(--ws-accent)" : "var(--ws-soft)", color: isDone ? "#fff" : "var(--ws-accent)" }}>
                  {isDone ? "✓" : index + 1}
                </span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <h2 style={cardTitle}>{step.title}</h2>
                  <p style={cardMeta}>
                    {step.minutes < 1
                      ? `${Math.round(step.minutes * 60)} sec`
                      : `${step.minutes} min`}
                    {grounded ? ` · ${grounded}` : ""}
                  </p>
                </div>
                <label style={doneLabel}>
                  <input
                    type="checkbox"
                    checked={isDone}
                    onChange={() => toggle(step.id)}
                    aria-label={`Mark “${step.title}” as done`}
                  />
                  Done
                </label>
              </div>

              <p style={cardBody}>{step.detail}</p>
              <p style={cardLook}>
                <strong style={{ fontWeight: 600, color: "var(--ws-ink-soft)" }}>Look for:</strong>{" "}
                {step.look}
              </p>

              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 12 }}>
                <Link href={withMode(step.href, mode)} style={primaryLink}>
                  {step.action} →
                </Link>
                {step.id === "property" && (
                  <Link href="/properties" style={quietLink}>
                    Or pull a real MLS listing
                  </Link>
                )}
                {step.id === "present" && (
                  <Link href={withMode("/workspace/assets", mode)} style={quietLink}>
                    Asset library
                  </Link>
                )}
                {step.id === "brand" && (
                  <Link href={withMode("/workspace/agent", mode)} style={quietLink}>
                    Agent profile in the studio
                  </Link>
                )}
              </div>
            </li>
          );
        })}
      </ol>

      <section style={truthStyle} aria-labelledby="tour-truth-heading">
        <h2 id="tour-truth-heading" style={{ ...cardTitle, fontSize: 15 }}>
          What this tour does not claim
        </h2>
        <ul style={truthList}>
          <li>
            The demo property, the agent and the brokerage are invented. The
            images are drawn locally with code and carry a visible “illustrative”
            note; they are not photographs of any real home.
          </li>
          <li>
            Nothing here is published. Calendar statuses are local labels, and
            the download is a file you send yourself.
          </li>
          <li>
            Template modes make no model or research call. Where an AI option
            exists it is a separate button, and it is refused in demo mode.
          </li>
          <li>
            Resetting the demo deletes only demo records and rebuilds the
            fictional seed. Live properties, brand kits and assets are never
            touched.
          </li>
          <li>Tour progress is held for this visit only; it is not saved.</li>
        </ul>
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- //
// styles
// --------------------------------------------------------------------------- //

const titleStyle: React.CSSProperties = {
  margin: "6px 0 0",
  fontFamily: "var(--ws-serif)",
  fontSize: "clamp(26px, 3.4vw, 36px)",
  fontWeight: 400,
  letterSpacing: "-0.015em",
  lineHeight: 1.12,
};
const ledeStyle: React.CSSProperties = {
  marginTop: 10,
  maxWidth: 660,
  color: "var(--ws-muted)",
  fontSize: 13.5,
  lineHeight: 1.65,
};
const mutedStyle: React.CSSProperties = { color: "var(--ws-muted)", margin: 0 };

const modeBarStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  gap: 12,
  flexWrap: "wrap",
  marginTop: 18,
  padding: "12px 14px",
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-surface)",
};
const chipStyle: React.CSSProperties = {
  display: "inline-block",
  border: "1px solid var(--ws-tan-deep)",
  borderRadius: 999,
  padding: "4px 10px",
  color: "var(--ws-warn)",
  fontSize: 10,
  fontWeight: 600,
  letterSpacing: "0.08em",
  textTransform: "uppercase",
};
const primaryLink: React.CSSProperties = {
  display: "inline-block",
  borderRadius: 9,
  background: "var(--ws-accent)",
  color: "#fff",
  padding: "9px 15px",
  fontSize: 12.5,
  fontWeight: 500,
  textDecoration: "none",
};
const quietLink: React.CSSProperties = {
  display: "inline-block",
  border: "1px solid var(--ws-line)",
  borderRadius: 9,
  background: "var(--ws-surface)",
  color: "var(--ws-ink-soft)",
  padding: "9px 15px",
  fontSize: 12.5,
  textDecoration: "none",
};
const quietButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 9,
  background: "var(--ws-surface)",
  color: "var(--ws-ink-soft)",
  padding: "9px 14px",
  fontSize: 12.5,
  cursor: "pointer",
};

const listStyle: React.CSSProperties = {
  display: "grid",
  gap: 12,
  margin: "18px 0 0",
  padding: 0,
  listStyle: "none",
  counterReset: "step",
};
const cardStyle: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-surface)",
  padding: "16px 18px",
  transition: "opacity 120ms ease",
};
const cardHead: React.CSSProperties = {
  display: "flex",
  gap: 12,
  alignItems: "flex-start",
};
const stepNumber: React.CSSProperties = {
  display: "grid",
  placeItems: "center",
  height: 26,
  width: 26,
  flexShrink: 0,
  borderRadius: 999,
  fontSize: 12,
  fontWeight: 600,
};
const cardTitle: React.CSSProperties = {
  margin: 0,
  fontFamily: "var(--ws-serif)",
  fontSize: 17,
  fontWeight: 400,
  lineHeight: 1.3,
};
const cardMeta: React.CSSProperties = {
  margin: "3px 0 0",
  color: "var(--ws-muted)",
  fontSize: 11.5,
  lineHeight: 1.5,
};
const doneLabel: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 5,
  color: "var(--ws-muted)",
  fontSize: 11,
  flexShrink: 0,
};
const cardBody: React.CSSProperties = {
  margin: "10px 0 0",
  color: "var(--ws-ink-soft)",
  fontSize: 12.5,
  lineHeight: 1.65,
  maxWidth: 700,
};
const cardLook: React.CSSProperties = {
  margin: "8px 0 0",
  color: "var(--ws-muted)",
  fontSize: 12,
  lineHeight: 1.6,
  maxWidth: 700,
};

const truthStyle: React.CSSProperties = {
  marginTop: 22,
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-paper)",
  padding: "16px 18px",
};
const truthList: React.CSSProperties = {
  margin: "8px 0 0",
  paddingLeft: 18,
  display: "grid",
  gap: 7,
  color: "var(--ws-muted)",
  fontSize: 12,
  lineHeight: 1.6,
  maxWidth: 760,
};

const errorStyle: React.CSSProperties = {
  marginTop: 12,
  padding: "9px 12px",
  border: "1px solid var(--ws-danger)",
  borderRadius: 8,
  color: "var(--ws-danger)",
  fontSize: 12,
};
const noticeStyle: React.CSSProperties = {
  marginTop: 12,
  padding: "9px 12px",
  borderRadius: 8,
  background: "var(--ws-soft)",
  color: "var(--ws-ink-soft)",
  fontSize: 12,
};
