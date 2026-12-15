"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Job, ListingDetail, Photo } from "@/lib/types";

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
        preset: prompt.trim() ? preset : preset, // preset always applies when set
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
      <div className="panel p-8 text-center text-sm text-muted">
        This listing has no downloadable photos.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex gap-2 overflow-x-auto pb-1 scroll-thin">
        {photos.map((photo) => {
          const state = jobs[photo.id];
          const isBusy = state && (state.status === "queued" || state.status === "running");
          return (
            <button
              key={photo.id}
              onClick={() => setActiveId(photo.id)}
              className={`relative h-16 w-24 shrink-0 overflow-hidden rounded-lg border-2 transition-all ${
                photo.id === activeId
                  ? "border-accent ring-2 ring-accent/30"
                  : "border-transparent opacity-70 hover:opacity-100"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photo.editedUrl ?? photo.url}
                alt=""
                className="h-full w-full object-cover"
              />
              {photo.editedUrl && !isBusy && (
                <span className="absolute top-1 right-1 rounded bg-good/90 px-1 text-[9px] font-medium text-black">
                  edited
                </span>
              )}
              {isBusy && <span className="absolute inset-0 bg-black/60 pulse" />}
            </button>
          );
        })}
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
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
                  className="max-h-[460px] w-full object-contain"
                />
                {active.editedUrl && !running && (
                  <span className="absolute top-2 left-2 rounded-md bg-good/90 px-1.5 py-0.5 text-[10px] font-medium text-black">
                    {compare ? "original" : "edited"}
                  </span>
                )}
                {running && (
                  <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/70 backdrop-blur-sm">
                    <div className="h-6 w-6 animate-spin rounded-full border-2 border-white/20 border-t-white" />
                    <p className="text-xs text-white/80">
                      Editing with gpt-image-2 — {activeJob?.seconds ?? 0}s
                    </p>
                    <p className="text-[11px] text-white/40">
                      Typically 1–5 minutes. You can switch photos.
                    </p>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-line px-3 py-2.5">
            <span className="font-mono text-[11px] text-muted">
              {active?.id} · {active?.width}×{active?.height}
            </span>
            {active?.editedUrl && (
              <>
                <button
                  onClick={() => setCompare((v) => !v)}
                  className="btn btn-ghost h-7 px-2.5 text-[11px]"
                >
                  {compare ? "Show edited" : "Compare original"}
                </button>
                <a
                  href={active.editedUrl}
                  download
                  className="btn btn-ghost h-7 px-2.5 text-[11px]"
                >
                  Download ↓
                </a>
              </>
            )}
            {activeJob?.error && (
              <span className="text-[11px] text-bad">{activeJob.error}</span>
            )}
          </div>
        </div>

        <div className="panel h-fit p-4">
          <div className="mb-2 text-[10px] tracking-widest text-muted uppercase">
            Edit this photo
          </div>

          <div className="space-y-1.5">
            {PRESETS.map((item) => (
              <button
                key={item.id}
                onClick={() => setPreset(preset === item.id ? "" : item.id)}
                className={`w-full rounded-lg border p-2.5 text-left transition-colors ${
                  preset === item.id
                    ? "border-accent bg-accent/10"
                    : "border-line hover:border-[#3a3a45]"
                }`}
              >
                <div className="text-xs font-medium">{item.label}</div>
                <div className="mt-0.5 text-[11px] leading-snug text-muted">
                  {item.detail}
                </div>
              </button>
            ))}
          </div>

          <div className="mt-3 mb-1.5 text-[10px] tracking-widest text-muted uppercase">
            Or describe it
          </div>
          <textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={3}
            placeholder="Add a dining table and four chairs under the window…"
            className="field w-full resize-none p-2.5 text-xs leading-relaxed"
          />

          <div className="mt-3 mb-1.5 text-[10px] tracking-widest text-muted uppercase">
            Quality
          </div>
          <div className="flex gap-1.5">
            {QUALITY.map((level) => (
              <button
                key={level}
                onClick={() => setQuality(level)}
                className={`chip flex-1 px-2 py-1 text-xs capitalize ${
                  quality === level ? "chip-active" : ""
                }`}
              >
                {level}
              </button>
            ))}
          </div>
          <p className="mt-1.5 text-[10px] leading-snug text-muted">
            low ≈ 1–2 min · medium ≈ 3–5 min · high is slower still
          </p>

          <button
            onClick={run}
            disabled={running || (!preset && !prompt.trim())}
            className="btn btn-primary mt-3 h-10 w-full text-sm"
          >
            {running ? `Editing… ${activeJob?.seconds ?? 0}s` : "Apply edit"}
          </button>
          {error && <p className="mt-2 text-[11px] text-bad">{error}</p>}

          {active?.editPrompt && !running && (
            <div className="mt-3 border-t border-line pt-3">
              <div className="mb-1 text-[10px] tracking-widest text-muted uppercase">
                Last prompt
              </div>
              <p className="text-[11px] leading-snug text-muted">{active.editPrompt}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
