"use client";

/* eslint-disable @next/next/no-img-element */

/**
 * Design studio — a native canvas/SVG creative editor.
 *
 * Everything is drawn locally with the Canvas 2D API: three design families,
 * five formats, photo and text layers, drag positioning, layer order, undo/redo
 * and PNG/JPEG export plus a real browser print dialog. No image model, no
 * external font, no network call is made to render or export a design.
 *
 * Honesty rules that are enforced in the editor, not just the copy:
 * - Only system font stacks are used, so an export never depends on a webfont
 *   that the browser might not have loaded.
 * - Demo listings carry a visible "DEMO — fictional listing" footer and a
 *   metadata disclosure. The template content is deterministic and fictional.
 * - A photo that fails to load is drawn as a labelled placeholder rather than
 *   silently dropped, and a tainted canvas reports the export failure.
 *
 * The pure helpers below are exported so the renderer can be checked from a
 * throwaway page without mounting the full editor.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { BrandKit, CreativeAsset, WorkspaceProperty } from "@/lib/workspace-types";
import { useWorkspace } from "./WorkspaceProvider";

/* ----------------------------------------------------------------------- */
/* formats, families, palettes                                             */
/* ----------------------------------------------------------------------- */

export type DesignFormat = "square" | "story" | "flyer" | "card" | "brochure";
export type DesignFamily = "editorial" | "geometric" | "noir";
export type TextRole =
  | "kicker"
  | "headline"
  | "price"
  | "facts"
  | "body"
  | "cta"
  | "agent"
  | "brokerage"
  | "contact"
  | "tagline"
  | "footer"
  | "note";
export type FontKey = "serif" | "sans" | "display" | "mono";

type DesignFormatInfo = {
  label: string;
  width: number;
  height: number;
  print: { w: number; h: number; label: string };
  channel: string;
};

export const DESIGN_FORMATS: Record<DesignFormat, DesignFormatInfo> = {
  square: { label: "Square post", width: 1080, height: 1080, print: { w: 6, h: 6, label: "6 × 6 in" }, channel: "instagram_feed" },
  story: { label: "Story / reel cover", width: 1080, height: 1920, print: { w: 4.5, h: 8, label: "4.5 × 8 in" }, channel: "instagram_story" },
  flyer: { label: "Flyer", width: 1275, height: 1650, print: { w: 8.5, h: 11, label: "8.5 × 11 in" }, channel: "print_flyer" },
  card: { label: "Business card", width: 1050, height: 600, print: { w: 3.5, h: 2, label: "3.5 × 2 in" }, channel: "print_business_card" },
  brochure: { label: "Tri-fold brochure", width: 1650, height: 1275, print: { w: 11, h: 8.5, label: "11 × 8.5 in" }, channel: "print_brochure" },
};

type FamilyPalette = { label: string; blurb: string; background: string; ink: string; soft: string; surface: string };

export const DESIGN_FAMILIES: Record<DesignFamily, FamilyPalette> = {
  editorial: {
    label: "Editorial",
    blurb: "Cream stock, serif headline, hairline frame",
    background: "#f6f2e9",
    ink: "#24261f",
    soft: "#6b6a5e",
    surface: "#efe9dc",
  },
  geometric: {
    label: "Geometric",
    blurb: "Heavy sans, solid blocks, high contrast",
    background: "#fdfdfb",
    ink: "#12130f",
    soft: "#5c5f57",
    surface: "#eef0ea",
  },
  noir: {
    label: "Noir",
    blurb: "Charcoal, ivory type, cinematic photo",
    background: "#14151a",
    ink: "#f3efe6",
    soft: "#a4a29a",
    surface: "#23252c",
  },
};

const FONT_STACKS: Record<FontKey, string> = {
  serif: "Georgia, 'Times New Roman', 'Iowan Old Style', serif",
  sans: "'Helvetica Neue', Helvetica, Arial, system-ui, sans-serif",
  display: "'Trebuchet MS', 'Segoe UI', system-ui, sans-serif",
  mono: "'SFMono-Regular', Menlo, Consolas, monospace",
};

const ROLE_LABELS: Record<TextRole, string> = {
  kicker: "Kicker",
  headline: "Headline",
  price: "Price",
  facts: "Facts line",
  body: "Body copy",
  cta: "Call to action",
  agent: "Agent name",
  brokerage: "Brokerage",
  contact: "Contact line",
  tagline: "Tagline",
  footer: "Footer",
  note: "Text",
};

const PROPERTY_ROLES: TextRole[] = ["kicker", "headline", "price", "facts", "body"];
const BRAND_ROLES: TextRole[] = ["agent", "brokerage", "contact", "tagline", "cta", "footer"];
const HEADING_ROLES: TextRole[] = ["headline", "price", "agent"];

function boundFor(role: TextRole): "brand" | "property" | undefined {
  if (PROPERTY_ROLES.includes(role)) return "property";
  if (BRAND_ROLES.includes(role)) return "brand";
  return undefined;
}

function colorForRole(role: TextRole, colors: { ink: string; soft: string; accent: string }): string {
  if (role === "kicker" || role === "price" || role === "cta") return colors.accent;
  if (role === "facts" || role === "body" || role === "contact" || role === "tagline" || role === "brokerage" || role === "footer") {
    return colors.soft;
  }
  return colors.ink;
}

/* ----------------------------------------------------------------------- */
/* layer model                                                             */
/* ----------------------------------------------------------------------- */

export type TextLayer = {
  id: string;
  kind: "text";
  role: TextRole;
  name: string;
  text: string;
  /** Anchor fractions of width/height. For center/right alignment x is the centre/right edge. */
  x: number;
  y: number;
  /** Wrap width as a fraction of the canvas width. */
  w: number;
  /** Font size in design units; 1080-wide canvas means 1 unit = 1 px. */
  size: number;
  font: FontKey;
  weight: number;
  color: string;
  align: "left" | "center" | "right";
  lineHeight: number;
  tracking: number;
  italic: boolean;
  uppercase: boolean;
  opacity: number;
  visible: boolean;
  boundTo?: "brand" | "property";
};

export type PhotoLayer = {
  id: string;
  kind: "photo";
  name: string;
  x: number;
  y: number;
  w: number;
  h: number;
  radius: number;
  opacity: number;
  visible: boolean;
  url: string | null;
  photoId: string | null;
  photoSourcePropertyId: string | null;
};

export type Layer = TextLayer | PhotoLayer;

export type DesignDoc = {
  id: string;
  name: string;
  family: DesignFamily;
  format: DesignFormat;
  brandKitId: string | null;
  propertyId: string | null;
  background: string;
  accent: string;
  secondary: string;
  brandStamp: string | null;
  layers: Layer[];
};

type Bounds = Record<string, { x: number; y: number; w: number; h: number }>;

export const FALLBACK_BRAND: BrandKit = {
  id: "brand_fallback",
  name: "Studio fallback",
  direction: "neutral",
  primary: "#316650",
  secondary: "#e9efe9",
  accent: "#b58a4b",
  headingFont: "Georgia",
  bodyFont: "Helvetica",
  tagline: "Considered homes, clearly presented",
  tone: "warm",
  agentName: "",
  brokerage: "",
  email: "",
  phone: "",
  logoUrl: null,
  headshotUrl: null,
  updatedAt: "1970-01-01T00:00:00.000Z",
};

/* ----------------------------------------------------------------------- */
/* small utilities                                                         */
/* ----------------------------------------------------------------------- */

let idCounter = 0;
function newId(prefix: string): string {
  idCounter += 1;
  const stamp = Date.now().toString(36).slice(-4);
  return `${prefix}_${stamp}${idCounter.toString(36)}${Math.random().toString(36).slice(2, 5)}`;
}

function validHex(value: string | null | undefined): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  return /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(trimmed) ? trimmed : null;
}

function parseHex(value: string): { r: number; g: number; b: number } | null {
  const hex = validHex(value);
  if (!hex) return null;
  let body = hex.slice(1);
  if (body.length === 3) body = body.split("").map((c) => c + c).join("");
  if (body.length === 8) body = body.slice(0, 6);
  return {
    r: parseInt(body.slice(0, 2), 16),
    g: parseInt(body.slice(2, 4), 16),
    b: parseInt(body.slice(4, 6), 16),
  };
}

function luminance(value: string): number {
  const rgb = parseHex(value);
  if (!rgb) return 0;
  const channel = [rgb.r, rgb.g, rgb.b].map((v) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * channel[0] + 0.7152 * channel[1] + 0.0722 * channel[2];
}

function contrast(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  const hi = Math.max(la, lb);
  const lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

function fontKeyFromName(name: string | null | undefined): FontKey {
  if (!name) return "sans";
  const value = name.toLowerCase();
  if (/mono|courier|consolas|menlo/.test(value)) return "mono";
  if (/georgia|serif|times|playfair|garamond|baskerville|didot|caslon/.test(value)) return "serif";
  if (/display|oswald|impact|trebuchet|archivo|gotham/.test(value)) return "display";
  return "sans";
}

function money(value: number): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }).format(value);
}

function contactLine(brand: BrandKit | null): string {
  const parts = [brand?.email?.trim(), brand?.phone?.trim()].filter((part): part is string => !!part);
  return parts.length ? parts.join(" · ") : "[email] · [phone]";
}

function factsLine(property: WorkspaceProperty | null): string {
  if (!property) return "[Beds] · [Baths] · [Square feet]";
  const parts: string[] = [];
  if (property.beds !== null && property.beds !== undefined) parts.push(`${property.beds} bd`);
  if (property.baths !== null && property.baths !== undefined) parts.push(`${property.baths} ba`);
  if (property.sqft !== null && property.sqft !== undefined) parts.push(`${Math.round(property.sqft).toLocaleString()} sq ft`);
  return parts.length ? parts.join(" · ") : "[Beds] · [Baths] · [Square feet]";
}

function bodyText(property: WorkspaceProperty | null): string {
  const description = property?.description?.trim();
  if (!description) return "[Add the listing description here]";
  if (description.length <= 220) return description;
  const clipped = description.slice(0, 220);
  const lastStop = Math.max(clipped.lastIndexOf(". "), clipped.lastIndexOf("; "));
  return lastStop > 80 ? clipped.slice(0, lastStop + 1) : `${clipped.trim()}…`;
}

/** Null is "not checked", never zero, so a missing price stays a placeholder. */
function roleText(role: TextRole, brand: BrandKit | null, property: WorkspaceProperty | null, isDemo: boolean): string {
  switch (role) {
    case "kicker":
      if (property?.status?.trim()) return property.status.trim().toUpperCase();
      return isDemo ? "DEMO LISTING" : "[Status]";
    case "headline":
      return property?.address?.split(",")[0]?.trim() || "[Street address]";
    case "price":
      return property?.price !== null && property?.price !== undefined ? money(property.price) : "[Price]";
    case "facts":
      return factsLine(property);
    case "body":
      return bodyText(property);
    case "cta":
      return "Schedule a private tour";
    case "agent":
      return brand?.agentName?.trim() || "[Your name]";
    case "brokerage":
      return brand?.brokerage?.trim() || "[Your brokerage]";
    case "contact":
      return contactLine(brand);
    case "tagline":
      return brand?.tagline?.trim() || "[Tagline]";
    case "footer":
      return isDemo ? "DEMO — fictional listing · sample design" : "Equal Housing Opportunity";
    case "note":
    default:
      return "";
  }
}

function brandStamp(brand: BrandKit | null): string | null {
  return brand ? `${brand.id}:${brand.updatedAt}` : null;
}

/* ----------------------------------------------------------------------- */
/* template layers                                                         */
/* ----------------------------------------------------------------------- */

type TemplatePhotos = { main: string | null; secondary: string | null; portrait: string | null; mainId: string | null; propertyId: string | null };
type TemplateColors = { ink: string; soft: string; accent: string };

function makeTextLayer(
  role: TextRole,
  text: string,
  geometry: { x: number; y: number; w: number; size: number },
  family: DesignFamily,
  colors: TemplateColors,
  overrides: Partial<Omit<TextLayer, "id" | "kind" | "role" | "text" | "name" | "x" | "y" | "w" | "size">> = {},
): TextLayer {
  const defaultFont: FontKey = family === "editorial" && HEADING_ROLES.includes(role) ? "serif" : "sans";
  const defaultWeight = role === "headline" ? (family === "geometric" ? 800 : family === "noir" ? 300 : 400) : 400;
  return {
    id: newId("layer"),
    kind: "text",
    role,
    name: ROLE_LABELS[role],
    text,
    x: geometry.x,
    y: geometry.y,
    w: geometry.w,
    size: geometry.size,
    font: defaultFont,
    weight: defaultWeight,
    color: colorForRole(role, colors),
    align: "left",
    lineHeight: 1.2,
    tracking: 0,
    italic: false,
    uppercase: false,
    opacity: 1,
    visible: true,
    boundTo: boundFor(role),
    ...overrides,
  };
}

/** A headshot if the brand has one, otherwise the listing's lead photo. */
function brandPortrait(photos: TemplatePhotos): string | null {
  return photos.portrait ?? photos.main;
}

function makePhotoLayer(
  url: string | null,
  geometry: { x: number; y: number; w: number; h: number },
  photos: TemplatePhotos,
  overrides: Partial<Pick<PhotoLayer, "name" | "radius" | "opacity">> = {},
): PhotoLayer {
  return {
    id: newId("layer"),
    kind: "photo",
    name: overrides.name ?? "Listing photo",
    x: geometry.x,
    y: geometry.y,
    w: geometry.w,
    h: geometry.h,
    radius: overrides.radius ?? 0,
    opacity: overrides.opacity ?? 1,
    visible: true,
    url,
    photoId: url && photos.main && url === photos.main ? photos.mainId : null,
    photoSourcePropertyId: photos.propertyId,
  };
}

/**
 * One deterministic composition per family × format. Text and photos are
 * separate layers so both can be moved and restyled in the editor.
 */
export function templateLayers(
  family: DesignFamily,
  format: DesignFormat,
  roleOf: (role: TextRole) => string,
  photos: TemplatePhotos,
  colors: TemplateColors,
): Layer[] {
  const layers: Layer[] = [];
  const t = (
    role: TextRole,
    x: number,
    y: number,
    w: number,
    size: number,
    overrides: Partial<Omit<TextLayer, "id" | "kind" | "role" | "text" | "name" | "x" | "y" | "w" | "size">> = {},
  ) => {
    layers.push(makeTextLayer(role, roleOf(role), { x, y, w, size }, family, colors, overrides));
  };
  // Photo boxes are sized 3:2 wherever the layout allows it, because that is
  // the shape of both MLS listing photos and the demo illustrations. A box
  // that matches the source needs no crop, so nothing in the file is clipped
  // and a demo illustration keeps its own "DEMO … illustrative" caption.
  const photo = (
    url: string | null,
    x: number,
    y: number,
    w: number,
    h: number,
    overrides: Partial<Pick<PhotoLayer, "name" | "radius" | "opacity">> = {},
  ) => {
    layers.push(makePhotoLayer(url, { x, y, w, h }, photos, overrides));
  };

  if (family === "editorial") {
    if (format === "square") {
      photo(photos.main, 0.53, 0.07, 0.42, 0.28);
      photo(photos.secondary, 0.53, 0.42, 0.42, 0.28, { name: "Second photo" });
      t("kicker", 0.06, 0.075, 0.42, 16, { tracking: 3.5, uppercase: true, weight: 600 });
      t("headline", 0.06, 0.105, 0.42, 50, { lineHeight: 1.04 });
      t("price", 0.06, 0.315, 0.42, 34);
      t("facts", 0.06, 0.385, 0.42, 16);
      t("body", 0.06, 0.435, 0.42, 15.5, { lineHeight: 1.5 });
      t("cta", 0.06, 0.6, 0.42, 14.5, { uppercase: true, tracking: 2, weight: 600 });
      t("agent", 0.06, 0.665, 0.42, 15, { weight: 600 });
      t("brokerage", 0.06, 0.7, 0.42, 13);
      t("contact", 0.06, 0.735, 0.42, 12.5);
      t("tagline", 0.06, 0.785, 0.42, 13, { italic: true });
      t("footer", 0.94, 0.95, 0.4, 10.5, { align: "right" });
    } else if (format === "story") {
      photo(photos.main, 0.07, 0.05, 0.86, 0.322);
      t("kicker", 0.07, 0.42, 0.6, 16, { tracking: 3.5, uppercase: true, weight: 600 });
      t("headline", 0.07, 0.455, 0.86, 60, { lineHeight: 1.04 });
      t("price", 0.07, 0.575, 0.6, 36);
      t("facts", 0.07, 0.645, 0.82, 17);
      t("body", 0.07, 0.7, 0.82, 15.5, { lineHeight: 1.5 });
      t("cta", 0.07, 0.815, 0.7, 14.5, { uppercase: true, tracking: 2, weight: 600 });
      t("agent", 0.07, 0.875, 0.5, 14, { weight: 600 });
      t("brokerage", 0.07, 0.905, 0.5, 12.5);
      t("contact", 0.07, 0.935, 0.6, 12);
      t("tagline", 0.07, 0.958, 0.6, 12, { italic: true });
      t("footer", 0.93, 0.977, 0.35, 10, { align: "right" });
    } else if (format === "flyer") {
      photo(photos.main, 0.08, 0.05, 0.84, 0.433);
      t("kicker", 0.08, 0.515, 0.4, 15, { tracking: 3.5, uppercase: true, weight: 600 });
      t("headline", 0.08, 0.545, 0.62, 54, { lineHeight: 1.04 });
      t("price", 0.7, 0.535, 0.22, 36, { align: "right" });
      t("facts", 0.08, 0.655, 0.6, 17);
      t("body", 0.08, 0.7, 0.84, 16, { lineHeight: 1.5 });
      t("cta", 0.08, 0.83, 0.6, 15, { uppercase: true, tracking: 2, weight: 600 });
      t("agent", 0.08, 0.895, 0.5, 14.5, { weight: 600 });
      t("brokerage", 0.08, 0.925, 0.5, 12.5);
      t("contact", 0.08, 0.955, 0.6, 12);
      t("footer", 0.93, 0.955, 0.32, 10, { align: "right" });
    } else if (format === "card") {
      photo(brandPortrait(photos), 0.72, 0.14, 0.2, 0.35, { name: "Portrait photo" });
      t("kicker", 0.07, 0.13, 0.55, 12.5, { uppercase: true, tracking: 3, weight: 700 });
      t("agent", 0.07, 0.185, 0.58, 32, { weight: 500 });
      t("tagline", 0.07, 0.32, 0.56, 14, { italic: true });
      t("contact", 0.07, 0.7, 0.55, 13);
      t("footer", 0.94, 0.92, 0.4, 10, { align: "right" });
    } else {
      photo(photos.main, 0.345, 0.05, 0.31, 0.267);
      photo(photos.secondary, 0.05, 0.45, 0.27, 0.233, { name: "Second photo" });
      t("kicker", 0.05, 0.075, 0.27, 15, { tracking: 3.5, uppercase: true, weight: 600 });
      t("headline", 0.05, 0.105, 0.27, 44, { lineHeight: 1.04 });
      t("price", 0.05, 0.34, 0.27, 30);
      t("facts", 0.05, 0.395, 0.27, 15);
      t("body", 0.685, 0.075, 0.27, 14.5, { lineHeight: 1.5 });
      t("tagline", 0.685, 0.4, 0.27, 13, { italic: true });
      t("agent", 0.685, 0.47, 0.27, 14.5, { weight: 600 });
      t("brokerage", 0.685, 0.5, 0.27, 12.5);
      t("contact", 0.685, 0.53, 0.27, 12);
      t("cta", 0.685, 0.575, 0.27, 13.5, { uppercase: true, tracking: 2, weight: 600 });
      t("footer", 0.685, 0.93, 0.27, 10);
    }
  }

  if (family === "geometric") {
    if (format === "square") {
      photo(photos.main, 0.52, 0.09, 0.42, 0.28);
      photo(photos.secondary, 0.52, 0.45, 0.42, 0.28, { name: "Second photo" });
      t("kicker", 0.06, 0.075, 0.4, 14, { tracking: 4, uppercase: true, weight: 700 });
      t("headline", 0.06, 0.11, 0.42, 52, { weight: 800, uppercase: true, lineHeight: 1 });
      t("price", 0.06, 0.335, 0.42, 40, { weight: 800 });
      t("facts", 0.06, 0.42, 0.42, 16, { weight: 600 });
      t("body", 0.06, 0.475, 0.42, 15, { lineHeight: 1.5 });
      t("cta", 0.06, 0.72, 0.42, 14.5, { uppercase: true, tracking: 2, weight: 700 });
      t("agent", 0.06, 0.785, 0.42, 14, { weight: 700 });
      t("brokerage", 0.06, 0.817, 0.42, 12);
      t("contact", 0.06, 0.85, 0.42, 12);
      t("footer", 0.94, 0.95, 0.4, 9.5, { align: "right" });
    } else if (format === "story") {
      photo(photos.main, 0, 0, 1, 0.375);
      t("kicker", 0.07, 0.42, 0.5, 14, { tracking: 4, uppercase: true, weight: 700 });
      t("headline", 0.07, 0.455, 0.86, 60, { weight: 800, uppercase: true, lineHeight: 1 });
      t("price", 0.07, 0.62, 0.6, 40, { weight: 800 });
      t("facts", 0.07, 0.7, 0.86, 16, { weight: 600 });
      t("body", 0.07, 0.755, 0.86, 15, { lineHeight: 1.5 });
      t("cta", 0.07, 0.875, 0.7, 14.5, { uppercase: true, tracking: 2, weight: 700 });
      t("agent", 0.07, 0.925, 0.5, 14, { weight: 700 });
      t("contact", 0.07, 0.955, 0.6, 12);
      t("footer", 0.93, 0.977, 0.3, 9.5, { align: "right" });
    } else if (format === "flyer") {
      photo(photos.main, 0.44, 0.05, 0.5, 0.257);
      photo(photos.secondary, 0.44, 0.36, 0.5, 0.257, { name: "Second photo" });
      t("kicker", 0.06, 0.07, 0.34, 14, { tracking: 4, uppercase: true, weight: 700 });
      t("headline", 0.06, 0.105, 0.35, 46, { weight: 800, uppercase: true, lineHeight: 1 });
      t("price", 0.06, 0.35, 0.34, 36, { weight: 800 });
      t("facts", 0.06, 0.42, 0.34, 16, { weight: 600 });
      t("body", 0.06, 0.5, 0.35, 15, { lineHeight: 1.5 });
      t("tagline", 0.06, 0.66, 0.34, 13, { uppercase: true, tracking: 2, weight: 600 });
      t("cta", 0.06, 0.73, 0.34, 14, { uppercase: true, tracking: 2, weight: 700 });
      t("agent", 0.06, 0.83, 0.5, 14, { weight: 700 });
      t("brokerage", 0.06, 0.862, 0.5, 12);
      t("contact", 0.06, 0.895, 0.6, 12.5);
      t("footer", 0.94, 0.93, 0.32, 9.5, { align: "right" });
    } else if (format === "card") {
      photo(brandPortrait(photos), 0.72, 0, 0.28, 1, { name: "Portrait photo" });
      t("kicker", 0.07, 0.15, 0.55, 12.5, { uppercase: true, tracking: 3, weight: 700 });
      t("agent", 0.07, 0.2, 0.58, 30, { weight: 800, uppercase: true, lineHeight: 1.05 });
      t("tagline", 0.07, 0.42, 0.55, 14);
      t("contact", 0.07, 0.66, 0.55, 13);
      t("footer", 0.07, 0.88, 0.5, 10);
    } else {
      photo(photos.main, 0, 0, 0.56, 1);
      t("kicker", 0.63, 0.075, 0.32, 14, { tracking: 4, uppercase: true, weight: 700 });
      t("headline", 0.63, 0.11, 0.32, 40, { weight: 800, uppercase: true, lineHeight: 1 });
      t("price", 0.63, 0.36, 0.32, 32, { weight: 800 });
      t("facts", 0.63, 0.43, 0.32, 15, { weight: 600 });
      t("body", 0.63, 0.485, 0.32, 14, { lineHeight: 1.5 });
      t("tagline", 0.63, 0.68, 0.32, 12, { uppercase: true, tracking: 2, weight: 600 });
      t("cta", 0.63, 0.74, 0.32, 13, { uppercase: true, tracking: 2, weight: 700 });
      t("agent", 0.63, 0.82, 0.32, 13, { weight: 700 });
      t("contact", 0.63, 0.855, 0.32, 12);
      t("footer", 0.63, 0.94, 0.32, 9.5);
    }
  }

  if (family === "noir") {
    if (format === "square") {
      photo(photos.main, 0.14, 0.06, 0.72, 0.48);
      t("kicker", 0.5, 0.6, 0.8, 14, { align: "center", uppercase: true, tracking: 5 });
      t("headline", 0.5, 0.635, 0.86, 36, { align: "center", weight: 300, lineHeight: 1.15 });
      t("price", 0.5, 0.745, 0.8, 28, { align: "center", weight: 300 });
      t("facts", 0.5, 0.8, 0.8, 14, { align: "center" });
      t("cta", 0.5, 0.85, 0.8, 13.5, { align: "center", uppercase: true, tracking: 2 });
      t("agent", 0.5, 0.9, 0.8, 13, { align: "center" });
      t("contact", 0.5, 0.925, 0.8, 12, { align: "center" });
      t("footer", 0.5, 0.958, 0.8, 9.5, { align: "center" });
    } else if (format === "story") {
      photo(photos.main, 0, 0, 1, 0.45);
      t("kicker", 0.5, 0.5, 0.8, 14, { align: "center", uppercase: true, tracking: 5 });
      t("headline", 0.5, 0.535, 0.86, 40, { align: "center", weight: 300, lineHeight: 1.15 });
      t("price", 0.5, 0.7, 0.8, 28, { align: "center", weight: 300 });
      t("facts", 0.5, 0.755, 0.8, 14, { align: "center" });
      t("body", 0.5, 0.795, 0.82, 13.5, { align: "center", lineHeight: 1.5 });
      t("cta", 0.5, 0.875, 0.8, 13.5, { align: "center", uppercase: true, tracking: 2 });
      t("agent", 0.5, 0.925, 0.8, 12.5, { align: "center" });
      t("footer", 0.5, 0.965, 0.8, 9.5, { align: "center" });
    } else if (format === "flyer") {
      photo(photos.main, 0, 0, 1, 0.45);
      t("kicker", 0.5, 0.48, 0.8, 14, { align: "center", uppercase: true, tracking: 5 });
      t("headline", 0.5, 0.515, 0.82, 42, { align: "center", weight: 300, lineHeight: 1.15 });
      t("price", 0.5, 0.64, 0.8, 30, { align: "center", weight: 300 });
      t("facts", 0.5, 0.7, 0.8, 15, { align: "center" });
      t("body", 0.5, 0.745, 0.82, 14, { align: "center", lineHeight: 1.5 });
      t("cta", 0.5, 0.82, 0.8, 14, { align: "center", uppercase: true, tracking: 2 });
      t("agent", 0.5, 0.88, 0.8, 12.5, { align: "center" });
      t("contact", 0.5, 0.915, 0.8, 12, { align: "center" });
      t("footer", 0.5, 0.955, 0.8, 9.5, { align: "center" });
    } else if (format === "card") {
      photo(brandPortrait(photos), 0.06, 0.19, 0.18, 0.315, { radius: 400, name: "Portrait photo" });
      t("agent", 0.28, 0.24, 0.66, 28, { weight: 300 });
      t("brokerage", 0.28, 0.38, 0.62, 12, { uppercase: true, tracking: 4 });
      t("tagline", 0.28, 0.435, 0.62, 13, { italic: true });
      t("contact", 0.28, 0.6, 0.62, 12.5);
      t("footer", 0.28, 0.84, 0.6, 9.5);
    } else {
      photo(photos.main, 0, 0, 0.56, 1);
      t("kicker", 0.63, 0.095, 0.31, 13, { uppercase: true, tracking: 4 });
      t("headline", 0.63, 0.13, 0.32, 34, { weight: 300, lineHeight: 1.12 });
      t("price", 0.63, 0.35, 0.31, 28, { weight: 300 });
      t("facts", 0.63, 0.405, 0.31, 14);
      t("body", 0.63, 0.46, 0.32, 13.5, { lineHeight: 1.5 });
      t("tagline", 0.63, 0.66, 0.31, 12, { italic: true });
      t("cta", 0.63, 0.72, 0.31, 13, { uppercase: true, tracking: 2 });
      t("agent", 0.63, 0.81, 0.31, 13);
      t("contact", 0.63, 0.845, 0.31, 11.5);
      t("footer", 0.63, 0.94, 0.31, 9.5);
    }
  }

  return layers;
}

export function createDesignDocument(
  brand: BrandKit | null,
  property: WorkspaceProperty | null,
  family: DesignFamily,
  format: DesignFormat,
  isDemo: boolean,
): DesignDoc {
  const palette = DESIGN_FAMILIES[family];
  const accent = validHex(brand?.accent) ?? validHex(brand?.primary) ?? "#316650";
  const secondary = validHex(brand?.secondary) ?? palette.surface;
  const accentInk = contrast(accent, palette.background) >= 3 ? accent : palette.ink;
  const colors: TemplateColors = { ink: palette.ink, soft: palette.soft, accent: accentInk };
  const mainPhoto = property?.photos?.[0];
  const secondPhoto = property?.photos?.[1];
  const main = mainPhoto ? mainPhoto.editedUrl ?? mainPhoto.url : null;
  const portrait = brand?.headshotUrl?.trim() || main;
  const layers = templateLayers(
    family,
    format,
    (role) => roleText(role, brand, property, isDemo),
    {
      main,
      secondary: secondPhoto ? secondPhoto.editedUrl ?? secondPhoto.url : null,
      portrait,
      mainId: mainPhoto?.id ?? null,
      propertyId: property?.id ?? null,
    },
    colors,
  );
  return {
    id: newId("design"),
    name: `${property?.address?.split(",")[0]?.trim() || "Untitled design"} — ${DESIGN_FORMATS[format].label}`,
    family,
    format,
    brandKitId: brand?.id ?? null,
    propertyId: property?.id ?? null,
    background: palette.background,
    accent,
    secondary,
    brandStamp: brandStamp(brand),
    layers,
  };
}

/* ----------------------------------------------------------------------- */
/* canvas renderer                                                         */
/* ----------------------------------------------------------------------- */

function pathRoundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  const radius = Math.max(0, Math.min(r, Math.min(w, h) / 2));
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.arcTo(x + w, y, x + w, y + radius, radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.arcTo(x + w, y + h, x + w - radius, y + h, radius);
  ctx.lineTo(x + radius, y + h);
  ctx.arcTo(x, y + h, x, y + h - radius, radius);
  ctx.lineTo(x, y + radius);
  ctx.arcTo(x, y, x + radius, y, radius);
  ctx.closePath();
}

function wrapLines(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string[] {
  const paragraphs = text.split(/\n/);
  const lines: string[] = [];
  for (const paragraph of paragraphs) {
    const words = paragraph.split(/\s+/).filter(Boolean);
    if (words.length === 0) {
      lines.push("");
      continue;
    }
    let current = words[0];
    for (let i = 1; i < words.length; i += 1) {
      const candidate = `${current} ${words[i]}`;
      if (ctx.measureText(candidate).width <= maxWidth) current = candidate;
      else {
        lines.push(current);
        current = words[i];
      }
    }
    lines.push(current);
  }
  return lines;
}

function drawDecor(ctx: CanvasRenderingContext2D, doc: DesignDoc, W: number, H: number): void {
  const unit = W / 1080;
  if (doc.family === "editorial") {
    ctx.save();
    ctx.strokeStyle = "rgba(36,38,31,0.16)";
    ctx.lineWidth = Math.max(1, unit);
    const inset = 0.035 * W;
    ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
    ctx.fillStyle = doc.accent;
    ctx.fillRect(0.075 * W, 0.048 * H, 0.09 * W, Math.max(2, 3 * unit));
    ctx.restore();
  } else if (doc.family === "geometric") {
    ctx.save();
    // Solid blocks are this family's whole idea: one tinted panel behind the
    // type column, an accent bar on its edge, hard-corner accents elsewhere.
    // Each panel is placed against the template's own text column, which is
    // fixed per format, so it never depends on where a layer has been dragged.
    ctx.fillStyle = doc.secondary;
    const panel = (x: number, y: number, w: number, h: number) => {
      ctx.fillRect(W * x, H * y, W * w, H * h);
    };
    ctx.fillStyle = doc.secondary;
    if (doc.format === "square") panel(0, 0, 0.5, 1);
    else if (doc.format === "flyer") panel(0, 0, 0.43, 1);
    else if (doc.format === "card") panel(0, 0, 0.7, 1);
    else if (doc.format === "brochure") panel(0.56, 0, 0.44, 1);
    else panel(0, 0.4, 1, 0.6);

    ctx.fillStyle = doc.accent;
    const barW = Math.max(6, W * 0.011);
    if (doc.format === "square" || doc.format === "flyer" || doc.format === "card") {
      ctx.fillRect(0, 0, barW, H); // left edge rule
      ctx.fillRect(W * (doc.format === "card" ? 0.7 : doc.format === "square" ? 0.5 : 0.43), 0, barW * 0.6, H);
    } else if (doc.format === "brochure") {
      ctx.fillRect(W * 0.56, 0, barW, H);
    } else {
      ctx.fillRect(0, H * 0.4, W, barW * 0.8); // rule under the full-bleed photo
    }
    ctx.fillRect(W * 0.845, 0, W * 0.155, H * 0.04);
    ctx.fillRect(0, H * 0.9, Math.max(4, W * 0.02), H * 0.1);
    ctx.restore();
  } else {
    const gradient = ctx.createLinearGradient(0, 0, 0, H);
    gradient.addColorStop(0, "#1c1d23");
    gradient.addColorStop(0.55, doc.background);
    gradient.addColorStop(1, "#0e0f13");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = doc.accent;
    ctx.fillRect(0.045 * W, 0.055 * H, Math.max(2, 2.5 * unit), 0.16 * H);
    ctx.strokeStyle = "rgba(243,239,230,0.12)";
    ctx.lineWidth = Math.max(1, unit);
    ctx.strokeRect(0.03 * W, 0.03 * H, W * 0.94, H * 0.94);
  }
}

function drawPhotoLayer(
  ctx: CanvasRenderingContext2D,
  layer: PhotoLayer,
  doc: DesignDoc,
  W: number,
  H: number,
  images: Map<string, HTMLImageElement | null>,
): { x: number; y: number; w: number; h: number } {
  const palette = DESIGN_FAMILIES[doc.family];
  const unit = W / 1080;
  const rect = { x: layer.x * W, y: layer.y * H, w: layer.w * W, h: layer.h * H };
  ctx.save();
  ctx.globalAlpha = layer.opacity;
  pathRoundRect(ctx, rect.x, rect.y, rect.w, rect.h, layer.radius * unit);
  ctx.clip();
  const image = layer.url ? images.get(layer.url) ?? null : null;
  if (image && image.naturalWidth > 0) {
    const ratio = image.naturalWidth / image.naturalHeight;
    const boxRatio = rect.w / rect.h;
    let drawW: number;
    let drawH: number;
    if (ratio > boxRatio) {
      drawH = rect.h;
      drawW = drawH * ratio;
    } else {
      drawW = rect.w;
      drawH = drawW / ratio;
    }
    ctx.drawImage(image, rect.x + (rect.w - drawW) / 2, rect.y + (rect.h - drawH) / 2, drawW, drawH);
    // The fade only belongs on a full-bleed photo; a framed photo would just
    // be dimmed for no compositional reason.
    if (doc.family === "noir" && (layer.w >= 0.9 || layer.h >= 0.9)) {
      const shade = ctx.createLinearGradient(0, rect.y + rect.h * 0.5, 0, rect.y + rect.h);
      shade.addColorStop(0, "rgba(15,16,20,0)");
      shade.addColorStop(1, doc.background);
      ctx.fillStyle = shade;
      ctx.fillRect(rect.x, rect.y + rect.h * 0.5, rect.w, rect.h * 0.5);
    }
  } else {
    ctx.fillStyle = palette.surface;
    ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
    ctx.strokeStyle = "rgba(120,120,110,0.35)";
    ctx.lineWidth = Math.max(1, unit);
    const step = Math.max(12, rect.w / 12);
    for (let offset = -rect.h; offset < rect.w; offset += step) {
      ctx.beginPath();
      ctx.moveTo(rect.x + offset, rect.y + rect.h);
      ctx.lineTo(rect.x + offset + rect.h, rect.y);
      ctx.stroke();
    }
    ctx.fillStyle = palette.soft;
    ctx.font = `${Math.max(9, 16 * unit)}px ${FONT_STACKS.sans}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(layer.url ? "Photo unavailable" : "Add a photo", rect.x + rect.w / 2, rect.y + rect.h / 2);
  }
  ctx.restore();
  if (doc.family === "editorial") {
    ctx.save();
    ctx.strokeStyle = "rgba(36,38,31,0.32)";
    ctx.lineWidth = Math.max(1, unit);
    ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
    ctx.restore();
  }
  return { x: layer.x, y: layer.y, w: layer.w, h: layer.h };
}

function drawTextLayer(
  ctx: CanvasRenderingContext2D,
  layer: TextLayer,
  W: number,
  H: number,
): { x: number; y: number; w: number; h: number } {
  const unit = W / 1080;
  const size = Math.max(7, layer.size * unit);
  const text = layer.uppercase ? layer.text.toUpperCase() : layer.text;
  ctx.save();
  ctx.globalAlpha = layer.opacity;
  ctx.fillStyle = layer.color;
  ctx.font = `${layer.italic ? "italic " : ""}${layer.weight} ${size}px ${FONT_STACKS[layer.font]}`;
  ctx.textBaseline = "top";
  ctx.textAlign = layer.align === "center" ? "center" : layer.align === "right" ? "right" : "left";
  (ctx as CanvasRenderingContext2D & { letterSpacing?: string }).letterSpacing = `${layer.tracking * unit}px`;
  const maxWidth = Math.max(12, layer.w * W);
  const lines = text.trim().length ? wrapLines(ctx, text, maxWidth) : [""];
  const lineHeight = size * layer.lineHeight;
  let measured = 0;
  for (const line of lines) measured = Math.max(measured, ctx.measureText(line).width);
  const anchorX = layer.x * W;
  const anchorY = layer.y * H;
  lines.forEach((line, index) => {
    if (line) ctx.fillText(line, anchorX, anchorY + index * lineHeight);
  });
  (ctx as CanvasRenderingContext2D & { letterSpacing?: string }).letterSpacing = "0px";
  ctx.restore();
  const boxWidth = Math.max(measured, 18 * unit);
  const top = anchorY;
  const left = layer.align === "center" ? anchorX - boxWidth / 2 : layer.align === "right" ? anchorX - boxWidth : anchorX;
  return { x: left / W, y: top / H, w: boxWidth / W, h: Math.max(lineHeight, lines.length * lineHeight) / H };
}

/** Draws one design into a 2D context and returns normalised layer bounds. */
export function drawDesign(
  ctx: CanvasRenderingContext2D,
  doc: DesignDoc,
  images: Map<string, HTMLImageElement | null>,
): Bounds {
  const dims = DESIGN_FORMATS[doc.format];
  const W = dims.width;
  const H = dims.height;
  ctx.save();
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = doc.background;
  ctx.fillRect(0, 0, W, H);
  drawDecor(ctx, doc, W, H);
  const bounds: Bounds = {};
  for (const layer of doc.layers) {
    if (!layer.visible) continue;
    if (layer.kind === "photo") bounds[layer.id] = drawPhotoLayer(ctx, layer, doc, W, H, images);
    else if (layer.text.trim().length || layer.role !== "footer") bounds[layer.id] = drawTextLayer(ctx, layer, W, H);
  }
  ctx.restore();
  return bounds;
}

/* ----------------------------------------------------------------------- */
/* saved-design helpers                                                    */
/* ----------------------------------------------------------------------- */

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function isLayer(value: unknown): value is Layer {
  if (!isRecord(value)) return false;
  if (value.kind === "text") {
    return (
      typeof value.id === "string" &&
      typeof value.text === "string" &&
      typeof value.x === "number" &&
      typeof value.y === "number" &&
      typeof value.w === "number" &&
      typeof value.size === "number" &&
      typeof value.color === "string"
    );
  }
  if (value.kind === "photo") {
    return (
      typeof value.id === "string" &&
      typeof value.x === "number" &&
      typeof value.y === "number" &&
      typeof value.w === "number" &&
      typeof value.h === "number"
    );
  }
  return false;
}

function isDesignDoc(value: unknown): value is DesignDoc {
  if (!isRecord(value)) return false;
  if (typeof value.id !== "string" || typeof value.name !== "string") return false;
  if (typeof value.family !== "string" || !(value.family in DESIGN_FAMILIES)) return false;
  if (typeof value.format !== "string" || !(value.format in DESIGN_FORMATS)) return false;
  if (!Array.isArray(value.layers) || !value.layers.every(isLayer)) return false;
  return true;
}

export function readDesignAsset(asset: CreativeAsset): DesignDoc | null {
  const design = asset.metadata?.design;
  return isDesignDoc(design) ? design : null;
}

export function isDesignAsset(asset: CreativeAsset): boolean {
  return (asset.kind === "design" || asset.kind === "print") && !!readDesignAsset(asset);
}

function slug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60) || "design";
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] as string));
}

function describeError(err: unknown): string {
  const message = err instanceof Error ? err.message : String(err);
  if (/taint|SecurityError/i.test(message)) {
    return "This export was blocked because a photo is hosted on another origin. Use photos from the listing library (served from this site) and try again.";
  }
  return message || "Something went wrong.";
}

/* ----------------------------------------------------------------------- */
/* component                                                               */
/* ----------------------------------------------------------------------- */

type DesignStudioProps = { initialPropertyId?: string; initialAssetId?: string };
type SideTab = "design" | "layers" | "library";
type PhotoOption = { key: string; url: string; label: string; propertyId: string | null };

const PHOTO_BRIDGE_KEY = "ams:workspace:photo";

type BridgePhoto = { url: string; originalUrl: string; propertyId: string | null; photoId: string | null; label: string; disclosure: string | null };

function readBridgePhoto(): BridgePhoto | null {
  try {
    const raw = window.localStorage.getItem(PHOTO_BRIDGE_KEY);
    if (!raw) return null;
    const value: unknown = JSON.parse(raw);
    if (!isRecord(value) || typeof value.url !== "string" || !value.url) return null;
    return {
      url: value.url,
      originalUrl: typeof value.originalUrl === "string" ? value.originalUrl : value.url,
      propertyId: typeof value.propertyId === "string" ? value.propertyId : null,
      photoId: typeof value.photoId === "string" ? value.photoId : null,
      label: typeof value.label === "string" ? value.label : "Selected photo",
      disclosure: typeof value.disclosure === "string" ? value.disclosure : null,
    };
  } catch {
    return null;
  }
}

export function DesignStudio(props: DesignStudioProps = {}) {
  const { state, loading, error: providerError, mode, save, remove, activePropertyId, setActivePropertyId } = useWorkspace();

  const [doc, setDocState] = useState<DesignDoc | null>(null);
  const docRef = useRef<DesignDoc | null>(null);
  const initialized = useRef(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [sideTab, setSideTab] = useState<SideTab>("design");
  const [bounds, setBounds] = useState<Bounds>({});
  const [historyDepth, setHistoryDepth] = useState({ undo: 0, redo: 0 });
  const undoRef = useRef<DesignDoc[]>([]);
  const redoRef = useRef<DesignDoc[]>([]);
  const [savedAssetId, setSavedAssetId] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [baseline, setBaseline] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<"png" | "jpeg" | "print" | "thumb" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [bridgePhoto, setBridgePhoto] = useState<BridgePhoto | null>(null);
  const [imageTick, setImageTick] = useState(0);
  const imagesRef = useRef<Map<string, HTMLImageElement | null>>(new Map());
  const pendingRef = useRef<Map<string, boolean>>(new Map());
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const dragRef = useRef<{ id: string; startX: number; startY: number; origX: number; origY: number; moved: boolean } | null>(null);

  const applyDoc = useCallback((next: DesignDoc) => {
    docRef.current = next;
    setDocState(next);
  }, []);

  const property = useMemo(() => {
    if (!doc?.propertyId) return state.properties.find((p) => p.id === activePropertyId) ?? null;
    return state.properties.find((p) => p.id === doc.propertyId) ?? null;
  }, [doc, state.properties, activePropertyId]);

  const isDemo = mode === "demo" || Boolean(property?.isDemo);

  const brand = useMemo(() => {
    const byDoc = doc?.brandKitId ? state.brandKits.find((kit) => kit.id === doc.brandKitId) : undefined;
    return byDoc ?? state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0] ?? FALLBACK_BRAND;
  }, [doc, state.brandKits, state.activeBrandKitId]);

  const brandChanged = Boolean(doc && doc.brandStamp !== brandStamp(brand));
  const palette = doc ? DESIGN_FAMILIES[doc.family] : DESIGN_FAMILIES.editorial;
  const dims = doc ? DESIGN_FORMATS[doc.format] : DESIGN_FORMATS.square;
  const selectedLayer = doc?.layers.find((layer) => layer.id === selectedId) ?? null;
  const dirty = Boolean(doc && JSON.stringify(doc) !== baseline);

  /* ----- initial document ----- */
  useEffect(() => {
    if (initialized.current || loading) return;
    initialized.current = true;
    // Off the synchronous effect body: the React compiler rules want updates
    // driven by a callback rather than written by the effect itself.
    void (async () => {
      const seededAsset = props.initialAssetId ? state.assets.find((asset) => asset.id === props.initialAssetId) : undefined;
      const restored = seededAsset ? readDesignAsset(seededAsset) : null;
      if (restored) {
        applyDoc(restored);
        setSavedAssetId(seededAsset?.id ?? restored.id);
        setSavedAt(seededAsset?.updatedAt ?? null);
        setBaseline(JSON.stringify(restored));
        setSelectedId(restored.layers[0]?.id ?? null);
        return;
      }
      const initialProperty =
        state.properties.find((item) => item.id === (props.initialPropertyId ?? activePropertyId)) ?? state.properties[0] ?? null;
      const initialBrand = state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ?? state.brandKits[0] ?? null;
      const fresh = createDesignDocument(initialBrand, initialProperty, "editorial", "square", state.mode === "demo" || Boolean(initialProperty?.isDemo));
      applyDoc(fresh);
      setBaseline(null);
      setSavedAssetId(null);
      setSelectedId(fresh.layers[0]?.id ?? null);
    })();
  }, [loading, state, activePropertyId, props.initialAssetId, props.initialPropertyId, applyDoc]);

  /* ----- selected photo shared from the photo room ----- */
  useEffect(() => {
    queueMicrotask(() => setBridgePhoto(readBridgePhoto()));
  }, []);

  /* ----- image loading for preview ----- */
  const ensureImage = useCallback((url: string) => {
    if (imagesRef.current.has(url) || pendingRef.current.get(url)) return;
    pendingRef.current.set(url, true);
    const image = new Image();
    image.decoding = "async";
    image.onload = () => {
      imagesRef.current.set(url, image);
      setImageTick((tick) => tick + 1);
    };
    image.onerror = () => {
      imagesRef.current.set(url, null);
      setImageTick((tick) => tick + 1);
    };
    image.src = url;
  }, []);

  const photoUrls = useMemo(() => {
    if (!doc) return [] as string[];
    return Array.from(
      new Set(
        doc.layers
          .filter((layer): layer is PhotoLayer => layer.kind === "photo")
          .map((layer) => layer.url)
          .filter((url): url is string => typeof url === "string" && url.length > 0),
      ),
    );
  }, [doc]);

  useEffect(() => {
    photoUrls.forEach(ensureImage);
  }, [photoUrls, ensureImage]);

  /* ----- preview draw ----- */
  useEffect(() => {
    if (!doc) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const info = DESIGN_FORMATS[doc.format];
    if (canvas.width !== info.width) canvas.width = info.width;
    if (canvas.height !== info.height) canvas.height = info.height;
    const context = canvas.getContext("2d");
    if (!context) return;
    const next = drawDesign(context, doc, imagesRef.current);
    setBounds(next);
  }, [doc, imageTick]);

  /* ----- history helpers ----- */
  const syncHistoryDepth = useCallback(() => {
    setHistoryDepth({ undo: undoRef.current.length, redo: redoRef.current.length });
  }, []);

  const pushHistory = useCallback(() => {
    const current = docRef.current;
    if (!current) return;
    undoRef.current.push(current);
    if (undoRef.current.length > 80) undoRef.current.shift();
    redoRef.current = [];
    syncHistoryDepth();
  }, [syncHistoryDepth]);

  const commit = useCallback(
    (mutate: (current: DesignDoc) => DesignDoc) => {
      const current = docRef.current;
      if (!current) return;
      pushHistory();
      applyDoc(mutate(current));
    },
    [applyDoc, pushHistory],
  );

  const undo = useCallback(() => {
    const previous = undoRef.current.pop();
    const current = docRef.current;
    if (!previous || !current) return;
    redoRef.current.push(current);
    applyDoc(previous);
    syncHistoryDepth();
  }, [applyDoc, syncHistoryDepth]);

  const redo = useCallback(() => {
    const next = redoRef.current.pop();
    const current = docRef.current;
    if (!next || !current) return;
    undoRef.current.push(current);
    applyDoc(next);
    syncHistoryDepth();
  }, [applyDoc, syncHistoryDepth]);

  const updateLayer = useCallback(
    (id: string, patch: Partial<Layer>) => {
      applyDoc({
        ...(docRef.current as DesignDoc),
        layers: (docRef.current as DesignDoc).layers.map((layer) =>
          layer.id === id ? ({ ...layer, ...patch } as Layer) : layer,
        ),
      });
    },
    [applyDoc],
  );

  const commitLayer = useCallback(
    (id: string, patch: Partial<Layer>) => {
      commit((current) => ({
        ...current,
        layers: current.layers.map((layer) => (layer.id === id ? ({ ...layer, ...patch } as Layer) : layer)),
      }));
    },
    [commit],
  );

  /* ----- layer operations ----- */
  const deleteSelected = useCallback(() => {
    const current = docRef.current;
    if (!current || !selectedId) return;
    commit((documentState) => ({
      ...documentState,
      layers: documentState.layers.filter((layer) => layer.id !== selectedId),
    }));
    setSelectedId(null);
  }, [commit, selectedId]);

  const duplicateSelected = useCallback(() => {
    const current = docRef.current;
    if (!current || !selectedId) return;
    const layer = current.layers.find((item) => item.id === selectedId);
    if (!layer) return;
    const clone: Layer = {
      ...layer,
      id: newId("layer"),
      name: `${layer.name} copy`,
      x: Math.min(0.95, layer.x + 0.02),
      y: Math.min(0.95, layer.y + 0.02),
    };
    commit((documentState) => ({ ...documentState, layers: [...documentState.layers, clone] }));
    setSelectedId(clone.id);
  }, [commit, selectedId]);

  const moveLayer = useCallback(
    (id: string, direction: 1 | -1) => {
      commit((current) => {
        const index = current.layers.findIndex((layer) => layer.id === id);
        const target = index + direction;
        if (index < 0 || target < 0 || target >= current.layers.length) return current;
        const layers = [...current.layers];
        const [moved] = layers.splice(index, 1);
        layers.splice(target, 0, moved);
        return { ...current, layers };
      });
    },
    [commit],
  );

  const addText = useCallback(() => {
    const layer = makeTextLayer(
      "note",
      "New text",
      { x: 0.16, y: 0.2, w: 0.6, size: 30 },
      docRef.current?.family ?? "editorial",
      { ink: palette.ink, soft: palette.soft, accent: docRef.current?.accent ?? "#316650" },
      { boundTo: undefined, font: fontKeyFromName(brand.headingFont) },
    );
    commit((current) => ({ ...current, layers: [...current.layers, layer] }));
    setSelectedId(layer.id);
  }, [brand.headingFont, commit, palette]);

  const addPhotoLayer = useCallback(
    (url: string, propertyId: string | null, photoId: string | null) => {
      const layer: PhotoLayer = {
        id: newId("layer"),
        kind: "photo",
        name: "Photo",
        x: 0.28,
        y: 0.28,
        w: 0.44,
        h: 0.34,
        radius: 0,
        opacity: 1,
        visible: true,
        url,
        photoId,
        photoSourcePropertyId: propertyId,
      };
      commit((current) => ({ ...current, layers: [...current.layers, layer] }));
      setSelectedId(layer.id);
    },
    [commit],
  );

  /* ----- reflow on family / format ----- */
  const reflow = useCallback(
    (nextFamily: DesignFamily, nextFormat: DesignFormat) => {
      const current = docRef.current;
      if (!current) return;
      const nextProperty = state.properties.find((item) => item.id === current.propertyId) ?? property;
      const nextBrand = state.brandKits.find((kit) => kit.id === current.brandKitId) ?? brand;
      const demo = mode === "demo" || Boolean(nextProperty?.isDemo);
      const fresh = createDesignDocument(nextBrand, nextProperty, nextFamily, nextFormat, demo);
      fresh.id = current.id;
      fresh.name = current.name;
      fresh.brandKitId = current.brandKitId;
      fresh.propertyId = current.propertyId;
      fresh.brandStamp = current.brandStamp;
      const edits = new Map<TextRole, string>();
      current.layers.forEach((layer) => {
        if (layer.kind === "text" && !layer.boundTo) edits.set(layer.role, layer.text);
      });
      const oldPhotos = current.layers.filter((layer): layer is PhotoLayer => layer.kind === "photo");
      let photoIndex = 0;
      fresh.layers = fresh.layers.map((layer) => {
        if (layer.kind === "text" && edits.has(layer.role)) {
          return { ...layer, text: edits.get(layer.role) as string, boundTo: undefined };
        }
        if (layer.kind === "photo") {
          const previous = oldPhotos[photoIndex];
          photoIndex += 1;
          if (previous) {
            return {
              ...layer,
              url: previous.url,
              photoId: previous.photoId,
              photoSourcePropertyId: previous.photoSourcePropertyId,
            };
          }
        }
        return layer;
      });
      // Photos beyond the new template's slots are dropped rather than
      // appended: an unmapped photo lands wherever its old coordinates were,
      // which overlaps the new text. The note says so instead of hiding it.
      const dropped = Math.max(0, oldPhotos.length - photoIndex);
      commit(() => fresh);
      setSelectedId(null);
      setNote(
        dropped > 0
          ? `Template re-laid out. Text you edited by hand carried over. ${dropped} extra photo${dropped === 1 ? "" : "s"} did not fit this layout and ${dropped === 1 ? "was" : "were"} dropped — add ${dropped === 1 ? "it" : "them"} again from the Layers tab.`
          : "Template re-laid out. Text you edited by hand and your photos carried over.",
      );
    },
    [brand, commit, mode, property, state.brandKits, state.properties],
  );

  /* ----- brand & listing propagation ----- */
  const syncBrand = useCallback(
    (nextBrand: BrandKit | null = brand, nextProperty: WorkspaceProperty | null = property, stamp: string | null = brandStamp(nextBrand)) => {
      commit((current) => {
        const familyPalette = DESIGN_FAMILIES[current.family];
        const accent = validHex(nextBrand?.accent) ?? validHex(nextBrand?.primary) ?? current.accent;
        const secondary = validHex(nextBrand?.secondary) ?? current.secondary;
        const accentInk = contrast(accent, familyPalette.background) >= 3 ? accent : familyPalette.ink;
        const colors: TemplateColors = { ink: familyPalette.ink, soft: familyPalette.soft, accent: accentInk };
        const demo = mode === "demo" || Boolean(nextProperty?.isDemo);
        const headingFont = fontKeyFromName(nextBrand?.headingFont);
        const bodyFont = fontKeyFromName(nextBrand?.bodyFont);
        const layers = current.layers.map((layer) => {
          if (layer.kind !== "text") return layer;
          const next = { ...layer } as TextLayer;
          next.font = HEADING_ROLES.includes(layer.role) ? headingFont : bodyFont;
          next.color = colorForRole(layer.role, colors);
          if (layer.boundTo === "brand") next.text = roleText(layer.role, nextBrand, nextProperty, demo);
          if (layer.boundTo === "property") next.text = roleText(layer.role, nextBrand, nextProperty, demo);
          return next;
        });
        return {
          ...current,
          layers,
          accent,
          secondary,
          // The fallback brand is a placeholder with no stored record, so it
          // must never become a real brandKitId reference.
          brandKitId: nextBrand && nextBrand.id !== FALLBACK_BRAND.id ? nextBrand.id : null,
          brandStamp: stamp,
        };
      });
      setNote("Brand kit applied to fonts, colours and every layer still linked to the brand or listing.");
    },
    [brand, commit, mode, property],
  );

  const updateListingText = useCallback(() => {
    commit((current) => {
      const demo = mode === "demo" || Boolean(property?.isDemo);
      return {
        ...current,
        propertyId: property?.id ?? current.propertyId,
        layers: current.layers.map((layer) => {
          if (layer.kind !== "text") return layer;
          if (layer.boundTo === "property" || layer.boundTo === "brand") {
            return { ...layer, text: roleText(layer.role, brand, property, demo) };
          }
          return layer;
        }),
      };
    });
    setNote("Linked text refreshed from the listing and brand kit.");
  }, [brand, commit, mode, property]);

  const changeProperty = useCallback(
    (id: string) => {
      const nextProperty = state.properties.find((item) => item.id === id) ?? null;
      setActivePropertyId(id);
      if (!nextProperty) return;
      commit((current) => {
        const demo = mode === "demo" || Boolean(nextProperty.isDemo);
        const nextPhoto = nextProperty.photos?.[0];
        return {
          ...current,
          propertyId: nextProperty.id,
          layers: current.layers.map((layer) => {
            if (layer.kind === "text" && layer.boundTo === "property") {
              return { ...layer, text: roleText(layer.role, brand, nextProperty, demo) };
            }
            if (layer.kind === "photo" && layer.photoSourcePropertyId && layer.photoSourcePropertyId !== nextProperty.id) {
              return {
                ...layer,
                url: nextPhoto ? nextPhoto.editedUrl ?? nextPhoto.url : layer.url,
                photoId: nextPhoto?.id ?? null,
                photoSourcePropertyId: nextProperty.id,
              };
            }
            return layer;
          }),
        };
      });
    },
    [brand, commit, mode, setActivePropertyId, state.properties],
  );

  /* ----- photo options ----- */
  const photoOptions = useMemo<PhotoOption[]>(() => {
    const options: PhotoOption[] = [];
    const seen = new Set<string>();
    const push = (option: PhotoOption) => {
      if (!option.url || seen.has(option.url)) return;
      seen.add(option.url);
      options.push(option);
    };
    if (bridgePhoto) {
      push({ key: "bridge", url: bridgePhoto.url, label: `Selected photo · ${bridgePhoto.label}`, propertyId: bridgePhoto.propertyId });
    }
    state.properties.forEach((item) => {
      (item.photos ?? []).forEach((photo, index) => {
        const edited = Boolean(photo.editedUrl);
        push({
          key: `${item.id}:${photo.id}`,
          url: photo.editedUrl ?? photo.url,
          label: `${item.address?.split(",")[0] ?? item.id} · photo ${index + 1}${edited ? " (AI edit)" : ""}`,
          propertyId: item.id,
        });
      });
    });
    return options;
  }, [bridgePhoto, state.properties]);

  /* ----- canvas interactions ----- */
  const normPoint = (event: React.PointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    return {
      x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
      y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)),
    };
  };

  const hitTest = useCallback(
    (x: number, y: number): Layer | null => {
      const current = docRef.current;
      if (!current) return null;
      for (let index = current.layers.length - 1; index >= 0; index -= 1) {
        const layer = current.layers[index];
        if (!layer.visible) continue;
        const box = bounds[layer.id];
        if (!box) continue;
        if (x >= box.x && x <= box.x + box.w && y >= box.y && y <= box.y + box.h) return layer;
      }
      return null;
    },
    [bounds],
  );

  const onPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    const point = normPoint(event);
    const hit = hitTest(point.x, point.y);
    setSelectedId(hit?.id ?? null);
    if (!hit) return;
    dragRef.current = {
      id: hit.id,
      startX: point.x,
      startY: point.y,
      origX: hit.x,
      origY: hit.y,
      moved: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const onPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const point = normPoint(event);
    const dx = point.x - drag.startX;
    const dy = point.y - drag.startY;
    if (!drag.moved) {
      if (Math.abs(dx) < 0.002 && Math.abs(dy) < 0.002) return;
      pushHistory();
      drag.moved = true;
    }
    updateLayer(drag.id, {
      x: Math.min(0.99, Math.max(0.01, drag.origX + dx)),
      y: Math.min(0.99, Math.max(0.01, drag.origY + dy)),
    });
    event.preventDefault();
  };

  const onPointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const nudge = useCallback(
    (dx: number, dy: number) => {
      const current = docRef.current;
      const layer = current?.layers.find((item) => item.id === selectedId);
      if (!layer) return;
      commitLayer(layer.id, { x: Math.min(0.99, Math.max(0.01, layer.x + dx)), y: Math.min(0.99, Math.max(0.01, layer.y + dy)) });
    },
    [commitLayer, selectedId],
  );

  /* ----- keyboard shortcuts ----- */
  const actionsRef = useRef({ undo, redo, duplicateSelected, deleteSelected, nudge });
  useEffect(() => {
    actionsRef.current = { undo, redo, duplicateSelected, deleteSelected, nudge };
  }, [undo, redo, duplicateSelected, deleteSelected, nudge]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)) return;
      const meta = event.metaKey || event.ctrlKey;
      if (meta && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) actionsRef.current.redo();
        else actionsRef.current.undo();
        return;
      }
      if (meta && event.key.toLowerCase() === "y") {
        event.preventDefault();
        actionsRef.current.redo();
        return;
      }
      if (meta && event.key.toLowerCase() === "d") {
        event.preventDefault();
        actionsRef.current.duplicateSelected();
        return;
      }
      if (event.key === "Delete" || event.key === "Backspace") {
        if (selectedId) {
          event.preventDefault();
          actionsRef.current.deleteSelected();
        }
        return;
      }
      if (event.key.startsWith("Arrow") && selectedId) {
        const step = event.shiftKey ? 0.02 : 0.005;
        const deltas: Record<string, [number, number]> = {
          ArrowLeft: [-step, 0],
          ArrowRight: [step, 0],
          ArrowUp: [0, -step],
          ArrowDown: [0, step],
        };
        const delta = deltas[event.key];
        if (delta) {
          event.preventDefault();
          actionsRef.current.nudge(delta[0], delta[1]);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedId]);

  /* ----- rendering for export / print / thumbnails ----- */
  const loadImage = useCallback(async (url: string): Promise<HTMLImageElement | null> => {
    if (imagesRef.current.has(url)) return imagesRef.current.get(url) ?? null;
    try {
      const image = await new Promise<HTMLImageElement>((resolve, reject) => {
        const element = new Image();
        element.decoding = "async";
        element.onload = () => resolve(element);
        element.onerror = () => reject(new Error("image failed"));
        element.src = url;
      });
      imagesRef.current.set(url, image);
      return image;
    } catch {
      imagesRef.current.set(url, null);
      return null;
    }
  }, []);

  const renderDocument = useCallback(
    async (target: DesignDoc): Promise<HTMLCanvasElement> => {
      const info = DESIGN_FORMATS[target.format];
      const canvas = window.document.createElement("canvas");
      canvas.width = info.width;
      canvas.height = info.height;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("The canvas could not be created in this browser.");
      const urls = Array.from(
        new Set(
          target.layers
            .filter((layer): layer is PhotoLayer => layer.kind === "photo")
            .map((layer) => layer.url)
            .filter((url): url is string => typeof url === "string" && url.length > 0),
        ),
      );
      for (const url of urls) await loadImage(url);
      drawDesign(context, target, imagesRef.current);
      return canvas;
    },
    [loadImage],
  );

  const download = async (mime: "image/png" | "image/jpeg") => {
    const current = docRef.current;
    if (!current) return;
    setBusy(mime === "image/png" ? "png" : "jpeg");
    setError(null);
    try {
      const canvas = await renderDocument(current);
      const blob = await new Promise<Blob | null>((resolve) =>
        mime === "image/png" ? canvas.toBlob(resolve, "image/png") : canvas.toBlob(resolve, "image/jpeg", 0.92),
      );
      if (!blob) throw new Error("The canvas could not be exported.");
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = `${slug(current.name)}.${mime === "image/png" ? "png" : "jpg"}`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
      setNote(`Exported ${mime === "image/png" ? "PNG" : "JPEG"} at ${DESIGN_FORMATS[current.format].width} × ${DESIGN_FORMATS[current.format].height} px.`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  const printDesign = async () => {
    const current = docRef.current;
    if (!current) return;
    setBusy("print");
    setError(null);
    try {
      const canvas = await renderDocument(current);
      const dataUrl = canvas.toDataURL("image/png");
      const info = DESIGN_FORMATS[current.format];
      const frame = window.document.createElement("iframe");
      frame.setAttribute("aria-hidden", "true");
      frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
      window.document.body.appendChild(frame);
      const frameDoc = frame.contentDocument;
      const frameWindow = frame.contentWindow;
      if (!frameDoc || !frameWindow) throw new Error("The print frame could not be created.");
      frameDoc.open();
      frameDoc.write(
        `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(current.name)}</title>` +
          `<style>@page{size:${info.print.w}in ${info.print.h}in;margin:0}html,body{margin:0;padding:0;background:#fff}` +
          `img{width:${info.print.w}in;height:${info.print.h}in;display:block}</style></head>` +
          `<body><img alt="" src="${dataUrl}"></body></html>`,
      );
      frameDoc.close();
      const image = frameDoc.querySelector("img");
      await new Promise<void>((resolve) => {
        if (!image || image.complete) {
          resolve();
          return;
        }
        image.addEventListener("load", () => resolve(), { once: true });
        image.addEventListener("error", () => resolve(), { once: true });
      });
      frameWindow.focus();
      frameWindow.print();
      window.setTimeout(() => frame.remove(), 60000);
      setNote(`Print dialog opened at ${info.print.label}. Print-at-home colour is not a press proof.`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  /**
   * Thumbnails are rendered from the saved design document in the browser.
   *
   * They are deliberately NOT stored as a data URL on the asset:
   * `workspace_store._url()` only accepts paths or http(s) URLs of at most 1000
   * characters, so a base64 thumbnail is rejected at save time. `thumbnailUrl`
   * stays null until a real hosted preview exists; `LibraryThumb` paints from
   * `metadata.design` instead.
   */

  /* ----- save ----- */
  const saveDesign = async () => {
    const current = docRef.current;
    if (!current) return;
    setSaving(true);
    setError(null);
    try {
      const existing = state.assets.find((asset) => asset.id === (savedAssetId ?? current.id));
      const now = new Date().toISOString();
      const propertyForAsset = state.properties.find((item) => item.id === current.propertyId) ?? null;
      const demo = mode === "demo" || Boolean(propertyForAsset?.isDemo);
      const info = DESIGN_FORMATS[current.format];
      const textLayers = current.layers.filter((layer): layer is TextLayer => layer.kind === "text" && layer.visible);
      const disclosure = demo
        ? "Demo — fictional listing and a locally rendered design. Not a real property or advertisement."
        : "Design rendered locally from the brand kit and listing facts. Photos may include AI edits made with gpt-image-2; review before publishing.";
      const asset: CreativeAsset = {
        id: existing?.id ?? current.id,
        name: current.name,
        kind: current.format === "square" || current.format === "story" ? "design" : "print",
        agentId: null,
        propertyId: current.propertyId,
        campaignId: existing?.campaignId ?? null,
        brandKitId: current.brandKitId,
        status: "ready",
        url: null,
        thumbnailUrl: existing?.thumbnailUrl ?? null,
        content: [
          current.name,
          `${info.label} · ${DESIGN_FAMILIES[current.family].label}`,
          ...textLayers.map((layer) => `${layer.name}: ${layer.text}`),
        ].join("\n"),
        metadata: {
          design: current,
          template: `${current.family}/${current.format}`,
          family: current.family,
          format: current.format,
          channel: info.channel,
          print: info.print,
          disclosure,
          layerCount: current.layers.length,
        },
        favorite: existing?.favorite ?? false,
        sourceAssetId: existing?.sourceAssetId ?? null,
        version: (existing?.version ?? 0) + 1,
        createdAt: existing?.createdAt ?? now,
        updatedAt: now,
        isDemo: demo,
      };
      const saved = await save("assets", asset);
      setSavedAssetId(saved.id);
      setSavedAt(now);
      setBaseline(JSON.stringify(current));
      setNote(`Saved "${saved.name}" to the asset library (version ${saved.version}).`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const saveCopy = () => {
    const current = docRef.current;
    if (!current) return;
    const copy: DesignDoc = { ...current, id: newId("design"), name: `${current.name} copy` };
    applyDoc(copy);
    setSavedAssetId(null);
    setSavedAt(null);
    setBaseline(null);
    setSelectedId(null);
    setNote("This is an unsaved copy. Save it to keep both versions.");
  };

  const openAsset = (asset: CreativeAsset) => {
    const restored = readDesignAsset(asset);
    if (!restored) return;
    undoRef.current = [];
    redoRef.current = [];
    syncHistoryDepth();
    applyDoc(restored);
    setSavedAssetId(asset.id);
    setSavedAt(asset.updatedAt);
    setBaseline(JSON.stringify(restored));
    setSelectedId(restored.layers[0]?.id ?? null);
    setSideTab("layers");
  };

  const deleteAsset = async (asset: CreativeAsset) => {
    if (!window.confirm(`Delete "${asset.name}" from the asset library?`)) return;
    try {
      await remove("assets", asset.id);
      if (savedAssetId === asset.id) {
        setSavedAssetId(null);
        setSavedAt(null);
      }
      setNote("Design deleted from the asset library.");
    } catch (err) {
      setError(describeError(err));
    }
  };

  const setSelectedPhoto = (option: PhotoOption) => {
    if (!selectedLayer || selectedLayer.kind !== "photo") return;
    commitLayer(selectedLayer.id, {
      url: option.url,
      photoId: null,
      photoSourcePropertyId: option.propertyId,
      name: "Listing photo",
    } as Partial<PhotoLayer>);
  };

  const savedDesigns = state.assets.filter(isDesignAsset).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));

  /* ----- paint ----- */
  if (!doc) {
    return (
      <div className="wsd-root">
        <style>{CSS}</style>
        <p className="wsd-sub">{providerError ? `The workspace could not load: ${providerError}` : "Loading the design studio…"}</p>
      </div>
    );
  }

  const canUndo = historyDepth.undo > 0;
  const canRedo = historyDepth.redo > 0;
  const selectedText = selectedLayer && selectedLayer.kind === "text" ? selectedLayer : null;
  const selectedPhotoLayer = selectedLayer && selectedLayer.kind === "photo" ? selectedLayer : null;

  return (
    <div className="wsd-root">
      <style>{CSS}</style>

      <header className="wsd-head">
        <div>
          <h1 className="wsd-title">Design studio</h1>
          <p className="wsd-sub">
            Native canvas editor. Three design families, five formats, photo and text layers. Everything is drawn in
            your browser with system fonts — no image model, no font download, no network round trip.
          </p>
        </div>
        <div className="wsd-actions">
          <span className="wsd-small" aria-live="polite">
            {saving ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? `Saved ${clock(savedAt)}` : "Not saved yet"}
          </span>
          <button type="button" className="wsd-btn" onClick={undo} disabled={!canUndo} title="Undo (Ctrl/Cmd + Z)">
            Undo
          </button>
          <button type="button" className="wsd-btn" onClick={redo} disabled={!canRedo} title="Redo (Ctrl/Cmd + Shift + Z)">
            Redo
          </button>
          <button type="button" className="wsd-btn" onClick={saveCopy}>
            Save a copy
          </button>
          <button type="button" className="wsd-btn wsd-btn-primary" onClick={saveDesign} disabled={saving || !dirty}>
            {saving ? "Saving…" : "Save design"}
          </button>
        </div>
      </header>

      {providerError && <p className="wsd-warn">{providerError}</p>}
      {error && <p className="wsd-error" role="alert">{error}</p>}
      {note && (
        <p className="wsd-note wsd-flash" role="status">
          {note}
        </p>
      )}

      <div className="wsd-grid">
        <section className="wsd-stage" aria-label="Design canvas">
          <div className="wsd-canvas-wrap">
            <div className="wsd-canvas-box">
              <canvas ref={canvasRef} width={dims.width} height={dims.height} aria-label={`${dims.label} design preview`} />
              <div
                className="wsd-overlay"
                role="presentation"
                onPointerDown={onPointerDown}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerUp}
                onPointerCancel={onPointerUp}
              >
                {selectedLayer && bounds[selectedLayer.id] && (
                  <div
                    className="wsd-sel"
                    style={{
                      left: `${bounds[selectedLayer.id].x * 100}%`,
                      top: `${bounds[selectedLayer.id].y * 100}%`,
                      width: `${bounds[selectedLayer.id].w * 100}%`,
                      height: `${bounds[selectedLayer.id].h * 100}%`,
                    }}
                  >
                    <span className="wsd-sel-tag">{selectedLayer.name}</span>
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="wsd-stagebar">
            <label className="wsd-name">
              <span className="wsd-label">Design name</span>
              <input
                className="wsd-field"
                value={doc.name}
                onChange={(event) => applyDoc({ ...doc, name: event.target.value })}
                maxLength={120}
              />
            </label>
            <div className="wsd-export">
              <button type="button" className="wsd-btn" onClick={() => void download("image/png")} disabled={busy !== null}>
                {busy === "png" ? "Exporting…" : "Export PNG"}
              </button>
              <button type="button" className="wsd-btn" onClick={() => void download("image/jpeg")} disabled={busy !== null}>
                {busy === "jpeg" ? "Exporting…" : "Export JPEG"}
              </button>
              <button type="button" className="wsd-btn" onClick={() => void printDesign()} disabled={busy !== null}>
                {busy === "print" ? "Preparing…" : `Print… (${DESIGN_FORMATS[doc.format].print.label})`}
              </button>
            </div>
          </div>
          <p className="wsd-note">
            Drag any layer on the canvas. Arrow keys nudge by 0.5%, Shift + arrows by 2%. Exports are made at{" "}
            {dims.width} × {dims.height} px.
          </p>
        </section>

        <aside className="wsd-side" aria-label="Design controls">
          <div className="wsd-tabs" role="tablist" aria-label="Design controls">
            {([
              ["design", "Design"],
              ["layers", `Layers (${doc.layers.length})`],
              ["library", `Library (${savedDesigns.length})`],
            ] as Array<[SideTab, string]>).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={sideTab === id}
                className="wsd-tab"
                onClick={() => setSideTab(id)}
              >
                {label}
              </button>
            ))}
          </div>

          {sideTab === "design" && (
            <div className="wsd-panel">
              <section>
                <h2 className="wsd-section-title">Design family</h2>
                <div className="wsd-cards">
                  {(Object.keys(DESIGN_FAMILIES) as DesignFamily[]).map((key) => {
                    const item = DESIGN_FAMILIES[key];
                    return (
                      <button
                        key={key}
                        type="button"
                        className="wsd-card"
                        aria-pressed={doc.family === key}
                        onClick={() => doc.family !== key && reflow(key, doc.format)}
                      >
                        <span className="wsd-swatches" aria-hidden>
                          <span className="wsd-swatch" style={{ background: item.background }} />
                          <span className="wsd-swatch" style={{ background: item.ink }} />
                          <span className="wsd-swatch" style={{ background: doc.accent }} />
                        </span>
                        <span>
                          <strong>{item.label}</strong>
                          <span className="wsd-small wsd-block">{item.blurb}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </section>

              <section>
                <h2 className="wsd-section-title">Format</h2>
                <div className="wsd-cards">
                  {(Object.keys(DESIGN_FORMATS) as DesignFormat[]).map((key) => {
                    const item = DESIGN_FORMATS[key];
                    return (
                      <button
                        key={key}
                        type="button"
                        className="wsd-card"
                        aria-pressed={doc.format === key}
                        onClick={() => doc.format !== key && reflow(doc.family, key)}
                      >
                        <span>
                          <strong>{item.label}</strong>
                          <span className="wsd-small wsd-block">
                            {item.width} × {item.height} px · print {item.print.label}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
                <p className="wsd-note wsd-top">
                  Changing family or format re-lays out the template. Text you edited by hand and your photos carry
                  over; Undo restores the previous layout.
                </p>
              </section>

              <section>
                <h2 className="wsd-section-title">Listing</h2>
                <label className="wsd-label" htmlFor="wsd-property">
                  Property
                </label>
                <select
                  id="wsd-property"
                  className="wsd-field"
                  value={doc.propertyId ?? ""}
                  onChange={(event) => changeProperty(event.target.value)}
                >
                  <option value="" disabled>
                    Choose a listing
                  </option>
                  {state.properties.map((item) => (
                    <option key={item.id} value={item.id}>
                      {(item.address || item.id) + (item.isDemo ? " (demo)" : "")}
                    </option>
                  ))}
                </select>
                {property ? (
                  <dl className="wsd-kv wsd-top">
                    <dt>Price</dt>
                    <dd>{property.price !== null ? money(property.price) : "Not in the record"}</dd>
                    <dt>Beds / baths</dt>
                    <dd>
                      {property.beds ?? "—"} / {property.baths ?? "—"}
                    </dd>
                    <dt>Photos</dt>
                    <dd>{property.photos?.length ?? 0}</dd>
                    <dt>Source</dt>
                    <dd>{property.isDemo ? "Demo (fictional)" : property.listingId ? `MLS ${property.listingId}` : "Workspace record"}</dd>
                  </dl>
                ) : (
                  <p className="wsd-note wsd-top">No listing chosen, so every text layer shows a bracketed placeholder.</p>
                )}
              </section>

              <section>
                <h2 className="wsd-section-title">Brand kit</h2>
                <label className="wsd-label" htmlFor="wsd-brand">
                  Kit used by this design
                </label>
                <select
                  id="wsd-brand"
                  className="wsd-field"
                  value={doc.brandKitId ?? brand.id}
                  onChange={(event) => {
                    const next = state.brandKits.find((kit) => kit.id === event.target.value) ?? null;
                    if (!next) return;
                    syncBrand(next, property, brandStamp(next));
                  }}
                >
                  {state.brandKits.length === 0 && <option value={brand.id}>Fallback brand</option>}
                  {state.brandKits.map((kit) => (
                    <option key={kit.id} value={kit.id}>
                      {kit.name}
                      {kit.id === state.activeBrandKitId ? " · active" : ""}
                    </option>
                  ))}
                </select>
                {brandChanged ? (
                  <p className="wsd-warn wsd-top">
                    This brand kit changed after the design was synced. Apply it to update colours, fonts and every
                    linked text layer.
                  </p>
                ) : (
                  <p className="wsd-note wsd-top">
                    Colours and fonts are already in sync. Layers that follow the brand or listing show a linked badge
                    in the Layers tab.
                  </p>
                )}
                <div className="wsd-row wsd-top">
                  <button type="button" className="wsd-btn wsd-btn-primary" onClick={() => syncBrand()}>
                    Apply brand kit
                  </button>
                  <button type="button" className="wsd-btn" onClick={updateListingText}>
                    Refresh linked text
                  </button>
                </div>
              </section>

              <section>
                <h2 className="wsd-section-title">Honesty notes</h2>
                <p className="wsd-note">
                  {isDemo
                    ? "This is demo mode: the listing and the design are fictional, and the canvas carries a visible DEMO footer."
                    : "Live workspace: text comes from the listing record and brand kit. AI photo edits must be disclosed wherever they are published."}
                </p>
              </section>
            </div>
          )}

          {sideTab === "layers" && (
            <div className="wsd-panel">
              <div className="wsd-row">
                <button type="button" className="wsd-btn" onClick={addText}>
                  Add text
                </button>
                <button
                  type="button"
                  className="wsd-btn"
                  onClick={() => {
                    const option = photoOptions[0];
                    if (option) addPhotoLayer(option.url, option.propertyId, null);
                    else setError("No property photos are available to add yet.");
                  }}
                >
                  Add photo
                </button>
                <button type="button" className="wsd-btn" onClick={duplicateSelected} disabled={!selectedLayer}>
                  Duplicate
                </button>
                <button type="button" className="wsd-btn wsd-btn-danger" onClick={deleteSelected} disabled={!selectedLayer}>
                  Delete
                </button>
              </div>

              <section>
                <h2 className="wsd-section-title">Layer order (top first)</h2>
                <div role="list">
                  {[...doc.layers].reverse().map((layer) => (
                    <div
                      key={layer.id}
                      role="listitem"
                      className="wsd-layer"
                      data-selected={layer.id === selectedId}
                      onClick={() => setSelectedId(layer.id)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          setSelectedId(layer.id);
                        }
                      }}
                      tabIndex={0}
                    >
                      <button
                        type="button"
                        className="wsd-mini"
                        aria-label={layer.visible ? `Hide ${layer.name}` : `Show ${layer.name}`}
                        aria-pressed={layer.visible}
                        onClick={(event) => {
                          event.stopPropagation();
                          commitLayer(layer.id, { visible: !layer.visible });
                        }}
                      >
                        {layer.visible ? "◉" : "○"}
                      </button>
                      <span>
                        <span className="wsd-layer-name">{layer.name}</span>
                        <span className="wsd-small wsd-block">
                          {layer.kind === "photo" ? "Photo" : layer.boundTo ? `Follows ${layer.boundTo}` : "Custom text"}
                        </span>
                      </span>
                      <span className="wsd-layer-order">
                        <button
                          type="button"
                          className="wsd-mini"
                          aria-label={`Move ${layer.name} up`}
                          onClick={(event) => {
                            event.stopPropagation();
                            moveLayer(layer.id, 1);
                          }}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="wsd-mini"
                          aria-label={`Move ${layer.name} down`}
                          onClick={(event) => {
                            event.stopPropagation();
                            moveLayer(layer.id, -1);
                          }}
                        >
                          ↓
                        </button>
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              {selectedText && (
                <section>
                  <h2 className="wsd-section-title">Text — {selectedText.name}</h2>
                  {selectedText.boundTo && (
                    <p className="wsd-note wsd-top">
                      This layer follows the {selectedText.boundTo === "brand" ? "brand kit" : "listing"}. Editing the
                      text detaches it; use Refresh linked text to relink.
                    </p>
                  )}
                  <label className="wsd-label" htmlFor="wsd-text">
                    Content
                  </label>
                  <textarea
                    id="wsd-text"
                    className="wsd-field"
                    rows={3}
                    value={selectedText.text}
                    onFocus={pushHistory}
                    onChange={(event) => updateLayer(selectedText.id, { text: event.target.value, boundTo: undefined } as Partial<TextLayer>)}
                  />
                  <div className="wsd-controls">
                    <label>
                      <span className="wsd-label">Font</span>
                      <select
                        className="wsd-field"
                        value={selectedText.font}
                        onChange={(event) => commitLayer(selectedText.id, { font: event.target.value as FontKey })}
                      >
                        <option value="serif">Serif (Georgia)</option>
                        <option value="sans">Sans (Helvetica)</option>
                        <option value="display">Display (Trebuchet)</option>
                        <option value="mono">Mono</option>
                      </select>
                    </label>
                    <label>
                      <span className="wsd-label">Weight</span>
                      <select
                        className="wsd-field"
                        value={selectedText.weight}
                        onChange={(event) => commitLayer(selectedText.id, { weight: Number(event.target.value) })}
                      >
                        {[300, 400, 500, 600, 700, 800].map((weight) => (
                          <option key={weight} value={weight}>
                            {weight}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      <span className="wsd-label">Size</span>
                      <input
                        className="wsd-field"
                        type="number"
                        min={8}
                        max={300}
                        value={Math.round(selectedText.size)}
                        onChange={(event) => commitLayer(selectedText.id, { size: Number(event.target.value) || 8 })}
                      />
                    </label>
                    <label>
                      <span className="wsd-label">Line height</span>
                      <input
                        className="wsd-field"
                        type="number"
                        min={0.8}
                        max={2.4}
                        step={0.05}
                        value={selectedText.lineHeight}
                        onChange={(event) => commitLayer(selectedText.id, { lineHeight: Number(event.target.value) || 1.2 })}
                      />
                    </label>
                    <label>
                      <span className="wsd-label">Tracking</span>
                      <input
                        className="wsd-field"
                        type="number"
                        min={-2}
                        max={12}
                        step={0.5}
                        value={selectedText.tracking}
                        onChange={(event) => commitLayer(selectedText.id, { tracking: Number(event.target.value) || 0 })}
                      />
                    </label>
                    <label>
                      <span className="wsd-label">Colour</span>
                      <span className="wsd-colour">
                        <input
                          type="color"
                          aria-label="Text colour"
                          value={validHex(selectedText.color) ?? "#222521"}
                          onFocus={pushHistory}
                          onChange={(event) => updateLayer(selectedText.id, { color: event.target.value } as Partial<TextLayer>)}
                        />
                        <input
                          className="wsd-field"
                          value={selectedText.color}
                          onChange={(event) => commitLayer(selectedText.id, { color: event.target.value })}
                          aria-label="Text colour hex"
                        />
                      </span>
                    </label>
                  </div>
                  <div className="wsd-row wsd-top">
                    {(["left", "center", "right"] as const).map((align) => (
                      <button
                        key={align}
                        type="button"
                        className="wsd-btn"
                        aria-pressed={selectedText.align === align}
                        onClick={() => commitLayer(selectedText.id, { align })}
                      >
                        {align === "left" ? "Left" : align === "center" ? "Centre" : "Right"}
                      </button>
                    ))}
                    <button
                      type="button"
                      className="wsd-btn"
                      aria-pressed={selectedText.uppercase}
                      onClick={() => commitLayer(selectedText.id, { uppercase: !selectedText.uppercase })}
                    >
                      Caps
                    </button>
                    <button
                      type="button"
                      className="wsd-btn"
                      aria-pressed={selectedText.italic}
                      onClick={() => commitLayer(selectedText.id, { italic: !selectedText.italic })}
                    >
                      Italic
                    </button>
                  </div>
                  <label className="wsd-label wsd-top" htmlFor="wsd-opacity-text">
                    Opacity {Math.round(selectedText.opacity * 100)}%
                  </label>
                  <input
                    id="wsd-opacity-text"
                    type="range"
                    min={10}
                    max={100}
                    value={Math.round(selectedText.opacity * 100)}
                    onChange={(event) => commitLayer(selectedText.id, { opacity: Number(event.target.value) / 100 })}
                  />
                  {!selectedText.boundTo && (PROPERTY_ROLES.includes(selectedText.role) || BRAND_ROLES.includes(selectedText.role)) && (
                    <button
                      type="button"
                      className="wsd-btn wsd-top"
                      onClick={() => commitLayer(selectedText.id, { boundTo: boundFor(selectedText.role), text: roleText(selectedText.role, brand, property, isDemo) } as Partial<TextLayer>)}
                    >
                      Relink to {boundFor(selectedText.role) === "brand" ? "brand" : "listing"}
                    </button>
                  )}
                </section>
              )}

              {selectedPhotoLayer && (
                <section>
                  <h2 className="wsd-section-title">Photo — {selectedPhotoLayer.name}</h2>
                  <div className="wsd-thumbs">
                    {photoOptions.slice(0, 16).map((option) => (
                      <button
                        key={option.key}
                        type="button"
                        className="wsd-thumb"
                        title={option.label}
                        aria-pressed={selectedPhotoLayer.url === option.url}
                        onClick={() => setSelectedPhoto(option)}
                      >
                        <img src={option.url} alt={option.label} loading="lazy" />
                      </button>
                    ))}
                  </div>
                  {photoOptions.length === 0 && <p className="wsd-note">No property photos yet.</p>}
                  <label className="wsd-label wsd-top" htmlFor="wsd-opacity-photo">
                    Opacity {Math.round(selectedPhotoLayer.opacity * 100)}%
                  </label>
                  <input
                    id="wsd-opacity-photo"
                    type="range"
                    min={20}
                    max={100}
                    value={Math.round(selectedPhotoLayer.opacity * 100)}
                    onChange={(event) => commitLayer(selectedPhotoLayer.id, { opacity: Number(event.target.value) / 100 })}
                  />
                  <label className="wsd-label wsd-top" htmlFor="wsd-radius">
                    Corner radius {selectedPhotoLayer.radius} (design units)
                  </label>
                  <input
                    id="wsd-radius"
                    type="range"
                    min={0}
                    max={400}
                    step={2}
                    value={selectedPhotoLayer.radius}
                    onChange={(event) => commitLayer(selectedPhotoLayer.id, { radius: Number(event.target.value) })}
                  />
                </section>
              )}

              {!selectedLayer && <p className="wsd-note">Select a layer on the canvas or in the list to edit it.</p>}
            </div>
          )}

          {sideTab === "library" && (
            <div className="wsd-panel">
              <p className="wsd-note">
                Saved designs live in the workspace asset library as CreativeAsset records: the full editable document
                is in <code>metadata.design</code>, with a format/channel/disclosure summary and a 400 px thumbnail.
              </p>
              <div className="wsd-row">
                <button type="button" className="wsd-btn wsd-btn-primary" onClick={saveDesign} disabled={saving || !dirty}>
                  {saving ? "Saving…" : "Save design"}
                </button>
                <button type="button" className="wsd-btn" onClick={saveCopy}>
                  Save a copy
                </button>
              </div>
              <section>
                <h2 className="wsd-section-title">Saved designs ({savedDesigns.length})</h2>
                <div className="wsd-lib">
                  {savedDesigns.map((asset) => {
                    const design = readDesignAsset(asset);
                    return (
                      <div key={asset.id} className="wsd-lib-item">
                        {asset.thumbnailUrl ? (
                          <img src={asset.thumbnailUrl} alt="" />
                        ) : design ? (
                          <LibraryThumb design={design} />
                        ) : (
                          <span className="wsd-lib-placeholder" aria-hidden>
                            D
                          </span>
                        )}
                        <span>
                          <strong className="wsd-lib-name">{asset.name}</strong>
                          <span className="wsd-small wsd-block">
                            {design ? `${DESIGN_FORMATS[design.format].label} · ${DESIGN_FAMILIES[design.family].label} · v${asset.version}` : asset.kind}
                            {asset.isDemo ? " · demo" : ""}
                          </span>
                          <span className="wsd-row wsd-top">
                            <button type="button" className="wsd-mini wsd-mini-wide" onClick={() => openAsset(asset)}>
                              Open
                            </button>
                            <button type="button" className="wsd-mini wsd-mini-wide" onClick={() => void deleteAsset(asset)}>
                              Delete
                            </button>
                          </span>
                        </span>
                      </div>
                    );
                  })}
                  {savedDesigns.length === 0 && <p className="wsd-note">Nothing saved yet. Save the current design to start the library.</p>}
                </div>
              </section>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

/** Paints a saved design's thumbnail locally from its stored document. */
function LibraryThumb({ design }: { design: DesignDoc }) {
  const ref = useRef<HTMLCanvasElement | null>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const info = DESIGN_FORMATS[design.format];
    canvas.width = Math.round(info.width / 10);
    canvas.height = Math.round(info.height / 10);
    const context = canvas.getContext("2d");
    if (!context) return;
    let cancelled = false;
    void (async () => {
      const images = new Map<string, HTMLImageElement | null>();
      await Promise.all(
        design.layers
          .filter((layer): layer is PhotoLayer => layer.kind === "photo" && !!layer.url)
          .map(
            (layer) =>
              new Promise<void>((resolve) => {
                const image = new Image();
                image.decoding = "async";
                image.onload = () => {
                  images.set(layer.url as string, image);
                  resolve();
                };
                image.onerror = () => resolve();
                image.src = layer.url as string;
              }),
          ),
      );
      if (cancelled) return;
      drawDesign(context, design, images);
    })();
    return () => {
      cancelled = true;
    };
  }, [design]);
  return <canvas ref={ref} className="wsd-lib-canvas" aria-hidden />;
}

function clock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "recently";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/* ----------------------------------------------------------------------- */
/* styles                                                                  */
/* ----------------------------------------------------------------------- */

const CSS = `
.wsd-root{--wsd-bg:var(--ws-bg,#f5f4f0);--wsd-surface:var(--ws-surface,#fff);--wsd-ink:var(--ws-ink,#222521);--wsd-muted:var(--ws-muted,#6c726b);--wsd-line:var(--ws-line,#e2e3dc);--wsd-accent:var(--ws-accent,#316650);--wsd-soft:var(--ws-soft,#e9efe9);background:var(--wsd-bg);color:var(--wsd-ink);padding:20px 16px 48px;font-family:var(--font-geist-sans),ui-sans-serif,system-ui,sans-serif}
.wsd-root *{box-sizing:border-box}
.wsd-head{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start;justify-content:space-between;max-width:1440px;margin:0 auto 14px}
.wsd-title{font-size:22px;font-weight:600;letter-spacing:-.01em;margin:0}
.wsd-sub{margin:4px 0 0;font-size:13px;color:var(--wsd-muted);max-width:66ch;line-height:1.5}
.wsd-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.wsd-btn{appearance:none;border:1px solid var(--wsd-line);background:var(--wsd-surface);color:var(--wsd-ink);border-radius:9px;padding:6px 11px;font-size:12.5px;font-weight:500;cursor:pointer;line-height:1.25}
.wsd-btn:hover:not(:disabled){border-color:#c9cabf;background:#faf9f5}
.wsd-btn:disabled{opacity:.45;cursor:not-allowed}
.wsd-btn-primary{background:var(--wsd-accent);border-color:var(--wsd-accent);color:#fff}
.wsd-btn-primary:hover:not(:disabled){background:#275442;border-color:#275442;color:#fff}
.wsd-btn-danger{color:#9b2c2c;border-color:#e6c9c9}
.wsd-btn[aria-pressed="true"]{border-color:var(--wsd-accent);background:var(--wsd-soft);color:var(--wsd-accent)}
.wsd-grid{display:grid;gap:16px;grid-template-columns:minmax(0,1fr) 348px;max-width:1440px;margin:0 auto;align-items:start}
@media (max-width:980px){.wsd-grid{grid-template-columns:minmax(0,1fr)}}
.wsd-stage{background:var(--wsd-surface);border:1px solid var(--wsd-line);border-radius:14px;padding:14px;min-width:0}
.wsd-canvas-wrap{display:flex;justify-content:center;align-items:center;background:#ecEBE3;border-radius:10px;padding:12px;min-height:260px;background:#eeece4}
.wsd-canvas-box{position:relative;display:inline-block;line-height:0;max-width:100%}
.wsd-canvas-box canvas{display:block;max-width:100%;max-height:62vh;width:auto;height:auto;background:#fff;box-shadow:0 8px 30px rgba(20,22,18,.16)}
.wsd-overlay{position:absolute;inset:0;touch-action:none;cursor:move;user-select:none}
.wsd-sel{position:absolute;border:1.5px solid #1f7a5c;box-shadow:0 0 0 1px rgba(255,255,255,.7);pointer-events:none}
.wsd-sel-tag{position:absolute;top:-18px;left:-1px;background:#1f7a5c;color:#fff;font-size:10px;line-height:1;padding:3px 5px;border-radius:3px;white-space:nowrap}
.wsd-stagebar{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;justify-content:space-between;margin-top:12px}
.wsd-name{display:block;min-width:220px;flex:1 1 260px}
.wsd-export{display:flex;gap:6px;flex-wrap:wrap}
.wsd-side{background:var(--wsd-surface);border:1px solid var(--wsd-line);border-radius:14px;overflow:hidden;min-width:0}
.wsd-tabs{display:flex;border-bottom:1px solid var(--wsd-line)}
.wsd-tab{flex:1;background:none;border:0;padding:10px 6px;font-size:12.5px;font-weight:500;color:var(--wsd-muted);cursor:pointer}
.wsd-tab[aria-selected="true"]{color:var(--wsd-accent);box-shadow:inset 0 -2px 0 var(--wsd-accent);background:var(--wsd-soft)}
.wsd-panel{padding:13px;display:grid;gap:15px;max-height:calc(62vh + 160px);overflow:auto}
.wsd-panel section{display:grid;gap:4px}
.wsd-section-title{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--wsd-muted);margin:0 0 6px;font-weight:600}
.wsd-cards{display:grid;gap:6px}
.wsd-card{display:flex;gap:9px;align-items:center;text-align:left;background:var(--wsd-surface);border:1px solid var(--wsd-line);border-radius:10px;padding:8px;cursor:pointer;font-size:12.5px;color:var(--wsd-ink);width:100%}
.wsd-card:hover{border-color:#c9cabf}
.wsd-card[aria-pressed="true"]{border-color:var(--wsd-accent);background:var(--wsd-soft);box-shadow:inset 0 0 0 1px var(--wsd-accent)}
.wsd-swatches{display:flex;gap:3px;flex:0 0 auto}
.wsd-swatch{width:14px;height:14px;border-radius:3px;border:1px solid rgba(0,0,0,.08)}
.wsd-field{width:100%;border:1px solid var(--wsd-line);border-radius:8px;padding:6px 8px;font-size:12.5px;color:var(--wsd-ink);background:#fff;font-family:inherit}
.wsd-field:focus-visible{outline:2px solid var(--wsd-accent);outline-offset:1px}
.wsd-label{font-size:11px;color:var(--wsd-muted);display:block;margin-bottom:3px}
.wsd-row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.wsd-layer{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:7px;align-items:center;padding:6px;border:1px solid transparent;border-radius:8px;font-size:12px;cursor:pointer;background:none;text-align:left;width:100%}
.wsd-layer:hover{background:#f7f6f1}
.wsd-layer[data-selected="true"]{border-color:var(--wsd-accent);background:var(--wsd-soft)}
.wsd-layer-name{display:block;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wsd-layer-order{display:flex;gap:2px}
.wsd-mini{width:24px;height:24px;border:1px solid var(--wsd-line);background:#fff;border-radius:6px;display:inline-flex;align-items:center;justify-content:center;font-size:12px;cursor:pointer;color:var(--wsd-ink);padding:0;line-height:1}
.wsd-mini:hover:not(:disabled){border-color:#c9cabf}
.wsd-mini:disabled{opacity:.35}
.wsd-mini-wide{width:auto;padding:0 8px;font-size:11px;height:22px}
.wsd-note{font-size:11.5px;color:var(--wsd-muted);line-height:1.5;margin:0}
.wsd-flash{background:var(--wsd-soft);border:1px solid #cfe0d3;color:#2b5744;border-radius:8px;padding:7px 10px;margin:0 auto 10px;max-width:1440px}
.wsd-warn{font-size:11.5px;line-height:1.5;background:#fdf6e7;border:1px solid #ecd9a8;color:#6b5320;border-radius:8px;padding:8px;margin:0 0 8px}
.wsd-error{font-size:12px;color:#9b2c2c;margin:8px 0 0}
.wsd-top{margin-top:8px}
.wsd-thumbs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:5px;margin-top:6px}
.wsd-thumb{border:1px solid var(--wsd-line);border-radius:6px;overflow:hidden;padding:0;background:#f2f1ea;cursor:pointer;aspect-ratio:1;display:block}
.wsd-thumb img{width:100%;height:100%;object-fit:cover;display:block}
.wsd-thumb[aria-pressed="true"]{border-color:var(--wsd-accent);box-shadow:0 0 0 2px rgba(49,102,80,.25)}
.wsd-lib{display:grid;gap:8px}
.wsd-lib-item{display:grid;grid-template-columns:56px minmax(0,1fr);gap:8px;align-items:center;border:1px solid var(--wsd-line);border-radius:9px;padding:6px}
.wsd-lib-item img,.wsd-lib-canvas,.wsd-lib-placeholder{width:56px;height:42px;object-fit:cover;border-radius:5px;background:#f2f1ea;display:flex;align-items:center;justify-content:center;font-weight:600;color:var(--wsd-muted)}
.wsd-lib-name{display:block;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wsd-small{font-size:11px;color:var(--wsd-muted)}
.wsd-block{display:block}
.wsd-kv{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 10px;font-size:12px;margin:0}
.wsd-kv dt{color:var(--wsd-muted)}
.wsd-kv dd{margin:0;overflow-wrap:anywhere}
.wsd-controls{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px}
.wsd-colour{display:flex;gap:5px;align-items:center}
.wsd-colour input[type="color"]{width:34px;height:30px;padding:0;border:1px solid var(--wsd-line);border-radius:6px;background:#fff;flex:0 0 auto}
.wsd-root input[type="range"]{width:100%;accent-color:var(--wsd-accent)}
.wsd-root button:focus-visible,.wsd-layer:focus-visible{outline:2px solid var(--wsd-accent);outline-offset:2px}
.wsd-root code{font-family:var(--font-geist-mono),monospace;font-size:11px;background:#f2f1ea;padding:0 3px;border-radius:3px}
@media (max-width:560px){.wsd-root{padding:14px 12px 40px}.wsd-panel{max-height:none}.wsd-controls{grid-template-columns:1fr}}
`;

export default DesignStudio;
