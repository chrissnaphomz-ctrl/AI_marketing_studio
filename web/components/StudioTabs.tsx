"use client";

import { useState } from "react";
import type { ListingDetail } from "@/lib/types";
import { DescriptionStudio } from "./DescriptionStudio";
import { PhotoStudio } from "./PhotoStudio";
import { VideoStudio } from "./VideoStudio";

type Tab = "description" | "photos" | "video";

export function StudioTabs({ listing }: { listing: ListingDetail }) {
  const [tab, setTab] = useState<Tab>("description");

  const tabs: Array<{ id: Tab; label: string; hint: string }> = [
    { id: "description", label: "Listing description", hint: "copy + fair housing" },
    { id: "photos", label: "Photo editor", hint: `${listing.photos.length} photos` },
    { id: "video", label: "Video reel", hint: "9:16 from photos" },
  ];

  return (
    <section className="min-w-0">
      <div className="mb-4 flex gap-1 rounded-xl border border-line bg-card p-1">
        {tabs.map((item) => (
          <button
            key={item.id}
            onClick={() => setTab(item.id)}
            className={`flex-1 rounded-lg px-4 py-2.5 text-left text-sm transition-colors ${
              tab === item.id
                ? "bg-card2 text-foreground"
                : "text-muted hover:text-foreground"
            }`}
          >
            <span className="block font-medium">{item.label}</span>
            <span className="block text-[11px] text-muted">{item.hint}</span>
          </button>
        ))}
      </div>

      <div hidden={tab !== "description"}>
        <DescriptionStudio listing={listing} />
      </div>
      <div hidden={tab !== "photos"}>
        <PhotoStudio listing={listing} />
      </div>
      {tab === "video" && <VideoStudio listing={listing} />}
    </section>
  );
}
