"use client";

import type { CampaignAudit, CampaignSettings, ChannelAudit } from "@/lib/types";
import {
  BOTTLENECK_LABELS,
  CHANNEL_LABELS,
  CHANNEL_STATUS,
  channelLabel,
} from "./logic";
import { StatusChip } from "../ui";

/**
 * The presence tab leads with the three-line diagnosis, then one row per
 * platform. `null`/unknown is never printed as zero: an unchecked source says
 * "Couldn’t check" and a measured zero says 0.
 */
export function PresenceReview({
  audit,
  settings,
  onOpenDay,
  firstVideoDay,
}: {
  audit: CampaignAudit;
  settings: CampaignSettings;
  onOpenDay?: () => void;
  firstVideoDay?: number | null;
}) {
  const confirmed = audit.channels.filter((channel) => channel.status === "confirmed");

  return (
    <div className="space-y-4">
      <section aria-labelledby="presence-diagnosis" className="space-y-2">
        <h2
          id="presence-diagnosis"
          className="text-[20px] leading-tight font-semibold tracking-tight sm:text-[23px]"
        >
          {BOTTLENECK_LABELS[audit.bottleneck] ?? "What the evidence suggests"}
        </h2>
        <p className="text-[13px] leading-relaxed">
          {audit.summary || "There is not enough public evidence yet to name a constraint."}
        </p>
        {audit.action && (
          <p className="rounded-lg border border-accentsoft/25 bg-accent/[0.07] px-3 py-2 text-[12.5px] leading-snug">
            <span className="mr-1.5 text-[9.5px] tracking-[0.12em] text-accentsoft uppercase">
              The one action
            </span>
            {audit.action}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2 text-[10.5px] text-muted">
          <StatusChip
            tone={
              audit.confidence === "high" ? "good" : audit.confidence === "medium" ? "accent" : "warn"
            }
          >
            {audit.confidence === "low" ? "Low confidence — provisional" : `${cap(audit.confidence)} confidence`}
          </StatusChip>
          <span>
            {confirmed.length} of {audit.channels.length} channel
            {audit.channels.length === 1 ? "" : "s"} confirmed
          </span>
          {firstVideoDay && onOpenDay && (
            <button
              type="button"
              onClick={onOpenDay}
              className="btn btn-ghost ml-auto h-8 px-2.5 text-[11px]"
            >
              Open the first video day
            </button>
          )}
        </div>
      </section>

      <section aria-labelledby="presence-channels" className="space-y-2">
        <h3
          id="presence-channels"
          className="text-[10px] tracking-[0.14em] text-muted uppercase"
        >
          Channels checked
        </h3>
        {audit.channels.length === 0 ? (
          <p className="rounded-lg border border-line/70 bg-card2/40 px-3 py-2 text-[12px] leading-snug text-muted">
            No channel was reachable this session. The plan below is provisional, and the
            Presence tab will say so until a source answers.
          </p>
        ) : (
          <ul className="space-y-1.5">
            {audit.channels.map((channel) => (
              <ChannelRow key={channel.channel} channel={channel} />
            ))}
          </ul>
        )}
      </section>

      <div className="grid gap-2 sm:grid-cols-2">
        {audit.unknowns.length > 0 && (
          <ListBlock title="Not checked" items={audit.unknowns} tone="warn" />
        )}
        {audit.assumptions.length > 0 && (
          <ListBlock title="Assumptions" items={audit.assumptions} />
        )}
        {audit.evidence.length > 0 && (
          <div className="sm:col-span-2">
            <ListBlock
              title="Evidence used"
              items={audit.evidence.map((item) =>
                item.source ? `${item.label} — ${item.source}` : item.label,
              )}
            />
          </div>
        )}
      </div>

      <p className="border-t border-line/60 pt-2 text-[10.5px] leading-relaxed text-muted">
        Unchecked is not empty. A source that could not be read is recorded as “Couldn’t
        check”, and only a measured zero is printed as 0. Handles in{" "}
        {settings.handles && Object.keys(settings.handles).length > 0
          ? Object.entries(settings.handles)
              .map(([key, value]) => `${CHANNEL_LABELS[key] ?? key} ${value}`)
              .join(", ")
          : "the settings"}
        .
      </p>
    </div>
  );
}

function ChannelRow({ channel }: { channel: ChannelAudit }) {
  const status = CHANNEL_STATUS[channel.status] ?? {
    label: channel.status,
    tone: "muted" as const,
  };

  return (
    <li className="rounded-xl border border-line bg-card2/40">
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-start justify-between gap-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
          <div className="flex min-w-0 items-start gap-2">
            <span aria-hidden className="mt-0.5 text-[9px] text-muted transition-transform group-open:rotate-90">
              ▸
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[12.5px] font-medium">
                  {channel.label || channelLabel(channel.channel)}
                </span>
                <StatusChip tone={status.tone}>{status.label}</StatusChip>
                <span className="text-[9.5px] tracking-wide text-muted uppercase">
                  {channel.confidence} confidence
                </span>
              </div>
              <p className="mt-0.5 text-[11px] text-muted">
                {channel.handle && <span className="tabular-nums">{channel.handle}</span>}
                {channel.handle && channel.match && " · "}
                {channel.match}
              </p>
              {channel.observed && (
                <p className="mt-0.5 text-[11px] leading-snug text-muted/90">{channel.observed}</p>
              )}
            </div>
          </div>
          {channel.nextAction && (
            <span className="shrink-0 text-right text-[10.5px] text-accentsoft/90">
              {channel.nextAction}
            </span>
          )}
        </summary>

        <div className="space-y-2 border-t border-line/70 px-3 py-2.5">
          <dl className="grid gap-2 sm:grid-cols-2">
            <Detail label="Last checked" value={channel.lastChecked || "Not recorded"} />
            <Detail
              label="Sample size"
              value={
                channel.sampleSize === null
                  ? "Not checked"
                  : channel.sampleSize === 0
                    ? "0 — the source answered and found nothing"
                    : String(channel.sampleSize)
              }
            />
            {channel.strength && <Detail label="What works" value={channel.strength} />}
            {channel.gap && <Detail label="What is missing" value={channel.gap} />}
          </dl>

          {channel.missing.length > 0 && (
            <div>
              <p className="text-[9.5px] tracking-[0.12em] text-muted uppercase">
                Unavailable
              </p>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {channel.missing.map((item) => (
                  <li key={item}>
                    <StatusChip tone="muted">{item}</StatusChip>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {channel.sources.length > 0 && (
            <div>
              <p className="text-[9.5px] tracking-[0.12em] text-muted uppercase">Sources</p>
              <ul className="mt-1 space-y-1">
                {channel.sources.map((source) => (
                  <li key={source.url}>
                    <a
                      href={source.url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="break-all text-[11px] text-accentsoft underline decoration-accentsoft/30 underline-offset-2 hover:decoration-accentsoft"
                    >
                      {source.title || source.url}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {channel.url && !channel.sources.some((source) => source.url === channel.url) && (
            <a
              href={channel.url}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-block break-all text-[11px] text-accentsoft underline decoration-accentsoft/30 underline-offset-2"
            >
              Open the account
            </a>
          )}
        </div>
      </details>
    </li>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[9.5px] tracking-[0.12em] text-muted uppercase">{label}</dt>
      <dd className="mt-0.5 text-[11.5px] leading-snug">{value}</dd>
    </div>
  );
}

function ListBlock({
  title,
  items,
  tone,
}: {
  title: string;
  items: string[];
  tone?: "warn";
}) {
  return (
    <div className="min-w-0 rounded-lg border border-line/70 bg-card2/40 px-3 py-2">
      <p className="text-[9.5px] tracking-[0.12em] text-muted uppercase">{title}</p>
      <ul className="mt-0.5 space-y-0.5">
        {items.map((item, index) => (
          <li
            key={index}
            className={`flex gap-1.5 text-[11.5px] leading-snug ${tone === "warn" ? "text-warn/90" : "text-muted"}`}
          >
            <span aria-hidden className="opacity-60">·</span>
            <span className="min-w-0">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function cap(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}
