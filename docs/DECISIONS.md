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

---

## ADR-005 Agent resolver on v3, closed-sales portfolio on v2 — permanently

**Status:** Adopted.

**Context.** RealEstateAPI exposes two MLS search surfaces, and the agent-profile
feature needs two filters that exist on opposite sides of the split.

- `listing_agent_name` / `selling_agent_name` exist **only** on
  `/v3/MLSSearch`. v2's schema has no agent-name filter at all, so finding a
  person by name is not expressible there.
- `sold_date_min` / `sold_date_max` are documented and working on
  `/v2/MLSSearch` — they are what scopes a closed-sales portfolio to a window
  instead of returning every sale the agent has ever had. On v3 they appear by
  name under the vendor's `UNSUPPORTED_FILTER` list, described as not yet indexed
  on the MLS side.

Neither surface can serve the whole feature, and the two gaps are in opposite
directions.

**Decision.** `api/agent.py` calls `/v3/MLSSearch` for name search
(`search_by_name()`) and `/v2/MLSSearch` for the portfolio (`portfolio()`). Both
use the same `REAPI_KEY`; the split is by endpoint, not by credential. The rest
of the platform keeps using v2 (ADR-002).

**Rationale.** The split is forced by the vendor's field support, not chosen for
convenience: each half of the feature needs a filter the other surface does not
offer. Writing it as an explicit, named split — one function per surface, a
docstring on each stating why — keeps a future reader from "tidying" the resolver
onto v2 or the portfolio onto v3, either of which silently breaks the feature.

**Consequences.**

- **This is not a migration in progress.** There is no pending move from v2 to
  v3 and no code staged for one. Any future consolidation depends on the vendor
  indexing sold dates on v3, which nothing in this repo can observe.
- The two surfaces disagree on shape, and the code has to carry both: v3 answers a
  count with `recordCount` and `resultCount` where v2's count mode reports
  `resultCount`; v3 candidates arrive inside `warnings[].matches[]` rather than
  `data[]`, and a v3 agent row carries `firstName`/`lastName`/`mlsCode`/`emails[]`
  with no scalar `email` or `fullName`.
- A v3 error is sometimes an answer, not a failure — a single-token name or a
  name with no MLS match comes back as HTTP 400. `POST /api/agents/search`
  passes that message through as a 422 rather than retrying it.
- v3's `sold_date_min` rejection is documented by the vendor's error catalog but
  was never probed here; no artifact records that 400. The portfolio path on v2
  has been exercised live.
- The feature's cost per profile is split in two: up to 15 v2 calls for the
  portfolio, and billed Monid runs for presence.

---

## ADR-006 — the marketing skills are the planning engine, behind quality gates

**Status:** accepted 2026-12-21. The production route and profile UI are live, the
pipeline has been exercised against a stored agent, and the offline route/QA suite passes.

**Context.** `docs/SKILLS-ORCHESTRATOR.md` established that 22 of the 53 skills in
`coreyhaines31/marketingskills` apply to a licensed agent, and that the library is prompt
knowledge rather than code. Two things followed: the skills have to be vendored so a stage
can read them at generation time (`api/skills/`, pinned to commit `90606af`), and a stage
has to be able to read only the part of a skill it needs (`api/skill_roster.py`).

A first sandbox run produced a real seven-day campaign and three defects that no amount of
skill text would have prevented: a garbled bed/bath line, one address carrying six of seven
days, and the same offer on five. The lesson is the reason this ADR exists — a skill makes
the first draft better, not correct. Correctness needs gates.

**Decision.**

1. **A roster, not a library.** `skill_roster.select()` seeds ten core skills and adds the
   conditionals the record supports. It never loads all 53: a stage has ~6,000 characters
   for skill text against a 40,000-character prompt ceiling.
2. **Plan before writing.** A seven-slot outline fixes concept, format, objective, call to
   action and the properties allowed, and it is validated *before* any copy exists. Variety
   enforced after the fact is expensive; variety planned up front is free.
3. **Deterministic gates, then the model.** Schema, fact checks against the agent record,
   AI-tell lint, platform limits and distinctness run without a model; the vendored
   copy-editing skill runs last, over all seven days in one pass. Only findings the
   deterministic pass cannot make are left to the model.
4. **Repair the day, not the campaign.** Findings are attributed to one day, and only that
   day is regenerated, three attempts at most. A variety finding caused by one day breaking
   its slot is attributed to that day, so a blameless day is never rewritten.
5. **Nothing is stored until every gate passes.** `build()` raises `QAError` before `save()`.
   The stored plan is therefore always one that passed, and a failed run leaves the previous
   plan untouched.
6. **Stored beside, not inside, the 14-day campaign.** `agents.skill_campaign` is a new
   column. The two plans have different shapes, exports and revision rules; sharing a column
   would force one to be read as the other.

**Consequences.** A campaign now costs eight to twelve model calls instead of six, so the
route is asynchronous like the 14-day plan and returns a job id. The QA report travels in
the payload and is printed in the export, so a reader can see which day failed and why
rather than trusting a "passed" flag. The facts in the copy are checked by string matching
against the record, which is strict enough to catch an invented price and too literal to
judge a qualitative claim — that is the copy-editing pass's job, and it is the one gate a
gateway failure can skip (`reviewError` records it).

**UI decision.** The profile presents the seven-day plan as the sole marketing deliverable,
with a seven-tab day picker and one expanded day at a time. The older 14-day campaign remains
stored and API-compatible for now, but is no longer rendered on the profile. Removing that
legacy backend is a separate migration.
