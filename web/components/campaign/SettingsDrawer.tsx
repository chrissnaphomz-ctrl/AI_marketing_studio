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

/* --------------------------------------------------------------------------
 * Settings drawer
 * ------------------------------------------------------------------------ */

export function SettingsDrawer({
  campaign,
  busy,
  onBuild,
  onClose,
  stage,
  error,
}: {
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
    <section className="border-b border-line/70 bg-card2/30 px-4 py-3" aria-label="Campaign settings">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[12px] font-semibold">Plan settings</h3>
        <button type="button" onClick={onClose} className="btn btn-ghost h-8 px-2.5 text-[11px]">
          Close
        </button>
      </div>
      <p className="mt-1 text-[11px] leading-snug text-muted">
        Changing these rebuilds the 14 days. Day edits you have saved stay in this revision until
        you rebuild.
      </p>

      <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Objective
          </span>
          <select
            value={values.objective}
            onChange={(event) => set("objective", event.target.value as SetupValues["objective"])}
            className="field h-9 w-full px-2 text-[12px]"
          >
            {Object.entries(OBJECTIVE_LABELS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Audience
          </span>
          <select
            value={values.audience}
            onChange={(event) => set("audience", event.target.value)}
            className="field h-9 w-full px-2 text-[12px]"
          >
            {Object.entries(AUDIENCE_LABELS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Area
          </span>
          <input
            value={values.area}
            onChange={(event) => set("area", event.target.value)}
            className="field h-9 w-full px-2 text-[12px]"
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Daily minutes
          </span>
          <input
            type="number"
            min={5}
            max={240}
            value={values.dailyMinutes}
            onChange={(event) => set("dailyMinutes", Math.max(5, Math.min(240, Number(event.target.value) || 5)))}
            className="field h-9 w-full px-2 text-[12px] tabular-nums"
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Production
          </span>
          <select
            value={values.production}
            onChange={(event) => set("production", event.target.value as SetupValues["production"])}
            className="field h-9 w-full px-2 text-[12px]"
          >
            {Object.entries(PRODUCTION_LABELS).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Start date
          </span>
          <input
            type="date"
            value={values.startDate}
            onChange={(event) => set("startDate", event.target.value)}
            className="field h-9 w-full px-2 text-[12px]"
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
            Time zone
          </span>
          <select
            value={values.timeZone}
            onChange={(event) => set("timeZone", event.target.value)}
            className="field h-9 w-full px-2 text-[12px]"
          >
            {zoneOptions(values.timeZone).map((zone) => (
              <option key={zone} value={zone}>
                {zoneCity(zone)}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[9.5px] tracking-[0.12em] text-muted uppercase">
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
            className="field h-9 w-full px-2 text-[12px] tabular-nums"
          />
        </label>
      </div>

      <div className="mt-2">
        <p className="text-[9.5px] tracking-[0.12em] text-muted uppercase">Channels</p>
        <div className="mt-1 flex flex-wrap gap-1.5">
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
                className={`chip px-2.5 py-1 text-[11px] ${picked ? "chip-active" : ""}`}
              >
                {channelLabel(channel)}
              </button>
            );
          })}
        </div>
      </div>

      {busy && (
        <p className="mt-2 text-[11px] text-muted" aria-live="polite">
          {stage ?? "Rebuilding…"}
        </p>
      )}
      {error && <p className="mt-2 text-[11px] text-bad">{error}</p>}
      {saveError && <p className="mt-2 text-[11px] text-bad">{saveError}</p>}
      {saved && <p className="mt-2 text-[11px] text-good" aria-live="polite">Settings saved.</p>}

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => void saveSettings()}
          disabled={busy || saving}
          className="btn btn-primary h-9 px-3 text-[12px]"
        >
          {saving ? "Saving…" : "Save settings"}
        </button>
        <span className="text-[10px] leading-snug text-muted">
          Dates and capacity move; your day copy is kept.
        </span>
        <button
          type="button"
          onClick={() => (confirming ? onBuild(values, false) : setConfirming(true))}
          disabled={busy}
          className={`btn h-9 px-3 text-[12px] ${confirming ? "btn-ghost border-bad/50 text-bad" : "btn-ghost"}`}
        >
          {confirming ? "Yes, rewrite the 14 days" : "…or rewrite the whole plan"}
        </button>
        {confirming && (
          <>
            <button
              type="button"
              onClick={() => setConfirming(false)}
              className="btn btn-ghost h-9 px-2.5 text-[11px]"
            >
              Cancel
            </button>
            <span className="text-[10px] text-warn">Day edits are replaced by the new plan.</span>
          </>
        )}
      </div>
    </section>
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
