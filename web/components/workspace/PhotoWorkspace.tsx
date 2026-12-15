"use client";

/* eslint-disable @next/next/no-img-element */

/**
 * Photo room — the listing-photo workspace.
 *
 * What is real here:
 * - The before/after comparison is a native clip-slider over two images.
 * - Presets run through the existing `POST /api/photos/{id}/edit` route, which
 *   is a billed gpt-image-2 request. Nothing is sent until the user confirms a
 *   specific preset in the panel below the photo.
 * - Version history is read from the photo record and, for live listings, the
 *   platform's own edit jobs.
 *
 * What is deliberately not pretended:
 * - Demo listings are fictional and are not in the API photo store, so gateway
 *   presets are disabled in demo mode instead of being faked with a filter.
 * - The brightness/contrast sliders are a local viewing aid. They never write
 *   an image, never call a model, and say so.
 * - Virtual staging changes the photograph. The confirmation step and the
 *   disclosure block spell that out; the done-state carries a staging label.
 *
 * Small persistence choices: favourites and the selected photo are per-browser
 * (localStorage). Photo disclosures are written back onto the workspace photo
 * record when the workspace API accepts it, and fall back to "copy this text"
 * when the record cannot be saved.
 */

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Job, ListingDetail } from "@/lib/types";
import type { WorkspacePhoto, WorkspaceProperty } from "@/lib/workspace-types";
import { PhotoStudio } from "@/components/PhotoStudio";
import { useWorkspace } from "./WorkspaceProvider";

const QUALITY = ["low", "medium", "high"] as const;
type Quality = (typeof QUALITY)[number];

type Preset = {
  id: string;
  label: string;
  detail: string;
  /** The `preset` value posted to /api/photos/{id}/edit. */
  routePreset: string;
  prompt: string;
  kind: "tone" | "staging" | "content";
  needs?: "exterior" | "interior";
};

const PRESETS: Preset[] = [
  {
    id: "brighten",
    label: "Brighten / HDR",
    detail: "Lift shadows toward neutral daylight. Nothing is added, removed or moved.",
    routePreset: "brighten",
    prompt: "",
    kind: "tone",
  },
  {
    id: "staging",
    label: "Virtual staging",
    detail:
      "Add furniture, rug and decor to an empty room. This changes what the photo shows and must be disclosed.",
    routePreset: "",
    prompt:
      "Virtually stage this empty interior room for real-estate marketing. Add a neutral sofa, an area rug, a coffee table and a plant that fit the room's real size, perspective, flooring and lighting. Keep the architecture, windows, doors, walls and framing exactly as they are. Do not add any text or watermark.",
    kind: "staging",
  },
  {
    id: "declutter",
    label: "Declutter",
    detail: "Remove small countertop clutter and personal items. The room itself stays.",
    routePreset: "",
    prompt:
      "Clean up this real-estate interior photo: remove small countertop clutter, fridge magnets, loose cables and personal items from surfaces. Keep every piece of furniture and the room's architecture exactly in place. Keep the same framing, lighting and colours.",
    kind: "content",
  },
  {
    id: "twilight",
    label: "Exterior twilight",
    detail: "Recolour an exterior to an evening sky. Only meaningful on an exterior shot.",
    routePreset: "",
    prompt:
      "Convert this exterior real-estate photo from daylight to a warm twilight. Keep the house, landscaping, driveway and framing exactly as they are; change the sky and the light to an early-evening look with warm interior window glow.",
    kind: "tone",
    needs: "exterior",
  },
];

const DISCLOSURES: Record<string, string> = {
  staging: "Virtually staged. Furniture and decor shown are digital renderings and are not in the home.",
  tone: "Digitally edited to improve lighting and colour; room contents are unchanged.",
  content: "Digitally edited: small items have been removed from the photograph; the room itself is unchanged.",
};

const FAVORITES_KEY = "ams:workspace:photo-favorites";
const SELECTED_KEY = "ams:workspace:photo-selected";
const PROPERTY_KEY = "ams:workspace:photo-property";
const BRIDGE_KEY = "ams:workspace:photo";

type LocalJob = {
  id: string;
  photoKey: string;
  presetId: string;
  quality: Quality;
  status: Job["status"];
  error: string | null;
  editedUrl: string | null;
  seconds: number;
};

type VersionEntry = { id: string; url: string; prompt: string | null; createdAt: string | null; source: "record" | "job" };

function readStore<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function writeStore(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // A browser with storage blocked loses favourites across reloads; the
    // photo still works, so this is not worth an error dialog.
  }
}

function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    if (/unreachable/i.test(err.message)) return `${err.message}. Check that the API service is running.`;
    return err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

function clock(iso: string | null): string {
  if (!iso) return "unknown time";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "unknown time" : date.toLocaleString();
}

function editedFor(property: WorkspaceProperty | null, photo: WorkspacePhoto | null): string | null {
  if (!photo) return null;
  return photo.editedUrl ?? null;
}

export function PhotoWorkspace({ initialPropertyId }: { initialPropertyId?: string }) {
  const { state, error: providerError, mode, save, activePropertyId, setActivePropertyId } = useWorkspace();

  // Which listing this room is looking at. The workspace's active property
  // drives it, but the room remembers its own choice across reloads so the
  // photo bookmarks below stay attached to the same listing.
  const [listingChoice, setListingChoice] = useState<string | null>(null);
  useEffect(() => {
    queueMicrotask(() => setListingChoice(readStore<string | null>(`${PROPERTY_KEY}:${mode}`, null)));
  }, [mode]);

  // Priority: an explicit prop, then this room's remembered listing, then the
  // workspace's active property. The provider resets `activePropertyId` to the
  // first listing on every load, so it cannot outrank a remembered choice or
  // the bookmarked photo would silently jump to another listing on reload.
  const property = useMemo(() => {
    const remembered = listingChoice ? state.properties.find((item) => item.id === listingChoice) : undefined;
    const fromProp = initialPropertyId ? state.properties.find((item) => item.id === initialPropertyId) : undefined;
    const fromWorkspace = activePropertyId ? state.properties.find((item) => item.id === activePropertyId) : undefined;
    return fromProp ?? remembered ?? fromWorkspace ?? state.properties[0] ?? null;
  }, [activePropertyId, initialPropertyId, listingChoice, state.properties]);

  const chooseProperty = (id: string) => {
    setListingChoice(id);
    writeStore(`${PROPERTY_KEY}:${mode}`, id);
    setActivePropertyId(id);
  };

  const photos = useMemo(() => property?.photos ?? [], [property?.photos]);
  const [selectedPhotoId, setSelectedPhotoId] = useState<string | null>(null);
  const [favorites, setFavorites] = useState<string[]>([]);
  const [compare, setCompare] = useState(0.5);
  const [previewOnly, setPreviewOnly] = useState({ brightness: 100, contrast: 100, warmth: 0, on: false });
  const [presetId, setPresetId] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [quality, setQuality] = useState<Quality>("low");
  const [job, setJob] = useState<LocalJob | null>(null);
  const [detail, setDetail] = useState<ListingDetail | null>(null);
  const [detailState, setDetailState] = useState<"idle" | "loading" | "ready" | "missing" | "error">("idle");
  const [detailError, setDetailError] = useState<string | null>(null);
  const [showLegacyStudio, setShowLegacyStudio] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [disclosureDraft, setDisclosureDraft] = useState("");
  const [savingDisclosure, setSavingDisclosure] = useState(false);
  const [showVersionPicker, setShowVersionPicker] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const sliderRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  /* ----- favourites / selected photo ----- */
  useEffect(() => {
    queueMicrotask(() => {
      setFavorites(readStore<string[]>(`${FAVORITES_KEY}:${mode}`, []));
      setSelectedPhotoId(readStore<string | null>(`${SELECTED_KEY}:${mode}`, null));
    });
  }, [mode]);

  // A selected id that no longer exists (or a first visit) resolves to the
  // first photo without a second effect writing over a live choice.
  const resolvedPhotoId =
    selectedPhotoId && photos.some((photo) => photo.id === selectedPhotoId) ? selectedPhotoId : photos[0]?.id ?? null;
  const selected = photos.find((photo) => photo.id === resolvedPhotoId) ?? null;

  // Remember the resolved photo so a reload lands on the same one.
  useEffect(() => {
    if (resolvedPhotoId && resolvedPhotoId !== selectedPhotoId) {
      queueMicrotask(() => {
        setDisclosureDraft(photos.find((photo) => photo.id === resolvedPhotoId)?.disclosure ?? "");
        writeStore(`${SELECTED_KEY}:${mode}`, resolvedPhotoId);
        setSelectedPhotoId(resolvedPhotoId);
      });
    }
  }, [resolvedPhotoId, selectedPhotoId, photos, mode]);

  const toggleFavorite = (id: string) => {
    setFavorites((current) => {
      const next = current.includes(id) ? current.filter((item) => item !== id) : [...current, id];
      writeStore(`${FAVORITES_KEY}:${mode}`, next);
      return next;
    });
  };

  /* ----- listing detail (live only) for real PhotoStudio + job history ----- */
  useEffect(() => {
    const listingId = property?.listingId ?? null;
    if (mode !== "live" || !listingId) {
      queueMicrotask(() => {
        setDetail(null);
        setDetailState("idle");
      });
      return;
    }
    let cancelled = false;
    queueMicrotask(() => {
      setDetailState("loading");
      setDetailError(null);
    });
    api
      .listing(listingId)
      .then((result) => {
        if (cancelled) return;
        setDetail(result);
        setDetailState("ready");
      })
      .catch((err) => {
        if (cancelled) return;
        setDetail(null);
        setDetailError(describeError(err));
        setDetailState(err instanceof ApiError && /not found/i.test(err.message) ? "missing" : "error");
      });
    return () => {
      cancelled = true;
    };
  }, [mode, property?.listingId]);

  /* ----- live job history for the selected photo ----- */
  const livePhoto = useMemo(() => {
    if (!detail || !property) return null;
    // Workspace photo ids are the listing-scoped `{listingId}_{NN}` ids the API
    // store uses, so the same photo is addressable in both places.
    return detail.photos.find((photo) => photo.id === selected?.id) ?? null;
  }, [detail, property, selected?.id]);

  const versions = useMemo<VersionEntry[]>(() => {
    const list: VersionEntry[] = [];
    (selected?.versions ?? []).forEach((version) => {
      list.push({ id: version.id, url: version.url, prompt: version.prompt ?? null, createdAt: version.createdAt ?? null, source: "record" });
    });
    if (detail) {
      detail.jobs
        .filter((entry) => entry.photo_id === selected?.id && entry.status === "done")
        .forEach((entry) => {
          list.push({
            id: entry.id,
            url: "",
            prompt: null,
            createdAt: new Date(entry.created_at * 1000).toISOString(),
            source: "job",
          });
        });
    }
    return list;
  }, [detail, selected]);

  /* ----- job polling ----- */
  const refreshDetail = useCallback(async () => {
    const listingId = property?.listingId;
    if (mode !== "live" || !listingId) return;
    try {
      setDetail(await api.listing(listingId));
      setDetailState("ready");
    } catch (err) {
      setDetailError(describeError(err));
    }
  }, [mode, property?.listingId]);

  const poll = useCallback(
    (jobId: string, photoKey: string, preset: string, chosenQuality: Quality, startedAt: number) => {
      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const record = await api.job(jobId);
          setJob((current) =>
            current && current.id === jobId
              ? {
                  ...current,
                  status: record.status,
                  error: record.error,
                  editedUrl: record.result?.editedUrl ?? current.editedUrl,
                  seconds: Math.round((Date.now() - startedAt) / 1000),
                }
              : current,
          );
          if (record.status === "done" || record.status === "failed") {
            if (pollRef.current) clearInterval(pollRef.current);
            pollRef.current = null;
            if (record.status === "done") {
              setNote("The edit finished and is stored on the photo record.");
              await refreshDetail();
            }
          }
        } catch {
          // transient poll failure; keep polling until the server answers
        }
      }, 3000);
    },
    [refreshDetail],
  );

  // Reattach to an edit that was already running when the page loaded.
  useEffect(() => {
    if (!detail) return;
    const running = detail.jobs.find((entry) => (entry.status === "queued" || entry.status === "running") && entry.photo_id);
    if (!running || !running.photo_id) return;
    if (job && job.id === running.id) return;
    const runningId = running.id;
    const runningPhoto = running.photo_id;
    const runningStatus = running.status as Job["status"];
    queueMicrotask(() => {
      setJob({
        id: runningId,
        photoKey: runningPhoto,
        presetId: "unknown",
        quality: "medium",
        status: runningStatus,
        error: null,
        editedUrl: null,
        seconds: 0,
      });
      poll(runningId, runningPhoto, "unknown", "medium", Date.now());
    });
  }, [detail, job, poll]);

  useEffect(() => {
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  const running = Boolean(job && (job.status === "queued" || job.status === "running") && job.photoKey === selected?.id);

  /* ----- run a preset through the existing route ----- */
  const runPreset = async () => {
    const preset = PRESETS.find((item) => item.id === presetId);
    if (!preset || !selected) return;
    if (mode === "demo") {
      setError("Demo mode is fictional and never calls the image gateway. Switch to a live listing to run a real edit.");
      return;
    }
    if (!livePhoto) {
      setError(
        detailState === "missing"
          ? "This listing is no longer in the API store, so its photos cannot be edited. Re-run the lookup, then try again."
          : "The API copy of this photo has not loaded yet, so an edit cannot start.",
      );
      return;
    }
    if (!confirmed) {
      setError("Tick the confirmation box first — that request is billed and takes minutes.");
      return;
    }
    setError(null);
    setNote(null);
    const startedAt = Date.now();
    try {
      const result = await api.editPhoto(livePhoto.id, {
        prompt: preset.prompt,
        preset: preset.routePreset,
        quality,
      });
      setJob({
        id: result.jobId,
        photoKey: selected.id,
        presetId: preset.id,
        quality,
        status: "queued",
        error: null,
        editedUrl: null,
        seconds: 0,
      });
      poll(result.jobId, selected.id, preset.id, quality, startedAt);
      setConfirmed(false);
      setNote(`Started "${preset.label}" at ${quality} quality. gpt-image-2 usually takes 1–5 minutes.`);
    } catch (err) {
      setError(describeError(err));
    }
  };

  /* ----- disclosure write ----- */
  const saveDisclosure = async (text: string) => {
    if (!property || !selected) return;
    setSavingDisclosure(true);
    setError(null);
    try {
      const next: WorkspaceProperty = {
        ...property,
        photos: property.photos.map((photo) => (photo.id === selected.id ? { ...photo, disclosure: text || null } : photo)),
      };
      await save("properties", next);
      setNote(text ? "Disclosure saved on the photo record." : "Disclosure cleared on the photo record.");
    } catch (err) {
      setError(`${describeError(err)} The text is below so you can copy it instead.`);
    } finally {
      setSavingDisclosure(false);
    }
  };

  /* ----- hand the selected photo to the design studio ----- */
  const sendToDesign = () => {
    if (!selected) return;
    const payload = {
      url: selected.editedUrl ?? selected.url,
      originalUrl: selected.originalUrl ?? selected.url,
      propertyId: property?.id ?? null,
      photoId: selected.id,
      label: property?.address?.split(",")[0]?.trim() || selected.id,
      disclosure: selected.disclosure ?? (selected.editedUrl ? DISCLOSURES.tone : null),
    };
    writeStore(BRIDGE_KEY, payload);
    setNote("Photo grabbed for the design studio. It will be offered as the selected photo there.");
  };

  /* ----- slider ----- */
  const updateFromClientX = (clientX: number) => {
    const element = sliderRef.current;
    if (!element) return;
    const rect = element.getBoundingClientRect();
    const value = (clientX - rect.left) / rect.width;
    setCompare(Math.min(1, Math.max(0, value)));
  };

  const filteredPreview = previewOnly.on
    ? `brightness(${previewOnly.brightness}%) contrast(${previewOnly.contrast}%) sepia(${Math.max(0, previewOnly.warmth)}%) saturate(${previewOnly.warmth > 0 ? 100 + previewOnly.warmth : 100 - Math.abs(previewOnly.warmth)}%)`
    : undefined;

  const originalUrl = selected ? selected.originalUrl ?? selected.url : null;
  const editedUrl = editedFor(property, selected);
  const showingEdit = Boolean(editedUrl) && compare > 0.02;
  const stagingJob = job && job.presetId === "staging" && job.status === "done";
  const selectedPreset = PRESETS.find((item) => item.id === presetId) ?? null;

  if (!property) {
    return (
      <div className="wsp-root">
        <style>{CSS}</style>
        <h1 className="wsp-title">Photo room</h1>
        <p className="wsp-sub">
          {providerError
            ? `The workspace could not load: ${providerError}`
            : "No listing is selected yet. Add a listing or switch to demo mode to see the sample property."}
        </p>
      </div>
    );
  }

  return (
    <div className="wsp-root">
      <style>{CSS}</style>

      <header className="wsp-head">
        <div>
          <h1 className="wsp-title">Photo room</h1>
          <p className="wsp-sub">
            {property.address || property.id}
            {property.isDemo ? " · demo (fictional)" : property.listingId ? ` · MLS ${property.listingId}` : " · workspace record"}
          </p>
        </div>
        <div className="wsp-row">
          <label className="wsp-inline">
            <span className="wsp-label">Listing</span>
            <select
              className="wsp-field"
              value={property.id}
              onChange={(event) => chooseProperty(event.target.value)}
            >
              {state.properties.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.address || item.id}
                  {item.isDemo ? " (demo)" : ""}
                </option>
              ))}
            </select>
          </label>
          <Link className="wsp-btn" href={property.listingId && !property.isDemo ? `/l/${property.listingId}` : "/workspace/design"}>
            {property.listingId && !property.isDemo ? "Open listing page" : "Design studio"}
          </Link>
        </div>
      </header>

      {providerError && <p className="wsp-warn">{providerError}</p>}
      {error && (
        <p className="wsp-error" role="alert">
          {error}
        </p>
      )}
      {note && (
        <p className="wsp-flash" role="status">
          {note}
        </p>
      )}

      {photos.length === 0 ? (
        <section className="wsp-panel">
          <h2 className="wsp-section-title">No photos on this listing</h2>
          <p className="wsp-note">
            This workspace record has no photos attached, so there is nothing to compare or edit. Look up the listing in
            Properties to download its photos, or switch to demo mode for a sample set.
          </p>
        </section>
      ) : (
        <div className="wsp-grid">
          <section className="wsp-stage" aria-label="Before and after">
            <div className="wsp-strip" aria-label="Listing photos">
              {photos.map((photo, index) => {
                const favourite = favorites.includes(photo.id);
                const isSelected = photo.id === selected?.id;
                const isEditingThis = job && job.photoKey === photo.id && (job.status === "queued" || job.status === "running");
                return (
                  <button
                    key={photo.id}
                    type="button"
                    className="wsp-thumb"
                    aria-current={isSelected}
                    onClick={() => setSelectedPhotoId(photo.id)}
                    title={`Photo ${index + 1}${photo.editedUrl ? " · edited" : ""}`}
                  >
                    <img src={photo.url} alt="" loading="lazy" />
                    {photo.editedUrl && <span className="wsp-badge">edited</span>}
                    {favourite && (
                      <span className="wsp-star" aria-label="Favourite">
                        ★
                      </span>
                    )}
                    {isEditingThis && <span className="wsp-busy" aria-label="Edit running" />}
                  </button>
                );
              })}
            </div>

            <div
              ref={sliderRef}
              className="wsp-compare"
              onPointerDown={(event) => {
                draggingRef.current = true;
                event.currentTarget.setPointerCapture(event.pointerId);
                updateFromClientX(event.clientX);
              }}
              onPointerMove={(event) => {
                if (!draggingRef.current) return;
                updateFromClientX(event.clientX);
              }}
              onPointerUp={(event) => {
                draggingRef.current = false;
                if (event.currentTarget.hasPointerCapture(event.pointerId)) {
                  event.currentTarget.releasePointerCapture(event.pointerId);
                }
              }}
            >
              {originalUrl && (
                <img
                  className="wsp-layer-img"
                  src={originalUrl}
                  alt={`${property.address} — original photo`}
                  style={editedUrl ? undefined : { filter: filteredPreview }}
                />
              )}
              {editedUrl && (
                <div className="wsp-clip" style={{ width: `${compare * 100}%` }}>
                  <img
                    className="wsp-layer-img wsp-edit-img"
                    src={editedUrl}
                    alt={`${property.address} — edited photo`}
                    style={filteredPreview ? { filter: filteredPreview } : undefined}
                  />
                </div>
              )}
              {running && (
                <div className="wsp-overlay">
                  <span className="wsp-spinner" aria-hidden />
                  <span>
                    {selectedPreset?.label ?? "Edit"} in progress — {job?.seconds ?? 0}s
                  </span>
                  <span className="wsp-small">gpt-image-2 typically takes 1–5 minutes. You can switch photos.</span>
                </div>
              )}
              <span className="wsp-tag wsp-tag-left">{editedUrl ? "original" : "photo"}</span>
              {editedUrl && <span className="wsp-tag wsp-tag-right">edited</span>}
              {editedUrl && <span className="wsp-handle" style={{ left: `${compare * 100}%` }} aria-hidden />}
            </div>

            {editedUrl ? (
              <label className="wsp-slider">
                <span className="wsp-label">
                  Compare: {Math.round((1 - compare) * 100)}% original · {Math.round(compare * 100)}% edited
                </span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={Math.round(compare * 100)}
                  onChange={(event) => setCompare(Number(event.target.value) / 100)}
                />
              </label>
            ) : (
              <p className="wsp-note">
                No edit exists for this photo yet, so the slider has nothing to compare. Run a preset below and the
                slider appears when the edit lands.
              </p>
            )}

            <div className="wsp-meta">
              <span className="wsp-mono">{selected?.id}</span>
              {selected && <span className="wsp-small">{`${property.address.split(",")[0] || "photo"} · photo ${photos.findIndex((p) => p.id === selected.id) + 1} of ${photos.length}`}</span>}
              <button type="button" className="wsp-btn wsp-btn-sm" onClick={() => selected && toggleFavorite(selected.id)}>
                {selected && favorites.includes(selected.id) ? "★ Favourite" : "☆ Add favourite"}
              </button>
              <button type="button" className="wsp-btn wsp-btn-sm" onClick={sendToDesign}>
                Send to design studio
              </button>
              {selected && <a className="wsp-btn wsp-btn-sm" href={showingEdit || !editedUrl ? selected.url : editedUrl} download>Download photo</a>}
            </div>

            {stagingJob && (
              <p className="wsp-warn">
                This photo was virtually staged by gpt-image-2. The furniture is not in the home. Use the disclosure
                below wherever it is published, including designs and campaigns.
              </p>
            )}

            {favorites.length > 0 && (
              <p className="wsp-note">
                {favorites.length} favourite{favorites.length === 1 ? "" : "s"} kept in this browser only. Favourites are
                not saved to the workspace record.
              </p>
            )}
          </section>

          <aside className="wsp-side">
            <section className="wsp-panel">
              <h2 className="wsp-section-title">Request a real edit</h2>
              <p className="wsp-note">
                {mode === "demo"
                  ? "Demo mode never calls the image gateway. Presets are disabled here because the sample photos are not in the API store — the transformation cannot actually run, and faking it would misrepresent a real listing."
                  : "One confirmed preset starts one billed gpt-image-2 request through the existing photo-edit route. It can take 1–5 minutes and it changes the stored photo."}
              </p>

              <div className="wsp-presets">
                {PRESETS.map((preset) => {
                  const disabled = mode === "demo" || running;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      className="wsp-preset"
                      aria-pressed={presetId === preset.id}
                      disabled={disabled}
                      onClick={() => {
                        setPresetId(presetId === preset.id ? null : preset.id);
                        setConfirmed(false);
                        setError(null);
                      }}
                    >
                      <span className="wsp-preset-head">
                        <strong>{preset.label}</strong>
                        {preset.kind === "staging" && <span className="wsp-chip wsp-chip-warn">changes the room</span>}
                        {preset.kind === "tone" && <span className="wsp-chip">tone</span>}
                        {preset.kind === "content" && <span className="wsp-chip">content</span>}
                      </span>
                      <span className="wsp-small">{preset.detail}</span>
                    </button>
                  );
                })}
              </div>

              {selectedPreset && (
                <div className="wsp-confirm">
                  <p className="wsp-small">
                    <strong>{selectedPreset.label}</strong> will send the photo to gpt-image-2. It is a paid request and
                    the reply replaces the edited copy only; the original is kept.
                  </p>
                  <div className="wsp-row">
                    <span className="wsp-label">Quality</span>
                    {QUALITY.map((level) => (
                      <button
                        key={level}
                        type="button"
                        className="wsp-btn wsp-btn-sm"
                        aria-pressed={quality === level}
                        onClick={() => setQuality(level)}
                      >
                        {level}
                      </button>
                    ))}
                  </div>
                  <label className="wsp-check">
                    <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
                    <span>
                      I understand this is a real AI edit{selectedPreset.kind === "staging" ? " and that staged furniture is not in the home" : ""}.
                    </span>
                  </label>
                  <button
                    type="button"
                    className="wsp-btn wsp-btn-primary"
                    disabled={running || !confirmed || mode === "demo"}
                    onClick={() => void runPreset()}
                  >
                    {running ? `Running… ${job?.seconds ?? 0}s` : `Run ${selectedPreset.label}`}
                  </button>
                </div>
              )}

              {!selectedPreset && <p className="wsp-note">Pick one preset to see what it does before anything is sent.</p>}
              {job?.error && <p className="wsp-error">{job.error}</p>}
            </section>

            <section className="wsp-panel">
              <h2 className="wsp-section-title">Preview adjustments (local only)</h2>
              <p className="wsp-note">
                Brightness, contrast and warmth change this preview in your browser. Nothing is uploaded, nothing is
                saved, and this is not an AI edit. Use it to judge an edit, not to produce one.
              </p>
              <label className="wsp-check">
                <input
                  type="checkbox"
                  checked={previewOnly.on}
                  onChange={(event) => setPreviewOnly((current) => ({ ...current, on: event.target.checked }))}
                />
                <span>Apply the preview to the photo above</span>
              </label>
              {(["brightness", "contrast", "warmth"] as const).map((key) => {
                const min = key === "warmth" ? -40 : 60;
                const max = key === "warmth" ? 40 : 140;
                return (
                  <label key={key} className="wsp-slider">
                    <span className="wsp-label">
                      {key === "warmth" ? "Warmth" : key[0].toUpperCase() + key.slice(1)}: {previewOnly[key]}%
                    </span>
                    <input
                      type="range"
                      min={min}
                      max={max}
                      value={previewOnly[key]}
                      onChange={(event) => setPreviewOnly((current) => ({ ...current, [key]: Number(event.target.value) }))}
                    />
                  </label>
                );
              })}
              <button
                type="button"
                className="wsp-btn wsp-btn-sm"
                onClick={() => setPreviewOnly({ brightness: 100, contrast: 100, warmth: 0, on: false })}
              >
                Reset preview
              </button>
            </section>

            <section className="wsp-panel">
              <h2 className="wsp-section-title">Disclosure</h2>
              <p className="wsp-note">
                Every altered photo needs a disclosure wherever it is published. This saves onto the workspace photo
                record so the design studio and campaigns can find it.
              </p>
              <div className="wsp-row">
                {Object.entries(DISCLOSURES).map(([kind, text]) => (
                  <button
                    key={kind}
                    type="button"
                    className="wsp-btn wsp-btn-sm"
                    onClick={() => {
                      setDisclosureDraft(text);
                      void saveDisclosure(text);
                    }}
                    disabled={savingDisclosure}
                  >
                    Use {kind}
                  </button>
                ))}
              </div>
              <label className="wsp-slider wsp-top">
                <span className="wsp-label">Disclosure text on this photo</span>
                <textarea
                  className="wsp-field"
                  rows={3}
                  value={disclosureDraft}
                  onChange={(event) => setDisclosureDraft(event.target.value)}
                  placeholder="e.g. Virtually staged; furniture is not in the home."
                />
              </label>
              <div className="wsp-row">
                <button
                  type="button"
                  className="wsp-btn wsp-btn-sm"
                  onClick={() => void saveDisclosure(disclosureDraft.trim())}
                  disabled={savingDisclosure}
                >
                  {savingDisclosure ? "Saving…" : "Save disclosure"}
                </button>
                <button
                  type="button"
                  className="wsp-btn wsp-btn-sm"
                  onClick={() => {
                    void navigator.clipboard?.writeText(disclosureDraft).then(
                      () => setNote("Disclosure copied to the clipboard."),
                      () => setError("The clipboard is blocked in this browser. Select the text and copy it manually."),
                    );
                  }}
                >
                  Copy
                </button>
              </div>
              {selected?.disclosure && <p className="wsp-small">On record: {selected.disclosure}</p>}
            </section>

            <section className="wsp-panel">
              <h2 className="wsp-section-title">Versions</h2>
              {versions.length === 0 ? (
                <p className="wsp-note">No versions recorded for this photo yet.</p>
              ) : (
                <ul className="wsp-versions">
                  {versions.map((version) => (
                    <li key={version.id}>
                      <span className="wsp-mono">{version.id}</span>
                      <span className="wsp-small">{clock(version.createdAt)}</span>
                      <span className="wsp-small">{version.source === "record" ? "photo record" : "edit job"}</span>
                      {version.prompt && <span className="wsp-small wsp-quote">{version.prompt}</span>}
                    </li>
                  ))}
                </ul>
              )}
              {detail && (
                <button type="button" className="wsp-btn wsp-btn-sm wsp-top" onClick={() => setShowVersionPicker((value) => !value)}>
                  {showVersionPicker ? "Hide" : "Show"} all edit jobs for this listing
                </button>
              )}
              {showVersionPicker && detail && (
                <ul className="wsp-versions">
                  {detail.jobs.map((entry) => (
                    <li key={entry.id}>
                      <span className="wsp-mono">{entry.photo_id ?? "—"}</span>
                      <span className="wsp-small">{entry.status}</span>
                      {entry.error && <span className="wsp-small wsp-error">{entry.error}</span>}
                    </li>
                  ))}
                  {detail.jobs.length === 0 && <li className="wsp-small">No edit jobs for this listing.</li>}
                </ul>
              )}
            </section>

            <section className="wsp-panel">
              <h2 className="wsp-section-title">Full listing photo editor</h2>
              {property.isDemo || mode === "demo" ? (
                <p className="wsp-note">
                  Demo property photos are fictional and are not in the API photo store, so the listing photo editor has
                  nothing to open. Use a live listing to reach it.
                </p>
              ) : !property.listingId ? (
                <p className="wsp-note">This workspace record has no MLS listing id, so there is no listing photo editor to open.</p>
              ) : detailState === "ready" && detail ? (
                <>
                  <p className="wsp-note">
                    The existing PhotoStudio below edits this listing&apos;s stored photos with the same gateway route. It
                    is the full original editor, unchanged.
                  </p>
                  <button type="button" className="wsp-btn" onClick={() => setShowLegacyStudio((value) => !value)}>
                    {showLegacyStudio ? "Hide listing photo editor" : "Open listing photo editor"}
                  </button>
                  {showLegacyStudio && (
                    <div className="wsp-legacy">
                      <PhotoStudio listing={detail} />
                    </div>
                  )}
                </>
              ) : detailState === "loading" ? (
                <p className="wsp-note">Loading the listing photo editor…</p>
              ) : (
                <>
                  <p className="wsp-note">
                    {detailState === "missing"
                      ? "The API no longer has this listing, so its photo editor cannot open."
                      : `The listing photo editor could not load: ${detailError ?? "unknown error"}`}
                  </p>
                  <button type="button" className="wsp-btn wsp-btn-sm" onClick={() => void refreshDetail()}>
                    Try again
                  </button>
                </>
              )}
              {selected && livePhoto && (
                <p className="wsp-small wsp-top">
                  API copy of this photo: <span className="wsp-mono">{livePhoto.id}</span> · {livePhoto.width ?? "?"} × {livePhoto.height ?? "?"} px
                  {livePhoto.editedUrl ? " · has an edit" : " · no edit"}
                </p>
              )}
              {property.listingId && !property.isDemo && (
                <Link className="wsp-btn wsp-btn-sm wsp-top" href={`/l/${property.listingId}`}>
                  Open the listing page
                </Link>
              )}
            </section>

            <section className="wsp-panel">
              <h2 className="wsp-section-title">What this room does not do</h2>
              <ul className="wsp-limits">
                <li>It cannot stage a demo photo: the gateway is disabled in demo mode by design.</li>
                <li>Favourites live in this browser, not on the workspace record.</li>
                <li>It does not publish anything. Editing a photo never posts it.</li>
                <li>It cannot retry a failed gateway request without a new confirmation.</li>
              </ul>
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}

const CSS = `
.wsp-root{--wsp-bg:var(--ws-bg,#f5f4f0);--wsp-surface:var(--ws-surface,#fff);--wsp-ink:var(--ws-ink,#222521);--wsp-muted:var(--ws-muted,#6c726b);--wsp-line:var(--ws-line,#e2e3dc);--wsp-accent:var(--ws-accent,#316650);--wsp-soft:var(--ws-soft,#e9efe9);background:var(--wsp-bg);color:var(--wsp-ink);padding:20px 16px 48px;font-family:var(--font-geist-sans),ui-sans-serif,system-ui,sans-serif}
.wsp-root *{box-sizing:border-box}
.wsp-head{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;justify-content:space-between;max-width:1440px;margin:0 auto 14px}
.wsp-title{font-size:22px;font-weight:600;margin:0;letter-spacing:-.01em}
.wsp-sub{margin:4px 0 0;font-size:13px;color:var(--wsp-muted)}
.wsp-grid{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:16px;max-width:1440px;margin:0 auto;align-items:start}
@media (max-width:1000px){.wsp-grid{grid-template-columns:minmax(0,1fr)}}
.wsp-stage,.wsp-panel{background:var(--wsp-surface);border:1px solid var(--wsp-line);border-radius:14px}
.wsp-stage{padding:12px;min-width:0}
.wsp-side{display:grid;gap:12px;min-width:0}
.wsp-panel{padding:12px;display:grid;gap:7px}
.wsp-strip{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;margin-bottom:8px}
.wsp-thumb{position:relative;flex:0 0 auto;width:84px;height:62px;border:2px solid transparent;border-radius:8px;overflow:hidden;padding:0;cursor:pointer;background:#eeece4}
.wsp-thumb img{width:100%;height:100%;object-fit:cover;display:block}
.wsp-thumb[aria-pressed="true"]{border-color:var(--wsp-accent);box-shadow:0 0 0 2px rgba(49,102,80,.18)}
.wsp-badge{position:absolute;left:3px;bottom:3px;background:rgba(43,87,68,.92);color:#fff;font-size:9px;padding:1px 4px;border-radius:3px}
.wsp-star{position:absolute;right:3px;top:2px;color:#c49a37;font-size:12px;text-shadow:0 1px 2px rgba(0,0,0,.4)}
.wsp-busy{position:absolute;inset:0;background:rgba(0,0,0,.45)}
.wsp-compare{position:relative;background:#eeece4;border-radius:10px;overflow:hidden;touch-action:none;cursor:ew-resize;line-height:0;min-height:180px}
.wsp-layer-img{display:block;width:100%;height:auto;max-height:58vh;object-fit:contain;margin:0 auto;background:#eeece4}
.wsp-clip{position:absolute;top:0;left:0;bottom:0;overflow:hidden}
.wsp-clip .wsp-edit-img{width:auto;height:100%;max-width:none;position:absolute;left:0;top:0}
.wsp-clip{contain:layout paint}
.wsp-clip{--wsp-w:100%}
.wsp-clip .wsp-layer-img{height:100%;width:auto;max-width:none}
.wsp-tag{position:absolute;top:8px;background:rgba(20,22,18,.72);color:#fff;font-size:10px;padding:2px 6px;border-radius:4px;line-height:1.4}
.wsp-tag-left{left:8px}
.wsp-tag-right{right:8px}
.wsp-handle{position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 6px rgba(0,0,0,.5);transform:translateX(-1px)}
.wsp-overlay{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;background:rgba(15,17,14,.75);color:#fff;font-size:13px;line-height:1.4;padding:12px;text-align:center}
.wsp-spinner{width:22px;height:22px;border:2px solid rgba(255,255,255,.25);border-top-color:#fff;border-radius:50%;animation:wsp-spin 1s linear infinite}
@keyframes wsp-spin{to{transform:rotate(360deg)}}
.wsp-meta{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px}
.wsp-btn{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--wsp-line);border-radius:9px;padding:6px 11px;font-size:12.5px;background:var(--wsp-surface);color:var(--wsp-ink);cursor:pointer;text-decoration:none;line-height:1.25;font-family:inherit}
.wsp-btn:hover:not(:disabled){border-color:#c9cabf;background:#faf9f5}
.wsp-btn:disabled{opacity:.45;cursor:not-allowed}
.wsp-btn-sm{padding:4px 8px;font-size:11.5px}
.wsp-btn-primary{background:var(--wsp-accent);border-color:var(--wsp-accent);color:#fff}
.wsp-btn-primary:hover:not(:disabled){background:#275442;color:#fff}
.wsp-btn[aria-pressed="true"]{border-color:var(--wsp-accent);background:var(--wsp-soft);color:var(--wsp-accent)}
.wsp-section-title{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--wsp-muted);margin:0;font-weight:600}
.wsp-note{font-size:11.5px;line-height:1.5;color:var(--wsp-muted);margin:0}
.wsp-small{font-size:11px;color:var(--wsp-muted);line-height:1.4}
.wsp-mono{font-family:var(--font-geist-mono),monospace;font-size:11px;background:#f2f1ea;border-radius:3px;padding:1px 4px}
.wsp-quote{font-style:italic;display:block;overflow:hidden;text-overflow:ellipsis;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.wsp-label{font-size:11px;color:var(--wsp-muted);display:block}
.wsp-field{border:1px solid var(--wsp-line);border-radius:8px;padding:6px 8px;font-size:12.5px;font-family:inherit;color:var(--wsp-ink);background:#fff;width:100%}
.wsp-inline{display:flex;flex-direction:column;gap:2px;min-width:200px}
.wsp-row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.wsp-presets{display:grid;gap:6px}
.wsp-preset{display:grid;gap:3px;text-align:left;border:1px solid var(--wsp-line);background:var(--wsp-surface);border-radius:10px;padding:8px;cursor:pointer;color:var(--wsp-ink);font-family:inherit;font-size:12.5px}
.wsp-preset:hover:not(:disabled){border-color:#c9cabf}
.wsp-preset[aria-pressed="true"]{border-color:var(--wsp-accent);background:var(--wsp-soft);box-shadow:inset 0 0 0 1px var(--wsp-accent)}
.wsp-preset:disabled{opacity:.55;cursor:not-allowed}
.wsp-preset-head{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.wsp-chip{font-size:9.5px;text-transform:uppercase;letter-spacing:.06em;border:1px solid var(--wsp-line);border-radius:999px;padding:1px 6px;color:var(--wsp-muted);background:#fff}
.wsp-chip-warn{border-color:#ecd9a8;background:#fdf6e7;color:#6b5320}
.wsp-confirm{border:1px dashed #c9cabf;border-radius:10px;padding:8px;display:grid;gap:7px;margin-top:4px}
.wsp-check{display:flex;gap:6px;align-items:flex-start;font-size:11.5px;color:var(--wsp-ink);line-height:1.4}
.wsp-check input{margin-top:2px}
.wsp-slider{display:block;margin-top:2px}
.wsp-slider input[type="range"]{width:100%;accent-color:var(--wsp-accent)}
.wsp-error{color:#9b2c2c;font-size:12px;margin:0}
.wsp-warn{background:#fdf6e7;border:1px solid #ecd9a8;color:#6b5320;border-radius:8px;padding:8px;font-size:11.5px;line-height:1.5;margin:8px 0 0}
.wsp-flash{background:var(--wsp-soft);border:1px solid #cfe0d3;color:#2b5744;border-radius:8px;padding:7px 10px;font-size:11.5px;margin:0 auto 10px;max-width:1440px}
.wsp-versions{list-style:none;margin:0;padding:0;display:grid;gap:6px}
.wsp-versions li{display:grid;gap:1px;border-top:1px solid var(--wsp-line);padding-top:5px;font-size:11.5px}
.wsp-limits{margin:0;padding-left:16px;display:grid;gap:4px;font-size:11.5px;color:var(--wsp-muted);line-height:1.45}
.wsp-legacy{margin-top:8px;border-top:1px solid var(--wsp-line);padding-top:8px}
.wsp-top{margin-top:6px}
.wsp-root button:focus-visible,.wsp-root a:focus-visible,.wsp-root select:focus-visible,.wsp-root input:focus-visible,.wsp-root textarea:focus-visible{outline:2px solid var(--wsp-accent);outline-offset:2px}
@media (max-width:560px){.wsp-root{padding:14px 12px 40px}}
`;

export default PhotoWorkspace;
