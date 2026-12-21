"use client";

import type { Campaign, Checkpoint, MetricRow } from "@/lib/types";
import { StatusChip, DataList } from "../ui";
import { channelLabel, progressOf, shortDate } from "./logic";

/* --------------------------------------------------------------------------
 * Results tab
 * ------------------------------------------------------------------------ */

export function ResultsTab({
  campaign,
  onOpenDay,
  onEnterResults,
  onProposal,
  busy,
}: {
  campaign: Campaign;
  onOpenDay: (day: number) => void;
  onEnterResults: (day: number) => void;
  onProposal: (day: number) => void;
  busy: boolean;
}) {
  const checkpoints = [...campaign.checkpoints].sort((a, b) => a.day - b.day);
  const progress = progressOf(campaign);
  const last = checkpoints[checkpoints.length - 1];

  return (
    <div className="space-y-4">
      <section className="space-y-1.5">
        <h2 className="text-title leading-tight font-semibold tracking-tight">
          Results
        </h2>
        <p className="text-meta leading-relaxed text-muted">
          Manual records only — nothing here is pulled from a social account. Blank fields stay
          blank, and a measured zero is kept as 0.
        </p>
        <div className="flex flex-wrap gap-2">
          <StatusChip tone="muted">
            {progress.daysDone}/{progress.daysTotal} days done
          </StatusChip>
          <StatusChip tone="muted">
            {progress.tasksDone}/{progress.tasksTotal} tasks
          </StatusChip>
          {progress.daysSkipped > 0 && (
            <StatusChip tone="muted">{progress.daysSkipped} skipped</StatusChip>
          )}
        </div>
      </section>

      <section className="space-y-1.5">
        <h3 className="text-eyebrow tracking-[0.14em] text-muted uppercase">Checkpoints</h3>
        <ul className="space-y-1.5">
          {campaign.milestones.map((milestone) => {
            const recorded = campaign.checkpoints.find(
              (checkpoint) => checkpoint.day === milestone.day,
            );
            return (
              <li
                key={milestone.day}
                className="flex flex-wrap items-center justify-between gap-2 rounded-panel border border-line bg-card2/40 px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="text-meta font-medium">
                    Day {milestone.day} · {milestone.label}
                  </p>
                  <p className="text-eyebrow text-muted">
                    {shortDate(milestone.date)} ·{" "}
                    {recorded
                      ? `${recorded.metrics.length} channel row${recorded.metrics.length === 1 ? "" : "s"} recorded`
                      : "No results entered"}
                  </p>
                </div>
                <div className="grid w-full grid-cols-1 gap-2 sm:flex sm:w-auto sm:flex-wrap">
                  <button
                    type="button"
                    onClick={() => onOpenDay(milestone.day)}
                    className="btn btn-ghost h-11 px-3 text-meta lg:h-9"
                  >
                    Open day
                  </button>
                  <button
                    type="button"
                    onClick={() => onEnterResults(milestone.day)}
                    className="btn btn-ghost h-11 px-3 text-meta lg:h-9"
                  >
                    {recorded ? "Update results" : "Enter results"}
                  </button>
                  {recorded && milestone.day < campaign.days.length && (
                    <button
                      type="button"
                      onClick={() => onProposal(milestone.day)}
                      disabled={busy}
                      className="btn btn-ghost h-11 px-3 text-meta lg:h-9"
                    >
                      Propose revision
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      {checkpoints.length === 0 ? (
        <p className="rounded-panel border border-line bg-card2/40 px-3 py-4 text-center text-meta text-muted">
          Nothing recorded yet. Missing analytics never blocks the rest of the plan.
        </p>
      ) : (
        <section className="space-y-2">
          <h3 className="text-eyebrow tracking-[0.14em] text-muted uppercase">
            What was recorded
          </h3>
          {checkpoints.map((checkpoint) => (
            <CheckpointCard key={checkpoint.day} checkpoint={checkpoint} />
          ))}
          {last && (
            <NextTest campaign={campaign} checkpoint={last} />
          )}
        </section>
      )}
    </div>
  );
}
function CheckpointCard({ checkpoint }: { checkpoint: Checkpoint }) {
  return (
    <div className="rounded-panel border border-line bg-card2/40 p-3 sm:p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-body font-medium">Day {checkpoint.day}</p>
        <p className="font-mono text-eyebrow text-muted">{new Date(checkpoint.at * 1000).toLocaleString()}</p>
      </div>
      {checkpoint.observations && (
        <p className="mt-1 max-w-[68ch] text-body leading-snug">{checkpoint.observations}</p>
      )}
      {checkpoint.metrics.length > 0 ? (
        <>
          {/* Below md a measurement is read top-down, one card per channel;
              the table is the desktop view, not the only view. */}
          <ul className="mt-3 space-y-2 md:hidden">
            {checkpoint.metrics.map((row, index) => (
              <li
                key={index}
                className="rounded-control border border-line/70 bg-card px-3 py-2"
              >
                <p className="text-body font-medium">{channelLabel(row.channel)}</p>
                <DataList
                  className="mt-1"
                  rows={metricRows(row)}
                />
              </li>
            ))}
          </ul>
          <div className="mt-3 hidden overflow-x-auto scroll-thin md:block">
            <table className="w-full min-w-[520px] border-collapse text-meta">
              <thead>
                <tr className="text-left text-eyebrow tracking-[0.1em] text-muted uppercase">
                  <th className="py-1 pr-2 font-medium">Channel</th>
                  <th className="py-1 pr-2 font-medium">Hours</th>
                  <th className="py-1 pr-2 font-medium">Reach</th>
                  <th className="py-1 pr-2 font-medium">Non-follower</th>
                  <th className="py-1 pr-2 font-medium">Watch (s)</th>
                  <th className="py-1 pr-2 font-medium">Saves</th>
                  <th className="py-1 pr-2 font-medium">Shares</th>
                  <th className="py-1 pr-2 font-medium">Visits</th>
                  <th className="py-1 pr-2 font-medium">Follows</th>
                  <th className="py-1 font-medium">Inquiries</th>
                </tr>
              </thead>
              <tbody>
                {checkpoint.metrics.map((row, index) => (
                  <tr key={index} className="border-t border-line/60">
                    <td className="py-1 pr-2">{channelLabel(row.channel)}</td>
                    <Metric value={row.hoursLive} />
                    <Metric value={row.reach} />
                    <Metric value={row.nonFollowerReach} />
                    <Metric value={row.watchTimeSeconds} />
                    <Metric value={row.saves} />
                    <Metric value={row.shares} />
                    <Metric value={row.profileVisits} />
                    <Metric value={row.follows} />
                    <Metric value={row.inquiries} last />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <p className="mt-1 text-meta text-muted">Observations only — no numbers were entered.</p>
      )}
    </div>
  );
}

/** The same fields as the table, as stacked rows for the narrow rendering. */
function metricRows(row: MetricRow) {
  const value = (v: number | null) =>
    v === null ? <span className="text-muted/70">not checked</span> : v;
  return [
    { label: "Hours live", value: value(row.hoursLive) },
    { label: "Reach", value: value(row.reach) },
    { label: "Non-follower reach", value: value(row.nonFollowerReach) },
    { label: "Watch time (s)", value: value(row.watchTimeSeconds) },
    { label: "Saves", value: value(row.saves) },
    { label: "Shares", value: value(row.shares) },
    { label: "Profile visits", value: value(row.profileVisits) },
    { label: "Follows", value: value(row.follows) },
    { label: "Inquiries", value: value(row.inquiries) },
  ];
}

function Metric({ value, last }: { value: number | null; last?: boolean }) {
  return (
    <td className={`py-1 pr-2 tabular-nums ${last ? "" : ""} ${value === null ? "text-muted/60" : ""}`}>
      {value === null ? "not checked" : value}
    </td>
  );
}

function NextTest({ campaign, checkpoint }: { campaign: Campaign; checkpoint: Checkpoint }) {
  const day14 = campaign.checkpoints.some((item) => item.day === 14);
  const open = campaign.days.filter(
    (day) => day.day > checkpoint.day && day.status !== "done",
  ).length;
  return (
    <div className="rounded-panel border border-line bg-card2/40 p-3">
      <h3 className="text-eyebrow tracking-[0.14em] text-muted uppercase">
        {day14 ? "What to continue, change and stop" : "Where the plan stands"}
      </h3>
      <p className="mt-1 text-meta leading-relaxed text-muted">
        {day14
          ? "Day 14 is recorded. The confirmed outcomes are the numbers above; anything the plan recommends next is a recommendation, not a result. Compare only like-for-like windows, and keep the promise that produced the strongest non-follower reach."
          : `${open} future day${open === 1 ? "" : "s"} remain. A revision suggestion only changes days after day ${checkpoint.day}, and only if you accept it.`}
      </p>
      {campaign.strategy.successMetric.metric && (
        <p className="mt-1.5 text-meta">
          <span className="text-muted">Measure next:</span>{" "}
          {campaign.strategy.successMetric.metric} — {campaign.strategy.successMetric.how}
        </p>
      )}
    </div>
  );
}

