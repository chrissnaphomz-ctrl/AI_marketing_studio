"use client";

import type { Campaign, CampaignDay } from "@/lib/types";

/** Small presentational primitives the campaign screens share. */

export function Announcer({ message }: { message: string }) {
  return (
    <p className="sr-only" role="status" aria-live="polite">
      {message}
    </p>
  );
}

/**
 * A labelled value row. `value` is rendered as given so a caller can put a
 * button or a link inside it without this losing semantics.
 */
export function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 text-right">{value}</dd>
    </div>
  );
}

/**
 * The day fields the API accepts for an edit. Keeping this list next to the
 * save call means the payload can never drift into a 422: `id`, `date`,
 * `weekday` and `preview` belong to the server.
 *
 * A finished day is a record of what happened — the route lets only its
 * checklist and locks change, so sending anything else would be refused.
 */
export function editableDay(day: CampaignDay): Record<string, unknown> {
  if (day.status === "done") {
    return { checklist: day.checklist, locked: day.locked };
  }
  return {
    objective: day.objective,
    rationale: day.rationale,
    rationaleKind: day.rationaleKind,
    minutes: day.minutes,
    prepare: day.prepare,
    creative: day.creative,
    placements: day.placements,
    followUp: day.followUp,
    checklist: day.checklist,
    locked: day.locked,
    status: day.status,
    evidence: day.evidence,
    kind: day.kind,
    format: day.format,
  };
}

/** The first day this agent should see: today, else the first unfinished one. */
export function pickInitialDay(campaign: Campaign, today: string): string {
  const exact = campaign.days.find((day) => day.date === today);
  if (exact) return exact.id;
  const unfinished = campaign.days.find((day) => day.status === "planned");
  if (unfinished) return unfinished.id;
  const last = campaign.days[campaign.days.length - 1];
  return last ? last.id : "";
}

/** A placement status's word for the status announcement. */
export function placementWord(status: string): string {
  if (status === "posted") return "posted";
  if (status === "copied") return "copied";
  if (status === "ready") return "ready";
  return "suggested";
}
