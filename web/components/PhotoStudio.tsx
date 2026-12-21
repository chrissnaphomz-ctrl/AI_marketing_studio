"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Job, ListingDetail, Photo } from "@/lib/types";
import { Sheet } from "./ui";

const PRESETS = [
  {
    id: "brighten",
    label: "Brighten / HDR",
    detail: "Neutral daylight, shadows lifted, nothing added or moved",
  },
];

const QUALITY = ["low", "medium", "high"] as const;

type LocalJob = {
  id: string;
  photoId: string;
  status: Job["status"];
  error?: string | null;
  editedUrl?: string | null;
  seconds?: number;
};

export function PhotoStudio({ listing }: { listing: ListingDetail }) {
  const [photos, setPhotos] = useState<Photo[]>(listing.photos);
  const [activeId, setActiveId] = useState<string | null>(
    listing.photos[0]?.id ?? null,
  );
  const [prompt, setPrompt] = useState("");
  const [preset, setPreset] = useState("brighten");
  const [quality, setQuality] = useState<(typeof QUALITY)[number]>("low");
  const [jobs, setJobs] = useState<Record<string, LocalJob>>(() =>
    Object.fromEntries(
      listing.jobs
        .filter(
          (job) =>
            job.photo_id &&
            (job.status === "queued" || job.status === "running"),
        )
        .map((job) => [
          job.photo_id as string,
          {
            id: job.id,
            photoId: job.photo_id as string,
            status: job.status as Job["status"],
          },
        ]),
    ),
  );
  const [error, setError] = useState<string | null>(null);
  const [compare, setCompare] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const timers = useRef<Record<string, ReturnType<typeof setInterval>>>({});

  const active = photos.find((p) => p.id === activeId) ?? null;
  const activeJob = active ? jobs[active.id] : undefined;
  const running = activeJob?.status === "queued" || activeJob?.status === "running";

  const poll = useCallback((jobId: string, photoId: string, startedAt: number) => {
    const timer = setInterval(async () => {
      try {
        const job = await api.job(jobId);
        setJobs((prev) => ({
          ...prev,
          [photoId]: {
            id: jobId,
            photoId,
            status: job.status,
            error: job.error,
            editedUrl: job.result?.editedUrl ?? null,
            seconds: Math.round((Date.now() - startedAt) / 1000),
          },
        }));
        if (job.status === "done" || job.status === "failed") {
          clearInterval(timer);
          delete timers.current[photoId];
          if (job.status === "done" && job.result?.editedUrl) {
            setPhotos((prev) =>
              prev.map((p) =>
                p.id === photoId
                  ? { ...p, editedUrl: job.result?.editedUrl ?? null, editPrompt: job.result?.prompt ?? null }
                  : p,
              ),
            );
          }
        }
      } catch {
        // transient poll failure: keep trying until the server says otherwise
      }
    }, 3000);
    timers.current[photoId] = timer;
  }, []);

  useEffect(() => {
    const open = timers.current;
    return () => {
      Object.values(open).forEach(clearInterval);
    };
  }, []);

  // A page reload mid-edit should reattach to whatever is still running.
  useEffect(() => {
    const inflight = listing.jobs.filter(
      (job) => job.status === "queued" || job.status === "running",
    );
    for (const job of inflight) {
      if (!job.photo_id) continue;
      poll(job.id, job.photo_id, Date.now());
    }
  }, [listing.jobs, poll]);

  async function run() {
    if (!active) return;
    setError(null);
    const startedAt = Date.now();
    setJobs((prev) => ({
      ...prev,
      [active.id]: { id: "", photoId: active.id, status: "queued", seconds: 0 },
    }));
    try {
      const { jobId } = await api.editPhoto(active.id, {
        prompt: prompt.trim(),
        preset: prompt.trim() ? undefined : preset,
        quality,
      });
      setJobs((prev) => ({
        ...prev,
        [active.id]: { id: jobId, photoId: active.id, status: "queued", seconds: 0 },
      }));
      poll(jobId, active.id, startedAt);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the edit.");
      setJobs((prev) => {
        const next = { ...prev };
        delete next[active.id];
        return next;
      });
    }
  }

  if (photos.length === 0) {
    return (
      <div className="panel p-8 text-center text-body text-muted">
        This listing has no downloadable photos.
      </div>
    );
  }

  const controls = (
    <EditControls
      preset={preset}
      onPreset={setPreset}
      prompt={prompt}
      onPrompt={setPrompt}
      quality={quality}
      onQuality={setQuality}
      running={running}
      seconds={activeJob?.seconds ?? 0}
      error={error}
      lastPrompt={active?.editPrompt ?? null}
      onRun={run}
      disabled={!preset && !prompt.trim()}
    />
  );

  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1.5 flex items-baseline justify-between gap-2">
          <span className="text-eyebrow tracking-[0.14em] text-muted uppercase">
            {photos.length} photo{photos.length === 1 ? "" : "s"}
          </span>
          <span className="text-eyebrow text-muted/80">Swipe to browse</span>
        </div>
        <div
          className="scroll-x flex gap-2 pb-1"
          role="listbox"
          aria-label="Photos"
        >
          {photos.map((photo, index) => {
            const state = jobs[photo.id];
            const isBusy = state && (state.status === "queued" || state.status === "running");
            return (
              <button
                key={photo.id}
                role="option"
                aria-selected={photo.id === activeId}
                aria-label={`Photo ${index + 1} of ${photos.length}${photo.editedUrl ? ", edited" : ""}`}
                onClick={() => setActiveId(photo.id)}
                className={`relative h-16 w-24 shrink-0 overflow-hidden rounded-control border-2 transition-all ${
                  photo.id === activeId
                    ? "border-accent ring-2 ring-accent/30"
                    : "border-transparent opacity-70 hover:opacity-100"
                }`}
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={photo.editedUrl ?? photo.url}
                  alt=""
                  width={96}
                  height={64}
                  loading="lazy"
                  decoding="async"
                  className="h-full w-full object-cover"
                />
                {photo.editedUrl && !isBusy && (
                  <span className="absolute top-1 right-1 rounded bg-good/90 px-1 text-eyebrow font-medium text-black">
                    edited
                  </span>
                )}
                {isBusy && <span className="absolute inset-0 bg-black/60 pulse" />}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_300px] lg:items-start">
        <div className="panel overflow-hidden">
          <div className="relative bg-card2">
            {active && (
              <>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={
                    running || !active.editedUrl
                      ? active.url
                      : compare
                        ? active.url
                        : active.editedUrl
                  }
                  alt=""
                  width={active.width ?? 1200}
                  height={active.height ?? 800}
                  decoding="async"
                  className="max-h-[52dvh] w-full object-contain lg:max-h-[520px]"
                />
                {active.editedUrl && !running && (
                  <span className="absolute top-2 left-2 rounded-control bg-good/90 px-1.5 py-0.5 text-eyebrow font-medium text-black">
                    {compare ? "original" : "edited"}
                  </span>
                )}
                {running && (
                  <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/70 backdrop-blur-sm">
                    <div className="h-6 w-6 animate-spin rounded-full border-2 border-white/20 border-t-white" />
                    <p className="text-meta text-white/80">
                      Editing with gpt-image-2 — {activeJob?.seconds ?? 0}s
                    </p>
                    <p className="text-eyebrow text-white/40">
                      Typically 1–5 minutes. You can switch photos.
                    </p>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-line px-3 py-2.5">
            <span className="font-mono text-eyebrow text-muted">
              {active?.id} · {active?.width}×{active?.height}
            </span>
            {active?.editedUrl && (
              <>
                <button
                  onClick={() => setCompare((v) => !v)}
                  className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
                >
                  {compare ? "Show edited" : "Compare original"}
                </button>
                <a
                  href={active.editedUrl}
                  download
                  className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
                >
                  Download ↓
                </a>
              </>
            )}
            {activeJob?.error && (
              <span className="text-meta text-bad">{activeJob.error}</span>
            )}
            <button
              onClick={() => setEditOpen(true)}
              className="btn btn-primary ml-auto h-11 lg:h-10 w-full px-4 text-body lg:hidden"
            >
              Edit this photo
            </button>
          </div>
        </div>

        <div className="panel hidden h-fit p-4 lg:block">{controls}</div>
      </div>

      <Sheet
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="Edit this photo"
        subtitle={
          active ? `Photo ${active.idx} · ${active.width}×${active.height}` : undefined
        }
      >
        {controls}
      </Sheet>
    </div>
  );
}

function EditControls({
  preset,
  onPreset,
  prompt,
  onPrompt,
  quality,
  onQuality,
  running,
  seconds,
  error,
  lastPrompt,
  onRun,
  disabled,
}: {
  preset: string;
  onPreset: (id: string) => void;
  prompt: string;
  onPrompt: (value: string) => void;
  quality: (typeof QUALITY)[number];
  onQuality: (value: (typeof QUALITY)[number]) => void;
  running: boolean;
  seconds: number;
  error: string | null;
  lastPrompt: string | null;
  onRun: () => void;
  disabled: boolean;
}) {
  return (
    <div>
      <div className="mb-2 text-eyebrow tracking-[0.14em] text-muted uppercase">
        Edit this photo
      </div>

      <div className="space-y-1.5">
        {PRESETS.map((item) => (
          <button
            key={item.id}
            onClick={() => onPreset(preset === item.id ? "" : item.id)}
            className={`w-full rounded-control border p-2.5 text-left transition-colors ${
              preset === item.id
                ? "border-accent bg-accent/10"
                : "border-line hover:border-[#3a3a45]"
            }`}
          >
            <div className="text-meta font-medium">{item.label}</div>
            <div className="mt-0.5 text-meta leading-snug text-muted">{item.detail}</div>
          </button>
        ))}
      </div>

      <div className="mt-3 mb-1.5 text-eyebrow tracking-[0.14em] text-muted uppercase">
        Or describe it
      </div>
      <textarea
        value={prompt}
        onChange={(e) => onPrompt(e.target.value)}
        rows={3}
        placeholder="Add a dining table and four chairs under the window…"
        className="field w-full resize-y p-2.5 text-meta leading-relaxed"
      />

      <div className="mt-3 mb-1.5 text-eyebrow tracking-[0.14em] text-muted uppercase">
        Quality
      </div>
      <div className="flex gap-1.5">
        {QUALITY.map((level) => (
          <button
            key={level}
            onClick={() => onQuality(level)}
            aria-pressed={quality === level}
            className={`chip flex-1 px-2 py-1 text-meta capitalize ${
              quality === level ? "chip-active" : ""
            }`}
          >
            {level}
          </button>
        ))}
      </div>
      <p className="mt-1.5 text-eyebrow leading-snug text-muted">
        low ≈ 1–2 min · medium ≈ 3–5 min · high is slower still
      </p>

      <button
        onClick={onRun}
        disabled={running || disabled}
        className="btn btn-primary mt-3 h-11 w-full text-body"
      >
        {running ? `Editing… ${seconds}s` : "Apply edit"}
      </button>
      {error && <p className="mt-2 text-meta text-bad">{error}</p>}

      {lastPrompt && !running && (
        <div className="mt-3 border-t border-line pt-3">
          <div className="mb-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Last prompt
          </div>
          <p className="text-meta leading-snug text-muted">{lastPrompt}</p>
        </div>
      )}
    </div>
  );
}
