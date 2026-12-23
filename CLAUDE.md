# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

AI Marketing Studio: an MLS `listing_id` or `address` becomes a full listing dataset, a photo set, and marketing-oriented edited images. Reference products and the full requirement/status breakdown live in [README.md](README.md) and [docs/SPEC.md](docs/SPEC.md).

It started as the **data-acquisition and image-edit experiment stage** — two standalone scripts (`image_test/test_mls_address.py`, `image_test/final_image/enhance_images.py`) plus captured vendor docs — and those scripts still work. On top of them sits the **platform**: a FastAPI + SQLite service (`api/`) and a Next.js app (`web/`) that turn a listing into copy, edited photos and a rendered 9:16/16:9/1:1 video reel. Everything is verified against live data: MLS lookup, summaries, photo download, image edits through the `api.freeaiapikey.com` gateway (`gpt-image-2`, PNG only, 80-310 s per request — one scripted run took 745 s across two connection retries), and MP4 reels cut with the system `ffmpeg`. There is no linter: the offline suite under `tests/` (unittest) covers the campaign planner, model and export, and anything that talks to a live service is verified by running the app and reading its artifacts.

No `package.json` for the Python side: `api/` is run as `.venv/bin/uvicorn api.app:app`, and the repo root `.venv` has its dependencies. The offline tests are `unittest` — `.venv/bin/python -m unittest discover -s tests` (there is no `pytest` in the venv). `web/` is a normal Next app. The **video reel needs a system `ffmpeg`/`ffprobe` on `PATH`** (it is not a Python dependency — do not try to pip-install one).

The whole tree is tracked except `claude/` (local vendor captures and briefs); generated artifacts, `data/`, `.env` files and caches are gitignored.

## The platform (`api/` + `web/`)

`PLATFORM.md` has the run instructions. Shape of it:

- `api/` — FastAPI + SQLite. `mls.py` wraps the MLS endpoints (same envelope quirks as
  `image_test/test_mls_address.py`), `gateway.py` talks to the OpenAI-compatible gateway
  for both the text models and `gpt-image-2`. `mcp_web.py` exposes self-hosted
  SearXNG as a local MCP tool; `research_mcp.py` combines it with the official
  `mcp-server-fetch` stdio server and optional trusted servers, and `dossier.py`
  plus `social.py` call that toolbox inside their own jobs (there is no research
  route). `agent.py` resolves an agent by name on v3
  and fetches their closed sales on v2, `monid.py` is the billed Monid broker transport
  (`run` / free `inspect`, paid-call log), `social.py` derives online presence from public
  pages with no licensed data, `dossier.py` writes the cited public-record profile
  (SearXNG + page reads + two model passes, no Monid call), `app.py` exposes
  lookup / describe / edit / reel / agents,
  `video.py` plans the reel script and renders it with `ffmpeg`, `store.py` persists
  listings, photos, copy, jobs, reels, agent searches and the current profile under `data/`.
- `web/` — Next.js 16 App Router. Next rewrites `/api/*` and `/media/*` to the Python
  service; **server components must call the absolute origin** (`API_ORIGIN`, default
  `http://127.0.0.1:8000`) because Node `fetch` rejects relative URLs — using one from a
  server component silently becomes a 404.
- In dev, `uvicorn --reload` restarts on every edit under `api/`, and the restart resets
  in-flight connections through the Next proxy: the browser gets Next's plain-text
  `Internal Server Error` and the Next log says `socket hang up` / `ECONNRESET`, while the
  same request succeeds a second later. It is the restart, not keep-alive (measured
  2026-12-15 — forcing a reload mid-request reproduces it; 12/20/35/50 s idle gaps do not).
  `web/lib/api.ts` retries once when a 5xx body is not JSON: the API always answers errors
  as JSON `{"detail": ...}`, so a non-JSON 5xx can only be the proxy page.
- Image edits, reel renders, agent enrichment and the seven-day plan run as background
  jobs (`jobs` table + `GET /api/jobs/{id}`), because one edit takes 80-310 s, a five-scene
  reel about 22-24 s of CPU, and the agent's Monid presence 25-57 s. The UI polls (3 s /
  2 s) and reattaches after a reload. Agent enrichment is the one job that can write a
  partial result: each half records its own error and the job still ends `done` unless
  both failed, so the UI can say which half is stale.
- The seven-day plan writes one model call per day (seven in flight, `AMS_CAMPAIGN_DAY_WORKERS`)
  and copies each finished day into the job row, which
  `GET /api/agents/{id}/skill-campaign/stream?jobId=`
  serves as server-sent events (`stage`, `context`, `outline`, `day`, `saved`, `done`,
  `failed`). The email sequence and the channel playbooks read the context rather than the
  written days, so they run alongside the day calls, and a quality-gate repair round
  rewrites every failing day at once; only the day writes publish progress.
  `saved` is emitted before the artwork starts, and the plan job ends there: the artwork
  runs as its own `skill_campaign_images` job, so `done` means the week is usable instead
  of holding the plan in "building" through the whole image phase (204 s of a 377 s
  build). Everything before `saved` is a draft the UI labels as one. The quality gates are
  deterministic only — the model copy-editing pass cost ~48 s a build and is not called —
  and the automatic artwork pass creates one lead visual per day (`leadOnly`), leaving a
  day's extra slides and frames to `POST .../days/{n}/image`.
  The stream polls the job row, so a late or reloaded client replays the run, and
  `web/lib/api.ts` falls back to the 2.5 s job poll when the stream fails.

Three gateway traps that cost real debugging time: an `openai/gpt-6.x` reply is mostly
hidden reasoning, so a small `max_tokens` returns `content: ""` with
`finish_reason: "length"` (`gateway.py` sends 8000 with `reasoning_effort=low`); sending
`response_format={"type":"json_object"}` makes both `openai/gpt-6.x` models return `content: ""`
with `finish_reason: "length"` in ~2 s at *any* budget (1200–20000) with no reasoning counted,
so `chat()` never sends it and JSON callers ask in the prompt; and only four of the 14 listed
text models are enabled for this key — `anthropic/claude-sonnet-5.5`,
`anthropic/claude-opus-5.5`, `openai/gpt-6.1-sol`, `openai/gpt-6.2-sol`.

## Commands

Run from the repo root. `--out-dir .` is required to land artifacts in `image_test/` (see gotchas).

```bash
# Full MLS pull: search, detail per listing, detail-by-address, summary, photos
python3 image_test/test_mls_address.py --address "123 Main St, Austin, TX 78704" \
    --download-photos --size 10 --max-photos 10 --out-dir .

# Same without photos (much faster)
python3 image_test/test_mls_address.py --address "..." --size 10 --out-dir .

# Image editing. --prompt avoids the interactive prompt, which needs a TTY.
python3 image_test/final_image/enhance_images.py --limit 1 \
    --prompt "Brighten to neutral daylight; keep furniture and framing"

# Print the exact request body without spending a call
python3 image_test/final_image/enhance_images.py --limit 1 --dry-run --prompt "..."

# Offline tests (unittest; pytest is not installed in .venv)
.venv/bin/python -m unittest discover -s tests -v
```

Flags that matter (authoritative list in `--help`):

- `test_mls_address.py`: `--size` (1–250), `--max-photos` (`0` = all), `--resolution highRes|midRes|lowRes`, `--photos` (adds `include_photos` to search), `--download-photos` (fetches files), `--key-var` / `--image-key-var`, `--out-dir`, `--timeout`.
- `enhance_images.py`: `--images <stem|filename|glob>`, `--limit`, `--prompt`, `--per-image`, `--model` (default `gpt-image-2`), `--size` (default `1536x1024`; `1024x1024`, `1024x1536`, `auto`, or a validated custom size — the gateway only roughly honours it), `--quality` (default `medium`), `--background auto|opaque|transparent`, `--format png` (png only: the gateway rejects jpeg and webp), `--partials 0-3` / `--no-partials` (anything above 0 is dropped with a warning), `--base-url` (default the gateway), `--overwrite` (else `<stem>_v2`), `--out`, `--timeout` (default 600; medium-quality edits measured 309 s), `--dry-run`.

Verification means running a script and reading its artifacts — there are no assertions.

## Pipeline

1. `POST /v2/MLSSearch {"address", "size"}` → rows for loosely matching addresses, any status.
2. `POST /v2/MLSDetail {"listing_id"}` once per row → full detail record.
3. `POST /v2/MLSDetail {"address"}` → "most recent listing" shortcut.
4. Optional photo download from `imagecdn.realty.dev`.
5. Optional `gpt-image-2` edit of `05_photos` into `final_image/` through the gateway, with a log per run.

Artifacts: `01_mls_search.json`, `02_mls_detail_NN_<id>.json`, `03_mls_detail_by_address.json`, `04_summary.json`, `04_summary.txt` (flattened; lists capped at 12 in text only), `05_photos/<listingId>_NN.<ext>` (extension from the source URL).

**The two MLS calls return different shapes** — the main thing to internalize:

- `MLSSearch` rows nest the listing: `data[i].listing.{standardStatus, listPrice, address.unparsedAddress, …}` + `data[i].listingId`.
- `MLSDetail` `data` is flat: `data.{address, property, schools, media, listingAgent, listingOffice, openHouses, …}` — no `listing` key.

## Gotchas

- **HTTP 200 is not success.** The REAPI envelope carries the real result: not-found detail-by-address returns HTTP 200 with `statusCode: 404`, `errorMessage: "Address mismatch"`, `data: {}`. Check `statusCode` and `data`.
- **`URLError` does not cover a stalled body.** `urllib` wraps the connect and header phase, but a timeout while `response.read()` is running arrives as a bare `TimeoutError` — not a `URLError` — and `OSError` (a reset mid-read) does the same. Both must become `mls.MlsError` inside `mls.post`, or they slip past the callers that turn one failed query into a warning: one 90 s stall on 2026-12-23 escaped `_safe_search` and discarded a complete closed-sales pull. `tests/test_mls_transport.py` holds that line.
- **Address search is fuzzy.** A non-existent address still returns listings sharing a house number or ZIP. `off_target()` / `street_terms()` flag such rows; keep that guard. (A fabricated fixture address produces the detail-by-address 404 — see `docs/SPEC.md` §7.2.)
- **`--out-dir` resolves against the script's folder** (`image_test/`), so the default `image_test` writes to `image_test/image_test/`. Use `--out-dir .` to land artifacts in `image_test/`.
- **The photo CDN needs a Bearer token plus a browser UA**, and a 403 body can be HTML. Before touching download code, read `claude/doc/image_download_101.md`.
- **The image edit is a multipart POST to `{--base-url}/images/edits`**, default `https://api.freeaiapikey.com/v1`, model `gpt-image-2`, `Authorization: Bearer`, plus `OpenAI-Project: ""` — a populated project allow-list 403s the image routes on that gateway. The accepted fields are `model`, `prompt`, `size`, `quality`, `background`, `output_format`; `response_format` is deliberately omitted and the reply is plain JSON `data[0].b64_json`, never server-sent events.
  Four schema traps, all measured 2026-12-09 against the live gateway:
  - `output_format` is a **constant**: only `png` is accepted. `jpeg` and `webp` both return 400 `output_format must be equal to constant`.
  - **No streaming.** A multipart `stream=true` is a string, so it fails `field stream must be boolean`; `partial_images=2` fails `field partial_images must NOT have additional properties`. `--partials` therefore defaults to 0 and warns when raised. The SSE parser in `consume()` is dead code kept for a future gateway.
  - **`size` is advisory.** A 2048×1366 photo asked for `1024x1024` came back 1535×1025 — the output keeps the source aspect ratio with a long edge near 1536 px. The response echoes what it made, and that lands in the log as `returned_size`.
  - **Latency is minutes, not seconds.** `quality=low` ranged 80-175 s, `medium` 309 s, with wide variance for identical requests; the first successful `enhance_images.py` run logged 745 s because two attempts died as `ConnectionError` before the third returned an image. The old 180 s timeout killed every medium-quality run; the default is now 600 s. Timeout still aborts the run (no retry); network/408/409/429/5xx retry twice. `check_size()` enforces the documented size limits before any call, and `--background transparent` is rejected with `--format jpeg` — which can no longer happen, since png is the only format.
- **`gpt-image-2` documents only three sizes** — `1024x1024`, `1536x1024`, `1024x1536` — and `quality` `low|medium|high`. The gateway accepts `auto` for both and for `background`, but the output size follows the source photo's aspect ratio regardless (see the previous bullet). `gpt-image-2-medium` is a Hermes label, not a model id. The wider `quality`/`size` ranges in `claude/context/gpt_image_generation.md` belong to the 2.5/2.6 models.
- **`final_image/logs/` mixes three implementations.** The 2026-12-03 11:40 log came from the superseded OpenAI path and contains a masked key fragment. Read `image_test/final_image/logs/README.md` before interpreting logs.
- **v2 and v3 MLS are both in use, permanently, and neither can do the other's job.** `listing_agent_name` / `selling_agent_name` exist only on `/v3/MLSSearch` — v2 has no agent-name filter — and `sold_date_min` is on v3's `UNSUPPORTED_FILTER` list (400) while documented and working on v2. So `api/agent.py` resolves on v3 and fetches the portfolio on v2 (ADR-005). Do not consolidate one onto the other; it is not a migration in progress. v3 also has a different row shape: `emails[]`/`phones[]`/`name` instead of `email`/`phone`/`fullName`, no `mlsAgentId`, and candidates arrive in `warnings[].matches[]` rather than `data[]`.
- **`null` is "not checked", `0` is "checked and zero".** A presence field from `api/social.py` is `null` when its source never answered, and the UI prints the reason from `notes` ("Not checked", "Not found", "Couldn't check") rather than a zero; `portfolio.counts` is `{seller, buyer}` with a `null` side when the call cap hit before counting, and the total then renders as a floor with a trailing `+`. Never default either to `0`, and never render `matchedKey: null` as "0 closings". The dossier carries the same distinction for pages: `failed[]` is "could not read", `unattributed[]` is "named the agent but nothing else about them" (a namesake), and neither may be described as "no public record".

## Environment

Both scripts call `env_config.load_key(var, script_dir)`; `api/config.py` imports the same helper, so the platform and the scripts share one precedence rule. Precedence, highest first: the process environment, `.env` next to the script, `image_test/.env`, the repo-root `.env`. First hit wins and duplicates collapse, so a root `.env` serves both scripts. Parsing is hand-rolled and accepts `KEY=value`, an optional `export` prefix, and quotes; a missing key exits 1 and lists the paths searched, never values.

| Variable | Used for |
| --- | --- |
| `REAPI_KEY` | `x-api-key` for `/v2/MLSSearch`, `/v2/MLSDetail` and the agent resolver's `/v3/MLSSearch` (one key, both versions) |
| `REALESTATE_IMAGE_TOKEN` | Bearer token for the photo CDN (separate credential) |
| `API_TEST_KEY` | `Authorization: Bearer` for the `api.freeaiapikey.com` gateway (works for `/v1/models`; rejected 401 by `api.openai.com`) |
| `SNAPHOMZ_API_KEY_IMAGE` | Unused since the GPT-Image 2.5 rewrite; was `x-goog-api-key` for Gemini |
| `MONID_API_KEY` | Bearer token for `api.monid.ai`, the billed agent/presence broker; needed for the agent profile only |
| `MONID_BASE_URL` | Optional; defaults to `https://api.monid.ai` |
| `AMS_PAID_LOG_DIR` | Optional; where each paid Monid call's request and output land, defaults to `data/paid-calls/` |
| `AMS_AGENT_TIMEOUT` | Optional, default 180 — read into `config.MONID_TIMEOUT_S` and used as `monid.run`'s default `max_wait`, so it caps one scrape's poll deadline |

## Docs map

- [Agent campaigns](docs/CAMPAIGN.md) — 14-day planning, FFmpeg previews, checkpoints, revisions and HTML export.
- [Skill orchestration](docs/SKILLS-ORCHESTRATOR.md) — the seven-day plan: which of the 53 vendored marketing
  skills apply to an agent, the roster rules, the quality gates and the regeneration loop (ADR-006).
- [The agent record](docs/agent-data/README.md) — the complete JSON a name search returns, field by field, with provenance (MLS v3/v2, Monid, SearXNG) and the `null`-vs-`0` rule. Start here before changing `agent.py`, `social.py` or `dossier.py`.

- `README.md` — project overview, status table, quick start.
- `tests/` — offline `unittest` suite (campaign planner/model/export). Run it with `.venv/bin/python -m unittest discover -s tests`; nothing in it touches the network.
- `PLATFORM.md` — how to run `api/` + `web/`, the HTTP routes, the video reel (formats, timing, system `ffmpeg`), the `cutUrl` / `graphic` photo fields, and the agent profile flow.
- `docs/SPEC.md` — requirements, contracts, error handling, status matrix, open questions; FR-8 is the video reel, FR-9 the agent profile, §7.4 the app's `photos[]` payload.
- `docs/DECISIONS.md` — ADR-001 OpenAI→Gemini migration, ADR-002 legacy v2 MLS over raw HTTP, ADR-003 off-target guard, ADR-004 one `.env` lookup, ADR-005 the permanent v2/v3 split.
- `docs/PLAN-agent-profile.md` — the design of the agent profile: the v3/v2 split with its evidence, the Monid transport and spend rules, the build order, and §15's deliberate exclusions. Partly superseded in the details it marks; check the code before relying on a specific call shape.
- `claude/doc/image_download_101.md` — empirical CDN authentication guide; read before changing download logic.
- `claude/context/mls_search.md`, `claude/context/mls_legacy.md` — vendor OpenAPI captures, both titled "(legacy)". No record explains the legacy choice (ADR-002); `docs/PLAN-agent-profile.md` cites them by line number as the evidence for the v2/v3 split, so keep them.
- `claude/context/gpt_image_generation.md` — two concatenated vendor guides: GPT-Image-2.6 first, then GPT-Image-2.5 (the model the brief named and the one `enhance_images.py` implements). Check the model section before reusing parameters; 2.6 adds `complexity` and `markup`.
- `claude/initial_prompts/*.txt` — original briefs. Their model and key names are in use again after the 2026-12-05 rewrite; ADR-001's migration is what they contradict. Treat the scripts and `docs/SPEC.md` as the source of truth.
- `env_config.py` — shared `.env` lookup; change credential precedence there, not in the scripts.
