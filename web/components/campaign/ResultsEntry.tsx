"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Campaign, ChannelId, MetricRow } from "@/lib/types";
import { CHANNEL_ORDER, channelLabel, rateText } from "./logic";
import { StatusChip } from "../ui";

/**
 * Manual results for a checkpoint day.
 *
 * Every field is a string in the form so "empty" survives as empty — an
 * untouched box is sent as `null` ("I did not look"), and a typed 0 is sent as
 * 0. Negatives are rejected here before the server sees them.
 */

const METRIC_FIELDS: Array<{
  key: MetricField;
  label: string;
  unit?: string;
  hint?: string;
}> = [
  { key: "hoursLive", label: "Hours live", unit: "h", hint: "How long the post has been up" },
  { key: "reach", label: "Reach", hint: "Accounts reached" },
  { key: "nonFollowerReach", label: "Non-follower reach", hint: "The number that matters for discovery" },
  { key: "watchTimeSeconds", label: "Watch time", unit: "s", hint: "Total seconds watched" },
  { key: "saves", label: "Saves" },
  { key: "shares", label: "Shares" },
  { key: "profileVisits", label: "Profile visits" },
  { key: "follows", label: "Follows" },
  { key: "inquiries", label: "Inquiries" },
];

type MetricField =
  | "hoursLive"
  | "reach"
  | "nonFollowerReach"
  | "watchTimeSeconds"
  | "saves"
  | "shares"
  | "profileVisits"
  | "follows"
  | "inquiries";

type RowDraft = { channel: ChannelId; postId: string; notes: string } & Record<MetricField, string>;

function emptyRow(channel: ChannelId): RowDraft {
  return {
    channel,
    postId: "",
    notes: "",
    hoursLive: "",
    reach: "",
    nonFollowerReach: "",
    watchTimeSeconds: "",
    saves: "",
    shares: "",
    profileVisits: "",
    follows: "",
    inquiries: "",
  };
}

export function ResultsEntry({
  campaign,
  day,
  onDone,
  onCancel,
  initialFocus = "numbers",
}: {
  campaign: Campaign;
  day: number;
  onDone: (campaign: Campaign, deltas: import("@/lib/types").MetricDelta[]) => void;
  onCancel: () => void;
  /** "observations" focuses the note box, for the observations-only route. */
  initialFocus?: "numbers" | "observations";
}) {
  const available = useMemo<ChannelId[]>(() => {
    const used = new Set<ChannelId>();
    for (const item of campaign.days) {
      for (const placement of item.placements) used.add(placement.channel);
    }
    for (const channel of campaign.settings.channels) used.add(channel);
    const ordered = CHANNEL_ORDER.filter((channel) => used.has(channel));
    return ordered.length > 0 ? ordered : ["instagram"];
  }, [campaign]);

  const [rows, setRows] = useState<RowDraft[]>(() => [
    emptyRow(available[0] ?? "instagram"),
  ]);
  const [observations, setObservations] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const observationsBox = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (initialFocus === "observations") {
      observationsBox.current?.focus();
      observationsBox.current?.scrollIntoView({ block: "center" });
    }
  }, [initialFocus]);

  function update(index: number, key: keyof RowDraft, value: string) {
    setRows((current) =>
      current.map((row, position) => (position === index ? { ...row, [key]: value } : row)),
    );
    setFieldErrors((current) => {
      const next = { ...current };
      delete next[`${index}-${key}`];
      return next;
    });
  }

  function validate(): Record<string, string> {
    const errors: Record<string, string> = {};
    rows.forEach((row, index) => {
      for (const field of METRIC_FIELDS) {
        const raw = row[field.key].trim();
        if (!raw) continue;
        const value = Number(raw);
        if (!Number.isFinite(value)) {
          errors[`${index}-${field.key}`] = "Enter a number";
          continue;
        }
        if (value < 0) {
          errors[`${index}-${field.key}`] = "Cannot be negative";
          continue;
        }
        if (field.key !== "hoursLive" && field.key !== "watchTimeSeconds" && !Number.isInteger(value)) {
          errors[`${index}-${field.key}`] = "Whole numbers only";
        }
      }
    });
    return errors;
  }

  async function submit() {
    const errors = validate();
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      setError("Check the highlighted numbers. Empty fields stay empty — they are not zero.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const metrics: MetricRow[] = rows.map((row) => ({
        channel: row.channel,
        postId: row.postId.trim(),
        hoursLive: numberOrNull(row.hoursLive),
        reach: countOrNull(row.reach),
        nonFollowerReach: countOrNull(row.nonFollowerReach),
        watchTimeSeconds: numberOrNull(row.watchTimeSeconds),
        saves: countOrNull(row.saves),
        shares: countOrNull(row.shares),
        profileVisits: countOrNull(row.profileVisits),
        follows: countOrNull(row.follows),
        inquiries: countOrNull(row.inquiries),
        notes: row.notes.trim(),
      }));
      const result = await api.addCheckpoint(campaign.agentId, {
        day,
        metrics,
        observations: observations.trim(),
      });
      onDone(result.campaign, result.deltas);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The results could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function observationsOnly() {
    if (!observations.trim()) {
      setError("Write one observation first, or enter at least one number.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.addCheckpoint(campaign.agentId, {
        day,
        metrics: [],
        observations: observations.trim(),
      });
      onDone(result.campaign, result.deltas);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The observations could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-heading font-semibold tracking-tight">
            Results for day {day}
          </h3>
          <p className="mt-0.5 text-meta leading-snug text-muted">
            Enter what the app actually showed. Leave a field blank if you did not look —
            blank is not the same as zero.
          </p>
        </div>
        <button type="button" onClick={onCancel} className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta">
          Close
        </button>
      </div>

      <ul className="space-y-2">
        {rows.map((row, index) => (
          <li key={index} className="@container rounded-panel border border-line bg-card2/40 p-3 sm:p-4">
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-[140px] flex-1">
                <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
                  Channel
                </span>
                <select
                  value={row.channel}
                  onChange={(event) => update(index, "channel", event.target.value)}
                  className="field h-9 w-full px-2 text-meta"
                >
                  {available.map((channel) => (
                    <option key={channel} value={channel}>
                      {channelLabel(channel)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="min-w-[140px] flex-1">
                <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
                  Post (optional)
                </span>
                <input
                  value={row.postId}
                  onChange={(event) => update(index, "postId", event.target.value)}
                  placeholder="Link or short id"
                  className="field h-9 w-full px-2 text-meta"
                />
              </label>
              {rows.length > 1 && (
                <button
                  type="button"
                  onClick={() => setRows((current) => current.filter((_, position) => position !== index))}
                  className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta text-muted hover:text-bad"
                >
                  Remove
                </button>
              )}
            </div>

            <div className="mt-3 grid grid-cols-1 gap-2 @sm:grid-cols-2 @3xl:grid-cols-3">
              {METRIC_FIELDS.map((field) => {
                const key = `${index}-${field.key}`;
                const error = fieldErrors[key];
                return (
                  <label key={field.key} className="block">
                    <span className="mb-0.5 flex items-baseline justify-between gap-1">
                      <span className="text-eyebrow tracking-[0.1em] text-muted uppercase">
                        {field.label}
                      </span>
                      {field.unit && (
                        <span className="text-eyebrow text-muted/70">in {field.unit}</span>
                      )}
                    </span>
                    <input
                      value={row[field.key]}
                      onChange={(event) => update(index, field.key, event.target.value)}
                      inputMode="decimal"
                      aria-invalid={error ? true : undefined}
                      aria-label={`${channelLabel(row.channel)} ${field.label}${field.unit ? ` in ${field.unit}` : ""} — leave blank if not measured`}
                      className={`field h-10 w-full px-2 text-body tabular-nums ${error ? "border-bad/60" : ""}`}
                    />
                    {error && <span className="mt-0.5 block text-meta text-bad">{error}</span>}
                  </label>
                );
              })}
            </div>
            <p className="mt-2 text-meta leading-snug text-muted">
              Blank means not measured — blank is not zero. A typed 0 is a measured zero.
            </p>

            <label className="mt-2 block">
              <span className="mb-0.5 block text-eyebrow tracking-[0.1em] text-muted uppercase">
                Notes for this post
              </span>
              <input
                value={row.notes}
                onChange={(event) => update(index, "notes", event.target.value)}
                placeholder="What you noticed, in your own words"
                className="field h-9 w-full px-2 text-meta"
              />
            </label>
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => setRows((current) => [...current, emptyRow(available[0] ?? "instagram")])}
          className="btn btn-ghost h-11 lg:h-9 px-2.5 text-meta"
        >
          + Another channel
        </button>
        <span className="text-eyebrow text-muted">
          Each channel is compared on its own; audiences are never added together.
        </span>
      </div>

      <label className="block">
        <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
          Observations
        </span>
        <textarea
          ref={observationsBox}
          value={observations}
          onChange={(event) => setObservations(event.target.value)}
          rows={3}
          maxLength={1200}
          placeholder="What did viewers save, reply to or ask? What could not be measured?"
          className="field w-full px-3 py-2 text-body leading-relaxed"
        />
      </label>

      {error && (
        <p role="alert" className="text-meta leading-snug text-bad">
          {error}
        </p>
      )}

      {/* Sticky on a phone: the save action stays reachable under a long list. */}
      <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-2 border-t border-line bg-background/95 px-1 pt-3 pb-[calc(0.5rem+env(safe-area-inset-bottom))] backdrop-blur">
        <button
          type="button"
          onClick={() => void submit()}
          disabled={busy}
          className="btn btn-primary h-11 flex-1 px-4 text-body sm:flex-none"
        >
          {busy ? "Saving…" : "Save results"}
        </button>
        <button
          type="button"
          onClick={() => void observationsOnly()}
          disabled={busy}
          className="btn btn-ghost h-11 px-3 text-meta"
        >
          Use observations only
        </button>
      </div>
    </div>
  );
}

/** An empty box is "not checked" — null, not zero. */
function numberOrNull(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : null;
}

function countOrNull(raw: string): number | null {
  const value = numberOrNull(raw);
  return value === null ? null : Math.round(value);
}

/* -------------------------------------------------------------------------- */

export function DeltasTable({ deltas }: { deltas: import("@/lib/types").MetricDelta[] }) {
  if (deltas.length === 0) return null;
  return (
    <div className="rounded-panel border border-line bg-card2/40 p-3">
      <h4 className="text-eyebrow tracking-[0.14em] text-muted uppercase">
        Like-for-like change
      </h4>
      <ul className="mt-1.5 space-y-1">
        {deltas.map((delta, index) => {
          const rate = rateText(delta.rate);
          return (
            <li
              key={`${delta.channel}-${delta.metric}-${index}`}
              className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-meta"
            >
              <span className="text-muted">{channelLabel(delta.channel)}</span>
              <span>{metricLabel(delta.metric)}</span>
              <span className="tabular-nums">
                {delta.baseline === null ? "—" : delta.baseline} → {delta.current}
              </span>
              {rate ? (
                <StatusChip tone={delta.delta !== null && delta.delta >= 0 ? "good" : "bad"}>
                  {rate}
                </StatusChip>
              ) : (
                <span className="text-eyebrow text-muted">{delta.note || "no rate"}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function metricLabel(field: string): string {
  const found = METRIC_FIELDS.find((item) => item.key === field);
  return found ? found.label : field;
}
