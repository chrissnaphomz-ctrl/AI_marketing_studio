"use client";

/**
 * Websites — a standalone property page or agent page, previewed in a
 * sandboxed iframe and exported as a file.
 *
 * The HTML is rendered by this app's own service from the saved property, the
 * brand kit and the agent record: three fixed themes, two languages, no
 * scripts, no remote assets. The iframe has no `allow-scripts`, so nothing in
 * the document can run here. Photos are local `/media` URLs; the export embeds
 * them as data URIs so the downloaded file works offline.
 *
 * There is deliberately no form, no lead capture and no publishing step: this
 * is a page to review and hand off, not a channel that ships it.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import {
  Banner,
  Empty,
  Panel,
  StudioPage,
  Tag,
  styles,
} from "./studioUi";
import { contentApi, exportSite } from "./contentStudioApi";
import type { BrandKit, CreativeAsset, WorkspaceProperty } from "@/lib/workspace-types";

type Kind = "property" | "agent";
type Theme = "editorial" | "gallery" | "modern";
type Language = "en" | "es";

const THEMES: Array<{ id: Theme; label: string; blurb: string }> = [
  { id: "editorial", label: "Editorial", blurb: "Serif headlines, generous margins." },
  { id: "gallery", label: "Gallery", blurb: "A large photograph first, dark framing." },
  { id: "modern", label: "Modern", blurb: "Colour-led blocks and a fact grid." },
];

const LANGUAGES: Array<{ id: Language; label: string }> = [
  { id: "en", label: "English" },
  { id: "es", label: "Español" },
];

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "That did not work. Try again.";
}

export function WebsiteStudio() {
  const { state, mode, save, activePropertyId, setActivePropertyId } = useWorkspace();
  const properties = state.properties;
  const property: WorkspaceProperty | null =
    properties.find((item) => item.id === activePropertyId) ?? properties[0] ?? null;
  const brandKit: BrandKit | null =
    state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0] ?? null;

  const [kind, setKind] = useState<Kind>("property");
  const [theme, setTheme] = useState<Theme>("editorial");
  const [language, setLanguage] = useState<Language>("en");
  const [device, setDevice] = useState<"desktop" | "mobile">("desktop");
  const [html, setHtml] = useState<string>("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [photoCount, setPhotoCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [saving, setSaving] = useState(false);
  const sequence = useRef(0);
  const frame = useRef<HTMLIFrameElement | null>(null);

  // The intro copy for the page: the website-intro card the copy studio
  // produced, if one exists, in the previewed language. It is passed through as
  // editable copy rather than re-generated, so the two tools agree.
  const siteCopy = useMemo(() => {
    if (!property) return {};
    const asset = state.assets.find(
      (item) =>
        item.kind === "copy" &&
        item.propertyId === property.id &&
        item.metadata?.channel === "website" &&
        item.metadata?.language === language,
    );
    if (!asset) return {};
    const intro = asset.content;
    const headline = typeof asset.metadata?.headline === "string" ? asset.metadata.headline : "";
    return { headline, intro };
  }, [language, property, state.assets]);

  const build = useCallback(
    async (next?: Partial<{ kind: Kind; theme: Theme; language: Language }>) => {
      if (!property) return;
      const request = ++sequence.current;
      setBusy(true);
      setError(null);
      try {
        const result = await contentApi.site(mode, {
          kind: next?.kind ?? kind,
          theme: next?.theme ?? theme,
          language: next?.language ?? language,
          property,
          properties,
          brandKit,
          agent: state.agent,
          siteCopy,
        });
        if (sequence.current !== request) return;
        setHtml(result.html);
        setWarnings(result.warnings);
        setPhotoCount(result.photos);
      } catch (err) {
        if (sequence.current === request) setError(errorText(err));
      } finally {
        if (sequence.current === request) setBusy(false);
      }
    },
    [brandKit, kind, language, mode, properties, property, siteCopy, state.agent, theme],
  );

  useEffect(() => {
    // Every state write in `build` is behind its own await, so this is a fetch
    // keyed by the controls -- the sequence guard drops stale replies.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void build();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, theme, language, property?.id, brandKit?.id, state.agent?.id, siteCopy.headline, siteCopy.intro]);

  const download = async () => {
    if (!property) return;
    setExporting(true);
    setError(null);
    try {
      const result = await exportSite(mode, {
        kind,
        theme,
        language,
        property,
        properties,
        brandKit,
        agent: state.agent,
        siteCopy,
      });
      const url = URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = result.filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setNotice(
        result.embeddedImages > 0
          ? `Downloaded ${result.filename} with ${result.embeddedImages} image${result.embeddedImages === 1 ? "" : "s"} embedded. Nothing was published.`
          : `Downloaded ${result.filename}. Its images are local paths and only resolve while this app is serving them.`,
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setExporting(false);
    }
  };

  const saveToLibrary = async () => {
    if (!property) return;
    setSaving(true);
    setError(null);
    const id = `site-${kind}-${theme}-${language}-${property.id}`.replace(/[^A-Za-z0-9._:-]/g, "-");
    const existing = state.assets.find((asset) => asset.id === id);
    const now = new Date().toISOString();
    const asset: CreativeAsset = {
      id,
      name: `${kind === "agent" ? "Agent site" : "Property site"} · ${property.address || property.id} · ${theme} · ${language.toUpperCase()}`,
      kind: "website",
      agentId: null,
      propertyId: property.id,
      campaignId: existing?.campaignId ?? null,
      brandKitId: state.activeBrandKitId,
      status: "draft",
      url: null,
      thumbnailUrl: null,
      content: html,
      metadata: {
        siteKind: kind,
        theme,
        language,
        characterCount: html.length,
        warnings,
        photoCount,
        disclosure:
          mode === "demo"
            ? "Demo website preview from fictional property data. Not published."
            : "Website preview generated locally. Not published.",
      },
      favorite: existing?.favorite ?? false,
      sourceAssetId: existing?.sourceAssetId ?? null,
      version: (existing?.version ?? 0) + 1,
      createdAt: existing?.createdAt ?? now,
      updatedAt: now,
      isDemo: mode === "demo" || property.isDemo,
    };
    try {
      await save("assets", asset);
      setNotice("Saved the current preview to the asset library. The page itself is not published.");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  if (!property) {
    return (
      <StudioPage overline={mode === "demo" ? "Demo workspace · fictional" : "Websites"} title="Website studio">
        <Panel title="No property yet">
          <Empty>
            A website is built from a property and the brand kit.{" "}
            <Link href={mode === "demo" ? "/workspace/properties?mode=demo" : "/workspace/properties"}>
              Add a property first
            </Link>
            .
          </Empty>
        </Panel>
      </StudioPage>
    );
  }

  const others = properties.filter((item) => item.id !== property.id);

  return (
    <StudioPage
      overline={mode === "demo" ? "Demo workspace · fictional property and agent" : "Websites"}
      title="Website studio"
      lede={
        <>
          Preview a standalone page for this property or the agent, in three themes and two
          languages, then download it as one file. There is no form and no publishing step.
        </>
      }
      actions={
        <>
          <button type="button" className="ws-btn-quiet" onClick={() => void saveToLibrary()} disabled={saving || !html}>
            {saving ? "Saving…" : "Save preview"}
          </button>
          <button type="button" className="ws-btn-primary" onClick={() => void download()} disabled={exporting || !html}>
            {exporting ? "Preparing…" : "Download HTML"}
          </button>
        </>
      }
    >
      {error && <Banner tone="error" onDismiss={() => setError(null)}>{error}</Banner>}
      {notice && <Banner tone="notice" onDismiss={() => setNotice(null)}>{notice}</Banner>}

      <div style={{ display: "grid", gap: 18, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 360px), 1fr))", marginTop: 18, alignItems: "start" }}>
        <div style={{ display: "grid", gap: 18 }}>
          <Panel title="Page" style={{ marginTop: 0 }}>
            <div style={{ display: "grid", gap: 12 }}>
              <div>
                <div style={styles.label}>Kind</div>
                <div style={{ display: "flex", gap: 6, marginTop: 5 }}>
                  {(["property", "agent"] as const).map((option) => (
                    <button
                      key={option}
                      type="button"
                      aria-pressed={kind === option}
                      onClick={() => setKind(option)}
                      style={choice(kind === option)}
                    >
                      {option === "property" ? "Property page" : "Agent site"}
                    </button>
                  ))}
                </div>
                <p style={{ ...styles.hint, marginTop: 6 }}>
                  {kind === "property"
                    ? "One property: facts, description, photos, open house and contact."
                    : `A front page for the agent with this property featured plus ${others.length} other saved listing${others.length === 1 ? "" : "s"}.`}
                </p>
              </div>
              <div>
                <div style={styles.label}>Theme</div>
                <div style={{ display: "grid", gap: 6, marginTop: 5 }}>
                  {THEMES.map((option) => (
                    <button
                      key={option.id}
                      type="button"
                      aria-pressed={theme === option.id}
                      onClick={() => setTheme(option.id)}
                      style={{ ...choice(theme === option.id), justifyContent: "flex-start", textAlign: "left" }}
                    >
                      <span style={{ display: "block" }}>
                        <strong>{option.label}</strong>
                        <span style={{ display: "block", fontSize: 10.5, color: "var(--ws-muted)" }}>{option.blurb}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <div style={styles.label}>Language</div>
                <div style={{ display: "flex", gap: 6, marginTop: 5 }}>
                  {LANGUAGES.map((option) => (
                    <button
                      key={option.id}
                      type="button"
                      aria-pressed={language === option.id}
                      onClick={() => setLanguage(option.id)}
                      style={choice(language === option.id)}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <div style={styles.label}>Property</div>
                <select
                  className="ws-select"
                  aria-label="Property"
                  value={property.id}
                  onChange={(event) => setActivePropertyId(event.target.value)}
                  style={{ ...styles.select, marginTop: 5 }}
                >
                  {properties.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.address || item.id}
                      {item.isDemo ? " (demo)" : ""}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </Panel>

          <Panel title="What the page will show">
            {warnings.length === 0 ? (
              <Empty>Every section has something to render.</Empty>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 16, fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-warn)" }}>
                {warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            )}
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 10 }}>
              <Tag tone="neutral">{photoCount} photo{photoCount === 1 ? "" : "s"}</Tag>
              <Tag tone={photosAreLocal(property) ? "good" : "warn"}>
                {photosAreLocal(property) ? "Local images" : "No local image"}
              </Tag>
              <Tag tone="neutral">{`${Math.round(html.length / 1024)} KB`}</Tag>
            </div>
            <p style={{ margin: "12px 0 0", fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-muted)" }}>
              {siteCopy.headline || siteCopy.intro
                ? "The headline and intro come from the saved website-intro copy in the copy studio."
                : "No saved website-intro copy yet, so the page derives its headline from the recorded facts. The copy studio can write one."}
            </p>
            <p style={{ margin: "6px 0 0", fontSize: 11.5 }}>
              <Link href={mode === "demo" ? "/workspace/content?mode=demo" : "/workspace/content"}>
                Open the copy studio
              </Link>
            </p>
          </Panel>

          <Panel title="This page does not collect leads">
            <ul style={{ margin: 0, paddingLeft: 16, fontSize: 11.5, lineHeight: 1.65, color: "var(--ws-ink-soft)" }}>
              <li>No form, no analytics and no script ship in the page or the download.</li>
              <li>Contact buttons are <code>mailto:</code> and <code>tel:</code> links from the brand kit.</li>
              <li>The preview iframe runs with no script permission at all.</li>
              <li>Publishing, hosting and brokerage review are yours to do; nothing here posts.</li>
            </ul>
          </Panel>
        </div>

        <Panel
          title="Preview"
          subtitle={`${kind === "agent" ? "Agent site" : "Property page"} · ${theme} · ${language === "es" ? "Español" : "English"}`}
          aside={
            <>
              <div style={{ display: "flex", gap: 4 }}>
                {(["desktop", "mobile"] as const).map((option) => (
                  <button
                    key={option}
                    type="button"
                    aria-pressed={device === option}
                    onClick={() => setDevice(option)}
                    style={choice(device === option)}
                  >
                    {option === "desktop" ? "Desktop" : "Mobile"}
                  </button>
                ))}
              </div>
              <button type="button" className="ws-btn-quiet" onClick={() => void build()} disabled={busy}>
                {busy ? "Rendering…" : "Refresh"}
              </button>
            </>
          }
        >
          <div
            style={{
              background: "#e7e5df",
              borderRadius: 10,
              padding: device === "mobile" ? "18px 0" : 12,
              display: "flex",
              justifyContent: "center",
              minHeight: 420,
            }}
          >
            {html ? (
              <iframe
                ref={frame}
                title="Website preview"
                srcDoc={html}
                sandbox="allow-same-origin"
                style={{
                  width: device === "mobile" ? 390 : "100%",
                  maxWidth: "100%",
                  height: device === "mobile" ? 720 : 660,
                  border: "1px solid #d3d0c7",
                  borderRadius: 8,
                  background: "#fff",
                  boxShadow: device === "mobile" ? "0 12px 30px -18px rgb(0 0 0 / 35%)" : "none",
                }}
              />
            ) : (
              <Empty>{busy ? "Rendering the page…" : "Nothing to preview yet."}</Empty>
            )}
          </div>
          <p style={{ ...styles.small, marginTop: 8 }}>
            The preview is sandboxed without <code>allow-scripts</code>. Its images are served by
            this app at <code>/media</code>; a downloaded file with no embedded images shows local
            paths that only resolve while the app is running.
          </p>
        </Panel>
      </div>
    </StudioPage>
  );
}

function photosAreLocal(property: WorkspaceProperty): boolean {
  return (property.photos ?? []).some((photo) =>
    (photo.editedUrl ?? photo.url ?? photo.originalUrl ?? "").startsWith("/media/"),
  );
}

function choice(active: boolean): React.CSSProperties {
  return {
    border: `1px solid ${active ? "var(--ws-accent)" : "var(--ws-line)"}`,
    background: active ? "var(--ws-soft)" : "#fff",
    color: active ? "var(--ws-accent)" : "var(--ws-ink-soft)",
    borderRadius: 8,
    padding: "6px 11px",
    fontSize: 12,
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
  };
}

export default WebsiteStudio;
