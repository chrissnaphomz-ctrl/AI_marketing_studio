"use client";

import { useMemo } from "react";
import type { Campaign, CampaignDay } from "@/lib/types";
import {
  FORMAT_LABELS,
  dayNumber,
  formatDate,
  minutesText,
  progressOf,
} from "./logic";
import { StatusChip } from "../ui";

/**
 * Exactly 14 local dates in two weeks. Each button carries number, date, task,
 * format, effort and a text status — "Today", "Completed", "Skipped", "Review
 * due" — never colour alone. On a phone it becomes a week selector plus one
 * scrollable row, with 44 px targets.
 */

export type DayFlag = "today" | "selected" | "completed" | "skipped" | "review";

export function dayFlags(day: CampaignDay, campaign: Campaign, today: string): DayFlag[] {
  const flags: DayFlag[] = [];
  if (day.date === today) flags.push("today");
  if (day.status === "done") flags.push("completed");
  if (day.status === "skipped") flags.push("skipped");
  if (isReviewDue(day, campaign, today)) flags.push("review");
  return flags;
}

function isReviewDue(day: CampaignDay, campaign: Campaign, today: string): boolean {
  if (![3, 7, 10, 14].includes(day.day)) return false;
  if (day.date > today) return false;
  return !campaign.checkpoints.some((checkpoint) => checkpoint.day === day.day);
}

export function DayTimeline({
  campaign,
  selectedId,
  onSelect,
  today,
}: {
  campaign: Campaign;
  selectedId: string | null;
  onSelect: (dayId: string) => void;
  today: string;
}) {
  const weeks = useMemo(
    () => [campaign.days.slice(0, 7), campaign.days.slice(7, 14)],
    [campaign.days],
  );
  const progress = progressOf(campaign);

  function jumpToToday() {
    const day = campaign.days.find((item) => item.date === today);
    if (day) {
      onSelect(day.id);
      return;
    }
    // Before the start: open the plan's first day. After day 14: the last.
    const fallback =
      campaign.days.find((item) => item.date > today) ??
      campaign.days[campaign.days.length - 1];
    if (fallback) onSelect(fallback.id);
  }

  const inRange = campaign.days.some((day) => day.date === today);
  const past = campaign.days.length > 0 && today > campaign.days[campaign.days.length - 1].date;

  return (
    <div className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-1 pb-2">
        <div className="min-w-0">
          <h2 className="text-meta font-semibold tracking-[0.13em] text-foreground/90 uppercase">
            Two weeks
          </h2>
          <p className="mt-0.5 text-eyebrow text-muted tabular-nums">
            {progress.tasksDone}/{progress.tasksTotal} tasks · {progress.daysDone} of{" "}
            {progress.daysTotal} days done
            {progress.daysSkipped > 0 && ` · ${progress.daysSkipped} skipped`}
          </p>
        </div>
        <button
          type="button"
          onClick={jumpToToday}
          className="btn btn-ghost h-11 shrink-0 px-2.5 text-meta lg:h-8"
          title={inRange ? "Select today" : past ? "Campaign finished — open the summary" : "Campaign has not started — open preparation"}
        >
          Jump to today
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto scroll-thin">
        {weeks.map((week, weekIndex) => {
          if (week.length === 0) return null;
          return (
            <section key={weekIndex} className="mt-2">
              <h3 className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
                Week {weekIndex + 1} · {formatDate(week[0].date)} – {formatDate(week[week.length - 1].date)}
              </h3>
              <ul className="mt-1 space-y-0.5">
                {week.map((day) => (
                  <DayRow
                    key={day.id}
                    day={day}
                    campaign={campaign}
                    today={today}
                    selected={day.id === selectedId}
                    onSelect={onSelect}
                  />
                ))}
              </ul>
            </section>
          );
        })}
        <div className="h-2" />
      </div>
    </div>
  );
}

function DayRow({
  day,
  campaign,
  today,
  selected,
  onSelect,
}: {
  day: CampaignDay;
  campaign: Campaign;
  today: string;
  selected: boolean;
  onSelect: (dayId: string) => void;
}) {
  const flags = dayFlags(day, campaign, today);
  const completed = flags.includes("completed");
  const skipped = flags.includes("skipped");
  const review = flags.includes("review");

  return (
    <li>
      <button
        type="button"
        onClick={() => onSelect(day.id)}
        aria-current={selected ? "true" : undefined}
        aria-label={[
          `Day ${day.day}, ${formatDate(day.date)}`,
          day.objective,
          FORMAT_LABELS[day.format],
          minutesText(day.minutes),
          completed ? "completed" : skipped ? "skipped" : null,
          flags.includes("today") ? "today" : null,
          review ? "review due" : null,
        ]
          .filter(Boolean)
          .join(". ")}
        className={`flex min-h-11 w-full items-start gap-2.5 rounded-control border px-2 py-1.5 text-left transition-colors ${
          selected
            ? "border-accentsoft/55 bg-accent/12"
            : "border-transparent hover:border-line hover:bg-card2/70"
        }`}
      >
        <span
          className={`mt-0.5 flex h-8 w-8 shrink-0 flex-col items-center justify-center rounded-control border text-meta tabular-nums ${
            completed
              ? "border-good/35 bg-good/10 text-good"
              : skipped
                ? "border-line bg-card2 text-muted"
                : flags.includes("today")
                  ? "border-accentsoft/60 bg-accent/20 text-foreground"
                  : "border-line bg-card2/80 text-muted"
          }`}
        >
          <span className="leading-none font-semibold">{dayNumber(day.date)}</span>
          <span className="mt-px text-eyebrow leading-none opacity-75">
            {day.weekday.slice(0, 3)}
          </span>
        </span>

        <span className="min-w-0 flex-1">
          <span
            className={`block truncate text-meta leading-snug font-medium ${
              completed ? "text-muted" : ""
            }`}
          >
            {day.objective}
          </span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-eyebrow text-muted">
            <span>{FORMAT_LABELS[day.format]}</span>
            <span aria-hidden>·</span>
            <span className="tabular-nums">{minutesText(day.minutes)}</span>
            {flags.includes("today") && (
              <>
                <span aria-hidden>·</span>
                <span className="text-accentsoft">Today</span>
              </>
            )}
            {completed && (
              <>
                <span aria-hidden>·</span>
                <span className="text-good">Completed</span>
              </>
            )}
            {skipped && (
              <>
                <span aria-hidden>·</span>
                <span>Skipped</span>
              </>
            )}
            {review && (
              <>
                <span aria-hidden>·</span>
                <span className="text-warn">Review due</span>
              </>
            )}
          </span>
        </span>
      </button>
    </li>
  );
}

/** Before the first day: the campaign has not started. */
export function PreLaunchNotice({
  campaign,
  today,
  onOpenFirst,
}: {
  campaign: Campaign;
  today: string;
  onOpenFirst: () => void;
}) {
  const first = campaign.days[0];
  if (!first || today >= first.date) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-control border border-line bg-card2/50 px-3 py-2">
      <StatusChip tone="accent">Preparation</StatusChip>
      <p className="text-meta text-muted">
        Day 1 opens {formatDate(first.date)}. Until then, review the presence tab and the
        first day’s preparation.
      </p>
      <button
        type="button"
        onClick={onOpenFirst}
        className="btn btn-ghost ml-auto h-11 px-2.5 text-meta lg:h-8"
      >
        Open day 1
      </button>
    </div>
  );
}

/** After day 14: the recap replaces the daily task. */
export function FinishedNotice({
  campaign,
  today,
}: {
  campaign: Campaign;
  today: string;
}) {
  const last = campaign.days[campaign.days.length - 1];
  const progress = progressOf(campaign);
  if (!last || today <= last.date) return null;
  return (
    <div className="rounded-control border border-good/30 bg-good/[0.06] px-3 py-2">
      <p className="text-meta leading-snug text-good">
        The 14 days are over. {progress.daysDone} of {progress.daysTotal} days were completed
        {progress.daysSkipped > 0 ? ` and ${progress.daysSkipped} skipped` : ""}. Open the
        Results tab for the recap and the next test.
      </p>
    </div>
  );
}

export { isReviewDue };
