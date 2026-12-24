"use client";

import { useId, useMemo, useState } from "react";
import type { AgentDossier } from "@/lib/types";
import { Disclosure, Panel, PanelHead, StatusChip } from "./ui";

/**
 * The cited public-record write-up, rendered as a document rather than a blob.
 *
 * The answer arrives as Markdown whose `[S1]` markers are already links. There
 * is no Markdown dependency in this app, so the subset the writer is asked for
 * is parsed here — `## ` headings, paragraphs, `- ` bullets, `**bold**` and
 * `[text](url)` — into blocks this component lays out. That is deliberate: an
 * answer is model output, and rendering it as raw HTML would hand the model,
 * and any page it read, a script tag's worth of control over this page.
 *
 * The sections are given ids, titles and accents so the write-up reads as a
 * table of contents plus its chapters instead of a wall of paragraphs.
 */

type Block =
  | { kind: "heading"; text: string }
  | { kind: "para"; text: string }
  | { kind: "bullets"; items: string[] };

type Section = {
  title: string;
  blocks: Block[];
  /** A stable slug so the chip nav can scroll to it. */
  id: string;
  count: number;
};

function slug(title: string): string {
  return title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function parse(answer: string): Section[] {
  const sections: Section[] = [];
  let current: Section = {
    title: "Overview",
    blocks: [],
    id: "overview",
    count: 0,
  };
  let bullets: string[] = [];

  const flushBullets = () => {
    if (bullets.length > 0) {
      current.blocks.push({ kind: "bullets", items: bullets });
      current.count += bullets.length;
      bullets = [];
    }
  };
  const push = () => {
    flushBullets();
    if (current.blocks.length > 0) sections.push(current);
  };

  for (const raw of answer.split("\n")) {
    const line = raw.trimEnd();
    if (/^###?\s+/.test(line)) {
      push();
      const title = line.replace(/^#+\s+/, "").trim();
      current = { title, blocks: [], id: slug(title), count: 0 };
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      bullets.push(line.replace(/^[-*]\s+/, ""));
      continue;
    }
    flushBullets();
    if (!line.trim()) continue;
    current.blocks.push({ kind: "para", text: line.trim() });
    current.count += 1;
  }
  push();
  return sections;
}

/** [label](url) first, then **bold** inside whatever is left. */
function inline(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const link = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let index = 0;

  // "…at the firm [S1][S3]." — markers written back to back are one cluster in
  // the source, so they render as one cluster: a fixed gap between chips, and
  // no gap between the cluster and the punctuation that follows it.
  let chips: React.ReactNode[] = [];

  const flushChips = () => {
    if (!chips.length) return;
    nodes.push(
      <span
        key={`${keyPrefix}-chips${index}`}
        className="inline-flex items-center gap-[3px] align-baseline"
      >
        {chips}
      </span>,
    );
    chips = [];
  };

  const withBold = (chunk: string, prefix: string): React.ReactNode[] =>
    chunk
      .split(/(\*\*[^*]+\*\*)/g)
      .filter(Boolean)
      .map((part, i) =>
        part.startsWith("**") && part.endsWith("**") ? (
          <strong key={`${prefix}-b${i}`} className="font-semibold text-foreground">
            {part.slice(2, -2)}
          </strong>
        ) : (
          <span key={`${prefix}-t${i}`}>{part}</span>
        ),
      );

  while ((match = link.exec(text)) !== null) {
    if (match.index > last) {
      flushChips();
      nodes.push(...withBold(text.slice(last, match.index), `${keyPrefix}-${index}`));
    }
    const [, label, url] = match;
    chips.push(<Citation key={`${keyPrefix}-a${index}`} id={label} url={url} />);
    last = link.lastIndex;
    index += 1;
  }
  flushChips();
  if (last < text.length) {
    nodes.push(...withBold(text.slice(last), `${keyPrefix}-${index}`));
  }
  return nodes;
}

/**
 * A citation chip. `S3` becomes a small superscript-looking pill; a full host
 * as the label ("remax.com") becomes an ordinary inline link, because that is
 * what the writer uses when quoting a page in a sentence.
 *
 * Spacing lives on the run wrapper in `inline()`, not on the chip: two sources
 * cited back to back ("[S1][S3]") have to read as one cluster, and a trailing
 * period must not be pushed away from the last chip.
 */
function Citation({ id, url }: { id: string; url: string }) {
  const isMarker = /^S\d+$/.test(id);
  let host = "";
  try {
    host = new URL(url).host.replace(/^www\./, "");
  } catch {
    host = url;
  }
  if (isMarker) {
    return (
      <a
        href={url}
        target="_blank"
        rel="noreferrer noopener"
        title={host}
        className="inline-flex h-[17px] min-w-[21px] items-center justify-center rounded-[5px] border border-accentsoft/25 bg-accent/15 px-[5px] font-mono text-eyebrow leading-none font-medium text-accentsoft/90 transition-colors hover:border-accentsoft/70 hover:bg-accent/30 hover:text-foreground"
      >
        {id}
      </a>
    );
  }
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer noopener"
      className="text-accentsoft underline decoration-accentsoft/35 underline-offset-2 transition-colors hover:decoration-accentsoft"
    >
      {id}
    </a>
  );
}

/** Render both new bullet profiles and older saved paragraphs as concise points. */
function SectionBody({ section }: { section: Section }) {
  const points = section.blocks.flatMap((block) =>
    block.kind === "bullets"
      ? block.items
      : block.text.split(/(?<=[.!?])\s+(?=[A-Z])/),
  );
  return (
    <ul className="space-y-3">
      {points.map((point, i) => (
        <li key={i} className="flex gap-2.5">
          <span
            aria-hidden
            className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-accentsoft"
          />
          <span className="min-w-0 max-w-[72ch] text-body leading-[1.75] text-muted">
            {inline(point, `s${section.id}-${i}`)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** A short, readable list of what could not be read — honestly labelled. */
function Unreadable({
  failed,
  unattributed,
}: {
  failed: AgentDossier["failed"];
  unattributed: AgentDossier["unattributed"];
}) {
  if (failed.length === 0 && unattributed.length === 0) return null;
  return (
    <Disclosure
      summary="What could not be read"
      meta={`${failed.length + unattributed.length}`}
    >
      <p className="mb-2 text-eyebrow leading-relaxed text-muted">
        Neither of these is an absence of record — one is a page we could not
        open, the other named you but nothing else about you.
      </p>
      <ul className="space-y-1.5">
        {failed.map((f) => (
          <li
            key={f.url}
            className="flex items-start justify-between gap-2 text-eyebrow leading-snug"
          >
            <span className="min-w-0 truncate text-muted">{host(f.url)}</span>
            <span className="shrink-0 text-warn/80">{f.reason}</span>
          </li>
        ))}
        {unattributed.map((u) => (
          <li
            key={u.url}
            className="flex items-start justify-between gap-2 text-eyebrow leading-snug"
          >
            <span className="min-w-0 truncate text-muted">
              {u.title || host(u.url)}
            </span>
            <span className="shrink-0 text-muted/70">namesake, not you</span>
          </li>
        ))}
      </ul>
    </Disclosure>
  );
}

function host(url: string): string {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function DossierPanel({
  dossier,
  running,
  stage,
  error,
  onBuild,
}: {
  dossier: AgentDossier | null;
  running: boolean;
  stage: string | null;
  error: string | null;
  onBuild: (refresh: boolean) => void;
}) {
  const [showSources, setShowSources] = useState(false);
  const id = useId();

  const sections = useMemo(() => {
    if (!dossier) return [];
    const parsed = parse(dossier.answer);
    // Older saved reports have many chapters. Show just their overview until
    // rebuilt; new reports contain a short summary and up to three highlights.
    const brief = parsed.filter((s) =>
      ["summary", "overview", "highlights"].includes(s.id),
    );
    return brief.length ? brief : parsed.slice(0, 1);
  }, [dossier]);

  /* ---------------------------------------------------------------- empty -- */
  if (!dossier && !running) {
    return (
      <Panel>
        <div className="relative">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-0 top-0 h-24 bg-[radial-gradient(120%_100%_at_0%_0%,rgba(109,92,255,0.13),transparent_70%)]"
          />
          <PanelHead
            icon="✦"
            title="Public record"
            description="A short introduction and the facts worth repeating — brokerage, service area, licensing, specialty, reviews — each linked to its public source."
            meta={<StatusChip tone="muted">Free · ~45 s</StatusChip>}
          />
        </div>
        <div className="border-t border-line/70 px-5 py-4">
          {error && (
            <p className="mb-3 rounded-control border border-warn/25 bg-warn/[0.06] px-3 py-2 text-meta leading-snug text-warn">
              {error}
            </p>
          )}
          <button
            onClick={() => onBuild(false)}
            className="btn btn-primary h-11 px-4 text-meta lg:h-9"
          >
            Build the public record
          </button>
        </div>
      </Panel>
    );
  }

  /* -------------------------------------------------------------- loading -- */
  if (!dossier) {
    return (
      <Panel className="p-5">
        <div className="flex items-center gap-2">
          <span className="pulse inline-block h-1.5 w-1.5 rounded-full bg-accentsoft" />
          <h2 className="text-meta font-semibold tracking-[0.13em] text-foreground/90 uppercase">
            Public record
          </h2>
        </div>
        <p className="mt-2 text-meta font-medium" aria-live="polite">
          {stage ?? "Searching public pages…"}
        </p>
        <div className="mt-4 space-y-2" aria-hidden>
          {[100, 92, 96, 74].map((w, i) => (
            <div key={i} className="shimmer h-3 rounded" style={{ width: `${w}%` }} />
          ))}
        </div>
      </Panel>
    );
  }

  /* --------------------------------------------------------------- loaded -- */
  const coverage = Math.round((dossier.fetched / Math.max(dossier.searched, 1)) * 100);

  return (
    <Panel id={`${id}-public-record`}>
      <div className="relative">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-32 bg-[radial-gradient(120%_100%_at_0%_0%,rgba(109,92,255,0.14),transparent_70%)]"
        />
        <PanelHead
          icon="✦"
          title="Public record"
          meta={
            <button
              onClick={() => onBuild(true)}
              disabled={running}
              className="btn btn-ghost h-7 px-2.5 text-eyebrow"
            >
              {running ? (stage ?? "Rebuilding…") : "Rebuild"}
            </button>
          }
          className="relative border-b border-line/70"
        />

        {error && (
          <div className="relative px-5 pb-3">
            <div className="rounded-control border border-warn/25 bg-warn/[0.06] px-3 py-2 text-meta leading-snug text-warn">
              {error}
            </div>
          </div>
        )}
      </div>

      {/* Body -------------------------------------------------------------- */}
      <div className="divide-y divide-line/60">
        {sections.map((section) => {
          const isNotEstablished = section.id === "not-established";
          return (
            <div
              key={section.id}
              id={`${id}-dossier-${section.id}`}
              className={`scroll-mt-[calc(var(--header-h)+8px)] px-4 py-4 sm:px-6 ${isNotEstablished ? "bg-card2/40" : ""}`}
            >
              {section.id !== "summary" && section.id !== "overview" && (
                <h3 className="mb-2 text-eyebrow tracking-[0.13em] text-muted uppercase">
                  {section.title}
                </h3>
              )}
              <SectionBody section={section} />
            </div>
          );
        })}
      </div>

      {/* Provenance --------------------------------------------------------
          Coverage and the free-vs-billed note are real but not what a first
          read needs; they live where a reader looks once they trust the text. */}
      <div className="space-y-3 border-t border-line bg-card2/30 px-5 py-3">
        <button
          onClick={() => setShowSources((v) => !v)}
          aria-expanded={showSources}
          className="group inline-flex items-center gap-1.5 text-eyebrow tracking-wide text-muted uppercase transition-colors hover:text-foreground"
        >
          <span
            aria-hidden
            className={`inline-block transition-transform ${showSources ? "rotate-90" : ""}`}
          >
            ▸
          </span>
          {dossier.sources.length} source{dossier.sources.length === 1 ? "" : "s"}
        </button>

        {showSources && (
          <ol className="grid gap-1.5 sm:grid-cols-2">
            {dossier.sources.map((s) => (
              <li key={s.id} className="flex items-start gap-2">
                <span className="mt-[1px] inline-flex h-[15px] min-w-[19px] shrink-0 items-center justify-center rounded-[5px] border border-line bg-card2 px-1 font-mono text-eyebrow text-muted">
                  {s.id}
                </span>
                <a
                  href={s.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="min-w-0 text-meta leading-snug text-muted transition-colors hover:text-foreground"
                >
                  <span className="text-accentsoft">{s.host}</span>
                  <span className="block break-words">{s.title || s.url}</span>
                </a>
              </li>
            ))}
          </ol>
        )}

        <div className="space-y-2.5">
          <Unreadable failed={dossier.failed} unattributed={dossier.unattributed} />
          <p
            className="text-eyebrow leading-snug text-muted"
            title="Share of search results that could be opened and read. Lower coverage is not a verdict about you — paywalls and blocks are the usual cause."
          >
            {coverage}% of {dossier.searched} search results could be opened and
            read.
          </p>
        </div>
      </div>
    </Panel>
  );
}
