"use client";

import { useEffect, useRef, useState } from "react";
import type { CampaignScene, ReelCreative } from "@/lib/types";
import { CopyButton, LineField, TextField } from "./fields";
import { minutesText } from "./logic";

/**
 * The reel editor. Three things are edited in three places on purpose:
 * the spoken words (what is said), the on-screen text (what is read), and the
 * post caption (which never appears in the video). Editing a caption cannot
 * mark a rendered preview stale because the fingerprint does not include it.
 */

type SceneKey = "spoken" | "overlay" | "shot" | "at";

export function ScriptEditor({
  creative,
  locked,
  onChange,
  dayId,
}: {
  creative: ReelCreative;
  locked: string[];
  onChange: (next: ReelCreative) => void;
  dayId: string;
}) {
  const [sceneIndex, setSceneIndex] = useState(0);
  const [readThrough, setReadThrough] = useState(false);
  const activeIndex = Math.min(sceneIndex, creative.scenes.length - 1);

  const lockedCreative = locked.includes("creative") || locked.includes("creative.scenes");

  function set<K extends keyof ReelCreative>(key: K, value: ReelCreative[K]) {
    onChange({ ...creative, [key]: value });
  }

  function setScene(index: number, key: SceneKey, value: string) {
    const scenes = creative.scenes.map((scene, position) =>
      position === index ? { ...scene, [key]: value } : scene,
    );
    onChange({ ...creative, scenes });
  }

  function moveScene(index: number, delta: number) {
    const target = index + delta;
    if (target < 0 || target >= creative.scenes.length) return;
    const scenes = [...creative.scenes];
    const [item] = scenes.splice(index, 1);
    scenes.splice(target, 0, item);
    setSceneIndex(target);
    onChange({ ...creative, scenes });
  }

  function addScene() {
    const next: CampaignScene = {
      id: `${dayId}-s${creative.scenes.length + 1}-${Date.now().toString(36)}`,
      at: "",
      spoken: "",
      overlay: "",
      shot: "",
    };
    onChange({ ...creative, scenes: [...creative.scenes, next] });
    setSceneIndex(creative.scenes.length);
  }

  function removeScene(index: number) {
    if (creative.scenes.length <= 1) return;
    const scenes = creative.scenes.filter((_, position) => position !== index);
    setSceneIndex(Math.max(0, Math.min(index, scenes.length - 1)));
    onChange({ ...creative, scenes });
  }

  const spokenWords = creative.scenes.map((scene) => scene.spoken.trim()).filter(Boolean).join("\n\n");
  const production = [
    `HOOK — ${creative.hook}`,
    creative.cover ? `COVER — ${creative.cover}` : "",
    "",
    ...creative.scenes.map(
      (scene, index) =>
        `${index + 1}. ${scene.at || "untimed"}${scene.shot ? ` · ${scene.shot}` : ""}\n   ${scene.spoken}${scene.overlay ? `\n   ON SCREEN: ${scene.overlay}` : ""}`,
    ),
    "",
    `CLOSE — ${creative.cta}`,
    creative.alternativeVisual ? `ALT VISUAL — ${creative.alternativeVisual}` : "",
  ]
    .filter((line) => line !== "")
    .join("\n");

  if (readThrough) {
    return (
      <ReadThrough
        creative={creative}
        onExit={() => setReadThrough(false)}
      />
    );
  }

  const active = creative.scenes[activeIndex];
  const seconds = estimateSeconds(creative);

  return (
    <div className="space-y-3.5">
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Hook — first line"
          value={creative.hook}
          onChange={(value) => set("hook", value)}
          maxLength={160}
          rows={2}
          disabled={lockedCreative}
          hint="Reads on screen and starts the spoken script."
        />
        <TextField
          label="Cover text"
          value={creative.cover}
          onChange={(value) => set("cover", value)}
          maxLength={120}
          rows={2}
          disabled={lockedCreative}
          hint="Optional title card. Empty means the hook is the title."
        />
      </div>

      <div className="rounded-xl border border-line bg-card2/40">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-3 py-2">
          <div className="flex items-center gap-2">
            <h4 className="text-[11px] font-semibold tracking-[0.1em] text-foreground/80 uppercase">
              Scenes
            </h4>
            <span className="text-[10.5px] text-muted tabular-nums">
              {creative.scenes.length} · about {minutesText(Math.max(1, Math.round(seconds / 60)))} spoken
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setReadThrough(true)}
              className="btn btn-ghost h-8 px-2.5 text-[11px]"
            >
              Read-through
            </button>
            <button
              type="button"
              onClick={addScene}
              disabled={lockedCreative || creative.scenes.length >= 12}
              className="btn btn-ghost h-8 px-2.5 text-[11px]"
            >
              + Scene
            </button>
          </div>
        </div>

        {lockedCreative && (
          <p className="border-b border-line/70 bg-warn/[0.06] px-3 py-1.5 text-[10.5px] text-warn">
            This script is locked, so revisions will leave it alone. Unlock it in the
            day’s lock control to edit.
          </p>
        )}

        <div className="flex gap-1 overflow-x-auto px-2 py-2 scroll-thin">
          {creative.scenes.map((scene, index) => (
            <button
              key={scene.id}
              type="button"
              onClick={() => setSceneIndex(index)}
              aria-current={index === activeIndex ? "true" : undefined}
              className={`flex min-w-[44px] shrink-0 flex-col items-center justify-center rounded-lg border px-2 py-1.5 text-[11px] transition-colors ${
                index === activeIndex
                  ? "border-accentsoft/60 bg-accent/15 text-foreground"
                  : "border-line bg-card text-muted hover:text-foreground"
              }`}
            >
              <span className="font-medium tabular-nums">{index + 1}</span>
              <span className="mt-0.5 max-w-[72px] truncate text-[9px] tracking-wide opacity-70">
                {scene.at || "—"}
              </span>
            </button>
          ))}
        </div>

        {active && (
          <div className="border-t border-line/70 p-3">
            <div className="grid gap-2 sm:grid-cols-[88px_minmax(0,1fr)]">
              <LineField
                label="Timing"
                value={active.at}
                onChange={(value) => setScene(activeIndex, "at", value)}
                placeholder="0-3 s"
                disabled={lockedCreative}
              />
              <LineField
                label="Shot / where"
                value={active.shot}
                onChange={(value) => setScene(activeIndex, "shot", value)}
                placeholder="Walking from the car, phone at chest height"
                disabled={lockedCreative}
              />
            </div>

            <div className="mt-2 grid gap-2 lg:grid-cols-2">
              <TextField
                label={`Spoken — scene ${activeIndex + 1}`}
                value={active.spoken}
                onChange={(value) => setScene(activeIndex, "spoken", value)}
                rows={4}
                maxLength={900}
                disabled={lockedCreative}
                hint="Exactly what you say out loud."
              />
              <TextField
                label="On-screen text"
                value={active.overlay}
                onChange={(value) => setScene(activeIndex, "overlay", value)}
                rows={4}
                maxLength={80}
                disabled={lockedCreative}
                hint="Short overlay. Six or seven words reads on a phone."
              />
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => moveScene(activeIndex, -1)}
                disabled={activeIndex === 0 || lockedCreative}
                className="btn btn-ghost h-8 px-2.5 text-[11px]"
                aria-label={`Move scene ${activeIndex + 1} earlier`}
              >
                ← Move earlier
              </button>
              <button
                type="button"
                onClick={() => moveScene(activeIndex, 1)}
                disabled={activeIndex >= creative.scenes.length - 1 || lockedCreative}
                className="btn btn-ghost h-8 px-2.5 text-[11px]"
                aria-label={`Move scene ${activeIndex + 1} later`}
              >
                Move later →
              </button>
              <button
                type="button"
                onClick={() => removeScene(activeIndex)}
                disabled={creative.scenes.length <= 1 || lockedCreative}
                className="btn btn-ghost ml-auto h-8 px-2.5 text-[11px] text-muted hover:text-bad"
              >
                Remove scene
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <TextField
          label="Ending / call to action"
          value={creative.cta}
          onChange={(value) => set("cta", value)}
          rows={2}
          maxLength={200}
          disabled={lockedCreative}
          hint="The single thing to do next. Kept in the teaser’s closing card."
        />
        <TextField
          label="Alternative visual"
          value={creative.alternativeVisual}
          onChange={(value) => set("alternativeVisual", value)}
          rows={2}
          maxLength={400}
          disabled={lockedCreative}
          hint="What to film if the planned shot is not possible."
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line/70 pt-3">
        <CopyButton text={creative.scenes.map((scene) => scene.spoken).join("\n\n")} label="Copy spoken words" />
        <CopyButton text={production} label="Copy production script" />
        <p className="text-[10.5px] leading-snug text-muted">
          Spoken words only, or the full script with timings and shot notes.
        </p>
      </div>
      {spokenWords.length === 0 && (
        <p className="text-[10.5px] text-muted">No spoken words yet — every scene needs them.</p>
      )}
    </div>
  );
}

/** One scene at a time, large type, phone first. */
function ReadThrough({
  creative,
  onExit,
}: {
  creative: ReelCreative;
  onExit: () => void;
}) {
  const [index, setIndex] = useState(0);
  const exitRef = useRef<HTMLButtonElement | null>(null);
  const scenes = creative.scenes;
  const active = scenes[index];

  useEffect(() => {
    exitRef.current?.focus();
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onExit();
      }
      if (event.key === "ArrowRight") setIndex((i) => Math.min(scenes.length - 1, i + 1));
      if (event.key === "ArrowLeft") setIndex((i) => Math.max(0, i - 1));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [scenes.length, onExit]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="read-through-title"
      className="fixed inset-0 z-50 flex flex-col bg-background/97 backdrop-blur-sm"
    >
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h3 id="read-through-title" className="text-[13px] font-semibold">
            Read-through
          </h3>
          <p className="text-[10.5px] text-muted tabular-nums">
            Scene {index + 1} of {scenes.length}
          </p>
        </div>
        <button
          ref={exitRef}
          type="button"
          onClick={onExit}
          className="btn btn-ghost h-10 px-3 text-[12px]"
        >
          Exit read-through
        </button>
      </div>

      <div className="flex flex-1 items-center justify-center overflow-y-auto px-4 py-6">
        {active && (
          <div className="w-full max-w-xl">
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
              <span className="rounded-full border border-line px-2 py-0.5 tabular-nums">
                {active.at || "untimed"}
              </span>
              {active.shot && <span className="truncate">{active.shot}</span>}
            </div>
            <p className="mt-4 text-[22px] leading-relaxed font-medium sm:text-[26px]">
              {active.spoken || "No spoken words on this scene yet."}
            </p>
            {active.overlay && (
              <p className="mt-4 rounded-lg border border-line bg-card2/60 px-3 py-2 text-[12.5px] text-muted">
                <span className="mr-1.5 text-[9.5px] tracking-[0.12em] uppercase opacity-70">
                  On screen
                </span>
                {active.overlay}
              </p>
            )}
          </div>
        )}
      </div>

      <div className="border-t border-line px-4 py-3">
        <div className="mx-auto flex max-w-xl items-center gap-2">
          <button
            type="button"
            onClick={() => setIndex((i) => Math.max(0, i - 1))}
            disabled={index === 0}
            className="btn btn-ghost h-11 flex-1 px-3 text-[13px]"
          >
            ← Previous
          </button>
          <button
            type="button"
            onClick={() => setIndex((i) => Math.min(scenes.length - 1, i + 1))}
            disabled={index >= scenes.length - 1}
            className="btn btn-primary h-11 flex-1 px-3 text-[13px]"
          >
            Next →
          </button>
        </div>
        <p className="mt-2 text-center text-[10px] text-muted">
          Arrow keys move between scenes; Escape exits. Recording stays in your camera app —
          this release does not record.
        </p>
      </div>
    </div>
  );
}

/** Rough spoken length: 2.6 words a second, rounded to whole seconds. */
export function estimateSeconds(creative: ReelCreative): number {
  const words = creative.scenes.reduce(
    (count, scene) => count + scene.spoken.trim().split(/\s+/).filter(Boolean).length,
    0,
  );
  const hookWords = creative.hook.trim().split(/\s+/).filter(Boolean).length;
  return Math.round((words + hookWords) / 2.6);
}
