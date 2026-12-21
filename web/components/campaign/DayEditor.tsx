"use client";

import type { Campaign, CampaignDay, Creative } from "@/lib/types";
import { useCampaign } from "./context";
import { DailyBrief } from "./DailyBrief";
import { ScriptEditor } from "./ScriptEditor";
import { CarouselEditor, StaticEditor, StoryEditor, WorkEditor } from "./FormatEditors";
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
  previewVideoUrl,
  showPreviewButton,
  onOpenPreview,
  onMakeProposal,
}: {
  day: CampaignDay;
  campaign: Campaign;
  timeZone: string;
  today: string;
  draftPresent: boolean;
  /** The rendered teaser, owned by the workspace so one file serves the day. */
  previewVideoUrl: string | null;
  showPreviewButton: boolean;
  onOpenPreview: () => void;
  onMakeProposal: (day: number) => void;
}) {
  const { patch } = useCampaign();
  const sectionId = `day-${day.id}`;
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
        previewVideoUrl={previewVideoUrl}
        day={day}
        campaign={campaign}
        audience={campaign.settings.audience}
        timeZone={timeZone}
        today={today}
        showPreviewButton={showPreviewButton}
        onOpenPreview={onOpenPreview}
        create={
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-1.5 text-eyebrow tracking-[0.12em] text-muted uppercase">
              <span>{FORMAT_LABELS[day.format]}</span>
              {draftPresent && (
                <>
                  <span aria-hidden>·</span>
                  <span className="text-warn normal-case tracking-normal">Unsaved edits</span>
                </>
              )}
            </div>
            {completed && (
              <p className="rounded-control border border-good/30 bg-good/[0.06] px-3 py-2 text-meta leading-snug text-good">
                This day is complete, so its script is a record. Reopen it to edit the copy;
                the checklist stays editable.
              </p>
            )}
            {editor}
            <LockControl day={day} />
          </div>
        }
      />

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line/60 pt-3">
        {canPropose ? (
          <>
            <button
              type="button"
              onClick={() => onMakeProposal(day.day)}
              className="btn btn-ghost h-11 lg:h-10 px-3 text-meta"
            >
              Propose a revision
            </button>
            <span className="max-w-[52ch] text-meta leading-snug text-muted">
              Uses the results you entered to suggest a change to the days ahead.
            </span>
          </>
        ) : (
          <span className="max-w-[52ch] text-meta leading-snug text-muted">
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
    <div className="flex flex-wrap items-center gap-2 rounded-control border border-line/70 bg-card2/40 px-3 py-2">
      <span className="text-eyebrow tracking-[0.12em] text-muted uppercase">Revision lock</span>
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
        className="btn btn-ghost h-11 px-2.5 text-meta lg:h-8"
      >
        {creativeLocked ? "Unlock this text" : "Lock this text"}
      </button>
      <span className="max-w-[52ch] text-meta leading-snug text-muted">
        {creativeLocked
          ? "Locked. Revisions will not rewrite this script."
          : "Locks the script so an accepted revision cannot rewrite it."}
      </span>
    </div>
  );
}
