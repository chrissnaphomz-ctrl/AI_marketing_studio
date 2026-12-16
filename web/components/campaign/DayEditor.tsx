"use client";

import { useState } from "react";
import type { Campaign, CampaignDay, Creative, DayPreview } from "@/lib/types";
import { useCampaign } from "./context";
import { DailyBrief } from "./DailyBrief";
import { ScriptEditor } from "./ScriptEditor";
import { CarouselEditor, StaticEditor, StoryEditor, WorkEditor } from "./FormatEditors";
import { ScenePreview } from "./ScenePreview";
import { CHANNEL_LABELS, FORMAT_LABELS } from "./logic";

/* --------------------------------------------------------------------------
 * Day editor — chooses the format-specific editor and lays out the day
 * ------------------------------------------------------------------------ */

export function DayEditor({
  day,
  campaign,
  timeZone,
  today,
  draftPresent,
  onMakeProposal,
}: {
  day: CampaignDay;
  campaign: Campaign;
  timeZone: string;
  today: string;
  draftPresent: boolean;
  onMakeProposal: (day: number) => void;
}) {
  const { patch } = useCampaign();
  const sectionId = `day-${day.id}`;
  // The live preview record, kept here so the distribution cards can offer the
  // same file the player is showing rather than the copy stored on the day.
  const [livePreview, setLivePreview] = useState<DayPreview | null>(null);
  // A day marked done is a record of what happened. The server only accepts its
  // checklist and locks, so the copy editors are shown read-only rather than
  // letting an edit type itself into a save that cannot land.
  const completed = day.status === "done";
  const readOnly = completed ? [...new Set([...day.locked, "creative"])] : day.locked;
  const canPropose = day.day < campaign.days.length &&
    campaign.checkpoints.some((checkpoint) => checkpoint.day === day.day);

  function setCreative(creative: Creative) {
    patch(day.id, { creative });
  }

  const editor = (() => {
    switch (day.creative.type) {
      case "reel":
        return (
          <ScriptEditor
            creative={day.creative}
            locked={readOnly}
            onChange={setCreative}
            dayId={day.id}
          />
        );
      case "carousel":
        return (
          <CarouselEditor
            creative={day.creative}
            locked={readOnly}
            onChange={setCreative}
            dayId={day.id}
          />
        );
      case "story":
        return (
          <StoryEditor
            creative={day.creative}
            locked={readOnly}
            onChange={setCreative}
            dayId={day.id}
            channelName={
              CHANNEL_LABELS[day.placements[0]?.channel ?? campaign.settings.primaryChannel] ??
              "Instagram"
            }
          />
        );
      case "static":
        return (
          <StaticEditor creative={day.creative} locked={day.locked} onChange={setCreative} />
        );
      case "work":
        return (
          <WorkEditor
            creative={day.creative}
            locked={readOnly}
            onChange={setCreative}
            dayId={day.id}
          />
        );
    }
  })();

  return (
    <article aria-labelledby={`${sectionId}-objective`} className="min-w-0">
      <DailyBrief
        previewVideoUrl={
          livePreview && (livePreview.status === "ready" || livePreview.status === "stale")
            ? livePreview.videoUrl
            : null
        }
        day={day}
        campaign={campaign}
        audience={campaign.settings.audience}
        timeZone={timeZone}
        today={today}
        create={
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-1.5 text-[10px] tracking-[0.1em] text-muted uppercase">
              <span>{FORMAT_LABELS[day.format]}</span>
              {draftPresent && (
                <>
                  <span aria-hidden>·</span>
                  <span className="text-warn normal-case tracking-normal">Unsaved edits</span>
                </>
              )}
            </div>
            {completed && (
              <p className="rounded-lg border border-good/30 bg-good/[0.06] px-2.5 py-1.5 text-[10.5px] leading-snug text-good">
                This day is complete, so its script is a record. Reopen it to edit the copy;
                the checklist stays editable.
              </p>
            )}
            {editor}
            <LockControl day={day} />
          </div>
        }
      />

      {day.format === "reel" && (
        <section
          aria-labelledby="day-preview"
          className="mt-3 border-t border-line/70 pt-3"
        >
          <h3
            id="day-preview"
            className="text-[12px] font-semibold tracking-[0.1em] text-foreground/85 uppercase"
          >
            Preview
          </h3>
          <div className="mt-1.5 max-w-md">
            <ScenePreview
              key={day.id}
              agentId={campaign.agentId}
              agentName={campaign.agentName}
              day={day}
              timeZone={timeZone}
              onPreview={setLivePreview}
            />
          </div>
        </section>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/60 pt-2.5">
        {canPropose ? (
          <>
            <button
              type="button"
              onClick={() => onMakeProposal(day.day)}
              className="btn btn-ghost h-9 px-2.5 text-[11px]"
            >
              Propose a revision
            </button>
            <span className="text-[10px] text-muted">
              Uses the results you entered to suggest a change to the days ahead.
            </span>
          </>
        ) : (
          <span className="text-[10px] leading-snug text-muted">
            {day.day === campaign.days.length
              ? "There are no remaining days to revise. Record final results to close the campaign."
              : "Record results on day 3, 7 or 10 to propose a revision."}
          </span>
        )}
      </div>
    </article>
  );
}
function LockControl({ day }: { day: CampaignDay }) {
  const { patch } = useCampaign();
  const creativeLocked = day.locked.includes("creative");
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line/70 bg-card2/40 px-2.5 py-1.5">
      <span className="text-[9.5px] tracking-[0.12em] text-muted uppercase">Revision lock</span>
      <button
        type="button"
        onClick={() =>
          patch(day.id, {
            locked: creativeLocked
              ? day.locked.filter((path) => path !== "creative")
              : [...day.locked, "creative"],
          })
        }
        aria-pressed={creativeLocked}
        className="btn btn-ghost h-8 px-2.5 text-[11px]"
      >
        {creativeLocked ? "Unlock this text" : "Lock this text"}
      </button>
      <span className="text-[10px] leading-snug text-muted">
        {creativeLocked
          ? "Locked. Revisions will not rewrite this script."
          : "Locks the script so an accepted revision cannot rewrite it."}
      </span>
    </div>
  );
}

