"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import { workspaceRequest } from "@/lib/workspace-api";
import type {
  BrandKit,
  Campaign,
  CreativeAsset,
  WorkspaceMode,
  WorkspacePhoto,
  WorkspaceProperty,
} from "@/lib/workspace-types";

/**
 * "Win the listing" — a seller-facing deck built from workspace records.
 *
 * Three things make this more than a form:
 *  - The deck is rendered by the Python service from the same template the
 *    downloadable file uses, so what the agent rehearses is exactly what the
 *    seller receives. The preview is an iframe of that HTML.
 *  - Numbers on the facts slide come from the saved `WorkspaceProperty`; a
 *    field that is absent is omitted rather than printed as a zero. Editing a
 *    fact means editing the property record, so the deck links there.
 *  - The service returns advisory issues for performance or fair-housing
 *    phrasing. They are shown next to the slide that carries them; this tool
 *    never silently rewrites the agent's words.
 */

type SlideKind =
  | "cover"
  | "facts"
  | "features"
  | "photo"
  | "campaign"
  | "steps"
  | "contact"
  | "text";

type Slide = {
  id: string;
  kind: SlideKind;
  include: boolean;
  eyebrow: string;
  headline: string;
  body: string;
  bullets: string[];
  imageUrl: string | null;
  imageCaption: string;
  notes: string;
};

type Deck = {
  version: number;
  title: string;
  subtitle: string;
  propertyId: string | null;
  brandKitId: string | null;
  campaignId: string | null;
  slides: Slide[];
};

type Issue = {
  slideId: string;
  slideIndex: number;
  term: string;
  text: string;
  message: string;
};

type DraftResponse = { deck: Deck; facts: [string, string][]; issues: Issue[] };
type PreviewResponse = { html: string; slides: number; issues: Issue[] };

const KIND_LABEL: Record<SlideKind, string> = {
  cover: "Cover",
  facts: "Facts",
  features: "Features",
  photo: "Photo",
  campaign: "Launch plan",
  steps: "Next steps",
  contact: "Contact",
  text: "Free text",
};

const KIND_HINT: Record<SlideKind, string> = {
  cover: "Address, one-line summary and the brand mark.",
  facts: "Price, beds, baths, size, status — read from the record.",
  features: "The saved feature list, one line each.",
  photo: "One property photo with its disclosure caption.",
  campaign: "Headline and selling points from a campaign brief.",
  steps: "A numbered sequence you propose.",
  contact: "Agent name, brokerage, email and phone.",
  text: "A blank slide for anything else.",
};

const ADD_ORDER: SlideKind[] = ["facts", "features", "photo", "campaign", "steps", "contact", "text", "cover"];

const ROUTES = {
  property: "/workspace/properties",
  brand: "/workspace/brand",
  assets: "/workspace/assets",
  campaign: "/workspace/campaigns",
  // The legacy MLS lookup, already a working route outside this workspace.
  mls: "/properties",
};

function withMode(href: string, mode: WorkspaceMode): string {
  if (mode !== "demo" || !href.startsWith("/workspace")) return href;
  return `${href}${href.includes("?") ? "&" : "?"}mode=demo`;
}

function uid(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `slide-${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;
  }
  return `slide-${Math.random().toString(36).slice(2, 14)}`;
}

function deckFromAsset(asset: CreativeAsset): Deck | null {
  const raw = asset.metadata?.deck;
  if (!raw || typeof raw !== "object") return null;
  const deck = raw as Deck;
  if (!Array.isArray(deck.slides) || deck.slides.length === 0) return null;
  return {
    ...deck,
    slides: deck.slides.map((slide) => ({
      ...slide,
      bullets: Array.isArray(slide.bullets) ? slide.bullets : [],
    })),
  };
}

function money(value: number | null): string {
  return value === null || value === undefined
    ? "—"
    : new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        maximumFractionDigits: 0,
      }).format(value);
}

function num(value: number | null): string {
  return value === null || value === undefined ? "—" : value.toLocaleString();
}

function captionFor(property: WorkspaceProperty | null, photo: WorkspacePhoto): string {
  if (photo.disclosure) return photo.disclosure;
  if (property?.isDemo) {
    return "Locally generated illustration for demo purposes — not a photograph of a real property.";
  }
  return "";
}

function scrollDeck(frame: HTMLIFrameElement | null, index: number) {
  if (!frame) return;
  try {
    const slides = frame.contentWindow?.document.querySelectorAll(".slide");
    const target = slides?.[index] as HTMLElement | undefined;
    target?.scrollIntoView({ block: "start" });
  } catch {
    // A frame that has not loaded yet simply stays on slide one.
  }
}

function printDeck(frame: HTMLIFrameElement | null) {
  try {
    frame?.contentWindow?.focus();
    frame?.contentWindow?.print();
  } catch {
    // Printing is a browser capability; the downloadable file is the fallback.
  }
}

export function SellerPresentation() {
  const { state, mode, loading, save, activePropertyId } = useWorkspace();

  const property =
    state.properties.find((item) => item.id === activePropertyId) ??
    state.properties[0] ??
    null;

  const presentationAssets = useMemo(
    () => state.assets.filter((asset) => asset.kind === "presentation"),
    [state.assets],
  );

  // The deck is keyed to the property it was built for. Re-keying during render
  // — React's documented pattern for state derived from props — swaps decks
  // when the sidebar property changes, without an effect that would overwrite
  // edits in progress.
  const [loaded, setLoaded] = useState<{
    forId: string | null;
    deck: Deck | null;
    assetId: string | null;
  }>({ forId: null, deck: null, assetId: null });

  const propertyId = property?.id ?? null;
  if (loaded.forId !== propertyId) {
    const existing = propertyId
      ? presentationAssets.find(
          (asset) => asset.propertyId === propertyId && deckFromAsset(asset),
        )
      : undefined;
    setLoaded({
      forId: propertyId,
      deck: existing ? deckFromAsset(existing) : null,
      assetId: existing?.id ?? null,
    });
  }

  const deck = loaded.deck;
  const assetId = loaded.assetId;

  const [selected, setSelected] = useState(0);
  const [html, setHtml] = useState("");
  const [issues, setIssues] = useState<Issue[]>([]);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [presenting, setPresenting] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [addKind, setAddKind] = useState<SlideKind>("photo");
  // JSON of the deck as last saved; `null` means "not saved yet this visit".
  const [savedJson, setSavedJson] = useState<string | null>(null);

  const editorFrame = useRef<HTMLIFrameElement | null>(null);
  const presentFrame = useRef<HTMLIFrameElement | null>(null);
  const overlay = useRef<HTMLDivElement | null>(null);

  const update = useCallback((mutate: (current: Deck) => Deck) => {
    setLoaded((prev) => ({
      ...prev,
      deck: prev.deck ? mutate(prev.deck) : prev.deck,
    }));
    setNotice(null);
  }, []);

  // Debounced render of the saved-or-draft deck. The server is the template, so
  // the preview cannot drift from the file the seller would be sent.
  useEffect(() => {
    if (!deck) return;
    let cancelled = false;
    const handle = setTimeout(() => {
      workspaceRequest<PreviewResponse>("/presentations/preview", mode, {
        method: "POST",
        body: JSON.stringify({ deck }),
      })
        .then((result) => {
          if (cancelled) return;
          setHtml(result.html);
          setIssues(result.issues);
          setError(null);
        })
        .catch((err: unknown) => {
          if (!cancelled) setError(err instanceof Error ? err.message : String(err));
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [deck, mode]);

  const visibleSlides = deck ? deck.slides.filter((slide) => slide.include) : [];
  const activeSlide = deck ? deck.slides[selected] ?? null : null;
  const activeVisibleIndex = deck && activeSlide
    ? visibleSlides.findIndex((slide) => slide.id === activeSlide.id)
    : -1;

  const campaignChoices: Campaign[] = useMemo(
    () =>
      (state.campaigns ?? []).filter(
        (campaign) => !propertyId || !campaign.propertyId || campaign.propertyId === propertyId,
      ),
    [state.campaigns, propertyId],
  );

  const issueBySlide = useMemo(() => {
    const map = new Map<string, Issue[]>();
    for (const issue of issues) {
      const list = map.get(issue.slideId) ?? [];
      list.push(issue);
      map.set(issue.slideId, list);
    }
    return map;
  }, [issues]);

  const activeIssues = issues.filter((issue) => issue.slideId === activeSlide?.id);

  async function buildStarterDeck() {
    if (!propertyId || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const campaign = campaignChoices.find((item) => item.propertyId === propertyId);
      const result = await workspaceRequest<DraftResponse>("/presentations/draft", mode, {
        method: "POST",
        body: JSON.stringify({
          propertyId,
          campaignId: campaign?.id ?? null,
        }),
      });
      setLoaded({ forId: propertyId, deck: result.deck, assetId: null });
      setSelected(0);
      setNotice("Starter deck built from the saved property record. Nothing was sent anywhere.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveDeck() {
    if (!deck || saving || !propertyId) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const id =
      assetId ??
      `presentation-${propertyId.replace(/[^A-Za-z0-9._:-]/g, "-")}-${Date.now().toString(36)}`;
    const now = new Date().toISOString();
    const existing = state.assets.find((asset) => asset.id === id);
    const brand =
      state.brandKits.find((kit) => kit.id === (deck.brandKitId ?? state.activeBrandKitId)) ??
      state.brandKits[0] ??
      null;
    const asset: CreativeAsset = {
      id,
      name: `${property?.address ?? "Listing"} — seller presentation`,
      kind: "presentation",
      agentId: state.agent?.id ?? null,
      propertyId,
      campaignId: deck.campaignId,
      brandKitId: brand?.id ?? null,
      status: "draft",
      url: `/api/workspace/presentations/${id}`,
      thumbnailUrl: property?.photos[0]?.url ?? null,
      content: "",
      metadata: {
        template: "win-the-listing",
        deck,
        slideCount: visibleSlides.length,
        disclosure: property?.isDemo
          ? "Illustrative demo content — fictional property, fictional agent."
          : null,
        issues: issues.length,
      },
      favorite: existing?.favorite ?? false,
      sourceAssetId: existing?.sourceAssetId ?? null,
      version: (existing?.version ?? 0) + 1,
      createdAt: existing?.createdAt ?? now,
      updatedAt: now,
      isDemo: mode === "demo",
    };
    try {
      await save("assets", asset);
      setLoaded((prev) => ({ ...prev, assetId: id }));
      setSavedJson(JSON.stringify(deck));
      setNotice("Deck saved to the asset library. Download and print both read this saved copy.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  function go(index: number) {
    if (!deck) return;
    const step = index >= selected ? 1 : -1;
    let next = Math.max(0, Math.min(deck.slides.length - 1, index));
    if (presenting) {
      while (!deck.slides[next]?.include && next >= 0 && next < deck.slides.length) next += step;
      if (next < 0 || next >= deck.slides.length) return;
    }
    setSelected(next);
    const slide = deck.slides[next];
    if (!slide?.include) return;
    const offset = deck.slides.slice(0, next).filter((item) => item.include).length;
    scrollDeck(presenting ? presentFrame.current : editorFrame.current, offset);
  }

  useEffect(() => {
    if (!presenting) return;
    function onKey(event: KeyboardEvent) {
      if (!deck) return;
      if (event.key === "ArrowRight" || event.key === " " || event.key === "PageDown") {
        event.preventDefault();
        go(selected + 1);
      } else if (event.key === "ArrowLeft" || event.key === "PageUp") {
        event.preventDefault();
        go(selected - 1);
      } else if (event.key === "Home") {
        event.preventDefault();
        go(0);
      } else if (event.key === "End") {
        event.preventDefault();
        go(deck.slides.length - 1);
      } else if (event.key === "Escape") {
        if (document.fullscreenElement) {
          void document.exitFullscreen().catch(() => {});
        } else {
          setPresenting(false);
        }
      } else if (event.key.toLowerCase() === "n") {
        setNotesOpen((open) => !open);
      } else if (event.key.toLowerCase() === "f") {
        if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
        else void overlay.current?.requestFullscreen().catch(() => {});
      }
    }
    window.addEventListener("keydown", onKey);
    // Keyboard events inside a same-origin srcdoc iframe do not bubble to the
    // parent. Subscribe there as well so clicking the slide never breaks keys.
    const frameWindow = presentFrame.current?.contentWindow;
    frameWindow?.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      frameWindow?.removeEventListener("keydown", onKey);
    };
    // `go` is a plain function over the current deck; listing the deck is enough.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [presenting, deck, selected]);

  async function enterPresent() {
    if (!deck) return;
    setSelected(Math.max(0, activeVisibleIndex >= 0 ? selected : 0));
    setNotesOpen(false);
    setPresenting(true);
    // Fullscreen must follow the click; a refusal (permissions, iframe) is fine.
    const target = document.documentElement;
    if (target) {
      try {
        await target.requestFullscreen();
      } catch {
        /* stays a full-viewport dialog */
      }
    }
  }

  const reloadSavedDeck = assetId ? state.assets.find((asset) => asset.id === assetId) : null;
  const baseline = savedJson ?? (reloadSavedDeck ? JSON.stringify(deckFromAsset(reloadSavedDeck)) : null);
  const unsaved = deck !== null && baseline !== JSON.stringify(deck);
  const dirtyHint = unsaved
    ? "Unsaved edits — the preview is live, the download is the last saved copy."
    : savedJson
      ? "Saved. Download and print read this saved copy."
      : "Edits render live in the preview; save to enable download.";

  // ---------------------------------------------------------------- empty

  if (loading) {
    return <p style={{ color: "var(--ws-muted)", fontSize: 13 }}>Loading the workspace…</p>;
  }

  if (!property) {
    return (
      <div style={{ maxWidth: 620 }}>
        <p className="ws-overline">Seller presentation</p>
        <h1 style={titleStyle}>Win the listing</h1>
        <p style={ledeStyle}>
          A seller-facing deck is built around one property. There is no property
          in this workspace yet, so there is nothing grounded to present.
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 18 }}>
          <Link href="/properties" style={primaryLink}>
            Pull an MLS listing
          </Link>
          <Link href="/demo" style={quietLink}>
            Open the fictional demo
          </Link>
        </div>
      </div>
    );
  }

  // ------------------------------------------------------------- no deck

  if (!deck) {
    return (
      <div style={{ maxWidth: 720 }}>
        <Header mode={mode} property={property} />
        <p className="ws-overline" style={{ marginTop: 26 }}>
          Seller presentation
        </p>
        <h1 style={titleStyle}>Build the deck for {property.address}</h1>
        <p style={ledeStyle}>
          A starter deck is assembled locally from what this workspace already
          holds: the property record, the features you saved, one photo and the
          active brand. You edit every slide afterwards; no text is generated by
          a model and no call leaves the machine.
        </p>
        <ul style={{ ...listStyle, marginTop: 16 }}>
          <li>
            Facts come from the property record — {money(property.price)},{" "}
            {num(property.beds)} bed, {num(property.baths)} bath, {num(property.sqft)} sq ft.
            Anything missing stays off the slide.
          </li>
          <li>
            Brand: {brandName(state.brandKits, state.activeBrandKitId) ?? "no brand kit yet — the deck falls back to neutral type"}.
          </li>
          <li>
            Campaign: {" "}
            {campaignChoices.find((item) => item.propertyId === property.id)?.name ??
              "none attached; the launch-plan slide is skipped"}.
          </li>
        </ul>
        {error && <p style={errorStyle}>{error}</p>}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 20 }}>
          <button type="button" onClick={() => void buildStarterDeck()} disabled={busy} style={primaryButton}>
            {busy ? "Building…" : "Build the starter deck"}
          </button>
          <Link href={withMode(ROUTES.property, mode)} style={quietLink}>
            Edit the property record first
          </Link>
          <Link href={withMode(ROUTES.brand, mode)} style={quietLink}>
            Brand studio
          </Link>
        </div>
        {presentationAssets.length > 0 && (
          <p style={{ ...mutedStyle, marginTop: 18 }}>
            {presentationAssets.length} presentation asset
            {presentationAssets.length === 1 ? "" : "s"} exist for other properties.
            Pick that property in the sidebar to reopen its deck.
          </p>
        )}
      </div>
    );
  }

  // ------------------------------------------------------------- editor

  return (
    <div style={{ maxWidth: 1320 }}>
      <Header mode={mode} property={property} />

      <div style={toolbarStyle}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
          <p className="ws-overline" style={{ margin: 0 }}>
            Seller presentation
          </p>
          <span style={{ color: "var(--ws-muted)", fontSize: 11.5 }}>{dirtyHint}</span>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" onClick={() => void saveDeck()} disabled={saving} style={quietButton}>
            {saving ? "Saving…" : assetId ? "Save new version" : "Save to asset library"}
          </button>
          <button type="button" onClick={() => void enterPresent()} style={primaryButton} disabled={!html}>
            Present
          </button>
          <button
            type="button"
            onClick={() => printDeck(editorFrame.current)}
            style={quietButton}
            disabled={!html}
            title="Print the deck exactly as exported (11 × 8.5 in, one slide per page)"
          >
            Print / PDF
          </button>
          {assetId ? (
            <a
              href={`/api/workspace/presentations/${assetId}?mode=${mode}&download=true`}
              style={{ ...primaryLink, padding: "9px 16px", opacity: unsaved ? 0.6 : 1 }}
              title={
                unsaved
                  ? "The file holds the last saved copy. Save first to export these edits."
                  : "Download the deck as one printable HTML file"
              }
            >
              Download HTML
            </a>
          ) : (
            <span style={{ ...mutedStyle, alignSelf: "center" }}>Save to enable download</span>
          )}
        </div>
      </div>

      {error && <p style={errorStyle}>{error}</p>}
      {notice && <p style={noticeStyle}>{notice}</p>}

      <style>{`@media(max-width:1200px){.ws-seller-grid{grid-template-columns:minmax(180px,230px) minmax(0,1fr)!important}.ws-seller-editor{grid-column:1/-1;max-height:none!important}}@media(max-width:700px){.ws-seller-grid{grid-template-columns:minmax(0,1fr)!important}.ws-seller-grid>aside{position:static!important}.ws-seller-editor{grid-column:auto}}`}</style>
      <div className="ws-seller-grid" style={gridStyle}>
        {/* ----------------------------------------------------- outline */}
        <aside aria-label="Slides" style={outlineStyle}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <h2 style={{ ...panelTitle }}>Slides</h2>
            <span style={{ ...mutedStyle, fontSize: 11 }}>
              {visibleSlides.length} of {deck.slides.length} shown
            </span>
          </div>
          <ol style={outlineList}>
            {deck.slides.map((slide, index) => {
              const flagged = issueBySlide.get(slide.id)?.length ?? 0;
              return (
                <li key={slide.id} style={{ display: "flex", gap: 6, alignItems: "stretch" }}>
                  <button
                    type="button"
                    onClick={() => go(index)}
                    aria-current={index === selected ? "true" : undefined}
                    style={{
                      ...outlineItem,
                      background: index === selected ? "var(--ws-soft)" : "transparent",
                      opacity: slide.include ? 1 : 0.55,
                    }}
                  >
                    <span style={outlineIndex}>{index + 1}</span>
                    <span style={{ minWidth: 0, flex: 1 }}>
                      <span style={outlineKind}>
                        {KIND_LABEL[slide.kind]}
                        {flagged > 0 && (
                          <span style={{ color: "var(--ws-warn)", marginLeft: 6 }}>
                            · {flagged} flag{flagged === 1 ? "" : "s"}
                          </span>
                        )}
                      </span>
                      <span style={outlineHeadline}>
                        {slide.headline || slide.eyebrow || KIND_LABEL[slide.kind]}
                      </span>
                    </span>
                  </button>
                  <span style={orderButtons}>
                    <button
                      type="button"
                      aria-label="Move slide up"
                      onClick={() => move(deck, index, -1)}
                      disabled={index === 0}
                      style={miniButton}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      aria-label="Move slide down"
                      onClick={() => move(deck, index, 1)}
                      disabled={index === deck.slides.length - 1}
                      style={miniButton}
                    >
                      ↓
                    </button>
                  </span>
                </li>
              );
            })}
          </ol>

          <div style={{ marginTop: 14, display: "grid", gap: 8 }}>
            <label htmlFor="add-slide-kind" style={{ ...mutedStyle, fontSize: 11 }}>
              Add a slide
            </label>
            <div style={{ display: "flex", gap: 6 }}>
              <select
                id="add-slide-kind"
                className="ws-select"
                value={addKind}
                onChange={(event) => setAddKind(event.target.value as SlideKind)}
                style={{ flex: 1 }}
              >
                {ADD_ORDER.map((kind) => (
                  <option key={kind} value={kind}>
                    {KIND_LABEL[kind]}
                  </option>
                ))}
              </select>
              <button type="button" onClick={addSlide} style={quietButton} disabled={deck.slides.length >= 20}>
                Add
              </button>
            </div>
            <p style={{ ...mutedStyle, fontSize: 11 }}>{KIND_HINT[addKind]}</p>
          </div>

          <div style={{ marginTop: 18, display: "grid", gap: 8 }}>
            <label style={fieldLabel} htmlFor="deck-brand">
              Brand kit
            </label>
            <select
              id="deck-brand"
              className="ws-select"
              value={deck.brandKitId ?? ""}
              onChange={(event) =>
                update((current) => ({ ...current, brandKitId: event.target.value || null }))
              }
            >
              <option value="">Follow the workspace default</option>
              {state.brandKits.map((kit) => (
                <option key={kit.id} value={kit.id}>
                  {kit.name}
                </option>
              ))}
            </select>

            <label style={fieldLabel} htmlFor="deck-campaign">
              Launch-plan source
            </label>
            <select
              id="deck-campaign"
              className="ws-select"
              value={deck.campaignId ?? ""}
              onChange={(event) =>
                update((current) => ({ ...current, campaignId: event.target.value || null }))
              }
            >
              <option value="">No campaign</option>
              {campaignChoices.map((campaign) => (
                <option key={campaign.id} value={campaign.id}>
                  {campaign.name}
                </option>
              ))}
            </select>
          </div>

          <div style={{ marginTop: 16, display: "grid", gap: 6 }}>
            <button type="button" onClick={() => void buildStarterDeck()} style={quietButton} disabled={busy}>
              Rebuild from the record
            </button>
            <Link href={withMode(ROUTES.property, mode)} style={{ ...mutedStyle, fontSize: 11.5 }}>
              Edit the property facts →
            </Link>
            <Link href={withMode(ROUTES.assets, mode)} style={{ ...mutedStyle, fontSize: 11.5 }}>
              Open the asset library →
            </Link>
          </div>
        </aside>

        {/* ------------------------------------------------------ canvas */}
        <section aria-label="Deck preview" style={canvasStyle}>
          <iframe
            ref={editorFrame}
            title="Deck preview"
            srcDoc={html || EMPTY_FRAME}
            style={frameStyle}
            onLoad={() => scrollDeck(editorFrame.current, Math.max(0, activeVisibleIndex))}
          />
          <div style={canvasFoot}>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                onClick={() => go(selected - 1)}
                style={miniButton}
                aria-label="Previous slide"
              >
                ←
              </button>
              <span style={{ ...mutedStyle, fontSize: 11.5, alignSelf: "center", minWidth: 70, textAlign: "center" }}>
                {activeVisibleIndex >= 0 ? activeVisibleIndex + 1 : "—"} / {visibleSlides.length}
              </span>
              <button
                type="button"
                onClick={() => go(selected + 1)}
                style={miniButton}
                aria-label="Next slide"
              >
                →
              </button>
            </div>
            <p style={{ ...mutedStyle, fontSize: 11 }}>
              Rendered by the export template. Hidden slides stay in the outline but not in the deck.
            </p>
          </div>
        </section>

        {/* ------------------------------------------------------ editor */}
        <section className="ws-seller-editor" aria-label="Slide editor" style={editorStyle}>
          {activeSlide ? (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <h2 style={panelTitle}>
                  Slide {selected + 1} · {KIND_LABEL[activeSlide.kind]}
                </h2>
                <label style={{ ...mutedStyle, fontSize: 11, display: "flex", gap: 5, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={activeSlide.include}
                    onChange={(event) => patchSlide(activeSlide.id, { include: event.target.checked })}
                  />
                  Show in deck
                </label>
              </div>

              <Field label="Eyebrow" value={activeSlide.eyebrow}
                onChange={(value) => patchSlide(activeSlide.id, { eyebrow: value })} />
              <Field label="Headline" value={activeSlide.headline}
                onChange={(value) => patchSlide(activeSlide.id, { headline: value })} />

              {activeSlide.kind === "facts" ? (
                <FactSource property={property} mode={mode} />
              ) : (
                <Field
                  label="Body"
                  value={activeSlide.body}
                  multiline
                  rows={4}
                  hint="Plain text. Line breaks become paragraphs."
                  onChange={(value) => patchSlide(activeSlide.id, { body: value })}
                />
              )}

              {(activeSlide.kind === "features" ||
                activeSlide.kind === "steps" ||
                activeSlide.kind === "campaign" ||
                activeSlide.kind === "text") && (
                <Field
                  label={activeSlide.kind === "steps" ? "Steps (one per line)" : "Bullets (one per line)"}
                  value={activeSlide.bullets.join("\n")}
                  multiline
                  rows={5}
                  hint={`At most 8 lines; anything past that is dropped by the renderer.`}
                  onChange={(value) =>
                    patchSlide(activeSlide.id, {
                      bullets: value.split("\n").map((line) => line.trim()).filter(Boolean).slice(0, 8),
                    })
                  }
                />
              )}

              {activeSlide.kind === "campaign" && (
                <button
                  type="button"
                  style={quietButton}
                  onClick={() => {
                    const campaign =
                      state.campaigns.find((item) => item.id === deck.campaignId) ??
                      campaignChoices.find((item) => item.propertyId === propertyId);
                    if (!campaign) {
                      setNotice("No campaign is attached to this property yet. Create one in the campaign studio.");
                      return;
                    }
                    const brief = campaign.brief;
                    patchSlide(activeSlide.id, {
                      headline: brief.headline || campaign.name,
                      body: brief.message || "",
                      bullets: brief.sellingPoints.slice(0, 8),
                    });
                    setLoaded((prev) => ({ ...prev, deck: prev.deck ? { ...prev.deck, campaignId: campaign.id } : prev.deck }));
                    setNotice(`Pulled the brief from “${campaign.name}”.`);
                  }}
                >
                  Pull from the campaign brief
                </button>
              )}

              {activeSlide.kind === "photo" && (
                <PhotoPicker
                  property={property}
                  value={activeSlide.imageUrl}
                  onPick={(photo) =>
                    patchSlide(activeSlide.id, {
                      imageUrl: photo.editedUrl ?? photo.url,
                      imageCaption: captionFor(property, photo),
                    })
                  }
                  onCaption={(value) => patchSlide(activeSlide.id, { imageCaption: value })}
                  caption={activeSlide.imageCaption}
                />
              )}

              <Field
                label="Speaker notes"
                value={activeSlide.notes}
                multiline
                rows={3}
                hint="Kept in the app; never rendered into the seller-facing deck."
                onChange={(value) => patchSlide(activeSlide.id, { notes: value })}
              />

              {activeIssues.length > 0 && (
                <div style={issueBox} role="status">
                  <strong style={{ fontSize: 12 }}>Check the wording</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 16, display: "grid", gap: 6 }}>
                    {activeIssues.map((issue, index) => (
                      <li key={`${issue.term}-${index}`} style={{ fontSize: 11.5, color: "var(--ws-warn)" }}>
                        “{issue.term}” — {issue.message}
                      </li>
                    ))}
                  </ul>
                  <p style={{ ...mutedStyle, fontSize: 11, marginTop: 6 }}>
                    Advisory only. The deck is not blocked; you decide what is true.
                  </p>
                </div>
              )}

              <div style={{ display: "flex", gap: 8, marginTop: 6, flexWrap: "wrap" }}>
                <button type="button" style={dangerButton} onClick={() => removeSlide(activeSlide.id)}>
                  Remove this slide
                </button>
                <span style={{ ...mutedStyle, fontSize: 11, alignSelf: "center" }}>
                  {deck.slides.length} slide{deck.slides.length === 1 ? "" : "s"} in the deck
                </span>
              </div>
            </>
          ) : (
            <p style={mutedStyle}>Choose a slide in the outline.</p>
          )}

          <details style={{ marginTop: 18 }}>
            <summary style={{ cursor: "pointer", fontSize: 12, color: "var(--ws-accent)" }}>
              Deck details
            </summary>
            <div style={{ marginTop: 10, display: "grid", gap: 10 }}>
              <Field label="Deck title" value={deck.title}
                onChange={(value) => update((current) => ({ ...current, title: value }))} />
              <Field label="Subtitle" value={deck.subtitle}
                onChange={(value) => update((current) => ({ ...current, subtitle: value }))} />
              <p style={{ ...mutedStyle, fontSize: 11.5 }}>
                Exports: 11 × 8.5 in landscape, one slide per page, no scripts, local
                media embedded as data URIs in the download. Demo photos carry an
                “illustrative” note.
              </p>
            </div>
          </details>
        </section>
      </div>

      {/* ---------------------------------------------------- presenting */}
      {presenting && (
        <div ref={overlay} style={presentOverlay} role="dialog" aria-modal="true" aria-label="Seller presentation">
          <iframe
            ref={presentFrame}
            title="Seller presentation"
            srcDoc={html}
            style={{ border: 0, width: "100%", height: "100%", background: "#fff" }}
            onLoad={() =>
              scrollDeck(
                presentFrame.current,
                Math.max(0, deck.slides.slice(0, selected).filter((s) => s.include).length),
              )
            }
          />
          <div style={presentBar}>
            <span style={{ fontSize: 11.5, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--ws-muted)" }}>
              Seller view
            </span>
            <button type="button" onClick={() => go(selected - 1)} style={miniButton} aria-label="Previous slide">
              ←
            </button>
            <span style={{ fontSize: 11.5, color: "var(--ws-muted)", minWidth: 52, textAlign: "center" }}>
              {Math.max(0, deck.slides.slice(0, selected + 1).filter((s) => s.include).length)} / {visibleSlides.length}
            </span>
            <button type="button" onClick={() => go(selected + 1)} style={miniButton} aria-label="Next slide">
              →
            </button>
            <button
              type="button"
              onClick={() => setNotesOpen((open) => !open)}
              style={miniButton}
              aria-pressed={notesOpen}
              title="Speaker notes (N)"
            >
              Notes
            </button>
            <button
              type="button"
              onClick={() => {
                if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
                else void overlay.current?.requestFullscreen().catch(() => {});
              }}
              style={miniButton}
              title="Fullscreen (F)"
            >
              ⛶
            </button>
            <button
              type="button"
              onClick={() => {
                if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
                setPresenting(false);
              }}
              style={miniButton}
            >
              Exit (Esc)
            </button>
          </div>
          {notesOpen && (
            <aside style={notesPanel}>
              <strong style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: "0.1em", color: "var(--ws-muted)" }}>
                Speaker notes
              </strong>
              <p style={{ fontSize: 12.5, marginTop: 6 }}>
                {activeSlide?.notes || "No notes on this slide."}
              </p>
              <p style={{ fontSize: 10.5, color: "var(--ws-muted)" }}>
                Arrow keys or Space move through the deck. Notes stay on this screen.
              </p>
            </aside>
          )}
        </div>
      )}
    </div>
  );

  // ----------------------------------------------------------- mutations

  function move(current: Deck, index: number, delta: number) {
    const target = index + delta;
    if (target < 0 || target >= current.slides.length) return;
    const slides = [...current.slides];
    const [item] = slides.splice(index, 1);
    slides.splice(target, 0, item);
    update((deckState) => ({ ...deckState, slides }));
    setSelected(target);
  }

  function addSlide() {
    const frame = (kind: SlideKind): Slide => ({
      id: uid(),
      kind,
      include: true,
      eyebrow: "",
      headline: "",
      body: "",
      bullets: [],
      imageUrl: kind === "photo" ? property?.photos[0]?.url ?? null : null,
      imageCaption:
        kind === "photo" && property?.photos[0] ? captionFor(property, property.photos[0]) : "",
      notes: "",
    });
    const slide = frame(addKind);
    update((current) => {
      if (current.slides.length >= 20) return current;
      return { ...current, slides: [...current.slides, slide] };
    });
    setSelected(Math.min(deck?.slides.length ?? 0, 19));
  }

  function removeSlide(id: string) {
    update((current) => ({
      ...current,
      slides: current.slides.filter((slide) => slide.id !== id),
    }));
    setSelected((index) =>
      Math.max(0, Math.min(index, (deck?.slides.length ?? 1) - 2)),
    );
  }

  function patchSlide(id: string, patch: Partial<Slide>) {
    update((current) => ({
      ...current,
      slides: current.slides.map((slide) => (slide.id === id ? { ...slide, ...patch } : slide)),
    }));
  }
}

// --------------------------------------------------------------------------- //
// subcomponents
// --------------------------------------------------------------------------- //

function Header({ mode, property }: { mode: WorkspaceMode; property: WorkspaceProperty }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
      <p className="ws-overline" style={{ margin: 0 }}>
        {mode === "demo" ? "Demo workspace · fictional property" : "Seller presentation"}
      </p>
      <span style={{ color: "var(--ws-muted)", fontSize: 11.5 }}>
        {property.address}
        {property.isDemo ? " · demo record" : ""}
      </span>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  multiline = false,
  rows = 3,
  hint,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  rows?: number;
  hint?: string;
}) {
  const id = `slide-field-${label.toLowerCase().replace(/[^a-z]+/g, "-")}`;
  return (
    <div style={{ display: "grid", gap: 4 }}>
      <label htmlFor={id} style={fieldLabel}>
        {label}
      </label>
      {multiline ? (
        <textarea
          id={id}
          value={value}
          rows={rows}
          onChange={(event) => onChange(event.target.value)}
          style={{ ...inputStyle, resize: "vertical", lineHeight: 1.5 }}
        />
      ) : (
        <input
          id={id}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          style={inputStyle}
        />
      )}
      {hint && <p style={{ ...mutedStyle, fontSize: 10.5 }}>{hint}</p>}
    </div>
  );
}

function FactSource({ property, mode }: { property: WorkspaceProperty; mode: WorkspaceMode }) {
  const rows: Array<[string, string]> = [
    ["Price", money(property.price)],
    ["Bedrooms", num(property.beds)],
    ["Bathrooms", num(property.baths)],
    ["Interior", property.sqft === null ? "—" : `${num(property.sqft)} sq ft`],
    ["Status", property.status || "—"],
    ["Open house", property.openHouse || "—"],
  ];
  return (
    <div style={factBox}>
      <strong style={{ fontSize: 12 }}>From the property record</strong>
      <dl style={{ margin: "8px 0 0", display: "grid", gap: 4 }}>
        {rows.map(([label, value]) => (
          <div key={label} style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
            <dt style={{ color: "var(--ws-muted)" }}>{label}</dt>
            <dd style={{ margin: 0, fontVariantNumeric: "tabular-nums" }}>{value}</dd>
          </div>
        ))}
      </dl>
      <p style={{ ...mutedStyle, fontSize: 11, marginTop: 8 }}>
        A dash is a fact that is not saved; it is skipped on the slide rather than
        shown as zero.{" "}
        <Link href={withMode(ROUTES.property, mode)} style={{ color: "var(--ws-accent)" }}>
          Edit the record →
        </Link>
      </p>
    </div>
  );
}

function PhotoPicker({
  property,
  value,
  caption,
  onPick,
  onCaption,
}: {
  property: WorkspaceProperty;
  value: string | null;
  caption: string;
  onPick: (photo: WorkspacePhoto) => void;
  onCaption: (value: string) => void;
}) {
  if (property.photos.length === 0) {
    return (
      <div style={factBox}>
        <strong style={{ fontSize: 12 }}>No photo on this property</strong>
        <p style={{ ...mutedStyle, fontSize: 11.5, marginTop: 4 }}>
          The slide renders a note instead of a picture — nothing is generated to
          fill the gap. Add a photo in the photo workspace.
        </p>
      </div>
    );
  }
  return (
    <div style={{ display: "grid", gap: 8 }}>
      <span style={fieldLabel}>Photo</span>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(92px, 1fr))", gap: 6 }}>
        {property.photos.map((photo, index) => {
          const url = photo.editedUrl ?? photo.url;
          const active = value === url;
          return (
            <button
              key={photo.id}
              type="button"
              onClick={() => onPick(photo)}
              aria-pressed={active}
              style={{
                position: "relative",
                padding: 0,
                border: active ? "2px solid var(--ws-accent)" : "2px solid transparent",
                borderRadius: 8,
                overflow: "hidden",
                background: "var(--ws-soft)",
                aspectRatio: "4 / 3",
              }}
              title={photo.editedUrl ? "Edited version" : `Photo ${index + 1}`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={url} alt="" style={{ width: "100%", height: "100%", objectFit: "cover" }} />
              {photo.editedUrl && (
                <span style={thumbBadge}>edited</span>
              )}
            </button>
          );
        })}
      </div>
      <label style={fieldLabel} htmlFor="slide-photo-caption">
        Caption / disclosure
      </label>
      <input
        id="slide-photo-caption"
        value={caption}
        onChange={(event) => onCaption(event.target.value)}
        style={inputStyle}
      />
      <p style={{ ...mutedStyle, fontSize: 10.5 }}>
        Keep the disclosure that came with the photo. A demo picture must stay
        labelled as an illustration.
      </p>
    </div>
  );
}

function brandName(kits: BrandKit[], active: string | null): string | null {
  const kit = kits.find((item) => item.id === active) ?? kits[0];
  return kit ? kit.name : null;
}

// --------------------------------------------------------------------------- //
// styles — scoped inline so the design agent's workspace.css stays theirs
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
  maxWidth: 640,
  color: "var(--ws-muted)",
  fontSize: 13.5,
  lineHeight: 1.65,
};

const mutedStyle: React.CSSProperties = { color: "var(--ws-muted)", margin: 0, lineHeight: 1.5 };
const listStyle: React.CSSProperties = {
  display: "grid",
  gap: 8,
  margin: 0,
  paddingLeft: 18,
  color: "var(--ws-muted)",
  fontSize: 12.5,
  lineHeight: 1.6,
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

const primaryButton: React.CSSProperties = {
  border: "1px solid var(--ws-accent)",
  borderRadius: 9,
  background: "var(--ws-accent)",
  color: "#fff",
  padding: "9px 16px",
  fontSize: 12.5,
  fontWeight: 500,
  cursor: "pointer",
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
const dangerButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 9,
  background: "transparent",
  color: "var(--ws-danger)",
  padding: "7px 12px",
  fontSize: 11.5,
  cursor: "pointer",
};
const miniButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 7,
  background: "var(--ws-surface)",
  color: "var(--ws-ink-soft)",
  minWidth: 26,
  padding: "3px 7px",
  fontSize: 11.5,
  lineHeight: 1.4,
  cursor: "pointer",
};
const primaryLink: React.CSSProperties = {
  display: "inline-block",
  borderRadius: 9,
  background: "var(--ws-accent)",
  color: "#fff",
  padding: "10px 16px",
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
  padding: "10px 16px",
  fontSize: 12.5,
  textDecoration: "none",
};

const toolbarStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  gap: 12,
  flexWrap: "wrap",
  marginTop: 22,
  paddingBottom: 12,
  borderBottom: "1px solid var(--ws-line)",
};

const gridStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "minmax(210px, 250px) minmax(0, 1fr) minmax(250px, 320px)",
  gap: 16,
  marginTop: 18,
  alignItems: "start",
};

const panelTitle: React.CSSProperties = {
  margin: 0,
  fontFamily: "var(--ws-serif)",
  fontSize: 15,
  fontWeight: 400,
};

const outlineStyle: React.CSSProperties = {
  display: "grid",
  gap: 10,
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-surface)",
  padding: 14,
  position: "sticky",
  top: 18,
};
const outlineList: React.CSSProperties = {
  margin: 0,
  padding: 0,
  listStyle: "none",
  display: "grid",
  gap: 4,
  maxHeight: "46vh",
  overflowY: "auto",
};
const outlineItem: React.CSSProperties = {
  display: "flex",
  gap: 8,
  alignItems: "baseline",
  flex: 1,
  minWidth: 0,
  border: 0,
  borderRadius: 8,
  padding: "7px 8px",
  textAlign: "left",
  cursor: "pointer",
};
const outlineIndex: React.CSSProperties = {
  color: "var(--ws-muted)",
  fontSize: 10,
  fontVariantNumeric: "tabular-nums",
  minWidth: 14,
};
const outlineKind: React.CSSProperties = {
  display: "block",
  color: "var(--ws-muted)",
  fontSize: 9.5,
  fontWeight: 600,
  letterSpacing: "0.12em",
  textTransform: "uppercase",
};
const outlineHeadline: React.CSSProperties = {
  display: "block",
  overflow: "hidden",
  color: "var(--ws-ink)",
  fontSize: 12,
  lineHeight: 1.35,
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
};
const orderButtons: React.CSSProperties = { display: "flex", flexDirection: "column", gap: 2 };

const canvasStyle: React.CSSProperties = {
  display: "grid",
  gap: 8,
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-surface)",
  padding: 10,
  minWidth: 0,
};
const frameStyle: React.CSSProperties = {
  width: "100%",
  height: "min(58vh, 520px)",
  border: 0,
  borderRadius: 8,
  background: "#fff",
  boxShadow: "inset 0 0 0 1px var(--ws-line)",
};
const canvasFoot: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  gap: 10,
  flexWrap: "wrap",
};

const editorStyle: React.CSSProperties = {
  display: "grid",
  gap: 12,
  border: "1px solid var(--ws-line)",
  borderRadius: "var(--ws-radius)",
  background: "var(--ws-surface)",
  padding: 16,
  minWidth: 0,
  maxHeight: "calc(100vh - 80px)",
  overflowY: "auto",
};

const fieldLabel: React.CSSProperties = {
  color: "var(--ws-muted)",
  fontSize: 10.5,
  fontWeight: 600,
  letterSpacing: "0.1em",
  textTransform: "uppercase",
};
const inputStyle: React.CSSProperties = {
  width: "100%",
  border: "1px solid var(--ws-line)",
  borderRadius: 8,
  background: "var(--ws-paper)",
  color: "var(--ws-ink)",
  padding: "8px 10px",
  fontSize: 12.5,
  font: "inherit",
};
const factBox: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 8,
  background: "var(--ws-paper)",
  padding: "10px 12px",
};
const issueBox: React.CSSProperties = {
  border: "1px solid var(--ws-tan-deep)",
  borderRadius: 8,
  background: "var(--ws-tan)",
  padding: "10px 12px",
  color: "var(--ws-ink-soft)",
};
const thumbBadge: React.CSSProperties = {
  position: "absolute",
  left: 4,
  bottom: 4,
  borderRadius: 4,
  background: "rgba(34,37,33,0.72)",
  color: "#fff",
  fontSize: 9,
  letterSpacing: "0.06em",
  padding: "1px 5px",
  textTransform: "uppercase",
};

const presentOverlay: React.CSSProperties = {
  position: "fixed",
  inset: 0,
  zIndex: 70,
  background: "#101010",
  display: "grid",
  gridTemplateRows: "1fr",
};
const presentBar: React.CSSProperties = {
  position: "absolute",
  top: 12,
  left: "50%",
  transform: "translateX(-50%)",
  display: "flex",
  alignItems: "center",
  gap: 8,
  borderRadius: 999,
  background: "rgba(255,255,255,0.94)",
  border: "1px solid var(--ws-line)",
  padding: "6px 10px",
  boxShadow: "0 8px 30px -14px rgba(0,0,0,0.45)",
};
const notesPanel: React.CSSProperties = {
  position: "absolute",
  left: 16,
  bottom: 16,
  maxWidth: 340,
  background: "rgba(255,255,255,0.96)",
  border: "1px solid var(--ws-line)",
  borderRadius: 10,
  padding: 12,
  color: "var(--ws-ink)",
  boxShadow: "0 10px 30px -18px rgba(0,0,0,0.5)",
};

const EMPTY_FRAME =
  '<!doctype html><html><body style="margin:0;display:grid;place-items:center;height:100vh;font:13px system-ui;color:#6c726b;background:#fff">Rendering the deck…</body></html>';
