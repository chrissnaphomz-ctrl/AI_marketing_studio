import type {
  Campaign,
  CampaignDay,
  CampaignFormat,
  CampaignProgress,
  ChannelId,
  PreviewCard,
  ProposalChange,
} from "@/lib/types";

/**
 * Pure display logic for the campaign workspace: label tables, date and time
 * formatting, the day's completeness guard, and the client-side storyboard
 * estimate. Nothing here talks to the API, so it is safe to import anywhere.
 */

export const CHANNEL_LABELS: Record<string, string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  youtube: "YouTube",
  tiktok: "TikTok",
  linkedin: "LinkedIn",
  email: "Email",
  "in-person": "In person",
  website: "Website",
};

export const CHANNEL_ORDER: ChannelId[] = [
  "instagram",
  "facebook",
  "tiktok",
  "youtube",
  "linkedin",
  "email",
  "in-person",
];

export function channelLabel(channel: string): string {
  return CHANNEL_LABELS[channel] ?? channel;
}
export const FORMAT_LABELS: Record<CampaignFormat, string> = {
  reel: "Reel",
  carousel: "Carousel",
  story: "Story",
  static: "Static post",
  work: "Work only",
};

export const OBJECTIVE_LABELS = {
  visibility: "Visibility",
  recognition: "Recognition",
  inquiries: "Inquiries",
} as const;

export const AUDIENCE_LABELS: Record<string, string> = {
  buyers: "Buyers",
  sellers: "Sellers",
  both: "Buyers and sellers",
  "first-time-buyers": "First-time buyers",
  investors: "Investors",
  "local-homeowners": "Local homeowners",
};

export function audienceLabel(value: string): string {
  return AUDIENCE_LABELS[value] ?? value;
}

export const PRODUCTION_LABELS = {
  "on-camera": "On camera",
  voiceover: "Voiceover",
  "text-only": "Text only",
} as const;

export const PLACEMENT_LABELS = {
  suggested: "Suggested",
  ready: "Ready",
  copied: "Copied",
  posted: "Marked posted",
} as const;

export const BOTTLENECK_LABELS: Record<string, string> = {
  unknown: "Not enough evidence yet",
  launch: "Starting from a quiet profile",
  restart: "Restarting after a gap",
  consistency: "Posting consistency",
  reach: "Nobody new is seeing the posts",
  usefulness: "Posts do not answer a real question",
  recognition: "People watch but do not remember you",
  invitation: "Interest does not turn into a contact",
  extend: "A topic is working and can go further",
};

export const CHANNEL_STATUS = {
  confirmed: { label: "Confirmed", tone: "good" as const },
  unverified: { label: "Unverified match", tone: "warn" as const },
  "could-not-check": { label: "Couldn’t check", tone: "warn" as const },
  "no-account": { label: "No account confirmed by agent", tone: "muted" as const },
  "no-posts": { label: "No posts observed in the visible period", tone: "muted" as const },
  "team-account": { label: "Team account", tone: "muted" as const },
};

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Local noon, so a date never shifts by a time zone conversion. */
export function parseIso(iso: string): Date {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year || 2000, (month || 1) - 1, day || 1, 12, 0, 0);
}

export function formatDate(iso: string): string {
  const d = parseIso(iso);
  return `${WEEKDAYS[d.getDay()].slice(0, 3)} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

export function formatLongDate(iso: string): string {
  const d = parseIso(iso);
  return `${WEEKDAYS[d.getDay()]}, ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

export function shortDate(iso: string): string {
  const d = parseIso(iso);
  return `${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

export function dayNumber(iso: string): string {
  return String(parseIso(iso).getDate());
}

/** Today's date in the campaign's zone, as YYYY-MM-DD. */
export function todayIso(timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
      now.getDate(),
    ).padStart(2, "0")}`;
  }
}

export function minutesText(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `${hours} h` : `${hours} h ${String(rest).padStart(2, "0")} m`;
}

/** "12:15" → "12:15 PM". An unparseable time is returned as written. */
export function clockTime(value: string): string {
  const match = /^(\d{1,2}):(\d{2})$/.exec(value.trim());
  if (!match) return value;
  const hour = Number(match[1]);
  const suffix = hour < 12 ? "AM" : "PM";
  const display = hour % 12 === 0 ? 12 : hour % 12;
  return `${display}:${match[2]} ${suffix}`;
}

/** "America/Chicago" → "Chicago", for a compact line beside a posting time. */
export function zoneCity(zone: string): string {
  const tail = zone.split("/").pop() ?? zone;
  return tail.replace(/_/g, " ");
}

export function localClock(zone: string): string {
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: zone,
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date());
  } catch {
    return "";
  }
}

/** Canonicalize legacy names still returned by older browser/ICU builds. */
export function canonicalTimeZone(zone: string): string {
  const aliases: Record<string, string> = {
      "Asia/Calcutta": "Asia/Kolkata",
      "Asia/Katmandu": "Asia/Kathmandu",
      "Europe/Kiev": "Europe/Kyiv",
  };
  return aliases[zone] ?? zone;
}

/** A short, honest list of zones: the browser's, the saved one, and US zones. */
export function zoneOptions(saved?: string): string[] {
  const browser = canonicalTimeZone(
    typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "",
  );
  const canonicalSaved = canonicalTimeZone(saved ?? "");
  const base = [
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
  ];
  return [...new Set([browser, canonicalSaved, ...base].filter(Boolean) as string[])];
}

/**
 * A three-line *display* approximation of the day's teaser, used only while no
 * rendered preview exists. The server's `cards` (and the rendered file they come
 * from) always win; this is labelled "Storyboard estimate" wherever it shows.
 */
export function estimateCards(day: CampaignDay, agentName: string): PreviewCard[] {
  const creative = day.creative;
  const first = agentName.split(" ")[0] || "";

  let opening = "";
  let middle = "";
  let close = "";

  if (creative.type === "reel") {
    opening = creative.hook || creative.cover || day.objective;
    const second = creative.scenes[1];
    middle = (second && (second.overlay || second.spoken)) || creative.scenes[0]?.overlay || "";
    // Same fallbacks as `campaign_model.teaser_cards`, so this estimate and
    // the rendered cards agree word for word.
    close = creative.cta || "Save this for later";
  } else if (creative.type === "carousel") {
    opening = creative.cover || creative.slides[0]?.headline || day.objective;
    middle = creative.slides[1]?.headline || creative.slides[0]?.body || "";
    close = creative.finalAction || "Save this checklist";
  } else if (creative.type === "story") {
    opening = creative.frames[0]?.text || day.objective;
    middle = creative.frames[1]?.text || "";
    close = creative.frames[creative.frames.length - 1]?.fallback || "Reply to this";
  } else if (creative.type === "static") {
    opening = creative.headline || day.objective;
    middle = creative.body || "";
    close = "Save this";
  } else {
    opening = day.objective || "A look behind the work";
    middle = day.prepare.location || "";
    close = first ? `Follow for more from ${first}` : "Follow for more";
  }

  // The server's `_short` trims a trailing comma/semicolon/dash after cutting
  // at a word boundary; `clip` does the same, so the two strings match.
  return [
    { label: "Opening", headline: clip(opening, 64), overlay: clip(day.objective, 46) },
    { label: "One point", headline: clip(middle, 64), overlay: "" },
    { label: "Close", headline: clip(close, 64), overlay: clip(agentName, 46) },
  ];
}

/** Cap at `limit` characters on a word boundary, as the server's cards do. */
export function clip(text: string, limit = 64): string {
  const flat = (text || "").replace(/\s+/g, " ").trim();
  if (flat.length <= limit) return flat;
  const cut = flat.slice(0, limit).replace(/\s+\S*$/, "").replace(/[,.;:—-]+$/, "");
  return (cut || flat.slice(0, limit)).trim();
}

/**
 * Why the selected day cannot be saved yet, or null. Checked before an autosave
 * so a half-typed scene does not spam the API with 422s — the draft is kept
 * either way, and the editor says what is missing.
 */
export function incompleteReason(day: CampaignDay): string | null {
  const creative = day.creative;
  if (!day.objective.trim()) return "Add a one-line objective for this day.";
  if (creative.type === "reel") {
    if (!creative.hook.trim()) return "The reel needs a hook line.";
    if (!creative.cta.trim()) return "The reel needs a closing call to action.";
    if (creative.scenes.length === 0) return "Add at least one scene.";
    if (creative.scenes.some((scene) => !scene.spoken.trim()))
      return "Every scene needs its spoken words.";
  }
  if (creative.type === "carousel") {
    if (!creative.cover.trim()) return "The carousel needs a cover line.";
    if (!creative.finalAction.trim()) return "The carousel needs a final invitation.";
    if (creative.slides.length < 2) return "A carousel needs at least two slides.";
    if (creative.slides.some((slide) => !slide.headline.trim()))
      return "Every slide needs a headline.";
  }
  if (creative.type === "story") {
    if (creative.frames.length === 0) return "A story needs at least one frame.";
    if (creative.frames.some((frame) => !frame.text.trim()))
      return "Every frame needs its text.";
  }
  if (creative.type === "static") {
    if (!creative.headline.trim()) return "The post needs a headline.";
    if (!creative.body.trim()) return "The post needs body text.";
  }
  if (creative.type === "work") {
    if (creative.steps.length === 0) return "Add at least one step.";
    if (creative.steps.some((step) => !step.text.trim()))
      return "Every step needs text.";
    if (!creative.successSignal.trim()) return "Say what success looks like.";
  }
  if (day.format !== "work") {
    if (day.placements.length === 0)
      return "At least one channel needs a placement with a posting time.";
    if (day.placements.some((placement) => !placement.caption.trim()))
      return "Every placement needs a caption.";
    if (day.placements.some((placement) => !/^\d{1,2}:\d{2}$/.test(placement.time.trim())))
      return "Every placement needs a posting time (HH:MM).";
  }
  return null;
}

export function dotted(path: Array<string | number>): string {
  return path.map(String).join(".");
}

const FIELD_LABELS: Record<string, string> = {
  hook: "Hook",
  cta: "Call to action",
  cover: "Cover line",
  caption: "Caption",
  headline: "Headline",
  body: "Body",
  spoken: "Spoken words",
  overlay: "On-screen text",
  shot: "Shot",
  at: "Timing",
  text: "Text",
  sticker: "Sticker",
  fallback: "Fallback",
  imageNote: "Image note",
  imageDirection: "Image direction",
  finalAction: "Final invitation",
  title: "Title",
  time: "Posting time",
  objective: "Objective",
  rationale: "Rationale",
  minutes: "Minutes",
  publicReply: "Public reply",
  privateReply: "Private reply",
  resource: "Resource",
  question: "Question to record",
  notes: "Notes",
  steps: "Steps",
  successSignal: "Success signal",
  slides: "Slides",
  frames: "Frames",
  scenes: "Scenes",
  placements: "Placements",
};

/** "days.7.creative.hook" → "Day 8 · creative · Hook". */
export function describePath(path: Array<string | number>, change?: ProposalChange): string {
  const parts: string[] = [];
  for (let index = 0; index < path.length; index += 1) {
    const step = path[index];
    if (step === "days") {
      const next = path[index + 1];
      if (typeof next === "number") {
        parts.push(`Day ${next + 1}`);
        index += 1;
      } else {
        parts.push("Plan");
      }
      continue;
    }
    if (typeof step === "number") {
      parts.push(`#${step + 1}`);
      continue;
    }
    parts.push(FIELD_LABELS[step] ?? step);
  }
  if (change && parts.length === 0) return change.label || "Change";
  return parts.join(" · ");
}

/** A proposal value as readable text. It may be a number, string or empty. */
export function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return String(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") return value.trim() || "—";
  if (Array.isArray(value)) return value.map((item) => valueText(item)).join(" · ");
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    const text = record.text ?? record.headline ?? record.spoken ?? record.name;
    if (typeof text === "string") return text;
    return JSON.stringify(value);
  }
  return String(value);
}

export function dayById(campaign: Campaign, id: string): CampaignDay | undefined {
  return campaign.days.find((day) => day.id === id);
}

/** The first day on or after `from` that needs a camera or a recording block. */
export function nextFilmingDay(campaign: Campaign, from: number): CampaignDay | null {
  for (const day of campaign.days) {
    if (day.day <= from) continue;
    const prepare = day.prepare;
    const needsMedia =
      day.format === "reel" ||
      day.format === "story" ||
      prepare.shots.length > 0 ||
      prepare.props.length > 0;
    if (needsMedia) return day;
  }
  return null;
}

export function totalMinutes(campaign: Campaign): number {
  return campaign.days.reduce((sum, day) => sum + day.minutes, 0);
}

/** The last completed checkpoint day, or null when no results exist yet. */
export function lastCheckpointDay(campaign: Campaign): number | null {
  const days = campaign.checkpoints.map((checkpoint) => checkpoint.day).sort((a, b) => a - b);
  return days.length > 0 ? days[days.length - 1] : null;
}

export function hasCheckpoint(campaign: Campaign, day: number): boolean {
  return campaign.checkpoints.some((checkpoint) => checkpoint.day === day);
}

/**
 * "12.5%" is only ever printed from a positive baseline; the server sends
 * `rate: null` otherwise and its `note` explains why.
 */
export function rateText(rate: number | null): string | null {
  if (rate === null) return null;
  const percent = rate * 100;
  const rounded = Math.abs(percent) < 10 ? percent.toFixed(1) : percent.toFixed(0);
  return `${percent > 0 ? "+" : ""}${rounded}%`;
}

/**
 * Mirrors `campaign_model.progress_of`: completed tasks over planned tasks,
 * with skipped days counted separately. A rendered preview or a copied caption
 * is never a published post, so neither appears here.
 */
export function progressOf(campaign: Campaign): CampaignProgress {
  let daysDone = 0;
  let daysSkipped = 0;
  let tasksDone = 0;
  let tasksTotal = 0;
  for (const day of campaign.days) {
    if (day.status === "done") daysDone += 1;
    if (day.status === "skipped") daysSkipped += 1;
    for (const item of day.checklist) {
      tasksTotal += 1;
      if (item.done) tasksDone += 1;
    }
  }
  return {
    daysDone,
    daysSkipped,
    daysTotal: campaign.days.length,
    tasksDone,
    tasksTotal,
  };
}

/** The day a returning agent should open: today if it is in range, else the
 *  first unfinished day, else day 1. */
export function suggestedDayId(campaign: Campaign, today: string): string {
  const exact = campaign.days.find((day) => day.date === today);
  if (exact) return exact.id;
  const unfinished = campaign.days.find((day) => day.status === "planned");
  if (unfinished) return unfinished.id;
  const last = campaign.days[campaign.days.length - 1];
  return last ? last.id : "";
}

