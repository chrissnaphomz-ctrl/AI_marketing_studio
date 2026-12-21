"use client";

import { useState } from "react";
import type { ListingDetail } from "@/lib/types";
import { Tabs, type TabItem } from "./ui";
import { DescriptionStudio } from "./DescriptionStudio";
import { PhotoStudio } from "./PhotoStudio";
import { VideoStudio } from "./VideoStudio";

type Tab = "description" | "photos" | "video";

function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function StudioTabs({ listing }: { listing: ListingDetail }) {
  const [tab, setTab] = useState<Tab>("description");

  const tabs: Array<TabItem<Tab>> = [
    { id: "description", label: "Listing description", hint: "copy + fair housing" },
    { id: "photos", label: "Photo editor", hint: `${listing.photos.length} photos` },
    { id: "video", label: "Video reel", hint: "9:16 from photos" },
  ];

  function change(next: Tab) {
    setTab(next);
    // On a phone the tab strip is sticky, so landing mid-panel would hide the
    // section's first line under it. Bring the panel's top back into view --
    // the panel that was just selected, not always the first one.
    if (window.matchMedia("(max-width: 767px)").matches) {
      window.setTimeout(() => {
        document.getElementById(`studio-panel-${next}`)?.scrollIntoView({
          block: "start",
          behavior: reducedMotion() ? "auto" : "smooth",
        });
      }, 0);
    }
  }

  return (
    <section className="min-w-0">
      {/* Sticks under the viewport top on mobile; a normal strip on desktop. */}
      <div className="sticky top-0 z-10 -mx-1 mb-4 border-b border-line bg-background/95 px-1 py-2 backdrop-blur md:static md:mb-5 md:border-0 md:bg-transparent md:p-0 md:backdrop-blur-none">
        <Tabs
          items={tabs}
          value={tab}
          onChange={change}
          label="Studio sections"
          idBase="studio"
        />
      </div>

      {/*
       * All three panels stay mounted. The photo edit and the reel render are
       * server-side jobs whose progress lives in the component that started
       * them; unmounting a tab would drop the poll and make a running render
       * look abandoned. `hidden` keeps the inactive panels out of the a11y tree
       * and out of the tab order.
       */}
      <div
        id="studio-panel-description"
        role="tabpanel"
        aria-labelledby="studio-tab-description"
        tabIndex={-1}
        hidden={tab !== "description"}
        className="scroll-mt-[calc(var(--header-h)+8px)] outline-none"
      >
        <DescriptionStudio listing={listing} />
      </div>
      <div
        id="studio-panel-photos"
        role="tabpanel"
        aria-labelledby="studio-tab-photos"
        tabIndex={-1}
        hidden={tab !== "photos"}
        className="scroll-mt-[calc(var(--header-h)+8px)] outline-none"
      >
        <PhotoStudio listing={listing} />
      </div>
      <div
        id="studio-panel-video"
        role="tabpanel"
        aria-labelledby="studio-tab-video"
        tabIndex={-1}
        hidden={tab !== "video"}
        className="scroll-mt-[calc(var(--header-h)+8px)] outline-none"
      >
        <VideoStudio listing={listing} />
      </div>
    </section>
  );
}
