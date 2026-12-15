/**
 * Pure planning and arithmetic used by the calendar and insights studios.
 *
 * Kept out of the components so the rules can be exercised directly: the
 * planner is deterministic, the budget calculator is plain arithmetic, and the
 * evidence score excludes what was never checked. Nothing here reads the
 * network, a clock other than an argument, or random state.
 */

import type {
  CalendarEvent,
  Campaign,
  WorkspaceProperty,
  WorkspaceState,
} from "@/lib/workspace-types";

// --------------------------------------------------------------------------- //
// dates
// --------------------------------------------------------------------------- //

const DAY_MS = 86_400_000;

export function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

export function isoOf(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function todayISO(): string {
  return isoOf(new Date());
}

export function parseISO(iso: string): Date {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return new Date();
  return new Date(year, month - 1, day);
}

export function addDays(iso: string, days: number): string {
  const date = parseISO(iso);
  date.setDate(date.getDate() + days);
  return isoOf(date);
}

export function daysBetween(from: string, to: string): number {
  return Math.round((parseISO(to).getTime() - parseISO(from).getTime()) / DAY_MS);
}

export function newId(prefix: string): string {
  const unique =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${unique}`;
}

// --------------------------------------------------------------------------- //
// calendar planner
// --------------------------------------------------------------------------- //

export type SavedIdea = { channel?: string; idea?: string; format?: string };
export type SavedStrategy = { contentIdeas?: SavedIdea[]; weeklyPlan?: Array<{ week?: string; focus?: string }> };

export type Proposal = {
  key: string;
  date: string;
  title: string;
  channel: string;
  caption: string;
  source: string;
  propertyId: string | null;
  campaignId: string | null;
  assetId: string | null;
};

export type Plan = {
  proposals: Proposal[];
  sources: Array<{ label: string; count: number }>;
  skipped: number;
};

export const PLAN_WINDOW_DAYS = 30;
export const PLAN_MAX = 12;

/** A campaign schedule line like "Day 3 — print flyer drop" names its offset. */
export function lineDayOffset(line: string): number | null {
  const match = /^\s*day\s+(\d{1,3})\b/i.exec(line);
  return match ? Math.min(Number(match[1]), 375) : null;
}

export function moneyText(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

export function propertyFacts(property: WorkspaceProperty | null): string {
  if (!property) return "";
  const parts: string[] = [];
  if (property.beds !== null && property.beds !== undefined) parts.push(`${property.beds} bed`);
  if (property.baths !== null && property.baths !== undefined) parts.push(`${property.baths} bath`);
  if (property.sqft !== null && property.sqft !== undefined) parts.push(`${property.sqft.toLocaleString()} sq ft`);
  if (property.price !== null && property.price !== undefined) parts.push(moneyText(property.price));
  return parts.join(" · ");
}

export function cadenceTemplates(
  property: WorkspaceProperty | null,
  campaign: Campaign | null,
  agentName: string,
): Array<{ title: string; caption: string }> {
  if (!property) {
    return [
      {
        title: "Studio cadence post",
        caption:
          "Planner template. Pick a property, then rewrite this caption with the details you want to feature.",
      },
    ];
  }
  const facts = propertyFacts(property);
  const place = [property.city, property.state].filter(Boolean).join(", ");
  const features = property.features.slice(0, 3).join(", ");
  const signoff = agentName ? `Questions go to ${agentName}.` : "";
  const lead = `${property.address}${place ? `, ${place}` : ""}. ${facts}.`.trim();
  const templates = [
    { title: `Just listed: ${property.address}`, caption: `${lead}${features ? ` ${features}.` : ""} ${signoff}`.trim() },
    {
      title: `Closer look: ${property.address}`,
      caption: `A closer look at ${property.address}.${features ? ` Features worth seeing up close: ${features}.` : ""} ${signoff}`.trim(),
    },
    {
      title: campaign ? `${campaign.name}: reminder post` : `Reminder: ${property.address}`,
      caption: `${property.address} is available to view by appointment.${campaign?.cta ? ` ${campaign.cta}` : ""} ${signoff}`.trim(),
    },
  ];
  return templates.map((template) => ({
    ...template,
    caption: `${template.caption} (Planner template — review and edit before posting.)`,
  }));
}

/**
 * Propose drafts for `from` .. `from + 29`.
 *
 * Order matters and is fixed: the saved campaign schedule, then a saved
 * strategy's content ideas, then a saved open-house time, then fixed templates.
 * Duplicates of an event already on the calendar are skipped, and each
 * proposal records where it came from. `key` is deterministic so a re-preview
 * of an unchanged workspace gives the same list.
 */
export function buildPlan({
  state,
  strategy,
  activeProperty,
  activeCampaign,
  from,
}: {
  state: WorkspaceState;
  strategy: SavedStrategy | null;
  activeProperty: WorkspaceProperty | null;
  activeCampaign: Campaign | null;
  from: string;
}): Plan {
  const proposals: Proposal[] = [];
  const seen = new Set<string>();
  let skipped = 0;
  const existing = new Set(
    state.events.map((event) => `${event.date}|${event.channel}|${event.title}`),
  );

  function push(proposal: Omit<Proposal, "key" | "index">) {
    const day = daysBetween(from, proposal.date);
    if (day < 0 || day >= PLAN_WINDOW_DAYS) {
      skipped += 1;
      return;
    }
    const signature = `${proposal.date}|${proposal.channel}|${proposal.title}`;
    if (existing.has(signature) || seen.has(signature) || proposals.length >= PLAN_MAX) {
      skipped += 1;
      return;
    }
    seen.add(signature);
    proposals.push({ ...proposal, key: `plan-${proposals.length}` });
  }

  if (activeCampaign) {
    activeCampaign.brief.schedule.slice(0, 8).forEach((line, index) => {
      const offset = lineDayOffset(line) ?? 1 + index * 2;
      const channels = activeCampaign.channels.length ? activeCampaign.channels : ["instagram"];
      const channel = channels[index % channels.length] ?? "instagram";
      push({
        date: addDays(from, offset),
        title: line.replace(/^\s*day\s+\d{1,3}\s*[—:-]\s*/i, "").slice(0, 120) || "Campaign step",
        channel,
        caption:
          `From the saved campaign schedule for "${activeCampaign.name}". ` +
          `${activeCampaign.brief.message}${activeCampaign.cta ? ` Call to action: ${activeCampaign.cta}.` : ""}`.trim(),
        source: "campaign schedule",
        propertyId: activeCampaign.propertyId ?? activeProperty?.id ?? null,
        campaignId: activeCampaign.id,
        assetId: activeCampaign.assetIds[0] ?? null,
      });
    });
  }

  const ideas = Array.isArray(strategy?.contentIdeas) ? strategy!.contentIdeas! : [];
  ideas.slice(0, 4).forEach((idea, index) => {
    const text = typeof idea?.idea === "string" ? idea.idea.trim() : "";
    if (!text) return;
    push({
      date: addDays(from, [3, 10, 17, 24][index] ?? 3 + index * 7),
      title: text.slice(0, 110),
      channel: (idea.channel || "instagram").toLowerCase().slice(0, 40),
      caption: `From your saved strategy: ${text}${idea.format ? ` Format: ${idea.format}.` : ""} (Review before posting.)`,
      source: "saved strategy",
      propertyId: activeProperty?.id ?? null,
      campaignId: activeCampaign?.id ?? null,
      assetId: null,
    });
  });

  if (activeProperty?.openHouse) {
    const when = new Date(activeProperty.openHouse);
    if (!Number.isNaN(when.getTime())) {
      push({
        date: isoOf(when),
        title: `${activeProperty.address} open house`,
        channel: "open house",
        caption: `Open house for ${activeProperty.address}. Confirm the time locally before inviting anyone.`,
        source: "property open house",
        propertyId: activeProperty.id,
        campaignId: activeCampaign?.id ?? null,
        assetId: null,
      });
    }
  }

  const templates = cadenceTemplates(activeProperty, activeCampaign, state.agent?.name ?? "");
  const channels = activeCampaign?.channels.length ? activeCampaign.channels : ["instagram", "facebook", "email"];
  templates.forEach((template, index) => {
    // The template count is fixed by `templates`, not by how many proposals
    // survived, so re-previewing an unchanged workspace is idempotent.
    if (index >= 3) return;
    push({
      date: addDays(from, [2, 9, 16][index] ?? 2 + index * 7),
      title: template.title,
      channel: channels[index % channels.length] ?? "instagram",
      caption: template.caption,
      source: "planner template",
      propertyId: activeProperty?.id ?? null,
      campaignId: activeCampaign?.id ?? null,
      assetId: activeCampaign?.assetIds[index] ?? null,
    });
  });

  const counts = new Map<string, number>();
  proposals.forEach((proposal) => counts.set(proposal.source, (counts.get(proposal.source) ?? 0) + 1));
  return {
    proposals,
    sources: Array.from(counts.entries()).map(([label, count]) => ({ label, count })),
    skipped,
  };
}

/** An existing workspace shape the planner needs only the events of. */
export function planSignature(plan: Plan, from: string): string {
  return `${from}|` + plan.proposals.map((proposal) => `${proposal.date}:${proposal.channel}:${proposal.title}`).join(";");
}

/** Events on one date, keyed for the month grid. */
export function eventsByDate(events: CalendarEvent[]): Map<string, CalendarEvent[]> {
  const map = new Map<string, CalendarEvent[]>();
  events.forEach((event) => {
    const list = map.get(event.date) ?? [];
    list.push(event);
    map.set(event.date, list);
  });
  map.forEach((list) => list.sort((a, b) => a.title.localeCompare(b.title)));
  return map;
}

// --------------------------------------------------------------------------- //
// budget arithmetic
// --------------------------------------------------------------------------- //

export type BudgetInput = {
  budget: number | null;
  cpm: number | null;
  ctr: number | null;
  conversionRate: number | null;
  showRate: number | null;
};

export type BudgetResult = {
  impressions: number;
  clicks: number | null;
  leads: number | null;
  appointments: number | null;
  costPerClick: number | null;
  costPerLead: number | null;
};

/**
 * Impressions = budget ÷ CPM × 1,000, then each later stage depends on its own
 * rate. A stage whose rate is missing is `null`, not zero: an unstated CTR is
 * unknown, not "no clicks".
 */
export function computeBudget(input: BudgetInput): BudgetResult | null {
  const { budget, cpm, ctr, conversionRate, showRate } = input;
  if (budget === null || cpm === null || !(cpm > 0) || !(budget >= 0)) return null;
  const impressions = (budget / cpm) * 1000;
  const clicks = ctr === null ? null : impressions * ctr;
  const leads = clicks === null || conversionRate === null ? null : clicks * conversionRate;
  const appointments = leads === null || showRate === null ? null : leads * showRate;
  return {
    impressions,
    clicks,
    leads,
    appointments,
    costPerClick: clicks && clicks > 0 ? budget / clicks : null,
    costPerLead: leads && leads > 0 ? budget / leads : null,
  };
}

// --------------------------------------------------------------------------- //
// evidence coverage
// --------------------------------------------------------------------------- //

export type EvidenceState = "available" | "absent" | "unchecked";

export type Coverage = {
  checks: number;
  answered: number;
  available: number;
  unknown: number;
  answerRate: number;
  evidenceRate: number;
};

/**
 * Two figures, both printed with their equation:
 *   answer rate   = answered ÷ checks
 *   evidence rate = available ÷ answered
 * `unchecked` is counted in `unknown` and enters neither rate, so a source that
 * was never read can never look like an absence of evidence.
 */
export function coverageOf(items: Array<{ state: EvidenceState }>): Coverage {
  const checks = items.length;
  const answered = items.filter((item) => item.state !== "unchecked").length;
  const available = items.filter((item) => item.state === "available").length;
  return {
    checks,
    answered,
    available,
    unknown: checks - answered,
    answerRate: checks ? answered / checks : 0,
    evidenceRate: answered ? available / answered : 0,
  };
}
