"use client";

import type { SyntheticEvent } from "react";
import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type {
  AgentPayload,
  Job,
  JobResult,
  JobSummary,
  ListingDetail,
  Photo,
  Reel,
  ReelScene,
} from "@/lib/types";

const MUSIC = [
  { id: "warm", label: "Warm acoustic" },
  { id: "upbeat", label: "Upbeat" },
  { id: "cinematic", label: "Cinematic" },
] as const;

type MusicId = (typeof MUSIC)[number]["id"];

const FORMATS = [
  { id: "vertical", label: "9:16 Reel", aspect: "aspect-[9/16]" },
  { id: "landscape", label: "16:9 YouTube", aspect: "aspect-video" },
  { id: "square", label: "1:1 Feed", aspect: "aspect-square" },
] as const;

type FormatId = (typeof FORMATS)[number]["id"];

const STEPS = [
  "Ordering the best photos",
  "Writing on-screen captions",
  "Timing cuts to music",
  "Rendering the MP4",
];

const MAX_PICK = 8;
const DEFAULT_PICK = 5;

// Matches api/video.py: SCENE_S - FADE_S between consecutive scene starts.
const SCENE_S = 3.5;
const FADE_S = 0.35;

function pickDefault(photos: Photo[]): string[] {
  // Mirrors the backend's pick_photos(): real photographs before graphics, an
  // edit before the original, then MLS order.
  const ranked = [...photos].sort((a, b) => {
    if (a.graphic !== b.graphic) return Number(a.graphic) - Number(b.graphic);
    const edited = Number(!a.editedUrl) - Number(!b.editedUrl);
    return edited !== 0 ? edited : a.idx - b.idx;
  });
  return ranked.slice(0, DEFAULT_PICK).map((photo) => photo.id);
}

function stamp(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

const STAGE_STEPS = [
  /\border\w*|pick|photo|select/i,
  /caption|script|writ|plan|copy/i,
  /music|\btim\w*|\bcut\w*|join/i,
  /encod|\bmp4\b|mux|render|scene|clip|final/i,
];

// The backend reports {stage, progress} from render_reel, whose progress runs
// 0..1 across the four contract steps. Prefer progress so the stepper climbs
// monotonically, and let an explicit stage name only push it further along.
function stageIndex(stage: string | null, progress: number): number {
  const byProgress = progress < 0.2 ? 0 : progress < 0.35 ? 1 : progress < 0.55 ? 2 : 3;
  const byStage = stage
    ? STAGE_STEPS.findIndex((pattern) => pattern.test(stage))
    : -1;
  return Math.max(byProgress, byStage);
}

function inflightReelJob(listing: ListingDetail): JobSummary | undefined {
  return listing.jobs.find(
    (job) =>
      job.kind === "reel" && (job.status === "queued" || job.status === "running"),
  );
}

/** Every field in the presence snapshot is null when its source was NOT CHECKED. */
function presenceHint(
  social: AgentPayload["social"] | null | undefined,
): string | null {
  if (!social) return null;
  const found = [
    social.instagramHandle ? "Instagram" : null,
    social.tiktokHandle ? "TikTok" : null,
  ].filter(Boolean) as string[];
  if (found.length === 0) return "No social accounts confirmed yet.";
  return `${found.length === 2 ? "Instagram and TikTok" : found[0]} found — 9:16 first.`;
}

function isReel(result: JobResult | null): result is JobResult & Reel {
  return Boolean(
    result &&
      typeof result.videoUrl === "string" &&
      result.videoUrl.length > 0 &&
      Array.isArray(result.scenes),
  );
}

export function VideoStudio({ listing }: { listing: ListingDetail }) {
  const [photos, setPhotos] = useState(listing.photos);
  const inflight = inflightReelJob(listing);

  const [selected, setSelected] = useState<string[]>(() => pickDefault(photos));
  const [format, setFormat] = useState<FormatId>(
    () => FORMATS.find((item) => item.id === listing.reel?.format)?.id ?? "vertical",
  );
  const [music, setMusic] = useState<MusicId>(
    () => MUSIC.find((item) => item.id === listing.reel?.music)?.id ?? "warm",
  );

  const [reel, setReel] = useState<Reel | null>(listing.reel ?? null);
  const [jobId, setJobId] = useState<string | null>(inflight?.id ?? null);
  const [jobStatus, setJobStatus] = useState<Job["status"] | null>(
    (inflight?.status as Job["status"] | undefined) ?? null,
  );
  const [stage, setStage] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [startedAt, setStartedAt] = useState<number | null>(() =>
    inflight ? inflight.created_at * 1000 : null,
  );
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const [sceneIndex, setSceneIndex] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [copied, setCopied] = useState(false);

  // The confirmed agent, fetched once: the listing payload carries the MLS
  // listing agent, not the person whose reel this is. `undefined` = not loaded
  // yet, `null` = nobody confirmed.
  const [agent, setAgent] = useState<AgentPayload | null | undefined>(undefined);

  const rendering = jobId !== null;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { agent: current } = await api.currentAgent();
        if (!cancelled) setAgent(current);
      } catch {
        // A missing profile is not an error here; the hint simply stays quiet.
        if (!cancelled) setAgent(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Elapsed clock while a render is in flight.
  useEffect(() => {
    if (startedAt === null) return;
    const timer = setInterval(() => {
      setSeconds(Math.round((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => clearInterval(timer);
  }, [startedAt]);

  // The tab unmounts children when you switch away, and the server-rendered
  // listing props go stale after that. One refresh on mount re-adopts a render
  // that started in this tab, or a reel another tab/page just finished.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const fresh = await api.listing(listing.listingId);
        if (cancelled) return;
        setPhotos(fresh.photos);
        if (fresh.reel) {
          const newest = fresh.reel;
          setReel((current) => !current || newest.createdAt > current.createdAt ? newest : current);
        }
        const running = inflightReelJob(fresh);
        if (running) {
          setJobId((current) => current ?? running.id);
          setStartedAt((current) => current ?? running.created_at * 1000);
        }
      } catch {
        // The server-rendered props are still a usable starting point.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [listing.listingId]);

  // Renders take ~20-60 s, so poll slowly and reattach after a reload.
  useEffect(() => {
    if (jobId === null) return;
    let stopped = false;

    const finish = () => {
      setJobId(null);
      setStartedAt(null);
      setSeconds(0);
    };

    const timer = setInterval(async () => {
      try {
        const job = await api.job(jobId);
        if (stopped) return;
        setJobStatus(job.status);
        if (job.status === "failed") {
          setError(job.error ?? "The render failed.");
          finish();
          return;
        }
        if (job.status === "done") {
          if (isReel(job.result)) {
            setReel(job.result);
            setSceneIndex(0);
          } else {
            setError("The render finished without a video.");
          }
          finish();
          return;
        }
        setStage(job.result?.stage ?? null);
        setProgress(
          typeof job.result?.progress === "number" ? job.result.progress : 0,
        );
      } catch {
        // transient poll failure: keep trying until the server says otherwise
      }
    }, 2000);

    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [jobId]);

  // Before the first render there is no script, so the phone mocks the cut
  // from the current selection and cycles it so the preview feels alive.
  const previewScenes = useMemo<ReelScene[]>(() => {
    const property = listing.property;
    const facts = [
      property.listPrice
        ? `$${property.listPrice.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
        : "",
      property.beds !== null ? `${property.beds} bd` : "",
      property.bathsText ?? (property.baths !== null ? `${property.baths} ba` : ""),
      property.sqft !== null ? `${property.sqft.toLocaleString()} sqft` : "",
    ]
      .filter(Boolean)
      .join(" · ");
    const line = property.address.line || property.address.city || "Just listed";
    return selected.map((photoId, index) => ({
      line,
      sub: facts,
      photoId,
      at: Math.round(index * (SCENE_S - FADE_S) * 100) / 100,
    }));
  }, [selected, listing.property]);

  const scenes: ReelScene[] = reel ? reel.scenes : previewScenes;
  const activeIndex = Math.min(sceneIndex, Math.max(0, scenes.length - 1));
  const activeScene: ReelScene | undefined = scenes[activeIndex];

  useEffect(() => {
    if (reel || !playing || previewScenes.length === 0) return;
    const timer = setInterval(() => {
      setSceneIndex((index) => (index + 1) % previewScenes.length);
    }, SCENE_S * 1000);
    return () => clearInterval(timer);
  }, [reel, playing, previewScenes]);

  // A rendered MP4 keeps its own shape; while nothing is rendered (or a new
  // render is running) the chips drive the frame so you see the crop you asked for.
  const framedFormat = reel && !rendering ? reel.format : format;
  const aspect =
    FORMATS.find((item) => item.id === framedFormat)?.aspect ?? "aspect-[9/16]";
  const musicLabel =
    reel?.musicLabel ??
    MUSIC.find((item) => item.id === music)?.label ??
    "Warm acoustic";
  const postHint = agent ? presenceHint(agent.social) : null;

  function toggle(photoId: string) {
    setSelected((prev) => {
      if (prev.includes(photoId)) return prev.filter((id) => id !== photoId);
      if (prev.length >= MAX_PICK) return prev;
      return [...prev, photoId];
    });
  }

  async function run() {
    if (selected.length < 2 || rendering) return;
    setError(null);
    setCopied(false);
    setStage(null);
    setProgress(0);
    setSceneIndex(0);
    setPlaying(true);
    try {
      const { jobId: id } = await api.makeReel(listing.listingId, {
        photoIds: selected,
        format,
        music,
      });
      setJobId(id);
      setJobStatus("queued");
      setStartedAt(Date.now());
      setSeconds(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the render.");
    }
  }

  async function copyCaption() {
    if (!reel) return;
    try {
      await navigator.clipboard.writeText(reel.caption);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      setError("Could not copy — your browser blocked clipboard access.");
    }
  }

  function onTimeUpdate(event: SyntheticEvent<HTMLVideoElement>) {
    if (!reel) return;
    const time = event.currentTarget.currentTime;
    const found = reel.scenes.findIndex((scene, index) => {
      const next = reel.scenes[index + 1];
      return time >= scene.at - 0.05 && (!next || time < next.at - 0.05);
    });
    if (found >= 0) setSceneIndex(found);
  }

  if (photos.length < 2) {
    return (
      <div className="panel p-8 text-center text-body text-muted">
        A reel needs at least two photos. This listing has {photos.length}.
      </div>
    );
  }

  const activeStep = Math.min(STEPS.length - 1, stageIndex(stage, progress));
  const photoFor = (scene: ReelScene | undefined) =>
    scene ? photos.find((photo) => photo.id === scene.photoId) : undefined;
  const still = activeScene ? photoFor(activeScene) : undefined;
  const stillUrl =
    still?.cutUrl ??
    still?.editedUrl ??
    still?.url ??
    photos[0]?.cutUrl ??
    photos[0]?.editedUrl ??
    photos[0]?.url ??
    null;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_300px] xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 space-y-4">
        <div className="panel p-4">
          <div className="mb-1 text-eyebrow tracking-widest text-muted uppercase">
            Photos in the reel
          </div>
          <p className="mb-3 text-meta leading-snug text-muted">
            Snappy picked {selected.length} of {photos.length} photos. Click a photo to
            add or drop it; the badge is the order the cuts play in.
          </p>

          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4 md:grid-cols-6">
            {photos.map((photo) => {
              const position = selected.indexOf(photo.id);
              const picked = position >= 0;
              const full = !picked && selected.length >= MAX_PICK;
              return (
                <button
                  key={photo.id}
                  onClick={() => toggle(photo.id)}
                  title={`Photo ${photo.idx}${photo.editedUrl ? " · edited" : ""}${
                    photo.graphic ? " · graphic" : ""
                  }`}
                  aria-pressed={picked}
                  className={`relative aspect-[4/3] overflow-hidden rounded-control border-2 transition-all ${
                    picked
                      ? "border-accent ring-2 ring-accent/30"
                      : full
                        ? "border-transparent opacity-40"
                        : "border-transparent opacity-70 hover:opacity-100"
                  }`}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={photo.cutUrl ?? photo.editedUrl ?? photo.url}
                    alt=""
                    width={160}
                    height={120}
                    loading="lazy"
                    decoding="async"
                    className="h-full w-full object-cover"
                  />
                  {photo.graphic && (
                    <span className="absolute right-1 bottom-1 rounded bg-black/70 px-1 py-0.5 text-eyebrow text-white">
                      graphic
                    </span>
                  )}
                  {picked && (
                    <span className="absolute top-1 left-1 flex h-5 w-5 items-center justify-center rounded-full bg-accent text-eyebrow font-semibold text-white">
                      {position + 1}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="mt-4 mb-1.5 text-eyebrow tracking-widest text-muted uppercase">
            Music
          </div>
          <div className="flex gap-1 rounded-control border border-line bg-card2 p-1">
            {MUSIC.map((item) => (
              <button
                key={item.id}
                onClick={() => setMusic(item.id)}
                className={`flex min-h-11 flex-1 items-center justify-center rounded-control px-2 py-1.5 text-meta transition-colors lg:min-h-0 ${
                  music === item.id
                    ? "bg-card text-foreground"
                    : "text-muted hover:text-foreground"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="mt-4 mb-1.5 text-eyebrow tracking-widest text-muted uppercase">
            Format
          </div>
          <div className="flex flex-wrap gap-1.5">
            {FORMATS.map((item) => (
              <button
                key={item.id}
                onClick={() => setFormat(item.id)}
                className={`chip px-3 py-1 text-meta ${format === item.id ? "chip-active" : ""}`}
              >
                {item.label}
              </button>
            ))}
          </div>
          {postHint && (
            <p className="mt-1.5 text-eyebrow leading-snug text-muted">{postHint}</p>
          )}

          <button
            onClick={run}
            disabled={selected.length < 2 || rendering}
            className="btn btn-primary mt-4 h-11 w-full text-body"
          >
            {rendering ? `Rendering… ${seconds}s` : "Make the video"}
          </button>
          {selected.length < 2 && (
            <p className="mt-1.5 text-eyebrow leading-snug text-muted">
              Pick at least two photos.
            </p>
          )}
          {error && <p className="mt-2 text-eyebrow text-bad">{error}</p>}
        </div>

        {rendering && (
          <div className="panel p-4">
            <div className="mb-3 flex items-baseline justify-between gap-3">
              <div className="text-eyebrow tracking-widest text-muted uppercase">
                Rendering
              </div>
              <span className="font-mono text-eyebrow text-muted">
                {seconds}s · {Math.round(progress * 100)}%
              </span>
            </div>

            <ol className="flex flex-wrap gap-x-3 gap-y-1.5 sm:block sm:space-y-2">
              {STEPS.map((label, index) => {
                const done = index < activeStep;
                const current = index === activeStep;
                return (
                  <li key={label} className="flex items-center gap-2.5">
                    <span
                      className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-eyebrow ${
                        done
                          ? "border-accent/50 bg-accent/15 text-accentsoft"
                          : current
                            ? "border-accent bg-accent font-semibold text-white"
                            : "border-line text-muted"
                      }`}
                    >
                      {done ? "✓" : index + 1}
                    </span>
                    <span
                      className={`text-meta ${current ? "text-foreground" : "text-muted"}`}
                    >
                      {label}
                    </span>
                  </li>
                );
              })}
            </ol>

            <div className="mt-3 h-1 overflow-hidden rounded-full bg-card2">
              <div
                className="h-full bg-accent transition-all duration-500"
                style={{ width: `${Math.max(3, Math.round(progress * 100))}%` }}
              />
            </div>
            <p className="mt-2 text-eyebrow leading-snug text-muted">
              {stage ?? `Job ${jobStatus ?? "queued"}`} · renders take about 20–60 s. You
              can leave this tab; it reattaches if you reload.
            </p>
          </div>
        )}

        <div className="panel p-4">
          <div className="mb-3 flex items-baseline justify-between gap-3">
            <div className="text-eyebrow tracking-widest text-muted uppercase">
              Script Snappy wrote
            </div>
            {reel && (
              <span className="font-mono text-eyebrow text-muted">
                {stamp(reel.seconds)} · {reel.scenes.length} scenes
              </span>
            )}
          </div>

          {reel ? (
            <>
              <div className="mb-3">
                <div className="text-eyebrow tracking-widest text-muted uppercase">
                  Hook
                </div>
                <p className="mt-1 text-body font-medium">{reel.hook}</p>
              </div>

              <ol className="space-y-1.5">
                {reel.scenes.map((scene, index) => {
                  const current = index === activeIndex;
                  return (
                    <li
                      key={`${scene.photoId}-${index}`}
                      className={`flex gap-3 rounded-control border-l-2 px-2 py-1.5 transition-colors ${
                        current ? "border-accent bg-card2" : "border-transparent"
                      }`}
                    >
                      <span className="w-8 shrink-0 font-mono text-eyebrow leading-5 text-muted">
                        {stamp(scene.at)}
                      </span>
                      <div className="min-w-0">
                        <div className="text-body leading-5 font-medium">{scene.line}</div>
                        {scene.sub && (
                          <div className="text-eyebrow leading-snug text-muted">
                            {scene.sub}
                          </div>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>

              {reel.caption && (
                <div className="mt-3 border-t border-line pt-3">
                  <div className="mb-1 text-eyebrow tracking-widest text-muted uppercase">
                    Caption
                  </div>
                  <p className="text-eyebrow leading-snug text-muted">{reel.caption}</p>
                </div>
              )}

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <a
                  href={reel.videoUrl}
                  download
                  className="btn btn-ghost h-11 lg:h-8 px-3 text-meta"
                >
                  Download MP4 ↓
                </a>
                <button onClick={copyCaption} className="btn btn-ghost h-11 lg:h-8 px-3 text-meta">
                  {copied ? "Copied" : "Copy caption"}
                </button>
                <span className="font-mono text-eyebrow text-muted">
                  {reel.width}×{reel.height} · {reel.musicLabel}
                </span>
              </div>
            </>
          ) : (
            <p className="text-meta leading-snug text-muted">
              Snappy writes the on-screen lines, the hook and the caption while it
              renders. The preview on the right is cut from your selection.
            </p>
          )}
        </div>
      </div>

      {/* First on a phone: the thing being made belongs above the picks. */}
      <div className="order-first h-fit lg:order-none xl:sticky xl:top-[calc(var(--header-h)+16px)]">
        <div className="mx-auto w-full max-w-[min(300px,calc(70dvh*0.5625))] rounded-[28px] border border-line bg-black p-2">
          <div className={`relative overflow-hidden rounded-[22px] bg-card2 ${aspect}`}>
            {reel ? (
              <video
                key={reel.id}
                src={reel.videoUrl}
                poster={reel.posterUrl}
                controls
                playsInline
                onTimeUpdate={onTimeUpdate}
                className="h-full w-full bg-black object-cover"
              />
            ) : (
              <>
                {stillUrl && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={stillUrl} alt="" className="h-full w-full object-cover" />
                )}
                <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/25 to-black/10" />
                {activeScene && (
                  <div className="absolute inset-x-0 bottom-0 p-3">
                    {activeScene.sub && (
                      <span className="inline-block rounded-full bg-[#dcf763] px-2 py-0.5 text-eyebrow font-semibold text-[#1d2600]">
                        {activeScene.sub}
                      </span>
                    )}
                    <p className="mt-2 text-lg leading-tight font-semibold text-white">
                      {activeScene.line}
                    </p>
                    <p className="mt-1 text-eyebrow text-white/60">{musicLabel}</p>
                  </div>
                )}
                <button
                  onClick={() => setPlaying((value) => !value)}
                  aria-label={playing ? "Pause preview" : "Play preview"}
                  className="absolute top-5 right-2 flex h-7 w-7 items-center justify-center rounded-full border border-white/30 bg-black/40 text-eyebrow text-white backdrop-blur"
                >
                  {playing ? "❚❚" : "▶"}
                </button>
              </>
            )}

            <div className="pointer-events-none absolute inset-x-2 top-2 flex gap-1">
              {scenes.map((scene, index) => (
                <span
                  key={`${scene.photoId}-${index}`}
                  className={`h-0.5 flex-1 rounded-full ${
                    index === activeIndex ? "bg-white" : "bg-white/30"
                  }`}
                />
              ))}
            </div>
          </div>
        </div>
        <p className="mt-2 text-center text-eyebrow leading-snug text-muted">
          {reel
            ? `${reel.musicLabel} · cut by ${reel.model || "Snappy"}`
            : "Preview · captions are written when you render"}
        </p>
      </div>
    </div>
  );
}
