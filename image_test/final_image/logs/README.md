# Image-edit run logs

Historical records from `enhance_images.py`. They are preserved as evidence, not as
current reference output. Different implementations wrote them, so they do not
share a schema.

| Log | Implementation | Model | Outcome |
| --- | --- | --- | --- |
| `run_20261203T114026Z.json` | Earlier OpenAI implementation (superseded) | `gpt-image-2.5-flare` | Failed: HTTP 401, incorrect API key |
| `run_20261203T124423Z.json` | Current Gemini implementation | `gemini-nano-banana-2.1` | Failed: HTTP 429, `limit: 0` per day, Free Tier. Prompt was empty |
| `run_20261203T125640Z.json` | Gemini implementation (superseded) | `gemini-nano-banana-2.1` | Failed: HTTP 429, same quota |
| `run_20261205T102210Z.json` | Current gateway implementation | `gpt-image-2` | Failed: HTTP 401 `invalid_api_key` (`api.openai.com`) |
| `run_20261205T102839Z.json` | Current gateway implementation | `gpt-image-2` | Failed: HTTP 404 on `/v1/images/edits` (transient) |
| `run_20261209T155630Z.json` | Current gateway implementation | `gpt-image-2` | **Success**: 1 image, 745 s including two connection retries |

Notes for anyone reading these:

- No run produced an image before 2026-12-09. The first one that did is
  `run_20261209T155630Z`: `final_image/10630145691_01.png`, 1534x1025, 2.3 MB,
  from `05_photos/10630145691_01.jpg`. The route that had 404'd on 2026-12-05
  answered 200, so that 404 was a gateway-side blip, not a missing endpoint.
- The gateway's edit schema is narrower than the vendor guide, and the
  2026-12-09 run's params reflect the corrections: `output_format` accepts only
  `png`, the streaming fields (`stream`, `partial_images`) are rejected
  outright, and `size` is advisory — the output keeps the source photo's
  aspect ratio with a long edge near 1536 px, which is why this run logged
  `returned_size` 1534x1025 for a `1536x1024` request. Runs from this version
  add `returned_size` to each result row.
- The 11:40 log's params (`size`, `quality`, `output_format: png`, `background`,
  `partials`) belong to the OpenAI path described in
  `claude/initial_prompts/Image_testing.txt`. The Gemini script wrote
  `aspect_ratio`, `image_size`, `output_format`, `timeout_seconds` instead. See
  `docs/DECISIONS.md` ADR-001.
- **The script is on OpenAI again as of 2026-12-05**, now posting to the
  `api.freeaiapikey.com` gateway as model `gpt-image-2`, with the key read from
  `API_TEST_KEY`. Two live runs exist: `run_20261205T102210Z` hit
  `api.openai.com` and got HTTP 401 `invalid_api_key`; `run_20261205T102839Z`
  hit the gateway and got HTTP 404 on `/v1/images/edits`. Neither produced an
  image. Runs from this version write `size`, `quality`, `background`,
  `output_format`, `partial_images`, `timeout_seconds`, and each result row
  carries `previews` and `usage`.
- The 11:40 log contains a **partially masked** OpenAI key. Do not quote it, copy
  it into documentation, or commit it; treat the whole file as sensitive.
- Logs are written by `write_log()` with a UTC timestamp, and are untracked.

Do not delete these files; they are the only record of the migration and of the
quota failure.

`.gitignore` excludes the `run_*.json` logs, so they exist only on the machine that
produced them. In a fresh clone, this README will be present and the logs it
describes will not be; the history above is the summary.
