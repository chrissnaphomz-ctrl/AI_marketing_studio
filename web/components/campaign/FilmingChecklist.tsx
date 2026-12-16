"use client";

import type { CampaignDay } from "@/lib/types";
import { useCampaign } from "./context";
import { CheckRow } from "./fields";
import { formatDate, minutesText } from "./logic";

/**
 * Filming, grouped by recording session. Marking a shot captured writes into
 * the day's checklist under a `shot:` id — it updates the dependency without
 * touching the placement status, so a filmed scene is never a published post.
 */

export function FilmingChecklist({
  days,
  onOpenDay,
}: {
  days: CampaignDay[];
  onOpenDay: (dayId: string) => void;
}) {
  const { patch, campaign } = useCampaign();

  const sessions = days
    .filter(
      (day) =>
        day.format === "reel" ||
        day.format === "story" ||
        day.prepare.shots.length > 0 ||
        day.prepare.reusedFrom !== null,
    )
    .map((day) => ({
      day,
      shotItems: day.prepare.shots.length,
      captured: day.prepare.shots.filter((shot, index) =>
        day.checklist.some((item) => item.id === shotId(day.id, index) && item.done),
      ).length,
    }));

  const reusable = campaign.days.filter((day) => day.prepare.reusedFrom !== null);

  if (sessions.length === 0) {
    return (
      <div className="rounded-xl border border-line bg-card2/40 px-4 py-6 text-center">
        <p className="text-[13px] text-muted">
          No day in this plan needs a camera. The plan runs on text, graphics and replies.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[20px] leading-tight font-semibold tracking-tight sm:text-[23px]">
          Filming
        </h2>
        <p className="text-[11px] text-muted tabular-nums">
          {sessions.length} session{sessions.length === 1 ? "" : "s"} ·{" "}
          {sessions.reduce((sum, session) => sum + session.day.minutes, 0)} min planned
        </p>
      </div>
      <p className="text-[12px] leading-relaxed text-muted">
        Recording happens in your own camera app. Marking a shot captured here updates the
        plan’s dependencies; it never marks a post as published.
      </p>

      <ul className="space-y-2">
        {sessions.map(({ day, shotItems, captured }) => (
          <li key={day.id} className="rounded-xl border border-line bg-card2/40 p-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <button
                  type="button"
                  onClick={() => onOpenDay(day.id)}
                  className="text-left text-[13px] font-semibold hover:text-accentsoft hover:underline"
                >
                  Day {day.day} · {day.objective}
                </button>
                <p className="mt-0.5 text-[11px] text-muted">
                  {formatDate(day.date)} · {minutesText(day.minutes)} ·{" "}
                  {day.prepare.location || "Location not set"}
                </p>
              </div>
              {shotItems > 0 && (
                <span className="text-[10.5px] text-muted tabular-nums">
                  {captured}/{shotItems} shots captured
                </span>
              )}
            </div>

            {day.prepare.props.length > 0 && (
              <p className="mt-1.5 text-[11px] leading-snug text-muted">
                <span className="text-foreground/75">Props:</span>{" "}
                {day.prepare.props.join(", ")}
              </p>
            )}

            {day.prepare.shots.length > 0 && (
              <ul className="mt-1.5 space-y-0.5">
                {day.prepare.shots.map((shot, index) => {
                  const id = shotId(day.id, index);
                  const existing = day.checklist.find((item) => item.id === id);
                  const done = existing?.done ?? false;
                  return (
                    <li key={id}>
                      <CheckRow
                        checked={done}
                        label={shot}
                        onChange={(checked) => {
                          const checklist = existing
                            ? day.checklist.map((item) =>
                                item.id === id ? { ...item, done: checked } : item,
                              )
                            : [...day.checklist, { id, text: `Captured: ${shot}`, done: checked }];
                          patch(day.id, { checklist }, { immediate: true });
                        }}
                      />
                    </li>
                  );
                })}
              </ul>
            )}

            {day.prepare.reusedFrom !== null && (
              <p className="mt-1.5 rounded-lg border border-line/60 bg-card px-2.5 py-1.5 text-[11px] leading-snug text-muted">
                Reuses material from day {day.prepare.reusedFrom} — nothing new to film.
              </p>
            )}

            {day.prepare.permission && (
              <p className="mt-1.5 text-[10.5px] leading-snug text-warn/85">
                {day.prepare.permission}
              </p>
            )}
          </li>
        ))}
      </ul>

      {reusable.length > 0 && (
        <section className="rounded-xl border border-line bg-card2/40 p-3">
          <h3 className="text-[9.5px] tracking-[0.14em] text-muted uppercase">
            Reusable shots
          </h3>
          <p className="mt-1 text-[11px] leading-snug text-muted">
            Material already planned elsewhere in this campaign. Nothing is downloaded or
            duplicated.
          </p>
          <ul className="mt-1.5 space-y-1">
            {reusable.map((day) => (
              <li key={day.id} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[11.5px]">
                <span className="text-accentsoft/90">Day {day.day}</span>
                <span className="min-w-0">{day.objective}</span>
                <span className="text-muted">← from day {day.prepare.reusedFrom}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function shotId(dayId: string, index: number): string {
  return `${dayId}-shot-${index + 1}`;
}
