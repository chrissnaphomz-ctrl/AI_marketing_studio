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
(see `PLATFORM.md`) and add listing copy and video reels; this section still
describes the script stage, which remains the recorded evidence base.

Out of scope / not started: authentication, billing, batch jobs, deployment.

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
| `REAPI_KEY` | MLS script | `x-api-key` for both MLS endpoints |
| `REALESTATE_IMAGE_TOKEN` | MLS script | Bearer token for the photo CDN (distinct credential) |
| `API_TEST_KEY` | Image script | `Authorization: Bearer` for the `api.freeaiapikey.com` gateway (`gpt-image-2`) |
| `SNAPHOMZ_API_KEY_IMAGE` | none | Unused since the 2026-12-05 rewrite; was `x-goog-api-key` for Gemini |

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

## 10. Non-functional notes

- MLS script is standard library only; image script requires `requests`.
- Editing is sequential and blocking: one HTTP request per photo, 120 s default.
- Reel rendering shells out to the system `ffmpeg`; five scenes measured at 22-24 s.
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

## 14. Related documents

- [README.md](../README.md) — overview and quick start
- [PLATFORM.md](../PLATFORM.md) — the `api/` + `web/` platform: endpoints, reel renderer, run instructions
- [docs/DECISIONS.md](DECISIONS.md) — decision records
- [CLAUDE.md](../CLAUDE.md) — operational notes for Claude Code
- [claude/doc/image_download_101.md](../claude/doc/image_download_101.md) — CDN authentication, verified empirically
- [claude/context/](../claude/context/) — captured vendor API docs
