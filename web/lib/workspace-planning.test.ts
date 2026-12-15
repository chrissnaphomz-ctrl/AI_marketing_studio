/**
 * Tests for web/lib/workspace-planning.ts — the pure planner and arithmetic
 * behind the Calendar and Insights studios.
 *
 *   cd web && node --test lib/workspace-planning.test.ts
 *
 * Node runs the TypeScript directly (type stripping); no build step and no new
 * dependency. Every case is a real rule from the studios: deterministic
 * proposals, no duplicate of an existing event, unknown vocabulary for a
 * missing rate, and "not checked" excluded from the coverage figures.
 */

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addDays,
  buildPlan,
  computeBudget,
  coverageOf,
  eventsByDate,
  isoOf,
  parseISO,
  PLAN_WINDOW_DAYS,
  propertyFacts,
} from "./workspace-planning.ts";
import type { Campaign, WorkspaceProperty, WorkspaceState } from "./workspace-types.ts";

function property(overrides: Partial<WorkspaceProperty> = {}): WorkspaceProperty {
  return {
    id: "prop-1",
    listingId: null,
    address: "4107 Alder Grove Lane",
    city: "Willow Bend",
    state: "TX",
    price: 689000,
    beds: 4,
    baths: 3,
    sqft: 2780,
    status: "Active",
    description: "",
    features: ["Screened porch", "Kitchen island", "Fenced garden"],
    photos: [],
    openHouse: "2027-01-08T14:00:00Z",
    isDemo: true,
    ...overrides,
  };
}

function campaign(overrides: Partial<Campaign> = {}): Campaign {
  return {
    id: "camp-1",
    name: "Alder Grove — Winter launch",
    agentId: "agent-1",
    propertyId: "prop-1",
    brandKitId: "brand-1",
    objective: "",
    direction: "",
    language: "en",
    channels: ["instagram", "email"],
    duration: 14,
    cta: "Book a private walkthrough",
    brief: {
      message: "A quiet family home open for walkthroughs this month.",
      headline: "",
      sellingPoints: [],
      concept: "",
      schedule: [
        "Day 1 — announcement post and email",
        "Day 3 — print flyer drop",
        "Walkthrough reminder post",
      ],
      requirements: [],
    },
    status: "ready",
    assetIds: ["asset-1", "asset-2"],
    createdAt: "2026-12-01T10:00:00Z",
    updatedAt: "2026-12-01T10:00:00Z",
    isDemo: true,
    ...overrides,
  };
}

function state(overrides: Partial<WorkspaceState> = {}): WorkspaceState {
  return {
    mode: "demo",
    brandKits: [],
    activeBrandKitId: null,
    properties: [property()],
    campaigns: [campaign()],
    assets: [],
    events: [],
    agent: { id: "agent-1", name: "Avery Sandoval", brokerage: "", email: "", phone: "", city: "", state: "" },
    ...overrides,
  };
}

const TODAY = "2026-12-15";

test("date helpers are local-calendar and stable", () => {
  assert.equal(isoOf(parseISO("2026-03-09")), "2026-03-09");
  assert.equal(addDays("2026-12-28", 6), "2027-01-03");
  assert.equal(addDays("2026-12-15", -1), "2026-12-14");
});

test("property facts never print a null as a value", () => {
  assert.equal(propertyFacts(property()), "4 bed · 3 bath · 2,780 sq ft · $689,000");
  assert.equal(propertyFacts(property({ price: null, baths: null })), "4 bed · 2,780 sq ft");
});

test("the plan draws from the campaign schedule, templates and open house", () => {
  const plan = buildPlan({
    state: state(),
    strategy: null,
    activeProperty: property(),
    activeCampaign: campaign(),
    from: TODAY,
  });
  const sources = new Set(plan.proposals.map((proposal) => proposal.source));
  assert.ok(sources.has("campaign schedule"));
  assert.ok(sources.has("planner template"));
  assert.ok(sources.has("property open house"));

  for (const proposal of plan.proposals) {
    assert.match(proposal.date, /^\d{4}-\d{2}-\d{2}$/);
    const day = (parseISO(proposal.date).getTime() - parseISO(TODAY).getTime()) / 86_400_000;
    assert.ok(day >= 0 && day < PLAN_WINDOW_DAYS, `${proposal.date} is inside the 30-day window`);
    assert.ok(proposal.caption.length > 0, "every proposal has a caption");
  }
});

test("the plan is deterministic for an unchanged workspace", () => {
  const args = {
    state: state(),
    strategy: null,
    activeProperty: property(),
    activeCampaign: campaign(),
    from: TODAY,
  };
  const first = buildPlan(args);
  const second = buildPlan(args);
  assert.deepEqual(
    first.proposals.map((proposal) => `${proposal.date}|${proposal.channel}|${proposal.title}`),
    second.proposals.map((proposal) => `${proposal.date}|${proposal.channel}|${proposal.title}`),
  );
  assert.deepEqual(first.sources, second.sources);
});

test("a plan never duplicates an event already on the calendar", () => {
  const planned = buildPlan({
    state: state(),
    strategy: null,
    activeProperty: property(),
    activeCampaign: campaign(),
    from: TODAY,
  });
  const existing = planned.proposals.map((proposal) => ({
    id: `evt-${proposal.key}`,
    title: proposal.title,
    date: proposal.date,
    channel: proposal.channel,
    status: "draft" as const,
    caption: proposal.caption,
    assetId: proposal.assetId,
    propertyId: proposal.propertyId,
    campaignId: proposal.campaignId,
    isDemo: true,
  }));
  const again = buildPlan({
    state: state({ events: existing }),
    strategy: null,
    activeProperty: property(),
    activeCampaign: campaign(),
    from: TODAY,
  });
  assert.equal(again.proposals.length, 0);
  assert.ok(again.skipped > 0);
});

test("a saved strategy's ideas join the plan and keep their channel", () => {
  const plan = buildPlan({
    state: state({ campaigns: [] }),
    strategy: {
      contentIdeas: [{ channel: "LinkedIn", idea: "How to read a disclosure packet", format: "carousel" }],
      weeklyPlan: [{ week: "Week 1", focus: "Fix the profile" }],
    },
    activeProperty: null,
    activeCampaign: null,
    from: TODAY,
  });
  const idea = plan.proposals.find((proposal) => proposal.source === "saved strategy");
  assert.ok(idea, "the idea is proposed");
  assert.equal(idea!.channel, "linkedin");
  assert.match(idea!.caption, /saved strategy/);
  // The strategy's weekly plan is advice, not posts: it must not become events.
  assert.equal(
    plan.proposals.filter((proposal) => /fix the profile/i.test(proposal.title)).length,
    0,
  );
});

test("proposals outside the 30-day window are skipped, not placed", () => {
  const far = campaign({
    brief: {
      message: "",
      headline: "",
      sellingPoints: [],
      concept: "",
      schedule: ["Day 90 — far future"],
      requirements: [],
    },
  });
  const plan = buildPlan({
    state: state({ campaigns: [far] }),
    strategy: null,
    activeProperty: null,
    activeCampaign: far,
    from: TODAY,
  });
  assert.equal(plan.proposals.filter((proposal) => proposal.title === "far future").length, 0);
  assert.ok(plan.skipped >= 1);
});

test("events are grouped per date and sorted by title", () => {
  const map = eventsByDate([
    { id: "b", title: "Beta", date: "2026-12-15", channel: "x", status: "draft", caption: "", assetId: null, propertyId: null, campaignId: null, isDemo: true },
    { id: "a", title: "Alpha", date: "2026-12-15", channel: "x", status: "draft", caption: "", assetId: null, propertyId: null, campaignId: null, isDemo: true },
  ]);
  assert.deepEqual(map.get("2026-12-15")!.map((event) => event.title), ["Alpha", "Beta"]);
});

test("budget arithmetic follows the printed equations", () => {
  const result = computeBudget({ budget: 1500, cpm: 12, ctr: 0.012, conversionRate: 0.03, showRate: 0.6 });
  assert.ok(result);
  assert.equal(result!.impressions, 125000);
  assert.equal(result!.clicks, 1500);
  assert.equal(result!.leads, 45);
  assert.equal(result!.appointments, 27);
  assert.equal(result!.costPerClick, 1);
  assert.ok(Math.abs((result!.costPerLead ?? 0) - 1500 / 45) < 1e-9);
});

test("a missing rate is unknown, not zero", () => {
  const noCtr = computeBudget({ budget: 1000, cpm: 10, ctr: null, conversionRate: 0.03, showRate: 0.6 });
  assert.ok(noCtr);
  assert.equal(noCtr!.impressions, 100000);
  assert.equal(noCtr!.clicks, null);
  assert.equal(noCtr!.leads, null);
  assert.equal(noCtr!.costPerClick, null);

  const zeroCtr = computeBudget({ budget: 1000, cpm: 10, ctr: 0, conversionRate: 0.03, showRate: 0.6 });
  assert.equal(zeroCtr!.clicks, 0);
  assert.equal(zeroCtr!.costPerClick, null, "division by zero clicks yields no figure, not Infinity");
});

test("a zero CPM yields no arithmetic rather than Infinity", () => {
  assert.equal(computeBudget({ budget: 1000, cpm: 0, ctr: 0.01, conversionRate: 0.02, showRate: 0.5 }), null);
  assert.equal(computeBudget({ budget: null, cpm: 10, ctr: 0.01, conversionRate: 0.02, showRate: 0.5 }), null);
});

test("coverage excludes unchecked evidence from both rates", () => {
  const coverage = coverageOf([
    { state: "available" },
    { state: "absent" },
    { state: "unchecked" },
    { state: "unchecked" },
  ]);
  assert.equal(coverage.checks, 4);
  assert.equal(coverage.answered, 2);
  assert.equal(coverage.available, 1);
  assert.equal(coverage.unknown, 2);
  assert.equal(coverage.answerRate, 0.5);
  assert.equal(coverage.evidenceRate, 0.5);

  const allUnknown = coverageOf([{ state: "unchecked" }, { state: "unchecked" }]);
  assert.equal(allUnknown.answerRate, 0);
  assert.equal(allUnknown.evidenceRate, 0, "no division by zero");
  assert.equal(allUnknown.unknown, 2);
});
