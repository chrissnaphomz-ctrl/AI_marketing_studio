"use client";

import { useEffect, useRef, useState } from "react";
import type { Campaign } from "@/lib/types";
import { dayFlags } from "./DayTimeline";
import { FORMAT_LABELS, shortDate } from "./logic";

/* --------------------------------------------------------------------------
 * Mobile day picker
 * ------------------------------------------------------------------------ */

export function MobileDayPicker({
  campaign,
  selectedId,
  onSelect,
  today,
}: {
  campaign: Campaign;
  selectedId: string;
  onSelect: (dayId: string) => void;
  today: string;
}) {
  const weeks = [campaign.days.slice(0, 7), campaign.days.slice(7, 14)];
  const selectedIndex = campaign.days.findIndex((day) => day.id === selectedId);
  const [week, setWeek] = useState(selectedIndex >= 7 ? 1 : 0);
  const rowRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const node = rowRef.current?.querySelector<HTMLElement>('[aria-current="true"]');
    node?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [week, selectedId]);

  function jumpToday() {
    const found = campaign.days.find((day) => day.date === today);
    if (found) {
      setWeek(found.day > 7 ? 1 : 0);
      onSelect(found.id);
    }
  }

  return (
    <div className="rounded-panel border border-line bg-card2/40 p-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex gap-1" role="group" aria-label="Week">
          {[0, 1].map((index) => (
            <button
              key={index}
              type="button"
              onClick={() => setWeek(index)}
              aria-pressed={week === index}
              className={`chip min-h-11 px-2.5 py-1 text-meta lg:min-h-0 ${week === index ? "chip-active" : ""}`}
            >
              Week {index + 1}
            </button>
          ))}
        </div>
        <button type="button" onClick={jumpToday} className="btn btn-ghost h-11 px-2.5 text-meta lg:h-8">
          Today
        </button>
      </div>

      <div
        ref={rowRef}
        className="scroll-x mt-2 flex gap-1.5 pb-1"
        aria-label={`Week ${week + 1} days`}
      >
        {weeks[week].map((day) => {
          const flags = dayFlags(day, campaign, today);
          return (
            <button
              key={day.id}
              type="button"
              onClick={() => onSelect(day.id)}
              aria-current={day.id === selectedId ? "true" : undefined}
              aria-label={`Day ${day.day}, ${shortDate(day.date)}: ${day.objective}`}
              className={`flex min-h-[56px] min-w-[56px] shrink-0 flex-col items-center justify-center gap-0.5 rounded-control border px-2 ${
                day.id === selectedId
                  ? "border-accentsoft/60 bg-accent/15"
                  : "border-line bg-card"
              }`}
            >
              <span className="text-meta leading-none font-semibold tabular-nums">
                {day.day}
              </span>
              <span className="text-eyebrow leading-none text-muted">{shortDate(day.date)}</span>
              <span
                className={`text-eyebrow leading-none ${
                  flags.includes("completed")
                    ? "text-good"
                    : flags.includes("today")
                      ? "text-accentsoft"
                      : "text-muted"
                }`}
              >
                {flags.includes("completed")
                  ? "Done"
                  : flags.includes("skipped")
                    ? "Skipped"
                    : flags.includes("today")
                      ? "Today"
                      : flags.includes("review")
                        ? "Review"
                        : FORMAT_LABELS[day.format]}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
