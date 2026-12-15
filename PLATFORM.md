# AI Marketing Studio — platform

Three features on top of the existing MLS pipeline:

1. **Listing description** — the MLS record and the agent's notes become marketing copy in a chosen voice, then a fair-housing pass flags and rewrites protected-class language.
2. **Photo editor** — an MLS photo plus a prompt (or the Brighten/HDR preset) becomes an edited image via `gpt-image-2`.
3. **Video reel** — selected photos become a short MP4 (vertical, landscape or square) with model-written on-screen lines, cross-fades, and a synthesized music bed.

## Architecture

```
web/   Next.js 16 (App Router, TS, Tailwind 4)   :3000
api/   FastAPI + SQLite                          :8000
data/  downloaded photos, edited images, rendered reels, app.db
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

Image edits take 80–310 s on this gateway, so they run as jobs with polling
rather than a blocking request. Reloading the page reattaches to a running job.
Reel renders are jobs too: while one runs, `GET /api/jobs/{id}` carries
`result.stage` (a human-readable step) and `result.progress` (0–1), which the
video tab polls every 2 s. The finished job's `result` is the reel payload itself.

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
appears in the phone preview with **Download MP4** and **Copy caption**.

The API dependencies are installed in the repo-root `.venv` (FastAPI 0.168,
Pillow 13); `uvicorn` is not on the system `PATH`, so invoke it from `.venv/bin/`.
Video reels additionally need `ffmpeg` on `PATH` (`/usr/bin/ffmpeg` here),
installed through the system package manager; nothing in this repo installs it.

Credentials come from the repo-root `.env` via `env_config.py`: `REAPI_KEY`
(MLS), `REALESTATE_IMAGE_TOKEN` (photo CDN), `API_TEST_KEY` (gateway).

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

`api/video.py` plans and renders; ffmpeg does the encoding.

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

## Not built yet

Agent voice matching from past listings, virtual staging and furniture removal
presets, social posts, headshots, auth, and multi-tenant storage.
