"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Job } from "@/lib/types";
import { workspaceRequest } from "@/lib/workspace-api";
import type {
  BrandKit,
  Campaign,
  CreativeAsset,
  WorkspaceProperty,
} from "@/lib/workspace-types";
import { useWorkspace } from "./WorkspaceProvider";

// These mirror api/workspace_video.py / api/video.py. The server is the source
// of truth and `/video/options` refreshes them, but the preview needs a value
// before that request lands.
const FADE_S = 0.4;
const BRAND_CARD_S = 2.6;
const MAX_SCENES = 8;

const FORMATS = [
  { id: "vertical", label: "9:16 Reel", ratio: "9 / 16" },
  { id: "landscape", label: "16:9 Wide", ratio: "16 / 9" },
  { id: "square", label: "1:1 Feed", ratio: "1 / 1" },
] as const;

const DURATIONS = [15, 30, 60] as const;

const MOTIONS = [
  { id: "in", label: "Zoom in" },
  { id: "out", label: "Zoom out" },
  { id: "still", label: "Still" },
] as const;

const MUSIC = [
  { id: "warm", label: "Warm acoustic" },
  { id: "upbeat", label: "Upbeat" },
  { id: "cinematic", label: "Cinematic" },
] as const;

type Scene = {
  id: string;
  photoUrl: string;
  photoId?: string;
  seconds: number;
  headline: string;
  sub: string;
  motion: "in" | "out" | "still";
};

type Card = { enabled: boolean; headline: string; sub: string; tagline: string };

type Storyboard = {
  name: string;
  format: "vertical" | "landscape" | "square";
  music: "warm" | "upbeat" | "cinematic";
  targetSeconds: number;
  footer: string;
  scenes: Scene[];
  opening: Card;
  closing: Card;
  audio?: string | null;
};

type RenderRow = {
  id: string;
  assetId: string;
  name: string;
  format: string;
  music: string;
  seconds: number;
  sceneCount: number;
  url: string;
  thumbnailUrl: string;
  propertyId: string | null;
  campaignId: string | null;
  isDemo: boolean;
  createdAt: string;
  storyboard?: Storyboard;
};

type Options = {
  formats: Array<{ id: string; label: string; ratio: string }>;
  durations: number[];
  motions: Array<{ id: string; label: string }>;
  music: Array<{ id: string; label: string }>;
  limits: {
    minSceneSeconds: number;
    maxSceneSeconds: number;
    maxUploadBytes: number;
    audioSuffixes: string[];
  };
};

// Must agree with video.scene_seconds: summed durations minus one fade per join.
function totalSeconds(scenes: Scene[], opening: boolean, closing: boolean): number {
  const cards = (opening ? 1 : 0) + (closing ? 1 : 0);
  const count = scenes.length + cards;
  if (count === 0) return 0;
  const times = scenes.reduce((sum, scene) => sum + scene.seconds, 0)
    + cards * BRAND_CARD_S;
  return Math.max(0, times - (count - 1) * FADE_S);
}

function stamp(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function newSceneId(): string {
  return `scene_${Math.random().toString(36).slice(2, 9)}`;
}

function phases(seconds: number): string {
  return `~${Math.round(seconds)}s`;
}

export function VideoWorkspace() {
  const { state, loading, mode, save, activePropertyId } =
    useWorkspace();

  const property: WorkspaceProperty | undefined =
    state.properties.find((item) => item.id === activePropertyId) ??
    state.properties[0];

  const brandKit: BrandKit | undefined =
    state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ??
    state.brandKits[0];

  const campaigns = state.campaigns.filter(
    (campaign) => !property || !campaign.propertyId || campaign.propertyId === property.id,
  );

  const [storyboard, setStoryboard] = useState<Storyboard | null>(null);
  const [selectedScene, setSelectedScene] = useState<string | null>(null);
  const [campaignId, setCampaignId] = useState<string>("");

  const [options, setOptions] = useState<Options | null>(null);
  const [renders, setRenders] = useState<RenderRow[]>([]);
  const [activeRender, setActiveRender] = useState<RenderRow | null>(null);

  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Live preview: which scene is on screen and whether it is playing.
  const [previewIndex, setPreviewIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [previewElapsed, setPreviewElapsed] = useState(0);

  const [audioName, setAudioName] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  const startedAt = useRef<number | null>(null);
  // "Rebuild" means start over from the server draft, ignoring the saved one
  // for this one pass. A counter re-runs the draft effect without touching the
  // provider's active property (which would be a user-visible state change).
  const ignoreSavedDraft = useRef(false);
  const [draftNonce, setDraftNonce] = useState(0);

  // ---------------------------------------------------------------- loading
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const next = await workspaceRequest<Options>("/video/options", mode);
        if (!cancelled) setOptions(next);
      } catch {
        // Defaults above keep the editor usable; the render will still validate.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  const loadRenders = useCallback(async () => {
    try {
      const next = await workspaceRequest<{ renders: RenderRow[] }>("/video/renders", mode);
      setRenders(next.renders);
      return next.renders;
    } catch {
      return [];
    }
  }, [mode]);

  useEffect(() => {
    const timer = setTimeout(() => void loadRenders(), 0);
    return () => clearTimeout(timer);
  }, [loadRenders]);

  // Build a fresh draft for the active property: a saved draft if one exists,
  // else the deterministic server draft. A draft is a CreativeAsset with
  // status "draft" whose metadata.storyboard is this document.
  useEffect(() => {
    if (!property || !brandKit) return;
    let cancelled = false;
    (async () => {
      const savedDraft = ignoreSavedDraft.current ? undefined : state.assets
        .filter(
          (asset) =>
            asset.kind === "video" &&
            asset.status === "draft" &&
            asset.propertyId === property.id &&
            asset.metadata?.storyboard,
        )
        .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))[0];

      if (savedDraft) {
        const doc = savedDraft.metadata.storyboard as Storyboard;
        if (!cancelled) {
          setStoryboard(doc);
          setSelectedScene(doc.scenes[0]?.id ?? null);
        }
        return;
      }

      try {
        const { storyboard: doc } = await workspaceRequest<{ storyboard: Storyboard }>(
          "/video/draft",
          mode,
          {
            method: "POST",
            body: JSON.stringify({
              property: {
                id: property.id,
                address: property.address,
                city: property.city,
                state: property.state,
                price: property.price,
                beds: property.beds,
                baths: property.baths,
                sqft: property.sqft,
                status: property.status,
                features: property.features,
                photos: property.photos.map((photo) => ({
                  id: photo.id,
                  url: photo.editedUrl ?? photo.url,
                })),
              },
              brand: {
                id: brandKit.id,
                name: brandKit.name,
                agentName: brandKit.agentName,
                brokerage: brandKit.brokerage,
                email: brandKit.email,
                phone: brandKit.phone,
                tagline: brandKit.tagline,
                primary: brandKit.primary,
                secondary: brandKit.secondary,
                accent: brandKit.accent,
              },
              format: "vertical",
              duration: 30,
              music: "warm",
            }),
          },
        );
        if (!cancelled) {
          setStoryboard(doc);
          setSelectedScene(doc.scenes[0]?.id ?? null);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not build a storyboard.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
    // `state.assets` is deliberately not a dependency: re-reading a draft on
    // every save would overwrite edits in progress. A property switch, a brand
    // switch, a mode change or an explicit rebuild is what reloads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [property?.id, brandKit?.id, mode, draftNonce]);

  // ------------------------------------------------------- render job polling
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const timer = setInterval(async () => {
      try {
        const job: Job = await api.job(jobId);
        if (stopped) return;
        if (job.status === "failed") {
          setError(job.error ?? "The render failed.");
          setJobId(null);
          startedAt.current = null;
          return;
        }
        if (job.status === "done") {
          const asset = (job.result as { asset?: CreativeAsset } | null)?.asset;
          setJobId(null);
          startedAt.current = null;
          if (asset) {
            await save("assets", asset);
            const list = await loadRenders();
            const fresh = list.find((row) => row.assetId === asset.id) ?? null;
            setActiveRender(fresh);
            setNotice(`Rendered ${asset.name} — saved to the asset library.`);
          } else {
            setError("The render finished without a video.");
          }
          return;
        }
        setJobStage(job.result?.stage ?? null);
        setJobProgress(
          typeof job.result?.progress === "number" ? job.result.progress : 0,
        );
      } catch {
        // transient: keep polling
      }
    }, 2000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [jobId, save, loadRenders]);

  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(() => {
      if (startedAt.current) {
        setElapsed(Math.round((Date.now() - startedAt.current) / 1000));
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [jobId]);

  // --------------------------------------------------------- preview cycling
  const sceneTimes = useMemo(() => {
    if (!storyboard) return [];
    const rows: Array<{ index: number; from: number; to: number }> = [];
    let at = 0;
    if (storyboard.opening.enabled) at += BRAND_CARD_S - FADE_S;
    storyboard.scenes.forEach((scene, index) => {
      const from = at;
      at += scene.seconds - FADE_S;
      rows.push({ index, from, to: at });
    });
    return rows;
  }, [storyboard]);

  const previewTotal = storyboard
    ? totalSeconds(storyboard.scenes, storyboard.opening.enabled, storyboard.closing.enabled)
    : 0;

  useEffect(() => {
    if (!storyboard || !playing || activeRender) return;
    const timer = setInterval(() => {
      setPreviewElapsed((value) => {
        const next = value + 0.2;
        return next >= previewTotal ? 0 : next;
      });
    }, 200);
    return () => clearInterval(timer);
  }, [storyboard, playing, previewTotal, activeRender]);

  useEffect(() => {
    if (!storyboard) return;
    const offset = storyboard.opening.enabled ? BRAND_CARD_S - FADE_S : 0;
    const local = previewElapsed >= offset ? previewElapsed - offset : -1;
    const found = sceneTimes.find((row) => local >= row.from && local < row.to);
    if (!found) return;
    const timer = setTimeout(() => setPreviewIndex(found.index), 0);
    return () => clearTimeout(timer);
  }, [previewElapsed, sceneTimes, storyboard]);

  // ------------------------------------------------------------- mutations
  function update(patch: Partial<Storyboard>) {
    setStoryboard((current) => (current ? { ...current, ...patch } : current));
    setNotice(null);
  }

  function updateScene(id: string, patch: Partial<Scene>) {
    setStoryboard((current) =>
      current
        ? {
            ...current,
            scenes: current.scenes.map((scene) =>
              scene.id === id ? { ...scene, ...patch } : scene,
            ),
          }
        : current,
    );
    setNotice(null);
  }

  function moveScene(id: string, delta: number) {
    setStoryboard((current) => {
      if (!current) return current;
      const index = current.scenes.findIndex((scene) => scene.id === id);
      const target = index + delta;
      if (index < 0 || target < 0 || target >= current.scenes.length) return current;
      const scenes = [...current.scenes];
      const [moved] = scenes.splice(index, 1);
      scenes.splice(target, 0, moved);
      return { ...current, scenes };
    });
  }

  function removeScene(id: string) {
    setStoryboard((current) => {
      if (!current) return current;
      const scenes = current.scenes.filter((scene) => scene.id !== id);
      if (scenes.length === 0) return current;
      return { ...current, scenes };
    });
    setSelectedScene((current) => (current === id ? null : current));
  }

  function addScene(photoUrl: string, photoId?: string) {
    setStoryboard((current) => {
      if (!current || current.scenes.length >= MAX_SCENES) return current;
      const scene: Scene = {
        id: newSceneId(),
        photoUrl,
        photoId,
        seconds: current.scenes[0]?.seconds ?? 4.5,
        headline: "",
        sub: "",
        motion: "in",
      };
      return { ...current, scenes: [...current.scenes, scene] };
    });
    setNotice(null);
  }

  // Re-time scenes so the cut lands on the chosen length. Keeps the current
  // scene order and count; only the per-scene seconds change.
  function applyDuration(target: number) {
    setStoryboard((current) => {
      if (!current) return current;
      const cards = (current.opening.enabled ? 1 : 0) + (current.closing.enabled ? 1 : 0);
      const count = current.scenes.length + cards;
      if (count === 0) return { ...current, targetSeconds: target };
      const joins = count - 1;
      const each = (target + joins * FADE_S - cards * BRAND_CARD_S) / current.scenes.length;
      const seconds = Math.max(1, Math.min(12, Number(each.toFixed(2))));
      return {
        ...current,
        targetSeconds: target,
        scenes: current.scenes.map((scene) => ({ ...scene, seconds })),
      };
    });
    setNotice(null);
  }

  function resetToDraft() {
    ignoreSavedDraft.current = true;
    setStoryboard(null);
    setActiveRender(null);
    setSelectedScene(null);
    setNotice(null);
    setDraftNonce((value) => value + 1);
  }

  async function saveDraft() {
    if (!storyboard || !property) return;
    setSaving(true);
    setError(null);
    try {
      const existing = state.assets.find(
        (asset) =>
          asset.kind === "video" &&
          asset.status === "draft" &&
          asset.propertyId === property.id,
      );
      const now = new Date().toISOString();
      const asset: CreativeAsset = {
        id: existing?.id ?? `vid_draft_${Math.random().toString(36).slice(2, 10)}`,
        name: storyboard.name || "Video draft",
        kind: "video",
        agentId: null,
        propertyId: property.id,
        campaignId: campaignId || null,
        brandKitId: brandKit?.id ?? null,
        status: "draft",
        url: null,
        thumbnailUrl: null,
        content: "",
        metadata: { storyboard, format: storyboard.format, music: storyboard.music, disclosure: "Draft storyboard — not rendered yet." },
        favorite: false,
        sourceAssetId: null,
        version: (existing?.version ?? 0) + 1,
        createdAt: existing?.createdAt ?? now,
        updatedAt: now,
        isDemo: mode === "demo",
      };
      await save("assets", asset);
      setNotice("Draft saved. It will reopen the next time you load this property.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the draft.");
    } finally {
      setSaving(false);
    }
  }

  async function render() {
    if (!storyboard || !property || jobId) return;
    setError(null);
    setNotice(null);
    setJobStage(null);
    setJobProgress(0);
    setElapsed(0);
    startedAt.current = Date.now();
    try {
      const { jobId: id } = await workspaceRequest<{ jobId: string }>("/video/render", mode, {
        method: "POST",
        body: JSON.stringify({
          storyboard: {
            ...storyboard,
            brand: brandKit
              ? {
                  id: brandKit.id,
                  name: brandKit.name,
                  agentName: brandKit.agentName,
                  brokerage: brandKit.brokerage,
                  email: brandKit.email,
                  phone: brandKit.phone,
                  tagline: brandKit.tagline,
                  primary: brandKit.primary,
                  secondary: brandKit.secondary,
                  accent: brandKit.accent,
                }
              : undefined,
          },
          propertyId: property.id,
          brandKitId: brandKit?.id ?? null,
          campaignId: campaignId || null,
        }),
      });
      setJobId(id);
    } catch (err) {
      startedAt.current = null;
      setError(err instanceof Error ? err.message : "Could not start the render.");
    }
  }

  async function buildDemo() {
    if (jobId) return;
    setError(null);
    setNotice(null);
    startedAt.current = Date.now();
    try {
      const result = await workspaceRequest<{
        jobId: string | null;
        status: string;
        render?: RenderRow | null;
      }>("/video/demo", mode, { method: "POST" });
      if (result.jobId) {
        setJobId(result.jobId);
      } else if (result.render) {
        startedAt.current = null;
        setActiveRender(result.render);
        await loadRenders();
        setNotice("The demo reel is ready and plays in the preview.");
      }
    } catch (err) {
      startedAt.current = null;
      setError(err instanceof Error ? err.message : "Could not build the demo reel.");
    }
  }

  async function uploadAudio(file: File) {
    setUploading(true);
    setError(null);
    try {
      // The shared request() wrapper always sets a JSON content type, which
      // breaks multipart, so this one call is a plain fetch to the same origin.
      const form = new FormData();
      form.append("file", file);
      const response = await fetch(`/api/workspace/video/audio?mode=${mode}`, {
        method: "POST",
        body: form,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          (payload as { detail?: string } | null)?.detail ?? `upload failed (${response.status})`,
        );
      }
      const track = payload as { url: string; name: string; seconds: number };
      update({ audio: track.url });
      setAudioName(`${track.name} · ${stamp(track.seconds)}`);
      setNotice("Track uploaded. It will replace the synthesized bed for this render.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upload that track.");
    } finally {
      setUploading(false);
    }
  }

  // ------------------------------------------------------------------ view
  if (loading) {
    return <p className="text-sm text-[color:var(--ws-muted,#6c726b)]">Loading the studio…</p>;
  }
  if (!property) {
    return (
      <div className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-8 text-center text-sm text-[color:var(--ws-muted,#6c726b)]">
        Add a property first — a video needs photos to cut from.
      </div>
    );
  }
  if (!storyboard) {
    return (
      <div className="space-y-3">
        {error && <Notice tone="error" text={error} />}
        <p className="text-sm text-[color:var(--ws-muted,#6c726b)]">
          {property.photos.length === 0
            ? "This property has no photos yet, so there is nothing to cut."
            : "Building a first cut from this property's photos…"}
        </p>
      </div>
    );
  }

  const scene = storyboard.scenes.find((item) => item.id === selectedScene)
    ?? storyboard.scenes[0];
  const rendering = jobId !== null;
  const ratio = FORMATS.find((item) => item.id === storyboard.format)?.ratio ?? "9 / 16";
  const previewScene = storyboard.scenes[previewIndex] ?? storyboard.scenes[0];
  const showOpening = storyboard.opening.enabled && previewElapsed < BRAND_CARD_S - FADE_S;
  const usedPhotos = new Set(storyboard.scenes.map((item) => item.photoId));

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      {/* ------------------------------------------------------ preview */}
      <div className="space-y-4">
        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
                Preview
              </h2>
              <p className="text-xs text-[color:var(--ws-muted,#6c726b)]">
                {activeRender
                  ? "The rendered MP4, exactly as it will post."
                  : "A browser preview: real photos, real text, approximate motion. Render to see the cut."}
              </p>
            </div>
            {activeRender && (
              <button
                type="button"
                onClick={() => {
                  setActiveRender(null);
                  setPlaying(true);
                }}
                className="rounded-md border border-[color:var(--ws-line,#e2e3dc)] px-2.5 py-1 text-xs text-[color:var(--ws-ink,#222521)] hover:bg-[color:var(--ws-soft,#e9efe9)]"
              >
                Back to storyboard
              </button>
            )}
          </div>

          <div className="mx-auto w-full max-w-[360px]">
            {activeRender ? (
              <video
                key={activeRender.url}
                src={activeRender.url}
                poster={activeRender.thumbnailUrl}
                controls
                playsInline
                className="w-full rounded-lg bg-black"
                style={{ aspectRatio: ratio }}
              />
            ) : (
              <div
                className="relative w-full overflow-hidden rounded-lg bg-[color:var(--ws-soft,#e9efe9)]"
                style={{ aspectRatio: ratio }}
              >
                {showOpening ? (
                  <BrandCardPreview
                    card={storyboard.opening}
                    brand={brandKit}
                    ratio={ratio}
                  />
                ) : (
                  <>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={previewScene?.photoUrl}
                      alt=""
                      className="absolute inset-0 h-full w-full object-cover"
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent" />
                    <div className="absolute right-3 bottom-8 left-3">
                      <div className="text-lg leading-tight font-semibold text-white [overflow-wrap:anywhere]">
                        {previewScene?.headline}
                      </div>
                      {previewScene?.sub && (
                        <span className="mt-1 inline-block rounded-full bg-[#dcf763] px-2 py-0.5 text-[11px] font-semibold text-[#1d2600]">
                          {previewScene.sub}
                        </span>
                      )}
                      <div className="mt-1.5 text-[10px] text-white/60">
                        {storyboard.footer}
                      </div>
                    </div>
                  </>
                )}

                <button
                  type="button"
                  onClick={() => setPlaying((value) => !value)}
                  aria-label={playing ? "Pause preview" : "Play preview"}
                  className="absolute top-2 left-2 rounded-full bg-black/50 px-2 py-1 text-[11px] text-white"
                >
                  {playing ? "Pause" : "Play"}
                </button>
                <div className="absolute top-2 right-2 rounded bg-black/50 px-1.5 py-0.5 text-[10px] text-white/80">
                  {stamp(previewElapsed)} / {stamp(previewTotal)}
                </div>
              </div>
            )}
          </div>

          {!activeRender && (
            <div className="mt-3">
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[color:var(--ws-soft,#e9efe9)]">
                <div
                  className="h-full rounded-full bg-[color:var(--ws-accent,#316650)] transition-[width] duration-200"
                  style={{
                    width: `${previewTotal ? Math.min(100, (previewElapsed / previewTotal) * 100) : 0}%`,
                  }}
                />
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {storyboard.scenes.map((item, index) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setPlaying(false);
                      const row = sceneTimes[index];
                      if (row) setPreviewElapsed(row.from + (storyboard.opening.enabled ? BRAND_CARD_S - FADE_S : 0));
                      setSelectedScene(item.id);
                    }}
                    className={`rounded px-1.5 py-0.5 text-[10px] ${
                      index === previewIndex
                        ? "bg-[color:var(--ws-accent,#316650)] text-white"
                        : "bg-[color:var(--ws-soft,#e9efe9)] text-[color:var(--ws-muted,#6c726b)]"
                    }`}
                  >
                    {index + 1}
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>

        {/* -------------------------------------------------- storyboard */}
        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
              Storyboard
            </h2>
            <span className="text-xs text-[color:var(--ws-muted,#6c726b)]">
              {storyboard.scenes.length} scenes · {phases(previewTotal)} total
            </span>
          </div>

          <ol className="space-y-2">
            {storyboard.scenes.map((item, index) => {
              const active = item.id === scene?.id;
              return (
                <li
                  key={item.id}
                  className={`rounded-lg border ${
                    active
                      ? "border-[color:var(--ws-accent,#316650)] bg-[color:var(--ws-soft,#e9efe9)]"
                      : "border-[color:var(--ws-line,#e2e3dc)]"
                  }`}
                >
                  <div className="flex items-center gap-3 p-2">
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedScene(item.id);
                        setPlaying(false);
                        const row = sceneTimes[index];
                        if (row) setPreviewElapsed(row.from + (storyboard.opening.enabled ? BRAND_CARD_S - FADE_S : 0));
                      }}
                      className="relative h-12 w-12 shrink-0 overflow-hidden rounded-md bg-[color:var(--ws-soft,#e9efe9)]"
                      aria-label={`Select scene ${index + 1}`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={item.photoUrl} alt="" className="h-full w-full object-cover" />
                      <span className="absolute top-0 left-0 rounded-br bg-black/65 px-1 text-[9px] text-white">
                        {index + 1}
                      </span>
                    </button>

                    <div className="min-w-0 flex-1">
                      <input
                        value={item.headline}
                        onChange={(event) => updateScene(item.id, { headline: event.target.value })}
                        onFocus={() => setSelectedScene(item.id)}
                        placeholder="Headline"
                        className="w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-sm font-medium text-[color:var(--ws-ink,#222521)] hover:border-[color:var(--ws-line,#e2e3dc)] focus:border-[color:var(--ws-accent,#316650)] focus:bg-white focus:outline-none"
                      />
                      <input
                        value={item.sub}
                        onChange={(event) => updateScene(item.id, { sub: event.target.value })}
                        onFocus={() => setSelectedScene(item.id)}
                        placeholder="Supporting line (price, beds, city)"
                        className="w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-xs text-[color:var(--ws-muted,#6c726b)] hover:border-[color:var(--ws-line,#e2e3dc)] focus:border-[color:var(--ws-accent,#316650)] focus:bg-white focus:outline-none"
                      />
                    </div>

                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => moveScene(item.id, -1)}
                        disabled={index === 0}
                        aria-label={`Move scene ${index + 1} up`}
                        className="rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-0.5 text-xs disabled:opacity-30"
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        onClick={() => moveScene(item.id, 1)}
                        disabled={index === storyboard.scenes.length - 1}
                        aria-label={`Move scene ${index + 1} down`}
                        className="rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-0.5 text-xs disabled:opacity-30"
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        onClick={() => removeScene(item.id)}
                        disabled={storyboard.scenes.length <= 1}
                        aria-label={`Remove scene ${index + 1}`}
                        className="rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-0.5 text-xs text-[#a3341f] disabled:opacity-30"
                      >
                        ✕
                      </button>
                    </div>
                  </div>

                  {active && (
                    <div className="grid gap-2 border-t border-[color:var(--ws-line,#e2e3dc)] px-3 py-2 sm:grid-cols-2">
                      <label className="text-[11px] text-[color:var(--ws-muted,#6c726b)]">
                        Seconds
                        <div className="mt-0.5 flex items-center gap-2">
                          <input
                            type="range"
                            min={1}
                            max={12}
                            step={0.5}
                            value={item.seconds}
                            onChange={(event) =>
                              updateScene(item.id, { seconds: Number(event.target.value) })
                            }
                            className="w-full"
                          />
                          <span className="w-10 shrink-0 text-right text-xs text-[color:var(--ws-ink,#222521)]">
                            {item.seconds.toFixed(1)}s
                          </span>
                        </div>
                      </label>
                      <label className="text-[11px] text-[color:var(--ws-muted,#6c726b)]">
                        Motion
                        <select
                          value={item.motion}
                          onChange={(event) =>
                            updateScene(item.id, {
                              motion: event.target.value as Scene["motion"],
                            })
                          }
                          className="mt-0.5 w-full rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-1 text-xs text-[color:var(--ws-ink,#222521)]"
                        >
                          {MOTIONS.map((motion) => (
                            <option key={motion.id} value={motion.id}>
                              {motion.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  )}
                </li>
              );
            })}
          </ol>

          <div className="mt-3">
            <div className="mb-1.5 text-[10px] tracking-widest text-[color:var(--ws-muted,#6c726b)] uppercase">
              Add a photo{storyboard.scenes.length >= MAX_SCENES ? " (limit reached)" : ""}
            </div>
            <div className="grid grid-cols-5 gap-1.5 sm:grid-cols-8">
              {property.photos.map((photo) => {
                const used = usedPhotos.has(photo.id);
                const full = storyboard.scenes.length >= MAX_SCENES;
                return (
                  <button
                    key={photo.id}
                    type="button"
                    disabled={used || full}
                    onClick={() => addScene(photo.editedUrl ?? photo.url, photo.id)}
                    title={used ? "Already in the storyboard" : "Add this photo"}
                    className={`relative aspect-[4/3] overflow-hidden rounded border-2 ${
                      used
                        ? "border-[color:var(--ws-accent,#316650)] opacity-50"
                        : "border-transparent opacity-80 hover:opacity-100 disabled:opacity-30"
                    }`}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={photo.editedUrl ?? photo.url}
                      alt=""
                      className="h-full w-full object-cover"
                    />
                    {used && (
                      <span className="absolute inset-x-0 bottom-0 bg-black/60 text-center text-[9px] text-white">
                        in cut
                      </span>
                    )}
                  </button>
                );
              })}
              {property.photos.length === 0 && (
                <p className="col-span-full text-xs text-[color:var(--ws-muted,#6c726b)]">
                  No photos on this property.
                </p>
              )}
            </div>
          </div>
        </section>
      </div>

      {/* ------------------------------------------------------ controls */}
      <div className="space-y-4">
        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <Field label="Format">
            <div className="flex gap-1 rounded-lg border border-[color:var(--ws-line,#e2e3dc)] p-1">
              {FORMATS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => update({ format: item.id })}
                  className={`flex-1 rounded px-1 py-1 text-[11px] ${
                    storyboard.format === item.id
                      ? "bg-[color:var(--ws-accent,#316650)] text-white"
                      : "text-[color:var(--ws-muted,#6c726b)] hover:bg-[color:var(--ws-soft,#e9efe9)]"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </Field>

          <Field label="Length" hint="Re-times every scene evenly; tune individually below.">
            <div className="flex gap-1 rounded-lg border border-[color:var(--ws-line,#e2e3dc)] p-1">
              {DURATIONS.map((value) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => applyDuration(value)}
                  className={`flex-1 rounded px-1 py-1 text-[11px] ${
                    storyboard.targetSeconds === value
                      ? "bg-[color:var(--ws-accent,#316650)] text-white"
                      : "text-[color:var(--ws-muted,#6c726b)] hover:bg-[color:var(--ws-soft,#e9efe9)]"
                  }`}
                >
                  {value}s
                </button>
              ))}
            </div>
          </Field>

          <Field label="Music">
            <select
              value={storyboard.music}
              onChange={(event) =>
                update({ music: event.target.value as Storyboard["music"] })
              }
              className="w-full rounded border border-[color:var(--ws-line,#e2e3dc)] px-2 py-1.5 text-xs text-[color:var(--ws-ink,#222521)]"
            >
              {MUSIC.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
            <p className="mt-1 text-[11px] leading-snug text-[color:var(--ws-muted,#6c726b)]">
              The bed is synthesized locally by ffmpeg — no licensed audio is bundled.
            </p>
          </Field>

          <Field label="Your own track (optional)">
            <label className="inline-flex cursor-pointer items-center rounded border border-[color:var(--ws-line,#e2e3dc)] px-2 py-1 text-[11px] text-[color:var(--ws-ink,#222521)] hover:bg-[color:var(--ws-soft,#e9efe9)]">
              {uploading ? "Checking…" : storyboard.audio ? "Replace track" : "Upload audio"}
              <input
                type="file"
                accept={(options?.limits.audioSuffixes ?? [".mp3", ".m4a", ".wav"]).join(",")}
                className="hidden"
                disabled={uploading}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void uploadAudio(file);
                  event.target.value = "";
                }}
              />
            </label>
            {(audioName || storyboard.audio) && (
              <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-[color:var(--ws-muted,#6c726b)]">
                <span className="truncate">{audioName ?? "Uploaded track"}</span>
                <button
                  type="button"
                  onClick={() => {
                    update({ audio: null });
                    setAudioName(null);
                  }}
                  className="text-[#a3341f]"
                >
                  Use the synthesized bed
                </button>
              </div>
            )}
          </Field>

          <Field label="Campaign">
            <select
              value={campaignId}
              onChange={(event) => setCampaignId(event.target.value)}
              className="w-full rounded border border-[color:var(--ws-line,#e2e3dc)] px-2 py-1.5 text-xs text-[color:var(--ws-ink,#222521)]"
            >
              <option value="">Standalone video</option>
              {campaigns.map((campaign: Campaign) => (
                <option key={campaign.id} value={campaign.id}>
                  {campaign.name}
                </option>
              ))}
            </select>
          </Field>
        </section>

        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
            Opening &amp; closing cards
          </h2>
          <CardEditor
            title="Opening"
            card={storyboard.opening}
            onChange={(opening) => update({ opening })}
          />
          <CardEditor
            title="Closing"
            card={storyboard.closing}
            onChange={(closing) => update({ closing })}
          />
        </section>

        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <div className="flex items-baseline justify-between">
            <span className="text-xs text-[color:var(--ws-muted,#6c726b)]">
              {storyboard.scenes.length} scenes
            </span>
            <span className="text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
              {stamp(previewTotal)}
            </span>
          </div>

          {rendering ? (
            <div className="mt-3 space-y-1.5">
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[color:var(--ws-soft,#e9efe9)]">
                <div
                  className="h-full rounded-full bg-[color:var(--ws-accent,#316650)] transition-[width]"
                  style={{ width: `${Math.max(4, jobProgress * 100)}%` }}
                />
              </div>
              <p className="text-xs text-[color:var(--ws-muted,#6c726b)]">
                {jobStage ?? "Starting…"} · {elapsed}s
              </p>
            </div>
          ) : (
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void render()}
                className="flex-1 rounded-md bg-[color:var(--ws-accent,#316650)] px-3 py-2 text-xs font-semibold text-white hover:opacity-90"
              >
                Render video
              </button>
              <button
                type="button"
                onClick={() => void saveDraft()}
                disabled={saving}
                className="rounded-md border border-[color:var(--ws-line,#e2e3dc)] px-3 py-2 text-xs text-[color:var(--ws-ink,#222521)] hover:bg-[color:var(--ws-soft,#e9efe9)] disabled:opacity-50"
              >
                {saving ? "Saving…" : "Save draft"}
              </button>
              <button
                type="button"
                onClick={resetToDraft}
                className="rounded-md border border-[color:var(--ws-line,#e2e3dc)] px-3 py-2 text-xs text-[color:var(--ws-muted,#6c726b)] hover:bg-[color:var(--ws-soft,#e9efe9)]"
              >
                Rebuild
              </button>
            </div>
          )}

          {error && <Notice tone="error" text={error} />}
          {notice && <Notice tone="ok" text={notice} />}
        </section>

        <section className="rounded-xl border border-[color:var(--ws-line,#e2e3dc)] bg-white p-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
              Rendered videos
            </h2>
            <button
              type="button"
              onClick={() => void loadRenders()}
              className="text-[11px] text-[color:var(--ws-accent,#316650)]"
            >
              Refresh
            </button>
          </div>
          {renders.length === 0 ? (
            <p className="text-xs text-[color:var(--ws-muted,#6c726b)]">
              Nothing rendered yet. A render takes about 25-45 s for a five-scene cut.
            </p>
          ) : (
            <ul className="space-y-2">
              {renders.map((row) => (
                <li key={row.id} className="flex items-center gap-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={row.thumbnailUrl}
                    alt=""
                    className="h-12 w-8 rounded bg-[color:var(--ws-soft,#e9efe9)] object-cover"
                  />
                  <div className="min-w-0 flex-1">
                    <button
                      type="button"
                      onClick={() => setActiveRender(row)}
                      className="block truncate text-left text-xs font-medium text-[color:var(--ws-ink,#222521)] hover:underline"
                    >
                      {row.name}
                    </button>
                    <span className="text-[10px] text-[color:var(--ws-muted,#6c726b)]">
                      {row.format} · {stamp(row.seconds)} · {row.sceneCount} scenes
                      {row.isDemo ? " · demo" : ""}
                    </span>
                  </div>
                  <a
                    href={row.url}
                    download
                    className="rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-0.5 text-[11px] text-[color:var(--ws-ink,#222521)]"
                  >
                    MP4
                  </a>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-xl border border-dashed border-[color:var(--ws-line,#e2e3dc)] p-4">
          <h2 className="text-sm font-semibold text-[color:var(--ws-ink,#222521)]">
            See it work first
          </h2>
          <p className="mt-1 text-xs leading-snug text-[color:var(--ws-muted,#6c726b)]">
            The demo reel uses five locally drawn illustrations, each labelled as such,
            and a fictional listing. No photo or model is involved.
          </p>
          <button
            type="button"
            onClick={() => void buildDemo()}
            disabled={rendering}
            className="mt-2 rounded-md border border-[color:var(--ws-line,#e2e3dc)] px-3 py-1.5 text-xs text-[color:var(--ws-ink,#222521)] hover:bg-[color:var(--ws-soft,#e9efe9)] disabled:opacity-50"
          >
            {rendering ? "Working…" : "Build the demo reel"}
          </button>
        </section>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ pieces

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="mb-3 last:mb-0">
      <div className="mb-1 text-[10px] tracking-widest text-[color:var(--ws-muted,#6c726b)] uppercase">
        {label}
      </div>
      {children}
      {hint && (
        <p className="mt-1 text-[11px] leading-snug text-[color:var(--ws-muted,#6c726b)]">
          {hint}
        </p>
      )}
    </div>
  );
}

function Notice({ tone, text }: { tone: "ok" | "error"; text: string }) {
  const styles =
    tone === "ok"
      ? "border-[var(--ws-accent,#316650)]/30 bg-[color:var(--ws-soft,#e9efe9)] text-[color:var(--ws-ink,#222521)]"
      : "border-[#a3341f]/30 bg-[#fdeee9] text-[#7c2716]";
  return (
    <p role="status" className={`mt-2 rounded-md border px-2 py-1.5 text-[11px] ${styles}`}>
      {text}
    </p>
  );
}

function CardEditor({
  title,
  card,
  onChange,
}: {
  title: string;
  card: Card;
  onChange: (card: Card) => void;
}) {
  return (
    <div className="mb-3 rounded-lg border border-[color:var(--ws-line,#e2e3dc)] p-2 last:mb-0">
      <label className="flex items-center gap-2 text-xs text-[color:var(--ws-ink,#222521)]">
        <input
          type="checkbox"
          checked={card.enabled}
          onChange={(event) => onChange({ ...card, enabled: event.target.checked })}
        />
        {title} card
      </label>
      {card.enabled && (
        <div className="mt-1.5 space-y-1">
          <input
            value={card.headline}
            onChange={(event) => onChange({ ...card, headline: event.target.value })}
            placeholder="Headline"
            className="w-full rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-1 text-xs text-[color:var(--ws-ink,#222521)]"
          />
          <input
            value={card.sub}
            onChange={(event) => onChange({ ...card, sub: event.target.value })}
            placeholder="Address or contact line"
            className="w-full rounded border border-[color:var(--ws-line,#e2e3dc)] px-1.5 py-1 text-xs text-[color:var(--ws-muted,#6c726b)]"
          />
        </div>
      )}
    </div>
  );
}

function BrandCardPreview({
  card,
  brand,
  ratio,
}: {
  card: Card;
  brand: BrandKit | undefined;
  ratio: string;
}) {
  const primary = brand?.primary || "#316650";
  const accent = brand?.accent || "#dcf763";
  return (
    <div
      className="absolute inset-0 flex flex-col items-center justify-center px-6 text-center"
      style={{ background: primary, aspectRatio: ratio }}
    >
      <div className="absolute inset-y-0 left-0 w-[4.5%]" style={{ background: accent }} />
      <div className="text-[10px] tracking-[0.2em]" style={{ color: accent }}>
        COMING SOON
      </div>
      <div className="mt-1 text-xl font-bold text-white">{brand?.agentName || brand?.name}</div>
      <div className="text-xs text-white/80">{brand?.brokerage}</div>
      {card.headline && (
        <div className="mt-4 text-sm font-semibold text-white">{card.headline}</div>
      )}
      {card.sub && <div className="mt-1 text-xs text-white/75">{card.sub}</div>}
      <div className="mt-8 text-[10px] text-white/70">
        {[brand?.phone, brand?.email].filter(Boolean).join(" · ")}
      </div>
    </div>
  );
}

export default VideoWorkspace;
