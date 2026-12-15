"use client";

/* eslint-disable @next/next/no-img-element */

/**
 * Properties — the manual property record, its photos, and a deterministic
 * facts audit.
 *
 * Scope owned here:
 * - Create or edit a `WorkspaceProperty` by hand: address, price, beds, baths,
 *   living area, status, description, features, open house and photos.
 * - Upload photos (multipart, re-encoded and stripped of metadata by the API),
 *   reorder them, remove them.
 * - Save through `useWorkspace().save`, which is the only write path in the
 *   workspace; MLS-imported properties arrive through the same state, so this
 *   screen never needs a second way to create one.
 * - Show what the record supports: verified facts, missing facts and what they
 *   block, arithmetic over saved numbers, and a comparison against other saved
 *   listings that says plainly it is not a market statistic.
 *
 * No AI call happens here, so this page works with no credential and no gateway.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
import {
  Banner,
  Empty,
  FactValue,
  Field,
  Input,
  Panel,
  Select,
  StudioPage,
  Tag,
  TextArea,
  styles,
} from "./studioUi";
import {
  contentApi,
  uploadPropertyPhoto,
} from "./contentStudioApi";
import type { FactsResult } from "./contentStudioApi";
import type { BrandKit, WorkspacePhoto, WorkspaceProperty } from "@/lib/workspace-types";

/* ----------------------------------------------------------------------- */
/* draft state                                                             */
/* ----------------------------------------------------------------------- */

type Draft = {
  address: string;
  city: string;
  state: string;
  price: string;
  beds: string;
  baths: string;
  sqft: string;
  status: string;
  description: string;
  featuresText: string;
  openHouse: string;
};

const STATUS_OPTIONS = ["Active", "Coming Soon", "Pending", "Sold", "Withdrawn", "Draft"];

function fromProperty(property: WorkspaceProperty | null): Draft {
  return {
    address: property?.address ?? "",
    city: property?.city ?? "",
    state: property?.state ?? "",
    price: property?.price === null || property?.price === undefined ? "" : String(property.price),
    beds: property?.beds === null || property?.beds === undefined ? "" : String(property.beds),
    baths: property?.baths === null || property?.baths === undefined ? "" : String(property.baths),
    sqft: property?.sqft === null || property?.sqft === undefined ? "" : String(property.sqft),
    status: property?.status ?? "Active",
    description: property?.description ?? "",
    featuresText: (property?.features ?? []).join("\n"),
    openHouse: property?.openHouse ?? "",
  };
}

/** An empty numeric field is "not recorded"; anything unreadable is an error, not a zero. */
function parseNumber(value: string, label: string, max: number): number | null {
  const text = value.replace(/[$,]/g, "").trim();
  if (!text) return null;
  const number = Number(text);
  if (!Number.isFinite(number) || number < 0) {
    throw new Error(`${label} must be a positive number, or left blank.`);
  }
  if (number > max) throw new Error(`${label} looks too large — check the value.`);
  return number;
}

function draftToProperty(
  draft: Draft,
  base: WorkspaceProperty | null,
  photos: WorkspacePhoto[],
  isDemo: boolean,
): WorkspaceProperty {
  const address = draft.address.trim();
  if (!address) throw new Error("A street address is required before saving.");
  const features = draft.featuresText
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, 40);
  return {
    id: base?.id ?? `prop-${crypto.randomUUID().slice(0, 8)}`,
    listingId: base?.listingId ?? null,
    address: address.slice(0, 300),
    city: draft.city.trim().slice(0, 120),
    state: draft.state.trim().slice(0, 60),
    price: parseNumber(draft.price, "Price", 1e10),
    beds: parseNumber(draft.beds, "Bedrooms", 100),
    baths: parseNumber(draft.baths, "Bathrooms", 100),
    sqft: parseNumber(draft.sqft, "Living area", 1e8),
    status: draft.status || "Active",
    description: draft.description.trim().slice(0, 4000),
    features,
    photos,
    openHouse: draft.openHouse.trim() || null,
    isDemo,
  };
}

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function photoUrl(photo: WorkspacePhoto): string {
  return photo.editedUrl ?? photo.url ?? photo.originalUrl;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "That did not work. Try again.";
}

/* ----------------------------------------------------------------------- */
/* component                                                              */
/* ----------------------------------------------------------------------- */

export function PropertyStudio({ initialPropertyId }: { initialPropertyId?: string } = {}) {
  const { state, mode, save, remove, activePropertyId, setActivePropertyId } = useWorkspace();
  const brandKit: BrandKit | null =
    state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0] ?? null;
  const active =
    state.properties.find((property) => property.id === (initialPropertyId ?? activePropertyId)) ??
    state.properties[0] ??
    null;

  const [draft, setDraft] = useState<Draft>(() => fromProperty(active));
  const [photos, setPhotos] = useState<WorkspacePhoto[]>(active?.photos ?? []);
  const [baseline, setBaseline] = useState<string>(() => JSON.stringify(fromProperty(active)));
  const [photoBaseline, setPhotoBaseline] = useState(() => JSON.stringify(active?.photos ?? []));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const [isNew, setIsNew] = useState(false);
  const [facts, setFacts] = useState<FactsResult | null>(null);
  const [factsBusy, setFactsBusy] = useState(false);
  const [factsError, setFactsError] = useState<string | null>(null);
  const factsSequence = useRef(0);

  // The server's draft is the only source of truth for this property; a
  // workspace refresh from another tool must not silently discard typing, so
  // only an id change resets the form.
  const loadedId = useRef<string | null>(active?.id ?? null);
  useEffect(() => {
    if (isNew) return;
    if (loadedId.current === (active?.id ?? null)) return;
    loadedId.current = active?.id ?? null;
    setDraft(fromProperty(active));
    setPhotos(active?.photos ?? []);
    setBaseline(JSON.stringify(fromProperty(active)));
    setPhotoBaseline(JSON.stringify(active?.photos ?? []));
    setFacts(null);
  }, [active, isNew]);

  const dirty = JSON.stringify(draft) !== baseline || JSON.stringify(photos) !== photoBaseline;

  const reloadFacts = useCallback(
    async (property: WorkspaceProperty | null) => {
      if (!property) {
        setFacts(null);
        return;
      }
      const request = ++factsSequence.current;
      setFactsBusy(true);
      setFactsError(null);
      try {
        const result = await contentApi.facts(mode, {
          property,
          portfolio: state.properties,
          brandKit,
          agent: state.agent,
        });
        if (factsSequence.current === request) setFacts(result);
      } catch (err) {
        if (factsSequence.current === request) setFactsError(errorText(err));
      } finally {
        if (factsSequence.current === request) setFactsBusy(false);
      }
    },
    [brandKit, mode, state.agent, state.properties],
  );

  useEffect(() => {
    if (isNew) return;
    // Every state write in `reloadFacts` is behind its own await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reloadFacts(active);
  }, [active, isNew, reloadFacts]);

  const update = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  const startNew = () => {
    setIsNew(true);
    loadedId.current = null;
    setDraft(fromProperty(null));
    setBaseline(JSON.stringify(fromProperty(null)));
    setPhotos([]);
    setFacts(null);
    setError(null);
    setNotice("New property — nothing is saved until you press Save property.");
  };

  const cancelNew = () => {
    setIsNew(false);
    loadedId.current = active?.id ?? null;
    setDraft(fromProperty(active));
    setBaseline(JSON.stringify(fromProperty(active)));
    setPhotoBaseline(JSON.stringify(active?.photos ?? []));
    setPhotos(active?.photos ?? []);
    setNotice(null);
    setError(null);
  };

  const saveDraft = async () => {
    setError(null);
    let record: WorkspaceProperty;
    try {
      record = draftToProperty(draft, isNew ? null : active, photos, mode === "demo");
    } catch (err) {
      setError(errorText(err));
      return;
    }
    setSaving(true);
    try {
      const saved = await save("properties", record);
      setIsNew(false);
      loadedId.current = saved.id;
      setDraft(fromProperty(saved));
      setBaseline(JSON.stringify(fromProperty(saved)));
      setPhotoBaseline(JSON.stringify(saved.photos));
      setPhotos(saved.photos);
      setActivePropertyId(saved.id);
      setNotice(`Saved ${saved.address}.`);
      await reloadFacts(saved);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const deleteProperty = async () => {
    if (!active) return;
    if (!window.confirm(`Remove ${active.address} from this workspace? Photos stay on disk.`)) return;
    try {
      await remove("properties", active.id);
      setIsNew(false);
      setNotice(`Removed ${active.address}.`);
      setFacts(null);
    } catch (err) {
      setError(errorText(err));
    }
  };

  /* photos ---------------------------------------------------------------- */

  const propertyIdForUpload = isNew ? null : active?.id ?? null;
  const canUpload = Boolean(propertyIdForUpload) && photos.length < 60;

  const handleFiles = async (files: FileList | File[]) => {
    if (!propertyIdForUpload) {
      setError("Save the property first — photos are stored against its id.");
      return;
    }
    const list = Array.from(files).slice(0, Math.max(0, 60 - photos.length));
    if (!list.length) return;
    setUploading(true);
    setError(null);
    const uploaded: WorkspacePhoto[] = [];
    const failed: string[] = [];
    try {
      for (const file of list) {
        try {
          uploaded.push(await uploadPropertyPhoto(mode, propertyIdForUpload, file));
        } catch (err) {
          failed.push(`${file.name}: ${errorText(err)}`);
        }
      }
      if (uploaded.length) {
        const next = [...photos, ...uploaded];
        setPhotos(next);
        setNotice(
          `Added ${uploaded.length} photo${uploaded.length === 1 ? "" : "s"}. Press Save property to attach ${uploaded.length === 1 ? "it" : "them"} to the record.`,
        );
      }
      if (failed.length) setError(failed.join(" · "));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const movePhoto = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= photos.length) return;
    const next = [...photos];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    setPhotos(next);
  };

  const dropPhoto = async (photo: WorkspacePhoto) => {
    if (!window.confirm("Remove this photo from the property? The local file is retained so saved designs and websites do not break.")) return;
    setPhotos((current) => current.filter((item) => item.id !== photo.id));
    setNotice("Photo removed from this draft. Press Save property to update the record; the local file is retained for existing assets.");
  };

  /* facts panel ----------------------------------------------------------- */

  const readiness = useMemo(() => Object.entries(facts?.channels ?? {}), [facts]);
  const blocking = useMemo(
    () => readiness.filter(([, value]) => !value.ready),
    [readiness],
  );

  return (
    <StudioPage
      overline={mode === "demo" ? "Demo workspace · fictional data" : "Properties"}
      title="Property studio"
      lede={
        <>
          Build a property record by hand, attach photos, then see exactly which facts the
          record supports. Copy tools read this record; nothing here is invented to fill a gap.
        </>
      }
      actions={
        <>
          {active?.listingId && (
            <Link className="ws-btn-quiet" href={`/l/${active.listingId}`}>
              Open MLS listing
            </Link>
          )}
          {!isNew && (
            <button type="button" className="ws-btn-quiet" onClick={startNew}>
              New manual property
            </button>
          )}
          {isNew && (
            <button type="button" className="ws-btn-quiet" onClick={cancelNew}>
              Cancel
            </button>
          )}
          <button
            type="button"
            className="ws-btn-primary"
            onClick={() => void saveDraft()}
            disabled={saving || (!dirty && !isNew)}
          >
            {saving ? "Saving…" : isNew ? "Save property" : dirty ? "Save changes" : "Saved"}
          </button>
        </>
      }
    >
      {error && <Banner tone="error" onDismiss={() => setError(null)}>{error}</Banner>}
      {notice && <Banner tone="notice" onDismiss={() => setNotice(null)}>{notice}</Banner>}

      <div style={{ display: "grid", gap: 18, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 360px), 1fr))", marginTop: 18, alignItems: "start" }}>
        {/* ---------------------------------------------------------- form */}
        <Panel
          title={isNew ? "New property" : active ? active.address : "No property selected"}
          subtitle={
            isNew
              ? "Fictional or real, this record is local to the workspace. Every field is optional except the address."
              : active?.listingId
                ? "Imported from MLS. Edits here override the imported values; re-importing leaves them alone."
                : active?.isDemo
                  ? "Fictional demo property. Edits are confined to the demo workspace."
                  : "Hand-entered property record."
          }
          aside={active?.isDemo || isNew ? <Tag tone="warn">Demo-safe</Tag> : undefined}
          style={{ marginTop: 0 }}
        >
          <div style={{ display: "grid", gap: 12 }}>
            <Field label="Street address" htmlFor="p-address">
              <Input
                id="p-address"
                value={draft.address}
                onChange={(event) => update("address", event.target.value)}
                placeholder="4107 Alder Grove Lane"
                maxLength={300}
              />
            </Field>
            <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0,2fr) minmax(0,1fr)" }}>
              <Field label="City" htmlFor="p-city">
                <Input id="p-city" value={draft.city} onChange={(event) => update("city", event.target.value)} maxLength={120} />
              </Field>
              <Field label="State" htmlFor="p-state">
                <Input id="p-state" value={draft.state} onChange={(event) => update("state", event.target.value)} maxLength={60} placeholder="TX" />
              </Field>
            </div>
            <div style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(4, minmax(0,1fr))" }}>
              <Field label="Price (USD)" htmlFor="p-price" hint="Blank = not recorded">
                <Input id="p-price" inputMode="decimal" value={draft.price} onChange={(event) => update("price", event.target.value)} placeholder="689000" />
              </Field>
              <Field label="Beds" htmlFor="p-beds">
                <Input id="p-beds" inputMode="decimal" value={draft.beds} onChange={(event) => update("beds", event.target.value)} placeholder="4" />
              </Field>
              <Field label="Baths" htmlFor="p-baths">
                <Input id="p-baths" inputMode="decimal" value={draft.baths} onChange={(event) => update("baths", event.target.value)} placeholder="2.5" />
              </Field>
              <Field label="Sq ft" htmlFor="p-sqft">
                <Input id="p-sqft" inputMode="decimal" value={draft.sqft} onChange={(event) => update("sqft", event.target.value)} placeholder="2780" />
              </Field>
            </div>
            <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0,1fr) minmax(0,1.4fr)" }}>
              <Field label="Status" htmlFor="p-status">
                <Select id="p-status" value={draft.status} onChange={(event) => update("status", event.target.value)}>
                  {STATUS_OPTIONS.map((option) => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </Select>
              </Field>
              <Field
                label="Open house"
                htmlFor="p-openHouse"
                hint="YYYY-MM-DD or YYYY-MM-DDTHH:MM. Announcement copy refuses a missing or past date."
              >
                <Input id="p-openHouse" value={draft.openHouse} onChange={(event) => update("openHouse", event.target.value)} placeholder="2026-12-20T14:00" maxLength={120} />
              </Field>
            </div>
            <Field label="Description" htmlFor="p-description" hint={`${draft.description.length.toLocaleString()} / 4,000 characters`}>
              <TextArea
                id="p-description"
                rows={5}
                value={draft.description}
                onChange={(event) => update("description", event.target.value.slice(0, 4000))}
                placeholder="What a buyer would need to know, in plain language."
              />
            </Field>
            <Field label="Features" htmlFor="p-features" hint="One per line. The copy templates quote these exactly.">
              <TextArea
                id="p-features"
                rows={4}
                value={draft.featuresText}
                onChange={(event) => update("featuresText", event.target.value)}
                placeholder={"Screened porch\nKitchen island\nFenced garden"}
              />
            </Field>
          </div>
        </Panel>

        {/* ---------------------------------------------------------- facts */}
        <div style={{ display: "grid", gap: 18 }}>
          <Panel
            title="What the record supports"
            subtitle={
              factsBusy
                ? "Checking the saved facts…"
                : "Verified facts, arithmetic over saved numbers, and what is missing."
            }
            aside={
              facts ? (
                <Tag tone={facts.missing.length ? "warn" : "good"}>
                  {facts.missing.length ? `${facts.missing.length} missing` : "Complete"}
                </Tag>
              ) : undefined
            }
            style={{ marginTop: 0 }}
          >
            {factsError && <Banner tone="error">{factsError}</Banner>}
            {!facts && !factsBusy && isNew && (
              <Empty>Save this property to run the facts audit.</Empty>
            )}
            {facts && (
              <div style={{ display: "grid", gap: 14 }}>
                <div>
                  <div style={styles.h3}>Verified</div>
                  <dl style={{ display: "grid", gap: 7, margin: 0 }}>
                    {facts.verified.map((fact) => (
                      <div key={fact.label} style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1.2fr)", gap: 8 }}>
                        <dt style={{ fontSize: 12, color: "var(--ws-muted)" }}>{fact.label}</dt>
                        <dd style={{ margin: 0, fontSize: 12.5 }}>
                          {fact.value}
                          {fact.note && <span style={{ display: "block", fontSize: 10.5, color: "var(--ws-muted)" }}>{fact.note}</span>}
                        </dd>
                      </div>
                    ))}
                    {!facts.verified.length && <Empty>Nothing is recorded yet.</Empty>}
                  </dl>
                </div>

                <div>
                  <div style={styles.h3}>Missing · and what it blocks</div>
                  {facts.missing.length === 0 ? (
                    <Empty>Every fact the tools use is recorded.</Empty>
                  ) : (
                    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 10 }}>
                      {facts.missing.map((item) => (
                        <li key={item.field} style={{ border: "1px solid var(--ws-line)", borderRadius: 9, padding: "9px 11px", background: "var(--ws-paper)" }}>
                          <div style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
                            <strong style={{ fontSize: 12.5 }}>{item.label}</strong>
                            <Tag tone="warn">{item.field}</Tag>
                          </div>
                          <p style={{ margin: "4px 0 0", fontSize: 11.5, color: "var(--ws-muted)", lineHeight: 1.55 }}>{item.why}</p>
                          {item.blocks.length > 0 && (
                            <p style={{ margin: "5px 0 0", fontSize: 10.5, color: "var(--ws-muted)" }}>
                              Limits: {item.blocks.join(", ")}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                {facts.comparisons.length > 0 && (
                  <div>
                    <div style={styles.h3}>Internal comparison</div>
                    {facts.comparisons.map((comparison) => (
                      <p key={comparison.kind} style={{ margin: "0 0 6px", fontSize: 11.5, lineHeight: 1.6, color: "var(--ws-ink-soft)" }}>
                        {comparison.message}
                      </p>
                    ))}
                  </div>
                )}

                {facts.recommendations.length > 0 && (
                  <div>
                    <div style={styles.h3}>Recommended next</div>
                    <ol style={{ margin: 0, paddingLeft: 16, display: "grid", gap: 7 }}>
                      {facts.recommendations.map((item) => (
                        <li key={item.title} style={{ fontSize: 12, lineHeight: 1.55 }}>
                          <strong>{item.title}.</strong>{" "}
                          <span style={{ color: "var(--ws-muted)" }}>{item.detail}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                )}

                {blocking.length > 0 && (
                  <div>
                    <div style={styles.h3}>Channels not ready</div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                      {blocking.map(([id, value]) => (
                        <Tag key={id} tone="warn" title={value.warnings.join(" · ")}>
                          {value.label}
                        </Tag>
                      ))}
                    </div>
                  </div>
                )}

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <Link className="ws-btn-quiet" href={mode === "demo" ? "/workspace/content?mode=demo" : "/workspace/content"}>
                    Write copy
                  </Link>
                  <Link className="ws-btn-quiet" href={mode === "demo" ? "/workspace/websites?mode=demo" : "/workspace/websites"}>
                    Build website
                  </Link>
                </div>
              </div>
            )}
          </Panel>

          {/* ------------------------------------------------------- photos */}
          <Panel
            title="Photos"
            subtitle={`${photos.length} local image${photos.length === 1 ? "" : "s"} · uploaded files are re-encoded and stripped of metadata.`}
            aside={photos.length === 0 ? <Tag tone="warn">None</Tag> : undefined}
          >
            {!isNew && (
              <>
                <div
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDragOver(true);
                  }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={(event) => {
                    event.preventDefault();
                    setDragOver(false);
                    if (event.dataTransfer.files?.length) void handleFiles(event.dataTransfer.files);
                  }}
                  style={{
                    border: `1px dashed ${dragOver ? "var(--ws-accent)" : "var(--ws-line)"}`,
                    borderRadius: 10,
                    padding: "14px 12px",
                    textAlign: "center",
                    background: dragOver ? "var(--ws-soft)" : "var(--ws-paper)",
                    transition: "background 120ms ease, border-color 120ms ease",
                  }}
                >
                  <p style={{ margin: "0 0 8px", fontSize: 12, color: "var(--ws-muted)" }}>
                    Drag photos here, or
                  </p>
                  <button
                    type="button"
                    className="ws-btn-quiet"
                    onClick={() => fileInput.current?.click()}
                    disabled={uploading || !canUpload}
                  >
                    {uploading ? "Uploading…" : "Choose photos"}
                  </button>
                  <input
                    ref={fileInput}
                    type="file"
                    accept="image/*"
                    multiple
                    hidden
                    onChange={(event) => {
                      if (event.target.files?.length) void handleFiles(event.target.files);
                    }}
                  />
                  <p style={{ margin: "8px 0 0", fontSize: 10.5, color: "var(--ws-muted)" }}>
                    JPEG, PNG or WebP up to 15 MB. {canUpload ? "" : photos.length >= 60 ? "The record holds 60 photos." : ""}
                  </p>
                </div>

                {photos.length > 0 && (
                  <ul style={{ listStyle: "none", margin: "12px 0 0", padding: 0, display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))" }}>
                    {photos.map((photo, index) => (
                      <li key={photo.id} style={{ border: "1px solid var(--ws-line)", borderRadius: 9, overflow: "hidden", background: "#fff" }}>
                        <img src={photoUrl(photo)} alt={`Photo ${index + 1}`} style={{ width: "100%", aspectRatio: "4 / 3", objectFit: "cover", display: "block" }} />
                        <div style={{ display: "flex", alignItems: "center", gap: 2, padding: "4px 5px" }}>
                          <span style={{ fontSize: 10.5, color: "var(--ws-muted)", marginRight: "auto" }}>{index === 0 ? "Hero" : `#${index + 1}`}</span>
                          <button type="button" onClick={() => movePhoto(index, -1)} disabled={index === 0} aria-label="Move earlier" style={iconButton}>←</button>
                          <button type="button" onClick={() => movePhoto(index, 1)} disabled={index === photos.length - 1} aria-label="Move later" style={iconButton}>→</button>
                          <button type="button" onClick={() => void dropPhoto(photo)} aria-label="Remove photo" style={{ ...iconButton, color: "var(--ws-danger)" }}>×</button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
            {isNew && <Empty>Save the property before uploading photos.</Empty>}
          </Panel>

          {!isNew && active && (
            <Panel title="Record" subtitle="Removing a record does not delete the photos already on disk.">
              <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: 12.5 }}>
                <div><span style={{ color: "var(--ws-muted)" }}>Listing: </span>{active.listingId ?? "manual"}</div>
                <div><span style={{ color: "var(--ws-muted)" }}>Price: </span>{active.price === null ? <span style={styles.absent}>Not recorded</span> : money.format(active.price)}</div>
                <div><span style={{ color: "var(--ws-muted)" }}>Beds: </span><FactValue value={active.beds} /></div>
                <div><span style={{ color: "var(--ws-muted)" }}>Baths: </span><FactValue value={active.baths} /></div>
                <div><span style={{ color: "var(--ws-muted)" }}>Sq ft: </span><FactValue value={active.sqft} /></div>
              </div>
              <div style={{ marginTop: 12 }}>
                <button type="button" className="ws-btn-quiet" onClick={() => void deleteProperty()} style={{ color: "var(--ws-danger)", borderColor: "#d6a9a1" }}>
                  Remove property
                </button>
              </div>
            </Panel>
          )}
        </div>
      </div>
    </StudioPage>
  );
}

const iconButton: React.CSSProperties = {
  border: "1px solid var(--ws-line)",
  borderRadius: 6,
  background: "#fff",
  width: 22,
  height: 20,
  fontSize: 11,
  lineHeight: 1,
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
};

export default PropertyStudio;
