# The agent record

What the Studio stores and returns for one person. You type a name; four steps
later `GET /api/agents/current` answers with the complete JSON below. This file
is the reference for that JSON: the real payload, then every field with where it
came from and what `null` means.

> The values here are copied from the profile stored on this machine (agent
> `438b4f1f7463`) — a real person's name, email and phone. They are here because
> the payload is easier to trust with real data in it. Scrub them before this
> file is shared outside the repo.

## The four steps

| Step | Route | Source | Cost |
| --- | --- | --- | --- |
| 1. Search | `POST /api/agents/search` | MLS **v3** `/MLSSearch`, filtered by `listing_agent_name` | MLS quota |
| 2. Confirm | `POST /api/agents/confirm` | local — the chosen candidate is copied out of the stored search | free |
| 3. Enrich | `POST /api/agents/{id}/enrich` | MLS **v2** (closed sales) + **Monid** (web + social) | MLS quota + **billed Monid calls** |
| 4. Read | `GET /api/agents/current` | the `agents` row in `data/app.db` | free |
| optional | `POST /api/agents/{id}/dossier` | self-hosted SearXNG + page reads + 2 model passes | model only, no Monid |

Steps 3 and optional both run as background jobs, because Monid takes 30–90 s
and the dossier 40–90 s. The UI polls `GET /api/jobs/{id}` and reattaches after a
reload.

## 1. Search — v3, by name

```bash
curl -X POST http://127.0.0.1:8000/api/agents/search \
  -H 'content-type: application/json' \
  -d '{"name": "Vuthy Cheav", "zip": "90808"}'
```

`name` is the only required field (3+ characters, and the handler refuses a
single token). `zip` and `brokerage` are scoping/ranking hints — a bare name
returns nationwide matches, a ZIP narrows them. The answer:

```json
{
  "searchId": "3f9c1d7a4b02",
  "candidates": [
    {
      "name": "Vuthy Cheav",
      "mlsCode": "PVCWOODY",
      "mlsCodes": ["PVCWOODY", "CR-PVCWOODY"],
      "boards": ["CRMLS", "CLAW", "SanDiego"],
      "listingSideCount": 60,
      "buyerSideCount": 44,
      "brokerage": "WPG Realty & Lending Group",
      "city": "Los Angeles",
      "state": "CA",
      "zip": "90038",
      "phone": "5622397316",
      "email": "vcheav@gmail.com",
      "score": 1.0
    }
  ],
  "mlsError": null
}
```

- `score` is 0–1: name edit-distance, brokerage, ZIP. It orders the list; it is
  not a probability.
- `listingSideCount` / `buyerSideCount` come from a row sample capped at 100, so
  a prolific agent can be **understated but never inflated**.
- A degraded search (one side of the deal failed) still returns candidates and
  puts the reason in `mlsError` instead of failing.
- One v3 400 is an *answer* ("no results", or a name it refuses) and is passed
  through verbatim as a 422.

v3 puts candidates in `warnings[].matches[]` rather than `data[]`, uses
`emails[]`/`phones[]`/`name` instead of `email`/`phone`/`fullName`, and has no
`mlsAgentId`. That is why the search is v3 and the portfolio below is v2.

## 2. Confirm

```bash
curl -X POST http://127.0.0.1:8000/api/agents/confirm \
  -H 'content-type: application/json' -d '{"searchId": "3f9c1d7a4b02", "index": 0}'
```

The candidate is read from the stored search, never from the client body, so a
caller cannot hand the server an identity it was never offered. The response is
`{"agentId": "...", "agent": {...}}` where `agent` is the skeleton of the record
below — identity filled, `portfolio`/`social`/`dossier` still `null`.

## 3. Enrich — MLS v2 + Monid

```bash
curl -X POST http://127.0.0.1:8000/api/agents/438b4f1f7463/enrich \
  -H 'content-type: application/json' -d '{"sources": ["mls", "social"]}'
```

`{"jobId": "...", "status": "queued"}`. `sources` defaults to both halves and
accepts `["mls"]` or `["social"]` alone. Each half records its own error and the
job still ends `done` unless **both** failed — the profile then says which half
is stale rather than disappearing.

- **mls** — the closed-sales portfolio from v2. Free of Monid charges, bounded by
  `MAX_CALLS = 15` (2 calls per miss, 4 per hit) over a 24-month window.
- **social** — the online presence, which is where the money is spent (table
  below).

## 4. The complete record

`GET /api/agents/current` → `{agent, job, dossierJob}`. `job` and `dossierJob`
are `null` unless an enrichment or dossier is running right now; when they are
set they carry `{jobId, status}` (and `sources` for enrichment) so a reloaded
page can reattach instead of buying the scrape twice.

Trimmed for length only — `recentClosings` (2 of 20), `references` (2 of 11),
`failed` (3 of 10) and `answer` (the first lines of 1,051 characters). Every
other value is verbatim.

```json
{
  "agent": {
    "id": "438b4f1f7463",
    "name": "Vuthy Cheav",
    "email": "vcheav@gmail.com",
    "phone": "5622397316",
    "mlsCode": "PVCWOODY",
    "mlsCodes": ["PVCWOODY", "CR-PVCWOODY"],
    "brokerage": "WPG Realty & Lending Group",
    "city": "Los Angeles",
    "state": "CA",
    "zip": "90038",
    "boards": ["CRMLS", "CLAW", "SanDiego"],
    "listingSideCount": 60,
    "buyerSideCount": 44,

    "portfolio": {
      "matchedKey": "email",
      "counts": { "seller": 24, "buyer": 25 },
      "floors": [],
      "stats": {
        "medianSoldPrice": 855000,
        "priceRange": [680000, 1988000],
        "medianDom": 78,
        "sampleSize": 20
      },
      "recentClosings": [
        {
          "address": "4703 N Bellflower Blvd",
          "city": "Long Beach", "state": "CA", "zip": "90808",
          "soldPrice": 905000, "soldDate": "2026-10-16",
          "beds": 3, "baths": 2, "sqft": 1092,
          "side": "buyer"
        },
        {
          "address": "4711 S S Aurora Avenue",
          "city": "Ontario", "state": "CA", "zip": "91762",
          "soldPrice": 838488, "soldDate": "2026-09-30",
          "beds": 4, "baths": 3, "sqft": 2488,
          "side": "buyer"
        }
      ],
      "agentNames": ["Vuthy Cheav"],
      "boards": ["CACLAW", "CAMRMLS-P", "CASMLS-R"],
      "warnings": [
        "Co-listed and co-sold deals are not included — the sold-record API version this profile uses cannot search for them. The counts may undercount deals where a co-agent took part."
      ],
      "callsMade": 4
    },

    "social": {
      "website": "https://optionhomes.com/real-estate-agent/vuthy-cheav-01416975/",
      "websiteKind": "profile",
      "instagramHandle": "vuthy.cheav.realtor",
      "instagramFollowers": 85,
      "instagramPosts30d": 0,
      "instagramPosts30dIsFloor": false,
      "instagramEngagementRate": 8.92,
      "instagramLastPostAt": "2024-06-09T04:05:28.000Z",
      "tiktokHandle": null,
      "tiktokFollowers": null,
      "facebookUrl": "https://www.facebook.com/woodyrealtor",
      "facebookFollowers": 652,
      "linkedinUrl": "https://www.linkedin.com/in/vuthy-cheav-37a87b66",
      "activeAdCount": 0,
      "adLinks": [],
      "references": [
        {
          "title": "Vuthy Cheav — Real Estate Agent in Long Beach, CA",
          "url": "https://optionhomes.com/real-estate-agent/vuthy-cheav-01416975/",
          "host": "optionhomes.com",
          "kind": "profile",
          "snippet": "Vuthy Cheav is a real estate agent with The Virtual Realty Group, serving markets in Los Angeles County including Lakewood, Long Beach, and Anaheim. The agent has 22...",
          "sources": ["monid/context.dev"]
        },
        {
          "title": "Vuthy \"Woody\" Cheav (@vuthy.cheav.realtor) - Instagram",
          "url": "https://www.instagram.com/vuthy.cheav.realtor/",
          "host": "instagram.com",
          "kind": "instagram",
          "snippet": "84 Followers, 98 Following, 29 Posts - Vuthy \"Woody\" Cheav (@vuthy.cheav.realtor) on Instagram: \"Realtor I Volleyball Enthusiast I Mentor WPG Realty & Lending Vcheav...\"",
          "sources": ["monid/context.dev"]
        }
      ],
      "failures": [],
      "notes": {
        "tiktok": "Not confirmed — same-named accounts exist but none matches enough of this agent's identity to attribute safely",
        "ads": "Not found — no active ads run by a page carrying this name"
      }
    },

    "dossier": {
      "answer": "- **Brokerage** — WPG Realty & Lending Group, Long Beach, CA [S1](https://optionhomes.com/real-estate-agent/vuthy-cheav-01416975/). The page's compiled bio instead names \"The Virtual Realty Group,\" so the brokerage is not consistent across the record [S1](...)…",
      "sources": [
        {
          "id": "S1",
          "url": "https://optionhomes.com/real-estate-agent/vuthy-cheav-01416975/",
          "title": "Vuthy Cheav — Real Estate Agent in Long Beach, CA",
          "host": "optionhomes.com",
          "publishedAt": null
        }
      ],
      "queries": [
        "\"Vuthy Cheav\" \"WPG Realty & Lending Group\"",
        "\"Vuthy Cheav\" Los Angeles CA real estate agent",
        "\"Vuthy Cheav\" realtor reviews",
        "\"Vuthy Cheav\" real estate license",
        "\"Vuthy Cheav\" real estate news",
        "\"Vuthy Cheav\" \"WPG Realty & Lending Group\" sold"
      ],
      "searched": 0,
      "read": 1,
      "fetched": 1,
      "failed": [
        { "url": "https://www.instagram.com/vuthy.cheav.realtor/", "reason": "page had only 9 characters of text" },
        { "url": "https://www.homes.com/real-estate-agents/vuthy-cheav/zrbsn6y/", "reason": "website HTTP 403" },
        { "url": "https://www.nestfully.com/AgentSearch/VuthyCheav-13497487", "reason": "website HTTP 403" }
      ],
      "unattributed": [],
      "model": "anthropic/claude-sonnet-5.5"
    },

    "mlsFetchedAt": 1797403596.3244667,
    "socialFetchedAt": 1797403636.7848508,
    "dossierFetchedAt": 1797403668.3284647,
    "mlsError": null,
    "socialError": null,
    "dossierError": null,
    "isCurrent": true
  },
  "job": null,
  "dossierJob": null
}
```

## Field reference

### Top level

| Field | Meaning |
| --- | --- |
| `agent` | the confirmed profile; `null` when nobody is confirmed |
| `job` | `{jobId, status, sources}` of a running enrichment, else `null` |
| `dossierJob` | `{jobId, status}` of a running dossier, else `null` |

### `agent` — identity, from the confirmed v3 candidate

| Field | Source |
| --- | --- |
| `id` | local, 12 hex chars |
| `name`, `brokerage`, `city`, `state`, `zip` | the v3 search row — the agent's **most recent** office, which is why `zip` is `90038` while the search was scoped to `90808` |
| `email`, `phone` | the v3 row (may be absent on some rows) |
| `mlsCode`, `mlsCodes` | v3 `mlsCode`; `mlsCodes` includes the CRMLS-prefixed variant v2 needs |
| `boards` | v3 board names (`CRMLS`, `CLAW`, `SanDiego`) — **different names** from `portfolio.boards`, which are v2 board codes |
| `listingSideCount`, `buyerSideCount` | v3 row sample, capped at 100 → a floor, never an overstatement |
| `mlsFetchedAt` / `socialFetchedAt` / `dossierFetchedAt` | epoch seconds of that half's last success |
| `mlsError` / `socialError` / `dossierError` | that half's last failure message, else `null` |
| `isCurrent` | the confirmed profile is the one the Studio acts as |

### `agent.portfolio` — closed sales, MLS v2

| Field | Meaning |
| --- | --- |
| `matchedKey` | which identity key produced the sales: `email`, `mls_code`, `phone`, or `null` when none matched |
| `counts` | `{seller, buyer}` deals in the 24-month window. A side is `null` when the MLS returned no headline count *and* the call cap stopped it before sampling — unknown, not zero |
| `floors` | `["buyer", …]` — sides whose number came from the sample because the headline count was missing, so it is a real number but a lower bound. The UI renders those with a trailing `+` |
| `stats` | from the closings sample: `medianSoldPrice`, `priceRange` `[low, high]`, `medianDom`, `sampleSize` |
| `recentClosings` | up to 20 most recent, newest first; `side` is `seller` or `buyer` |
| `agentNames` | every name the sold rows carried for this agent (a nickname shows up here) |
| `boards` | v2 board codes seen in the sold rows (`CACLAW`, …) — a different vocabulary from `agent.boards` |
| `warnings` | strings the UI shows verbatim. Three expected families: the co-agent caveat, "No closed sales matched on <key> — trying the next key.", and a sampled-or-unknown count explanation |
| `callsMade` | MLS calls this portfolio spent, inside `MAX_CALLS = 15` |

### `agent.social` — presence, Monid

| Field | Meaning |
| --- | --- |
| `website`, `websiteKind` | the best URL found, and what kind of page it is: `"personal"` only when it is a root/person path on a host that is neither the brokerage's nor an association's, otherwise `"profile"` — a page *about* the agent on somebody else's site. Path shape alone is not trusted, because `/kristie-bryant` on the team's own site is not her site |
| `instagramHandle`, `instagramFollowers`, `instagramPosts30d`, `instagramEngagementRate`, `instagramLastPostAt` | from the Instagram profile scrape |
| `instagramPosts30dIsFloor` | `true` when the post count stopped at the scrape's page limit, so it can only be a minimum |
| `tiktokHandle`, `tiktokFollowers` | `null` here because no account could be attributed — see `notes.tiktok` |
| `facebookUrl`, `facebookFollowers` | from the Facebook page scrape |
| `linkedinUrl` | from the LinkedIn name search |
| `activeAdCount`, `adLinks` | Meta ads library; `0` and `[]` here with the reason in `notes.ads` |
| `references` | the search hits the presence was built from; `sources` records which provider returned it — `monid/context.dev` or `mcp/searxng` |
| `failures` | `[{source, reason}]` — a source was attempted and threw (`website`, `instagram`, `tiktok`, `linkedin`, `ads`) |
| `notes` | one human sentence per unconfirmed field: "Not found", "Couldn't check", "Not confirmed — …" |

### `agent.dossier` — cited public record, no Monid

| Field | Meaning |
| --- | --- |
| `answer` | the write-up; every factual sentence carries a `[S1]` marker pointing into `sources` |
| `sources` | the pages that were actually fetched and cited (`id`, `url`, `title`, `host`, `publishedAt`) |
| `queries` | the searches that were run |
| `searched` | how many search results were collected — `0` in the sample above because SearXNG was not running on this machine (see the note below) |
| `read` | pages whose text was extracted |
| `fetched` | pages that survived into `sources` |
| `failed` | `[{url, reason}]` — could not be read (403, empty body). **Not** "no public record" |
| `unattributed` | `[{url, title}]` — pages that named the agent but carried nothing else about them (brokerage, city, phone, email or MLS code), so they are a namesake. Kept out of the answer on purpose and reported so the absence of a section is not read as "no press" |
| `model` | the model that wrote it |

**The sample's `searched: 0` is honest but under-explained.** The dossier runs six
queries through the local MCP toolbox; with SearXNG unreachable each call raises
`ResearchToolError`, the loop skips it, and `searched` stays `0`. The write-up was
still built from the presence references, so the record looks normal apart from
that one number — there is no `searchFailed` flag to distinguish "the metasearch
was down" from "the searches genuinely found nothing". Worth fixing if the
dossier is used for decisions.

### The `null` rule

`null` is **"not checked"**, `0` is **"checked and zero"**. A presence field is
`null` when its source never answered, and the reason is in `notes`; a count of
`0` means the source answered and the answer was zero. `matchedKey: null` means
no key matched the sold records — never "0 closings". `failed[]` is "could not
read"; `unattributed[]` is "named the agent but nothing else". None of these may
be rendered as a zero or as "no public record".

## What the billed calls were

All via `api/monid.ai` (`MONID_API_KEY`); every request and output lands in
`data/paid-calls/` (override with `AMS_PAID_LOG_DIR`) named
`<timestamp>-<provider>-<endpoint>-{request,output}.json`.

| Provider | Endpoint | Fills |
| --- | --- | --- |
| `context.dev` | `/web/search` | `social.references` — the web and social hit list |
| `apify` | `/apify/instagram-profile-scraper` | Instagram handle, followers, posts, engagement |
| `apify` | `/apidojo/tiktok-profile-scraper` | TikTok handle and followers |
| `apify` | `/apify/facebook-pages-scraper` | Facebook URL and followers |
| `apify` | `/harvestapi/linkedin-profile-search-by-name` | `linkedinUrl` |
| `apify` | `/curious_coder/facebook-ads-library-scraper` | `activeAdCount`, `adLinks` |

One enrichment is 25–57 s and spends one call per source that has something to
look up. `MONID_BASE_URL` and `AMS_AGENT_TIMEOUT` (default 180 s, the poll
deadline for one scrape) are the only knobs; `monid.inspect` is a free probe of a
provider. Monid is not involved in the MLS half, the dossier, the marketing copy
or the campaign.

## What is deliberately not in the record

- **No listings.** The record is about the person: nothing here is a property, a
  photo or a price of anything for sale. Listing data lives in the separate
  `listings` tables.
- **No licensed data.** Everything in `social` is from public pages; no MLS
  consumer-record or membership feed is used.
- **No inferred identity.** A same-named TikTok account is left `null` with a
  note rather than guessed, and a page that only shares the name is filed under
  `dossier.unattributed`, not attributed to the agent.

## Reproduce it

```bash
# 1. search
curl -s -X POST http://127.0.0.1:8000/api/agents/search \
  -H 'content-type: application/json' -d '{"name": "Vuthy Cheav", "zip": "90808"}'
# 2. confirm the index you want
curl -s -X POST http://127.0.0.1:8000/api/agents/confirm \
  -H 'content-type: application/json' -d '{"searchId": "<from 1>", "index": 0}'
# 3. enrich (billed — this is the only step that costs Monid credit)
curl -s -X POST http://127.0.0.1:8000/api/agents/<agentId>/enrich \
  -H 'content-type: application/json' -d '{"sources": ["mls", "social"]}'
# 4. poll, then read the record
curl -s http://127.0.0.1:8000/api/jobs/<jobId>
curl -s http://127.0.0.1:8000/api/agents/current

# optional: the cited dossier (needs SearXNG on :8888 for `searched` to be non-zero)
curl -s -X POST http://127.0.0.1:8000/api/agents/<agentId>/dossier \
  -H 'content-type: application/json' -d '{"refresh": true}'
```
