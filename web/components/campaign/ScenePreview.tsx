"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { CampaignDay, DayPreview, PreviewCard, PreviewStatus } from "@/lib/types";
import { estimateCards, zoneCity } from "./logic";
import { StatusChip } from "../ui";

const FALLBACK_LABEL = "FFmpeg preview • assembled from existing media";

/**
 * The FFmpeg teaser for one video day.
 *
 * The server owns the job and the file; this panel owns one job id, polls it,
 * reattaches on mount and never invents a percentage. The storyboard is derived
 * from the day's own creative (a *display* estimate) until the API returns real
 * `cards`, at which point the estimate label is dropped.
 */
export function ScenePreview({
  agentId,
  agentName,
  day,
  timeZone,
  onPreview,
}: {
  agentId: string;
  agentName: string;
  day: CampaignDay;
  timeZone: string;
  /** Lets the day's distribution cards offer the same playable file. */
  onPreview?: (preview: DayPreview | null) => void;
}) {
  const [preview, setPreview] = useState<DayPreview | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connectionLost, setConnectionLost] = useState(false);
  const [starting, setStarting] = useState(false);

  // The panel is mounted with a `key` of the day id, so a change of day
  // remounts it: no state from the previous day can survive, and every async
  // callback below is safe once its own `cancelled`/`stopped` flag is set.
  const dayId = day.id;

  useEffect(() => {
    onPreview?.(preview);
  }, [preview, onPreview]);

  const fetchPreview = useCallback(async () => {
    try {
      const result = await api.preview(agentId, dayId);
      setPreview(result.preview);
      setConnectionLost(false);
      return result.preview;
    } catch {
      setConnectionLost(true);
      return null;
    }
  }, [agentId, dayId]);

  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        const result = await api.preview(agentId, dayId);
        if (cancelled) return;
        setPreview(result.preview);
        // A render that outlived a reload: reattach to the same job.
        if (result.jobId) setJobId(result.jobId);
      } catch {
        if (!cancelled) setConnectionLost(true);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [agentId, dayId]);

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;

    const timer = setInterval(async () => {
      try {
        const job = await api.job(jobId);
        if (stopped) return;
        setConnectionLost(false);
        if (job.status === "failed") {
          setError(job.error || "The render failed. Try again, or continue without a preview.");
          setJobId(null);
          void fetchPreview();
          return;
        }
        if (job.status === "done") {
          setJobId(null);
          // The job's own result carries the rendered preview, including the
          // `cards` and `label` the renderer produced. Prefer it, then confirm
          // against the stored record so a later edit still marks it stale.
          const finished = (job.result as { preview?: DayPreview } | null)?.preview;
          if (finished && finished.status === "ready") setPreview(finished);
          await fetchPreview();
          return;
        }
        // `queued`/`running`: reflect the server's stage, never a guess.
        setPreview((current) =>
          current
            ? { ...current, status: job.status === "queued" ? "queued" : "rendering" }
            : current,
        );
      } catch {
        if (!stopped) setConnectionLost(true);
      }
    }, 2000);

    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [agentId, dayId, jobId, fetchPreview]);

  const status: PreviewStatus = jobId
    ? (preview?.status === "queued" ? "queued" : "rendering")
    : (preview?.status ?? day.preview.status ?? "none");

  const label = preview?.label || FALLBACK_LABEL;
  const cards: PreviewCard[] =
    preview && Array.isArray(preview.cards) && preview.cards.length > 0
      ? preview.cards
      : estimateCards(day, agentName);
  const usingServerCards = Boolean(preview && preview.cards && preview.cards.length > 0);

  async function start() {
    if (starting || jobId) return;
    setStarting(true);
    setError(null);
    try {
      const result = await api.startPreview(agentId, dayId);
      if (result.jobId) {
        setJobId(result.jobId);
        setPreview((current) =>
          current ? { ...current, status: "queued" } : { ...emptyPreview(), status: "queued" },
        );
      } else {
        // No job: the server already had a ready preview for this exact script.
        await fetchPreview();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the preview.");
    } finally {
      setStarting(false);
    }
  }

  const busy = status === "queued" || status === "rendering";

  return (
    <div className="space-y-3">
      <div className="rounded-panel border border-line bg-card2/40 p-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h4 className="text-meta font-semibold tracking-[0.1em] text-foreground/80 uppercase">
              Preview
            </h4>
            <p className="mt-1 text-meta leading-snug text-muted">
              <span className="text-foreground/85">5-second teaser</span> · Vertical 9:16 ·
              720 × 1280
            </p>
            <p className="mt-1 text-meta leading-relaxed text-muted">
              Uses selected media and short text overlays. Your full spoken script stays in
              the recording guide. Voice narration is not generated.
            </p>
          </div>
          <StatusChip tone={statusTone(status)}>{statusText(status)}</StatusChip>
        </div>
      </div>

      {/* Storyboard -------------------------------------------------------- */}
      <div>
        <div className="mb-1.5 flex items-baseline justify-between gap-2">
          <span className="text-eyebrow tracking-[0.14em] text-muted uppercase">
            Storyboard
          </span>
          {!usingServerCards && (
            <span
              className="text-eyebrow text-muted/80"
              title="A display approximation built from this day's own script, not the rendered file."
            >
              Storyboard estimate
            </span>
          )}
        </div>
        <ol className="space-y-1.5">
          {cards.map((card, index) => (
            <li
              key={`${card.label}-${index}`}
              className="flex items-start gap-2.5 rounded-control border border-line bg-card px-2.5 py-2"
            >
              <span
                aria-hidden
                className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded border border-accentsoft/30 bg-accent/15 text-eyebrow tabular-nums text-accentsoft"
              >
                {index + 1}
              </span>
              <div className="min-w-0">
                <div className="text-eyebrow tracking-[0.12em] text-muted uppercase">
                  {card.label}
                </div>
                <p className="mt-0.5 text-meta leading-snug font-medium">
                  {card.headline || "—"}
                </p>
                {card.overlay && (
                  <p className="mt-0.5 text-eyebrow leading-snug text-muted">{card.overlay}</p>
                )}
              </div>
            </li>
          ))}
        </ol>
        {!usingServerCards && (
          <p className="mt-1.5 text-eyebrow leading-snug text-muted/80">
            A three-line approximation of what the teaser will say. The rendered preview
            replaces it.
          </p>
        )}
      </div>

      {/* States ------------------------------------------------------------ */}
      {error && (
        <div role="alert" className="rounded-control border border-bad/35 bg-bad/[0.06] px-3 py-2">
          <p className="text-meta leading-snug text-bad">{error}</p>
          <div className="mt-1.5 flex gap-1.5">
            <button
              type="button"
              onClick={() => {
                setError(null);
                void start();
              }}
              className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
            >
              Retry
            </button>
            <button
              type="button"
              onClick={() => setError(null)}
              className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {connectionLost && !busy && (
        <div className="rounded-control border border-warn/25 bg-warn/[0.06] px-3 py-2">
          <p className="text-meta leading-snug text-warn">
            We lost the status connection. The render may still be running.
          </p>
          <button
            type="button"
            onClick={() => void fetchPreview()}
            className="btn btn-ghost mt-1.5 h-11 lg:h-8 px-2.5 text-meta"
          >
            Reconnect
          </button>
        </div>
      )}

      {busy && (
        <div aria-live="polite" className="rounded-control border border-line bg-card2/40 px-3 py-2">
          <p className="text-meta font-medium">
            {status === "queued" ? "Queued" : "Rendering"} · {day.objective}
          </p>
          <p className="mt-0.5 text-meta leading-snug text-muted">
            The server is assembling the teaser. You can leave and come back — this panel
            reconnects to the same job.
          </p>
          <div className="mt-2 space-y-1.5" aria-hidden>
            <div className="shimmer h-2.5 w-full rounded" />
            <div className="shimmer h-2.5 w-2/3 rounded" />
          </div>
        </div>
      )}

      {status === "ready" && preview?.videoUrl && (
        <div className="space-y-1.5">
          <div className="overflow-hidden rounded-panel border border-line bg-black">
            <video
              controls
              muted
              playsInline
              preload="metadata"
              poster={preview.posterUrl ?? undefined}
              src={preview.videoUrl}
              className="max-h-[70dvh] w-full object-contain"
            >
              Your browser cannot play this MP4. Use the download link.
            </video>
          </div>
          <p className="text-eyebrow leading-snug text-muted">
            {label}
            {preview.seconds ? ` · ${preview.seconds.toFixed(1)} s` : ""}
            {preview.width && preview.height ? ` · ${preview.width} × ${preview.height}` : ""}
          </p>
          <div className="flex flex-wrap items-center gap-1.5">
            <a
              href={preview.videoUrl}
              download
              className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
            >
              Download MP4
            </a>
            <button
              type="button"
              onClick={() => void start()}
              disabled={starting}
              className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
            >
              Render again
            </button>
          </div>
        </div>
      )}

      {status === "stale" && preview?.videoUrl && (
        <div className="space-y-1.5">
          <div className="rounded-control border border-warn/25 bg-warn/[0.06] px-3 py-2">
            <p className="text-meta leading-snug text-warn">
              Your scene or media changed. This is the last good preview.
            </p>
          </div>
          <div className="overflow-hidden rounded-panel border border-line bg-black">
            <video
              controls
              muted
              playsInline
              preload="metadata"
              poster={preview.posterUrl ?? undefined}
              src={preview.videoUrl}
              className="max-h-[70dvh] w-full object-contain"
            >
              Your browser cannot play this MP4.
            </video>
          </div>
          <p className="text-eyebrow text-muted">{label} · outdated</p>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => void start()}
              disabled={starting}
              className="btn btn-primary h-11 lg:h-8 px-3 text-meta"
            >
              Render updated preview
            </button>
            <a
              href={preview.videoUrl}
              download
              className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
            >
              Download MP4
            </a>
          </div>
        </div>
      )}

      {(status === "none" || status === "failed") && !busy && (
        <div className="rounded-control border border-line bg-card2/40 px-3 py-2.5">
          {status === "failed" && preview?.error ? (
            <p className="text-meta leading-snug text-warn">{preview.error}</p>
          ) : (
            <p className="text-meta leading-snug text-muted">
              We can build this preview from branded text cards — no photos or clips needed.
            </p>
          )}
          <button
            type="button"
            onClick={() => void start()}
            disabled={starting}
            className="btn btn-primary mt-2 h-11 lg:h-9 w-full px-3 text-meta"
          >
            {starting ? "Starting…" : "Render 5-second preview"}
          </button>
        </div>
      )}

      <p className="text-eyebrow leading-snug text-muted/80">
        Rendering starts only on request. Local time is {zoneCity(timeZone)}; nothing is posted.
      </p>
    </div>
  );
}

function statusText(status: PreviewStatus): string {
  switch (status) {
    case "none":
      return "Not rendered";
    case "queued":
      return "Queued";
    case "rendering":
      return "Rendering";
    case "ready":
      return "Ready";
    case "stale":
      return "Outdated";
    case "failed":
      return "Failed";
  }
}

function statusTone(status: PreviewStatus): "good" | "warn" | "bad" | "muted" | "accent" {
  if (status === "ready") return "good";
  if (status === "stale" || status === "rendering" || status === "queued") return "warn";
  if (status === "failed") return "bad";
  return "muted";
}

/**
 * A preview record carries the `previewId` the server assigned. The poll loop
 * only runs for a job id we started in this panel; a reloaded page that finds a
 * queued/rendering preview asks the preview route again on the normal refresh
 * rather than guessing a job id it was never given.
 */
function emptyPreview(): DayPreview {
  return {
    previewId: null,
    status: "queued",
    mode: null,
    label: null,
    width: null,
    height: null,
    fps: null,
    seconds: null,
    videoUrl: null,
    posterUrl: null,
    fingerprint: null,
    createdAt: null,
    cards: [],
    error: null,
  };
}
