"use client";

import Image from "next/image";
import { useId, useMemo, useState } from "react";
import type {
  AgentPayload,
  SkillCampaign,
  SkillCreative,
  SkillDay,
  SkillGeneratedAsset,
  SkillPlacement,
  SkillSequence,
} from "@/lib/types";
import { Disclosure, Tabs, type TabItem } from "@/components/ui";

type DayTab = "preview" | "captions" | "media" | "strategy";

type ImageGeneration = {
  imageBusy: { day: number; pieceId: string } | null;
  automaticImages: boolean;
  imageStage: string | null;
  imageError: string | null;
  onGenerateImage?: (day: number, pieceId: string, refresh: boolean) => void;
};

const DAY_TABS: ReadonlyArray<TabItem<DayTab>> = [
  { id: "preview", label: "Content preview" },
  { id: "captions", label: "Captions" },
  { id: "media", label: "Media prompts" },
  { id: "strategy", label: "Strategy" },
];

const PLATFORM_LABEL: Record<string, string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  linkedin: "LinkedIn",
  email: "Email",
  tiktok: "TikTok",
  youtube: "YouTube",
};

export function PlatformMark({ channel }: { channel: string }) {
  const mark: Record<string, string> = {
    instagram: "IG",
    facebook: "f",
    linkedin: "in",
    email: "@",
    tiktok: "♪",
    youtube: "▶",
  };
  return (
    <span
      aria-hidden
      className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line bg-card2 text-[10px] font-semibold tracking-tight text-foreground/80"
    >
      {mark[channel.toLowerCase()] ?? channel.slice(0, 2).toUpperCase()}
    </span>
  );
}

export function FormatIcon({ format, className = "" }: { format: string; className?: string }) {
  const shared = {
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  const path = (() => {
    switch (format.toLowerCase()) {
      case "reel":
        return <><rect x="7" y="3" width="10" height="18" rx="2" /><path d="m10.5 9 4 3-4 3Z" /></>;
      case "carousel":
        return <><rect x="3" y="5" width="14" height="14" rx="2" /><path d="M7 2h12a2 2 0 0 1 2 2v12" /><path d="m6 15 3-3 2.5 2.5L14 12l3 3" /></>;
      case "story":
        return <><rect x="7" y="2.5" width="10" height="19" rx="3" /><path d="M10 6h4M10 18h4" /></>;
      case "static":
        return <><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="1.5" /><path d="m5 18 4.5-4.5 3 3 2.5-2.5 4 4" /></>;
      case "email":
        return <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m4 7 8 6 8-6" /></>;
      default:
        return <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M7 8h10M7 12h8M7 16h6" /></>;
    }
  })();
  return <svg aria-hidden viewBox="0 0 24 24" className={`h-5 w-5 ${className}`} {...shared}>{path}</svg>;
}

function CopyButton({
  text,
  label = "Copy",
  tone = "dark",
}: {
  text: string;
  label?: string;
  /** "light" for the white/lined mockups, where btn-ghost's theme colours vanish. */
  tone?: "dark" | "light";
}) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    if (!text) return;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  const skin =
    tone === "light"
      ? "border border-black/15 bg-white text-[#27272a] hover:border-black/35 hover:bg-[#efede7]"
      : "btn-ghost";

  return (
    <button
      type="button"
      onClick={() => void copy()}
      disabled={!text}
      className={`btn ${skin} h-11 px-3 text-meta lg:h-8`}
      aria-live="polite"
    >
      {copied ? "Copied" : label}
    </button>
  );
}

function assetFor(day: SkillDay, pieceId: string): SkillGeneratedAsset | undefined {
  return day.generatedMedia?.find((item) => item.pieceId === pieceId);
}

/**
 * Regenerating a piece overwrites the same file, so the URL carries the asset's age; without
 * it the browser keeps showing the artwork that was replaced and a regeneration looks ignored.
 */
function assetSrc(asset: SkillGeneratedAsset): string {
  return `${asset.imageUrl}?v=${Math.round(asset.createdAt)}`;
}

function PlaceholderMedia({
  label,
  day,
  pieceId,
  generation,
  aspect,
}: {
  label: string;
  day?: SkillDay;
  pieceId?: string;
  generation?: ImageGeneration;
  /**
   * The slot's intended shape, e.g. "1 / 1". A generated image is shown at the shape the
   * gateway actually returned (`width` / `height`), so the artwork is never cropped to a
   * strip; without a shape or an image the block just fills the space it is given.
   */
  aspect?: string;
}) {
  const asset = day && pieceId ? assetFor(day, pieceId) : undefined;
  const generate = generation?.onGenerateImage;
  const thisBusy = Boolean(day && pieceId && generation?.imageBusy?.day === day.day && generation.imageBusy.pieceId === pieceId);
  const automatic = Boolean(generation?.automaticImages);
  const anyBusy = Boolean(generation?.imageBusy) || automatic;
  const returned = asset?.width && asset?.height ? asset.width / asset.height : null;
  // A slot that names a shape sizes to the image the gateway actually returned, so the
  // artwork is never cropped to a strip; a slot without one (the story frame inside a
  // 9:16 phone) keeps filling the space it is given.
  const shaped = Boolean(aspect);
  const boxStyle = shaped ? { aspectRatio: String(returned ?? aspect) } : undefined;
  const boxClass = shaped
    ? "relative w-full shrink-0 overflow-hidden border-y border-line bg-background/35"
    : "relative min-h-40 flex-1 overflow-hidden border-y border-line bg-background/35";
  if (asset) {
    return (
      <div className={boxClass} style={boxStyle}>
        <Image
          src={assetSrc(asset)}
          alt={`${asset.label} generated with ${asset.model}`}
          fill
          unoptimized
          sizes="(max-width: 768px) 80vw, 360px"
          className="object-cover"
        />
        <div className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-2 bg-background/90 px-3 py-2 backdrop-blur">
          <span className="truncate text-eyebrow text-muted">Generated with {asset.model}</span>
          <div className="flex shrink-0 gap-1">
            <a href={assetSrc(asset)} download className="btn btn-ghost h-8 px-2 text-eyebrow">Download</a>
            {generate && day && pieceId && (
              <button type="button" disabled={anyBusy} onClick={() => generate(day.day, pieceId, true)} className="btn btn-ghost h-8 px-2 text-eyebrow">
                {thisBusy ? "Generating…" : "Regenerate"}
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }
  return (
    <div
      className={shaped
        ? "flex w-full shrink-0 items-center justify-center overflow-hidden border-y border-dashed border-line/80 bg-background/35 px-5 text-center"
        : "flex min-h-28 flex-1 items-center justify-center border-y border-dashed border-line/80 bg-background/35 px-5 text-center"}
      style={boxStyle}
    >
      <div>
        <span className="mx-auto flex h-9 w-9 items-center justify-center rounded-full border border-line text-muted">
          <FormatIcon format="static" className="h-4 w-4" />
        </span>
        <p className="mt-2 text-eyebrow tracking-[0.1em] text-muted uppercase">Storyboard</p>
        <p className="mt-1 line-clamp-3 text-meta leading-snug text-foreground/70">
          {label || "Media direction will appear here."}
        </p>
        {generation && day && pieceId && (
          <>
            <p className="mt-3 text-meta font-medium text-accentsoft" role="status">
              {automatic
                ? (generation.imageStage ?? "Queued for GPT Image automatically…")
                : thisBusy
                  ? (generation.imageStage ?? "Generating…")
                  : anyBusy
                    ? "GPT Image is finishing another visual…"
                    : generation.imageStage ?? (generate ? "No artwork yet — this piece is generated on demand." : "Artwork pending")}
            </p>
            {/* Only each day's lead visual is generated automatically. An extra slide or
                frame gets its own button, so a week costs seven images instead of sixteen
                unless someone asks for the rest. */}
            {generate && !automatic && !anyBusy && (
              <button
                type="button"
                onClick={() => generate(day.day, pieceId, false)}
                className="btn btn-ghost mt-2 h-9 px-3 text-eyebrow"
              >
                Generate this visual
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export function DayWorkspace({
  day,
  context,
  objective,
  agent,
  imageBusy,
  automaticImages,
  imageStage,
  imageError,
  onGenerateImage,
}: {
  day: SkillDay;
  context: SkillCampaign["context"] | null;
  objective?: string;
  agent: AgentPayload;
} & ImageGeneration) {
  const [tab, setTab] = useState<DayTab>("preview");
  const tabBase = useId();
  const generation = { imageBusy, automaticImages, imageStage, imageError, onGenerateImage };

  return (
    <div>
      <Tabs
        items={DAY_TABS}
        value={tab}
        onChange={setTab}
        label={`Day ${day.day} workspace`}
        idBase={tabBase}
        className="border-b border-line/70 px-4 py-2 sm:px-5"
      />
      <div
        id={`${tabBase}-panel-${tab}`}
        role="tabpanel"
        aria-labelledby={`${tabBase}-tab-${tab}`}
        className="min-h-[420px] space-y-7 p-4 sm:p-5"
      >
        {tab === "preview" && (
          <>
            {imageError && <p role="alert" className="mb-3 rounded-control border border-bad/35 bg-bad/[0.06] px-3 py-2 text-meta text-bad">{imageError}</p>}
            <ContentPreview day={day} agent={agent} generation={generation} />
          </>
        )}
        {tab === "captions" && <CaptionWorkspace day={day} agent={agent} />}
        {tab === "media" && <MediaPromptWorkspace day={day} />}
        {tab === "strategy" && <StrategyWorkspace day={day} context={context} objective={objective} />}
      </div>
    </div>
  );
}

function ContentPreview({ day, agent, generation }: {
  day: SkillDay; agent: AgentPayload; generation: ImageGeneration;
}) {
  if (day.format === "reel") return <ReelPreview day={day} generation={generation} />;
  if (day.format === "carousel") return <CarouselPreview day={day} generation={generation} />;
  if (day.format === "story") return <StoryPreview day={day} generation={generation} />;
  if (day.format === "static") return <StaticPreview day={day} generation={generation} />;
  if (day.format === "email") {
    const placement = day.placements.find((item) => item.channel === "email") ?? day.placements[0];
    return placement ? <EmailPlacementPreview placement={placement} day={day} generation={generation} /> : <NoPreview />;
  }
  return <TextPostPreview day={day} agent={agent} generation={generation} />;
}

function NoPreview() {
  return (
    <div className="flex min-h-80 items-center justify-center rounded-control border border-dashed border-line text-center">
      <div className="max-w-sm px-6">
        <p className="text-body font-medium">Preview unavailable</p>
        <p className="mt-1 text-meta text-muted">This day has no creative or placement content yet.</p>
      </div>
    </div>
  );
}

function CarouselPreview({ day, generation }: { day: SkillDay; generation: ImageGeneration }) {
  const carousel = day.creative?.carousel;
  const slides = carousel?.slides ?? [];
  if (!carousel || slides.length === 0) return <NoPreview />;
  return (
    <div>
      <div className="mb-3 flex items-end justify-between gap-3">
        <div>
          <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Carousel storyboard</p>
          <h3 className="mt-1 text-heading font-semibold">{carousel.cover}</h3>
        </div>
        <span className="shrink-0 text-meta text-muted">{slides.length} slides</span>
      </div>
      {/* Sized to their content, not stretched to a common height. A fixed card height
          left whichever slide was shortest with a block of empty card under its artwork,
          which read as a rendering bug rather than as space. */}
      <div className="flex snap-x snap-mandatory items-start gap-3 overflow-x-auto overscroll-x-contain px-0.5 pb-3 scroll-smooth scroll-px-1 scroll-thin">
        {slides.map((slide, index) => {
          const pieceId = `slide-${slide.n || index + 1}`;
          // A generated slide already carries its headline and body; repeating them above the
          // artwork would print everything twice.
          const hasArt = Boolean(assetFor(day, pieceId));
          return (
            <article
              key={`${slide.n}-${index}`}
              className="flex w-[min(82vw,310px)] shrink-0 snap-start flex-col overflow-hidden rounded-panel border border-line bg-card2"
            >
              <div className="flex items-center justify-between px-4 pt-4 text-eyebrow text-muted">
                <span>{index === 0 ? "Cover" : `Slide ${index + 1}`}</span>
                <span>{index + 1}/{slides.length}</span>
              </div>
              {!hasArt && (
                <div className="flex flex-col px-4 pt-4 pb-1">
                  <h4 className="text-xl leading-tight font-semibold tracking-tight">{slide.headline}</h4>
                  {slide.body && <p className="mt-2 text-meta leading-relaxed text-foreground/75">{slide.body}</p>}
                </div>
              )}
              <PlaceholderMedia label={slide.imagePrompt} day={day} pieceId={pieceId} generation={generation} aspect="4 / 5" />
              <div className="flex items-center justify-between gap-2 px-3 py-2.5">
                <span className="text-eyebrow text-muted">Creative preview</span>
                <CopyButton text={[slide.headline, slide.body].filter(Boolean).join("\n\n")} label="Copy slide" />
              </div>
            </article>
          );
        })}
        {carousel.finalAction && (
          <article className="flex min-h-[500px] w-[min(82vw,310px)] shrink-0 snap-start flex-col justify-between rounded-panel border border-accentsoft/35 bg-accent/[0.08] p-5">
            <p className="text-eyebrow tracking-[0.12em] text-accentsoft uppercase">Final action</p>
            <p className="text-xl leading-snug font-semibold">{carousel.finalAction}</p>
            <CopyButton text={carousel.finalAction} label="Copy CTA" />
          </article>
        )}
      </div>
    </div>
  );
}

type ReelView = "scenes" | "voiceover" | "overlays" | "prompts";

function ReelPreview({ day, generation }: { day: SkillDay; generation: ImageGeneration }) {
  const reel = day.creative?.reel;
  const [sceneIndex, setSceneIndex] = useState(0);
  const [view, setView] = useState<ReelView>("scenes");
  const scenes = reel?.scenes ?? [];
  const scene = scenes[Math.min(sceneIndex, Math.max(0, scenes.length - 1))];
  if (!reel || scenes.length === 0) return <NoPreview />;
  const viewTabs: { id: ReelView; label: string }[] = [
    { id: "scenes", label: "Scenes" },
    { id: "voiceover", label: "Voiceover" },
    { id: "overlays", label: "Overlays" },
    { id: "prompts", label: "Video prompts" },
  ];
  return (
    <div className="grid gap-5 @3xl:grid-cols-[300px_minmax(0,1fr)] @3xl:items-start">
      <div className="mx-auto w-full max-w-[300px] @3xl:sticky @3xl:top-[calc(var(--header-h)+126px)]">
        <div className="relative aspect-[9/16] overflow-hidden rounded-[1.75rem] border border-line bg-[#0d0d12] p-3 shadow-2xl shadow-black/30">
          <div className="flex h-full flex-col overflow-hidden rounded-[1.25rem] border border-line bg-card2">
            <div className="flex items-center justify-between px-4 py-3 text-eyebrow text-muted">
              <span>REEL STORYBOARD</span><span>{scene?.at}</span>
            </div>
            {day.day === 1 && sceneIndex === 0
              ? <PlaceholderMedia label={scene?.visual ?? "Reel cover"} day={day} pieceId="reel-cover" generation={generation} />
              : <PlaceholderMedia label={scene?.visual ?? "Scene visual"} />}
            <div className="px-4 py-4">
              <p className="text-lg leading-snug font-semibold">{scene?.overlay || reel.hook}</p>
              <p className="mt-2 line-clamp-3 text-meta leading-relaxed text-muted">{scene?.spoken}</p>
            </div>
          </div>
        </div>
        <p className="mt-2 text-center text-eyebrow text-muted">
          {sceneIndex === 0 && assetFor(day, "reel-cover") ? "Reel cover and storyboard" : "9:16 storyboard"}
        </p>
      </div>

      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Opening hook</p>
            <h3 className="mt-1 text-heading font-semibold">{reel.hook}</h3>
          </div>
          {reel.runtimeSeconds && <span className="font-mono text-meta text-muted">{reel.runtimeSeconds}s</span>}
        </div>
        <div className="scroll-x mt-4 flex gap-1 border-b border-line pb-2" role="tablist" aria-label="Reel details">
          {viewTabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={view === item.id}
              onClick={() => setView(item.id)}
              className={`min-h-11 shrink-0 rounded-control px-3 text-meta font-medium lg:min-h-8 ${view === item.id ? "bg-accent/15 text-accentsoft" : "text-muted hover:bg-card2 hover:text-foreground"}`}
            >
              {item.label}
            </button>
          ))}
        </div>

        {view === "scenes" && (
          <ol className="mt-3 space-y-2">
            {scenes.map((item, index) => (
              <li key={`${item.at}-${index}`}>
                <button
                  type="button"
                  onClick={() => setSceneIndex(index)}
                  aria-current={sceneIndex === index ? "true" : undefined}
                  className={`grid w-full grid-cols-[48px_minmax(0,1fr)] gap-3 rounded-control border px-3 py-2.5 text-left ${sceneIndex === index ? "border-accentsoft/45 bg-accent/[0.08]" : "border-line/70 hover:bg-card2/60"}`}
                >
                  <span className="font-mono text-eyebrow text-muted">{item.at}</span>
                  <span>
                    <span className="block text-meta font-medium text-foreground/90">{item.spoken}</span>
                    <span className="mt-1 block text-eyebrow text-muted">{item.visual}</span>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        )}
        {view === "voiceover" && (
          <div className="mt-3 rounded-control border border-line bg-card2/35 p-4">
            <div className="flex items-center justify-between gap-3">
              <p className="text-meta text-muted">{[reel.voiceover?.tone, reel.voiceover?.pace].filter(Boolean).join(" · ") || "No delivery notes"}</p>
              <CopyButton text={scenes.map((item) => item.spoken).join("\n\n")} label="Copy script" />
            </div>
            <ol className="mt-3 space-y-3 border-l border-line pl-4">
              {scenes.map((item, index) => <li key={index}><span className="font-mono text-eyebrow text-muted">{item.at}</span><p className="mt-0.5 text-body leading-relaxed">{item.spoken}</p></li>)}
            </ol>
            {reel.voiceover?.notes?.length ? <ul className="mt-4 list-disc pl-4 text-meta text-muted">{reel.voiceover.notes.map((note, index) => <li key={index}>{note}</li>)}</ul> : null}
          </div>
        )}
        {view === "overlays" && (
          <div className="mt-3 space-y-2">{scenes.map((item, index) => <div key={index} className="flex items-start gap-3 rounded-control border border-line/70 px-3 py-2.5"><span className="font-mono text-eyebrow text-muted">{item.at}</span><p className="text-body font-medium">{item.overlay || "No overlay"}</p></div>)}</div>
        )}
        {view === "prompts" && (
          <div className="mt-3 space-y-2">{scenes.map((item, index) => <div key={index} className="rounded-control border border-line/70 p-3"><div className="flex justify-between gap-3"><span className="font-mono text-eyebrow text-muted">Scene {index + 1} · {item.at}</span><CopyButton text={item.videoPrompt} label="Copy prompt" /></div><p className="mt-2 text-meta leading-relaxed">{item.videoPrompt || item.visual}</p>{item.negative && <p className="mt-2 text-eyebrow leading-relaxed text-muted"><span className="font-medium text-foreground/65">Avoid:</span> {item.negative}</p>}</div>)}</div>
        )}
      </div>
    </div>
  );
}

function StoryPreview({ day, generation }: { day: SkillDay; generation: ImageGeneration }) {
  const frames = day.creative?.story?.frames ?? [];
  const [index, setIndex] = useState(0);
  const frame = frames[Math.min(index, Math.max(0, frames.length - 1))];
  if (!frame) return <NoPreview />;
  return (
    <div className="grid gap-5 @2xl:grid-cols-[280px_minmax(0,1fr)] @2xl:items-center">
      <div className="mx-auto aspect-[9/16] w-full max-w-[280px] rounded-[1.75rem] border border-line bg-card2 p-3">
        <div className="flex h-full flex-col overflow-hidden rounded-[1.25rem] border border-line bg-background">
          <div className="flex gap-1 px-3 pt-3">{frames.map((_, position) => <span key={position} className={`h-0.5 flex-1 rounded-full ${position <= index ? "bg-foreground/80" : "bg-line"}`} />)}</div>
          <div className="px-4 py-3 text-eyebrow text-muted">STORY {index + 1}/{frames.length}</div>
          <StoryMedia day={day} frame={frame} index={index} generation={generation} />
        </div>
      </div>
      <div>
        <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Story frames</p>
        <div className="mt-3 space-y-2">{frames.map((item, position) => <button key={`${item.n}-${position}`} type="button" onClick={() => setIndex(position)} className={`flex w-full items-start gap-3 rounded-control border px-3 py-3 text-left ${position === index ? "border-accentsoft/45 bg-accent/[0.08]" : "border-line/70 hover:bg-card2/60"}`}><span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line font-mono text-eyebrow">{position + 1}</span><span className="min-w-0"><span className="block text-meta font-medium">{item.text}</span><span className="mt-1 block truncate text-eyebrow text-muted">{item.visual}</span></span></button>)}</div>
      </div>
    </div>
  );
}

/**
 * A story frame is full-bleed: the generated artwork fills the phone, the way the platform
 * renders it. It already carries the frame's wording, so nothing is laid over it. Without
 * artwork the storyboard keeps its own block and the caption stays below it, so the
 * direction text stays readable.
 */
function StoryMedia({
  day,
  frame,
  index,
  generation,
}: {
  day: SkillDay;
  frame: NonNullable<SkillCreative["story"]>["frames"][number];
  index: number;
  generation: ImageGeneration;
}) {
  const pieceId = `frame-${frame.n || index + 1}`;
  const asset = assetFor(day, pieceId);
  const thisBusy = Boolean(generation.imageBusy?.day === day.day && generation.imageBusy.pieceId === pieceId);
  const anyBusy = Boolean(generation.imageBusy) || generation.automaticImages;
  const generate = generation.onGenerateImage;

  const caption = (
    <>
      <p className="text-lg leading-snug font-semibold">{frame.text}</p>
      {frame.sticker && frame.sticker !== "none" && (
        <span className="mt-3 inline-flex rounded-full border border-current/40 px-3 py-1.5 text-eyebrow">{frame.sticker}</span>
      )}
    </>
  );

  if (!asset) {
    return (
      <>
        <PlaceholderMedia label={frame.visual || frame.videoPrompt} day={day} pieceId={pieceId} generation={generation} />
        <div className="p-4 text-center">{caption}</div>
      </>
    );
  }

  return (
    <div className="relative min-h-0 flex-1 overflow-hidden border-t border-line bg-background">
      <Image
        src={assetSrc(asset)}
        alt={`${asset.label} generated with ${asset.model}`}
        fill
        unoptimized
        sizes="280px"
        className="object-cover"
      />
      <div className="absolute inset-x-0 top-0 flex justify-end gap-1 p-2">
        <a href={assetSrc(asset)} download className="rounded-full bg-black/55 px-2.5 py-1 text-eyebrow text-white backdrop-blur">Download</a>
        {generate && <button
          type="button"
          disabled={anyBusy}
          onClick={() => generate(day.day, pieceId, true)}
          className="rounded-full bg-black/55 px-2.5 py-1 text-eyebrow text-white backdrop-blur disabled:opacity-60"
        >
          {thisBusy ? "Generating…" : "Regenerate"}
        </button>}
      </div>
    </div>
  );
}

function StaticPreview({ day, generation }: { day: SkillDay; generation: ImageGeneration }) {
  const post = day.creative?.static;
  if (!post) return <NoPreview />;
  // The image model designs the finished piece, copy included, so the artwork is shown as
  // published. The same copy sits beside it to reuse in the caption — it is not layered back
  // over the image, which would print every line twice.
  const hasArt = Boolean(assetFor(day, "static"));
  return (
    <div className="grid gap-5 @2xl:grid-cols-[minmax(0,520px)_minmax(240px,1fr)] @2xl:items-start">
      <div className="mx-auto w-full max-w-[520px] overflow-hidden rounded-panel border border-line bg-card2">
        <PlaceholderMedia label={post.imagePrompt} day={day} pieceId="static" generation={generation} aspect="1 / 1" />
      </div>
      <div>
        <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">{hasArt ? "Copy on the creative" : "Social creative"}</p>
        <h3 className="mt-2 text-2xl leading-tight font-semibold tracking-tight">{post.headline}</h3>
        {post.body && <p className="mt-3 text-meta leading-relaxed text-foreground/75">{post.body}</p>}
        <div className="mt-5 border-t border-line pt-4">
          <p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Publishing note</p>
          <p className="mt-2 text-meta leading-relaxed text-foreground/80">{day.topic || day.objective}</p>
        </div>
        {!hasArt && <p className="mt-4 text-meta leading-relaxed text-muted">The image area is a clearly labelled storyboard because no generated asset is attached to this campaign.</p>}
        <div className="mt-4"><CopyButton text={[post.headline, post.body].filter(Boolean).join("\n\n")} label="Copy creative text" /></div>
      </div>
    </div>
  );
}

function TextPostPreview({ day, agent, generation }: { day: SkillDay; agent: AgentPayload; generation: ImageGeneration }) {
  const placement = day.placements.find((item) => item.channel === "linkedin") ?? day.placements.find((item) => item.caption) ?? day.placements[0];
  if (!placement) return <NoPreview />;
  const initials = agent.name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  return (
    <div className="mx-auto max-w-[640px] rounded-panel border border-line bg-[#f4f2ed] text-[#202124]">
      <div className="flex items-center gap-3 border-b border-black/10 px-5 py-4"><div className="flex h-11 w-11 items-center justify-center rounded-full bg-[#242426] text-sm font-semibold text-white">{initials || "A"}</div><div><p className="text-sm font-semibold">{agent.name}</p><p className="text-xs text-black/55">Real estate professional · {placement.time}</p></div><span className="ml-auto text-lg text-black/45">•••</span></div>
      <div className="bg-[#17171b] text-white"><PlaceholderMedia label={day.media[0]?.prompt || day.topic} day={day} pieceId="post" generation={generation} aspect="1 / 1" /></div>
      <div className="px-5 py-5"><p className="whitespace-pre-wrap text-[15px] leading-7">{placement.caption}</p></div>
      <div className="border-t border-black/10 px-5 py-3 text-xs font-medium text-black/55">Like&nbsp;&nbsp;&nbsp; Comment&nbsp;&nbsp;&nbsp; Share</div>
      <div className="border-t border-black/10 px-5 py-3"><CopyButton text={placement.caption} label="Copy post" tone="light" /></div>
    </div>
  );
}

function CaptionWorkspace({ day, agent }: { day: SkillDay; agent: AgentPayload }) {
  const placements = day.placements;
  const [selected, setSelected] = useState(placements[0]?.channel ?? "");
  const placement = placements.find((item) => item.channel === selected) ?? placements[0];
  if (!placement) return <NoPreview />;
  return (
    <div>
      <div className="scroll-x flex gap-1 border-b border-line pb-2" role="tablist" aria-label="Platform captions">
        {placements.map((item) => {
          const active = item.channel === placement.channel;
          return <button key={`${item.channel}-${item.time}`} type="button" role="tab" aria-selected={active} onClick={() => setSelected(item.channel)} className={`flex min-h-11 shrink-0 items-center gap-2 rounded-control px-3 text-meta font-medium lg:min-h-9 ${active ? "bg-accent/15 text-foreground" : "text-muted hover:bg-card2 hover:text-foreground"}`}><PlatformMark channel={item.channel} />{PLATFORM_LABEL[item.channel.toLowerCase()] ?? item.channel}</button>;
        })}
      </div>
      <PlacementCopy placement={placement} day={day} agent={agent} />
    </div>
  );
}

function PlacementCopy({ placement, day, agent }: { placement: SkillPlacement; day: SkillDay; agent: AgentPayload }) {
  const hashtags = placement.caption.match(/#[\p{L}\p{N}_]+/gu) ?? [];
  if (placement.channel.toLowerCase() === "email") {
    return <EmailPlacementPreview placement={placement} day={day} />;
  }
  return (
    <div className="mt-3 grid gap-4 @2xl:grid-cols-[minmax(0,1fr)_220px]">
      <div className="rounded-control border border-line bg-background/45 p-4 sm:p-5"><div className="flex items-center gap-3 border-b border-line/70 pb-3"><PlatformMark channel={placement.channel} /><div><p className="text-meta font-medium">{agent.name}</p><p className="text-eyebrow text-muted">Recommended: {placement.time}</p></div><CopyButton text={placement.caption} label="Copy caption" /></div><p className="mt-4 whitespace-pre-wrap text-body leading-7 text-foreground/90">{placement.caption || "No caption supplied."}</p></div>
      <aside className="space-y-4"><div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Call to action</p><p className="mt-1 text-meta leading-relaxed">{placement.cta || "No separate CTA supplied."}</p></div>{hashtags.length > 0 && <div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Hashtags</p><div className="mt-2 flex flex-wrap gap-1.5">{hashtags.map((tag, index) => <span key={`${tag}-${index}`} className="rounded-full border border-line px-2 py-1 text-eyebrow text-muted">{tag}</span>)}</div></div>}</aside>
    </div>
  );
}

function EmailPlacementPreview({ placement, day, generation }: { placement: SkillPlacement; day: SkillDay; generation?: ImageGeneration }) {
  return (
    <div className="mx-auto mt-4 max-w-[720px] overflow-hidden rounded-panel border border-line bg-[#f7f5f0] text-[#27272a]">
      <div className="border-b border-black/10 bg-white px-5 py-4 text-sm"><div className="grid grid-cols-[58px_minmax(0,1fr)] gap-y-1"><span className="text-black/45">From</span><span>Marketing desk</span><span className="text-black/45">Subject</span><strong>{day.concept}</strong></div></div>
      {generation && <div className="bg-[#17171b] text-white"><PlaceholderMedia label={day.media[0]?.prompt || day.topic} day={day} pieceId="email" generation={generation} aspect="3 / 2" /></div>}
      <div className="px-6 py-8 sm:px-10"><p className="whitespace-pre-wrap text-[15px] leading-7">{placement.caption || "No email body supplied."}</p>{placement.cta && <div className="mt-6 inline-flex rounded-md bg-[#27272a] px-4 py-2.5 text-sm font-semibold text-white">{placement.cta}</div>}</div>
      <div className="flex items-center justify-between border-t border-black/10 bg-white px-5 py-3"><span className="text-xs text-black/45">Recommended send: {placement.time}</span><CopyButton text={placement.caption} label="Copy email" tone="light" /></div>
    </div>
  );
}

type PromptItem = { id: string; label: string; meta: string; prompt: string; negative?: string };

function promptsFor(day: SkillDay): PromptItem[] {
  const prompts: PromptItem[] = [];
  day.creative?.reel?.scenes?.forEach((scene, index) => prompts.push({ id: `reel-${index}`, label: `Scene ${index + 1}`, meta: `${scene.at} · video`, prompt: scene.videoPrompt || scene.visual, negative: scene.negative }));
  day.creative?.carousel?.slides?.forEach((slide, index) => prompts.push({ id: `slide-${index}`, label: `Slide ${index + 1}`, meta: "image", prompt: slide.imagePrompt }));
  day.creative?.story?.frames?.forEach((frame, index) => prompts.push({ id: `story-${index}`, label: `Story ${index + 1}`, meta: "vertical video", prompt: frame.videoPrompt || frame.visual }));
  if (day.creative?.static) prompts.push({ id: "static", label: "Static creative", meta: "image", prompt: day.creative.static.imagePrompt, negative: day.creative.static.negative });
  day.media.forEach((item) => prompts.push({ id: `media-${item.id}`, label: item.id, meta: [item.kind, item.aspect, item.seconds ? `${item.seconds}s` : ""].filter(Boolean).join(" · "), prompt: item.prompt || item.note || "" }));
  return prompts.filter((item) => item.prompt);
}

function MediaPromptWorkspace({ day }: { day: SkillDay }) {
  const prompts = useMemo(() => promptsFor(day), [day]);
  if (!prompts.length) return <NoPreview />;
  return (
    <div><div className="flex flex-wrap items-end justify-between gap-2"><div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Production prompts</p><h3 className="mt-1 text-heading font-semibold">Ready for your media tool</h3></div><span className="text-meta text-muted">{prompts.length} prompt{prompts.length === 1 ? "" : "s"}</span></div><div className="mt-4 grid gap-3 lg:grid-cols-2">{prompts.map((item) => <article key={item.id} className="rounded-control border border-line bg-card2/30 p-4"><div className="flex items-start justify-between gap-3"><div><p className="text-meta font-medium">{item.label}</p><p className="text-eyebrow text-muted">{item.meta}</p></div><CopyButton text={[item.prompt, item.negative ? `Avoid: ${item.negative}` : ""].filter(Boolean).join("\n\n")} label="Copy prompt" /></div><p className="mt-3 text-meta leading-relaxed text-foreground/85">{item.prompt}</p>{item.negative && <p className="mt-3 border-t border-line/70 pt-3 text-meta leading-relaxed text-muted"><span className="font-medium text-foreground/70">Avoid:</span> {item.negative}</p>}</article>)}</div></div>
  );
}

function StrategyWorkspace({ day, context, objective }: {
  day: SkillDay;
  context: SkillCampaign["context"] | null;
  objective?: string;
}) {
  return (
    <div className="grid gap-6 @2xl:grid-cols-[minmax(0,1fr)_minmax(260px,0.7fr)]">
      <div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Why this post exists</p><h3 className="mt-1 text-heading font-semibold">{day.objective}</h3><p className="mt-3 text-body leading-relaxed text-foreground/80">{day.rationale}</p>{day.evidence.length > 0 && <div className="mt-5"><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Evidence used</p><ul className="mt-2 space-y-2">{day.evidence.map((item, index) => <li key={index} className="flex gap-2 text-meta leading-relaxed"><span aria-hidden className="mt-2 h-1 w-1 shrink-0 rounded-full bg-accentsoft" />{item}</li>)}</ul></div>}<Disclosure summary="Full campaign brief" meta={day.topic}><div className="space-y-2 text-meta leading-relaxed text-muted"><p><span className="font-medium text-foreground/75">Concept:</span> {day.concept}</p><p><span className="font-medium text-foreground/75">Topic:</span> {day.topic}</p>{day.creative?.reel?.assembly && <p><span className="font-medium text-foreground/75">Assembly:</span> {day.creative.reel.assembly}</p>}</div></Disclosure>
        {context && <Disclosure summary="Campaign direction" meta={context.offer?.name ?? objective}><div className="space-y-2 text-meta leading-relaxed text-muted"><p><span className="font-medium text-foreground/75">Audience:</span> {context.audience}</p><p><span className="font-medium text-foreground/75">Positioning:</span> {context.positioning}</p><p><span className="font-medium text-foreground/75">Voice:</span> {context.voice.join(", ")}</p></div></Disclosure>}
      </div>
      <aside className="space-y-5 border-t border-line pt-5 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-6">{day.followUp && <div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Follow-up</p><dl className="mt-2 space-y-3 text-meta">{day.followUp.publicReply && <div><dt className="text-muted">Public reply</dt><dd className="mt-0.5 leading-relaxed">{day.followUp.publicReply}</dd></div>}{day.followUp.privateReply && <div><dt className="text-muted">Private reply</dt><dd className="mt-0.5 leading-relaxed">{day.followUp.privateReply}</dd></div>}{day.followUp.question && <div><dt className="text-muted">Question</dt><dd className="mt-0.5 leading-relaxed">{day.followUp.question}</dd></div>}</dl></div>}{day.checklist.length > 0 && <div><p className="text-eyebrow tracking-[0.12em] text-muted uppercase">Publish checklist</p><ul className="mt-2 space-y-2">{day.checklist.map((item, index) => <li key={index} className="flex gap-2 text-meta leading-relaxed"><span aria-hidden className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border border-line text-[9px] text-muted">{index + 1}</span>{item}</li>)}</ul></div>}</aside>
    </div>
  );
}

export function EmailSequencePreview({ sequence }: { sequence: SkillSequence }) {
  const [index, setIndex] = useState(0);
  const email = sequence.emails[Math.min(index, Math.max(0, sequence.emails.length - 1))];
  if (!email) return null;
  return (
    <div className="mt-3"><div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-eyebrow text-muted">{sequence.timing && <span>Timing: {sequence.timing}</span>}{sequence.exit && <span>Exit: {sequence.exit}</span>}{sequence.metrics?.length ? <span>Measure: {sequence.metrics.join(", ")}</span> : null}</div><div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)]"><div className="space-y-1">{sequence.emails.map((item, position) => <button key={item.n} type="button" onClick={() => setIndex(position)} className={`w-full rounded-control border px-3 py-2 text-left ${position === index ? "border-accentsoft/45 bg-accent/[0.08]" : "border-transparent hover:bg-card2"}`}><span className="text-eyebrow text-muted">Email {item.n} · {item.send}</span><span className="mt-0.5 block truncate text-meta font-medium">{item.subject}</span></button>)}</div><div className="overflow-hidden rounded-control border border-line bg-[#f7f5f0] text-[#27272a]"><div className="border-b border-black/10 bg-white px-5 py-4">{email.purpose && <p className="mb-2 text-xs font-medium text-black/45">{email.purpose}</p>}<p className="text-xs text-black/45">Subject</p><p className="mt-1 font-semibold">{email.subject}</p>{email.preview && <p className="mt-1 text-sm text-black/55">{email.preview}</p>}</div><div className="px-6 py-7"><p className="whitespace-pre-wrap text-[15px] leading-7">{email.body}</p>{email.cta && <span className="mt-5 inline-flex rounded-md bg-[#27272a] px-4 py-2.5 text-sm font-semibold text-white">{email.cta}</span>}</div><div className="border-t border-black/10 bg-white px-5 py-3"><CopyButton text={[email.subject, email.preview, email.body, email.cta].filter(Boolean).join("\n\n")} label="Copy email" /></div></div></div></div>
  );
}

