# Skill orchestration for the agent roadmap

Which skills from [coreyhaines31/marketingskills](https://github.com/coreyhaines31/marketingskills)
the Studio installs, what each one adds to the output, and how an orchestrator turns
one agent record (`docs/agent-data/README.md`) into a per-agent posting roadmap across
email, LinkedIn, Instagram and Facebook.

The 14-day campaign already exists (`docs/CAMPAIGN.md`, `api/campaign_planner.py`).
This document is about the missing layer: choosing *which* marketing method applies to
*this* agent, and loading that method into the prompt that writes the days.

Library facts, verified on 2026-12-21 against commit `90606af` (release `v2.14.64`,
2026-12-17): **53 skills, 479 files, 4.85 MB**, MIT © 2025 Corey Haines. A skill is
`SKILL.md` (5.7–31.8 KB) plus `references/*.md` and `evals/evals.json`. There is no
code to call — the library is prompt knowledge, so "installing" it means putting the
markdown where a model can read it at generation time.

## 1. What the library is, and what it is not

Three things it does well for us:

- **Method.** Each skill states a workflow (audit → decide → write), the evidence it
  needs, and the output shape. `social` has hook formulas, a calendar structure and
  per-platform mechanics; `emails` has sequence shapes and per-email fields; `copywriting`
  and `copy-editing` carry an explicit ban on AI tells ("it's not X, it's Y", negation
  lists, em dashes in short copy) that our current planner prompt only partly covers.
- **Grounding rules.** Every skill reads a `product-marketing` context document first and
  refuses to invent proof ("social proof comes only from the user's input … never write it
  yourself"). That is the same discipline as the record's `null`≠`0` rule.
- **Explicit output contracts.** `emails` returns a sequence overview plus per-email
  subject/preview/body/CTA; `content-strategy` returns pillars, priority topics and a
  cluster map; `prospecting` returns scored tables. Those map onto JSON we can validate.

Three things it does not do for us:

- **It is SaaS-shaped.** 19 of 53 skills assume a product with signup, pricing, paywalls,
  churn and an app store. A real estate agent sells a personal service in a fixed
  geography; those skills have no artifact here.
- **It asks questions.** Skills are written for an interactive session ("ask if not
  provided"). A background job cannot stop and ask, so every unknown has to land in
  `audit.unknowns` / `notes`, which the campaign payload already does.
- **It knows nothing about real estate compliance.** No fair-housing rules, no MLS/NAR
  advertising rules, no state licence display. That overlay is ours (§5).

## 2. The roster

Disk is not the constraint; the prompt is. `api/campaign_planner.py:76` caps a prompt at
`MAX_PROMPT_CHARS = 40_000`, and the ten core `SKILL.md` files alone are ~178 KB. So the
roster ships **whole files on disk and sliced sections in the prompt**: a stage gets the
skill's relevant headings plus at most one reference file, under `SKILL_BLOCK_CHARS`
(§3.3). Loading all 53 would blow the budget before the agent record is even added.

### 2.1 Core — always loaded (10)

| Skill | Produces | Lands in | The agent sees |
| --- | --- | --- | --- |
| `product-marketing` | the marketing-context doc: who they serve (buyer/seller, area, price band), positioning, voice, proof points, claims that are *not* allowed | new `context` | a "how you are positioned" panel; every later stage and the export read it |
| `content-strategy` | 3–5 content pillars, priority topics with searchable/shareable split, the 60/30/10 calendar ratio | `strategy.pillars` + outline | why each of the 14 days exists, in topic terms |
| `social` | platform mechanics, hook formulas, post/carousel/reel templates, engagement routine, per-platform limits | day creative + `placements` + new `playbooks` | the exact post, the exact opening line, where and when to post it, and what to do in the comments |
| `copywriting` | page/post copy method and the no-AI-tells rules | every text field (`hook`, `caption`, `body`, email bodies) | copy that does not read as generated |
| `copy-editing` | the seven-sweep edit: cut, tighten, de-tell, check claim support | new `qa` stage | a repaired plan instead of a first draft |
| `emails` | sequence overview + per-email subject, preview, body, CTA, exit condition, metrics | new `sequences` | ready-to-send email sequences, not one email per day |
| `video` | which production approach fits (film it / AI avatar / template / cut-down), edit anatomy | `prepare.*` + reel scenes | a shooting plan a phone can execute, or an honest "you cannot film this today" |
| `image` | approach (generate / design / photograph) + per-platform sizes | `creative.*.imageNote`, `imageDirection` | what image to make, at what size, or which photo to reuse |
| `offers` | the value equation and offer anatomy | `strategy.offer` | an offer better than "free consultation", with what is actually included |
| `marketing-psychology` | persuasion rules plus the honesty limits | house-rules block (§5) | hooks that work without a dark pattern |

### 2.2 Conditional — enabled by the record or by the agent's choice (12)

The orchestrator decides from evidence, deterministically (`api/skill_roster.py`, §3.1).
The agent's own picks are `settings.skills`, so "he can pick and choose" is stored, not
improvised.

| Trigger (verified field) | Skill | Output it adds |
| --- | --- | --- |
| `email` in `settings.channels` | `emails` | `sequences`: past-client reactivation, buyer nurture, seller nurture |
| `linkedin` in `settings.channels` | `social` (LinkedIn reference) + `public-relations` story angles | LinkedIn-native text posts, comment routine, one local-media angle |
| `social.websiteKind == "profile"` or `website is null` | `seo-audit` (local references only: profile/citations pages) | a profile-consistency checklist; never technical SEO for a site they do not own |
| `social.instagramPosts30d == 0` or `instagramLastPostAt` older than 90 days | `social` (restart) + `marketing-loops` | a restart protocol and a weekly loop with a stop condition |
| `portfolio.matchedKey is null` | `customer-research` | a testimonial-collection task; copy is barred from production claims |
| `dossier.fetched >= 1` | `customer-research` | a voice-of-customer quote bank from the cited record |
| agent opts in `referrals` | `referrals` | past-client referral campaign: who to ask, what to say, the email + DM copy |
| agent opts in `partners` | `co-marketing` | lender/title/inspector co-post brief with split responsibilities |
| agent opts in `openHouse` | `events` | open house as a content engine: pre/post assets, follow-up |
| agent opts in `paid` and `social.activeAdCount == 0` | `ads` + `ad-creative` | 3 ad variants per winning day, budget split, kill rules |
| agent opts in `leadMagnet` | `lead-magnets` | one gated asset (home-value guide) and the capture plan |
| agent opts in `community` | `community-marketing` | a local group participation plan; rules for posting |
| agent opts in `prospecting` | `prospecting` (**Local SMB branch only**) | a geo-farm list spec and compliance guardrails |

### 2.3 Excluded (27 of 53), by reason

22 skills are used (10 core, 12 conditional-only), 4 are partially borrowed, and these 27
are excluded outright.

- **Product surfaces that do not exist here:** `aso`, `signup`, `onboarding`, `paywalls`,
  `popups`, `pricing`, `churn-prevention`, `revops`, `sales-enablement`, `free-tools`,
  `launch`, `directory-submissions`, `programmatic-seo`, `competitors`,
  `conversion-tracking`, `ab-testing`, `attribution`, `schema`, `ai-seo`, `cro`,
  `site-architecture`.
- **Wrong motion or scale:** `cold-email` (B2B outbound at volume — a licence-holder cold
  emailing a farm is a compliance and reputation problem, not a growth channel), `sms`
  (TCPA + no consent infrastructure in v1), `influencer-marketing` (budget and rights we
  cannot verify), `reverse-engineer-marketing` (SaaS growth histories), `marketing-council`
  (an interactive multi-expert session, not a background artifact), `link-building`
  (backlink outreach for a site the agent often does not own).
- **Shape mismatch, partially reusable (4):** `marketing-plan` — its 8,000–12,000-word
  13-section SaaS plan is not what an agent will read; its `current-state-rubric` and
  AARRR framing are worth borrowing into `context`, nothing more. `marketing-ideas` (139
  ideas) is wired as an on-demand idea bank in the UI, not a generation stage.
  `analytics` contributes checkpoint field names only; the campaign's `metrics` already
  do that job. `competitor-profiling` is close to useful — a local-agent benchmark of
  what rivals post — but its template asks for pricing, features and SEO of a product,
  so it would need a rewrite rather than a load.

## 3. The orchestrator

```
agent record ──► roster select ──► stage prompts ──► validated campaign ──► export
 (MLS/Monid/       (deterministic,     (+ skill slices)    (existing           (+ new
  dossier)          auditable)                              validators)         sections)
```

### 3.1 Roster selection (`api/skill_roster.py`, pure functions, offline-testable)

`select(agent_row, settings) -> list[{skill, stage, reason, refs}]`

1. Seed with the 10 core skills.
2. Apply the §2.2 rules against verified record fields only. A field that is `null` is
   *unknown* and never triggers a rule that assumes absence — `instagramLastPostAt: null`
   means "not checked", so it adds nothing (the same rule as the record's null policy).
3. Intersect with `settings.skills` for anything opt-in.
4. Cap at 12 skills; drop the lowest-priority conditional first and record the drop in
   `roster[].reason` so the agent can see what was left out and why.

The model never chooses the roster. It is a rule over facts, so it is reproducible, cheap,
and reviewable in a test.

### 3.2 Stages

Each stage is one gateway call, with its own skill slice and its own output contract —
except S4, which the shipped code (`api/skill_campaign.py`) runs as one call per day, up
to `AMS_CAMPAIGN_DAY_WORKERS` (seven by default) at a time. Stages S1–S4 and S8 exist
today; S0, S5, S6, S7 are new.

| Stage | Existing code | Skill slice | Output |
| --- | --- | --- | --- |
| S0 context | — | `product-marketing` | `context` (cached per agent, invalidated by a hash of the record + settings) |
| S1 audit | `_audit_channels` (`campaign_planner.py:292`), `_shape_plan` (`:1247`) | `social` (listening), `customer-research` | `audit` — unchanged shape |
| S2 decision | `_plan_request` (`:865`) | `content-strategy`, `offers`, `marketing-psychology` | `strategy` + pillars |
| S3 outline | `_shape_outline` (`:1351`) | `social` (calendar), `content-strategy` (60/30/10) | 14-slot outline |
| S4 days | `_generate_days` (`:1482`), `_shape_day` (`:1435`) | `social` (hooks, templates, short-form), `copywriting`, `video`, `image` | `days[]` — unchanged shape |
| S5 sequences | — | `emails` | `sequences[]` |
| S6 playbooks | — | `social` (platforms, limits), `video` | `playbooks[]` |
| S7 QA | — | `copy-editing` (+ platform limits) | repairs, or a rejected-list the UI shows |
| S8 proposal | `build_proposal` (`:2199`) | `marketing-loops`, `analytics` | unchanged |

S7 is the one that changes perceived quality most. It re-reads every caption against
`skills/social/references/platform-limits.md` (Instagram 2,200 chars / 5 hashtags,
LinkedIn 3,000 / 3–5, Facebook 40–80 ideal for engagement) and the AI-tell list, and
returns only the edits that are needed. It cannot rewrite a day the agent has already
marked done.

### 3.3 Prompt budget

- `SKILL_BLOCK_CHARS = 5_500` per stage: the skill's selected H2 sections, not the file.
- At most one `references/*.md` per stage (`platform-limits.md` 3.1 KB is the usual one;
  `short-form-video.md` 10.9 KB and `carousel-frameworks.md` 11.7 KB must be sliced).
- `MAX_PROMPT_CHARS = 40_000` stays as the outer guard; the assembly function asserts the
  skill block plus the record slice fits, and trims the record (not the rules) first.
- Cost: three new calls (S0, S5, S6) plus one QA pass, roughly 20–40 s each on
  `anthropic/claude-sonnet-5.5`. No Monid spend, no MLS calls — this layer is model-only.

### 3.4 The shipped pipeline, and how a page watches it

`build()` in `api/skill_campaign.py` runs context → outline → days + email sequence +
playbooks → deterministic gates. It reports progress through two optional
callbacks: `progress(message)` for the stage line and `on_event(event)` for finished work.

**The gates are deterministic only.** A model copy-editing pass (`skill_qa.review_copy`)
used to review the whole draft before the gates; it cost ~48 s per build and, because its
findings landed in the same round as the deterministic ones, usually bought a second
repair round on top (~40 s). Measured 2026-12-23: removing it took a six-minute build to
under three. `review_copy` remains in `skill_qa` as a capability the build does not call.
What is still enforced: schema, format against the outline, invented figures against the
record, copy tells (`lint_text`), and variety across the week.

- **Days are one call each.** `_generate_days` submits one `days_batches` call per date on
  a `ThreadPoolExecutor` of `DAY_WORKERS = config.CAMPAIGN_DAY_WORKERS`, and returns them in
  day order however they finish. A failed day keeps its single-day retry inside
  `days_batches`, so splitting is a property of the call rather than a fallback stage.
- **The sequence and the playbooks overlap the days.** Both read the context and the
  agent record, not the written days, so `build` submits them alongside `_generate_days`
  through `_staged`, which is the same retry-and-validate loop as a value instead of
  control flow. The plan then takes the slowest stage rather than the sum of three. A
  failure is still reported in the old order (days, then sequence, then playbooks), and
  only the day writes publish progress so the stage line does not flicker.
- **Each finished day is emitted immediately** as `{"type": "day", "day": {...}}`. QA
  repairs emit the corrected day again with `"repaired": True`. Context and the outline
  are emitted the same way. Nothing is saved before the gates pass: an emitted day is a
  draft, and the UI labels it as one.
- **A repair round runs its days at once.** `_repair_days` submits one `_repair_day` per
  failing day (up to `DAY_WORKERS`) because each repair reads only its own outline slot
  and its own findings. Measured 2026-12-23: six failing days on a sequential loop cost
  180 s of a 327 s run; the same round is the slowest repair instead of the sum. The list
  is written from one thread in day order, and a repaired day is emitted as it lands.
- **Failure is still all-or-nothing.** A `QAError` emits nothing new and stores nothing;
  the job ends `failed` with the full report, and any draft already emitted stays labelled
  as a draft.

The application half (`api/app.py`) copies those events into the job row — `context`,
`outline`, `draftDays`, then `saved` — and serves them as server-sent events from
`GET /api/agents/{id}/skill-campaign/stream?jobId=…`. The route polls the row rather than
holding per-client state, so a reload replays everything produced so far. `saved` is
emitted as soon as the campaign is stored and the plan job ends there: the visuals are
handed to a `skill_campaign_images` job (`imageJobId` on the `done` frame), so finishing
the copy is not held behind an image phase that measured 204 s of a 377 s build. Each
card's artwork appears as that job completes it. Event names, the polling
fallback and the draft rule are documented in [../PLATFORM.md](../PLATFORM.md).

## 4. Payload additions (schema v2, additive)

`campaign_model.validate_campaign` gains four top-level keys; every one defaults to empty
so a stored v1 campaign still loads unchanged.

```jsonc
{
  "roster":   [{ "skill": "emails", "stage": "sequence", "reason": "email is a chosen channel", "refs": ["email-types.md"] }],
  "context":  { "audience": "", "positioning": "", "voice": [], "proofPoints": [], "bannedClaims": [], "source": "product-marketing" },
  "sequences": [{ "id": "", "name": "", "channel": "email", "trigger": "", "goal": "",
                  "timing": "", "exit": "",
                  "emails": [{ "n": 1, "send": "", "subject": "", "preview": "", "body": "", "cta": "", "segment": "" }],
                  "metrics": [] }],
  "playbooks": [{ "channel": "instagram", "account": "", "cadence": "", "formats": [],
                  "rules": [], "limits": { "captionChars": 2200, "hashtags": 5 },
                  "firstWeek": [], "avoid": [] }]
}
```

`sequences` mirrors the `emails` skill's own output block field for field, which is why it
is worth following that skill rather than inventing a shape.

## 5. House rules (our overlay, appended to every stage)

The library has no real estate compliance layer. These go in the prompt unconditionally,
next to the existing "never invent proof" rules:

- **Fair housing.** No "family-friendly", no school-quality claims as a selling point, no
  describing who lives in a neighbourhood, no demographic targeting of housing.
- **Advertising a property.** Only the agent's own listings; MLS photos only with rights;
  no other broker's listing without permission.
- **Email.** CAN-SPAM: real sender, physical address, working unsubscribe, no deceptive
  subject lines. Every `sequences` email carries the unsubscribe line in the body.
- **SMS.** Out of scope in v1. The `sms` skill's TCPA section is the reason: express
  written consent, A2P 10DLC registration, quiet hours — none of which this app can prove.
- **Proof.** A closing, testimonial or rating appears only if it is in the record. A quote
  is attributable to a named source or it is a placeholder the agent fills in, marked as
  such inside the copy (the `emails` skill's own rule).
- **Licence.** Agent name plus brokerage, and a licence number where the state requires it,
  on anything that functions as an ad.
- **No guarantees.** No promised leads, sales, price or timeline; the campaign export's
  existing "no invented arithmetic" rule already forbids the numbers, this forbids the
  language.

## 6. Gaps this exposes in the current code

1. **Four channels are impossible today.** `normalize_settings` raises at
   `api/campaign_model.py:225` for more than three chosen channels, and the ask is email +
   LinkedIn + Instagram + Facebook. Either raise the cap to four, or make `email`
   non-counting (it is a placement, not a competing feed).
2. **No text-only format.** `FORMATS` (`api/campaign_model.py:39`) is
   `reel | carousel | story | static | work`. A LinkedIn text post or an email has no
   creative shape; a publishing day must carry one of the five. Either add `"text"` with
   `{headline, body, cta}` and no preview, or keep `static` and accept that every day has
   an image.
3. **No sequence, playbook or context slot** in the payload — §4.
4. **The export has no section for them.** `campaign_export.render_campaign_html` prints
   audit → decision → days → checkpoints → revisions; `sequences`, `playbooks` and
   `roster` need their own blocks (and the roster block is what makes the skill choice
   visible instead of magical).
5. **`_system_prompt()` is monolithic** (`api/campaign_planner.py:791`). It has to become
   `base_rules + house_rules + skill_block(stage) + house_rules_for_stage`.

## 7. Build order

1. **Vendor the pack.** `api/skills/` with `PACK.json` (source, commit `90606af`, licence,
   per-skill files), the MIT `LICENSE`, and the 10 core + 12 conditional skills' `SKILL.md`
   and the few references named above. Attribution is required by MIT, and pinning the
   commit is what makes a change in upstream visible.
2. **`api/skill_roster.py`** — `select()`, `system_block()` with the budget assertions,
   and tests for both. Pure functions, no network, so they run in the existing suite.
3. **Wire §3.2 into S1–S4** behind `settings.skills` default-off. First measurable win:
   better days with zero contract change.
4. **Schema v2**: `roster` + `context` (S0), defaults preserving v1.
5. **S5 sequences + S6 playbooks**, plus the export blocks. This is the "exact roadmap"
   the agent reads: what to post, how, and the email sequences to send.
6. **S7 QA** as a repair pass with a diff the UI can accept or discard, mirroring how
   proposals already work.
7. **Opt-in skills** (`ads`, `public-relations`, `events`, `co-marketing`, `lead-magnets`)
   last, because each needs a UI switch and, for `ads`, a budget field.

Tests that matter, all offline: roster determinism on a fixture record; a `null` field
never enabling a rule; skill-block trimming under budget; sequence/playbook validators
rejecting the same things the day validator does (over-long captions, missing CTA); export
escaping for the new sections.

The live check is one run on the stored agent (`438b4f1f7463`) comparing before and after:
caption lengths inside platform limits, no AI-tell phrases, and `roster[]` naming a reason
for every skill used.

## 8. Verified, assumed, open

- **Verified:** the library's contents, licence, commit and file sizes; the skill sections
  quoted above; every field and function name from `api/campaign_model.py`,
  `api/campaign_planner.py` and `docs/CAMPAIGN.md`; the three-channel cap; the `FORMATS`
  tuple; `MAX_PROMPT_CHARS`.
- **Assumed:** that the ten core skills' advice transfers to a real estate agent once
  the house rules are applied. The library is explicit that `product-marketing` context
  comes first and everything else is generic, which is why S0 exists — but no real-estate
  agent has been run through it yet, so the transfer is untested.
- **Open:** whether the 14-day campaign is the right container for email sequences at all
  (a welcome sequence is not a day-3 post), or whether `sequences` should be a separate
  artifact with its own start date. Also open: whether to keep `settings.skills` as
  free-choice or to gate paid/PR skills behind a "you have a budget" answer.
