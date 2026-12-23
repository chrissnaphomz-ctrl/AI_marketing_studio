"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { AgentPayload, SkillCampaign, SkillDay, SkillSlot } from "@/lib/types";
import { Alert, Disclosure, Panel, Skeleton } from "@/components/ui";
import {
  DayWorkspace,
  EmailSequencePreview,
  FormatIcon,
  PlatformMark,
} from "./SkillPreviews";

const POLL_MS = 2500;

/** `skill_campaign.schedule()` lays out a week; the placeholders match it from the first frame. */
const PLAN_DAYS = 7;

/**
 * The backend's stage words, in a reader's words. The run is minutes long, so what it
 * is doing right now is the only thing that separates "working" from "stuck".
 */
function stageLabel(stage: string | null): string {
  if (!stage) return "Starting";
  const text = stage.trim();
  const days = text.match(/^days (\d+) of (\d+)$/);
  if (days) return `Writing day ${days[1]} of ${days[2]}`;
  const qa = text.match(/^qa attempt (\d+)$/);
  if (qa) {
    return qa[1] === "1"
      ? "Checking every claim against your record"
      : `Fixing what the checks found (pass ${qa[1]})`;
  }
  const known: Record<string, string> = {
    context: "Reading your record and fixing the positioning",
    outline: "Choosing seven distinct ideas",
    checks: "Checking every claim against your record",
    "Reading the profile": "Reading your record",
    "Saved the plan": "Saved — generating the artwork",
  };
  if (known[text]) return known[text];
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function formatClock(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

/**
 * A clock, not an estimate: the run is minutes long either way, and a count that keeps
 * moving is what separates "working" from "stuck". It mounts with the running banner, so
 * it counts time on this screen — a reload restarts it rather than claiming a longer
 * wait than anyone saw.
 */
function Elapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const startedAt = Date.now();
    const id = window.setInterval(
      () => setSeconds(Math.round((Date.now() - startedAt) / 1000)),
      1000,
    );
    return () => window.clearInterval(id);
  }, []);
  return <>{formatClock(seconds)} elapsed</>;
}

/** A day as the stream carries it: exactly the stored shape, plus the repair marker. */
type DraftDay = SkillDay & { repaired?: boolean };

type JobResult = {
  stage?: string;
  progress?: number;
  context?: SkillCampaign["context"];
  outline?: SkillSlot[];
  draftDays?: DraftDay[];
  saved?: boolean;
} | null;

const FORMAT_LABEL: Record<string, string> = {
  reel: "Reel",
  carousel: "Carousel",
  story: "Story",
  static: "Static post",
  text: "Text post",
  email: "Email",
};

function formatDate(iso: string, options?: Intl.DateTimeFormatOptions): string {
  if (!iso) return "Date not set";
  const date = new Date(`${iso}T12:00:00`);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", options ?? { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function shortDate(iso: string): string {
  return formatDate(iso, { month: "short", day: "numeric" });
}

function titleCase(value: string): string {
  return value.replace(/[-_]/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function completionKey(campaign: SkillCampaign): string {
  return `ams-skill-progress:${campaign.campaign.id}:${campaign.campaign.generatedAt}`;
}

function readCompleted(campaign: SkillCampaign): Set<number> {
  if (typeof window === "undefined") return new Set();
  try {
    const stored = JSON.parse(window.localStorage.getItem(completionKey(campaign)) ?? "[]") as number[];
    return new Set(stored.filter((day) => campaign.days.some((item) => item.day === day)));
  } catch {
    return new Set();
  }
}

function CampaignHeader({
  campaign,
  completed,
  running,
  onBuild,
  agentId,
}: {
  campaign: SkillCampaign;
  completed: Set<number>;
  running: boolean;
  onBuild: () => void;
  agentId: string;
}) {
  const total = campaign.days.length;
  const percent = total ? Math.round((completed.size / total) * 100) : 0;
  const name = `${campaign.campaign.area || campaign.campaign.agentName} ${titleCase(campaign.campaign.objective)} Sprint`;
  return (
    <header className="border-b border-line/70 px-4 py-4 sm:px-6 sm:py-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-eyebrow font-medium tracking-[0.14em] text-accentsoft uppercase">Seven-day campaign</p>
          <h2 className="mt-1 text-title font-semibold tracking-tight">{name}</h2>
          <p className="mt-2 text-meta text-muted">
            {formatDate(campaign.campaign.startDate)} – {formatDate(campaign.campaign.endDate)}
            {campaign.mediaGeneration && (
              <> · {campaign.mediaGeneration.generated}/{campaign.mediaGeneration.attempted} visuals ready</>
            )}
          </p>
        </div>
        <div className="flex min-w-0 flex-wrap gap-2">
          <a className="btn btn-primary h-11 px-3 text-meta lg:h-9" href={api.skillCampaignKitUrl(agentId)}>
            <DownloadIcon /> Download campaign kit
          </a>
          <a className="btn btn-ghost h-11 px-3 text-meta lg:h-9" href={api.skillCampaignExportUrl(agentId)} target="_blank" rel="noreferrer">
            Print view
          </a>
          <a className="btn btn-ghost h-11 px-3 text-meta lg:h-9" href={api.skillCampaignPromptPackUrl(agentId)}>
            AI prompt pack
          </a>
          <button type="button" className="btn btn-ghost h-11 px-3 text-meta lg:h-9" disabled={running} onClick={onBuild}>
            <RefreshIcon /> {running ? "Building…" : "Rebuild"}
          </button>
        </div>
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="h-1.5 min-w-[180px] flex-1 overflow-hidden rounded-full bg-line/70" aria-label={`${percent}% complete`}>
          <div className="h-full rounded-full bg-good transition-[width]" style={{ width: `${percent}%` }} />
        </div>
        <p className="shrink-0 text-meta font-medium tabular-nums">
          {completed.size} of {total} days complete <span className="text-muted">· {percent}%</span>
        </p>
      </div>
    </header>
  );
}

function WeekCalendar({
  days,
  selectedDay,
  completed,
  onSelect,
}: {
  days: SkillDay[];
  selectedDay: number;
  completed: Set<number>;
  onSelect: (day: number) => void;
}) {
  return (
    <nav
      aria-label="Campaign days"
      className="sticky top-[calc(var(--header-h)-1px)] z-20 border-b border-line bg-card/95 px-3 py-2 backdrop-blur sm:px-5"
    >
      <div role="tablist" aria-label="Seven-day campaign calendar" className="scroll-x flex gap-1 pb-1 lg:grid lg:grid-cols-7 lg:overflow-visible lg:[mask-image:none]">
        {days.map((day) => {
          const selected = day.day === selectedDay;
          const done = completed.has(day.day);
          return (
            <button
              key={day.day}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={`skill-day-${day.day}`}
              onClick={() => onSelect(day.day)}
              className={`group min-h-[74px] min-w-[116px] rounded-control border px-3 py-2 text-left transition-colors lg:min-w-0 ${
                selected
                  ? "border-accentsoft/55 bg-accent/15"
                  : "border-transparent hover:border-line hover:bg-card2/60"
              }`}
            >
              <span className="flex items-center justify-between gap-2">
                <span className={`text-eyebrow font-medium tracking-[0.1em] uppercase ${selected ? "text-accentsoft" : "text-muted"}`}>
                  {day.weekday?.slice(0, 3) || `Day ${day.day}`}
                </span>
                {done ? <span className="flex h-4 w-4 items-center justify-center rounded-full bg-good text-[10px] font-bold text-background">✓</span> : <FormatIcon format={day.format} className={selected ? "text-accentsoft" : "text-muted"} />}
              </span>
              <span className="mt-1 block text-meta font-semibold">{shortDate(day.date)}</span>
              <span className="mt-0.5 block truncate text-eyebrow text-muted">{FORMAT_LABEL[day.format] ?? titleCase(day.format)}</span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}

function DaySummary({
  day,
  completed,
  onToggleComplete,
}: {
  day: SkillDay;
  completed: boolean;
  onToggleComplete: () => void;
}) {
  return (
    <section id={`skill-day-${day.day}`} aria-labelledby={`skill-day-${day.day}-title`} className="border-b border-line/70 px-4 py-5 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-meta text-muted">
            <span className="font-mono">Day {day.day}</span>
            <span aria-hidden>·</span>
            <span>{day.weekday}, {formatDate(day.date, { month: "long", day: "numeric" })}</span>
          </div>
          <h3 id={`skill-day-${day.day}-title`} className="mt-2 max-w-[44ch] text-2xl leading-tight font-semibold tracking-tight">
            {day.concept}
          </h3>
          <p className="mt-2 max-w-[72ch] text-body leading-relaxed text-muted">{day.objective}</p>
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-meta text-muted">
            <span className="inline-flex items-center gap-1.5 text-foreground/85"><FormatIcon format={day.format} />{FORMAT_LABEL[day.format] ?? titleCase(day.format)}</span>
            <span className="inline-flex items-center gap-1.5"><ClockIcon />{day.minutes} min prep</span>
            <span className="flex flex-wrap items-center gap-1.5">
              {day.placements.map((placement, index) => <PlatformMark key={`${placement.channel}-${index}`} channel={placement.channel} />)}
            </span>
          </div>
        </div>
        <button
          type="button"
          onClick={onToggleComplete}
          aria-pressed={completed}
          className={`btn h-11 shrink-0 px-4 text-meta lg:h-9 ${completed ? "border border-good/35 bg-good/10 text-good" : "btn-primary"}`}
        >
          {completed ? "✓ Completed" : "Mark complete"}
        </button>
      </div>
    </section>
  );
}

function GenerationDetails({ campaign }: { campaign: SkillCampaign }) {
  const qa = campaign.qa;
  const media = campaign.mediaGeneration;
  const attempts = qa.attempts?.length ?? 0;
  const regenerated = qa.regenerated?.length ?? 0;
  return (
    <Disclosure summary="Generation details" meta={qa.passed ? "quality gates passed" : "review needed"}>
      <div className="grid gap-5 text-meta md:grid-cols-2">
        <div>
          <p className="font-medium">Quality review</p>
          <ul className="mt-2 space-y-1 text-muted">
            <li>{qa.passed ? "All schema, fact, variety, and copy checks passed." : "One or more checks were not confirmed."}</li>
            <li>{attempts || 1} validation attempt{(attempts || 1) === 1 ? "" : "s"}</li>
            <li>{regenerated} day{regenerated === 1 ? "" : "s"} regenerated</li>
            {qa.reviewedBy && <li>Copy review: {qa.reviewedBy}</li>}
            {qa.reviewError && <li className="text-warn">Review note: {qa.reviewError}</li>}
            {media && (
              <li className={media.failures.length ? "text-warn" : "text-good"}>
                Visuals: {media.generated}/{media.attempted} generated automatically with {media.model}
              </li>
            )}
          </ul>
        </div>
        <div>
          <p className="font-medium">Skills and provenance</p>
          <ul className="mt-2 space-y-1 text-muted">
            {campaign.roster.roster.map((item, index) => <li key={`${item.skill}-${index}`}><span className="text-foreground/75">{item.skill}</span> · {item.stage} · {item.reason}</li>)}
            {campaign.roster.skipped.map((item, index) => <li key={`skip-${item.skill}-${index}`}>Skipped {item.skill} · {item.reason}</li>)}
          </ul>
        </div>
      </div>
      {qa.attempts?.some((item) => item.failingDays.length > 0) && (
        <div className="mt-4 border-t border-line pt-4">
          <p className="font-medium">Repair log</p>
          <ul className="mt-2 space-y-1 text-muted">{qa.attempts.map((item) => <li key={item.attempt}>Attempt {item.attempt}: {item.failingDays.length ? `repaired days ${item.failingDays.join(", ")}` : "clean"}</li>)}</ul>
        </div>
      )}
      {media?.failures.length ? (
        <div className="mt-4 border-t border-line pt-4">
          <p className="font-medium text-warn">Visuals to retry</p>
          <ul className="mt-2 space-y-1 text-meta text-muted">
            {media.failures.map((item) => (
              <li key={`${item.day}-${item.pieceId}`}>
                Day {item.day}, {item.pieceId}: {item.error}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="mt-4 border-t border-line pt-4">
        <p className="font-medium">Full quality log</p>
        <div className="mt-2 grid gap-3 text-muted md:grid-cols-2">
          {[
            ["Context", qa.contextAttempts],
            ["Outline", qa.outlineAttempts],
            ["Email sequence", qa.sequenceAttempts],
            ["Playbooks", qa.playbookAttempts],
          ].map(([label, entries]) => {
            const attemptsList = entries as { attempt: number; issues: string[] }[] | undefined;
            return <div key={label as string}><p className="text-foreground/75">{label as string}</p>{attemptsList?.length ? <ul className="mt-1 space-y-1">{attemptsList.map((item) => <li key={item.attempt}>Attempt {item.attempt}: {item.issues.length ? item.issues.join("; ") : "clean"}</li>)}</ul> : <p className="mt-1">No repair attempts recorded.</p>}</div>;
          })}
          {qa.issues?.length ? <div><p className="text-foreground/75">Final issues</p><p className="mt-1">{qa.issues.join("; ")}</p></div> : null}
          {qa.model && <div><p className="text-foreground/75">Model</p><p className="mt-1">{qa.model}</p></div>}
        </div>
      </div>
    </Disclosure>
  );
}

export function SkillPlan({
  agent,
  autoBuild = 0,
  waiting = null,
}: {
  agent: AgentPayload;
  /** Bumped once the agent's record is complete, so the week starts without a click. */
  autoBuild?: number;
  /** Set while the record is still being pulled; the build waits for it. */
  waiting?: string | null;
}) {
  const [campaign, setCampaign] = useState<SkillCampaign | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [selectedDay, setSelectedDay] = useState(1);
  const [completed, setCompleted] = useState<Set<number>>(new Set());
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [saved, setSaved] = useState(false);
  const [draftContext, setDraftContext] = useState<SkillCampaign["context"] | null>(null);
  const [draftSlots, setDraftSlots] = useState<SkillSlot[]>([]);
  const [draftDays, setDraftDays] = useState<DraftDay[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [failure, setFailure] = useState<SkillCampaign["qa"] | null>(null);
  const [imageBusy, setImageBusy] = useState<{ day: number; pieceId: string } | null>(null);
  const [automaticImages, setAutomaticImages] = useState(false);
  const [imageStage, setImageStage] = useState<string | null>(null);
  const [imageError, setImageError] = useState<string | null>(null);
  const active = useRef(true);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const imageTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const imageSource = useRef<EventSource | null>(null);
  const imageIdle = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autoImageCampaign = useRef<string | null>(null);
  const source = useRef<EventSource | null>(null);
  const idle = useRef<ReturnType<typeof setTimeout> | null>(null);

  const apply = useCallback((data: Awaited<ReturnType<typeof api.skillCampaign>>) => {
    const nextCampaign = data.campaign;
    setCampaign(nextCampaign);
    if (nextCampaign?.days.length) {
      setCompleted(readCompleted(nextCampaign));
      setSelectedDay((current) => nextCampaign.days.some((day) => day.day === current) ? current : nextCampaign.days[0].day);
    }
  }, []);

  const closeStream = useCallback(() => {
    source.current?.close();
    source.current = null;
    if (idle.current) {
      clearTimeout(idle.current);
      idle.current = null;
    }
  }, []);

  const closeImageStream = useCallback(() => {
    imageSource.current?.close();
    imageSource.current = null;
    if (imageIdle.current) {
      clearTimeout(imageIdle.current);
      imageIdle.current = null;
    }
  }, []);

  const resetDraft = useCallback(() => {
    setProgress(0);
    setDraftContext(null);
    setDraftSlots([]);
    setDraftDays([]);
  }, []);

  /** The stored plan is the only thing the rest of the page reads once it exists. */
  const refreshStored = useCallback(async () => {
    try {
      const data = await api.skillCampaign(agent.id);
      if (active.current) {
        apply(data);
        resetDraft();
      }
    } catch (exc) {
      if (active.current) setError(exc instanceof Error ? exc.message : String(exc));
    }
  }, [agent.id, apply, resetDraft]);

  /** Fallback when the event stream cannot be used: the job row carries the same draft. */
  const poll = useCallback((jobId: string) => {
    if (timer.current) return;   // one poller per run, however it was started
    let savedSeen = false;
    async function tick() {
      timer.current = null;
      try {
        const job = await api.job(jobId);
        if (!active.current) return;
        const result = (job.result ?? null) as JobResult;
        if (job.status === "failed") {
          setRunning(false);
          setStage(null);
          setSaved(false);
          closeStream();
          setError(job.error || "The plan did not pass its checks. Nothing was saved.");
          setFailure((job.result as { report?: SkillCampaign["qa"] } | null)?.report ?? null);
          return;
        }
        if (result?.stage) setStage(result.stage);
        if (typeof result?.progress === "number") setProgress(result.progress);
        if (result?.saved && !savedSeen) {
          // The plan is stored; artwork keeps generating, so read the stored plan once and
          // keep polling until the job says `done`.
          savedSeen = true;
          setSaved(true);
          await refreshStored();
        }
        if (result?.context) setDraftContext(result.context);
        if (result?.outline?.length) setDraftSlots(result.outline);
        if (result?.draftDays?.length) {
          setDraftDays([...result.draftDays].sort((a, b) => a.day - b.day));
        }
        if (job.status === "done") {
          setRunning(false);
          setStage(null);
          setSaved(false);
          setFailure(null);
          closeStream();
          await refreshStored();
          return;
        }
        timer.current = setTimeout(tick, POLL_MS);
      } catch (exc) {
        if (!active.current) return;
        setRunning(false);
        setError(exc instanceof Error ? exc.message : String(exc));
      }
    }
    void tick();
  }, [closeStream, refreshStored]);

  /**
   * Watch a run. Events arrive one day at a time, so the week appears as it is written;
   * the plan itself is only read from storage after `saved`. If the stream cannot be
   * forwarded (or is interrupted), polling the same job row keeps the view current.
   */
  const watch = useCallback((jobId: string) => {
    setRunning(true);
    if (typeof window === "undefined" || typeof window.EventSource !== "function") {
      poll(jobId);
      return;
    }
    closeStream();
    const events = new EventSource(api.skillCampaignStreamUrl(agent.id, jobId));
    source.current = events;
    /** Any frame proves the transport works; cancels a pending fallback and re-arms it. */
    const touched = () => {
      if (idle.current) {
        clearTimeout(idle.current);
        idle.current = null;
      }
    };
    const on = <T,>(name: string, handler: (data: T) => void) => {
      events.addEventListener(name, (event) => {
        touched();
        try {
          handler(JSON.parse((event as MessageEvent<string>).data) as T);
        } catch {
          // One unreadable frame should not end the run; the terminal events still arrive.
        }
      });
    };
    on<{ stage: string; progress?: number }>("stage", ({ stage: label, progress: value }) => {
      setStage(label);
      if (typeof value === "number") setProgress(value);
      // Artwork completes one piece at a time after `saved`; keep the header's count live.
      if (label.startsWith("Creating campaign visuals")) void refreshStored();
    });
    on<{ context: SkillCampaign["context"] }>("context", ({ context }) => setDraftContext(context));
    on<{ slots: SkillSlot[] }>("outline", ({ slots }) => setDraftSlots(slots));
    on<{ day: SkillDay; repaired?: boolean }>("day", ({ day, repaired }) => {
      setDraftDays((current) => [
        ...current.filter((item) => item.day !== day.day),
        { ...day, repaired: Boolean(repaired) },
      ].sort((a, b) => a.day - b.day));
    });
    // `saved` arrives before the artwork does, so the finished copy can be read while
    // GPT Image keeps working. `done` follows once every visual has settled.
    on("saved", () => {
      setSaved(true);
      void refreshStored();
    });
    on<{ passed?: boolean }>("done", () => {
      closeStream();
      setRunning(false);
      setStage(null);
      setSaved(false);
      setFailure(null);
      void refreshStored();
    });
    on<{ error?: string; report?: SkillCampaign["qa"] }>("failed", ({ error: message, report }) => {
      closeStream();
      setRunning(false);
      setStage(null);
      setSaved(false);
      setError(message || "The plan did not pass its checks. Nothing was saved.");
      setFailure(report ?? null);
    });
    // The server ends each connection after half a minute (a run outlives it) and the
    // browser reconnects on its own, so an error is not proof the stream is unusable.
    // Only a stretch with no frames at all falls back to polling the job row.
    events.onerror = () => {
      if (!active.current) return;
      touched();
      idle.current = setTimeout(() => {
        idle.current = null;
        closeStream();
        if (active.current) poll(jobId);
      }, 12000);
    };
  }, [agent.id, closeStream, poll, refreshStored]);

  const watchImage = useCallback((jobId: string, day?: number, pieceId?: string) => {
    const automatic = !(day && pieceId);
    setAutomaticImages(automatic);
    setImageBusy(day && pieceId ? { day, pieceId } : null);
    setImageError(null);
    const settle = async (job: Awaited<ReturnType<typeof api.job>>) => {
      if (!active.current) return;
      if (job.status === "failed") {
        closeImageStream();
        setImageBusy(null);
        setAutomaticImages(false);
        setImageStage(null);
        setImageError(job.error || "The campaign visuals could not be generated.");
        return;
      }
      if (job.status === "done") {
        closeImageStream();
        setImageBusy(null);
        setAutomaticImages(false);
        setImageStage(null);
        await refreshStored();
        return;
      }
      setImageStage(job.result?.stage ?? "Generating artwork");
      if (automatic && job.result?.stage?.startsWith("Creating campaign visuals")) {
        await refreshStored();
      }
    };
    const poll = () => {
      if (imageTimer.current) return;
      async function tick() {
        imageTimer.current = null;
        try {
          const job = await api.job(jobId);
          await settle(job);
          if (job.status !== "done" && job.status !== "failed" && active.current) {
            imageTimer.current = setTimeout(tick, POLL_MS);
          }
        } catch (exc) {
          if (!active.current) return;
          setImageBusy(null);
          setAutomaticImages(false);
          setImageStage(null);
          setImageError(exc instanceof Error ? exc.message : String(exc));
        }
      }
      void tick();
    };
    if (typeof window.EventSource !== "function") {
      poll();
      return;
    }
    closeImageStream();
    const events = new EventSource(api.jobStreamUrl(jobId));
    imageSource.current = events;
    let received = false;
    events.addEventListener("job", (event) => {
      received = true;
      if (imageIdle.current) clearTimeout(imageIdle.current);
      imageIdle.current = null;
      try {
        void settle(JSON.parse((event as MessageEvent<string>).data));
      } catch {
        // The next durable job frame contains the complete state.
      }
    });
    imageIdle.current = setTimeout(() => {
      if (!received) {
        events.close();
        imageSource.current = null;
        poll();
      }
    }, 10000);
  }, [closeImageStream, refreshStored]);

  useEffect(() => {
    active.current = true;
    async function load() {
      try {
        const data = await api.skillCampaign(agent.id);
        if (!active.current) return;
        apply(data);
        if (data.jobId) watch(data.jobId);
        if (data.imageJobId) {
          if (!data.imageDay || !data.imagePieceId) {
            autoImageCampaign.current = data.campaign?.campaign.id ?? null;
          }
          watchImage(data.imageJobId, data.imageDay ?? undefined, data.imagePieceId ?? undefined);
        }
      } catch (exc) {
        if (active.current) setError(exc instanceof Error ? exc.message : String(exc));
      } finally {
        if (active.current) setLoaded(true);
      }
    }
    void load();
    return () => {
      active.current = false;
      closeStream();
      closeImageStream();
      if (timer.current) clearTimeout(timer.current);
      if (imageTimer.current) clearTimeout(imageTimer.current);
    };
  }, [agent.id, apply, closeImageStream, closeStream, watch, watchImage]);

  function toggleComplete(day: number) {
    if (!campaign) return;
    setCompleted((current) => {
      const next = new Set(current);
      if (next.has(day)) next.delete(day);
      else next.add(day);
      window.localStorage.setItem(completionKey(campaign), JSON.stringify([...next]));
      return next;
    });
  }

  async function build(refresh: boolean) {
    setError(null);
    setFailure(null);
    setRunning(true);
    setStage("Starting");
    resetDraft();
    try {
      const result = await api.makeSkillCampaign(agent.id, { refresh });
      if ("jobId" in result && result.jobId) watch(result.jobId);
      else if ("campaign" in result) {
        setCampaign(result.campaign);
        setCompleted(readCompleted(result.campaign));
        if (result.campaign.days.length) setSelectedDay(result.campaign.days[0].day);
        setRunning(false);
        setStage(null);
      }
    } catch (exc) {
      setRunning(false);
      setStage(null);
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  async function generateImage(day: number, pieceId: string, refresh: boolean) {
    setImageError(null);
    setImageStage("Starting GPT Image");
    setImageBusy({ day, pieceId });
    try {
      const result = await api.makeSkillCampaignImage(agent.id, day, {
        pieceId,
        refresh,
        quality: "medium",
      });
      if ("jobId" in result && result.jobId) {
        watchImage(result.jobId, day, pieceId);
      } else if ("campaign" in result) {
        setCampaign(result.campaign);
        setImageBusy(null);
        setImageStage(null);
      }
    } catch (exc) {
      setImageBusy(null);
      setImageStage(null);
      setImageError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  // A profile whose record has just been completed gets its first week without another
  // click: the profile page bumps `autoBuild` once the pull finishes. A stored plan is
  // never replaced this way — a rebuild is the Rebuild button, because it spends another
  // dozen model calls.
  const autoBuilt = useRef(0);
  useEffect(() => {
    if (!loaded || !autoBuild || campaign || running) return;
    if (autoBuilt.current === autoBuild) return;
    autoBuilt.current = autoBuild;
    // Starting the build sets state, so it leaves the effect body rather than rendering
    // twice inside the commit.
    queueMicrotask(() => void build(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the token, not on build's identity
  }, [autoBuild, campaign, loaded, running]);

  // Opening any saved plan automatically fills every missing non-reel slot.
  // The endpoint is idempotent, and the campaign id guard prevents rerenders
  // from starting the same paid batch twice.
  useEffect(() => {
    if (!campaign || running || automaticImages || imageBusy) return;
    const media = campaign.mediaGeneration;
    if (media?.status === "ready" && media.generated >= media.attempted) return;
    const campaignId = campaign.campaign.id;
    if (autoImageCampaign.current === campaignId) return;
    autoImageCampaign.current = campaignId;
    setAutomaticImages(true);
    setImageStage("Queuing every missing visual with GPT Image");
    setImageError(null);
    api.makeSkillCampaignImages(agent.id, { quality: "medium" })
      .then((result) => {
        if (!active.current) return;
        if ("jobId" in result && result.jobId) {
          watchImage(result.jobId);
        } else if ("campaign" in result) {
          setCampaign(result.campaign);
          setAutomaticImages(false);
          setImageStage(null);
        }
      })
      .catch((exc) => {
        if (!active.current) return;
        setAutomaticImages(false);
        setImageStage(null);
        setImageError(exc instanceof Error ? exc.message : String(exc));
      });
  }, [agent.id, automaticImages, campaign, imageBusy, running, watchImage]);

  /**
   * The draft week as a grid that exists before any of it does: seven numbered cells
   * from the first frame, each one filling in when its outline slot arrives and again
   * when its copy does. Someone who has just started a run sees the shape of what is
   * coming instead of a spinner with no end.
   */
  const draftTimeline = useMemo(() => {
    const written = new Map(draftDays.map((day) => [day.day, day]));
    const slots = new Map(draftSlots.map((slot) => [slot.day, slot]));
    const numbers = new Set<number>(
      Array.from({ length: PLAN_DAYS }, (_, index) => index + 1),
    );
    for (const number of written.keys()) numbers.add(number);
    for (const number of slots.keys()) numbers.add(number);
    return [...numbers].sort((a, b) => a - b).map((number) => ({
      number,
      slot: slots.get(number) ?? null,
      written: written.get(number) ?? null,
    }));
  }, [draftDays, draftSlots]);

  const activeDay = useMemo(() => campaign?.days.find((day) => day.day === selectedDay) ?? campaign?.days[0], [campaign, selectedDay]);
  const stageFailures = [
    { label: "Context", attempts: failure?.contextAttempts },
    { label: "Outline", attempts: failure?.outlineAttempts },
    { label: "Email sequence", attempts: failure?.sequenceAttempts },
    { label: "Playbooks", attempts: failure?.playbookAttempts },
  ].flatMap(({ label, attempts }) => (attempts ?? []).map((attempt) => ({ label, ...attempt })));

  return (
    <Panel id="skill-plan">
      {!campaign && (
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-line/70 px-4 py-4 sm:px-6">
          <div><p className="text-eyebrow tracking-[0.14em] text-accentsoft uppercase">Marketing studio</p><h2 className="mt-1 text-heading font-semibold">Seven-day campaign</h2><p className="mt-1 max-w-[58ch] text-meta text-muted">A focused publishing plan built from your profile, proof points, and campaign skills.</p></div>
          {waiting && !running ? (
            <p className="max-w-[30ch] text-right text-meta leading-snug text-muted" role="status" aria-live="polite">
              The week starts by itself once your record is complete.
            </p>
          ) : (
            // Until the stored plan has been read, neither answer is known yet: saying
            // "Build the plan" over a profile that has one invites a second build.
            <button type="button" className="btn btn-primary h-11 px-4 text-meta" disabled={running || !loaded} onClick={() => void build(false)}>
              {!loaded ? "Loading…" : running ? "Building…" : "Build the plan"}
            </button>
          )}
        </div>
      )}

      {campaign && <CampaignHeader campaign={campaign} completed={completed} running={running || automaticImages} onBuild={() => void build(true)} agentId={agent.id} />}

      {campaign && automaticImages && (
        <div className="border-b border-line/70 px-4 py-3 sm:px-6" role="status" aria-live="polite">
          <p className="text-meta font-medium text-accentsoft">
            {imageStage ?? "Generating all missing campaign visuals with GPT Image…"}
          </p>
          <p className="mt-1 text-eyebrow text-muted">Each finished visual appears here automatically.</p>
        </div>
      )}

      {error && <div className="px-4 py-3 sm:px-6"><Alert tone="bad">{error}</Alert></div>}

      {failure && (
        <div className="px-4 pb-3 sm:px-6"><Disclosure summary="What the quality gates rejected" meta="nothing was saved"><ul className="space-y-1 text-meta">{stageFailures.map((attempt) => <li key={`${attempt.label}-${attempt.attempt}`}><span className="font-medium">{attempt.label}, attempt {attempt.attempt}:</span> {attempt.issues.join("; ")}</li>)}{(failure.attempts ?? []).map((attempt) => <li key={attempt.attempt}><span className="font-medium">Attempt {attempt.attempt}:</span> {attempt.failingDays.length ? `days ${attempt.failingDays.join(", ")}` : "clean"}</li>)}</ul></Disclosure></div>
      )}

      {running && (
        <div className="border-b border-line/70" role="status" aria-live="polite">
          <div className="px-4 py-3 sm:px-6">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-meta">
              <span className="font-medium">
                {saved ? "Plan passed the gates — generating artwork" : stageLabel(stage)}
              </span>
              <span className="text-muted tabular-nums">
                {!saved && draftDays.length > 0 && (
                  <>{draftDays.length} of {draftSlots.length || PLAN_DAYS} days written · </>
                )}
                <Elapsed />
              </span>
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-line/50" aria-hidden="true">
              <div
                className="h-full rounded-full bg-accentsoft/70 transition-[width] duration-500"
                style={{ width: `${Math.round(Math.min(Math.max(progress, 0.02), 1) * 100)}%` }}
              />
            </div>
          </div>
          {!saved && (
            <div className="px-4 pb-4 sm:px-6">
              {draftContext?.positioning && (
                <p className="mb-3 max-w-[72ch] text-eyebrow leading-relaxed text-muted">
                  <span className="font-medium text-foreground/70">Positioning:</span> {draftContext.positioning}
                </p>
              )}
              <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {draftTimeline.map(({ number, slot, written }) =>
                  written ? (
                    <li key={`draft-${number}`} className="rounded-control border border-accentsoft/35 bg-accent/10 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-eyebrow text-muted">
                        <span className="font-medium tracking-[0.1em] uppercase">Day {number}{written.weekday ? ` · ${written.weekday.slice(0, 3)}` : ""}</span>
                        <span className="inline-flex items-center gap-1.5">
                          <FormatIcon format={written.format} />
                          {FORMAT_LABEL[written.format] ?? titleCase(written.format)}
                          {written.repaired ? " · revised" : ""}
                        </span>
                      </div>
                      <p className="mt-1.5 text-meta font-semibold">{written.concept}</p>
                      {written.objective && <p className="mt-1 text-eyebrow leading-relaxed text-muted">{written.objective}</p>}
                      {written.placements?.[0]?.caption && (
                        <p className="mt-2 line-clamp-3 border-t border-line/60 pt-2 text-eyebrow leading-relaxed text-muted">{written.placements[0].caption}</p>
                      )}
                    </li>
                  ) : slot ? (
                    <li key={`pending-${number}`} className="rounded-control border border-dashed border-line/80 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-eyebrow text-muted">
                        <span className="font-medium tracking-[0.1em] uppercase">Day {number}</span>
                        <span>{FORMAT_LABEL[slot.format] ?? titleCase(slot.format)}</span>
                      </div>
                      <p className="mt-1.5 text-meta text-muted/80">{slot.concept}</p>
                      <p className="mt-1 animate-pulse text-eyebrow text-muted">Writing…</p>
                    </li>
                  ) : (
                    // Before the outline arrives there is no concept to name, so the cell
                    // holds the day number and says it is waiting rather than sitting blank.
                    <li key={`queued-${number}`} className="rounded-control border border-dashed border-line/60 p-3">
                      <div className="flex items-center justify-between gap-2 text-eyebrow text-muted">
                        <span className="font-medium tracking-[0.1em] uppercase">Day {number}</span>
                        <span className="text-muted/70">Queued</span>
                      </div>
                      <div className="mt-2 space-y-1.5">
                        <Skeleton className="h-2.5 w-3/4" />
                        <Skeleton className="h-2.5 w-1/2" />
                      </div>
                    </li>
                  ),
                )}
              </ol>
              <p className="mt-3 text-eyebrow text-muted">
                Draft — the plan is saved only after its quality gates pass.
              </p>
            </div>
          )}
        </div>
      )}

      {!running && !campaign && !error && loaded && <p className="px-4 py-5 text-meta leading-relaxed text-muted sm:px-6">No seven-day plan yet. Building one checks every factual claim against the saved record and only saves the campaign after its quality gates pass.</p>}

      {!running && !campaign && !error && !loaded && (
        <div className="space-y-2 px-4 py-5 sm:px-6">
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
          <Skeleton className="h-3 w-3/5" />
        </div>
      )}

      {campaign && activeDay && (
        <>
          <WeekCalendar days={campaign.days} selectedDay={activeDay.day} completed={completed} onSelect={setSelectedDay} />
          <DaySummary day={activeDay} completed={completed.has(activeDay.day)} onToggleComplete={() => toggleComplete(activeDay.day)} />
          <DayWorkspace
            key={activeDay.day}
            day={activeDay}
            campaign={campaign}
            agent={agent}
            imageBusy={imageBusy}
            automaticImages={automaticImages}
            imageStage={imageStage}
            imageError={imageError}
            onGenerateImage={generateImage}
          />

          <div className="space-y-4 border-t border-line px-4 py-5 sm:px-6">
            {campaign.sequences.map((sequence, index) => (
              <Disclosure key={`${sequence.name}-${index}`} summary={`Email sequence (${sequence.emails.length})`} meta={sequence.name}>
                <p className="text-meta text-muted">{sequence.trigger}{sequence.goal ? ` · ${sequence.goal}` : ""}</p>
                <EmailSequencePreview sequence={sequence} />
              </Disclosure>
            ))}

            {campaign.playbooks.playbooks.length > 0 && (
              <Disclosure summary="Publishing playbooks" meta={campaign.playbooks.playbooks.map((item) => item.channel).join(", ")}>
                <div className="grid gap-4 md:grid-cols-2">{campaign.playbooks.playbooks.map((book) => <article key={book.channel} className="rounded-control border border-line/70 p-3"><div className="flex items-center gap-2"><PlatformMark channel={book.channel} /><div><p className="text-meta font-medium">{titleCase(book.channel)}</p><p className="text-eyebrow text-muted">{book.account} · {book.cadence}</p></div></div><p className="mt-3 text-eyebrow text-muted">Formats: {book.formats.join(", ")}</p><ul className="mt-2 list-disc space-y-1 pl-4 text-meta text-muted">{book.rules.map((rule, index) => <li key={index}>{rule}</li>)}</ul>{book.firstWeek.length > 0 && <p className="mt-3 text-meta leading-relaxed text-muted"><span className="font-medium text-foreground/70">First week:</span> {book.firstWeek.join("; ")}</p>}{book.limits && <p className="mt-2 text-eyebrow text-muted">Limits: {Object.entries(book.limits).map(([key, value]) => `${key} ${value}`).join(" · ")}</p>}{book.avoid.length > 0 && <p className="mt-3 border-t border-line/70 pt-3 text-eyebrow leading-relaxed text-muted"><span className="font-medium text-foreground/70">Avoid:</span> {book.avoid.join("; ")}</p>}</article>)}</div>
                {campaign.playbooks.weeklyRoutine?.length ? <div className="mt-4"><p className="text-meta font-medium">Weekly routine</p><ul className="mt-2 list-disc space-y-1 pl-4 text-meta text-muted">{campaign.playbooks.weeklyRoutine.map((item, index) => <li key={index}>{item}</li>)}</ul></div> : null}
              </Disclosure>
            )}

            <Disclosure summary="Campaign direction" meta={campaign.context.offer?.name || campaign.campaign.objective}>
              <div className="grid gap-4 text-meta md:grid-cols-2"><div><p className="font-medium">Audience</p><p className="mt-1 leading-relaxed text-muted">{campaign.context.audience}</p></div><div><p className="font-medium">Positioning</p><p className="mt-1 leading-relaxed text-muted">{campaign.context.positioning}</p></div>{campaign.context.offer?.name && <div><p className="font-medium">Offer</p><p className="mt-1 leading-relaxed text-muted">{campaign.context.offer.name}{campaign.context.offer.deliverable ? ` — ${campaign.context.offer.deliverable}` : ""}</p></div>}<div><p className="font-medium">Voice</p><p className="mt-1 leading-relaxed text-muted">{campaign.context.voice.join(", ")}</p></div><div><p className="font-medium">Proof points</p><ul className="mt-1 list-disc space-y-1 pl-4 text-muted">{campaign.context.proofPoints.map((item, index) => <li key={index}>{item}</li>)}</ul></div><div><p className="font-medium">Claims to avoid</p><ul className="mt-1 list-disc space-y-1 pl-4 text-muted">{campaign.context.bannedClaims.map((item, index) => <li key={index}>{item}</li>)}</ul></div><div><p className="font-medium">Schedule</p><p className="mt-1 leading-relaxed text-muted">{campaign.campaign.postingDays} posting days · {campaign.campaign.totalMinutes} total minutes · {campaign.campaign.timeZone}</p><p className="mt-1 text-muted">Channels: {campaign.campaign.channels.join(", ")}</p>{campaign.campaign.restDays.length > 0 && <p className="mt-1 text-muted">Rest days: {campaign.campaign.restDays.map((item) => `${item.date} (${item.reason})`).join("; ")}</p>}</div></div>
              <Disclosure summary="Campaign outline" meta={`${campaign.outline.length} slots`}><ol className="space-y-2 text-meta text-muted">{campaign.outline.map((slot) => <li key={slot.day}><span className="font-medium text-foreground/75">Day {slot.day}: {slot.concept}</span><br />{slot.format} · {slot.objective} · CTA: {slot.cta}{slot.properties?.length ? ` · ${slot.properties.join(", ")}` : ""}</li>)}</ol></Disclosure>
            </Disclosure>

            <GenerationDetails campaign={campaign} />
            <p className="text-eyebrow text-muted">Completion is saved on this device. Generated campaign content remains unchanged.</p>
          </div>
        </>
      )}
    </Panel>
  );
}

function DownloadIcon() {
  return <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M10 2v10m0 0 3.5-3.5M10 12 6.5 8.5M3 13.5V17h14v-3.5" /></svg>;
}

function RefreshIcon() {
  return <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M16 6V2.5l-1.8 1.8A7 7 0 1 0 16.5 12" /></svg>;
}

function ClockIcon() {
  return <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><circle cx="10" cy="10" r="7" /><path d="M10 6v4l2.5 1.5" /></svg>;
}
