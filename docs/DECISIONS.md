# Decision records

Short records of choices that shaped the implementation. Each one states only what
the repository evidences; where the reason was never written down, it says so
rather than reconstructing one.

---

## ADR-001 Image editor provider: OpenAI → Gemini

**Status:** Adopted in code; migration incomplete.

**Context.** The original brief (`claude/initial_prompts/Image_testing.txt`) specifies
OpenAI image editing: model `gpt-image-2.5-flare`, key in `API_TEST_KEY`, the
partial-image preview option, and the edit endpoint. `claude/context/gpt_image_generation.md`
captures the corresponding prompting guide.

**Decision.** The current implementation targets Google Gemini
(`gemini-nano-banana-2.1`) through `POST https://generativelanguage.googleapis.com/v1beta/interactions`
with `Api-Revision: 2026-05-20`, authenticating with `SNAPHOMZ_API_KEY_IMAGE`.

**Evidence.**

| Time (UTC, 2026-12-03) | Log | Implementation | Outcome |
| --- | --- | --- | --- |
| 11:40 | `run_20261203T114026Z.json` | OpenAI `gpt-image-2.5-flare`, params `size`, `quality`, `output_format: png`, `background`, `partials: 2` | HTTP 401 — incorrect API key (fragment masked in the log; not reproduced here) |
| 12:44 | `run_20261203T124423Z.json` | Gemini `gemini-nano-banana-2.1` | HTTP 429 — `limit: 0` per day, Free Tier |
| 12:56 | `run_20261203T125640Z.json` | Gemini, with timeout parameter added | HTTP 429 — same quota |

`enhance_images.py` documents the Gemini endpoint in its module docstring, and
`API_TEST_KEY` is no longer read by any script.

**Not recorded.** Why the switch was made, whether the OpenAI key was unavailable,
badly scoped, or a deliberate cost/quality choice. The repository does not say, and
the scripts have no git history to inspect (they are untracked).

**Consequences.**

- The OpenAI attempt is preserved only as a log; its code is gone.
- The Gemini path has never returned a success, so request shape and response
  extraction are unproven.
- `API_TEST_KEY` remains in `.env` unused; the OpenAI key fragment remains inside a
  historical log and must not be copied into documentation or commits.

---

## ADR-002 MLS access via the legacy v2 endpoints, hand-rolled HTTP

**Status:** Adopted.

**Context.** RealEstateAPI's documentation captured in `claude/context/` describes
`/v2/MLSSearch` and `/v2/MLSDetail` and titles both pages "(legacy)". Both take
`x-api-key`.

**Decision.** Call the two v2 endpoints directly with `urllib.request` and JSON
payloads, with no SDK and no dependency for the MLS script.

**Consequences.**

- The full filter and field catalogs come from the legacy OpenAPI captures, so a
  vendor schema change would not be caught automatically.
- The MLS script needs no third-party package, but also gets no retries, pagination
  handling, or typing from a client library.
- Whether a newer API surface exists, and why it was not used, is **not recorded**
  in the repo.

---

## ADR-003 Keep loose address matches, flag them as off-target

**Status:** Adopted.

**Context.** `MLSSearch` by address matches loosely: an address that does not
exist still returns listings sharing a house number or ZIP. The 2026-12-03 sample
run demonstrates it — searching `123 Main St` returned `123 Havana ST` among
10 rows.

**Decision.** Do not fail the search on inexact matches and do not drop rows.
Derive the street-name terms from the requested address, test each row for all of
them, and report rows that fail as "off-target" in the console, in
`04_summary.json` (`offTargetListings`), and in `04_summary.txt`.

**Evidence.** `test_mls_address.py` — `STREET_SUFFIXES`, `street_terms()`,
`off_target()`, and the warning line in `main()`; the code comment states the
purpose ("MLS Search matches loosely … so this catches that case").

**Consequences.**

- Downstream consumers of the artifacts can see which rows were not the requested
  address instead of receiving a silently wrong property.
- The guard is a word-containment heuristic: it validates the street name, not the
  house number or city.
- FR-3 (detail by address) will still report "Address mismatch" for such input,
  because the vendor performs its own exact check.

---

## ADR-004 One `.env` lookup for both scripts

**Status:** Adopted.

**Context.** The scripts originally searched different places. The MLS script read
only `image_test/.env`, so a repo-root `.env` was invisible to it; the image script
searched `final_image/.env`, `image_test/.env`, then the repo root. The same
variable could resolve differently depending on which script ran.

**Decision.** A single standard-library module, `env_config.py`, owns the lookup.
Precedence, highest first: the process environment, `.env` next to the calling
script, `image_test/.env`, the repo-root `.env`. Duplicate paths collapse, the first
file holding the variable wins, and a missing variable exits with status 1 after
listing the paths searched. Each script adds the repo root to `sys.path` and calls
`load_key(var, script_dir)`.

**Rationale.** Uniform precedence makes credential placement predictable and lets
one repo-root `.env` serve every script, while a more specific file still overrides
it locally. The module holds no credentials and never prints values.

**Consequences.**

- The MLS script can use the repo-root `.env`; no export workaround is needed.
- Both scripts depend on `env_config.py`; copying one script elsewhere breaks the
  import and must be paired with the module.
- Credential behaviour now changes in one place, so documentation lives in
  `docs/SPEC.md` §6 rather than in each script.
