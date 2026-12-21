"use client";

import { useMemo, useState } from "react";
import type {
  AgentPayload,
  CampaignObjective,
  CampaignProduction,
  ChannelId,
} from "@/lib/types";
import {
  AUDIENCE_LABELS,
  canonicalTimeZone,
  CHANNEL_ORDER,
  OBJECTIVE_LABELS,
  PRODUCTION_LABELS,
  channelLabel,
  formatDate,
  localClock,
  todayIso,
  minutesText,
  zoneCity,
  zoneOptions,
} from "./logic";
import { StatusChip } from "../ui";

/**
 * The first-visit form: what the plan needs to know, prefilled from the record,
 * with the projected effort shown against the agent's own capacity before they
 * press Build. Nothing here triggers enrichment — it only records decisions.
 */

export type SetupValues = {
  objective: CampaignObjective;
  audience: string;
  area: string;
  channels: ChannelId[];
  primaryChannel: ChannelId;
  secondaryChannel: ChannelId | null;
  dailyMinutes: number;
  recordingBlockMinutes: number;
  production: CampaignProduction;
  startDate: string;
  timeZone: string;
  handles: Record<string, string>;
  notes: string;
};

export function CampaignSetup({
  agent,
  initial,
  onBuild,
  building,
  stage,
  buildError,
}: {
  agent: AgentPayload;
  initial: SetupValues;
  onBuild: (values: SetupValues, provisional: boolean) => void;
  building: boolean;
  stage: string | null;
  buildError: string | null;
}) {
  const [values, setValues] = useState<SetupValues>(initial);
  const [showOptional, setShowOptional] = useState(false);
  const [touched, setTouched] = useState(false);

  const missing = useMemo(() => missingFields(values), [values]);
  const projected = useMemo(() => projectEffort(values), [values]);
  const zones = zoneOptions(values.timeZone);

  const handleCandidates = Object.entries(agent.social ?? {})
    .filter(([key, value]) => {
      if (typeof value !== "string" || !value.trim()) return false;
      return (
        /(instagramHandle|tiktokHandle|facebookUrl|linkedinUrl|website)$/.test(key)
      );
    })
    .map(([key, value]) => ({ key, value: value as string }));

  function set<K extends keyof SetupValues>(key: K, value: SetupValues[K]) {
    setTouched(true);
    setValues((current) => ({ ...current, [key]: value }));
  }

  function toggleChannel(channel: ChannelId) {
    const picked = values.channels.includes(channel)
      ? values.channels.filter((item) => item !== channel)
      : [...values.channels, channel];
    if (picked.length === 0) return;
    const primary = picked.includes(values.primaryChannel) ? values.primaryChannel : picked[0];
    const secondary = picked.find((item) => item !== primary) ?? null;
    setTouched(true);
    setValues((current) => ({
      ...current,
      channels: picked,
      primaryChannel: primary,
      secondaryChannel: secondary,
    }));
  }

  function submit(provisional: boolean) {
    onBuild(values, provisional);
  }

  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-title leading-tight font-semibold tracking-tight sm:text-title">
            Build your 14-day plan
          </h2>
          <StatusChip tone="accent">{agent.name}</StatusChip>
        </div>
        <p className="text-meta leading-relaxed text-muted">
          {values.area || "Your service area"} · data checked{" "}
          {agent.socialFetchedAt ? relative(agent.socialFetchedAt) : "not yet"}. These
          answers shape the schedule. You can change them later.
        </p>
      </header>

      <div className="grid gap-3 lg:grid-cols-2">
        {/* Objective */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Objective
          </legend>
          <div className="grid gap-1.5">
            {(Object.keys(OBJECTIVE_LABELS) as CampaignObjective[]).map((key) => (
              <label
                key={key}
                className={`flex min-h-11 cursor-pointer items-start gap-2 rounded-control border px-2.5 py-2 ${
                  values.objective === key
                    ? "border-accentsoft/55 bg-accent/12"
                    : "border-line hover:bg-card2"
                }`}
              >
                <input
                  type="radio"
                  name="objective"
                  checked={values.objective === key}
                  onChange={() => set("objective", key)}
                  className="mt-0.5 h-4 w-4 accent-[var(--accent)]"
                />
                <span className="min-w-0">
                  <span className="block text-meta font-medium">
                    {OBJECTIVE_LABELS[key]}
                  </span>
                  <span className="mt-0.5 block text-eyebrow leading-snug text-muted">
                    {objectiveHint(key)}
                  </span>
                </span>
              </label>
            ))}
          </div>
          <p className="mt-1.5 text-eyebrow leading-snug text-muted">
            Recommended when evidence is thin: <span className="text-foreground/80">Visibility</span>{" "}
            — discovery can be measured in a week, inquiries usually need two.
          </p>
        </fieldset>

        {/* Audience and area */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Audience and area
          </legend>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Audience
            </span>
            <select
              value={values.audience}
              onChange={(event) => set("audience", event.target.value)}
              className="field h-9 w-full px-2 text-meta"
            >
              {Object.entries(AUDIENCE_LABELS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="mt-2 block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Service area
            </span>
            <input
              value={values.area}
              onChange={(event) => set("area", event.target.value)}
              placeholder="City, ST"
              className="field h-9 w-full px-2 text-meta"
            />
          </label>
          <p className="mt-1.5 text-eyebrow leading-snug text-muted">
            Prefilled from the MLS record. Use the area you actually serve.
          </p>
        </fieldset>

        {/* Accounts */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3 lg:col-span-2">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Accounts
          </legend>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {CHANNEL_ORDER.map((channel) => {
              const picked = values.channels.includes(channel);
              const handle = values.handles[channel] ?? "";
              return (
                <div
                  key={channel}
                  className={`rounded-control border px-2.5 py-2 ${
                    picked ? "border-accentsoft/45 bg-accent/[0.07]" : "border-line"
                  }`}
                >
                  <label className="flex min-h-11 cursor-pointer items-center gap-2 lg:min-h-0">
                    <input
                      type="checkbox"
                      checked={picked}
                      onChange={() => toggleChannel(channel)}
                      className="h-4 w-4 accent-[var(--accent)]"
                    />
                    <span className="text-meta font-medium">{channelLabel(channel)}</span>
                    {picked && channel === values.primaryChannel && (
                      <StatusChip tone="accent">Primary</StatusChip>
                    )}
                    {picked && channel === values.secondaryChannel && (
                      <StatusChip tone="muted">Secondary</StatusChip>
                    )}
                  </label>
                  {picked && (
                    <input
                      value={handle}
                      onChange={(event) =>
                        set("handles", { ...values.handles, [channel]: event.target.value })
                      }
                      placeholder="Handle or link (optional)"
                      aria-label={`${channelLabel(channel)} handle`}
                      className="field mt-1.5 h-8 w-full px-2 text-meta"
                    />
                  )}
                </div>
              );
            })}
          </div>
          {handleCandidates.length > 0 && (
            <p className="mt-1.5 text-eyebrow leading-snug text-muted">
              On file: {handleCandidates.map((item) => item.value).join(" · ")}. An
              unconfirmed match stays out of factual claims.
            </p>
          )}
        </fieldset>

        {/* Capacity */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Capacity
          </legend>
          <div className="grid gap-2 sm:grid-cols-2">
            <NumberInput
              label="Daily minutes"
              value={values.dailyMinutes}
              onChange={(value) => set("dailyMinutes", value)}
              min={5}
              max={240}
            />
            <NumberInput
              label="Recording block"
              value={values.recordingBlockMinutes}
              onChange={(value) => set("recordingBlockMinutes", value)}
              min={0}
              max={480}
              suffix="min"
            />
          </div>
          <div className="mt-2 rounded-control border border-line/60 bg-card px-2.5 py-2">
            <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">
              Projected effort
            </p>
            <p className="mt-0.5 text-meta leading-snug">
              About {minutesText(projected.total)} across 14 days, including{" "}
              {projected.recordings} recording block
              {projected.recordings === 1 ? "" : "s"}.{" "}
              {projected.total <= projected.available ? (
                <span className="text-good">Fits your {minutesText(projected.available)} budget.</span>
              ) : (
                <span className="text-warn">
                  Your plan is capped at {minutesText(projected.available)} — it will use fewer
                  releases or recording blocks to stay within your capacity.
                </span>
              )}
            </p>
          </div>
        </fieldset>

        {/* Calendar */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Calendar
          </legend>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Start date
            </span>
            <input
              type="date"
              value={values.startDate}
              onChange={(event) => set("startDate", event.target.value)}
              className="field h-9 w-full px-2 text-meta"
            />
          </label>
          <label className="mt-2 block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Time zone
            </span>
            <select
              value={values.timeZone}
              onChange={(event) => set("timeZone", event.target.value)}
              className="field h-9 w-full px-2 text-meta"
            >
              {zones.map((zone) => (
                <option key={zone} value={zone}>
                  {zoneCity(zone)} ({zone})
                </option>
              ))}
            </select>
          </label>
          <p className="mt-1.5 text-eyebrow leading-snug text-muted">
            Local now: {localClock(values.timeZone) || "—"}. The plan runs{" "}
            {formatDate(values.startDate)} – {formatDate(endDate(values.startDate))}.
          </p>
        </fieldset>

        {/* Production */}
        <fieldset className="rounded-panel border border-line bg-card2/40 p-3 lg:col-span-2">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Production
          </legend>
          <div className="grid gap-1.5 sm:grid-cols-3">
            {(Object.keys(PRODUCTION_LABELS) as CampaignProduction[]).map((key) => (
              <label
                key={key}
                className={`flex min-h-11 cursor-pointer items-center gap-2 rounded-control border px-2.5 py-2 ${
                  values.production === key
                    ? "border-accentsoft/55 bg-accent/12"
                    : "border-line hover:bg-card2"
                }`}
              >
                <input
                  type="radio"
                  name="production"
                  checked={values.production === key}
                  onChange={() => set("production", key)}
                  className="h-4 w-4 accent-[var(--accent)]"
                />
                <span className="text-meta">{PRODUCTION_LABELS[key]}</span>
              </label>
            ))}
          </div>
          <p className="mt-1.5 text-eyebrow leading-snug text-muted">
            Text only needs no camera and still produces a teaser from branded cards.
          </p>
        </fieldset>

        <fieldset className="rounded-panel border border-line bg-card2/40 p-3 lg:col-span-2">
          <legend className="px-1 text-eyebrow tracking-[0.14em] text-muted uppercase">
            Optional
          </legend>
          <button
            type="button"
            onClick={() => setShowOptional((current) => !current)}
            className="-my-3 inline-flex min-h-11 items-center py-3 text-meta text-accentsoft hover:underline lg:my-0 lg:min-h-0 lg:py-0"
            aria-expanded={showOptional}
          >
            {showOptional ? "Hide notes" : "Add a note for the planner"}
          </button>
          {showOptional && (
            <textarea
              value={values.notes}
              onChange={(event) => set("notes", event.target.value)}
              rows={2}
              maxLength={600}
              placeholder="Anything that changes what is realistic, e.g. no listings on hand"
              className="field mt-2 w-full px-2.5 py-2 text-meta"
            />
          )}
        </fieldset>
      </div>

      {buildError && (
        <p role="alert" className="rounded-control border border-bad/35 bg-bad/[0.06] px-3 py-2 text-meta text-bad">
          {buildError}
        </p>
      )}

      {building && (
        <div className="rounded-control border border-line bg-card2/40 px-3 py-2.5" aria-live="polite">
          <p className="text-meta font-medium">{stage ?? "Building your plan…"}</p>
          <p className="mt-0.5 text-eyebrow text-muted">
            You can leave this page and come back; the build continues.
          </p>
          <div className="mt-2 space-y-1.5" aria-hidden>
            <div className="shimmer h-2.5 w-full rounded" />
            <div className="shimmer h-2.5 w-3/4 rounded" />
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <button
          type="button"
          onClick={() => submit(missing.length === 0)}
          disabled={building}
          className="btn btn-primary h-11 px-5 text-meta"
        >
          {building ? "Building…" : "Build my 14-day plan"}
        </button>
        {missing.length > 0 && (
          <button
            type="button"
            onClick={() => submit(true)}
            disabled={building}
            className="btn btn-ghost h-11 px-4 text-meta"
          >
            Use provisional plan
          </button>
        )}
        <p className="text-eyebrow leading-snug text-muted">
          {missing.length > 0
            ? `Assumption: ${missing.join("; ")}. The provisional plan names what to confirm.`
            : touched
              ? "Your changes are kept."
              : "Everything is prefilled — press Build to start."}
        </p>
      </div>
    </div>
  );
}

function NumberInput({
  label,
  value,
  onChange,
  min,
  max,
  suffix,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min: number;
  max: number;
  suffix?: string;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
        {label}
      </span>
      <div className="flex items-center gap-1">
        <input
          type="number"
          min={min}
          max={max}
          value={Number.isFinite(value) ? value : min}
          onChange={(event) => {
            const parsed = Number(event.target.value);
            onChange(Number.isFinite(parsed) ? Math.max(min, Math.min(max, parsed)) : min);
          }}
          className="field h-9 w-full px-2 text-meta tabular-nums"
        />
        {suffix && <span className="text-eyebrow text-muted">{suffix}</span>}
      </div>
    </label>
  );
}

/** What still has to be assumed to build a plan from these answers. */
function missingFields(values: SetupValues): string[] {
  const missing: string[] = [];
  if (!values.area.trim()) missing.push("service area");
  if (!values.startDate) missing.push("start date");
  if (values.channels.length === 0) missing.push("a channel");
  if (Object.keys(values.handles).length === 0)
    missing.push("no confirmed handle — the plan uses provisional tests");
  return missing;
}

/** A rough desired production pattern compared with the hard 14-day capacity. */
function projectEffort(values: SetupValues) {
  const daily = values.dailyMinutes * 14;
  const recordings =
    values.production === "text-only" ? 2 : values.production === "voiceover" ? 3 : 4;
  const total = daily + recordings * Math.max(0, values.recordingBlockMinutes - values.dailyMinutes);
  return { total, recordings, available: values.dailyMinutes * 14 };
}

function objectiveHint(objective: CampaignObjective): string {
  switch (objective) {
    case "visibility":
      return "Get in front of people who do not follow you yet.";
    case "recognition":
      return "Make a name for a specific kind of local question.";
    case "inquiries":
      return "Turn attention into conversations about a property or service.";
  }
}

function endDate(start: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(start)) return start;
  const [year, month, day] = start.split("-").map(Number);
  const date = new Date(year, month - 1, day + 13, 12, 0, 0);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

function relative(at: number): string {
  const ms = at < 1e12 ? at * 1000 : at;
  const minutes = Math.round((Date.now() - ms) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

/**
 * First-visit defaults, derived here so the form opens filled in even before a
 * campaign exists. The server's `default_settings` is the same rule; this copy
 * only decides what the form shows.
 */
export function setupFromAgent(agent: AgentPayload): SetupValues {
  const social = agent.social;
  const handles: Record<string, string> = {};
  if (social?.instagramHandle) handles.instagram = social.instagramHandle;
  if (social?.tiktokHandle) handles.tiktok = social.tiktokHandle;
  if (social?.facebookUrl) handles.facebook = social.facebookUrl;
  if (social?.linkedinUrl) handles.linkedin = social.linkedinUrl;

  const area = [agent.city, agent.state].filter(Boolean).join(", ");
  const channels = (["instagram", "facebook"] as const).filter(
    (channel) => channel in handles,
  );
  const picked = channels.length > 0 ? [...channels] : (["instagram"] as SetupValues["channels"]);

  const browserZone =
    typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  const timeZone = canonicalTimeZone(browserZone) || "America/Chicago";

  return {
    objective: "visibility",
    audience: "buyers",
    area,
    channels: picked,
    primaryChannel: picked[0],
    secondaryChannel: picked[1] ?? null,
    dailyMinutes: 20,
    recordingBlockMinutes: 60,
    production: "on-camera",
    startDate: todayIso(timeZone),
    timeZone,
    handles,
    notes: "",
  };
}
