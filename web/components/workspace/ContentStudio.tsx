"use client";

/**
 * Content — multichannel copy for one property, in English and Spanish.
 *
 * Two generators, both explicit:
 * - Templates: deterministic text from the saved facts, built locally on the
 *   server side of this app. No credential, no network call outside this
 *   machine, identical output every run.
 * - AI: one channel at a time through the existing gateway, behind a
 *   confirmation dialog, and refused in demo mode. The reply is passed through
 *   the existing fair-housing `audit_copy` before it reaches this screen.
 *
 * Every card is editable, its length is checked against the channel's
 * guideline, a coded-language scan runs on hand edits too, and saving writes a
 * `copy` asset through `useWorkspace().save`. The parts of a property that are
 * missing are shown once at the top with what each blocks, rather than being
 * quietly filled in.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import {
  Banner,
  Empty,
  Panel,
  Select,
  StudioPage,
  Tag,
  TextArea,
  styles,
} from "./studioUi";
import { contentApi } from "./contentStudioApi";
import type { ContentCatalog, CopyItem, FactsResult } from "./contentStudioApi";
import type { BrandKit, CreativeAsset, WorkspaceProperty } from "@/lib/workspace-types";

type Item = CopyItem & { key: string; savings?: "saved" | "saving" };

const LANGUAGES: Array<{ id: "en" | "es"; label: string }> = [
  { id: "en", label: "English" },
  { id: "es", label: "Español" },
];

const FALLBACK_CHANNELS: ContentCatalog["channels"] = [
  { id: "listing-remark", label: "MLS remark", limit: 800, format: "" },
  { id: "instagram", label: "Instagram caption", limit: 2200, format: "" },
  { id: "facebook", label: "Facebook post", limit: 1000, format: "" },
  { id: "email", label: "Email", limit: 4000, format: "" },
  { id: "sms", label: "Text message", limit: 320, format: "" },
  { id: "event", label: "Open house announcement", limit: 600, format: "" },
  { id: "website", label: "Website intro", limit: 1200, format: "" },
];

function keyOf(channel: string, language: string) {
  return `${channel}::${language}`;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "That did not work. Try again.";
}

/** A saved copy asset -> the editable card it came from. */
function itemFromAsset(asset: CreativeAsset): Item | null {
  const meta = asset.metadata ?? {};
  const channel = typeof meta.channel === "string" ? meta.channel : null;
  const language = meta.language === "es" ? "es" : meta.language === "en" ? "en" : null;
  if (!channel || !language) return null;
  const issues = Array.isArray(meta.issues) ? (meta.issues as CopyItem["validation"]["issues"]) : [];
  return {
    key: keyOf(channel, language),
    channel,
    language,
    headline: typeof meta.headline === "string" ? meta.headline : "",
    body: asset.content,
    source: meta.edited ? "edited" : meta.source === "ai" ? "ai" : "template",
    notes: Array.isArray(meta.notes) ? (meta.notes as string[]) : [],
    model: typeof meta.model === "string" ? meta.model : null,
    edits: [],
    characterCount: asset.content.length,
    characterLimit: typeof meta.characterLimit === "number" ? meta.characterLimit : null,
    overLimit: false,
    validation: { ok: issues.length === 0, issues },
    savings: "saved",
  };
}

export function ContentStudio() {
  const { state, mode, save, activePropertyId, setActivePropertyId } = useWorkspace();
  const properties = state.properties;
  const property: WorkspaceProperty | null =
    properties.find((item) => item.id === activePropertyId) ?? properties[0] ?? null;
  const brandKit: BrandKit | null =
    state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0] ?? null;

  const [catalog, setCatalog] = useState<ContentCatalog | null>(null);
  const [selectedChannels, setSelectedChannels] = useState<string[]>([]);
  const [languages, setLanguages] = useState<Array<"en" | "es">>(["en"]);
  const [items, setItems] = useState<Item[]>([]);
  const [facts, setFacts] = useState<FactsResult | null>(null);
  const [factsError, setFactsError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [aiPending, setAiPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showMissing, setShowMissing] = useState(true);
  const [saveAllBusy, setSaveAllBusy] = useState(false);
  const loadedFor = useRef<string | null>(null);

  /* catalog + defaults ---------------------------------------------------- */
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const result = await contentApi.catalog(mode);
        if (cancelled) return;
        setCatalog(result);
        setSelectedChannels((current) => (current.length ? current : result.channels.map((item) => item.id)));
      } catch {
        if (!cancelled) setCatalog({ channels: FALLBACK_CHANNELS, languages: LANGUAGES, themes: [] });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  /* restore saved copy, then refresh facts --------------------------------- */
  useEffect(() => {
    if (!property) return;
    if (loadedFor.current !== property.id) {
      loadedFor.current = property.id;
      const saved = state.assets
        .filter((asset) => asset.kind === "copy" && asset.propertyId === property.id)
        .map(itemFromAsset)
        .filter((item): item is Item => Boolean(item));
      setItems(saved);
      setFacts(null);
    }
    let cancelled = false;
    void (async () => {
      try {
        const result = await contentApi.facts(mode, {
          property,
          portfolio: properties,
          brandKit,
          agent: state.agent,
        });
        if (!cancelled) {
          setFacts(result);
          setFactsError(null);
        }
      } catch (err) {
        if (!cancelled) setFactsError(errorText(err));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [brandKit, mode, properties, property, state.agent, state.assets]);

  const channelSpec = useCallback(
    (id: string) => (catalog?.channels ?? FALLBACK_CHANNELS).find((item) => item.id === id),
    [catalog],
  );

  const channels = catalog?.channels ?? FALLBACK_CHANNELS;

  const toggleChannel = (id: string) =>
    setSelectedChannels((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );

  const toggleLanguage = (id: "en" | "es") =>
    setLanguages((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );

  /* generation ------------------------------------------------------------ */

  const generateTemplates = async () => {
    if (!property) return;
    if (!selectedChannels.length) {
      setError("Choose at least one channel.");
      return;
    }
    if (!languages.length) {
      setError("Choose at least one language.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await contentApi.templates(mode, {
        property,
        channels: selectedChannels,
        languages,
        portfolio: properties,
        brandKit,
        agent: state.agent,
      });
      setFacts(result.facts);
      // Hand edits are the user's work: a regenerate only replaces untouched
      // cards and cards generated previously, never a body that was typed into.
      setItems((current) => {
        const incoming = result.items.map((item) => ({ ...item, key: keyOf(item.channel, item.language) }));
        const editedKeys = new Set(current.filter((item) => item.source === "edited").map((item) => item.key));
        const untouched = incoming.filter((item) => !editedKeys.has(item.key));
        const kept = current.filter((item) => editedKeys.has(item.key));
        const outsideSelection = current.filter(
          (item) => !selectedChannels.includes(item.channel) || !languages.includes(item.language),
        );
        return [...outsideSelection, ...kept, ...untouched];
      });
      setNotice(
        `Generated ${result.items.length} template card${result.items.length === 1 ? "" : "s"}. Templates quote only the saved facts.`,
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const generateAi = async (channel: string, language: "en" | "es") => {
    if (!property) return;
    if (mode === "demo") {
      setError("Demo mode uses deterministic templates only and never calls the generation gateway.");
      return;
    }
    const ok = window.confirm(
      `Generate this ${channelSpec(channel)?.label ?? channel} copy with AI?\n\nThis sends one request to the existing text gateway and replaces the current text for ${language === "es" ? "Spanish" : "English"}. The reply is checked by the fair-housing audit before it appears.`,
    );
    if (!ok) return;
    const key = keyOf(channel, language);
    setAiPending(key);
    setError(null);
    try {
      const item = await contentApi.ai(mode, {
        property,
        channel,
        language,
        brandKit,
        agent: state.agent,
        useAI: true,
      });
      setItems((current) => {
        const next = current.filter((entry) => entry.key !== key);
        return [...next, { ...item, key }];
      });
      setNotice(
        item.audited
          ? `AI draft ready, and the fair-housing audit rewrote ${item.edits.length} phrase${item.edits.length === 1 ? "" : "s"}. Review the highlighted changes before saving.`
          : "AI draft ready. No fair-housing edits were suggested by the audit.",
      );
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAiPending(null);
    }
  };

  /* editing + saving ------------------------------------------------------ */

  const editItem = (key: string, body: string) => {
    setItems((current) =>
      current.map((item) =>
        item.key === key
          ? {
              ...item,
              body,
              source: "edited",
              savings: undefined,
              characterCount: body.length,
              overLimit: Boolean(item.characterLimit && body.length > item.characterLimit),
            }
          : item,
      ),
    );
  };

  const saveItem = async (item: Item): Promise<boolean> => {
    if (!property) return false;
    const spec = channelSpec(item.channel);
    const now = new Date().toISOString();
    const id = `copy-${item.channel}-${item.language}-${property.id}`.replace(/[^A-Za-z0-9._:-]/g, "-");
    const existing = state.assets.find((asset) => asset.id === id);
    const asset: CreativeAsset = {
      id,
      name: `${property.address || "Property"} · ${spec?.label ?? item.channel} (${item.language.toUpperCase()})`,
      kind: "copy",
      agentId: null,
      propertyId: property.id,
      campaignId: existing?.campaignId ?? null,
      brandKitId: state.activeBrandKitId,
      status: "ready",
      url: null,
      thumbnailUrl: null,
      content: item.body,
      metadata: {
        channel: item.channel,
        language: item.language,
        source: item.source,
        edited: item.source === "edited",
        headline: item.headline,
        notes: item.notes,
        characterCount: item.body.length,
        characterLimit: item.characterLimit,
        issues: item.validation.issues,
        model: item.model,
        disclosure:
          mode === "demo"
            ? "Demo copy generated from fictional property data."
            : item.source === "ai"
              ? "AI-generated draft, reviewed by the fair-housing audit. Not published."
              : "Deterministic template from saved property facts. Not published.",
      },
      favorite: existing?.favorite ?? false,
      sourceAssetId: existing?.sourceAssetId ?? null,
      version: (existing?.version ?? 0) + 1,
      createdAt: existing?.createdAt ?? now,
      updatedAt: now,
      isDemo: mode === "demo" || property.isDemo,
    };
    await save("assets", asset);
    return true;
  };

  const onSaveItem = async (item: Item) => {
    setError(null);
    setItems((current) => current.map((entry) => (entry.key === item.key ? { ...entry, savings: "saving" } : entry)));
    try {
      await saveItem(item);
      setItems((current) =>
        current.map((entry) => (entry.key === item.key ? { ...entry, savings: "saved" } : entry)),
      );
      setNotice(`Saved “${channelSpec(item.channel)?.label ?? item.channel}” to the asset library.`);
    } catch (err) {
      setItems((current) => current.map((entry) => (entry.key === item.key ? { ...entry, savings: undefined } : entry)));
      setError(errorText(err));
    }
  };

  const onSaveAll = async () => {
    const targets = items.filter((item) => item.savings !== "saved" && item.body.trim());
    if (!targets.length) return;
    setSaveAllBusy(true);
    setError(null);
    let saved = 0;
    const savedKeys = new Set<string>();
    const failures: string[] = [];
    for (const item of targets) {
      try {
        await saveItem(item);
        saved += 1;
        savedKeys.add(item.key);
      } catch (err) {
        failures.push(`${item.channel}/${item.language}: ${errorText(err)}`);
      }
    }
    setSaveAllBusy(false);
    setItems((current) => current.map((entry) => savedKeys.has(entry.key) ? { ...entry, savings: "saved" } : entry));
    if (failures.length) setError(failures.join(" · "));
    else setNotice(`Saved ${saved} copy asset${saved === 1 ? "" : "s"}.`);
  };

  const copyText = async (item: Item) => {
    const text = item.headline ? `${item.headline}\n\n${item.body}` : item.body;
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Copied to the clipboard. Nothing was posted anywhere.");
    } catch {
      setError("The browser blocked clipboard access. Select the text and copy it instead.");
    }
  };

  /* derived --------------------------------------------------------------- */

  const ordered = useMemo(
    () =>
      [...items].sort((a, b) => {
        const languageOrder = a.language.localeCompare(b.language);
        if (languageOrder !== 0) return languageOrder;
        return channels.findIndex((item) => item.id === a.channel) - channels.findIndex((item) => item.id === b.channel);
      }),
    [channels, items],
  );
  const unsaved = ordered.filter((item) => item.savings !== "saved").length;
  const eventFacts = facts?.announcement;

  if (!property) {
    return (
      <StudioPage overline={mode === "demo" ? "Demo workspace · fictional" : "Content"} title="Copy studio">
        <Panel title="No property yet">
          <Empty>
            Add a property first — copy reads its saved facts.{" "}
            <Link href={mode === "demo" ? "/workspace/properties?mode=demo" : "/workspace/properties"}>
              Open the property studio
            </Link>
            .
          </Empty>
        </Panel>
      </StudioPage>
    );
  }

  return (
    <StudioPage
      overline={mode === "demo" ? "Demo workspace · fictional property data" : "Content"}
      title="Copy studio"
      lede={
        <>
          English and Spanish copy for seven channels. Templates are deterministic and free; AI is
          one explicit request per card through the existing gateway, and is unavailable in the demo.
        </>
      }
      actions={
        <>
          {unsaved > 0 && (
            <button type="button" className="ws-btn-quiet" onClick={() => void onSaveAll()} disabled={saveAllBusy}>
              {saveAllBusy ? "Saving…" : `Save all (${unsaved})`}
            </button>
          )}
          <button type="button" className="ws-btn-primary" onClick={() => void generateTemplates()} disabled={busy}>
            {busy ? "Building templates…" : "Generate templates"}
          </button>
        </>
      }
    >
      {error && <Banner tone="error" onDismiss={() => setError(null)}>{error}</Banner>}
      {notice && <Banner tone="notice" onDismiss={() => setNotice(null)}>{notice}</Banner>}
      {factsError && <Banner tone="error" onDismiss={() => setFactsError(null)}>{factsError}</Banner>}

      <div style={{ display: "grid", gap: 18, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 360px), 1fr))", marginTop: 18, alignItems: "start" }}>
        <div>
          <Panel title="Channels and languages" style={{ marginTop: 0 }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
              <Select
                aria-label="Property"
                value={property.id}
                onChange={(event) => setActivePropertyId(event.target.value)}
                style={{ maxWidth: 340 }}
              >
                {properties.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.address || item.id}
                    {item.isDemo ? " (demo)" : ""}
                  </option>
                ))}
              </Select>
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {channels.map((channel) => {
                const ready = facts?.channels?.[channel.id];
                const active = selectedChannels.includes(channel.id);
                return (
                  <button
                    key={channel.id}
                    type="button"
                    onClick={() => toggleChannel(channel.id)}
                    aria-pressed={active}
                    title={ready && !ready.ready ? `Not ready: ${ready.warnings.join("; ")}` : channel.format}
                    style={{
                      border: `1px solid ${active ? "var(--ws-accent)" : "var(--ws-line)"}`,
                      background: active ? "var(--ws-soft)" : "#fff",
                      color: active ? "var(--ws-accent)" : "var(--ws-ink-soft)",
                      borderRadius: 999,
                      padding: "5px 11px",
                      fontSize: 12,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    {channel.label}
                    <span style={{ fontSize: 10, color: "var(--ws-muted)" }}>{channel.limit.toLocaleString()}</span>
                    {ready && !ready.ready && <span aria-label="not ready">·</span>}
                  </button>
                );
              })}
            </div>
            <div style={{ display: "flex", gap: 6, marginTop: 10, alignItems: "center" }}>
              <span style={{ fontSize: 11, color: "var(--ws-muted)", marginRight: 4 }}>Language</span>
              {LANGUAGES.map((language) => {
                const active = languages.includes(language.id);
                return (
                  <button
                    key={language.id}
                    type="button"
                    onClick={() => toggleLanguage(language.id)}
                    aria-pressed={active}
                    style={{
                      border: `1px solid ${active ? "var(--ws-accent)" : "var(--ws-line)"}`,
                      background: active ? "var(--ws-accent)" : "#fff",
                      color: active ? "#fff" : "var(--ws-ink-soft)",
                      borderRadius: 999,
                      padding: "4px 12px",
                      fontSize: 12,
                    }}
                  >
                    {language.label}
                  </button>
                );
              })}
            </div>
          </Panel>

          {eventFacts && !eventFacts.ok && (
            <Panel
              title="Open house announcements are blocked"
              subtitle="A date the record does not hold would be an invented claim, so the event channel stays empty until one is saved."
            >
              <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, lineHeight: 1.6 }}>
                {eventFacts.issues.map((issue) => (
                  <li key={issue.message} style={{ color: issue.level === "error" ? "var(--ws-danger)" : "var(--ws-warn)" }}>
                    {issue.message}
                  </li>
                ))}
              </ul>
              <p style={{ margin: "10px 0 0", fontSize: 12 }}>
                <Link href={mode === "demo" ? "/workspace/properties?mode=demo" : "/workspace/properties"}>
                  Set the open house date in the property studio
                </Link>
              </p>
            </Panel>
          )}

          {ordered.length === 0 && (
            <Panel title="Nothing generated yet">
              <Empty>
                Choose channels and languages, then press Generate templates. Saved copy for this
                property appears here automatically.
              </Empty>
            </Panel>
          )}

          <div style={{ display: "grid", gap: 14, marginTop: ordered.length ? 14 : 0 }}>
            {ordered.map((item) => {
              const spec = channelSpec(item.channel);
              const issues = item.validation.issues;
              const errors = issues.filter((issue) => issue.level === "error");
              const warnings = issues.filter((issue) => issue.level !== "error");
              return (
                <Panel
                  key={item.key}
                  title={
                    <span>
                      {spec?.label ?? item.channel}{" "}
                      <span style={{ fontSize: 12, color: "var(--ws-muted)", fontFamily: "var(--ws-sans)" }}>
                        {item.language === "es" ? "Español" : "English"}
                      </span>
                    </span>
                  }
                  subtitle={spec?.format}
                  aside={
                    <>
                      <Tag tone={item.source === "ai" ? "accent" : item.source === "edited" ? "neutral" : "good"}>
                        {item.source === "ai" ? "AI" : item.source === "edited" ? "Edited" : "Template"}
                      </Tag>
                      {item.characterLimit && (
                        <Tag tone={item.overLimit ? "bad" : "neutral"}>
                          {item.characterCount.toLocaleString()} / {item.characterLimit.toLocaleString()}
                        </Tag>
                      )}
                      {item.savings === "saved" && <Tag tone="good">Saved</Tag>}
                    </>
                  }
                >
                  {item.headline && (
                    <div style={{ marginBottom: 10 }}>
                      <div style={styles.label}>Headline</div>
                      <div style={{ fontFamily: "var(--ws-serif)", fontSize: 20, lineHeight: 1.25 }}>{item.headline}</div>
                    </div>
                  )}
                  <TextArea
                    aria-label={`${spec?.label ?? item.channel} copy`}
                    rows={item.channel === "sms" ? 3 : 8}
                    value={item.body}
                    onChange={(event) => editItem(item.key, event.target.value)}
                    style={{ fontFamily: item.channel === "sms" ? "var(--ws-sans)" : "inherit" }}
                  />

                  {item.edits.length > 0 && (
                    <div style={{ marginTop: 10, border: "1px solid #e0cfa9", background: "#fbf5e7", borderRadius: 8, padding: "8px 10px" }}>
                      <div style={styles.label}>Fair-housing audit rewrites</div>
                      <ul style={{ margin: "4px 0 0", paddingLeft: 16, fontSize: 11.5, lineHeight: 1.55 }}>
                        {item.edits.map((edit) => (
                          <li key={`${edit.original}-${edit.replacement}`}>
                            “{edit.original}” → “{edit.replacement}” <span style={{ color: "var(--ws-muted)" }}>({edit.category})</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {errorCount(errors) > 0 && (
                    <ul style={{ margin: "10px 0 0", paddingLeft: 16, fontSize: 11.5, color: "var(--ws-danger)", lineHeight: 1.55 }}>
                      {errors.map((issue) => (
                        <li key={issue.message}>{issue.message}</li>
                      ))}
                    </ul>
                  )}
                  {warnings.length > 0 && (
                    <ul style={{ margin: "10px 0 0", paddingLeft: 16, fontSize: 11.5, color: "var(--ws-warn)", lineHeight: 1.6 }}>
                      {warnings.map((issue, index) => (
                        <li key={`${issue.message}-${index}`}>
                          {issue.category ? <strong>{issue.category}: </strong> : null}
                          {issue.message}
                          {issue.phrase ? <span style={{ color: "var(--ws-muted)" }}> — “{issue.phrase}”</span> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                  {item.notes.length > 0 && (
                    <ul style={{ margin: "10px 0 0", paddingLeft: 16, fontSize: 11.5, color: "var(--ws-muted)", lineHeight: 1.6 }}>
                      {item.notes.map((note) => (
                        <li key={note}>{note}</li>
                      ))}
                    </ul>
                  )}

                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12, alignItems: "center" }}>
                    <button
                      type="button"
                      className="ws-btn-primary"
                      onClick={() => void onSaveItem(item)}
                      disabled={item.savings === "saving" || !item.body.trim()}
                    >
                      {item.savings === "saving" ? "Saving…" : item.savings === "saved" ? "Saved" : "Save copy"}
                    </button>
                    <button type="button" className="ws-btn-quiet" onClick={() => void copyText(item)}>
                      Copy text
                    </button>
                    <button
                      type="button"
                      className="ws-btn-quiet"
                      onClick={() => void generateAi(item.channel, item.language)}
                      disabled={aiPending !== null || mode === "demo"}
                      title={mode === "demo" ? "AI generation is off in the demo workspace" : "Sends one request to the existing text gateway"}
                    >
                      {aiPending === item.key ? "Generating…" : "Generate with AI"}
                    </button>
                    {item.model && (
                      <span style={{ fontSize: 10.5, color: "var(--ws-muted)" }}>via {item.model}</span>
                    )}
                  </div>
                </Panel>
              );
            })}
          </div>
        </div>

        {/* ------------------------------------------------------- side rail */}
        <div style={{ display: "grid", gap: 18 }}>
          <Panel
            title="Missing facts"
            subtitle={
              facts
                ? `The copy can only say what is recorded. ${facts.missing.length} field${facts.missing.length === 1 ? "" : "s"} would strengthen it.`
                : "Checking the record…"
            }
            aside={
              <button type="button" className="ws-btn-quiet" onClick={() => setShowMissing((value) => !value)}>
                {showMissing ? "Hide" : "Show"}
              </button>
            }
            style={{ marginTop: 0 }}
          >
            {!showMissing ? null : !facts ? (
              <Empty>Reading the record.</Empty>
            ) : facts.missing.length === 0 ? (
              <Empty>Nothing the tools use is missing.</Empty>
            ) : (
              <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 8 }}>
                {facts.missing.map((item) => (
                  <li key={item.field} style={{ fontSize: 11.5, lineHeight: 1.55 }}>
                    <strong>{item.label}</strong>
                    <span style={{ color: "var(--ws-muted)" }}> — {item.why}</span>
                  </li>
                ))}
              </ul>
            )}
            <p style={{ margin: "12px 0 0", fontSize: 11.5 }}>
              <Link href={mode === "demo" ? "/workspace/properties?mode=demo" : "/workspace/properties"}>
                Edit the property record
              </Link>
            </p>
          </Panel>

          <Panel title="How this stays honest">
            <ul style={{ margin: 0, paddingLeft: 16, fontSize: 11.5, lineHeight: 1.65, color: "var(--ws-ink-soft)" }}>
              <li>Templates are fixed text plus saved facts. They never add a number that is not recorded.</li>
              <li>An absent fact drops its clause or word — it does not become a zero or a placeholder.</li>
              <li>Spanish templates keep a saved English description as written and say so; use AI for a translation.</li>
              <li>Announcement copy refuses a missing, unreadable or past open house date.</li>
              <li>The AI path runs the existing fair-housing audit and lists every rewrite above.</li>
              <li>Saving copies into the asset library. Nothing is posted to any channel.</li>
            </ul>
          </Panel>
        </div>
      </div>
    </StudioPage>
  );
}

function errorCount(list: Array<{ level: string }>): number {
  return list.filter((issue) => issue.level === "error").length;
}

export default ContentStudio;
