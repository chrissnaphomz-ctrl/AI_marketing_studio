"use client";

import type { ReactNode } from "react";
import type {
  Campaign,
  CampaignDay,
  Placement,
  PlacementStatus,
} from "@/lib/types";
import { useCampaign } from "./context";
import { CopyButton, StepHeading } from "./fields";
import {
  CHANNEL_LABELS,
  PLACEMENT_LABELS,
  audienceLabel,
  channelLabel,
  clockTime,
  formatLongDate,
  minutesText,
  nextFilmingDay,
  zoneCity,
} from "./logic";
import { StatusChip } from "../ui";

/**
 * The daily workspace in the brief's reading order: Objective, Prepare, Create
 * (the format editor, injected), Distribute, Follow up, Finish. Each block says
 * what to do and why; nothing here is decorative.
 */

export function DailyBrief({
  day,
  campaign,
  audience,
  timeZone,
  today,
  create,
  previewVideoUrl,
  showPreviewButton,
  onOpenPreview,
}: {
  day: CampaignDay;
  campaign: Campaign;
  audience: string;
  timeZone: string;
  today: string;
  create: ReactNode;
  /** The rendered teaser for this day, when one is playable. */
  previewVideoUrl: string | null;
  showPreviewButton: boolean;
  onOpenPreview: () => void;
}) {
  const { setDayStatus, busy } = useCampaign();
  const setPlacement = (placementId: string, status: PlacementStatus) =>
    setDayStatus(day.id, status, placementId);
  const upcoming = nextFilmingDay(campaign, day.day);
  const isToday = day.date === today;
  const isPast = day.date < today;

  return (
    <div className="space-y-6">
      {/* A compact day header stays under the page header while the sections
          scroll, so "which day am I editing" is never off-screen. */}
      <div className="sticky top-[var(--header-h)] z-10 -mx-1 flex items-center gap-2 rounded-control border border-line bg-background/95 px-2 py-1.5 backdrop-blur md:hidden">
        <StatusChip
          tone={day.status === "done" ? "good" : day.status === "skipped" ? "muted" : "accent"}
        >
          Day {day.day} of 14
        </StatusChip>
        <span className="min-w-0 truncate text-meta text-muted">
          {formatLongDate(day.date)}
        </span>
        <span className="ml-auto shrink-0">
          <SaveIndicator dayId={day.id} />
        </span>
      </div>

      {/* 1. Objective ------------------------------------------------------ */}
      <section aria-labelledby="day-objective" className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-meta text-muted">
          <StatusChip tone={day.status === "done" ? "good" : day.status === "skipped" ? "muted" : "accent"}>
            Day {day.day} of 14
          </StatusChip>
          <span>{formatLongDate(day.date)}</span>
          <span aria-hidden>·</span>
          <span className="tabular-nums">{minutesText(day.minutes)}</span>
          {isToday && (
            <>
              <span aria-hidden>·</span>
              <span className="text-accentsoft">Today</span>
            </>
          )}
          {isPast && day.status === "planned" && (
            <>
              <span aria-hidden>·</span>
              <span className="text-warn">Overdue</span>
            </>
          )}
        </div>
        <h2
          id="day-objective"
          className="max-w-[24ch] text-title leading-tight font-semibold tracking-tight sm:text-[2rem]"
        >
          {day.objective}
        </h2>
        <p className="max-w-[68ch] text-body leading-relaxed text-muted">
          For {audienceLabel(audience).toLowerCase()} in {campaign.settings.area}.{" "}
          {day.format === "work"
            ? "A work day — no post is required."
            : `A ${fmtWord(day.format)} goes out on ${day.placements.map((placement) => channelLabel(placement.channel)).join(" and ") || "the chosen channel"}.`}
        </p>

        <details className="group rounded-control border border-line/70 bg-card2/40 px-3 py-1">
          <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-meta font-medium text-foreground/85 [&::-webkit-details-marker]:hidden">
            <span aria-hidden className="text-eyebrow text-muted transition-transform group-open:rotate-90">
              ▸
            </span>
            Why this topic?
          </summary>
          <div className="space-y-2 pb-3">
            <p className="max-w-[68ch] text-body leading-relaxed">{day.rationale}</p>
            <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">
              {day.rationaleKind === "evidence" ? "Based on" : "We’re testing"}
            </p>
            {day.evidence.length > 0 ? (
              <ul className="space-y-1">
                {day.evidence.map((item, index) => (
                  <li key={index} className="flex gap-1.5 text-meta leading-snug text-muted">
                    <span aria-hidden className="text-accentsoft/70">·</span>
                    <span className="min-w-0 max-w-[68ch]">{item.label}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="max-w-[68ch] text-meta leading-snug text-muted">
                A hypothesis, not a result. Nothing is claimed until you record what happened.
              </p>
            )}
          </div>
        </details>
      </section>

      {/* 2. Prepare -------------------------------------------------------- */}
      <section aria-labelledby="day-prepare" className="space-y-3">
        <StepHeading step={1} title="Prepare" />
        <div className="grid gap-3 sm:grid-cols-2">
          <InfoCell label="Where / setup" value={day.prepare.location || "Wherever you are — no special setup."} />
          {day.prepare.permission && (
            <InfoCell label="Permission reminder" value={day.prepare.permission} tone="warn" />
          )}
          {day.prepare.props.length > 0 && (
            <ListCell label="Props" items={day.prepare.props} />
          )}
          {day.prepare.shots.length > 0 && (
            <ListCell label="Shots to get" items={day.prepare.shots} />
          )}
          {day.prepare.reusedFrom && (
            <InfoCell
              label="Reused material"
              value={`Footage or photos from day ${day.prepare.reusedFrom}. Nothing new needs filming.`}
            />
          )}
        </div>
        {day.prepare.noFootage && (
          <p className="max-w-[68ch] rounded-control border border-line/70 bg-card2/40 px-3 py-2 text-meta leading-snug text-muted">
            <span className="text-foreground/80">If you cannot film:</span> {day.prepare.noFootage}
          </p>
        )}
      </section>

      {/* 3. Create --------------------------------------------------------- */}
      <section aria-labelledby="day-create" className="space-y-3">
        <StepHeading
          step={2}
          title="Create"
          aside={
            <span className="flex items-center gap-2">
              {showPreviewButton && (
                <button
                  type="button"
                  onClick={onOpenPreview}
                  className="btn btn-ghost hidden h-11 lg:h-9 px-2.5 text-meta lg:inline-flex"
                >
                  Preview
                </button>
              )}
              <SaveIndicator dayId={day.id} />
            </span>
          }
        />
        {create}
      </section>

      {/* 4. Distribute ----------------------------------------------------- */}
      <section aria-labelledby="day-distribute" className="space-y-3">
        <StepHeading step={3} title="Distribute" />
        {day.placements.length === 0 ? (
          <p className="max-w-[68ch] rounded-control border border-line/70 bg-card2/40 px-3 py-2 text-meta leading-snug text-muted">
            Nothing is published on this day.
          </p>
        ) : (
          <ul className="space-y-3">
            {day.placements.map((placement, index) => (
              <li key={placement.id}>
                <PlacementCard
                  placement={placement}
                  timeZone={timeZone}
                  isOriginal={index === 0}
                  busy={busy}
                  videoUrl={day.format === "reel" ? previewVideoUrl : null}
                  onStatus={(status) => setPlacement(placement.id, status)}
                />
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 5. Follow up ------------------------------------------------------ */}
      {(day.followUp.publicReply ||
        day.followUp.privateReply ||
        day.followUp.resource ||
        day.followUp.question) && (
        <section aria-labelledby="day-follow-up" className="space-y-3">
          <StepHeading step={4} title="Follow up" />
          <div className="grid gap-3 sm:grid-cols-2">
            {day.followUp.publicReply && (
              <ReplyCell label="Public reply" text={day.followUp.publicReply} />
            )}
            {day.followUp.privateReply && (
              <ReplyCell label="Private reply" text={day.followUp.privateReply} />
            )}
            {day.followUp.resource && (
              <InfoCell label="Resource to send" value={day.followUp.resource} />
            )}
            {day.followUp.question && (
              <InfoCell label="One question to record" value={day.followUp.question} />
            )}
          </div>
        </section>
      )}

      {/* 6. Finish --------------------------------------------------------- */}
      <section aria-labelledby="day-finish" className="space-y-3">
        <StepHeading step={5} title="Finish" />
        {day.checklist.length > 0 && (
          <Checklist day={day} />
        )}
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {day.status !== "done" && (
            <button
              type="button"
              onClick={() => setDayStatus(day.id, "done")}
              disabled={busy}
              // On a phone the same action lives in the sticky bottom bar.
              className="btn btn-primary hidden h-11 lg:h-10 px-4 text-meta lg:inline-flex"
            >
              Mark this day complete
            </button>
          )}
          {day.status !== "skipped" && day.status !== "done" && (
            <button
              type="button"
              onClick={() => setDayStatus(day.id, "skipped")}
              disabled={busy}
              className="btn btn-ghost h-11 lg:h-10 px-3 text-meta"
            >
              Skip this day
            </button>
          )}
          {day.status !== "planned" && (
            <button
              type="button"
              onClick={() => setDayStatus(day.id, "planned")}
              disabled={busy}
              className="btn btn-ghost h-11 lg:h-10 px-3 text-meta"
            >
              Reopen
            </button>
          )}
          <span className="text-meta text-muted">
            Local time {zoneCity(timeZone)}. Nothing posts automatically.
          </span>
        </div>
        {upcoming && (
          <p className="max-w-[68ch] rounded-control border border-line/70 bg-card2/40 px-3 py-2 text-meta leading-snug text-muted">
            <span className="text-foreground/80">Next recording:</span> day {upcoming.day} ·{" "}
            {formatLongDate(upcoming.date)} · {upcoming.objective}
          </p>
        )}
      </section>
    </div>
  );
}

/* -------------------------------------------------------------------------- */

function SaveIndicator({ dayId }: { dayId: string }) {
  const { saveState, saveError, dirty, saveNow } = useCampaign();
  const state = saveState(dayId);
  if (state === "idle") return null;
  const text =
    state === "editing"
      ? "Editing"
      : state === "saving"
        ? "Saving…"
        : state === "saved"
          ? "Saved"
          : "Save failed";
  const tone =
    state === "saved" ? "text-good" : state === "failed" ? "text-bad" : "text-muted";
  return (
    <span className="flex items-center gap-2 text-meta" aria-live="polite">
      <span className={tone}>{text}</span>
      {(state === "failed" || (state === "editing" && dirty(dayId))) && (
        <button
          type="button"
          onClick={() => saveNow(dayId)}
          className="btn btn-ghost h-11 px-2 text-meta lg:h-7"
        >
          Save now
        </button>
      )}
      {state === "failed" && saveError(dayId) && (
        <span className="max-w-[240px] truncate text-bad/80" title={saveError(dayId) ?? ""}>
          {saveError(dayId)}
        </span>
      )}
    </span>
  );
}

function InfoCell({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "warn";
}) {
  return (
    <div className="min-w-0 rounded-control border border-line/70 bg-card2/40 px-3 py-2.5">
      <div className="text-eyebrow tracking-[0.12em] text-muted uppercase">{label}</div>
      <p
        className={`mt-1 max-w-[52ch] text-body leading-snug ${tone === "warn" ? "text-warn/90" : ""}`}
      >
        {value}
      </p>
    </div>
  );
}

function ListCell({ label, items }: { label: string; items: string[] }) {
  return (
    <div className="min-w-0 rounded-control border border-line/70 bg-card2/40 px-3 py-2.5">
      <div className="text-eyebrow tracking-[0.12em] text-muted uppercase">{label}</div>
      <ul className="mt-1 space-y-1">
        {items.map((item, index) => (
          <li key={index} className="flex gap-1.5 text-body leading-snug">
            <span aria-hidden className="text-muted">·</span>
            <span className="min-w-0">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ReplyCell({ label, text }: { label: string; text: string }) {
  return (
    <div className="min-w-0 rounded-control border border-line/70 bg-card2/40 px-3 py-2.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-eyebrow tracking-[0.12em] text-muted uppercase">{label}</span>
        <CopyButton text={text} label="Copy" copiedLabel="Copied" className="btn btn-quiet h-11 lg:h-8 px-2 text-meta" />
      </div>
      <p className="mt-1 text-body leading-snug whitespace-pre-wrap">{text}</p>
    </div>
  );
}

function Checklist({ day }: { day: CampaignDay }) {
  const { patch } = useCampaign();
  return (
    <ul className="space-y-1">
      {day.checklist.map((item) => (
        <li key={item.id}>
          <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-control px-1 py-1.5 hover:bg-card2/50 lg:min-h-9">
            <input
              type="checkbox"
              checked={item.done}
              onChange={(event) =>
                patch(day.id, {
                  checklist: day.checklist.map((entry) =>
                    entry.id === item.id ? { ...entry, done: event.target.checked } : entry,
                  ),
                })
              }
              className="mt-1 h-4 w-4 shrink-0 accent-[var(--accent)]"
            />
            <span
              className={`text-body leading-snug ${item.done ? "text-muted line-through" : ""}`}
            >
              {item.text}
            </span>
          </label>
        </li>
      ))}
    </ul>
  );
}

/* -------------------------------------------------------------------------- */

const PLACEMENT_NEXT: Record<PlacementStatus, PlacementStatus | null> = {
  suggested: "ready",
  ready: "copied",
  copied: "posted",
  posted: null,
};

const PLACEMENT_TONE: Record<PlacementStatus, "muted" | "accent" | "good"> = {
  suggested: "muted",
  ready: "accent",
  copied: "accent",
  posted: "good",
};

function PlacementCard({
  placement,
  timeZone,
  isOriginal,
  busy,
  videoUrl,
  onStatus,
}: {
  placement: Placement;
  timeZone: string;
  isOriginal: boolean;
  busy: boolean;
  /** The rendered teaser, when this day's preview is playable. */
  videoUrl: string | null;
  onStatus: (status: PlacementStatus) => void;
}) {
  const next = PLACEMENT_NEXT[placement.status];
  const channel = placement.channel;

  return (
    <article className="rounded-panel border border-line bg-card2/40 p-3 sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-body font-semibold">
              {CHANNEL_LABELS[channel] ?? channel}
            </h4>
            <StatusChip tone={PLACEMENT_TONE[placement.status]}>
              {PLACEMENT_LABELS[placement.status]}
            </StatusChip>
            {isOriginal ? (
              <span className="text-eyebrow tracking-wide text-muted uppercase">Original</span>
            ) : (
              <span className="text-eyebrow tracking-wide text-muted uppercase">Adaptation</span>
            )}
          </div>
          <p className="mt-0.5 text-meta text-muted tabular-nums">
            {clockTime(placement.time)} local time · {zoneCity(timeZone)}
          </p>
        </div>
        {placement.title && (
          <span className="text-meta text-muted">{placement.title}</span>
        )}
      </div>

      {placement.action && (
        <p className="mt-2 max-w-[68ch] text-meta leading-snug text-accentsoft/90">{placement.action}</p>
      )}

      <p className="mt-2 max-w-[68ch] rounded-control border border-line/60 bg-card px-3 py-2 text-body leading-relaxed whitespace-pre-wrap">
        {placement.caption}
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <CopyButton
          text={placement.caption}
          label="Copy caption"
          className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
          onCopied={() => {
            if (placement.status === "suggested" || placement.status === "ready") {
              onStatus("copied");
            }
          }}
        />
        {videoUrl && (
          <a
            href={videoUrl}
            download
            className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
            title="The five-second FFmpeg teaser for this day, not the full Reel"
          >
            Download MP4
          </a>
        )}
        {placement.status === "posted" ? (
          <button
            type="button"
            onClick={() => onStatus("copied")}
            disabled={busy}
            className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
          >
            Undo “posted”
          </button>
        ) : (
          next && (
            <button
              type="button"
              onClick={() => onStatus(next)}
              disabled={busy}
              className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
            >
              {next === "posted" ? "Mark as posted" : `Mark ${PLACEMENT_LABELS[next].toLowerCase()}`}
            </button>
          )
        )}
      </div>
    </article>
  );
}

function fmtWord(format: CampaignDay["format"]): string {
  switch (format) {
    case "reel":
      return "reel";
    case "carousel":
      return "carousel";
    case "story":
      return "story";
    case "static":
      return "post";
    default:
      return "task";
  }
}
