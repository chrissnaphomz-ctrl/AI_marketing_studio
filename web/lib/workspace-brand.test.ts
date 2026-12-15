/**
 * Tests for the brand/agent studio helpers, in node's built-in runner.
 *
 * Run with `node --experimental-strip-types lib/workspace-brand.test.ts` (the
 * repo has no test dependency and this adds none). Node strips the type
 * annotations; the module under test imports nothing at runtime beyond types.
 *
 * The cases worth protecting:
 *   - `null` never renders as zero, and an unanswered source is "unknown".
 *   - a namesake answer is "ambiguous", not "not found".
 *   - the nine-tile proposal is deterministic and never invents a listing.
 *   - captions for closed sales stay prompts unless the portfolio matched.
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  buildProposal,
  captionsCsv,
  contrastRatio,
  normaliseHex,
  presenceRows,
  readableOn,
} from "./workspace-brand.ts";

const kit = {
  agentName: "Jamie Example",
  tagline: "Plain answers.",
  phone: "555-0100",
  email: "jamie@example.test",
};

const properties = [
  { id: "p1", address: "1 Alder Way", city: "Willow Bend", openHouse: "2026-12-20T14:00:00Z" },
  { id: "p2", address: "2 Juniper Row", city: "Willow Bend", openHouse: null },
];

const baseSocial = {
  website: null,
  instagramHandle: null,
  tiktokHandle: null,
  facebookUrl: null,
  linkedinUrl: null,
  activeAdCount: null as number | null,
  failures: [] as Array<{ source: string; reason: string }>,
  notes: {} as Record<string, string>,
};

test("an unchecked source is unknown, never absent", () => {
  const rows = presenceRows(baseSocial);
  assert.ok(rows);
  assert.equal(rows.length, 6);
  assert.ok(rows.every((row) => row.status === "unknown"));
  assert.ok(rows.every((row) => row.value === null));
});

test("no presence record at all yields null, not a row of absences", () => {
  assert.equal(presenceRows(null), null);
  assert.equal(presenceRows(undefined), null);
});

test("checked-and-zero ads are found; a note keeps a handle distinct", () => {
  const rows = presenceRows({
    ...baseSocial,
    activeAdCount: 0,
    instagramHandle: "jamie",
    notes: { instagram: "Couldn't check" },
  });
  assert.ok(rows);
  const ads = rows.find((row) => row.key === "ads");
  const instagram = rows.find((row) => row.key === "instagram");
  assert.equal(ads?.status, "found");
  assert.equal(ads?.value, "0 active ads");
  assert.equal(instagram?.status, "found");
  assert.equal(instagram?.value, "@jamie");
  assert.equal(instagram?.note, "Couldn't check");
});

test("a namesake answer is ambiguous; a positive absence is absent", () => {
  const rows = presenceRows({
    ...baseSocial,
    notes: {
      linkedin: "Not confirmed — same-named accounts exist",
      facebook: "Not found",
    },
    failures: [{ source: "tiktok", reason: "timeout" }],
  });
  assert.ok(rows);
  assert.equal(rows.find((row) => row.key === "linkedin")?.status, "ambiguous");
  assert.equal(rows.find((row) => row.key === "facebook")?.status, "absent");
  assert.equal(rows.find((row) => row.key === "tiktok")?.status, "unknown");
  assert.equal(rows.find((row) => row.key === "tiktok")?.note, "Couldn't check");
});

test("the nine-post proposal is deterministic", () => {
  const first = buildProposal(kit, properties, true);
  const second = buildProposal(kit, properties, true);
  assert.deepEqual(first, second);
  assert.equal(first.length, 9);
  assert.deepEqual(new Set(first.map((post) => post.theme)).size, 9);
});

test("a listing tile only names a property that exists", () => {
  const withProps = buildProposal(kit, properties, true);
  const without = buildProposal(kit, [], true);
  const justListedWith = withProps.find((post) => post.theme === "Just listed");
  const justListedWithout = without.find((post) => post.theme === "Just listed");
  // Tile 2 draws the second saved property (index modulo), so the address it
  // names must be one that actually exists -- never an invented one.
  assert.ok(justListedWith?.caption.includes("Juniper Row"));
  assert.equal(justListedWith?.propertyId, "p2");
  assert.ok(justListedWithout?.caption.startsWith("A new listing goes here"));
  assert.equal(justListedWithout?.propertyId, null);
});

test("closed-sale copy is a claim only when the portfolio matched", () => {
  const matched = buildProposal(kit, properties, true).find((post) => post.theme === "Closed sale");
  const unmatched = buildProposal(kit, properties, false).find((post) => post.theme === "Closed sale");
  assert.ok(matched?.caption.startsWith("A recent closing"));
  assert.ok(unmatched?.caption.startsWith("Closed-sale tile."));
  assert.ok(unmatched?.caption.includes("could not be matched"));
});

test("captions export is quoted CSV in order", () => {
  const posts = buildProposal(kit, properties, true);
  const csv = captionsCsv(posts);
  const lines = csv.split("\r\n");
  assert.equal(lines.length, posts.length + 1);
  assert.ok(lines[0].startsWith('"position","theme"'));
  assert.ok(lines[1].startsWith('"1","Introduction"'));
});

test("colour helpers keep text readable and 3-digit hex normalised", () => {
  assert.equal(normaliseHex("#abc"), "#aabbcc");
  assert.equal(readableOn("#ffffff"), "#222521");
  assert.equal(readableOn("#111111"), "#ffffff");
  const ratio = contrastRatio("#ffffff", "#000000");
  assert.equal(ratio, 21);
  assert.equal(contrastRatio("not-a-colour", "#fff"), null);
});
