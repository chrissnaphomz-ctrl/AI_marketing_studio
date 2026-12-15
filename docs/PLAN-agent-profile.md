# Plan — Agent profile: identify the agent on the MLS, then find their online presence

Status: **built 2026-12-15.** `api/agent.py`, `api/monid.py` and
`api/social.py` exist, the five `/api/agents/*` routes are live, and the
`/profile` page is in use. This document is kept as the design record; where a
detail below disagrees with the code, the code is current and the disagreement is
noted in place.

Originally written 2026-12-15 against the live code in `api/`, `web/` and the
reference implementation in `../leadscan-re/leadscan-re/`.

---

## 1. What this builds, and what it does not

The agent using the Studio enters their name (plus an optional ZIP and brokerage).
The Studio:

1. **Finds their MLS identity** — a v3 agent-name search returns ranked
   candidates, and the agent picks themselves. Never auto-picked.
2. **Pulls their MLS portfolio** — closed sales by MLS code / email / phone,
   with counts, medians, price range and recent closings.
3. **Finds their online presence** through Monid — website, LinkedIn, Instagram,
   TikTok, Facebook page, live Meta ads, follower counts and posting cadence.
4. **Feeds that into the marketing output** — byline, reel footer, service area,
   and a "where to post" hint on the reel tab.

**API scope: v3 for the resolver, v2 for the sold record.** Those are not
interchangeable, and the split is forced by the docs rather than chosen (§3):

- `listing_agent_name` exists **only on v3**. The v2 schema has no agent-name
  filter at all.
- `sold_date_min` / `sold_date_max` are **explicitly unsupported on v3** — the
  error catalog lists them under `UNSUPPORTED_FILTER`: *"not yet indexed on the
  MLS side — use public-record fields"*. v2 documents them and works.

So the resolver is v3 and the portfolio is v2. Both are live in the same feature,
and §3.1 records exactly which endpoint answers which question so no future
reader re-litigates it.

**One prerequisite to clear before anything is built:** v3 is not generally
available. Its docs say *"Reach out to lukas@realestateapi.com for early
access."* If your key does not have it, `/v3/MLSSearch` returns `403
MLS_PLAN_REQUIRED` or `AUTH_SCOPE_UNAUTHORIZED` (§3.2) — not a validation error.
§12 step 0 is a single call that answers this.

**Explicitly out of scope for this iteration** (see §15): licence capture (the
MLS has no such field — §14), per-user auth / multi-tenant profiles, the
Snaphomz-style public "Agents" directory, PDF reports, emailing profiles, Ahrefs
domain authority.

One thing to be clear about up front, because it is not what the brief assumed:
**the MLS feed does not carry a licence number.** The reference repo gets it
only from a human typing it into a manual "extras" form
(`src/app/api/prospector/profile/extras/route.ts:17`), and its own plan says MLS
codes "do not correspond to licence numbers"
(`docs/plans/agent-profile.md:99-102`). §14 lists the options.

---

## 2. What the reference repo actually provides

`leadscan-re` is a Cloudflare Worker + React prospecting tool. The relevant code
is **not** a "Monid social lookup" one-liner — it is an online-presence *audit*
composed of ~8 paid Monid endpoints plus two direct API calls.

| File | Lines | What it is | Portable? |
| --- | --- | --- | --- |
| `src/lib/profile/mls-name-search.ts` | 341 | `searchAgentsByName(name, {zip, brokerage})` → `MlsAgentMatch[]`. Import-free, **v3 end to end** — `field_sections`, `warnings[].matches`, `listing_agent_name`, all correct for v3 (§3.3). | **Yes — this is the resolver, and it is the single most valuable file.** It is exactly the version this plan needs for the name half. |
| `src/lib/profile/mls.ts` | 740 | `fetchAgentSales()` — sold records per side, email→mls_code→phone key fallback, count mode, dedupe, watermark strip. One `import type`. **v2.** | Yes, minus `summary: true` and the disabled co-agent pass |
| `src/lib/profile/analytics.ts` | 181 | `computeStats`, medians, price range, DOM. One `import type`. | Yes, unchanged |
| `src/lib/monid.ts` | 89 | Monid transport: `POST /v1/run`, 202+poll, 402→wallet-empty, paid-call log. | Yes |
| `src/lib/social.ts` | 470 | The presence recipe on top of Monid: website scrape, IG/TikTok/FB/LinkedIn/ads. | Mostly — rewrite its `node:dns` SSRF guard with `socket.getaddrinfo`, and keep all of it server-side |
| `src/lib/profile/seo-analysis.ts` | 219 | Orchestrator; also calls Maps, PageSpeed, Ahrefs. | No — too much extra spend |
| `src/lib/profile/resolve.ts` | 175 | Merge D1 past-scan + live MLS candidates. | No — D1 dependency |
| `src/lib/profile/snapshot.ts` | 115 | 7-day cache, `profileKey()`. | Shape yes, storage no |

The frontend flow is worth copying conceptually
(`frontend/src/pages/Profile.tsx`, 569 lines):
`Find → candidates (nothing auto-selected) → Confirm → Generate`.

The reference repo's version split is the same one this plan needs: its
`mls-name-search.ts` speaks v3 and its `mls.ts` speaks v2, and that is correct
against the vendor docs — **not** an inconsistency to fix while porting.

---

## 3. Verified vendor facts

Two sources, and it matters which says what:

- **v2** — this repo's own captured OpenAPI (`claude/context/mls_search.md`) plus
  real captured responses in `image_test/`. First-party, versioned with the code.
- **v3** — fetched from `developer.realestateapi.com` on 2026-12-15. Not captured
  in this repo, so every v3 claim below carries its URL.

### 3.1 The split: name search is v3-only, sold dates are v2-only

This is the single most load-bearing fact in the plan.

> **`listing_agent_name` / `selling_agent_name` / `colisting_agent_name` /
> `coselling_agent_name` exist only on `/v3/MLSSearch`.** On v2, `grep -c
> "agent_name"` over the captured schema returns **0** — the only name filters
> are `listing_office_name` and `selling_office_name`, i.e. offices, not people.

> **`sold_date_min` / `sold_date_max` are unsupported on v3.** The v3 error
> catalog lists them by name under `UNSUPPORTED_FILTER`: *"Other examples:
> `sold_price`/`sold_date_*` (not yet indexed on the MLS side — use public-record
> fields)"*.
> <https://developer.realestateapi.com/reference/troubleshooting-errors-with-agents>

The v3 body schema nonetheless **lists** `sold`, `sold_date_min`, `sold_date_max`
and `sold_price_min/max`, and there are `sold_derived` / `sold_price_derived`
boolean flags in the same schema
(<https://developer.realestateapi.com/reference/mls-search-api-v3>). So the
vendor's own schema page and error page disagree. **The error page wins for
planning purposes** — it describes runtime behaviour, and it is unambiguous about
the outcome (`400 UNSUPPORTED_FILTER`).

Consequence, and it is not negotiable in this iteration:

| Question | Endpoint |
| --- | --- |
| Who is this agent? (name → candidates) | **`/v3/MLSSearch`** |
| What has this agent sold? | **`/v2/MLSSearch`** |

v2's `sold_date_min`/`sold_date_max` are documented and in use in production
today (this repo's own `docs/`, and `leadscan-re`'s shipped sold-record path), so
the portfolio half stays exactly where it works.

### 3.2 Two v3 prerequisites to check before writing any code

**(a) v3 requires early access.** The endpoint's own page says: *"Reach out to
lukas@realestateapi.com for early access."* If your key lacks it, the failure is
an auth/plan error, not a validation error:

| Code | Status | Meaning |
| --- | --- | --- |
| `MLS_PLAN_REQUIRED` | 403 | no active MLS subscription or MLS add-on |
| `AUTH_SCOPE_UNAUTHORIZED` | 403 | the key does not carry MLS scope |
| `MLS_SUBSCRIPTION_INACTIVE` | 402 | MLS plan existed, billing lapsed |
| `WALLET_INSUFFICIENT_BALANCE` | 402 | pay-as-you-go balance too low |

**This is the go/no-go for the whole feature**, which is why §12 step 0 spends one
`count: true` v3 call before anything else is built.

**(b) v3 is stricter than v2 on request shape.** Three behaviours to design
around, all from the error catalog:

- **Unknown fields are rejected**, with a suggestion: `"has_ho" is not allowed
  (did you mean "has_hoa"?)`. So a stray v2 parameter sent to v3 is a hard 400 —
  this is the concrete reason §3.3's port table exists.
- **`*_agent_name` requires a first and last name.** A single token is a 400:
  *"agent name must include at least a first and last name (e.g. 'John Smith')"*.
  Validate in the request model, not by round-tripping.
- **Zero results is a 200 with `recordCount: 0`**, not an error — *"Your search
  returned 0 matches — the filters may be too restrictive."* And `WRONG_ROLE`
  (400) fires when the value exists under a different role, e.g. you searched
  `listing_agent_email` but it is on `selling_agent_email`.

### 3.3 Things in `leadscan-re` that only work on one version

`leadscan-re` mixes both versions, sometimes in the same feature. Its
`mls-name-search.ts` is **v3** (it sends `field_sections`, reads
`warnings[].matches`, uses `listing_agent_name`), while its `mls.ts` is **v2**
(`sold: true`, `summary: true`, `sold_date_min`). That split is correct against
the docs and is the same split this plan adopts — but it means neither file can
be ported wholesale into the other's job.

| Behaviour | Version | Transfer? |
| --- | --- | --- |
| `field_sections: ['listingAgent', …]` (max 5 sections) | v3 | Yes — to the resolver |
| `warnings[].matches` as the candidate list | v3 | Yes — to the resolver |
| `listing_agent_name` | v3 | Yes |
| `summary: true` | v2 | Yes — to the portfolio |
| `exclude: [{listing_property_type: "RENTAL"}]` | v2 | Yes — to the portfolio |
| `sold: true` | v2 | Only as a deprecated alias — v2's own docs say *"Please use `sold_date_min`/`sold_date_max` instead"* (`mls_search.md:249-251`) |
| `sold_date_min` | **v2 only** | Yes — to the portfolio, **never** to the resolver |
| `count: true` → `resultCount` | v2 | Yes. v3 uses **`recordCount`** — do not hardcode one name |

### 3.4 What v2 gives us, confirmed against real captures

A v2 `MLSSearch` response row carries the full agent object on **both** sides,
with no extra call:

```json
"listingAgent": {
  "email": "meg@moreland.com", "firstName": "Meg", "fullName": "Meg Alley",
  "lastName": "Alley", "mlsAgentId": "ATS::13973097",
  "mlsCode": "629511", "phone": "(512) 234-1333"
}
```

Verified from `image_test/01_mls_search.json` (`row.listingAgent`, and the same
shape under `row.sellingAgent`), and matching the documented schema at
`claude/context/mls_search.md:968-1080`. Note `mlsAgentId` and `mlsCode` are
**different fields** — `ATS::13973097` vs `629511` — and the row carries both.

The response envelope, measured from a real v2 capture, not assumed:

| Field | Meaning | Observed |
| --- | --- | --- |
| `resultCount` | total matches for the query | `41` |
| `recordCount` | rows in *this* page | `10` |
| `resultIndex` | cursor for the next page | `10` |
| `statusCode` / `statusMessage` | the real result — HTTP 200 is not success | `200` / `"Success"` |

**v2 count mode returns `resultCount`; v3 returns `recordCount`.** That closes the
reference repo's open question (`docs/plans/agent-profile.md:342-344`) for v2
without spending a call, and names the field to expect once the resolver moves to
v3.

### 3.5 v2 parameters the portfolio uses

All verified present in `claude/context/mls_search.md`:

| Param | Line | Why we need it |
| --- | --- | --- |
| `zip` | 165 | "a specific zip code **or an array of zip codes**" |
| `city` + `state` | 157/161 | `city` is documented as *"required dependency is `state`"*; `state` is **2-char, ALL CAPS** |
| `status` | 288 | filter by status |
| `size` | 59 | **1-250** per page in record mode |
| `resultIndex` | 62 | pagination cursor, echoed in the response |
| `count` | 53 | count-only mode; returns `resultCount` |
| `exclude` | 525 | *"currently only works with `listing_property_type`… e.g. `{exclude: [{listing_property_type: "RENTAL"}]}`"* — exactly the lease-exclusion we need |
| `listing_property_type` | 209 | enum includes `RESIDENTIAL_LEASE`, `RENTAL`, `COMMERCIAL_FOR_LEASE` |
| `sold` | 249 | **marked "Please use `sold_date_min`/`sold_date_max` instead"** |
| `sold_date_min` / `_max` | 510/515 | the supported way to scope closed sales |
| `listing_office_name` | 320 | **the only name filter v2 has** — a brokerage hint for ranking, not identity |
| `*_agent_email` / `_mls_code` / `_phone` | 292-318 | the sold-record and portfolio fetches |

Two v2 details worth stating because they cost real debugging time elsewhere:

- `size` max is **250**, not 50. A wider page means fewer calls for the same
  coverage — take it.
- `exclude` supports **only** `listing_property_type`. Do not assume it can
  filter a lease by `property_sub_type`.

### 3.6 v3 contract — verified live, 2026-12-15

Measured against the real key, not read from docs. **This section overrides the
vendor pages wherever they disagree.** Raw captures: `/tmp/v3_count_probe.json`,
`/tmp/v3_rows_sample.json` (regenerate with the snippets in §12 step 0).

**Step 0 is cleared: v3 is enabled on this key.**

```
POST /v3/MLSSearch
{"address":"Austin, TX","listing_agent_name":"Kristie Bryant","count":true}
→ HTTP 200, statusCode 200, "Success", resultCount 133
```

**Envelope** — identical key set on count and record mode:

```
input, data, live, recordCount, requestExecutionTimeMS,
resultCount, resultIndex, statusCode, statusMessage, warnings
```

`count: true` → `recordCount: 0`, `resultCount` carries the total. Record mode →
`recordCount` is the rows in this page, `resultCount` the true total.

**Agent object shape — v3 is NOT v2, and the difference is a silent break:**

```json
"listingAgent": {
  "firstName": "Kristie", "lastName": "Bryant",
  "mlsCode": "672199", "name": "Kristie Bryant",
  "emails": ["kristie@bestofaustinliving.com", "kristieleebryant@gmail.com"],
  "nameVariants": ["Kristie Bryant", "Kristie@BestOfAustinLiving.com"],
  "phones": ["5129949206"]
}
```

| v2 had | v3 has | Consequence |
| --- | --- | --- |
| `email` (scalar) | **`emails[]`** | reading `.email` yields `None`, no error |
| `phone` (scalar) | **`phones[]`** | same |
| `fullName` | **`name`** | same |
| `mlsAgentId` (`"ATS::13973097"`) | **absent entirely** | see below |
| — | **`nameVariants[]`** | new; the right field for voice matching |

**`mlsAgentId` does not exist in v3.** Verified: the string appears nowhere in a
real row. Our own v2 `normalize()` used to discard it; on v3 there is nothing to
discard, so **`mlsCode` is the only agent identity key available**. Identity
merge, dedupe and cache keys all key on `mlsCode` + board.

Offices match the same pattern — `mlsCode`, `name`, `emails[]`, `phones[]`,
`nameVariants[]`, `url` (often `null`).

**`warnings[].matches` is the candidate list, confirmed.** A real block for
"Kristie Bryant" contains 12+ entries including *deliberate near-misses*:
`Kristin Bryan Bell`, `KRISTIN BRYAN PIERCE`, `Kristin Lee Bryan`,
`Christie Bryant` — plus the real person three times across boards:

```json
{"field": "listing_agent_name",
 "matches": [{"agentName": "Kristie Bryant", "listingCount": 159,
              "mlsBoardCode": "txaustin", "mlsBoardName": "Austin",
              "mlsCode": "672199"}, …]}
```

Note it already merges per board — one person appears once per board, so
`codeCore()` merging is still required. And `listingCount` here (159) is that
board's count, not the envelope's `resultCount` (133) — they measure different
things; do not compare them.

**Location is NOT mandatory — the rules I was given are wrong on this one.**
Measured:

| Query | Result |
| --- | --- |
| `{listing_agent_name, count:true}` — **no address** | HTTP 200, `resultCount: 1261` |
| `{listing_agent_name, address:"Austin, TX", count:true}` | HTTP 200, `resultCount: 133` |
| `{listing_agent_mls_code:"672199", count:true}` — no address | HTTP 200, `resultCount: 164` |
| `{address, listing_agent_name:"Bryant"}` — one token | **HTTP 400** `agent name must include at least a first and last name` |

So: a bare first + last name **works** and returns nationwide fuzzy matches; the
address **narrows** it. That means location is an optional *scoper and ranker*,
not a prerequisite — better than the plan originally assumed, and it removes the
"no agent by that name in your area" failure mode entirely. The one genuinely
fatal input is a single-token name.

**Other rules from the same report, corroborated or pending:**

| Rule | Status |
| --- | --- |
| `radius` + a name filter → 400 | not re-probed; **do not use `radius` with a name** |
| the 400's "exists under: selling_agent_name" hint is a dead end | consistent with the WRONG_ROLE docs; **do not follow it** |
| prefer `*_agent_mls_code` over a name | confirmed: works, and without an address |
| page with `resultIndex`, `resultCount` is the true total | confirmed by the envelope |
| a 400 can mean "no results", pass it through verbatim | confirmed: the single-token 400 is a validation answer, not an outage |

### 3.7 Monid — <https://monid.ai/docs/api/overview>

Monid is a **broker**, not a data source. There is no "get this person's social
profiles" endpoint; you pick a vendor endpoint and it dispatches, billing from
one prepaid wallet. Every social number therefore comes from an Apify actor or a
context.dev call chosen by us.

**Transport**

- Base `https://api.monid.ai`, `Authorization: Bearer monid_live_…`, JSON.
  With an API key the workspace is bound to the key — no `x-workspace-id` header.
- Three verbs, and **only the third is billed**: `POST /v1/discover` /
  `/v1/discover/endpoints` (free), `POST /v1/inspect` (free), `POST /v1/run`
  (billed). <https://monid.ai/docs/api/overview>
- `POST /v1/run {provider, endpoint, input}` → `200` with `output` (sync
  providers, e.g. PDL) or `202` with `runId` (async, e.g. Apify); then
  `GET /v1/runs/:runId`. Terminal set:
  `COMPLETED | FAILED | BLOCKED | STOPPED | TIMED_OUT`.
- The **two status indicators are independent** and conflating them is the main
  integration trap: `status: "COMPLETED"` with `providerResponse.httpStatus: 404`
  is a normal "no data" and is **not charged**; `status: "FAILED"` is a Monid
  infrastructure fault. A provider-side `402` is surfaced as **`502`** with a
  full run body, also uncharged.
- `402` from `/v1/run` is **always about your wallet** (`WALLET_INSUFFICIENT_FUNDS`).
  Separately, a workspace control can reject a run as `200` with
  `status: "BLOCKED"` — check for that too or a balance block is swallowed.
- `GET /v1/wallet/balance` returns `{balance, held, topup}`; **`balance` is
  already net of `held`**. `503 WALLET_NOT_ACTIVE` is not out-of-funds.

**`/v1/inspect` is the pre-spend price check**, and it is free:

```json
{ "provider": "apify", "endpoint": "/apify/instagram-profile-scraper" }
```

returns `input.{pathParams,queryParams,body}` as JSON Schema — **the literal
shape `/v1/run`'s `input` takes** — plus `price`, `notes`, and
`metrics.runTimeMs.{p50,p95}`. Use it to size the poll deadline instead of
hardcoding one. <https://monid.ai/docs/api/inspect>

Endpoints the reference repo uses, all present in the live catalog:
`apify /apify/instagram-profile-scraper`,
`apify /apidojo/tiktok-profile-scraper`, `apify /apify/facebook-pages-scraper`,
`apify /curious_coder/facebook-ads-library-scraper`,
`apify /harvestapi/linkedin-profile-search-by-name` ($0.0080/result),
`context.dev /web/search`, `context.dev /web/scrape/html`.

Two things the reference's client gets wrong that ours must not:

- It **loses the run record on a non-2xx**. `urllib` raises `HTTPError` for
  `4xx`/`5xx`, and a sync run can return `404`/`408`/`429`/`500`/`502` **with a
  full run body**. Read and parse the body off the exception, or you cannot tell
  a provider 404 (free) from a Monid outage (retryable).
- It reads `body.get("error")` for some failures but Monid's error envelope is
  `{code, message, errorCode}`. Branch on `errorCode`.

Monid also brokers people/company enrichment (Apollo, PDL, akta) and
Homes.com/Zillow data — the plausible route to a licence number (§14).

---

## 4. The decision: port into Python, do not call the reference repo

Four options were weighed.

| Option | Verdict |
| --- | --- |
| **A — port the MLS clients' logic into `api/` as Python, against the endpoint each one actually speaks** | **Chosen.** |
| B — Studio API calls the leadscan Worker over HTTP | **No.** That Worker's route table (`src/worker.ts:49-70`) has **no authentication at all** — `requireRep` was deliberately deleted and `src/lib/rep-auth.ts` no longer exists. Exposing an agent-PII + paid-spend API on a public hostname is a non-starter. It also drags in D1 state, ZIP-scan cohorts, Ahrefs and Cloudflare bindings. |
| C — shared database | **Impossible.** Studio is a local SQLite file; leadscan is Cloudflare D1. |
| D — merge the repos | Out of scope and would put a Worker and a FastAPI service in one tree. |

Supporting facts for A:

- The two repos **already share one RealEstateAPI key** (compared by hash, not
  printed: the value in `AI_marketing_studio/.env` `REAPI_KEY` is identical to
  `leadscan-re/.env.local` `REALESTATE_API_KEY`). No new MLS credential — and the
  v3 early-access entitlement, if it exists, is already on that key.
- `mls-name-search.ts` has **no imports at all**, `analytics.ts` and `mls.ts` each
  need only an `import type` from `types.ts`, and `monid.ts` needs only what
  `urllib` gives us — so the port is a straight rewrite, not an integration.
- `api/` already has the exact idioms these need: stdlib `urllib` transport,
  one `RuntimeError` subclass per module, env reads only in `config.py`, and the
  `jobs` table + `GET /api/jobs/{id}` pattern for slow work (reel renders take
  22-24 s; a Monid presence run takes 30-90 s).

What transfers, file by file:

| Source | Transfers | Does not transfer |
| --- | --- | --- |
| `profile/mls-name-search.ts` | **the whole resolver**: `listing_agent_name` ×2 sides, `field_sections`, `warnings[].matches` → candidates, `codeCore`, `nameScore`, `brokerageScore`, `editDistance`, merge-same-brokerage | the `REAPI_BASE_URL` fallback (keep it, but point at v3) and its `zip`-as-filter assumption, already corrected in-file to a ranking hint |
| `profile/mls.ts` | the sold-record recipe: key fallback order, `exclude` leases, `sold_date_min` scoping, cross-board dedupe on `public.propertyId` + close date, watermark strip, the call budget | `summary: true` and `sold: true` (v2 accepts both but its own docs deprecate `sold`), the co-agent pass (already disabled upstream) |
| `profile/analytics.ts` | all of it — pure arithmetic over `SoldRecord[]` | — |
| `monid.ts` | the transport, 402 handling, paid-call log | — |
| `social.ts` | the presence recipe | — |

The port is roughly 750 lines of new Python across three modules, two new
SQLite tables, and six routes. Unlike a from-scratch build, the resolver is a
faithful translation of a file that has already been debugged against live MLS
data — which is the main reason to port rather than redesign.

---

## 5. Data model

Two new tables in `store.py`'s `SCHEMA` string. Adding **tables** is safe —
`CREATE TABLE IF NOT EXISTS` runs on every boot (`store.py:93`). Adding a
*column* to an existing table would not be, so nothing existing is altered.

```sql
-- The candidate list the v3 name search returned, so "confirm" never re-spends
-- and the client cannot hand the server an identity it never offered.
CREATE TABLE IF NOT EXISTS agent_searches (
    id          TEXT PRIMARY KEY,
    query       TEXT NOT NULL,     -- JSON {name, zip, brokerage}
    candidates  TEXT NOT NULL,     -- JSON list, in rank order
    mls_error   TEXT,              -- set when the live search degraded
    created_at  REAL NOT NULL
);

-- One row per agent ever confirmed. `is_current` marks the Studio's active
-- profile: this deployment has no users, so exactly one row should be 1.
CREATE TABLE IF NOT EXISTS agents (
    id                 TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    email              TEXT,
    phone              TEXT,
    mls_code           TEXT,
    mls_codes          TEXT,       -- JSON list, every board code
    brokerage          TEXT,
    city               TEXT,
    state              TEXT,
    zip                TEXT,
    boards             TEXT,       -- JSON list
    listing_side_count INTEGER,
    buyer_side_count   INTEGER,
    is_current         INTEGER NOT NULL DEFAULT 0,
    mls                TEXT,       -- JSON portfolio snapshot
    social             TEXT,       -- JSON presence snapshot
    mls_fetched_at     REAL,
    social_fetched_at  REAL,
    mls_error          TEXT,
    social_error       TEXT,
    created_at         REAL NOT NULL,
    updated_at         REAL NOT NULL
);
```

Why one table and not three: `listings` already does exactly this — queryable
flat columns plus a JSON `payload` (`store.py:22-28`). Snapshot freshness lives
as two timestamps because the two halves refresh independently and fail
independently.

`is_current` rather than a `'current'` sentinel id: confirming a second agent
demotes the first instead of overwriting it, so "try another" is non-destructive.
Store functions, all module-level, matching the existing style:

```
save_search(id, query, candidates, mls_error) -> None
get_search(id) -> dict | None
list_current_agent() -> dict | None
upsert_agent(agent_id, identity, *, is_current) -> None
set_agent_mls(agent_id, payload, error) -> None
set_agent_social(agent_id, payload, error) -> None
clear_agents() -> None
```

Built names differ in one place: the read is `current_agent()`, and `get_agent(id)`
was added for the enrich route, which needs the row by id rather than by
`is_current`. Also built and unplanned: `CREATE INDEX agents_current ON
agents(is_current)`, and `save_search()` prunes searches older than 24 hours on
every write, so the "expired" wording in the 404 is literal.

---

## 6. The flow

```
/profile  (new page)
  │
  ├─ name [+ ZIP] [+ brokerage]  ──POST /api/agents/search──▶
  │      backend, v3:
  │        listing_agent_name: "<name>"  ×2  (listing side + selling side,
  │        in parallel), each with field_sections
  │        ['listingAgent','listingOffice','address'] / ['sellingAgent', …]
  │        candidates come from warnings[].matches (AMBIGUOUS_IDENTITY),
  │        falling back to scanning data[] when there is only one agent
  │      ◀── { searchId, candidates[], mlsError }   (mlsError names a side
  │           that failed; a v3 refusal is a 422 instead — see §8.0)
  │
  ├─ candidate picker — NOTHING preselected. The "unprofileable candidates
  │      greyed" part was not built: every candidate renders selectable, and
  │      none is hidden.
  │      ──POST /api/agents/confirm {searchId, index}──▶  persists is_current=1
  │      ◀── { agentId, agent{…} }
  │
  ├─ ──POST /api/agents/{id}/enrich {sources:["mls","social"]}──▶ { jobId }
  │      one background job: portfolio first (v2, ≈5 s), then Monid (≈30-90 s)
  │      writes each half to the DB the moment it completes
  │      ──GET /api/jobs/{jobId}──▶ {stage, progress} polled at 3 s
  │
  └─ profile view: identity · MLS portfolio · online presence · Refresh · Start over
```

Why one job rather than two buttons: the *user* concept is "enrich my profile".
Why the halves still write independently: a Monid failure must not throw away a
successful MLS pull, and the UI must be able to say *which* half is stale. So the
job ends `done` with `socialError` populated, not `failed`.

If **both** halves fail the job ends `failed` with a combined error.

---

## 7. Backend modules and routes

### New modules (`api/`)

| File | ≈ lines | Contents |
| --- | --- | --- |
| `monid.py` | 150 | `MonidError`, `MonidFundsError`; `run(provider, endpoint, input, *, idempotency_key, max_wait_s)`; `inspect(provider, endpoint)` for the free price/schema check; paid-call log |
| `agent.py` | 300 | `AgentError`; `search_by_name()` (v3 name search), `portfolio()` (v2 sold fetch) |
| `social.py` | 300 | `presence(identity)` — website, LinkedIn, IG, TikTok, FB, ads; `discover_handles()` as the single swappable seam (§8.3); direct-fetch + SSRF helpers |

Built sizes came out larger: `agent.py` about 1,100 lines, `social.py` about
1,330, `monid.py` about 410 — the estimate did not budget for the presence
heuristics or the portfolio warning and budget bookkeeping. There is no
`normalize_candidate()`: normalisation lives inline in `search_by_name()`, and no
separate pass was needed.

Wire-up is the existing single import line at `app.py:20`:

```python
from . import agent, config, gateway, mls, monid, social, store, video
```

Conventions to match, all already established in this repo:

- **Synchronous.** No `async def`, no `await`, no `asyncio` anywhere in `api/`.
- **Transport** = stdlib `urllib.request`, one hand-rolled request per module,
  explicit timeout. No httpx, no requests.
- **Errors** = one `RuntimeError` subclass per module, caught at the route
  boundary and re-raised as `HTTPException` with a meaningful status: `404`
  missing record, `422` unusable input, `502` upstream provider failure.
- **No logging.** The only failure trace is `traceback.print_exc()` inside a job
  runner followed by `store.update_job(job_id, "failed", error=str(exc)[:500])`.
- **Env vars are read only in `config.py`.** A Monid key becomes
  `MONID_KEY_VAR = "MONID_API_KEY"` plus `def monid_key()` mirroring
  `mls_key()` / `gateway_key()` (`config.py:58-67`).
- **Responses** are plain `dict`, annotated `-> dict`, camelCase, shaped by small
  `*_payload()` helpers.

### Routes (all in `app.py`, bare decorators, no routers)

| Method | Path | Body / query | Returns |
| --- | --- | --- | --- |
| `POST` | `/api/agents/search` | `{name, zip?, brokerage?}` | `{searchId, candidates[], mlsError}` — `mlsError` names a side of the deal that failed; a v3 400 is raised as a `422` instead |
| `POST` | `/api/agents/confirm` | `{searchId, index}` | `{agentId, agent{…}}` |
| `GET` | `/api/agents/current` | — | `{agent: AgentPayload \| null}` |
| `POST` | `/api/agents/{id}/enrich` | `{sources: ["mls","social"]}` | `{jobId, status}` |
| `DELETE` | `/api/agents/current` | — | `{ok: true}` |

`AgentPayload` (camelCase, shaped by `agent_payload()`):

```jsonc
{
  "id": "…", "name": "Meg Alley", "brokerage": "Moreland Properties",
  "email": "meg@moreland.com", "phone": "(512) 234-1333",
  "mlsCode": "629511", "mlsCodes": ["629511"], "boards": ["ACTRIS"],
  "city": "Austin", "state": "TX", "zip": "78704",
  "listingSideCount": 210, "buyerSideCount": 84,
  "portfolio": { /* §8.1 */ } | null,
  "social":    { /* §8.2 */ } | null,
  "mlsFetchedAt": 1765…, "socialFetchedAt": 1765…,
  "mlsError": null, "socialError": "Monid wallet has insufficient funds",
  "isCurrent": true
}
```

### Pydantic request models (top of `app.py`, alongside the existing ones)

```python
class AgentSearchRequest(BaseModel):
    """v3 searches by name, so a location is a RANKING hint, not a filter —
    v3's `zip` filters on the property's address, never the agent's office, so
    passing it as a filter would hide agents whose office sits elsewhere (§8.0).
    First + last name is required because v3 rejects a single token with a 400."""
    name: str = Field(..., min_length=3)
    zip: str | None = Field(None, pattern=r"^\d{5}$")
    brokerage: str | None = Field(None, max_length=120)

    @field_validator("name")
    @classmethod
    def _need_first_and_last(cls, v: str) -> str:
        if len(v.split()) < 2:
            raise ValueError("enter the agent's first and last name")
        return v.strip()

class AgentConfirmRequest(BaseModel):
    searchId: str
    index: int = Field(..., ge=0)

class AgentEnrichRequest(BaseModel):
    sources: list[str] = ["mls", "social"]
```

---

## 8. The recipes, exactly

### 8.0 Candidate resolution — `agent.py::search_by_name()` (v3)

Ported from `src/lib/profile/mls-name-search.ts`, which is already a correct v3
client. This is the one place a typed name reaches the wire.

**Endpoint.** `POST https://api.realestateapi.com/v3/MLSSearch`, `x-api-key`.

**Two calls, one per side of the deal, in parallel.** A buyer's agent may exist
only under `selling_agent_name`, so both are always sent:

```json
{ "size": 100,
  "listing_agent_name": "<typed name>",
  "field_sections": ["listingAgent", "listingOffice", "address"] }

{ "size": 100,
  "selling_agent_name": "<typed name>",
  "field_sections": ["sellingAgent", "sellingOffice", "address"] }
```

`field_sections` maxes at 5 per request
(<https://developer.realestateapi.com/reference/mls-search-api-v3>). The rows
themselves are the second purpose of these calls: they carry each agent's office
name and the property's city/state/zip, which is where brokerage and location
come from without one extra call per candidate.

**Where the candidates come from — and this is not `data[]` by default.** v3
returns the disambiguation list inside `warnings[]`:

```json
{ "warnings": [ { "warning": "AMBIGUOUS_IDENTITY",
                  "field": "listing_agent_name",
                  "totalMatches": 3,
                  "matches": [ { "agentName": "…", "mlsCode": "…",
                                 "mlsBoardCode": "…", "mlsBoardName": "…",
                                 "listingCount": 12 } ] } ] }
```

`matches[]` **is** the candidate list — one call per side gives every distinct
matching person with their board and listing count. When the name resolves to a
single agent there is no `warnings` block at all, so fall back to scanning
`data[]` for `row.listingAgent` / `row.sellingAgent`. That fallback is not
optional; skipping it makes unambiguous names return nothing. **Built with a
name filter the plan did not specify:** measured 2026-12-15, a name on no record
(`"Dana Whitfield"`) returned 6 rows, no warnings, owned by *Janet Starr* — so
an unfiltered fallback offers a stranger as a confirmable profile. A row now
becomes a candidate only when its name scores >= 0.35 against the typed one;
`"Marcus Delgado"` still surfaces its real `Marcos Delgado` rows.

**Then, as in the source file:**

1. Merge one person's entries across boards — `codeCore()` strips the board
   prefix (`ccbe-bar268376` → `268376`), and the same first+last name at the same
   office is one person. Rows with no known office are **never** merged; that
   rule is what stops two same-named strangers collapsing.
2. Rank: `nameScore()` (exact `1.0`, middle-initial `0.9`, prefix `0.75`,
   edit-distance-1 `0.6`, last-name-only `0.35`) `+ 0.5 × brokerageScore + 0.3 ×
   zipScore`. ZIP and brokerage **rank only, never filter** — v3's `zip` filters
   on the *property*, not the agent's office, so using it as a filter hides
   exactly the agents you want.
3. Repair MLS code casing from the rows. `warnings[].matches` lowercases codes,
   but the v2 sold fetch is case-sensitive (`a408203` finds 0 sales, `A408203`
   finds 58). The rows carry true casing; take it.
4. One small `*_agent_mls_code` lookup for up to 4 top candidates whose rows
   carried no office. Everything else is already in hand.
5. Return up to 15 candidates.

**Cost: 2 calls, plus at most 4.** That is the whole resolution.

**Errors to branch on** (§3.2), none of which are validation failures:

| Condition | What to do |
| --- | --- |
| `403 MLS_PLAN_REQUIRED` / `AUTH_SCOPE_UNAUTHORIZED` | v3 is not enabled on this key — surface as "MLS name search unavailable", disable the feature, do not retry |
| `402 MLS_SUBSCRIPTION_INACTIVE` / `WALLET_INSUFFICIENT_BALANCE` | billing; surface verbatim |
| `400 WRONG_ROLE` | the message names the role that *does* match — parse it, retry once on that field |
| `400` "agent name must include at least a first and last name" | caught in the request model first |
| `200` with `recordCount: 0` | a genuine no-match — a **result**, not an error |
| `502 ELASTICSEARCH_ERROR` / `EXTERNAL_SERVICE_ERROR` | safe to retry once |

**Built differently for the 400 rows.** The build does not parse a role hint and
retry — §3.6's table (`:329`) already concluded that hint is a dead end, which
contradicts this table. Every v3 `400` is passed through to the caller as a `422`
carrying the vendor's message, which is what the UI shows. No branch, no retry.

### 8.1 MLS portfolio — `agent.py::portfolio()`

Ported from `src/lib/profile/mls.ts`, which **does** speak v2 correctly. Stays
on `/v2/MLSSearch`.

1. Key fallback, per side: `*_agent_email` → `*_agent_mls_code` → `*_agent_phone`.
   Record **which key matched** and show it ("matched on MLS code").
   Phone is the weakest — a shared office line matches a whole office, so if a
   phone match returns sales under more than one agent name, discard it.
2. Per side: one `count: true` call for the headline, one `SAMPLE_SIZE = 50`
   sample for stats — the plan said `size: 250`, but the build ships 50, which
   is enough for a median and leaves budget for the key fallbacks. Read the
   count from **`resultCount`** (v2's field; v3 calls it `recordCount`).
   `summary: true` is omitted from the request — v2 accepts it in
   production use but it is absent from this repo's captured v2 schema (§3.5),
   and the sold sample does not need it.
3. `exclude` the lease property types — the v2 schema confirms `exclude` works
   on `listing_property_type` (`mls_search.md:525`), and the enum contains
   `RESIDENTIAL_LEASE`, `RENTAL`, `COMMERCIAL_FOR_LEASE` (`:209-221`). Re-filter
   in `normalize()` as well; a closed rental otherwise counts as a sale and
   drags every median down.
4. Scope the window with `sold_date_min`, not `sold: true` — the v2 schema marks
   `sold` as *"Please use `sold_date_min`/`sold_date_max` instead"*
   (`mls_search.md:249-251`).
5. Dedupe cross-board duplicates on `public.propertyId` + close date.
6. Cap the whole fetch at `MAX_CALLS = 15` RealEstateAPI calls. With
   `SAMPLE_SIZE = 50` a side needs no more than a handful.

(Step 6 of the original plan — stripping U+E0000..U+E007F watermark characters
from remarks — was not built. `api/agent.py` has no such code; remarks never
reach an output field.)

Output:

```jsonc
{
  "matchedKey": "mls_code" | "email" | "phone" | null,
  "counts": { "seller": 26, "buyer": 11 } | null,   // a side is null when never counted
  "stats": { "medianSoldPrice": …, "priceRange": […], "medianDom": …, "sampleSize": … },
  "recentClosings": [ { "address", "city", "soldPrice", "soldDate", "beds", "baths", "sqft", "side" } ],
  "agentNames": ["Meg Alley"],
  "boards": ["ACTRIS"],
  "warnings": ["Co-listed and co-sold deals are not included yet"],
  "callsMade": 9
}
```

`counts` is `{seller: int|null, buyer: int|null} | null`, not nested objects —
a side is `null` when the call cap was reached before it was counted, and the UI
sums the two and appends `+` when either is null, so the figure reads as a floor.
There is no `budgetCapped` key; the build reports `callsMade` and a warning
instead.

`matchedKey: null` must render as **"No closed sales matched this agent's MLS
records — the MLS may file them under a different email."** Never `0 closings`.
**Built differently, and better:** `null` has four causes (confirmed empty,
shared phone line, call cap hit, key never tried) and the build prints the
backend's own reason for whichever one fired, with the full `warnings` list,
instead of one flat sentence over all four.

### 8.2 Online presence — `social.py::presence()`

Ported from `src/lib/social.ts` + the website half of `seo-analysis.ts`.
**Dropped from the reference:** Google Maps, PageSpeed, Ahrefs. They add two
more secrets and real spend for signals that do not change the marketing output.
They can be added later without touching this shape.

Order matters — the website is searched before social handles so its links can
provide the strongest evidence when the page is readable:

1. **Website** (direct `urllib.fetch`, free, 15 s timeout): find it with Monid
   `context.dev /web/search` and the local SearXNG MCP server. Query variants
   use name + brokerage, name + city/state, and email; provider results are
   URL-deduplicated before taking the
   first result whose title contains the exact name, whose description carries
   professional/brokerage/location evidence, and whose domain is not a
   directory. Retain that verified URL even if bot protection blocks the page;
   when readable, scrape it and extract `instagram.com/<h>`,
   `tiktok.com/@<h>`, `facebook.com/<p>` from the HTML.
   Keep the reference's SSRF guard: the URL comes from a search result, so
   resolve the host with `socket.getaddrinfo` and refuse loopback, private,
   link-local and CGNAT addresses, re-checking on every redirect hop (follow
   redirects by hand, max 5).
2. **Social search fallback** — if the site gave no handle, search both indexes
   for Instagram, TikTok and Facebook using exact name plus professional and
   brokerage/city query variants. Accept an exact full-name result when its
   handle carries a name token and the title/description supplies professional,
   brokerage or location context. A matching phone is decisive when present but
   is not required. LinkedIn uses this same search as a fallback when Monid's
   structured LinkedIn actor returns no profile.
3. **Paid profile pulls**, dispatched concurrently — but **capped at 3 in flight**,
   mirroring the reference repo's `ENRICH_CONCURRENCY` (`src/lib/scan.ts:21`),
   which was lowered after transient 503s from Monid under load. In Python that
   is a `ThreadPoolExecutor(max_workers=3)`, since `api/` has no `asyncio`. Each
   task individually wrapped so a throw becomes a recorded failure and never a
   false negative:
   - Instagram → `apify /apify/instagram-profile-scraper` → followers, lifetime
     posts, and a 30-day posting rate computed from `latestPosts[].timestamp`
     (the lifetime `postsCount` is *not* a 30-day rate — this was a real bug in
     the reference).
   - TikTok → `apify /apidojo/tiktok-profile-scraper` (followers live on each
     post's nested `channel`).
   - Facebook → `apify /apify/facebook-pages-scraper`.
   - LinkedIn → `apify /harvestapi/linkedin-profile-search-by-name` with
     first/last name + brokerage.
   - Live Meta ads → `apify /curious_coder/facebook-ads-library-scraper` against
     an exact-phrase Ads Library search URL; only ads whose page name carries the
     agent's first *and* last name count.

   **Cheaper catalog alternatives exist, but they must be checked per endpoint,
   not assumed.** Monid's catalog also lists `tikhub`, `litescrape` and `anyapi`
   profile endpoints. The comparison is not uniform:
   - TikTok: `litescrape /tiktok/profile` is listed at $0.00015/call, about half
     the $0.00030/result Apify actor. It returns `stats.followerCount` and
     `stats.videoCount` directly.
   - Instagram: the Apify actor ($0.00081/result) is actually **cheaper** than
     `tikhub /api/v1/instagram/v2/fetch_user_info` ($0.0020/call). Do not switch
     on the assumption that non-Apify is cheaper.
   - `litescrape` has **no Instagram profile endpoint** at all — its Instagram set
     is embed, post, profile-post-count and search-popular. A post count without
     followers is useless here.
   - `anyapi /instagram.profile` documented a real failure: in Monid's own
     sample run, `posts` and `highlightsCount` came back **`null`** on a valid
     account. That is precisely the silent-null failure mode §8.2's `null`-vs-`0`
     rule exists to catch.

   So the default stays Apify. Any switch is justified only after a free
   `POST /v1/inspect` plus one paid sample response showing every field we read
   actually populated — and the price recorded from `inspect`, never from a doc
   page, because the catalog and Monid's blog disagree and have moved between
   snapshots.

   **One genuinely better option exists for handle discovery**, and it is worth
   deciding on now if the cross-checked search fallback disappoints in
   production. See §8.3.

Output — **`null` means "not checked", never "none"**. This is the reference
implementation's single most important rule and the easiest one to lose:

```jsonc
{
  "website": "https://…" | null, "websiteKind": "personal" | "profile" | null,
  "instagramHandle": "…" | null, "instagramFollowers": 4120 | null,
  "instagramPosts30d": 7 | null, "instagramPosts30dIsFloor": true | null,
  "tiktokHandle": null, "tiktokFollowers": null,
  "facebookUrl": null, "facebookFollowers": null,
  "linkedinUrl": "…" | null,
  "activeAdCount": 3 | null, "adLinks": ["…"],   // null unless an answer was read
  "failures": [ { "source": "instagram", "reason": "…" } ],
  "notes": { "tiktok": "Not confirmed — same-named accounts exist but identity evidence is insufficient" }
}
```

Paid-call log: every Monid call's full input and output is written to
`AMS_PAID_LOG_DIR` (default `data/paid-calls/`), best-effort, wrapped so a
write failure never breaks the call. This is taken from `src/lib/monid.ts:30-45`
and is worth keeping — re-running a paid call to recover lost output spends
twice.

Result caching is **ours to build**: Monid has no content-addressed dedupe, and
its only run-level dedupe is an optional `idempotency-key` header (7 days, per
workspace, replays the original response for an identical request). One
consequence for this design, and one deliberate departure from it:

- The presence snapshot lives in SQLite with its own `social_fetched_at`, so a
  page reload never re-spends. That is the design and it shipped.
- Send an `idempotency-key` on every `/v1/run`, derived deterministically from
  the logical unit of work — e.g. `agent:<id>:social:<date>` plus a step suffix
  per endpoint. Handle its two collision codes explicitly: `409
  IDEMPOTENCY_KEY_IN_USE` means repeat the same key shortly; `422
  IDEMPOTENCY_KEY_REUSED` means the key was used with a *different* body — mint
  a new one. To retry a genuinely failed run, a **new** key is required, or the
  failure is replayed.

  **Not built, on purpose.** `api/social.py` sends no key at all. It has no
  agent id to key on — presence is computed from an identity dict, below the
  layer that owns the agent row — and a key derived from the name would replay a
  failed run for seven days, which is worse than paying once more. The module's
  docstring records this. Until a caller passes a real id down, the in-flight
  case this section wanted to protect is unprotected; the `social_fetched_at`
  snapshot covers the reload case only.

### 8.3 Handle discovery — the decision worth making now

§8.2's steps 1–2 are the weakest part of the inherited design, and Monid's catalog
offers a materially better route.

**The problem with the inherited approach.** An Instagram/TikTok handle is found
in exactly two ways today: scraped off a link on the agent's own website, or
searched via `site:instagram.com "<name>"` and accepted **only if the agent's
phone digits appear in the result text**. The reference repo's own comment
concedes the consequence: *"a missed handle beats a wrong one."* In practice that
means `null` for most agents — everyone with no site, and everyone whose MLS phone
doesn't surface in a snippet.

**The alternative: resolve the person first, then the handle.** Monid brokers
people-enrichment providers that take a name and return social URLs directly:

| Endpoint | Price as printed | Input | Returns |
| --- | --- | --- | --- |
| `pdl /v5/person/enrich` | $0.2800 per call | `first_name` + `last_name` + (`company` \| `postal_code`), or email/phone/LinkedIn | `linkedin_url`, `twitter_url`, `facebook_url`, `profiles[]` including **instagram** |
| `apollo /people/match` | from $0.0260 per call | `first_name`, `last_name`, `organization_name` | `person.linkedin_url`, `twitter_url`, `facebook_url` (frequently null; no instagram) |
| `apify /harvestapi/linkedin-profile-search-by-name` | $0.0080 per result | first/last + `currentCompanies` | LinkedIn profile only |

PDL is the only one where the **vendor's input contract** guarantees a name+ZIP
or name+company request resolves to a record carrying a LinkedIn URL and a
multi-network `profiles[]` array. Its misses are a real `404` and are **not
billed**; `min_likelihood` (default `2`, "roughly a 10-30% chance") should be set
to `6` or higher, and `required: "linkedin_url"` stops it paying for a shell
record. <https://docs.peopledatalabs.com/docs/input-parameters-person-enrichment-api>

Apollo is 10× cheaper but is a B2B-work-contact index and returns
`match_confidence: "none"` inside a **200** for many real-estate agents — another
silent-null trap, though it does not charge in that case.

**Recommendation: make this a phase-2 swap behind one function, not phase 1.**
Reasons, in order:

1. At $0.28/call PDL costs roughly 300× an Instagram profile scrape. It is only
   worth it if it *replaces* the search-based discovery, not if it runs alongside.
2. It is **unverified against real agents**. Neither provider was probed; both
   claim `instagram` in their network lists, and real-estate agents are exactly
   the population where B2B indices are thinnest.
3. It needs a new credential path — but note this is the *same* Monid wallet and
   the *same* `MONID_API_KEY`, so no new secret, only a new endpoint string.

So §8.2 ships as written, and `social.py` exposes `discover_handles(identity)` as
a single seam. Swapping its body for a PDL call — after one paid probe on a
handful of known agents confirms the hit rate — touches nothing else in the
feature. Doing it the other way round would make an unverified $0.28 endpoint the
gate on the whole presence half.

**Not in the catalog, so do not plan around them:** no state real-estate
licence-registry provider, and no "name → all social profiles in one call"
endpoint. Monid is a broker of per-vendor endpoints; the two-step
person→handle→profile chain is the shape of the data, not a limitation of our
client.

---

## 9. What the profile actually feeds

Four concrete changes, each small and visible:

1. **Reel footer.** Today `api/app.py:424-426` bakes the *listing's* MLS agent
   into every MP4 (`"Snappy · Kristie Bryant"`). When a current profile exists,
   it becomes the *confirmed* agent. This is the strongest existing signal that
   generation is currently branded to whoever listed the property, not to the
   person using the Studio.
2. **Copy byline / facts.** `gateway.write_description` gains an optional
   `agent` block — name, brokerage, service area — injected as facts it may
   quote, and never as an adjective it must invent. The fair-housing audit still
   runs on the whole draft, unchanged.
3. **"Where to post" hint** on the reel tab. The reel UI already models formats
   as 9:16 / 16:9 / 1:1 (`VideoStudio.tsx:24-28`). With presence data, a line
   under the format picker reads the actual channels — *"Instagram and TikTok
   found — 9:16 first"* — or honestly, *"No social accounts confirmed yet"*.
4. **Visible on the listing page.** **Not built.** The `aside` renders the
   listing agent (`app/l/[id]/page.tsx`) but has no "Acting as" chip; the only
   "Acting as" line is on `/`. The other three items in this section were built.

Deliberately **not** done: generating a personal bio or an agent-audit report.
Both are obvious next steps and both are a different feature.

---

## 10. Frontend

One new page, `web/app/profile/page.tsx`, plus one component
`web/components/AgentProfile.tsx` — both `"use client"`, matching every existing
interactive component.

Reuse, don't invent: `.panel` for each state block, `.panel-2` for candidate
cards, `.field` for the inputs (it already carries the focus ring), `.chip`
for the picker rows, `.btn btn-primary` with its `:disabled { opacity: .5 }`,
`text-[11px] text-bad` for errors, and the `busy` boolean swapping the button
label. The section heading is the existing
`text-[10px] tracking-widest text-muted uppercase` string.

The search state is **three** fields — name (required), ZIP (optional), brokerage
(optional). ZIP and brokerage rank the results; they never filter, because v3's
`zip` filters on the property's address rather than the agent's office (§8.0
step 2). The button stays disabled until the name has two tokens, matching the
existing `disabled={busy || !query.trim()}` idiom and pre-empting v3's own 400.

There is **no wizard precedent** in this app — the only existing stepper is
display-only progress in `VideoStudio`. Three states driven by one discriminated
union (`{step: "search" | "candidates" | "profile"}`) is enough; do not build a
stepper component.

v3 fuzzy-matches names, so the picker will contain plausible near-misses —
"Julie Martinez" also returns "Julio Martinez Bahena". The picker therefore needs
one line of framing above it: *"These are the agents the MLS matched. Pick
yourself — nothing is preselected."* And when the candidate list is empty, the
message is the honest one: *"No agent by that name on the MLS."* — not a
suggestion to widen the area, because on v3 the area was never the constraint.

Entry point: a small line on `/` — *"Acting as Meg Alley · Moreland Properties"*
with an edit link — placed below the address form. **Non-blocking on purpose:**
gating the address box behind a profile would break the existing verified lookup
flow (`docs/SPEC.md` §12), and this deployment has no auth to hang a gate on.

`web/lib/api.ts` gains six methods and `web/lib/types.ts` gains `AgentCandidate`,
`AgentPortfolio`, `AgentSocial`, `AgentPayload`. No `next.config.ts` change is
needed — the `/api/:path*` rewrite already covers the new routes.

---

## 11. Configuration

| Name | Where | Notes |
| --- | --- | --- |
| `MONID_API_KEY` | repo-root `.env`, `render.yaml` (`sync: false`), `docker-compose.yml` | **New.** Present in `leadscan-re/.env.local`; must be copied across. Never printed. Declared in all four places; a missing key degrades presence to a named error rather than taking the process down. |
| `MONID_BASE_URL` | optional | Defaults to `https://api.monid.ai`. |
| `AMS_PAID_LOG_DIR` | optional | Defaults to `data/paid-calls/`. |
| `AMS_AGENT_TIMEOUT` | optional | Seconds for one Monid run; `config.MONID_TIMEOUT_S`, default 180. Wired: `monid.run`'s `max_wait` defaults to `None` and falls back to it, so one scrape's poll deadline is capped without a code change. |
| `REAPI_KEY` | already set | Unchanged — verified byte-identical to the reference repo's key, so if v3 early access exists it is already on this key. |

`config.py` stays the only module that reads env vars; `.env.example` gains the
new names with empty values.

---

## 12. Build order, with what "verified" means at each step

This repo has no test suite and no linter — `CLAUDE.md` is explicit that
verification means running the app and reading its artifacts. Each step below
names its artifact.

0. **Confirm v3 is enabled on the key — do this first, before writing a line.**
   One `POST /v3/MLSSearch {"count": true, "listing_agent_name": "Meg Alley"}`
   with `REAPI_KEY`. Two acceptable outcomes and one verdict:
   - `200` with `recordCount` → v3 works; proceed.
   - `403 MLS_PLAN_REQUIRED` / `AUTH_SCOPE_UNAUTHORIZED`, or `402` → **v3 is not
     on this key.** The resolver cannot be built as designed. Options become:
     email `lukas@realestateapi.com` for early access (the endpoint's own page
     says to), or fall back to the area-scan resolver this plan replaced — a
     design change, not a code tweak. **Stop and report either way.**
   This is the one call in the whole plan that can invalidate the plan, so it is
   cheaper than any alternative ordering.
1. **Schema + store functions.** Boot the API, then
   `sqlite3 data/app.db ".schema agents"` and `.schema agent_searches` — both new
   tables present, existing five untouched.
2. **`config.py` + `.env.example`.** `GET /api/health` still 200; a missing
   `MONID_API_KEY` raises `SystemExit` naming the searched paths and never a value.
3. **`monid.py` transport + paid-call log.** First the **free** `POST /v1/inspect`
   on `apify /apify/instagram-profile-scraper` — asserts the response carries an
   `input` schema and a `price`, and records the real price in this file. Then one
   cheap billed call (`context.dev /web/search`; the reference repo measured 11 of
   these at ≈$0.01 *total*, `docs/plans/audit-report-phase1-report.md:52`) and
   assert a JSON file lands in `data/paid-calls/` with request and output.
4. **`agent.py` name search (v3).** `POST /api/agents/search {"name": "Meg Alley",
   "zip": "78704"}` returns candidates, and `agent_searches` holds the same list.
   Check three v3 behaviours here, not two: candidates come from
   `warnings[].matches` when the name is ambiguous, a single-result name still
   returns via the `data[]` fallback, and MLS code casing is repaired from the
   rows (because `matches[]` lowercases it and the v2 sold fetch does not).
   **This call spends** (2-6 RealEstateAPI calls) — see the gate in §12a.
5. **Confirm + current.** Confirm index 0, then `GET /api/agents/current`
   returns it with `isCurrent: true`; confirm a second agent and check the first
   is demoted, not deleted.
6. **`agent.py` portfolio.** Run against the *confirmed, known* agent and compare
   `stats.sampleSize` and `counts` against a hand-run `/v2/MLSSearch` for the
   same `listing_agent_email`. Confirm two v2 behaviours in the same run and
   write both into `docs/DECISIONS.md` as an ADR, because the reference repo's
   comments disagree with this repo's v2 schema on both: (a) `exclude` with
   `listing_property_type: "RESIDENTIAL_LEASE"` actually drops leases, and
   (b) `count: true` returns the headline in `resultCount`. No v3 call is made
   at any point.
7. **`social.py`.** Full run for one agent; read `data/paid-calls/` and confirm
   every dispatched source either produced a number or appears in `failures` /
   `notes`. Confirm **no** platform shows `false`/`0` where the source was simply
   not checked. The reference repo budgets $0.30–$1 and 30–90 s for its *full*
   analysis, but that figure includes Ahrefs at ~$0.063 per agent
   (`docs/INFRA.md:318`), which this plan drops — so the first run should come in
   under it. **Record the actual billed cost from the first run into this file**
   rather than restating an estimate.
8. **Job wiring.** `POST …/enrich` → poll `GET /api/jobs/{id}` → both halves
   present. Then force `MONID_API_KEY` to an empty value and confirm the job ends
   `done` with `mlsError: null, socialError: "…"` and a populated portfolio.
9. **Generation changes.** Generate copy and a reel for a listing; the reel
   footer carries the confirmed agent's name, and the copy prompt includes the
   brokerage/service area. Read the MP4's caption card, per the existing
   verification style.
10. **Frontend.** Both servers up, walk search → candidates → confirm → enrich at
    390 px and at desktop; no horizontal scroll; every failure string rendered
    from the API verbatim.

### 12a. The one thing that costs money without telling you anything new

Steps 0, 4 and 7 make live vendor calls. The reference repo carries an explicit
standing rule about this — `docs/plans/agent-profile.md:200`, *"Do not make live
RealEstateAPI calls to test… no real API spend without asking"* — and it applies
here too. The plan assumes those calls happen **only after you say so**, one agent
at a time, with the paid-call log on. Nothing in steps 1–3, 5 or 8–9 spends.

What can be built and checked **without** a network call:

- `image_test/01_mls_search.json` — a real v2 search response, 10 rows, with
  `listingAgent` **and** `sellingAgent` on every row. Ground truth for the
  portfolio's row parser and the identity merge.
- `image_test/02_mls_detail_01_10638051486.json` — one complete agent record:
  `Meg Alley`, `meg@moreland.com`, `(512) 234-1333`, `mlsAgentId
  "ATS::13973097"`, `mlsCode "629511"`, office `Moreland Properties`.
- `/api/agents/confirm`, `/api/agents/current`, the job runner, the reel-footer
  swap and the whole frontend — all of these run against **seeded** rows with no
  vendor call at all.

What genuinely needs step 0 and step 4: whether the v3 resolver returns
`warnings[].matches` for an ambiguous name, and whether a single-result name
still arrives through the `data[]` fallback. There is no v3 fixture in this repo,
so that contract is untested until it is called once.

---

## 13. Acceptance criteria

Status at build time: met unless marked. `[x]` verified live with a recorded
artifact, `[ ]` not verified, and the note says which.

- [x] **v3 access is confirmed on the key (step 0), recorded in
      `docs/DECISIONS.md` with the status code observed.** — v3 answered 200;
      ADR-005 records the split rather than the status code, and the probe
      artifacts are under `/tmp`, not the repo.
- [x] A name returns ranked candidates from `warnings[].matches`; **nothing is
      auto-selected**, even when there is exactly one candidate. — Verified live
      (12 candidates for "Kristie Bryant") and in the rendered UI, where a
      preselect audit counted 0 active chips, 0 `aria-selected`, 0 accent
      borders and 0 focused rows.
- [x] A single-token name is rejected by the request model, matching v3's own
      400 rule — not by a wasted round trip. — `422` from
      `AgentSearchRequest` and again from `search_by_name`, no call spent;
      `"O'Brien"` and `"Muñoz"` are correctly still rejected as one word.
- [x] A single-result name still yields a candidate via the `data[]` fallback
      when v3 returns no `warnings` block. — Verified live: `"Marcus Delgado"`
      (a typo for Marcos) comes back through it. The fallback is name-filtered,
      which the plan did not call for: an unmatched name returns rows belonging
      to someone else, and one of those must never be confirmable.
- [x] Near-miss names are shown ("Julio" alongside "Julie"), not silently
      dropped — v3 is fuzzy and the ranking must not hide that. — Verified live:
      "KRISTIN BRYAN PIERCE" sits in the list beside "Kristie Bryant".
- [x] ZIP and brokerage reorder the list without ever removing a candidate. —
      Verified live by comparing the candidate sets (case-insensitively) with
      and without a ZIP plus brokerage: no additions, no removals, the top score
      moves 1.0 → 1.3.
- [ ] `403 MLS_PLAN_REQUIRED` renders as "MLS name search unavailable", with no
      retry loop. **Built to a different shape:** the body's `statusCode` is now
      honoured, so a `200` carrying `MLS_PLAN_REQUIRED` raises with the vendor's
      own sentence and the route answers `422`, no retry. The literal wording
      was not used.
- [ ] No sold-record call ever reaches v3, and no name search ever reaches v2.
      Verified statically: `V3_ENDPOINT` is passed only by `_search_side` and
      `_fill_office`, `V2_ENDPOINT` only by `_v2_search`. Not provable from a
      live trace without a proxy.
- [ ] A candidate with no email, MLS code or phone is shown **greyed out**, never
      hidden. **Not built as written:** every candidate renders as a selectable
      row with its MLS code, and no greyed-out state exists. Nothing is hidden
      either, so the visible behaviour is the safe half of the requirement.
- [x] The confirmed profile survives a backend restart **locally**; on the Render
      deployment it will not — that instance's `AMS_DATA_DIR` is `/tmp` and
      explicitly ephemeral (`DEPLOY.md`, `render.yaml`). — Verified: confirmed a
      profile, killed the process, started a new one against the same
      `AMS_DATA_DIR`, and `/api/agents/current` still returned the name, email
      and MLS code.
- [x] MLS failure and social failure produce two different, separately-cleared
      error states — not one "enrichment failed". — Verified across the matrix:
      both fail → job `failed`; one fails → job `done` with that half's
      `mlsError`/`socialError` set and the other half's data kept; a recovered
      half clears only its own error.
- [x] No presence field renders `0` or "none" unless a source actually answered
      zero. Unchecked is `null` and reads the `notes` reason — "Not checked",
      "Not found", "Couldn't check" — never a zero.
- [x] `matchedKey: null` renders the mismatch sentence, never "0 closings".
- [x] The reel footer uses the confirmed agent, falling back to the listing agent
      when no profile exists — then the office, then "Listing". — Verified with a
      real 1080x1920 H.264/AAC render through the job API: the extracted frame
      reads `Snappy · Dana Whitfield` for a confirmed agent, and the listing's MLS
      agent appears when no profile exists.
- [x] Every paid Monid call leaves a full request+output file in `data/paid-calls/`.
- [ ] A Monid `COMPLETED` run with `providerResponse.httpStatus: 404` renders as
      "not found" and is **not** recorded as a failure — while a `FAILED` run is.
      Implemented and stub-tested; no live record.
- [ ] A `200` run with `status: "BLOCKED"` is treated as out-of-funds, not as a
      successful empty result. Implemented; no live record.
- [ ] A `/v1/inspect` price is read before the first call of any endpoint, and the
      poll deadline derives from `metrics.runTimeMs.p95`, not a hardcoded number.
      **Half shipped.** `inspect()` exists and is only reachable via
      `python -m api.monid`, so `social.py` still never reads a price first. The
      deadline is no longer the literal `180` in the signature: `monid.run`'s
      `max_wait` defaults to `None` and falls back to `config.MONID_TIMEOUT_S`
      (`AMS_AGENT_TIMEOUT`), so it is configurable — but it is still a constant,
      not the measured p95.
- [x] A 402 from Monid surfaces as a billing message, not a retry loop.

---

## 14. Open questions and risks

1. **Licence number is not in the MLS feed, and there is exactly one catalog route
   to it.** Three options:
   - **(a) Manual "extras" field**, as the reference does, labelled with its
     source. Free, honest, and the recommended default.
   - **(b) `zillow /get_agent_profile` — $0.0100 per call.** This is the only
     endpoint found anywhere in Monid's catalog that returns a licence. Note what
     it is: the licence **as Zillow publishes it on the agent's self-managed
     profile**, with a status and expiration — a snapshot, **not** a state-board
     verification. It also needs the agent's Zillow profile slug, which means
     first finding them via `zillow /search_agents` ($0.0100/call, input
     `location` + `page`, **no name filter**). So it is two calls and only works
     for agents with a Zillow presence. Worth one probe if you want automation.
   - **(c) A state licence board** — outside Monid entirely. Confirmed absent:
     188 Strale endpoints checked (they are company registries and KYC, not
     occupational licensing), all of Apollo/PDL/akta, `q=license` and `q=licence`
     across the whole catalog, and the real-estate category's full 46 endpoints.
     **No state real-estate-licence-registry provider exists in the catalog.**
   Recommend (a) now, (b) only if licence display becomes a real requirement.
2. **No auth means one profile per deployment.** A confirmed profile is global.
   Anyone who can reach the API can read and replace it. That is consistent with
   the app's current posture (`PLATFORM.md:169-172` lists auth and multi-tenant
   storage as not built) but it must be stated on the page, not discovered.
3. **Instagram/TikTok attribution requires corroborating identity evidence.** A
   matching phone is decisive but no longer required: an exact full name, a
   name-bearing handle and real-estate/brokerage/location context are enough.
   Same-named accounts without that corroboration remain visible `null`s.
4. **Shared RealEstateAPI key** — the Studio and leadscan draw on the same plan
   and the same rate limit. The ~15-call cap per profile is what keeps a Studio
   profile from starving a leadscan scan.
5. **v3 needs early access, and the sold record cannot move to it.** Two separate
   facts, both verified (§3.1, §3.2):
   - The endpoint page says *"Reach out to lukas@realestateapi.com for early
     access."* Step 0 checks whether the shared key already has it.
   - `sold_date_min`/`sold_date_max` are on v3's `UNSUPPORTED_FILTER` list, so the
     portfolio **stays on v2 indefinitely** — this is not a migration waiting to
     happen, it is the only version that answers the question. Do not delete the
     v2 client as "deprecated cleanup"; it is load-bearing.
   The plan therefore has a permanent two-version split, and §3.1 is the table
   that keeps it honest.
6. **`agents` is a singleton today.** If the Snaphomz-style public Agents
   directory is ever wanted, `agents` is already keyed by `id` with `is_current`
   — the change is dropping the singleton rule and adding a lookup-by-name route,
   not a re-schema.
7. **The reference repo's Worker has no auth** (`src/worker.ts:49-70` — the
   `requireRep` check was deliberately removed). Its `.paid-call-log/` holds 237
   files; 13 of them, the RealEstateAPI market dumps, carry listing-agent names.
   Nothing from it is copied into this repo, and the log stays gitignored here
   (`data/` already is).

---

## 15. Explicitly out of scope

- Video-generation problems — deferred by you, untouched by this plan.
- Per-user auth, sessions, multi-tenant profiles.
- The public "Agents" browse/directory surface.
- PDF export, emailing a profile, the online-presence *audit report* and its
  peer benchmarks.
- Ahrefs / domain-authority, Google Maps ratings, PageSpeed — all optional phase 2.
- Co-listed and co-sold deals. The reference repo disabled them because v2 has no
  such filters; they stay disabled here and the snapshot carries a warning.
