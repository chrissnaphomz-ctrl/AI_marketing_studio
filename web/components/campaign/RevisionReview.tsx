"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Campaign, Proposal, ProposalChange } from "@/lib/types";
import { CheckRow } from "./fields";
import { describePath, dotted, valueText } from "./logic";
import { StatusChip } from "../ui";

/**
 * The revision review. Current and proposed sit side by side on desktop and
 * stack on a phone; a locked change cannot be selected, and the agent applies
 * only the changes they tick.
 */
export function RevisionReview({
  campaign,
  proposal,
  onApplied,
  onDeferred,
  onLater,
}: {
  campaign: Campaign;
  proposal: Proposal;
  onApplied: (campaign: Campaign) => void;
  onDeferred: (campaign: Campaign) => void;
  /** Hide the card for this session. The proposal stays stored. */
  onLater: () => void;
}) {
  const [selected, setSelected] = useState<Set<string>>(
    () =>
      new Set(
        proposal.changes
          .filter((change) => !change.locked)
          .map((change) => dotted(change.path)),
      ),
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // A change is protected when the proposal says so, when the day's own lock
  // covers the path, or when the target day is already a record of what
  // happened. Offering a tick the server will refuse is a dead control.
  const protectedReason = (change: ProposalChange): string | null => {
    if (change.locked) return "locked";
    const dayIndex = change.path[0] === "days" ? change.path[1] : null;
    if (typeof dayIndex === "number") {
      const target = campaign.days[dayIndex];
      if (target?.status === "done") return "that day is already complete";
      const rest = change.path.slice(2).join(".");
      if (target && rest && target.locked.some((entry) => rest === entry || rest.startsWith(`${entry}.`))) {
        return "locked";
      }
    }
    return null;
  };

  const selectable = proposal.changes.filter((change) => protectedReason(change) === null);
  const locked = proposal.changes.filter((change) => protectedReason(change) !== null);
  const affected = proposal.affectedDays;

  function toggle(path: string, on: boolean) {
    setSelected((current) => {
      const next = new Set(current);
      if (on) next.add(path);
      else next.delete(path);
      return next;
    });
  }

  async function apply() {
    if (selected.size === 0) {
      setError("Tick at least one change, or keep the current plan.");
      return;
    }
    setBusy("apply");
    setError(null);
    try {
      const result = await api.applyProposal(campaign.agentId, [...selected]);
      onApplied(result.campaign);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The revision could not be applied.");
    } finally {
      setBusy(null);
    }
  }

  async function keepCurrent() {
    setBusy("keep");
    setError(null);
    try {
      const result = await api.dismissProposal(campaign.agentId);
      onDeferred(result.campaign);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update the plan.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section
      aria-labelledby="revision-review"
      className="rounded-panel border border-accentsoft/30 bg-accent/[0.05]"
    >
      <div className="border-b border-accentsoft/20 px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <h3 id="revision-review" className="text-heading font-semibold tracking-tight">
            Proposed revision for day {proposal.forDay}
          </h3>
          <StatusChip tone="accent">Review</StatusChip>
          <span className="text-eyebrow text-muted">
            {proposal.changes.length} change{proposal.changes.length === 1 ? "" : "s"}
          </span>
        </div>
        <p className="mt-1 text-meta leading-relaxed text-muted">
          <span className="text-foreground/85">Observation —</span> {proposal.observation}
        </p>
        <p className="mt-1 text-meta leading-relaxed text-muted">
          <span className="text-foreground/85">Proposed test —</span> {proposal.hypothesis}
        </p>
      </div>

      <ul className="divide-y divide-line/60">
        {proposal.changes.map((change, index) => {
          const path = dotted(change.path);
          const reason = protectedReason(change);
          return (
            <li key={`${path}-${index}`} className="px-3 py-2.5">
              <div className="flex items-start gap-2">
                <CheckRow
                  checked={reason === null ? selected.has(path) : false}
                  disabled={reason !== null}
                  onChange={(on) => toggle(path, on)}
                  label={change.label || describePath(change.path, change)}
                  detail={reason ? `Left alone — ${reason}.` : change.reason}
                />
                {reason && <StatusChip tone="muted">{reason === "locked" ? "Locked" : "Protected"}</StatusChip>}
              </div>

              <div className="mt-2 grid gap-1.5 sm:grid-cols-2">
                <ValueBox label="Current" value={valueText(change.current)} tone="current" />
                <ValueBox label="Proposed" value={valueText(change.proposed)} tone="proposed" />
              </div>
            </li>
          );
        })}
      </ul>

      <div className="space-y-2 border-t border-line/60 px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-eyebrow text-muted">
          {affected.length > 0 && (
            <span>
              Also changes day{affected.length === 1 ? "" : "s"} {affected.join(", ")}
            </span>
          )}
          {proposal.note && <span className="min-w-0">{proposal.note}</span>}
        </div>
        {locked.length > 0 && (
          <p className="text-eyebrow leading-snug text-muted">
            {locked.length} change{locked.length === 1 ? "" : "s"} left alone: locked text and
            finished days are records, and a revision never rewrites either.
          </p>
        )}
        {proposal.evidence.length > 0 && (
          <ul className="space-y-0.5">
            {proposal.evidence.map((item, index) => (
              <li key={index} className="flex gap-1.5 text-eyebrow leading-snug text-muted">
                <span aria-hidden className="text-muted/60">·</span>
                <span>
                  {item.label}
                  {item.source && <span className="text-muted/70"> — {item.source}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}

        {error && (
          <p role="alert" className="text-meta text-bad">
            {error}
          </p>
        )}

        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
          <button
            type="button"
            onClick={() => void apply()}
            disabled={busy !== null || selectable.length === 0}
            className="btn btn-primary h-11 w-full px-4 text-body sm:w-auto"
          >
            {busy === "apply" ? "Applying…" : `Apply selected (${selected.size})`}
          </button>
          <button
            type="button"
            onClick={() => void keepCurrent()}
            disabled={busy !== null}
            className="btn btn-ghost h-11 w-full px-3 text-meta sm:w-auto"
          >
            {busy === "keep" ? "Discarding…" : "Keep current plan"}
          </button>
          <button
            type="button"
            onClick={onLater}
            disabled={busy !== null}
            className="btn btn-ghost h-11 w-full px-3 text-meta sm:w-auto"
            title="Hides this card until you reload. The suggestion is kept."
          >
            Review later
          </button>
        </div>
      </div>
    </section>
  );
}
function ValueBox({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "current" | "proposed";
}) {
  return (
    <div
      className={`rounded-control border px-2.5 py-2 ${
        tone === "proposed"
          ? "border-good/30 bg-good/[0.06]"
          : "border-line bg-card2/50"
      }`}
    >
      <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">{label}</p>
      <p
        className={`mt-0.5 text-body leading-snug ${
          tone === "proposed" ? "text-good" : "text-muted"
        }`}
      >
        {value}
      </p>
    </div>
  );
}

/** The small card that opens results entry on days 3, 7, 10 and 14. */
export function ReviewCard({
  campaign,
  day,
  onEnter,
  onObservations,
  onLater,
  busy,
}: {
  campaign: Campaign;
  day: number;
  onEnter: () => void;
  onObservations: () => void;
  onLater: () => void;
  busy?: boolean;
}) {
  const done = campaign.checkpoints.some((checkpoint) => checkpoint.day === day);
  if (done) return null;
  return (
    <div className="rounded-panel border border-warn/25 bg-warn/[0.06] px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <StatusChip tone="warn">Review due</StatusChip>
        <p className="text-meta leading-snug">
          Day {day} is a checkpoint. Results are optional — the plan runs without them.
        </p>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={onEnter}
          disabled={busy}
          className="btn btn-primary h-11 lg:h-9 px-3 text-meta"
        >
          Enter results
        </button>
        <button
          type="button"
          onClick={onObservations}
          disabled={busy}
          className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
        >
          Use observations only
        </button>
        <button
          type="button"
          onClick={onLater}
          disabled={busy}
          className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
        >
          Remind me later
        </button>
      </div>
    </div>
  );
}

