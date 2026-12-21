"use client";

import { useState } from "react";
import type {
  CarouselCreative,
  StaticCreative,
  StoryCreative,
  WorkCreative,
} from "@/lib/types";
import { CheckRow, CopyButton, LineField, TextField } from "./fields";

/**
 * The non-video editors. Each renders the format's real material and a preview
 * that looks like the thing the agent will post, not a generic card.
 */

export function CarouselEditor({
  creative,
  locked,
  onChange,
  dayId,
}: {
  creative: CarouselCreative;
  locked: string[];
  onChange: (next: CarouselCreative) => void;
  dayId: string;
}) {
  const [index, setIndex] = useState(0);
  const lockedCreative = locked.includes("creative");
  const activeIndex = Math.min(index, creative.slides.length - 1);
  const active = creative.slides[activeIndex];

  function set<K extends keyof CarouselCreative>(key: K, value: CarouselCreative[K]) {
    onChange({ ...creative, [key]: value });
  }

  function setSlide(key: "headline" | "body" | "imageNote", value: string) {
    const slides = creative.slides.map((slide, position) =>
      position === activeIndex ? { ...slide, [key]: value } : slide,
    );
    onChange({ ...creative, slides });
  }

  function move(delta: number) {
    const target = activeIndex + delta;
    if (target < 0 || target >= creative.slides.length) return;
    const slides = [...creative.slides];
    const [item] = slides.splice(activeIndex, 1);
    slides.splice(target, 0, item);
    setIndex(target);
    onChange({ ...creative, slides });
  }

  function addSlide() {
    onChange({
      ...creative,
      slides: [
        ...creative.slides,
        {
          id: `${dayId}-sl${creative.slides.length + 1}-${Date.now().toString(36)}`,
          headline: "",
          body: "",
          imageNote: "",
        },
      ],
    });
    setIndex(creative.slides.length);
  }

  function removeSlide() {
    if (creative.slides.length <= 2) return;
    const slides = creative.slides.filter((_, position) => position !== activeIndex);
    setIndex(Math.max(0, Math.min(activeIndex, slides.length - 1)));
    onChange({ ...creative, slides });
  }

  // Arrow keys move through slides when focus is inside this editor.
  function onKey(event: React.KeyboardEvent) {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      setIndex(Math.min(creative.slides.length - 1, activeIndex + 1));
    }
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setIndex(Math.max(0, activeIndex - 1));
    }
  }

  const fullCaption = [creative.caption, creative.cover, creative.finalAction]
    .filter(Boolean)
    .join("\n\n");

  return (
    <div className="@container space-y-4" onKeyDown={onKey}>
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Cover line"
          value={creative.cover}
          onChange={(value) => set("cover", value)}
          maxLength={120}
          rows={2}
          disabled={lockedCreative}
        />
        <TextField
          label="Final invitation"
          value={creative.finalAction}
          onChange={(value) => set("finalAction", value)}
          maxLength={200}
          rows={2}
          disabled={lockedCreative}
          hint="What the last slide asks for."
        />
      </div>

      <div className="grid gap-3 @3xl:grid-cols-[minmax(0,1fr)_240px] @3xl:items-start">
        <div className="rounded-panel border border-line bg-card2/40">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-3 py-2">
            <div className="flex items-center gap-2">
              <h4 className="text-meta font-semibold tracking-[0.1em] text-foreground/80 uppercase">
                Slide {activeIndex + 1} of {creative.slides.length}
              </h4>
              <div className="flex gap-1" aria-hidden>
                {creative.slides.map((slide, position) => (
                  <span
                    key={slide.id}
                    className={`h-1 w-3 rounded-full ${
                      position === activeIndex ? "bg-accentsoft" : "bg-line"
                    }`}
                  />
                ))}
              </div>
            </div>
            <div className="flex gap-1.5">
              <button
                type="button"
                onClick={() => move(-1)}
                disabled={activeIndex === 0 || lockedCreative}
                className="btn btn-ghost h-11 w-11 px-0 text-meta lg:h-8 lg:w-8"
                aria-label="Move slide earlier"
              >
                ←
              </button>
              <button
                type="button"
                onClick={() => move(1)}
                disabled={activeIndex >= creative.slides.length - 1 || lockedCreative}
                className="btn btn-ghost h-11 w-11 px-0 text-meta lg:h-8 lg:w-8"
                aria-label="Move slide later"
              >
                →
              </button>
            </div>
          </div>

          {active && (
            <div className="space-y-2 p-3">
              <TextField
                label="Headline"
                value={active.headline}
                onChange={(value) => setSlide("headline", value)}
                maxLength={120}
                rows={2}
                disabled={lockedCreative}
              />
              <TextField
                label="Body"
                value={active.body}
                onChange={(value) => setSlide("body", value)}
                maxLength={240}
                rows={3}
                disabled={lockedCreative}
              />
              <TextField
                label="Image note"
                value={active.imageNote}
                onChange={(value) => setSlide("imageNote", value)}
                maxLength={240}
                rows={2}
                disabled={lockedCreative}
                hint="What photo or graphic belongs on this slide."
              />
              <div className="flex flex-wrap gap-1.5 pt-1">
                <button
                  type="button"
                  onClick={addSlide}
                  disabled={lockedCreative || creative.slides.length >= 10}
                  className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
                >
                  + Slide
                </button>
                <button
                  type="button"
                  onClick={removeSlide}
                  disabled={lockedCreative || creative.slides.length <= 2}
                  className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta text-muted hover:text-bad"
                >
                  Remove slide
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="order-first flex items-center justify-center rounded-panel border border-line bg-black/40 p-3 @3xl:order-none @3xl:sticky @3xl:top-[calc(var(--header-h)+16px)]">
          <div className="aspect-[4/5] w-full max-w-[240px] overflow-hidden rounded-control border border-line bg-card p-3">
            <div className="flex h-full flex-col">
              <span className="text-eyebrow tracking-[0.14em] text-muted uppercase">
                {activeIndex + 1} / {creative.slides.length}
              </span>
              <p className="mt-2 text-meta leading-tight font-semibold">
                {active?.headline || "Slide headline"}
              </p>
              <p className="mt-2 flex-1 overflow-hidden text-eyebrow leading-snug text-muted">
                {active?.body || "Slide body"}
              </p>
              <p className="mt-2 border-t border-line/70 pt-1.5 text-eyebrow leading-snug text-muted/80">
                {active?.imageNote || "Image note"}
              </p>
            </div>
          </div>
        </div>
      </div>

      <TextField
        label="Post caption"
        value={creative.caption}
        onChange={(value) => set("caption", value)}
        rows={4}
        maxLength={900}
        disabled={lockedCreative}
        hint="Never appears in the slides. Editing it does not require a new preview."
      />

      <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <CopyButton text={fullCaption} label="Copy caption" />
        <p className="text-eyebrow text-muted">
          Swipe or use ← → to move between slides.
        </p>
      </div>
    </div>
  );
}

export function StoryEditor({
  creative,
  locked,
  onChange,
  dayId,
  channelName,
}: {
  creative: StoryCreative;
  locked: string[];
  onChange: (next: StoryCreative) => void;
  dayId: string;
  channelName: string;
}) {
  const [index, setIndex] = useState(0);
  const lockedCreative = locked.includes("creative");
  const activeIndex = Math.min(index, creative.frames.length - 1);
  const active = creative.frames[activeIndex];

  function setFrame(key: "text" | "sticker" | "fallback", value: string) {
    const frames = creative.frames.map((frame, position) =>
      position === activeIndex ? { ...frame, [key]: value } : frame,
    );
    onChange({ ...creative, frames });
  }

  function addFrame() {
    onChange({
      ...creative,
      frames: [
        ...creative.frames,
        {
          id: `${dayId}-f${creative.frames.length + 1}-${Date.now().toString(36)}`,
          text: "",
          sticker: "",
          fallback: "",
        },
      ],
    });
    setIndex(creative.frames.length);
  }

  function removeFrame() {
    if (creative.frames.length <= 1) return;
    const frames = creative.frames.filter((_, position) => position !== activeIndex);
    setIndex(Math.max(0, Math.min(activeIndex, frames.length - 1)));
    onChange({ ...creative, frames });
  }

  function onKey(event: React.KeyboardEvent) {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      setIndex(Math.min(creative.frames.length - 1, activeIndex + 1));
    }
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setIndex(Math.max(0, activeIndex - 1));
    }
  }

  return (
    <div className="@container space-y-4" onKeyDown={onKey}>
      <div className="grid gap-3 @3xl:grid-cols-[minmax(0,1fr)_240px] @3xl:items-start">
        <div className="rounded-panel border border-line bg-card2/40 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-meta font-semibold tracking-[0.1em] text-foreground/80 uppercase">
              Frame {activeIndex + 1} of {creative.frames.length}
            </h4>
            <div className="flex gap-1">
              <button
                type="button"
                onClick={() => setIndex(Math.max(0, activeIndex - 1))}
                disabled={activeIndex === 0}
                className="btn btn-ghost h-11 w-11 px-0 text-meta lg:h-8 lg:w-8"
                aria-label="Previous frame"
              >
                ←
              </button>
              <button
                type="button"
                onClick={() => setIndex(Math.min(creative.frames.length - 1, activeIndex + 1))}
                disabled={activeIndex >= creative.frames.length - 1}
                className="btn btn-ghost h-11 w-11 px-0 text-meta lg:h-8 lg:w-8"
                aria-label="Next frame"
              >
                →
              </button>
            </div>
          </div>
          {active && (
            <div className="mt-2 space-y-2">
              <TextField
                label="Frame text"
                value={active.text}
                onChange={(value) => setFrame("text", value)}
                maxLength={240}
                rows={3}
                disabled={lockedCreative}
              />
              <TextField
                label="Sticker prompt"
                value={active.sticker}
                onChange={(value) => setFrame("sticker", value)}
                maxLength={160}
                rows={2}
                disabled={lockedCreative}
                hint="Add this sticker by hand in the app; nothing is posted automatically."
              />
              <TextField
                label="Fallback if the sticker is unavailable"
                value={active.fallback}
                onChange={(value) => setFrame("fallback", value)}
                maxLength={240}
                rows={2}
                disabled={lockedCreative}
              />
              <div className="flex flex-wrap gap-1.5 pt-1">
                <button
                  type="button"
                  onClick={addFrame}
                  disabled={lockedCreative || creative.frames.length >= 8}
                  className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta"
                >
                  + Frame
                </button>
                <button
                  type="button"
                  onClick={removeFrame}
                  disabled={lockedCreative || creative.frames.length <= 1}
                  className="btn btn-ghost h-11 lg:h-8 px-2.5 text-meta text-muted hover:text-bad"
                >
                  Remove frame
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="order-first flex items-start justify-center @3xl:order-none @3xl:sticky @3xl:top-[calc(var(--header-h)+16px)]">
          <div className="aspect-[9/16] w-full max-w-[240px] overflow-hidden rounded-panel border border-line bg-black/50 p-2.5">
            <div className="flex h-full flex-col rounded-control border border-line/60 bg-card/80 p-3">
              <div className="flex gap-1" aria-hidden>
                {creative.frames.map((frame, position) => (
                  <span
                    key={frame.id}
                    className={`h-0.5 flex-1 rounded ${
                      position <= activeIndex ? "bg-accentsoft" : "bg-line"
                    }`}
                  />
                ))}
              </div>
              <p className="mt-3 flex-1 text-meta leading-snug font-medium">
                {active?.text || "Frame text"}
              </p>
              {active?.sticker && (
                <span className="mt-2 self-start rounded-full border border-accentsoft/40 bg-accent/15 px-2 py-0.5 text-eyebrow text-accentsoft">
                  {active.sticker}
                </span>
              )}
              <p className="mt-2 text-eyebrow leading-snug text-muted/70">
                {channelName} story · vertical
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function StaticEditor({
  creative,
  locked,
  onChange,
}: {
  creative: StaticCreative;
  locked: string[];
  onChange: (next: StaticCreative) => void;
}) {
  const lockedCreative = locked.includes("creative");

  function set<K extends keyof StaticCreative>(key: K, value: StaticCreative[K]) {
    onChange({ ...creative, [key]: value });
  }

  return (
    <div className="@container space-y-4">
      <div className="grid gap-3 @3xl:grid-cols-[minmax(0,1fr)_240px] @3xl:items-start">
        <div className="space-y-2">
          <TextField
            label="Headline"
            value={creative.headline}
            onChange={(value) => set("headline", value)}
            maxLength={160}
            rows={2}
            disabled={lockedCreative}
          />
          <TextField
            label="Body"
            value={creative.body}
            onChange={(value) => set("body", value)}
            maxLength={1200}
            rows={6}
            disabled={lockedCreative}
          />
          <TextField
            label="Image direction"
            value={creative.imageDirection}
            onChange={(value) => set("imageDirection", value)}
            maxLength={400}
            rows={2}
            disabled={lockedCreative}
            hint="What to use as the image, if anything. Text-only is allowed."
          />
        </div>
        <div className="order-first rounded-panel border border-line bg-card2/40 p-3 @3xl:order-none @3xl:sticky @3xl:top-[calc(var(--header-h)+16px)]">
          <p className="text-eyebrow tracking-[0.14em] text-muted uppercase">Sample post</p>
          <div className="mt-2 rounded-control border border-line bg-card p-3">
            <p className="text-meta leading-snug font-semibold">{creative.headline || "Headline"}</p>
            <p className="mt-2 text-meta leading-relaxed whitespace-pre-wrap text-muted">
              {creative.body || "Body text — line breaks are kept as you typed them."}
            </p>
            {creative.imageDirection && (
              <p className="mt-2 border-t border-line/70 pt-2 text-eyebrow leading-snug text-muted/80">
                Image: {creative.imageDirection}
              </p>
            )}
          </div>
        </div>
      </div>

      <TextField
        label="Post caption"
        value={creative.caption}
        onChange={(value) => set("caption", value)}
        rows={4}
        maxLength={900}
        disabled={lockedCreative}
        hint="Optional channel caption. The body above is the post itself."
      />

      <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <CopyButton
          text={[creative.headline, creative.body, creative.caption].filter(Boolean).join("\n\n")}
          label="Copy post text"
        />
      </div>
    </div>
  );
}

export function WorkEditor({
  creative,
  locked,
  onChange,
  dayId,
}: {
  creative: WorkCreative;
  locked: string[];
  onChange: (next: WorkCreative) => void;
  dayId: string;
}) {
  const lockedCreative = locked.includes("creative");
  const [newStep, setNewStep] = useState("");
  const steps = creative.steps;

  function setStep(index: number, text: string) {
    onChange({
      ...creative,
      steps: steps.map((step, position) => (position === index ? { ...step, text } : step)),
    });
  }

  function move(index: number, delta: number) {
    const target = index + delta;
    if (target < 0 || target >= steps.length) return;
    const next = [...steps];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    onChange({ ...creative, steps: next });
  }

  function add() {
    const text = newStep.trim();
    if (!text) return;
    onChange({
      ...creative,
      steps: [
        ...steps,
        { id: `${dayId}-st${steps.length + 1}-${Date.now().toString(36)}`, text },
      ],
    });
    setNewStep("");
  }

  function remove(index: number) {
    if (steps.length <= 1) return;
    onChange({ ...creative, steps: steps.filter((_, position) => position !== index) });
  }

  return (
    <div className="space-y-4">
      <div className="rounded-panel border border-line bg-card2/40 p-3">
        <h4 className="text-meta font-semibold tracking-[0.1em] text-foreground/80 uppercase">
          Steps
        </h4>
        <p className="mt-1 text-meta leading-snug text-muted">
          This day has no post or video, so there is nothing to render.
        </p>
        <ol className="mt-2 space-y-1.5">
          {steps.map((step, index) => (
            <li key={step.id} className="flex items-start gap-2">
              <span className="mt-2 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-line bg-card text-eyebrow tabular-nums text-muted">
                {index + 1}
              </span>
              <textarea
                value={step.text}
                onChange={(event) => setStep(index, event.target.value)}
                rows={2}
                disabled={lockedCreative}
                aria-label={`Step ${index + 1}`}
                className="field min-w-0 flex-1 resize-y px-2.5 py-1.5 text-meta leading-snug"
              />
              <div className="flex shrink-0 flex-col">
                <button
                  type="button"
                  onClick={() => move(index, -1)}
                  disabled={index === 0 || lockedCreative}
                  className="btn btn-quiet h-11 w-11 text-meta lg:h-8 lg:w-8"
                  aria-label={`Move step ${index + 1} up`}
                >
                  ↑
                </button>
                <button
                  type="button"
                  onClick={() => move(index, 1)}
                  disabled={index >= steps.length - 1 || lockedCreative}
                  className="btn btn-quiet h-11 w-11 text-meta lg:h-8 lg:w-8"
                  aria-label={`Move step ${index + 1} down`}
                >
                  ↓
                </button>
              </div>
              <button
                type="button"
                onClick={() => remove(index)}
                disabled={steps.length <= 1 || lockedCreative}
                className="btn btn-quiet h-11 w-11 shrink-0 text-meta lg:h-8 lg:w-8"
                aria-label={`Remove step ${index + 1}`}
              >
                ✕
              </button>
            </li>
          ))}
        </ol>

        <div className="mt-2 flex gap-1.5">
          <input
            value={newStep}
            onChange={(event) => setNewStep(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                add();
              }
            }}
            placeholder="Add a step"
            disabled={lockedCreative}
            className="field h-9 min-w-0 flex-1 px-2.5 text-meta"
          />
          <button
            type="button"
            onClick={add}
            disabled={!newStep.trim() || lockedCreative}
            className="btn btn-ghost h-11 lg:h-9 px-3 text-meta"
          >
            Add
          </button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Success signal"
          value={creative.successSignal}
          onChange={(value) => onChange({ ...creative, successSignal: value })}
          maxLength={240}
          rows={2}
          disabled={lockedCreative}
          hint="How you will know this worked."
        />
        <LineField
          label="Destination"
          value={creative.destination}
          onChange={(value) => onChange({ ...creative, destination: value })}
          placeholder="Instagram bio"
          disabled={lockedCreative}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <CopyButton
          text={steps.map((step, index) => `${index + 1}. ${step.text}`).join("\n")}
          label="Copy steps"
        />
      </div>
    </div>
  );
}

/** A small inline confirmation used by the work-day checklist below. */
export function InlineDone({
  done,
  onChange,
  label,
}: {
  done: boolean;
  onChange: (value: boolean) => void;
  label: string;
}) {
  return <CheckRow checked={done} onChange={onChange} label={label} />;
}
