"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Campaign, CampaignSettings } from "@/lib/types";
import { useCampaign } from "./context";
import type { SetupValues } from "./CampaignSetup";
import {
  AUDIENCE_LABELS,
  CHANNEL_ORDER,
  OBJECTIVE_LABELS,
  PRODUCTION_LABELS,
  channelLabel,
  zoneCity,
  zoneOptions,
} from "./logic";
import { Sheet } from "../ui";

/* --------------------------------------------------------------------------
 * Settings sheet
 * ------------------------------------------------------------------------ */

export function SettingsSheet({
  open,
  campaign,
  busy,
  onBuild,
  onClose,
  stage,
  error,
}: {
  open: boolean;
  campaign: Campaign;
  busy: boolean;
  onBuild: (values: SetupValues, provisional: boolean) => void;
  onClose: () => void;
  stage: string | null;
  error: string | null;
}) {
  const [values, setValues] = useState<SetupValues>(() => fromSettings(campaign.settings));
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const { replace, announce } = useCampaign();

  function set<K extends keyof SetupValues>(key: K, value: SetupValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
    setSaved(false);
  }

  async function saveSettings() {
    setSaving(true);
    setSaveError(null);
    try {
      const result = await api.saveSettings(campaign.agentId, {
        objective: values.objective,
        audience: values.audience,
        area: values.area,
        channels: values.channels,
        primaryChannel: values.primaryChannel,
        secondaryChannel: values.secondaryChannel,
        dailyMinutes: values.dailyMinutes,
        recordingBlockMinutes: values.recordingBlockMinutes,
        production: values.production,
        startDate: values.startDate,
        timeZone: values.timeZone,
        handles: values.handles,
        notes: values.notes,
      });
      replace(result.campaign);
      setSaved(true);
      announce("Settings saved.");
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "The settings could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet
      open={open}
      onClose={onClose}
      width="lg"
      title="Plan settings"
      subtitle="Changing these rebuilds the 14 days. Day edits you have saved stay in this revision until you rebuild."
    >
      <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Objective
            </span>
            <select
              value={values.objective}
              onChange={(event) => set("objective", event.target.value as SetupValues["objective"])}
              className="field h-10 w-full px-2 text-body"
            >
              {Object.entries(OBJECTIVE_LABELS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Audience
            </span>
            <select
              value={values.audience}
              onChange={(event) => set("audience", event.target.value)}
              className="field h-10 w-full px-2 text-body"
            >
              {Object.entries(AUDIENCE_LABELS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Area
            </span>
            <input
              value={values.area}
              onChange={(event) => set("area", event.target.value)}
              className="field h-10 w-full px-2 text-body"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Daily minutes
            </span>
            <input
              type="number"
              min={5}
              max={240}
              value={values.dailyMinutes}
              onChange={(event) => set("dailyMinutes", Math.max(5, Math.min(240, Number(event.target.value) || 5)))}
              className="field h-10 w-full px-2 text-body tabular-nums"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Production
            </span>
            <select
              value={values.production}
              onChange={(event) => set("production", event.target.value as SetupValues["production"])}
              className="field h-10 w-full px-2 text-body"
            >
              {Object.entries(PRODUCTION_LABELS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Start date
            </span>
            <input
              type="date"
              value={values.startDate}
              onChange={(event) => set("startDate", event.target.value)}
              className="field h-10 w-full px-2 text-body"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Time zone
            </span>
            <select
              value={values.timeZone}
              onChange={(event) => set("timeZone", event.target.value)}
              className="field h-10 w-full px-2 text-body"
            >
              {zoneOptions(values.timeZone).map((zone) => (
                <option key={zone} value={zone}>
                  {zoneCity(zone)}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
              Recording block
            </span>
            <input
              type="number"
              min={0}
              max={480}
              value={values.recordingBlockMinutes}
              onChange={(event) =>
                set("recordingBlockMinutes", Math.max(0, Math.min(480, Number(event.target.value) || 0)))
              }
              className="field h-10 w-full px-2 text-body tabular-nums"
            />
          </label>
        </div>

        <div>
          <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Channels</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {CHANNEL_ORDER.map((channel) => {
              const picked = values.channels.includes(channel);
              return (
                <button
                  key={channel}
                  type="button"
                  aria-pressed={picked}
                  onClick={() => {
                    const next = picked
                      ? values.channels.filter((item) => item !== channel)
                      : [...values.channels, channel];
                    if (next.length === 0) return;
                    setValues((current) => ({
                      ...current,
                      channels: next,
                      primaryChannel: next.includes(current.primaryChannel)
                        ? current.primaryChannel
                        : next[0],
                    }));
                  }}
                  className={`chip px-2.5 py-1 text-meta ${picked ? "chip-active" : ""}`}
                >
                  {channelLabel(channel)}
                </button>
              );
            })}
          </div>
        </div>

        {busy && (
          <p className="text-meta text-muted" aria-live="polite">
            {stage ?? "Rebuilding…"}
          </p>
        )}
        {error && <p className="text-meta text-bad">{error}</p>}
        {saveError && <p className="text-meta text-bad">{saveError}</p>}
        {saved && <p className="text-meta text-good" aria-live="polite">Settings saved.</p>}

        <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-4">
          <button
            type="button"
            onClick={() => void saveSettings()}
            disabled={busy || saving}
            className="btn btn-primary h-11 px-4 text-body"
          >
            {saving ? "Saving…" : "Save settings"}
          </button>
          <span className="max-w-[52ch] text-meta leading-snug text-muted">
            Dates and capacity move; your day copy is kept.
          </span>
        </div>

        {/* Destructive: separated from the safe save, and worded as dangerous. */}
        <div className="rounded-control border border-bad/30 bg-bad/[0.04] p-3">
          <p className="text-body font-medium text-bad">Rewrite the whole plan</p>
          <p className="mt-1 max-w-[60ch] text-meta leading-snug text-muted">
            This replaces all 14 days, including edits you have saved, with a freshly built plan.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => (confirming ? onBuild(values, false) : setConfirming(true))}
              disabled={busy}
              className="btn btn-danger h-11 lg:h-10 px-3 text-meta"
            >
              {confirming ? "Yes, rewrite the 14 days" : "Rewrite the whole plan"}
            </button>
            {confirming && (
              <>
                <button
                  type="button"
                  onClick={() => setConfirming(false)}
                  className="btn btn-ghost h-11 lg:h-10 px-3 text-meta"
                >
                  Cancel
                </button>
                <span className="text-meta text-warn">Day edits are replaced by the new plan.</span>
              </>
            )}
          </div>
        </div>
      </div>
    </Sheet>
  );
}

export function fromSettings(settings: CampaignSettings): SetupValues {
  return {
    objective: settings.objective,
    audience: settings.audience || "buyers",
    area: settings.area,
    channels: settings.channels,
    primaryChannel: settings.primaryChannel,
    secondaryChannel: settings.secondaryChannel,
    dailyMinutes: settings.dailyMinutes,
    recordingBlockMinutes: settings.recordingBlockMinutes,
    production: settings.production,
    startDate: settings.startDate,
    timeZone: settings.timeZone,
    handles: settings.handles ?? {},
    notes: settings.notes,
  };
}
