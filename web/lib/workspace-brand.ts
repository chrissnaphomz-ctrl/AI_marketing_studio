/**
 * Pure helpers for the brand and agent studios.
 *
 * No React, no network, no randomness: the same inputs always produce the same
 * tiles, captions and presence states, which is what lets `npm run test:brand`
 * (node's built-in runner, stripping types) assert them without a browser.
 *
 * The presence classification lives here because it is the easiest thing in the
 * app to get subtly wrong: `null` is "not checked", `0` is "checked and zero",
 * and a source that answered with only a namesake's account is "not confirmed".
 * Collapsing any of those into "none" is how a blocked scraper becomes "this
 * agent has no presence" in a client-facing sentence.
 */

import type { BrandKit } from "./workspace-types";

/* --------------------------------------------------------------- presence */

export type PresenceStatus = "found" | "absent" | "ambiguous" | "unknown";

export type PresenceRow = {
  key: string;
  value: string | null;
  status: PresenceStatus;
  note: string;
};

export type SocialEvidence = {
  website: string | null;
  instagramHandle: string | null;
  tiktokHandle: string | null;
  facebookUrl: string | null;
  linkedinUrl: string | null;
  activeAdCount: number | null;
  failures: Array<{ source: string; reason: string }>;
  notes?: Record<string, string>;
};

const NOT_CONFIRMED = /not confirmed|same-named|ambiguous|could not (confirm|attribute)/i;
const ABSENT = /not found|no active|no (page|profile|account)|none found/i;

export function presenceRows(social: SocialEvidence | null | undefined): PresenceRow[] | null {
  if (!social) return null;
  const notes = social.notes ?? {};
  const failed = new Set((social.failures ?? []).map((item) => item.source));
  const status = (key: string, value: string | null): PresenceStatus => {
    if (value) return "found";
    const why = notes[key] ?? "";
    if (NOT_CONFIRMED.test(why)) return "ambiguous";
    if (ABSENT.test(why)) return "absent";
    return "unknown";
  };
  const handle = (value: string | null) => (value ? `@${value}` : null);
  const values: Record<string, string | null> = {
    website: social.website,
    instagram: handle(social.instagramHandle),
    tiktok: handle(social.tiktokHandle),
    facebook: social.facebookUrl,
    linkedin: social.linkedinUrl,
    ads: social.activeAdCount === null ? null : `${social.activeAdCount} active ads`,
  };
  return ["website", "instagram", "tiktok", "facebook", "linkedin", "ads"].map((key) => {
    const value = values[key];
    return {
      key,
      value,
      status: status(key, value),
      note: notes[key] ?? (failed.has(key) ? "Couldn't check" : ""),
    };
  });
}

/* ------------------------------------------------------------ nine posts */

export type GridPost = {
  id: string;
  headline: string;
  caption: string;
  channel: string;
  theme: string;
  propertyId: string | null;
};

type PropertyFacts = {
  id: string;
  address: string;
  city: string;
  openHouse: string | null;
};

const THEMES = [
  { theme: "Introduction", channel: "instagram", line: "A quiet introduction" },
  { theme: "Just listed", channel: "instagram", line: "Just listed" },
  { theme: "Open house", channel: "instagram", line: "Open house" },
  { theme: "Detail", channel: "instagram", line: "A detail worth pausing on" },
  { theme: "Neighbourhood", channel: "instagram", line: "Around the neighbourhood" },
  { theme: "Process", channel: "instagram", line: "How we prepare a listing" },
  { theme: "Question", channel: "instagram", line: "A question I hear often" },
  { theme: "Closed sale", channel: "instagram", line: "Recently closed" },
  { theme: "Contact", channel: "instagram", line: "Let's talk" },
] as const;

export const GRID_DISCLOSURE =
  "Concept tile: locally drawn from the brand palette. Not a photograph and not a final design.";

/** `closedOk` is true only when the saved portfolio is matched to this agent. */
export function buildProposal(
  kit: Pick<BrandKit, "agentName" | "tagline" | "phone" | "email">,
  properties: PropertyFacts[],
  closedOk: boolean,
): GridPost[] {
  const firstName = kit.agentName ? kit.agentName.split(" ")[0] : "your agent";
  const contact = [kit.phone, kit.email].filter(Boolean).join(" · ") || "contact details to be confirmed";
  return THEMES.map((theme, index) => {
    const listing = properties.length ? properties[index % properties.length] : null;
    let caption: string;
    switch (theme.theme) {
      case "Just listed":
        caption = listing
          ? `${listing.address}${listing.city ? `, ${listing.city}` : ""} is on the market. Ask me for the details and a private walkthrough.`
          : "A new listing goes here. Add a saved property in the property studio and this tile fills with its real address.";
        break;
      case "Open house":
        caption = listing?.openHouse
          ? `Open house at ${listing.address}: ${listing.openHouse}.`
          : "Open-house tile. Add a saved property with a date and this caption names it exactly.";
        break;
      case "Neighbourhood":
        caption = listing?.city
          ? `A walk around ${listing.city}: the streets, the light, the small things that make it feel like home.`
          : "Neighbourhood tile: name the area you actually work in, never a claim about who lives there.";
        break;
      case "Closed sale":
        caption = closedOk
          ? "A recent closing, shared with the client's permission and no identifying details."
          : "Closed-sale tile. Saved portfolio results could not be matched to this agent, so this stays a prompt, not a claim.";
        break;
      case "Contact":
        caption = `Thinking about a move? ${contact}.`;
        break;
      case "Introduction":
        caption = `${kit.tagline || "Plain answers, calm process."} I help buyers and sellers with the whole arc of a move.`;
        break;
      case "Process":
        caption = "What happens before a home goes live: photography, copy, the timing conversation.";
        break;
      case "Question":
        caption = "The answer usually starts with a conversation, not a listing price.";
        break;
      default:
        caption = "One small thing that makes a house feel like home.";
    }
    return {
      id: `post-${index + 1}`,
      headline: theme.line,
      caption: `${caption} — ${firstName}`,
      channel: theme.channel,
      theme: theme.theme,
      propertyId: listing?.id ?? null,
    };
  });
}

export function captionsCsv(posts: GridPost[]): string {
  const rows = [["position", "theme", "headline", "channel", "caption", "propertyId"]];
  posts.forEach((post, index) => rows.push([
    String(index + 1), post.theme, post.headline, post.channel, post.caption, post.propertyId ?? "",
  ]));
  return rows.map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(",")).join("\r\n");
}

/* --------------------------------------------------------------- exports */

export const escapeHtml = (value: string): string =>
  value.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] ?? ch));

/** Browser-only: a Blob download. Guarded so a stray server render is a no-op. */
export function download(name: string, content: string, type: string): void {
  if (typeof window === "undefined") return;
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------------------------------------------------------------- colour */

export function isHex(value: string): boolean {
  return /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(value.trim());
}

export function normaliseHex(value: string): string {
  const hex = value.trim().slice(1);
  return hex.length === 3 ? `#${hex.split("").map((c) => c + c).join("")}` : value.trim();
}

export function readableOn(color: string): string {
  if (!isHex(color)) return "#222521";
  const hex = normaliseHex(color).slice(1);
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const luminance = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  return luminance > 0.55 ? "#222521" : "#ffffff";
}

export function contrastRatio(a: string, b: string): number | null {
  if (!isHex(a) || !isHex(b)) return null;
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const lum = (color: string) => {
    const hex = normaliseHex(color).slice(1);
    const [r, g, bl] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(bl);
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return Math.round(((hi + 0.05) / (lo + 0.05)) * 100) / 100;
}

/** The direction matching a kit's primary colour, if the kit came from one. */
export function directionSlug(kit: Pick<BrandKit, "primary">, directions: Array<{ id: string; primary: string }>): string | null {
  const match = directions.find((d) => d.primary.toLowerCase() === kit.primary.toLowerCase());
  return match?.id ?? null;
}
