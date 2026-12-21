"use client";

import type { Campaign } from "@/lib/types";
import { Row } from "./shared";
import { channelLabel, hasCheckpoint, lastCheckpointDay, shortDate } from "./logic";

/* --------------------------------------------------------------------------
 * The right rail: strategy summary, milestones, checkpoint state
 * ------------------------------------------------------------------------ */

export function SideRail({
  campaign,
  onOpenDay,
  compact,
}: {
  campaign: Campaign;
  onOpenDay: (day: number) => void;
  compact?: boolean;
}) {
  const strategy = campaign.strategy;
  const last = lastCheckpointDay(campaign);
  return (
    <div className={compact ? "grid gap-3 sm:grid-cols-2" : "space-y-3"}>
      <div className="rounded-panel border border-line bg-card2/40 p-3">
        <h3 className="text-eyebrow tracking-[0.14em] text-muted uppercase">This week’s promise</h3>
        <p className="mt-1 text-meta leading-snug">{strategy.promise}</p>
        <dl className="mt-2 space-y-1 text-meta">
          <Row label="Offer" value={`${strategy.offer.name}${strategy.offer.keyword ? ` · ${strategy.offer.keyword}` : ""}`} />
          <Row label="Measure" value={strategy.successMetric.metric} />
          <Row label="Effort" value={strategy.effort || "—"} />
          <Row label="Channels" value={campaign.settings.channels.map(channelLabel).join(", ")} />
        </dl>
      </div>

      <div className="rounded-panel border border-line bg-card2/40 p-3">
        <h3 className="text-eyebrow tracking-[0.14em] text-muted uppercase">Checkpoints</h3>
        <ul className="mt-1.5 space-y-1">
          {campaign.milestones.map((milestone) => {
            const done = hasCheckpoint(campaign, milestone.day);
            return (
              <li key={milestone.day} className="flex items-center gap-2 text-meta">
                <span
                  className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${done ? "bg-good" : "bg-line"}`}
                  aria-hidden
                />
                <button
                  type="button"
                  onClick={() => onOpenDay(milestone.day)}
                  className="flex min-h-11 min-w-0 flex-1 items-center text-left hover:text-accentsoft lg:min-h-0"
                >
                  <span className="tabular-nums">Day {milestone.day}</span> · {shortDate(milestone.date)}
                </button>
                <span className={done ? "text-good" : "text-muted"}>
                  {done ? "Recorded" : "Open"}
                </span>
              </li>
            );
          })}
        </ul>
        {last !== null && (
          <p className="mt-1.5 text-eyebrow text-muted">
            Latest results from day {last}.
          </p>
        )}
        {strategy.deferred.length > 0 && (
          <div className="mt-2 border-t border-line/60 pt-2">
            <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Deliberately later</p>
            <ul className="mt-1 space-y-0.5">
              {strategy.deferred.map((item) => (
                <li key={item} className="flex gap-1.5 text-eyebrow leading-snug text-muted">
                  <span aria-hidden className="opacity-60">·</span>
                  <span className="min-w-0">{item}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
