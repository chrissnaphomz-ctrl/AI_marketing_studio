# AI Marketing Studio — Specification

**Status:** working draft, derived from the implemented scripts and platform, the
captured API documentation, and the original briefs in `claude/initial_prompts/`.
It is not a client-approved specification. Anything not evidenced in the repository
is listed under [Open questions](#13-open-questions) rather than assumed.

## 1. Purpose

Given an MLS listing, produce (a) the full listing record, (b) its photo set,
(c) marketing-oriented edited images derived from those photos, and (d) a short
video reel cut from them.

The product is modelled on `https://snappy-agents-ten.vercel.app/#/studio` (the
"Studio" flow) and `https://gen.trysnaphomz.com/` (image generation). No capture or
analysis of either site exists in this repository, so their UI and interaction
requirements are **not** specified here.

## 2. Scope of this iteration

In scope: command-line data acquisition, photo download, image editing, artifacts
for inspection. The application server and UI now exist in `api/` and `web/`
(see `PLATFORM.md`) and add listing copy, video reels, and an agent profile
(FR-9); this section still describes the script stage, which remains the recorded
evidence base.

Out of scope / not started: authentication, billing, batch jobs, deployment. The
agent profile inherits that boundary — it stores one profile per deployment and
is not multi-tenant.

## 3. Inputs

A listing is identified by either:

| Input | Path | Notes |
| --- | --- | --- |
| Full address | `MLSSearch.address` | Treated as free text. Matching is fuzzy (see §7.2) |
| `listing_id` | `MLSDetail.listing_id` | The `listingId` from a prior search row; numeric |

## 4. Functional requirements

Legend: **Implemented** = code exists · **Verified** = exercised against the live
API with recorded artifacts · **Untested** = no successful exercise · **Failed** =
exercised and did not work.

### FR-1 Address search — Implemented, Verified

`POST /v2/MLSSearch` with `{"address", "size"}`, optionally `include_photos`.
Returns every listing recorded at matching addresses, in any status (sold,
cancelled, active), plus `live`, `input`, and `data[]`.

Evidence: `image_test/01_mls_search.json` (HTTP 200, `live: true`, 10 rows).

### FR-2 Detail per listing — Implemented, Verified

For each search row with a `listingId`, `POST /v2/MLSDetail` with
`{"listing_id"}` and save the response.

Evidence: `image_test/02_mls_detail_01…10_*.json`, each `statusCode: 200`,
`recordCount: 1`.

### FR-3 Detail by address — Implemented, Untested on a real address

`POST /v2/MLSDetail` with `{"address"}` returns "the most recent listing" for that
address. The only recorded attempt used a fabricated fixture address and returned
HTTP 200 with `statusCode: 404`, `errorMessage: "Address mismatch"`, `data: {}`.

Acceptance (proposed): a real address returns `statusCode: 200` with a non-empty
`data`.

### FR-4 Photo download — Implemented, Verified

For each detail record, read `media.photosList[].{resolution}` (fallback
`media.primaryListingImageUrl`), de-duplicate in order, cap with `--max-photos`,
and save to `<out>/05_photos/<listingId>_NN<suffix>`.

Authentication: `Authorization: Bearer $REALESTATE_IMAGE_TOKEN` **and** a browser
`User-Agent`. See `claude/doc/image_download_101.md`.

Evidence: 53 files, 53 saved / 0 failed, all valid JPEG. Pixel sizes range from
400×267 to 2172×1448, so `highRes` is **not** guaranteed to be the full original
resolution — some listings expose only small versions at that URL.

### FR-5 Summary artifacts — Implemented, Verified

`04_summary.json` records run metadata plus every field of the search response and
the primary detail record, flattened to dotted keys. `04_summary.txt` renders the
same data grouped by first two key levels, with list values truncated to 12 items
(text only; JSON keeps everything).

Evidence: 2,085 flattened fields in `04_summary.json`.

### FR-6 Prompted photo editing — Implemented, Verified

Send each selected photo and a user-supplied prompt to `gpt-image-2` on the
`api.freeaiapikey.com` gateway (`POST /v1/images/edits`, multipart, answered with
`data[0].b64_json`), save the returned image, and record the run.

The route answered 200 on 2026-12-09 after two failed histories: a 401 against
`api.openai.com`, then a zero-quota Gemini tier (ADR-001), then a transient 404
on the edit route. Evidence: `final_image/10630145691_01.png` (1534x1025 PNG)
from the run logged as `run_20261209T155630Z.json`.

The gateway's schema is narrower than the vendor guide and constrains this
feature: `output_format` accepts only `png`; the streaming fields are rejected
(a multipart `stream` fails `must be boolean`, `partial_images` fails `must NOT
have additional properties`), so previews are unavailable; and `size` is
advisory — output follows the source photo's aspect ratio with a long edge near
1536 px, which is why results log `returned_size` alongside the requested
`size`.

### FR-7 Run logging — Implemented, Verified (as failure records)

Each run writes `final_image/logs/run_<UTC timestamp>.json` containing start/finish
times, endpoint, model, params, and one record per photo (prompt, output path,
seconds, bytes, MIME, interaction id, usage) or an `error` field on failure.

Evidence: three logs, all error-only. One predates the current implementation; see
`image_test/final_image/logs/README.md`.

### FR-8 Video reel — Implemented, Verified

Selected photos plus a format and music style become a short MP4 with
model-written on-screen lines, cross-fades and a synthesized music bed. Engine:
`api/video.py` (`plan_reel`, `pick_photos`, `render_reel`, `caption_card`) called
from a `kind="reel"` background job in `api/app.py`.

**Inputs.** `POST /api/listings/{id}/reel` with
`{"photoIds": [...], "format": "vertical"|"landscape"|"square", "music": "warm"|"upbeat"|"cinematic"}`;
every field is optional and the defaults are `[]` / `vertical` / `warm`. The
listing must already hold 2 photos (`422` below that, before any job is queued);
the request honours `photoIds` order, ignores unknown ids, de-duplicates repeated
ids, caps at `MAX_SCENES = 8`, and falls back to
`pick_photos(store.photos_for(id), 5)` when fewer than 2 requested ids survive. An
unknown listing is `404`. The planner receives the MLS facts, the scene count, and
the saved copy's `safe_text` when one exists.

**Outputs.** `data/listings/<id>/reels/<reel_id>.mp4` (H.264 + AAC, `+faststart`)
and `<reel_id>.jpg`, a poster frame cut at 0.6 s. The reel payload carries
`width`/`height`, `seconds`, both media URLs, the `hook` and `caption`, the model
that wrote the script (`null` on fallback), and `scenes: [{line, sub, photoId, at}]`
where `at = round(index × (3.5 − 0.35), 2)` is the scene's start time in seconds.
Returned by `GET /api/listings/{id}/reel` (latest) and as the `reel` key on
`GET /api/listings/{id}`. While the job runs, `GET /api/jobs/{id}` returns
`result = {stage, progress}` — written by `render_reel`'s `on_stage` callback —
and on success `result` is the reel payload itself, so `stage`/`progress` are
absent once the job is `done`. `progress` is monotonic across the render: each
scene reports `(index+1)/(n+3)` (never the `0.0` a zero-based `index/(n+2)`
gave, which dropped the number the UI shows below the `0.05` "Planning the
script" tick), then the join and the encode fill the last two slots.

**Plan contract.** `plan_reel` sends `PLAN_PROMPT` plus a JSON facts block to the
text model and asks for strict JSON,
`{"hook", "caption", "scenes": [{"line", "sub"}]}`, with no markdown. It does not
send `response_format`: on this gateway the `openai/gpt-6.x` models reject JSON
mode with empty content and `finish_reason="length"` at any budget. A fenced
reply is unwrapped before parsing. If the gateway raises `GatewayError` or the
reply is not JSON, `_fallback_plan` supplies deterministic scenes — the listing's
city, street, price, beds/baths/sqft filled into a fixed set of generic lines —
and the payload records `model: null`. A parseable reply with too few usable
scenes is topped up from the same fallback rather than producing a shorter reel,
and still reports the text model. Model scenes are then normalised through
`_clean_line` — whitespace collapsed, edge punctuation trimmed, `line` ≤ 8 words,
`sub` ≤ 5 — and `hook` ≤ 7 words, `caption` ≤ 600 characters.

**Fair-housing rules for the on-screen lines.** The model may use only the
supplied facts — never an invented price, date, open house, feature, school, view,
renovation or square footage — and must describe the property, never its
occupants. The prompt names `family`, `safe`, `exclusive`, `desirable` and
`integrated` as forbidden. The description path's separate fair-housing audit
(`audit_copy`) does not run on reel lines: post-processing collapses whitespace,
trims leading and trailing punctuation and caps the word count, but nothing
re-checks the text against the forbidden list.

**Non-goals.** No licensed music — the bed is three ffmpeg `sine` sources mixed
per style (`warm`, `upbeat`, `cinematic`, labelled "Warm acoustic", "Upbeat",
"Cinematic" in the payload), a placeholder for a real track. No agent branding
burned in beyond one footer line, `Snappy · {agent name or office name or
"Listing"}`. No re-edit of an existing render: changing a line or the selection
means a new render, a new reel row and new files; the previous MP4 is left in
place.

**Known limitation.** A `gpt-image-2` edit is **not** a prerequisite. `pick_photos`
ranks edited photos first and `photo_file` cuts the edited file when one exists,
but both fall back to the original MLS photo, and every reel renders without any
edits. `photo_file` also prefers the original over an edited file that
`looks_like_graphic` rejects — an aspect ratio outside roughly 0.95 to 2.1, one
dominant flat colour over 45% of a thumbnail, a four-quadrant collage, or a compact
saturated red annotation — so an edit that came back as a swatch board is not used
as a frame. The same test only sinks such photos in `pick_photos`; it never removes
them, so with nothing else available a graphic is still cut. The render also needs
`ffmpeg` on `PATH` — a system binary, not a Python dependency (see `PLATFORM.md`).

Both decisions are exposed on the listing payload, not just inside the renderer:
each photo carries `cutUrl` (the file that will be cut) and `graphic` (§7.4), which
the video tab ranks and labels with, so the default pick the agent sees is
`pick_photos()`'s pick. Scoring the 20 photos of `10679227811` took about 1 s on the
first detail request in a process and nothing thereafter, because `api/video.py`
caches `looks_like_graphic` per `(path, mtime_ns, size)`.

Cost works the other way round from editing: one `gpt-image-2` edit takes 80-310 s
on the gateway, while a reel render is local CPU-bound ffmpeg work and completed in
22-24 s across repeated renders here for five scenes (1080x1920, 16.1 s of video).

Evidence: on listing `10679227811`, `render_reel` returned `{'width': 1080,
'height': 1920, 'seconds': 16.1, 'scenes': 5}`. With the deterministic planner
substituted for the gateway call, `POST /api/listings/{id}/reel` returned
`{"jobId", "status": "queued"}`, `GET /api/jobs/{id}` walked `Reading the listing` →
`Rendering scene N of 3` → `Joining the cuts` → `Encoding the MP4` and finished
`done`, and the result was a 1080x1080 `square` reel of 9.8 s with `model: null`;
`GET /api/listings/{id}/reel` returned `{"reel": null}` before that render and `404`
for an unknown listing. Against a stubbed `gateway.chat`, both `GatewayError` and a
non-JSON reply returned fallback scenes with `model: null`, while a parseable reply
with too few scenes was topped up and kept `model: openai/gpt-6.1-sol`. Reels written
by the real planner also accumulate in `data/app.db`, with their MP4s and posters
under `data/listings/10679227811/reels/`, carrying
`model: openai/gpt-6.1-sol` — working artifacts under the gitignored `data/`, not
fixtures.

### FR-9 Agent profile — Implemented, verified for the three data paths; several UI and error branches untested

The agent using the Studio identifies themselves so copy and reels carry their
name rather than the listing's. A name plus optional ZIP and brokerage is matched
against the MLS, one candidate is confirmed, and a background job then fetches
that agent's closed sales and online presence. Modules: `api/agent.py` (resolver
and portfolio), `api/monid.py` (broker transport), `api/social.py` (presence);
routes in `api/app.py`; `agents` and `agent_searches` tables in `api/store.py`;
UI at `web/app/profile/page.tsx` and `web/components/AgentProfile.tsx`.

**Two MLS surfaces, permanently (ADR-005).** Name search is `POST
/v3/MLSSearch` — `listing_agent_name` / `selling_agent_name` exist only there,
and v2 has no agent-name filter at all. The portfolio is `POST /v2/MLSSearch` —
`sold_date_min` is on v3's `UNSUPPORTED_FILTER` list and answers 400 there, while
v2 documents and serves it. This is a forced split, not a migration in progress.

**Search.** `POST /api/agents/search` accepts `{name, zip?, brokerage?}` and
requires at least two name tokens (fewer is a `422` before any call). `zip` is a
ranking hint, not a filter, and it is not sent to the vendor at all: v3's
`address` filters the *property's* address, and measured 2026-12-15 with
`"Kristie Bryant"` it cut the result count 1261 → 27 and the row sample 12 people
→ 2 while leaving `warnings[].matches` at 16 either way — no candidate gained,
the office data lost. A distant ZIP (`90210`) answered `400 WRONG_ROLE`, so half
the agent's listings disappeared from a search the page says only ranks by ZIP.
`mlsError` in the reply names a side of the deal that failed; the partial list is
still returned and the UI labels it. Candidates come
from v3's `warnings[].matches[]` — a ready-made disambiguation list that includes
deliberate near-misses — and from `data[]` only when no warnings block exists,
which is what an unambiguous name produces. The `data[]` rows are filtered by
name before becoming candidates: measured 2026-12-15, `listing_agent_name:
"Dana Whitfield"` — a name on no record — returned 6 rows owned by Janet Starr,
so an unfiltered fallback would have offered a stranger as a confirmable
profile. A row survives only when its name scores >= 0.35 against what was
typed, which keeps exact, middle-name and one-letter-typo matches. Each
candidate carries `name`,
`mlsCode`, `mlsCodes`, `boards`, `listingSideCount`, `buyerSideCount`,
`brokerage`, `city`, `state`, `zip`, `phone`, `email` and a `score`. Brokerage,
location and email are filled from a `ROW_SAMPLE = 100` row page rather than one
call per candidate — v3's agent object carries `emails[]` while `warnings[]
.matches` does not, and email is the portfolio's strongest key, so dropping it
made every profile fall back to the MLS code. Up to `MAX_FALLBACK = 4`
candidates whose rows carried no office get one small
lookup each. A v3 400 — single token, wrong agent role, no matching name — is an
answer, not a failure, so it is passed through as a `422` with the vendor's
message rather than retried.

**Confirm.** `POST /api/agents/confirm` takes `{searchId, index}`. The candidate
is read back from the stored search, never accepted from the client, so a caller
cannot hand the server an identity it was never offered. An unknown or expired
`searchId` is `404`; an out-of-range index is `422`. The chosen row becomes
`is_current = 1` and a previously confirmed row is demoted, not deleted. `GET
/api/agents/current` returns `{agent: AgentPayload | null, job: {...} | null}`
— `job` names an enrichment still queued or running, which is how the page
reattaches after a reload; that job carries no listing or photo id, so nothing
else can locate it. `DELETE
/api/agents/current` forgets every profile and returns `{ok: true}`.

**Enrich.** `POST /api/agents/{agent_id}/enrich` with optional
`{sources: ["mls","social"]}` (duplicates collapsed, an unrecognised name is a
`422` rather than widening to both halves — a typo in a social-only refresh must
not spend MLS calls, default both) queues a `kind="agent_enrich"` job and returns
`{jobId, status}`. An
unknown agent id is `404`. The MLS half takes about 5 s; the Monid half measured
25–57 s across three live passes; presence runs at most 3 sources in flight. A
request that arrives while the same profile's enrichment is still in flight
joins that job (`{"jobId": <the running one>, "reused": true}`) rather than
starting a second — measured, two clicks used to fire two billed Monid runs — and
a request for a *different* source set is a `409`. Each
half is written to the profile the moment it finishes and records its own
`mlsError` / `socialError`, and the job
still ends `done` as long as one half succeeded — only a double failure marks the
job `failed`. The UI polls `GET /api/jobs/{id}` every 3 s. Every job body runs
through one spawn wrapper that settles the job `failed` if anything escapes it,
including a `BaseException` the runner's own handler cannot catch; a missing
credential surfaces as `config.MissingKey` (a `RuntimeError`) rather than the
loader's `SystemExit`, so a deployment without `MONID_API_KEY` reports a
presence failure instead of leaving a job stuck `running` forever.

**Portfolio output.** `portfolio()` returns `matchedKey`, `counts`, `stats`,
`recentClosings`, `agentNames`, `boards`, `warnings`, `callsMade`, `floors`. Key
fallback per side is `*_agent_email` → `*_agent_mls_code` → `*_agent_phone`,
strongest first, and `matchedKey` records which one hit; the email comes from the
`ROW_SAMPLE` row page, because `warnings[].matches` does not carry one. The window
is `PORTFOLIO_MONTHS = 24` via `sold_date_min`, leases are excluded, and the whole
fetch stays inside `MAX_CALLS = 15`. Counts come from v2's `resultCount` in count
mode. `counts` is `{seller: int|null, buyer: int|null}` — a side is `null` when
the call cap was reached before that side was counted, which is *unknown*, not
zero. `floors` names the sides whose figure came from the sample instead of a
headline count: a real number, but a lower bound. The UI appends `+` when either
side is null or listed in `floors`, because a sampled side is legitimately `0`
sometimes and the value alone cannot tell the two apart. `matchedKey: null` has
four causes — a confirmed empty record, a shared phone line whose results were
discarded, a call cap that stopped the search, and a key the search never reached
— and each renders with the backend's own reason and the full `warnings` list,
never "0 closings". `stats` carries
`medianSoldPrice`, `priceRange`, `medianDom` and `sampleSize` against
`SAMPLE_SIZE = 50`; `recentClosings` is capped at `MAX_CLOSINGS = 20`.

**Presence output.** `social.presence()` returns `website`, `websiteKind`
(`personal` | `profile`), `instagramHandle` / `instagramFollowers` /
`instagramPosts30d` / `instagramPosts30dIsFloor` / `instagramEngagementRate` /
`instagramLastPostAt`, `tiktokHandle` / `tiktokFollowers`, `facebookUrl` /
`facebookFollowers`, `linkedinUrl`, `activeAdCount`, `adLinks`, `failures` and
`notes`. **A field is `null` when its source was not checked**, which is not `0`;
the UI prints the `notes` reason — "Not checked", "Not found", "Couldn't check" —
for `null` and a real zero for `0`. `activeAdCount` follows that rule strictly:
only the actor's own `ADS_NOT_FOUND` item, or a list of real ad items, is an
answer. A null output, an empty list or a non-list body says nothing was read,
so it is a recorded `failures[]` entry with the note "Couldn't check" rather
than a "0 active" the rep would read as "this agent runs no ads". A handle is
only accepted when it plausibly names the agent, and association and directory
hosts (HAR, ABOR, ACTRIS, ZoomInfo and similar) are blocked outright after one
early run attributed the Houston Association of REALTORS' own accounts to an
Austin agent. Fetching is SSRF-guarded (resolved-address check, redirects followed
by hand, max 5), with a 15 s timeout and a 2 MB HTML cap. Discovery is the cheap
route only: `discover_handles()` searches the web for the agent's own site and
reads whatever it links to, plus identity-cross-checked searches for Instagram,
TikTok and Facebook. Monid/context.dev and the hosted SearXNG MCP tool are
queried in parallel and URL-deduplicated into the same candidate set. LinkedIn
prefers Monid's
structured actor and uses the verified web search as a fallback.
An exact full name, a name-bearing handle and professional/brokerage/location
context can attribute a result without a phone in the snippet; a matching phone
remains decisive when present. The paid
people-enrichment lookup that would find a handle from a bare name (PDL, Apollo)
is the designed swap point inside that function and is **not** built. A missing
handle is explained in `notes` rather than left as a bare `null` — "Not found",
"Couldn't check" and "Not confirmed" are three different answers the UI shows
verbatim.

**Where the profile is used.** The reel footer takes the confirmed agent's name
(`.strip()`ed, so whitespace falls through), then the listing's MLS agent, then
the office, then the literal `Listing` — `Snappy · <name>`. `write_description()`
receives the confirmed row and adds at most three facts — name, brokerage, and a
service area taken from the cities in the portfolio's recent closings — plus an
explicit ban on experience, awards, rankings, production figures, testimonials
and any byline or contact block. Copy is agent-aware but not agent-branded. The
Studio home page shows an "Acting as" line linking to `/profile`, or an invitation
to set one up.

**Not built (deliberate, see `docs/PLAN-agent-profile.md` §15).** No
authentication — one profile per deployment, and the last confirmed one wins. No
multi-tenant storage. No licence number: it is not in the MLS feed, and the only
catalog route to it is a paid Zillow snapshot that is not built. No PDF export.

**Evidence.** Live against the shared key: v3 name search for
`{name: "Kristie Bryant", zip: "78704", brokerage: "Best of Austin Living"}`
returned 12 ranked candidates with the right person first (MLS code `672199`,
score 1.3), the same agent's other three MLS codes next, `Christie Bryant` at
0.35, and seven near-misses at 0.15 behind; v3 answered `recordCount 0`,
`resultCount 133`. The v2 portfolio job recorded `matchedKey: "mls_code"`,
`counts {seller: 26, buyer: 11}`, `stats {medianSoldPrice: 665000, priceRange:
[225000, 2499000], medianDom: 78, sampleSize: 34}`, 20 recent closings through
2025-10-02, `boards ["TXAUSTIN","TXSABOR"]`, `callsMade: 4` — which confirms
`sold_date_min`, `exclude` and `resultCount` all work on the live v2 feed. Monid
presence ran live and paid, leaving request/output pairs in the paid-call log for
five distinct endpoints; three measured passes took 25 s, 33 s and 57 s for five
calls each. The final replay for Kristie Bryant found her brokerage profile page as
`website` and left every social handle `null` with no failures. The route error
matrix was exercised on a local instance:
`422` for a single-token name and a bad ZIP, `404` for an unknown `searchId`,
`404` for `/enrich` on an unknown id, `200` on `DELETE`, then search → confirm →
enrich → job all `200`. A live `write_description()` run against listing
`10679227811` with the confirmed profile returned a draft with no byline, no
brokerage mention and no invented credentials; `audit_copy` made 0 edits.
Boot against an empty database creates both new tables.

**Untested.** The Monid
`COMPLETED` + `providerResponse.httpStatus: 404` "not found, not a failure" path
and the `status: "BLOCKED"` under HTTP 200 path (both implemented and stub-tested,
neither recorded from a live run). The v3 `sold_date_min` → `400
UNSUPPORTED_FILTER` answer itself, which is asserted from the vendor's error
catalog and was never probed. `MLS_PLAN_REQUIRED` / `AUTH_SCOPE_UNAUTHORIZED`,
also only via mocks. The reel footer and the copy agent block with a confirmed
profile are wired but no post-change reel render is recorded. `/profile` at
390 px was not measured. `MONID_API_KEY` is declared in `render.yaml` and
`docker-compose.yml`, but no deploy has been run with it provisioned. The
hosted API uses that same Monid connection for public-record search; local
Compose can use SearXNG first.

## 5. Command contracts

Authoritative flag list is each script's `--help`. Contract details that are not
obvious from help text:

`image_test/test_mls_address.py`

- `--out-dir` is resolved **against the script's own directory** (`image_test/`),
  not the shell's working directory. The default value `image_test` therefore
  writes to `image_test/image_test/`; use `--out-dir .` to write into
  `image_test/`.
- `--size` 1–250 (record mode). `--max-photos 0` means all.
- `--key-var` / `--image-key-var` select which `.env` names hold the API key and
  the CDN token.
- `--photos` adds `include_photos` to the search request; `--download-photos` is
  what actually fetches image files.
- Exit code 0 when at least one listing or a primary detail was found, else 1.

`image_test/final_image/enhance_images.py`

- Reads photos from `image_test/05_photos` by default; `--images` matches a stem,
  filename, or glob.
- Without `--prompt` it prompts interactively and requires a TTY.
- Output collision becomes `<stem>_v2.<ext>` unless `--overwrite`.
- `--dry-run` prints the request body with the base64 payload replaced by its
  length, and calls nothing.
- A request timeout ends the run immediately (exit 1); other per-photo failures
  are logged and the run continues, exiting 1 at the end.

## 6. Configuration

Both scripts call `env_config.load_key()`, so the lookup behaviour is identical.
Precedence, highest first:

1. the process environment
2. `.env` next to the calling script (`image_test/.env` for the MLS script,
   `final_image/.env` for the image script)
3. `image_test/.env`
4. the repo-root `.env`

Duplicate paths are collapsed and the first file holding the variable wins. A
missing variable exits with status 1 and lists the paths searched; values are never
printed. A single repo-root `.env` therefore serves both scripts.

| Variable | Consumer | Purpose |
| --- | --- | --- |
| `REAPI_KEY` | MLS script, `api/mls.py`, `api/agent.py` | `x-api-key` for both MLS endpoints — v2 for the platform and the portfolio, v3 for the agent name search |
| `REALESTATE_IMAGE_TOKEN` | MLS script | Bearer token for the photo CDN (distinct credential) |
| `API_TEST_KEY` | Image script, `api/gateway.py` | `Authorization: Bearer` for the `api.freeaiapikey.com` gateway (`gpt-image-2` and the text models) |
| `SNAPHOMZ_API_KEY_IMAGE` | none | Unused since the 2026-12-05 rewrite; was `x-goog-api-key` for Gemini |
| `MONID_API_KEY` | `api/monid.py` | Bearer token for `api.monid.ai`; billed per run. Required for the agent presence half only |
| `SEARXNG_URL` | `api/mcp_web.py` | Free self-hosted metasearch used through MCP; defaults to `http://127.0.0.1:8888` |
| `MONID_BASE_URL` | `api/config.py` | Optional. Defaults to `https://api.monid.ai`. Not a secret |
| `AMS_PAID_LOG_DIR` | `api/config.py` | Optional. Where each paid Monid call's request and output is written; defaults to `data/paid-calls/` |
| `AMS_AGENT_TIMEOUT` | `api/config.py` | Optional, default 180. Read into `MONID_TIMEOUT_S`, which `monid.run` uses as the default poll deadline (`max_wait`) for one billed call |

`api/config.py` imports the same `env_config` helper, so the platform and the
scripts share one precedence rule.

**MCP search.** There is no research endpoint; the two features that need
public evidence call the MCP toolbox inside their own jobs — `api/dossier.py`
for the cited profile and the presence checks in `api/social.py`. The default
catalog is `search.web_search` (parallel SearXNG and Monid, merged by URL) plus `fetch.fetch`
(official MCP Fetch server over stdio). Search snippets cannot be cited as
evidence: a page has to be fetched, comparisons need at least two when
possible, paginated chunks of one URL are merged, and only source IDs backed by
fetched URLs become links. Tool/page content is explicitly treated as untrusted
against prompt injection. `AMS_MCP_SERVERS` can add operator-trusted stdio or
Streamable HTTP servers without code changes.

## 7. Data contracts

### 7.1 Response envelopes

Both MLS endpoints return HTTP 200 with a body-level status:

```
MLSSearch : { live, input, data: [ row, … ] }
row       : { listingId, priorListingId, id, modificationTimestamp, listing: {…} }
MLSDetail : { live, input, data: {…}, recordCount, statusCode, statusMessage,
              errorMessage?, requestExecutionTimeMS }
```

**HTTP 200 does not imply success.** `statusCode` and the presence of `data` are
the real signals. Detail records are flat (`data.address`, `data.property`,
`data.schools`, `data.media`, `data.openHouses`, …); search rows nest the listing
under `listing`, and use `listing.address.unparsedAddress` for the street line.

### 7.2 Address matching

`MLSSearch` matches loosely: a non-existent address still returns listings sharing
a house number or ZIP. The script strips unit/suffix words, requires every
remaining street-name word to appear in the row, and reports non-matching rows as
**off-target** rather than dropping them.

Fixture example: searching `123 Main St, Austin, TX 78704` returns a row for
`123 Havana ST`; 6 of 10 rows are off-target and FR-3 returns "Address mismatch".
This is expected behaviour for a fabricated address, not a defect.

### 7.3 Photos

```
media: { primaryListingImageUrl, photosCount,
         photosList: [ { highRes, midRes, lowRes }, … ] }
```

`highRes` is meant to be the largest JPEG the MLS/CDN holds; `midRes`/`lowRes` are
`?w=` resized variants of the same image. Observed files as small as 400×267 show
that "largest available" is not the same as "original resolution" for every listing.
The CDN checks `Content-Type`; a `403 text/html` body is a Cloudflare challenge and
must not be saved as an image.

### 7.4 Listing payload — `photos[]`

`GET /api/listings/{id}` — and the photos in the `POST /api/lookup` reply — carry
each stored photo as `id`, `idx`, `url`, `editedUrl`, `editPrompt`, `width`,
`height`, plus two read-only fields computed by `photo_payload()` in `api/app.py`:

| Field | Meaning |
| --- | --- |
| `cutUrl` | The file the reel renderer will actually cut from: normally the edit, the original MLS photo when the edit is unusable, and the original when no edit exists |
| `graphic` | Boolean; `true` when `looks_like_graphic()` rejects the cut file — floor plans, annotated aerials, swatch or collage boards |

`cutUrl` comes from `video.photo_file()`, `graphic` from `video.looks_like_graphic()`,
so the field the UI ranks on and the frame the renderer cuts are decided by the same
code path. `looks_like_graphic` rejects a cut file whose aspect ratio is outside
about 0.95–2.1, that is more than 45% one flat colour on a 64×42 thumbnail, that
scores as a four-quadrant collage, or that carries a compact saturated red
annotation. `pick_photos` sinks a graphic to the end of its ranking but never drops
it, so a listing with nothing else still renders. A photo with no readable file on
disk yields `cutUrl: null` and `graphic: true` rather than an error.

The UI's default five-photo pick re-implements `pick_photos()` in
`web/components/VideoStudio.tsx` from these two fields — `graphic` last, then edited
before unedited, then MLS order — and draws each thumbnail from `cutUrl` with a small
`graphic` tag, so the selection shown matches the frames that will be cut.

`looks_like_graphic` is cached in `api/video.py` per `(path, mtime_ns, size)`. One
detail request scores every photo twice — once for `cutUrl`, once for `graphic` —
which is why the cache exists. Measured on listing `10679227811`: the first request
in a process, 20 photos, about 1 s; 1 of the 20 is graphic (`10679227811_02`, the
red-arrow aerial); photo `_19`'s edit returned a swatch board, so its `cutUrl` is the
original while `_03` and `_05` cut from their edits.

## 8. Error handling

| Condition | Behaviour |
| --- | --- |
| MLS HTTP error / non-JSON | Saved into the artifact as `httpStatus` + error body; run continues |
| Detail `statusCode != 200` | File still written; console note; summary may lack a primary detail |
| CDN challenge or failure | Per-photo failure counted; run continues |
| Gateway network error / 408/409/429/5xx | Up to 3 attempts total with backoff |
| Gateway 400 naming `stream`/`partial_images` | One retry without the preview fields |
| Gateway 404/405 on `/images/edits` | Reported as a gateway blip or wrong `--base-url`; the route is live |
| Gateway timeout | Run aborts; partial results are still logged |
| Reel listing unknown | `POST`/`GET /api/listings/{id}/reel` return `404` |
| Reel with fewer than 2 photos | `POST` returns `422` before any job is queued |
| Reel with an unknown `format` or `music` | `422` from the request model's `pattern`; no job is created |
| Reel render fails (no `ffmpeg`, missing photo file, `ffmpeg` non-zero exit) | Job goes `failed` with `error`; `VideoError` carries the last six lines of `ffmpeg`'s stderr, and the stored message is capped at 500 characters |
| Reel plan fails (gateway error, non-JSON reply) | Not a failure: `_fallback_plan` supplies deterministic scenes and the payload's `model` is `null` |
| Photo has no readable file when the listing payload is built | `cutUrl: null`, `graphic: true` — the photo stays in `photos[]`, and a reel that selects it fails the job rather than rendering a placeholder |
| Agent search with fewer than two name tokens | `422` with "enter the agent's first and last name"; no MLS call is made |
| Agent search answered by a v3 `400` (unknown name, wrong agent role) | `422` carrying the vendor's message verbatim — a 400 from v3 is an answer, not a failure, and is not retried |
| Agent confirm with an unknown or expired `searchId` | `404`; an out-of-range candidate index is `422` |
| Agent `/enrich` on an unknown id | `404` before any job is queued |
| One enrichment half fails | Recorded on the profile as `mlsError` or `socialError`; the other half is kept and the job ends `done` |
| Both enrichment halves fail | Job goes `failed` with both messages, because one combined message cannot say which half is stale |
| Monid HTTP 402, or a `200` run carrying `status: "BLOCKED"` | Surfaces as a billing/funds message (`MonidFundsError`), not a retry loop |
| Monid run `COMPLETED` with `providerResponse.httpStatus: 404` | "Not found", not a failure — the source answered and had nothing |
| Monid failure while fetching presence | `failures[]` entry with source and reason; the profile keeps every `null` for what was not checked |
| Portfolio call cap reached before a side was counted | That side's count is `null`, not `0`; the UI renders the total as a floor with a trailing `+` |
| No closed sale matched any identifier | `matchedKey: null` and the mismatch sentence, never "0 closings" |

## 9. Output artifacts

| File | Content |
| --- | --- |
| `01_mls_search.json` | Request payload, HTTP status, full search response |
| `02_mls_detail_NN_<listingId>.json` | One per search row: request, status, response |
| `03_mls_detail_by_address.json` | Detail-by-address request and response |
| `04_summary.json` | Run metadata + flattened fields |
| `04_summary.txt` | Human-readable grouped dump, list values capped at 12 |
| `05_photos/<listingId>_NN.<ext>` | Downloaded photos; extension from the source URL |
| `final_image/<stem>.<ext>` (+ `_v2…`) | Edited images |
| `final_image/logs/run_<timestamp>.json` | Per-run log |
| `data/listings/<id>/reels/<reel_id>.mp4` | Rendered reel (H.264 + AAC) |
| `data/listings/<id>/reels/<reel_id>.jpg` | Poster frame of that reel |
| `data/paid-calls/<timestamp>-<provider>-<endpoint>-{request,output}.json` | One pair per billed Monid call, written before the run and after it returns; best-effort, so a write failure never breaks the call |

## 10. Non-functional notes

- MLS script is standard library only; image script requires `requests`.
- Editing is sequential and blocking: one HTTP request per photo, 120 s default.
- Reel rendering shells out to the system `ffmpeg`; five scenes measured at 22-24 s.
- Agent enrichment is bounded by construction: `MAX_CALLS = 15` MLS calls per
  portfolio, one 100-row page for candidate offices plus at most four office
  lookups, and at most 3 concurrent presence sources. Monid calls are billed, so
  every one writes its request and output to `AMS_PAID_LOG_DIR` before and after.
- No concurrency, retries for MLS calls, caching, or resumability.
- No tests, linter, or packaging configuration exists.

## 11. Sample data

`image_test/` holds one run (2026-12-03) for the fabricated address above:
10 listings, 53 photos, 2,085 flattened fields. It is gitignored sample data,
preserved on disk, not a fixture with expected outputs. Regenerate with:

```bash
python3 image_test/test_mls_address.py --address "<real address>" \
  --download-photos --size 10 --max-photos 10 --out-dir .
```

## 12. Status matrix

| Area | State |
| --- | --- |
| Search, detail, summary, photos | Implemented and verified |
| Detail-by-address on a real address | Untested |
| `gpt-image-2` editing | Implemented, verified — 1 image, 745 s incl. two connection retries |
| Video reel | Implemented, verified — 5 scenes, 16.1 s of 1080x1920 MP4 in 22-24 s; all three formats rendered through the job API (`vertical` 1080x1920 16.1 s, `landscape` 1920x1080 9.8 s, `square` 1080x1080); `ffprobe` confirms H.264 + AAC; plan fallback exercised |
| Photo `cutUrl` / `graphic` fields | Implemented, verified on `10679227811` — 1 of 20 flagged graphic, one swatch-board edit cut from its original, detail request ~1 s cold |
| Agent name search (v3) | Implemented, verified live — 12 ranked candidates for "Kristie Bryant" + ZIP, right person first at MLS code `672199`; `resultCount 133` against `recordCount 0` |
| Agent portfolio (v2) | Implemented, verified live — `matchedKey "mls_code"`, 26 seller / 11 buyer, median $665,000 over 34 sales, 20 closings, 4 calls |
| Agent presence (Monid) | Implemented, verified live and paid — request/output pairs logged for five endpoints, three passes measured at 25 s, 33 s and 57 s; the run that attributed HAR's own accounts to an Austin agent found and fixed the association-host gap |
| Agent `data[]` fallback for an unambiguous name | Implemented, verified live — `"Dana Whitfield"` (on no record) returns 6 rows owned by Janet Starr, now filtered out by name; `"Marcus Delgado"` returns the typo's real `Marcos Delgado` hits through the same path |
| Monid `COMPLETED` + `httpStatus: 404`, and `BLOCKED` under `200` | Implemented and stub-tested; no live record |
| v3 rejecting `sold_date_min` with `400 UNSUPPORTED_FILTER` | Assumed from the vendor error catalog; never probed |
| Agent profile UI | Implemented and loaded (`GET /profile 200`); the 3 s job poll, the "Not checked" and floor-count renders, and 390 px width are unmeasured |
| Reel footer and copy with a confirmed profile | Wired in `app.py` / `gateway.py`; the copy path was run live against `10679227811` (no byline, no brokerage, `audit_copy` 0 edits); no post-change reel render is recorded |
| Image response parsing, retry/abort paths | Parsing verified; abort-on-timeout still unexercised |
| UI / application | Implemented, verified in a headless browser — all three tabs render without console errors, the reel plays and is adopted at its own format/aspect, Download MP4 fires a real download named `<reel_id>.mp4`, Copy caption writes the caption to the clipboard, range requests answer `206` through the Next rewrite, and 390 px width has no horizontal scroll |

## 13. Open questions

1. What must the Studio flow replicate — screens, generated copy, output format?
   Nothing from the reference sites is captured in the repo.
2. What defines acceptance for an edited image ("marketing-grade")?
3. ~~Which image model/tier is intended now that Gemini Free Tier returns
   `limit: 0`?~~ Answered: `gpt-image-2` on the `api.freeaiapikey.com` gateway
   works. Open sub-question: the gateway ignores `size` and offers no streaming,
   both of which the brief asked for — is that acceptable, or does the provider
   need to change?
4. Should address lookup prefer the detail-by-address shortcut or the search →
   per-listing path when both succeed?
5. Should gitignored sample artifacts and run logs be archived elsewhere before any
   cleanup? They are preserved on disk but not in version control.
6. Should presence read a price before spending? `monid.inspect()` is free and
   exists, but no shipping path calls it — the agent profile pays without first
   asking what the call costs. Wiring it is a small change and would also give a
   measured poll deadline instead of the constant `AMS_AGENT_TIMEOUT`.
7. Should handle discovery be upgraded to a paid people-enrichment lookup? The
   seam exists (`discover_handles()`), and the cheap route finds a handle only
   when the agent's own site links it or a phone number confirms the account. PDL
   at $0.28 per call is roughly 300× an Instagram profile scrape and was never
   probed against real agents.

## 14. Related documents

- [README.md](../README.md) — overview and quick start
- [PLATFORM.md](../PLATFORM.md) — the `api/` + `web/` platform: endpoints, reel renderer, run instructions
- [docs/DECISIONS.md](DECISIONS.md) — decision records; ADR-005 is the permanent
  v2/v3 split behind FR-9
- [docs/PLAN-agent-profile.md](PLAN-agent-profile.md) — the agent profile's design
  record, including the spend rules and §15's deliberate exclusions
- [CLAUDE.md](../CLAUDE.md) — operational notes for Claude Code
- [claude/doc/image_download_101.md](../claude/doc/image_download_101.md) — CDN authentication, verified empirically
- [claude/context/](../claude/context/) — captured vendor API docs
