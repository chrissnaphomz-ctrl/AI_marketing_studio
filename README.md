# AI Marketing Studio

A tool that turns an MLS listing — given as a `listing_id` or a street `address` — into a complete listing dataset, its photo set, marketing-oriented edited images, and a short video reel cut from the photos.

The agent profile is backed by a keyless, self-hosted MCP search path: SearXNG
for metasearch and the official MCP Fetch server for readable page extraction.
There is no HTTP route for it — the dossier and the online-presence checks call
it inside their own jobs and keep only claims that a fetched page supports.

It is being built from two reference products: the "Studio" flow at `https://snappy-agents-ten.vercel.app/#/studio` and the image generation service at `https://gen.trysnaphomz.com/`.

**Status: early prototype.** The MLS data pipeline, photo download, image editing and video reel rendering all work; the MLS and edit paths are verified against live data, and the reel renderer against a real listing's downloaded photos. The platform lives in `api/` (FastAPI + SQLite) and `web/` (Next.js); [PLATFORM.md](PLATFORM.md) has the run instructions and the scripts under `image_test/` remain the reference for the MLS and edit contracts.

For a production-style local run or a three-service Render deployment, see
[DEPLOY.md](DEPLOY.md).

## How it works

```mermaid
flowchart LR
    A[address / listing_id] --> S[POST /v2/MLSSearch]
    S --> D1[POST /v2/MLSDetail<br/>per listingId]
    S --> D2[POST /v2/MLSDetail<br/>by address]
    S --> J[01_mls_search.json]
    D1 --> J2[02_mls_detail_NN.json]
    D2 --> J3[03_mls_detail_by_address.json]
    S --> SUM[04_summary.json / .txt]
    D1 --> P[05_photos/]
    P --> G[gpt-image-2 image edit]
    G --> OUT[final_image/ + run log]
```

1. **Look up** — `image_test/test_mls_address.py` searches RealEstateAPI's MLS by address, fetches the full detail record for every listing found, and saves a flattened summary of every field the API returns.
2. **Download** — the same script pulls listing photos from the MLS image CDN with `--download-photos`.
3. **Edit** — `image_test/final_image/enhance_images.py` sends each photo plus a prompt you type to `gpt-image-2` on the `api.freeaiapikey.com` gateway and saves the result with a per-run log.

The MLS envelope and the photo CDN both have non-obvious behaviour (HTTP 200 carrying a 404, fuzzy address matching, a CDN that rejects the API key). Those are documented in [CLAUDE.md](CLAUDE.md) and, for the CDN, in [claude/doc/image_download_101.md](claude/doc/image_download_101.md).

The scripts are the reference path. The platform in `api/` + `web/` wraps the same calls in a three-tab studio and adds listing copy and video reels; [PLATFORM.md](PLATFORM.md) covers its endpoints and the reel renderer.

## Quick start

Requirements: Python 3.14, and `requests` for the image script (`pip install requests`). The MLS script is standard library only. The platform additionally needs the packages in `api/requirements.txt` and `ffmpeg` on `PATH` for video reels — a system package, not a Python one. Its two-service startup is in [PLATFORM.md](PLATFORM.md#run-it).

Credentials come from the process environment or `.env` files. Both scripts share one lookup (`env_config.py`); precedence, highest first: the process environment, `.env` next to the script, `image_test/.env`, then the repo-root `.env`. A root `.env` therefore works for both scripts, and a more specific file overrides it.

| Variable | Used for |
| --- | --- |
| `REAPI_KEY` | `x-api-key` for `/v2/MLSSearch` and `/v2/MLSDetail` |
| `REALESTATE_IMAGE_TOKEN` | Bearer token for `imagecdn.realty.dev` — a separate credential from `REAPI_KEY` |
| `API_TEST_KEY` | `Authorization: Bearer` for the `api.freeaiapikey.com` gateway, which serves `gpt-image-2` for image editing |
| `MONID_API_KEY` | Agent-profile web discovery and structured social, LinkedIn and ads enrichment |
| `SEARXNG_URL` | Optional self-hosted, keyless metasearch used through MCP; Docker Compose and the Render Blueprint supply it automatically |
| `SNAPHOMZ_API_KEY_IMAGE` | Unused since the 2026-12-05 rewrite; was `x-goog-api-key` for Gemini ([ADR-001](docs/DECISIONS.md#adr-001-image-editor-provider-openai--gemini)) |

Fetch a listing, its photos, and the summary. Run from the repo root and pass `--out-dir .` so artifacts land in `image_test/`:

```bash
python3 image_test/test_mls_address.py \
  --address "123 Main St, Austin, TX 78704" \
  --download-photos --size 10 --max-photos 10 --out-dir .
```

Edit photos (use `--prompt` when not running in an interactive terminal):

```bash
python3 image_test/final_image/enhance_images.py \
  --limit 1 --prompt "Brighten to neutral daylight; keep furniture, framing, and walls"
```

See [docs/SPEC.md](docs/SPEC.md) for the full command and data contracts.

## Repository layout

| Path | Contents |
| --- | --- |
| `image_test/test_mls_address.py` | MLS search, detail, summary, photo download |
| `image_test/final_image/enhance_images.py` | `gpt-image-2` photo editing + run logs |
| `api/` | FastAPI service: lookup, description, photo edit, reel render, SQLite store |
| `web/` | Next.js studio UI — listing description, photo editor, video reel |
| `PLATFORM.md` | Platform architecture, endpoints, run instructions |
| `env_config.py` | Shared `.env` and credential lookup used by both scripts |
| `image_test/01…05_*` | Sample artifacts from a 2026-12-03 run — 10 listings, 53 photos (gitignored, local only) |
| `image_test/final_image/logs/` | Image-edit run history; see [its README](image_test/final_image/logs/README.md) |
| `claude/context/` | Captured vendor API documentation |
| `claude/doc/` | Project notes on the photo CDN |
| `claude/initial_prompts/` | Original briefs — historical intent, partly superseded |
| `docs/` | Project specification and decision records |

Only `README.md` is under version control at time of writing; `CLAUDE.md`, `PLATFORM.md`, `docs/`, `claude/`, `api/`, `web/` and the scripts are untracked. A `.gitignore` now excludes `.env` files, Python caches, generated images, run logs and downloaded MLS data; those artifacts remain on disk.

## Status

| Capability | State | Evidence |
| --- | --- | --- |
| MLS search by address | Implemented, verified | `01_mls_search.json`: HTTP 200, 10 listings |
| Detail per `listing_id` | Implemented, verified | 10 detail files, each `statusCode: 200` |
| Detail by address | Implemented; not verified on a real address | `03_mls_detail_by_address.json` returned `404 Address mismatch` because the fixture address is fabricated |
| Photo download | Implemented, verified | 53/53 saved, all valid JPEG; pixel sizes 400×267–2172×1448 |
| Flattened summary | Implemented, verified | `04_summary.json`: 2,085 flattened fields |
| `gpt-image-2` photo editing | Implemented, verified | `POST /v1/images/edits` returns HTTP 200 with `data[0].b64_json` PNG; PNG output, 80-310 s per photo. Earlier runs failed: HTTP 401 (OpenAI key), then HTTP 429 (`limit: 0` Gemini Free Tier), then a transient HTTP 404 |
| Video reel | Implemented, verified | `api/video.py` cuts 2-8 selected photos into an MP4 plus a JPG poster (`vertical` 1080x1920 / `landscape` 1920x1080 / `square` 1080x1080) with model-written caption cards (deterministic fallback when the text model fails), 0.35 s cross-fades and a synthesized music bed. Requires `ffmpeg` on `PATH` — a system binary, no Python wrapper bundled. Five scenes rendered in 22-24 s on listing `10679227811` |
| Photo cut selection | Implemented, verified | Each photo on the listing payload carries `cutUrl` (the file the renderer will cut: the edit, or the original when the edit is unusable) and `graphic` (floor plan, annotated aerial, swatch or collage board), which the video tab ranks by so its default pick matches `pick_photos()`. On `10679227811`, 1 of 20 photos is flagged graphic and one swatch-board edit falls back to its original |
| Application / UI | Implemented, verified ([PLATFORM.md](PLATFORM.md)) | Three tabs at `/l/{listing_id}` — description, photo editor, video reel. Rendered end-to-end in a headless browser: vertical 1080×1920, landscape 1920×1080 and square 1080×1080 reels all adopted by the `<video>` element, Download MP4 fires a real download, Copy caption writes the model's text to the clipboard, range requests answer `206`, and the layout has no horizontal scroll at 390 px |

### Known limitations

- **The image gateway is narrow and slow.** It serves `png` only (`jpeg`/`webp` return 400), rejects the streaming fields outright, treats `size` as advisory (output keeps the source aspect ratio, long edge ~1536 px), and takes 80-310 s per photo with wide variance. Its latency is the reason `--timeout` defaults to 600 s.
- **Address lookup is fuzzy.** Searching an address that does not exist still returns listings sharing a house number or ZIP. The script flags them as off-target rather than hiding them.
- **The detail-by-address shortcut is unproven** on real addresses; it only errored so far.
- **`highRes` is not always full size.** Downloaded photos range from 400×267 to 2172×1448, so some MLS records expose only small versions at that URL. Any workflow assuming print-resolution input needs a guard.
- **The product surface is partly specified.** The `api/` + `web/` platform implements a three-tab studio — listing description, photo editor, video reel — but no capture of the reference sites exists in the repo, so fidelity to them is unchecked.
- **Reels are placeholders for music and branding.** The bed is synthesized from ffmpeg `sine` sources, not a licensed track, and the only branding burned into the frames is one footer line. Captions are baked in, so a wording change means a fresh render; the MP4 cannot be re-edited.
- **The photo ranking is heuristic, not a classifier.** `looks_like_graphic` reads the cut file with Pillow: aspect ratio outside roughly 0.95–2.1, one flat colour over 45% of a thumbnail, a four-quadrant collage, or a compact saturated red annotation. It sinks such photos to the end of the pick rather than dropping them, so a listing of nothing but floor plans still renders a reel from them. It scores every photo twice per detail request, hence the per-`(path, mtime_ns, size)` cache in `api/video.py`.

## Documentation

- [docs/SPEC.md](docs/SPEC.md) — product specification, requirements, data contracts, limitations, open questions
- [docs/DECISIONS.md](docs/DECISIONS.md) — decision records with the evidence behind each
- [CLAUDE.md](CLAUDE.md) — operational notes for Claude Code in this repo
- [claude/doc/image_download_101.md](claude/doc/image_download_101.md) — how the MLS photo CDN actually authenticates
