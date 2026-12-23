# AI Marketing Studio — platform

Four features on top of the existing MLS pipeline:

1. **Listing description** — the MLS record and the agent's notes become marketing copy in a chosen voice, then a fair-housing pass flags and rewrites protected-class language.
2. **Photo editor** — an MLS photo plus a prompt (or the Brighten/HDR preset) becomes an edited image via `gpt-image-2`.
3. **Video reel** — selected photos become a short MP4 (vertical, landscape or square) with model-written on-screen lines, cross-fades, and a synthesized music bed.
4. **Agent profile** — the agent using the Studio names themselves, confirms which MLS record is theirs, and the app pulls their closed sales and online presence. See [Agent profile](#agent-profile).

## Architecture

```
web/   Next.js 16 (App Router, TS, Tailwind 4)   :3000
api/   FastAPI + SQLite                          :8000
data/  downloaded photos, edited images, rendered reels, app.db, paid-calls/
```

Next rewrites `/api/*` and `/media/*` to the Python service, so the browser
talks to one origin. Server components call the API directly (they cannot use
relative URLs).

| Endpoint | What it does |
| --- | --- |
| `POST /api/lookup` | address or MLS id → normalized property + photos on disk |
| `GET /api/listings/{id}` | stored listing, photos, saved copy, job history, latest reel |
| `POST /api/listings/{id}/describe` | draft + fair-housing audit |
| `POST /api/photos/{photo_id}/edit` | starts a background edit job |
| `POST /api/listings/{id}/reel` | starts a background reel render job |
| `GET /api/listings/{id}/reel` | latest rendered reel for the listing, or `null` |
| `GET /api/jobs/{id}` | job status + edited image URL, or the finished reel payload |
| `POST /api/agents/search` | name (+ optional ZIP and brokerage) → ranked MLS candidates |
| `POST /api/agents/confirm` | `{searchId, index}` → that candidate becomes the current profile |
| `GET /api/agents/current` | current profile with closed sales, online presence and timestamps, or `null`; `job` names an enrichment still running so a reloaded page reattaches |
| `DELETE /api/agents/current` | forget every stored profile |
| `POST /api/agents/{id}/enrich` | starts the closed-sales + presence background job |
| `POST /api/agents/{id}/dossier` | starts the cited public-record write-up; `{refresh: true}` rebuilds one already stored |
| `GET /api/agents/{id}/marketing` | saved portfolio draft + presence strategy and an in-flight `jobId` |
| `POST /api/agents/{id}/marketing` | generate both as a background job; `{refresh: true}` regenerates without discarding the previous result on failure |
| `GET /api/agents/{id}/skill-campaign` | the stored seven-day skill plan, plus any generation running now so a reloaded page reattaches |
| `POST /api/agents/{id}/skill-campaign` | build (or join) the seven-day plan as a background job; nothing is stored unless every quality gate passes |
| `POST /api/agents/{id}/skill-campaign/days/{n}/image` | generate one piece — `{pieceId, refresh, quality}` — as a background job; `pieceId` is `static`, `post`, `email`, `slide-N` or `frame-N`, and only one image job runs per agent (`409` for a different piece) |
| `GET /api/agents/{id}/skill-campaign/stream?jobId=…` | server-sent events for one run: the context, the outline, then each day as it is written, then `saved`, `done` or `failed` (see below) |
| `GET /api/agents/{id}/skill-campaign/export` | the seven-day plan as one self-contained HTML page |

Image edits take 80–310 s on this gateway, so they run as jobs with polling
rather than a blocking request. Reloading the page reattaches to a running job.
Reel renders are jobs too: while one runs, `GET /api/jobs/{id}` carries
`result.stage` (a human-readable step) and `result.progress` (0–1), which the
video tab polls every 2 s. The finished job's `result` is the reel payload itself.

The seven-day plan writes one day per model call, up to `AMS_CAMPAIGN_DAY_WORKERS`
(five by default) at once, and copies each finished piece into the job row. The email
sequence and the channel playbooks read the context rather than the written days, so
they run alongside the day calls and the plan waits on its slowest stage instead of the
sum of them. `GET /api/agents/{id}/skill-campaign/stream` forwards that row as
`text/event-stream`, so a page shows the week appearing one day at a time instead of
waiting for the whole run:

```
event: stage    {"stage": "days 3 of 7", "progress": 0.4}
event: context  {"context": {…}}          # once, after S0
event: outline  {"slots": [{…}, …]}       # once, before any day's copy exists
event: day      {"day": {…}, "repaired": false}   # once per finished day
event: saved    {"days": 7}               # the gates passed and the plan is stored
event: done     {"days": 7, "media": {…}, "imageJobId": "…", "passed": true}
event: failed   {"error": "…", "report": {…}}     # nothing was saved
```

Everything before `saved` is a draft and is labelled as one in the UI; the page
renders the stored campaign (not the draft) once `saved` arrives.

**Artwork is a second job.** `done` above means the week is written and usable: the plan
job hands the visuals to a `skill_campaign_images` job (`imageJobId`) and ends, instead
of staying in "building" for an image phase that measured 204 s of a 377 s build. That
job publishes `Creating campaign visuals (n of m)` on its own row, which
`GET /api/jobs/{id}/stream` forwards, so each card's image appears as it lands. It draws
one visual per day before any day's second, so the week fills in evenly rather than
finishing day 1 first.

A `: ping` comment every
10 s keeps proxies from idling out, and each connection is closed after 30 s
(`event: end`) because `uvicorn --reload` waits for open connections before it
restarts — the browser reconnects on its own and the route replays what the new
connection missed. A `Cache-Control: no-transform` header is required: without
it the Next dev server gzips the response and the browser buffers every frame.
The route polls the job row itself, so a client that connects late replays what
has been produced so far, and a reload resumes mid-run. `web/lib/api.ts` falls
back to the 2.5 s job poll if the stream cannot be established (`EventSource`
unsupported, or no frame for 12 s after a disconnect), and the job row carries
the same `context` / `outline` / `draftDays` fields.

Each generated image is a **finished creative, not a background plate**:
`_skill_image_prompt` hands the model the day's objective, platform, audience, the exact
headline and supporting copy, the verified MLS figures (counts, stats, up to six recent
closings) and the agent's branding, and asks it to typeset and lay the whole piece out so
the file can be published as returned. The UI therefore shows the artwork as it is and
keeps the copy beside it for reuse in the caption instead of layering it back over the
image. Only reel scene footage keeps legible text out of frame, because the reel
typesets its overlays itself. The stored `negative` on older plans is deliberately not
sent any more — it forbade lettering. The one subject the prompt still refuses to render
is the agent's own face: a plan's `visual` direction may put the agent at a desk, and the
model will happily invent a photoreal stand-in, so `_IMAGE_CRAFT` supersedes any direction
that puts the agent in frame and an `Override:` paragraph after the direction asks for
hands, a desk, a rear silhouette or the room instead.

## Portfolio draft and presence strategy

The profile's **Your next step** panel generates a one-page website and a 30-day
presence strategy from the saved agent record, portfolio, presence and public summary.
`api/marketing.py` requests structured copy and validates it; `api/marketing_templates.py`
escapes it into responsive, self-contained HTML documents. The UI opens each document in a
new tab and offers an HTML download; it does not publish a public site. Portfolio pages
include up to six selected, role-labelled closed sales when the MLS portfolio has a match.
Both routes render the saved copy through the current templates, so design improvements also
apply to existing drafts without a model call. Review facts, contact details, permissions and
required brokerage disclosures before publishing. The strategy separates saved observations,
actions and measures, with weekly deliverables, content briefs and a baseline/review checklist.
New generation requests consistent activity targets and treats blocked pages, uncertain
ownership and historical agent statistics conservatively. No additional MLS/Monid lookup is made;
one configured text-model call is used. The latest result is saved per agent; polling
reattaches after reload. Regeneration replaces it only after success.

## Run it

```bash
# terminal 1 — API (from the repo root; uvicorn lives in the repo's venv)
cd ~/work/AI_marketing_studio
.venv/bin/uvicorn api.app:app --reload --port 8000

# terminal 2 — web
cd ~/work/AI_marketing_studio/web
npm run dev
```

Open <http://localhost:3000>, enter an MLS id or a street address, then use the
three tabs: **Description**, **Photo editor**, **Video reel**. For the reel, press
**Make the video** — the job takes 22–24 s for five scenes and the finished MP4
appears in the phone preview with **Download MP4** and **Copy caption**. The
"Acting as …" line above the lookup box links to `/profile`; set a profile first
if you want the reel footer and the copy to carry your name instead of the
listing agent's.

The API dependencies are installed in the repo-root `.venv` (FastAPI 0.168,
Pillow 13); `uvicorn` is not on the system `PATH`, so invoke it from `.venv/bin/`.
Video reels additionally need `ffmpeg` on `PATH` (`/usr/bin/ffmpeg` here),
installed through the system package manager; nothing in this repo installs it.

Credentials come from the repo-root `.env` via `env_config.py`: `REAPI_KEY`
(MLS, both v2 and v3), `REALESTATE_IMAGE_TOKEN` (photo CDN), `API_TEST_KEY`
(gateway), `MONID_API_KEY` (agent presence). Optional: `SEARXNG_URL` points to
the free self-hosted metasearch used by the local MCP research server (Compose
and the Render Blueprint set it automatically); `MONID_BASE_URL`
(defaults to `https://api.monid.ai`) and `AMS_PAID_LOG_DIR` (defaults to
`data/paid-calls/`).

## Local MCP search

The public-record work runs on two local MCP servers rather than a search
subscription; there is no HTTP route for it:

- `search.web_search` — SearXNG and hosted Monid in parallel, merged by URL;
- `fetch.fetch` — the official open-source `mcp-server-fetch`, launched over
  stdio for each session and respecting robots.txt and private-IP protections.

`api/research_mcp.py` combines them into one toolbox, and the two features that
need evidence call it inside their own jobs: `api/dossier.py` (the cited
public-record profile) and the presence checks in `api/social.py`. Searches
return snippets only, so a claim needs a fetched page behind it, and page text
is treated as untrusted evidence rather than instructions. Compose starts
SearXNG on `127.0.0.1:8888`; the Render Blueprint creates the hosted search
service and wires its hostname into the API.
Additional operator-trusted stdio or Streamable HTTP MCP servers can be supplied
through `AMS_MCP_SERVERS` as a JSON array.

`--reload` restarts the child process on every edit under `api/`, and a restart
resets in-flight connections. A lookup sent through the Next proxy at that
moment fails with Next's own plain-text `Internal Server Error` (its dev log
says `Failed to proxy ... socket hang up`, `ECONNRESET`) even though the same
request succeeds a second later. Measured 2026-12-15: forcing a reload mid-request
reproduced it; idle gaps of 12/20/35/50 s before the same POST did not, so it is
the restart, not keep-alive (uvicorn still closes idle sockets after its default
5 s). `web/lib/api.ts` retries once when a 5xx body is not JSON — the API always
answers errors as JSON `{"detail": ...}`, so a non-JSON 5xx can only be the
proxy page. If you see a one-off "Internal Server Error" while editing `api/`,
that is this. If it persists, the backend itself is failing and the API log has
the traceback.

## Input rules

The lookup accepts either an **MLS listing id** (6+ digits) or a **street
address**. A bare house number is not enough — MLS search is fuzzy and will
return every listing sharing that number or ZIP; the API filters candidates by
street name and refuses to guess when none match.

## What the gateway allows (measured 2026-12-09)

The image model on `api.freeaiapikey.com` is narrower than its vendor docs:

- `output_format` — `png` only; `jpeg`/`webp` are rejected with HTTP 400.
- No streaming — `stream` and `partial_images` are rejected outright.
- `size` is advisory — output keeps the source aspect ratio, ~1536 px long edge.
- Latency 80–310 s per edit; `--quality low` is the only practical default.

The text models reason before answering and that reasoning bills against
`max_tokens`, so a small budget returns empty content. `api/gateway.py` sends
8000 with `reasoning_effort=low`, which finishes in 4–18 s.

Do not send `response_format` / JSON mode. The `openai/gpt-6.x` models answer
it with empty content and `finish_reason="length"` in under 2 s at any budget
(1200–20000), with no reasoning counted — a rejected reply, not a truncated one.
`gateway.chat()` therefore never sets it; callers that want JSON say so in the
prompt and strip a ```` ``` ```` fence.

## Photos payload

`GET /api/listings/{id}` (and the `lookup` reply) returns `photos[]`:

| Field | Meaning |
| --- | --- |
| `id`, `idx` | `{listing_id}_{NN}` and the 1-based MLS position |
| `url` | the original MLS file under `/media/…/photos/` |
| `editedUrl`, `editPrompt` | the `gpt-image-2` edit and the prompt behind it, or `null` |
| `width`, `height` | pixels of the original |
| `cutUrl` | the file the reel renderer will actually cut from |
| `graphic` | `true` when the cut file is not a photograph |

`cutUrl` and `graphic` come from `photo_payload()` in `api/app.py` via
`video.photo_file()` and `video.looks_like_graphic()`, so the thumbnail the UI shows
is the same file the renderer cuts, and both rank on the same verdict. `cutUrl` is
the edit when one exists and is usable, and the original otherwise — including when
no edit exists. `graphic` marks floor plans, annotated aerials and swatch or collage
boards: the cut file's aspect ratio outside roughly 0.95–2.1, one flat colour over
45% of a 64×42 thumbnail, a four-quadrant collage, or a compact saturated red
annotation. `pick_photos` ranks such photos last but never removes them, so a
listing of nothing but graphics still renders.

`looks_like_graphic` is cached in `api/video.py` per `(path, mtime_ns, size)`,
because one detail request scores every photo twice — once to choose `cutUrl`, once
for `graphic`. On listing `10679227811` (20 photos) the first detail request in a
process took about 1 s; repeats come from the cache. 1 of those 20 is graphic
(`10679227811_02`, a red-arrow aerial). Photo `_19`'s edit came back as a swatch
board, so its `cutUrl` is the original, while `_03` and `_05` cut from their edits.

## Video reel

`api/video.py` plans and renders property reels. Video generation starts only
when you select **Make the video** (`POST /api/listings/{id}/reel`). Opening the
Video reel tab reads saved output and job status; it does not start a render.

- **ffmpeg is a system dependency.** The renderer shells out to `ffmpeg`
  resolved from `PATH` (`/usr/bin/ffmpeg` here) and raises `VideoError` when it
  is absent. `ffprobe` sits beside it at `/usr/bin/ffprobe` but the renderer
  never calls it. No Python wrapper is bundled: a pip install of the ffmpeg
  wheel failed behind this network, so `imageio-ffmpeg` is not used — it is not
  in `api/requirements.txt` and not installed in the venv.
- **Timing.** Each scene is `SCENE_S = 3.5` s; consecutive scenes overlap by
  `FADE_S = 0.35` s, so starts are 3.15 s apart and an n-scene reel runs
  `n × 3.5 − (n−1) × 0.35` s (five scenes → 16.1 s). 30 fps.
- **Formats.** `vertical` 1080x1920, `landscape` 1920x1080, `square` 1080x1080.
- **The music bed is synthesized, not licensed.** `_music_bed()` mixes three
  ffmpeg `sine` sources into a quiet chord, one pitch set and tremolo rate per
  style (`warm`, `upbeat`, `cinematic`), with a 1.2 s fade in and 1.4 s fade
  out. Treat it as a placeholder for a real track.
- **Captions are baked into the frames.** Pillow draws each card — scrim,
  headline, lime fact pill, footer — to a transparent PNG, and ffmpeg overlays
  it on the Ken Burns move. The fonts are the Geist files in `api/assets/`:
  `Geist-SemiBold.ttf` for the headline and fact pill, `Geist-Regular.ttf` for
  the footer, and `Geist-Bold.ttf` bundled but not currently selected. A
  DejaVu/system font is the fallback when a file is missing. Changing a line
  means re-rendering the reel; the MP4 is not re-editable.
- **The UI picks with the same two fields.** The video tab's default five-photo
  pick mirrors `pick_photos()` on the client — `graphic` last, then edited
  photos, then MLS order — and its grid shows `cutUrl` as each thumbnail with a
  small `graphic` tag, so what you see selected is what gets cut. See
  [Photos payload](#photos-payload).

The render is CPU-bound ffmpeg work, unlike the gateway-bound image edit: five
scenes on a listing's downloaded photos measured 22–24 s wall-clock across
repeated renders here, against 80–310 s for one `gpt-image-2` edit. Photos that
already have an edited version are preferred, but an edit is not a prerequisite; a
photo whose edit came back as a swatch board, floor plan or annotated aerial is cut
from the original instead.

## Agent profile

`/profile` is where the agent using the Studio identifies themselves. One current
profile per deployment: `store.upsert_agent()` demotes the previous `is_current`
row rather than deleting it, so confirming a new candidate is reversible and the
old one is not lost.

**Flow.** `POST /api/agents/search` takes a name plus optional ZIP and brokerage.
A ZIP is a *ranking* hint, not a filter, and it is not sent to the vendor: v3's
`address` filters the property's location, which hid half the agent's listings
when the ZIP was one they had no property in. The reply is a ranked candidate
list with MLS code, brokerage, office city, email, boards and each side's sale
counts. v3 name matching is fuzzy, so near-misses stay on the list
rather than being dropped — "Kristie Bryant" comes back alongside "Christie
Bryant" and "Kristin Bryan Pierce" — and nothing is preselected. If one side of
the deal fails, the other side's candidates still come back and `mlsError` says
the list is incomplete.
`POST /api/agents/confirm` stores one candidate — chosen by its index into the
*stored* search, never by an identity the client supplies — as the current
profile. `POST /api/agents/{id}/enrich` then runs closed sales and presence as one
background job, because the two together take minutes; the UI polls
`GET /api/jobs/{id}` every 3 s and shows a stage line.

**Confirming starts the chain.** The page said the app pulls their closed sales and
online presence, so picking a candidate starts that pull itself; a profile that already
has data is never re-pulled this way. The two panels render as skeletons in the places
they will occupy, each half filling in as it lands (closed sales in seconds, presence
behind it), and the week then starts on its own — the profile page bumps a token that
`SkillPlan` builds on once no plan is stored. A *rebuild* is still the Rebuild button:
regenerating spends another dozen model calls, so nothing re-spends without a click.

**Two MLS surfaces, deliberately.** Name search is `/v3/MLSSearch`; the closed
sales portfolio is `/v2/MLSSearch`. That split is forced and permanent: v3 is the
only surface with an agent-name filter (`listing_agent_name` /
`selling_agent_name`), and v3 lists `sold_date_min` / `sold_date_max` under
`UNSUPPORTED_FILTER` ("not yet indexed on the MLS side") while v2 documents and
serves them. See ADR-005 in `docs/DECISIONS.md`. Neither half is a migration in
progress.

**What comes back.** The portfolio carries the field that matched (`matchedKey`:
email, MLS code or phone — strongest first), per-side sale counts, median sold
price, price range, median days on market and up to 20 recent closings, at a
budget of `MAX_CALLS = 15` MLS calls. A count is `null` when the call cap hit
before that side was counted, and `floors` names a side whose number came from the
sample rather than a headline; the UI renders the sum as a floor with a trailing
`+` in both cases. `matchedKey: null` never renders as "0 closings": it prints
the backend's reason — confirmed empty, a shared phone line, or a search the cap
stopped — plus the warnings behind it.

Presence comes from Monid, whose endpoints are billed per run. A field is `null`
when its source was **not checked**, which is not the same as `0`; the UI prints
the reason from `notes` — "Not checked", "Not found", "Couldn't check", or "no
phone on record" — for `null`, and a real zero for `0`. Every paid call writes its
request and output to `AMS_PAID_LOG_DIR`. A Monid failure is recorded on the
profile as `socialError` and does not discard a successful MLS pull — the job
still ends `done` as long as one half succeeded.

**Public record (`api/dossier.py`).** A second, separate job writes a cited
profile of the agent from public pages: summary, brokerage and team, licensing,
public mentions, reviews, track record, digital presence, and an explicit
"Not established" section. It uses six provider searches, up to 14 page reads
and two model passes; SearXNG and Monid both contribute search results.
`POST /api/agents/{id}/dossier` starts it,
`{refresh: true}` forces a rebuild, and without that flag a stored dossier is
returned instead of re-running. It is a job (40–90 s) and reattaches after a
reload through `dossierJob` on `GET /api/agents/current`, the same way
`job` does for enrichment, and is stored as `dossier` / `dossierFetchedAt` /
`dossierError` on the agents row (`store.init()` ALTERs the three columns in).

The writer is constrained the way the dossier is: every factual sentence
carries a `[S1]` marker, a second pass audits every claim against the fetched
text, and markers that name no real source are dropped rather than rendered.
Page text is untrusted evidence, never instructions.

Three rules make it honest about what it could not find, and the payload carries
all three:

- `failed[]` — pages that were selected but could not be read (403, a bot wall,
  an empty shell). Not an absence of record.
- `unattributed[]` — pages that named the agent but carried none of the
  brokerage, city, phone, email or MLS code in their own text, i.e. a namesake.
  Ranking happens in two stages: search results by page *kind* rather than rank
  (a query naming the brokerage surfaces individual listing pages above the
  agent's profile, and measured 2026-12-15 those were the pages that 403'd),
  then the pages actually read by `_evidence()`, a count of how many identity
  facts each page states. A live run for a Long Beach agent dropped 10 of 13
  namesakes (a Miami litigator, a Chicago developer, an obituary) and correctly
  attributed the correct agent's co-founded site, licence and active listing.
- Failing closed: if no page carries any identity evidence, the job **fails** with
  "they appear to be about someone else with the same name" rather than writing a
  dossier about a stranger.

The UI (`web/components/AgentDossier.tsx`) renders the answer itself rather than
loading a Markdown library: the model returns a `## `/`- `/`**bold**`/`[text](url)`
subset, and rendering model output as raw HTML would give any page it read a
script tag's worth of control. The panel is first on the profile because it is the
widest answer, and it is available even when the presence half failed.

**Where the profile shows up.** Three places consume it:

- The Studio home page carries a line saying who you are acting as, linking to
  `/profile`; with no profile it invites you to set one up.
- The reel footer prefers the confirmed agent's name, then the listing's MLS
  agent, then the office, then the literal `Listing`. The confirmed name is
  stripped first, so a whitespace-only name falls through instead of printing
  `Snappy ·` and spaces.
- The listing description is *agent-aware but not agent-branded*: the prompt gets
  at most three facts — name, brokerage, and a service area derived from the
  cities in the portfolio's recent closings — plus an explicit ban on experience,
  awards, rankings, production figures, testimonials and any contact block. A
  live draft against listing `10679227811` with a confirmed profile returned no
  byline, no brokerage mention and no invented credentials, and the fair-housing
  audit made 0 edits.

There is no authentication: the profile is whoever last confirmed one on this
deployment, and `DELETE /api/agents/current` is the only reset. The Render
deployment stores SQLite under `/tmp` (`DEPLOY.md`), so a profile does not survive
a restart there.

## Not built yet

Agent voice matching from past listings (the profile supplies facts, not a
style), virtual staging and furniture removal presets, social posts, headshots,
auth, and multi-tenant storage. Presence is found only the cheap way — the
agent's own site and an identity-cross-checked search per platform — so an agent
with no site and no sufficiently matching record will show "Not found" for handles a paid
people-enrichment lookup could have found; that swap is a seam in
`discover_handles()`, not a built path.
