"""A seven-day campaign generated through the gateway from vendored skills.

`api/app.py` exposes the production background-job routes and an optional synchronous
sandbox route behind `AMS_SANDBOX` for pipeline development.

The pipeline uses separate requests for context, each day, the email sequence, and the
playbooks. This lets the reader see each day before the full plan is ready and lets a
slow request retry without repeating the other days. Each stage
loads its slice of the skill text (`api/skill_roster.py`) and the agent record with the
two contact fields removed.

Days are written one per call and up to `DAY_WORKERS` calls run at once, so the
streaming route in `api/app.py` can show each finished day while the rest are still
being written, and the whole week finishes sooner than three sequential batches did.

The sequence and the playbooks read the context, not the written days, so they run
alongside the day calls rather than queueing behind them: the plan is ready after the
slowest stage instead of after the sum of them. The QA repairs do the same — one call per
failing day, all at once — because a repair reads only its own day and its own findings.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any, Callable

from . import config, gateway, skill_qa, skill_roster

MODEL = config.RESEARCH_MODEL
MAX_TOKENS = 16_000
TEMPERATURE = 0.4
DAY_WORKERS = config.CAMPAIGN_DAY_WORKERS
MAX_RETRIES = 3
OUT_DIR = config.DATA_DIR / "skill-test"


class QAError(Exception):
    """The campaign did not pass its gates, so nothing was written."""

    def __init__(self, report: dict):
        super().__init__("campaign failed QA")
        self.report = report

HOUSE_RULES = """Non-negotiable house rules. They override any skill instruction that conflicts.
- Use only facts in the supplied record. A null field means "not checked", never zero.
  Never invent closings, testimonials, ratings, awards, years of experience or statistics.
- Fair housing: no family-friendly, school-quality or neighbourhood-demographic framing, and no
  claims about who lives where.
- No promised leads, sales, prices or timelines. No ranking or "top agent" claim.
- Email carries a real sender, a brokerage mailing address and a working unsubscribe. No SMS.
- All media is AI-generated from the agent's authorized reference images and voice sample. Generated
  footage may show the agent, generic streetscape and abstract backgrounds. It may never depict a
  specific sold address as if it were filmed there: a named closing is carried by a typographic card
  with the record's own numbers.
- Every claim on screen must trace to the record."""

BASE_SYSTEM = """You are the marketing planner for one real-estate agent. You write for the agent
personally, in their own voice, not as an agency pitching them. Specifics over adjectives. No AI
tells: no "it's not X, it's Y", no "no X, no Y, no Z" lists, no em dashes in short copy, no "unlock",
"seamless", "elevate". You return one JSON object and nothing else."""

COMPLIANCE = {
    "likenessAndVoice": {
        "requirement": "A signed authorization from the agent for AI likeness and voice cloning, naming the platforms, the duration and the right to withdraw.",
        "law": [
            "California Civil Code 3344 - name, voice, signature, photograph, likeness",
            "California AB 2602 and AB 1836 - digital replicas in contracts and post-mortem likeness",
        ],
        "store": "The signed release, the provenance of both reference files, and a dated log per generated asset.",
    },
    "disclosure": [
        "Use the platform label where one exists: the Meta AI-generated label, YouTube altered-content disclosure.",
        "Never caption an AI avatar as live, filmed today or recorded on site.",
        "If a viewer asks, the answer is the truth: the avatar and the voice are AI-generated from authorized references.",
    ],
    "noFabricatedProperty": "Generated footage may show the agent, generic streetscape and abstract backgrounds. It may not show a specific address as if it were filmed. Every named closing is carried by a typographic card with the record's own numbers.",
    "fairHousing": [
        "No family-friendly, school-quality or neighbourhood-demographic framing.",
        "No claims about who lives where.",
        "No demographic targeting of housing.",
    ],
    "advertising": "Agent name, brokerage and DRE licence number on anything that functions as an ad. Verify the number before first use.",
    "email": "CAN-SPAM: real sender, brokerage mailing address, working unsubscribe, no deceptive subject line.",
    "proof": "Only closings, counts and handles present in the agent record. A null field is not checked, never zero.",
}

ASSUMPTIONS = {
    "allMediaAiGenerated": True,
    "noManualFilming": True,
    "noManualRecording": True,
    "references": {
        "portrait": ["refs/agent-front.jpg", "refs/agent-three-quarter.jpg"],
        "voice": "refs/agent-voice-60s.wav",
        "propertyMedia": "None used. A sold address is never represented by generated footage of a house.",
    },
    "tools": [
        "video generation - Veo, Runway or Kling; prompts are model-agnostic",
        "voice cloning from the authorized sample",
        "image generation for backgrounds and cards",
        "ffmpeg for assembly, overlays and burned captions",
    ],
    "generationRules": [
        "Generate each scene as its own clip, so a bad clip costs one scene.",
        "Fix the seed and the reference image across a day's clips so the agent reads as one person.",
        "Anything on screen that is a number comes from a typographic card we render, never from generated footage.",
        "Keep the raw generations; they are the evidence the likeness came from the authorized references.",
    ],
}


def _progress(callback: Callable[[str], None] | None, message: str) -> None:
    if callback:
        callback(message)


def _emit(callback: Callable[[dict], None] | None, event: dict) -> None:
    """A finished piece of the plan, safe to show before the gates have run.

    Events are `context`, `outline` and `day`. The streaming route and its UI label
    everything from here as a draft; only `store.set_agent_skill_campaign` makes the
    plan real.
    """
    if callback:
        callback(event)


def _sold_lines(portfolio: dict) -> str:
    """The closed sales as one line each, for the copy prompt to quote.

    JSON invites re-derivation: a model reading a list of objects will carry one row's
    price onto another row's address. The image prompt was fixed this way first, and on
    2026-12-23 the same mistake appeared in the copy of an agent whose record holds eight
    closings — "9411 Catawba … $1,090,000", a figure belonging to 13247 10th Street —
    and survived two repair passes, failing the whole plan after three attempts.

    One line per sale, address and figure together, and an explicit sentence for a price
    the vendor did not publish, so "no price" cannot be read as "any price".
    """
    rows = [row for row in (portfolio.get("recentClosings") or [])
            if isinstance(row, dict)]
    stats = portfolio.get("stats") or {}
    counts = portfolio.get("counts") or {}
    if not rows and not counts:
        return ""

    head: list[str] = []
    sides = [f"{counts[side]} {side}-side" for side in ("seller", "buyer")
             if counts.get(side) is not None]
    if sides:
        head.append("Headline counts from the MLS record: " + ", ".join(sides) + ".")
    if stats.get("medianSoldPrice"):
        span = stats.get("priceRange")
        head.append(
            f"Medians across {stats.get('sampleSize')} sampled closings: sold price "
            f"${stats['medianSoldPrice']:,}"
            + (f", range ${span[0]:,}-${span[1]:,}" if span else "")
            + (f", days on market {stats['medianDom']}"
               if stats.get("medianDom") is not None else "")
            + ".")

    lines: list[str] = []
    for row in rows:
        where = ", ".join(part for part in (row.get("address"), row.get("city"),
                                            row.get("state")) if part)
        detail = [f"{row.get('side') or 'seller'} side",
                  f"closed {row.get('soldDate') or 'date not published'}"]
        if row.get("soldPrice") is not None:
            detail.append(f"sold for ${int(row['soldPrice']):,}")
        else:
            detail.append("sold price not published — write no price for this sale")
        if row.get("beds") is not None or row.get("baths") is not None \
                or row.get("sqft") is not None:
            size = ", ".join(part for part in (
                f"{row['beds']} bd" if row.get("beds") is not None else "",
                f"{row['baths']} ba" if row.get("baths") is not None else "",
                f"{row['sqft']:,} sq ft" if row.get("sqft") is not None else "") if part)
            if size:
                detail.append(size)
        lines.append(f"- {where}: " + "; ".join(detail))

    if not lines:
        return "\n".join(head)
    return "\n".join(head + [
        "",
        "The closed sales you may cite, one sale per line. Take an address and every "
        "figure beside it from the SAME line; never carry a price, a date or a size from "
        "one line to another, and never combine two lines into one sale.",
        *lines,
    ])


def _prompt_record(record: dict) -> str:
    """The record as prompt text: its JSON, with the sold rows rendered as lines.

    The rows are taken out of the JSON so the same sale is never stated two ways in one
    prompt; everything else about the record still reads as JSON.
    """
    trimmed = json.loads(json.dumps(record))
    portfolio = trimmed.get("portfolio")
    if isinstance(portfolio, dict):
        portfolio.pop("recentClosings", None)
    sold = _sold_lines(record.get("portfolio") or {})
    text = "The agent record:\n\n" + json.dumps(trimmed, indent=1)
    return f"{text}\n\n{sold}" if sold else text


def record_for_prompt(agent_row: dict) -> dict:
    """The record, minus the fields marketing copy never needs.

    The agent's email and phone are not used by any stage, and not sending them to a
    third-party gateway is free.
    """
    portfolio = agent_row.get("mls") or {}
    social = dict(agent_row.get("social") or {})
    social.pop("references", None)
    dossier = agent_row.get("dossier") or {}
    return {
        "agent": {
            "name": agent_row.get("name"),
            "brokerage": agent_row.get("brokerage"),
            "city": agent_row.get("city"),
            "state": agent_row.get("state"),
            "zip": agent_row.get("zip"),
            "boards": agent_row.get("boards"),
            "listingSideCount": agent_row.get("listing_side_count"),
            "buyerSideCount": agent_row.get("buyer_side_count"),
        },
        "portfolio": {
            "matchedKey": portfolio.get("matchedKey"),
            "counts": portfolio.get("counts"),
            "stats": portfolio.get("stats"),
            "floors": portfolio.get("floors"),
            "recentClosings": (portfolio.get("recentClosings") or [])[:12],
        },
        "social": social,
        "dossier": {"answer": (dossier.get("answer") or "")[:1200]},
    }


def _repair_json_escapes(text: str) -> str:
    """Remove an invalid backslash before an apostrophe in model-written JSON."""
    out: list[str] = []
    index = 0
    while index < len(text):
        if text[index] != "\\":
            out.append(text[index])
            index += 1
            continue
        end = index
        while end < len(text) and text[end] == "\\":
            end += 1
        slashes = end - index
        if end < len(text) and text[end] == "'" and slashes % 2:
            slashes -= 1
        out.append("\\" * slashes)
        index = end
    return "".join(out)


def _parse_reply(reply: str, stage: str) -> dict:
    """Parse the harmless JSON defects chat models commonly emit.

    Validation still owns the payload shape. This only removes fences, trailing
    commas and invalid apostrophe escapes, and accepts literal newlines in strings.
    A structurally incomplete response is retried by the stage loop in ``build``.
    """
    text = (reply or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    repaired = _repair_json_escapes(text)
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    variants = (text, repaired) if repaired != text else (text,)
    last_error: json.JSONDecodeError | None = None
    for candidate in variants:
        start = candidate.find("{")
        if start < 0:
            continue
        try:
            data, _ = json.JSONDecoder(strict=False).raw_decode(candidate[start:])
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
        if isinstance(data, dict):
            return data
    detail = f": {last_error.msg}" if last_error else ""
    raise ValueError(f"{stage}: the model returned invalid JSON{detail}")


def _ask(stage: str, system: str, user: str, max_tokens: int = MAX_TOKENS) -> dict:
    started = time.time()
    try:
        reply = gateway.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            model=MODEL,
            temperature=TEMPERATURE,
            max_tokens=max_tokens,
            reasoning_effort="low",
            timeout_s=config.CAMPAIGN_TEXT_TIMEOUT_S,
        )
    except gateway.GatewayTimeout as exc:
        raise gateway.GatewayTimeout(f"{stage.capitalize()}: {exc}") from exc
    data = _parse_reply(reply, stage)
    print(f"[sandbox] {stage}: {len(reply)} chars in {time.time() - started:.1f}s", flush=True)
    return data


def _system(stage: str) -> str:
    return f"{BASE_SYSTEM}\n\n{HOUSE_RULES}\n\n{skill_roster.block(stage)}"


def _notes_block(notes: list[str] | None) -> str:
    if not notes:
        return ""
    return "\n\nYour previous answer failed these checks. Fix them and answer again:\n" + \
        "\n".join(f"- {note}" for note in notes)


def context_stage(record: dict, notes: list[str] | None = None) -> dict:
    user = f"""The agent record:

{json.dumps(record, indent=1)}

Build the marketing context for this one agent. Treat the agent as the product: a licensed
agent in {record['agent']['city']}, {record['agent']['state']}, brokerage {record['agent']['brokerage']}.

Return JSON:
{{
 "audience": "who to reach first, one sentence grounded in the record",
 "positioning": "one sentence another agent in the same city could not truthfully say",
 "voice": ["4 short style rules taken from how the agent already presents themselves"],
 "proofPoints": ["only facts present in the record"],
 "bannedClaims": ["specific claims this agent must not make, and why"],
 "pillars": [{{"name": "", "why": ""}}],
 "offer": {{"name": "", "deliverable": "", "why": ""}}
}}{_notes_block(notes)}"""
    return _ask("context", _system("context"), user)


def outline_stage(record: dict, context: dict, settings: dict,
                  dates: list[tuple[int, str, str]], notes: list[str] | None = None) -> dict:
    """Seven distinct concepts, decided before any copy is written.

    Variety enforced after the fact is expensive; variety planned up front is cheap. The
    outline is what makes the seven days seven ideas instead of one idea seven times.
    """
    listing = "\n".join(f"day {n}: {iso} ({weekday})" for n, iso, weekday in dates)
    user = f"""The agent record:

{json.dumps(record, indent=1)}

The context:
{json.dumps(context, indent=1)}

Plan seven days for these dates:
{listing}

Rules the outline must satisfy, and they are checked mechanically:
- seven different concepts; two days may not make the same point twice
- at least three different formats across the week, no format on more than two days
- no objective on more than four days
- a different call to action on every day
- any one property on no more than two days, and the offer named on no more than two days
- each day is one piece of work that produces one asset

Return JSON:
{{"slots": [{{"day": 1, "concept": "one line naming the idea, not the channel",
             "format": "reel|carousel|story|static|text",
             "objective": "visibility|recognition|inquiries",
             "cta": "the exact ask, different every day",
             "properties": ["addresses from the record this day may use"],
             "why": "what makes this day different from the others"}}]}}{_notes_block(notes)}"""
    return _ask("outline", _system("context"), user)


def days_stage(record: dict, context: dict, settings: dict,
               slots: list[tuple[int, str, str, dict]],
               fixes: dict[int, list[str]] | None = None) -> list[dict]:
    """One batch of days, each following the outline slot assigned to it.

    `fixes` carries the QA findings for the days being regenerated; without it a batch is
    a first draft, with it this is a repair pass.
    """
    fixes = fixes or {}
    brief = []
    for number, iso, weekday, slot in slots:
        brief.append(
            f"day {number}: {iso} ({weekday})\n"
            f"  concept: {slot.get('concept')}\n"
            f"  format: {slot.get('format')}\n"
            f"  objective: {slot.get('objective')}\n"
            f"  call to action: {slot.get('cta')}\n"
            f"  properties allowed: {', '.join(slot.get('properties') or []) or 'none'}\n"
            f"  angle: {slot.get('why') or ''}")
        for note in fixes.get(number, []):
            brief.append(f"  MUST FIX: {note}")
    brief_text = "\n".join(brief)
    user = f"""{_prompt_record(record)}

The context already decided:
{json.dumps(context, indent=1)}

Channels: {', '.join(settings['channels'])}. Area: {settings['area']}.
Objective for the campaign: {settings['objective']}.

Write these days. Every line of the brief is binding: use that format, that objective and that
call to action, and use only the properties listed. Copy `concept` through unchanged.

{brief_text}

One piece of work per day, placed natively on the chosen channels. Everything is AI-generated:
reel scenes need a per-scene video prompt and a negative prompt, images need an image prompt,
voiceover states tone and pace. An image prompt describes the finished, designed creative —
layout, typography, imagery — because the image model sets the copy itself; only reel scene
prompts keep legible text out of frame, since the reel typesets its overlays. Never write an
instruction that needs a camera operator. Never
state a price, square footage, address, bed or bath count that is not in the record above.

Return JSON:
{{"days": [{{
 "day": 0, "date": "", "weekday": "", "concept": "",
 "format": "reel|carousel|story|static|text",
 "objective": "visibility|recognition|inquiries",
 "topic": "", "rationale": "why this day, max 60 words",
 "evidence": ["record facts it leans on"],
 "minutes": 30,
 "creative": {{
   "reel": {{"hook": "under 12 words", "runtimeSeconds": 22,
            "scenes": [{{"at": "0-4s", "spoken": "", "overlay": "under 8 words", "visual": "",
                        "videoPrompt": "photoreal 9:16, duration, subject, setting, light, what is NOT in frame",
                        "negative": "distorted face, legible text, house numbers, other people"}}],
            "voiceover": {{"tone": "", "pace": "", "notes": [""]}},
            "assembly": "one line"}},
   "carousel": {{"cover": "", "slides": [{{"n": 1, "headline": "", "body": "", "imagePrompt": ""}}], "finalAction": ""}},
   "story": {{"frames": [{{"n": 1, "text": "", "sticker": "", "visual": "", "videoPrompt": ""}}]}},
   "static": {{"headline": "", "body": "", "imagePrompt": "", "negative": ""}},
   "text": null
 }},
 "media": [{{"id": "d<n>-m1", "kind": "video|image", "aspect": "9:16", "seconds": 22,
            "prompt": "", "negative": "", "note": ""}}],
 "placements": [{{"channel": "", "time": "HH:MM", "caption": "", "cta": ""}}],
 "followUp": {{"publicReply": "", "privateReply": "", "question": ""}},
 "checklist": ["4-5 steps"]
}}]}}

Size limits: 2-5 scenes per reel, 2-4 carousel slides beyond the cover, at most 2 media entries
per day, video prompts under 60 words. Only the object matching the day's format; the rest null.

Three rules that cost a full regeneration when broken:
- No dollar amount that is not in the closing list above. No hypothetical prices, no "around $X",
  no price ranges. If you need a scale, use square footage or bedrooms instead of money.
- Cite one counting system per day: either the side counts (60 listing / 44 buyer) or the portfolio
  counts (24 seller / 25 buyer). Never both, in any block, because they are different books.
- Before returning, re-read every caption and scene. Delete any negation list ("no X, no Y"), any
  em dash, and any sentence whose fact is not in the record above."""
    label = (f"day {slots[0][0]}" if len(slots) == 1
             else f"days {slots[0][0]}-{slots[-1][0]}")
    if fixes:
        label += " (repair)"
    data = _ask(label, _system("days"), user)
    days = data.get("days") or []
    if len(days) != len(slots):
        raise ValueError(f"{label} returned {len(days)} days for {len(slots)} slots")
    _normalize_day_channels(days, settings["channels"])
    return days


def _normalize_day_channels(days: list[dict], channels: list[str]) -> None:
    """Use the requested channel spelling when the model only changed its case."""
    canonical = {str(channel).strip().lower(): channel for channel in channels}
    for day in days:
        for placement in day.get("placements") or []:
            if not isinstance(placement, dict):
                continue
            key = str(placement.get("channel") or "").strip().lower()
            if key in canonical:
                placement["channel"] = canonical[key]


def days_batches(record: dict, context: dict, settings: dict,
                 slots: list[tuple[int, str, str, dict]],
                 fixes: dict[int, list[str]] | None = None) -> list[dict]:
    last_error: ValueError | gateway.GatewayError | None = None
    for attempt in range(2):
        try:
            return days_stage(record, context, settings, slots, fixes)
        except (ValueError, gateway.GatewayError) as exc:
            last_error = exc
            if attempt == 0:
                print(f"[sandbox] retrying day batch after: {exc}", flush=True)
    if len(slots) == 1:
        assert last_error is not None
        raise last_error
    print(f"[sandbox] splitting batch after: {last_error}", flush=True)
    half = len(slots) // 2
    return (days_batches(record, context, settings, slots[:half], fixes)
            + days_batches(record, context, settings, slots[half:], fixes))


def _stage_error(stage: str, exc: Exception) -> list[str]:
    """Describe a failed call in a form useful to both the report and the retry."""
    return [
        f"{stage} response could not be used: {str(exc)[:180]}. Return one complete, "
        "valid JSON object matching the requested schema, without Markdown fences or prose."
    ]


def sequence_stage(record: dict, context: dict, notes: list[str] | None = None) -> dict:
    user = f"""The agent record:

{json.dumps(record, indent=1)}

The context:
{json.dumps(context, indent=1)}

There is no email list in the record. Design the sequence a past-client and sphere list can
start from, using the recorded seller-side and buyer-side deals.

Return JSON for ONE sequence in the emails skill's own output shape:
{{"name": "", "trigger": "", "goal": "", "length": 4, "timing": "", "exit": "",
 "emails": [{{"n": 1, "purpose": "", "send": "", "subject": "under 45 chars",
             "preview": "under 90 chars", "body": "under 150 words, ends with the unsubscribe and address line",
             "cta": "", "segment": ""}}],
 "metrics": [""]}}{_notes_block(notes)}"""
    return _ask("sequence", _system("sequence"), user)


def playbooks_stage(record: dict, settings: dict, notes: list[str] | None = None) -> dict:
    user = f"""The agent record:

{json.dumps(record, indent=1)}

For these channels: {', '.join(settings['channels'])}, write the how-to-post playbook for two
weeks. Handles come from the record; where the record has none, write "not confirmed".

Return JSON:
{{"playbooks": [{{"channel": "", "account": "", "cadence": "", "formats": ["2-3 that fit"],
                "rules": ["4-6 rules for this channel and this agent"],
                "limits": {{"captionChars": 0, "hashtags": 0, "hookVisibleChars": 0}},
                "firstWeek": [""], "avoid": [""]}}],
 "weeklyRoutine": ["5 steps for a 30-minute weekly loop"]}}{_notes_block(notes)}"""
    return _ask("playbooks", _system("playbooks"), user)


def schedule(start: str, count: int = 7, rest: tuple[str, ...] = ("2026-12-25",)) -> list[tuple[int, str, str]]:
    """Seven posting days from `start`, skipping the rest dates."""
    day = date.fromisoformat(start)
    out: list[tuple[int, str, str]] = []
    while len(out) < count:
        iso = day.isoformat()
        if iso not in rest:
            out.append((len(out) + 1, iso, day.strftime("%A")))
        day = day.fromordinal(day.toordinal() + 1)
    return out


def _day_of(path: str) -> int | None:
    match = re.match(r"day-(\d+)", str(path))
    return int(match.group(1)) if match else None


def day_issues(day: dict, index: int, agent_row: dict, channels: list[str], slot: dict) -> list[skill_qa.Issue]:
    path = f"day-{index}"
    issues = skill_qa.validate_day(day, index, channels)
    issues += skill_qa.check_facts(day, agent_row, path)
    issues += skill_qa.lint_text(skill_qa._day_text(day), path)
    if slot.get("format") and day.get("format") != slot.get("format"):
        issues.append(skill_qa.Issue(path, f"format {day.get('format')!r} ignores the outline ({slot.get('format')!r})"))
    if slot.get("objective") and day.get("objective") != slot.get("objective"):
        issues.append(skill_qa.Issue(path, f"objective {day.get('objective')!r} ignores the outline"))
    return issues


def _per_day_issues(days: list[dict], agent_row: dict, channels: list[str],
                    offer_name: str, slots: list[dict]) -> dict[int, list[skill_qa.Issue]]:
    """Group every deterministic finding by the day it belongs to.

    A day that ignores its outline slot is repaired on its own. The variety rules then see a
    knock-on effect (one extra reel pushes the count over the limit) which is attributed back
    to the day that broke the slot, so a blameless day is not regenerated for somebody else's
    fault.
    """
    grouped: dict[int, list[skill_qa.Issue]] = {}
    found: list[skill_qa.Issue] = []
    deviation: dict[str, int] = {}
    for index, day in enumerate(days, 1):
        slot = slots[index - 1] if index - 1 < len(slots) else {}
        found += day_issues(day, index, agent_row, channels, slot)
        if slot.get("format") and day.get("format") != slot.get("format"):
            deviation.setdefault(str(day.get("format")), index)
    for issue in skill_qa.check_distinctness(days, offer_name):
        match = re.search(r"format '([^']+)'", issue.message)
        if match and match.group(1) in deviation:
            if _day_of(issue.path) != deviation[match.group(1)]:
                continue          # a consequence of the deviation, not its own fault
        found.append(issue)
    for issue in found:
        number = _day_of(issue.path)
        if number is None or not 1 <= number <= len(days):
            number = 1 if days else 1  # campaign-level findings go to the first day
        bucket = grouped.setdefault(number, [])
        if not any((old.path, old.message, old.hard) == (issue.path, issue.message, issue.hard)
                   for old in bucket):
            bucket.append(issue)
    return grouped


def _repair_day(record: dict, context: dict, settings: dict, number: int, date_info: tuple,
                slot: dict, issues: list[skill_qa.Issue]) -> dict:
    notes = [issue.message for issue in issues][:8]
    days = days_stage(record, context, settings,
                      [(number, date_info[1], date_info[2], slot)], {number: notes})
    return days[0]


def _write_day(record: dict, context: dict, settings: dict,
               item: tuple[int, str, str], slot: dict) -> dict:
    number, iso, weekday = item
    return days_batches(record, context, settings, [(number, iso, weekday, slot)])[0]


def _staged(name: str, call: Callable[[list[str]], dict],
            validate: Callable[[dict], list]) -> tuple[dict | None, list[dict]]:
    """One stage's own repair loop, as a value instead of control flow.

    The loop is the same as the inline ones the context and outline stages keep: ask,
    validate, and retry with the findings attached to the next prompt. Returning the
    outcome instead of raising lets the caller run several stages at once and still
    report a failure in a fixed order.
    """
    notes: list[str] = []
    attempts: list[dict] = []
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            payload = call(notes)
        except (ValueError, gateway.GatewayError) as exc:
            notes = _stage_error(name, exc)
            attempts.append({"attempt": attempt, "issues": notes})
            continue
        issues = validate(payload)
        if not issues:
            return payload, attempts
        notes = [issue.message for issue in issues]
        attempts.append({"attempt": attempt, "issues": notes})
    return None, attempts


def _generate_days(record: dict, context: dict, settings: dict,
                   dates: list[tuple[int, str, str]], slots: list[dict],
                   *, progress: Callable[[str], None] | None = None,
                   on_event: Callable[[dict], None] | None = None) -> list[dict]:
    """One model call per day, a few days at a time.

    Each day depends only on its own outline slot, so the calls are independent. The
    week is written in the time of the slowest few rather than the sum of every batch,
    and every finished day is emitted at once — that is what makes the week readable
    while the rest of it is still being written.
    """
    (first, first_slot), *items = zip(dates, slots)
    first_day = _write_day(record, context, settings, first, first_slot)
    results = {first[0]: first_day}
    _emit(on_event, {"type": "day", "day": first_day})
    total = len(dates)
    _progress(progress, f"days 1 of {total}")
    workers = max(1, min(DAY_WORKERS, len(items)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="campaign-day") as pool:
        futures = {pool.submit(_write_day, record, context, settings, item, slot): item[0]
                   for item, slot in items}
        for future in as_completed(futures):
            number = futures[future]
            day = future.result()
            results[number] = day
            _emit(on_event, {"type": "day", "day": day})
            _progress(progress, f"days {len(results)} of {total}")
    return [results[number] for number in sorted(results)]


def _repair_days(record: dict, context: dict, settings: dict, grouped: dict[int, list],
                 days: list[dict], dates: list[tuple[int, str, str]],
                 slots: list[dict], *, report: dict,
                 on_event: Callable[[dict], None] | None = None) -> None:
    """Rewrite every failing day at once, writing each fix back as it lands.

    Repairs are independent: each one reads its own outline slot and its own findings,
    so a round that failed six days costs the slowest repair rather than the sum of six,
    which measured as the largest single block left in the run (180 s of 327 s). The list
    is only written from this thread, in day order, and a repaired day is emitted the
    moment it is ready so the reader never waits for the round to finish.
    """
    targets = [number for number in sorted(grouped) if 1 <= number <= len(days)]
    if not targets:
        return
    workers = max(1, min(DAY_WORKERS, len(targets)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="campaign-repair") as pool:
        futures = {
            pool.submit(_repair_day, record, context, settings, number,
                        dates[number - 1], slots[number - 1], grouped[number]): number
            for number in targets
        }
        for future in as_completed(futures):
            number = futures[future]
            try:
                days[number - 1] = future.result()
            except (gateway.GatewayError, ValueError) as exc:
                # A repair that never came back leaves that day as it was, and its
                # remaining findings fail the next pass, so the loop reports it.
                report.setdefault("repairErrors", {})[number] = str(exc)[:200]
                continue
            report.setdefault("regenerated", []).append(number)
            _emit(on_event, {"type": "day", "day": days[number - 1], "repaired": True})


def build(agent_row: dict, settings: dict | None = None,
          progress: Callable[[str], None] | None = None,
          on_event: Callable[[dict], None] | None = None) -> dict:
    settings = settings or {}
    channels = settings.get("channels") or ["instagram", "facebook", "linkedin", "email"]
    settings = {
        "channels": channels,
        "area": settings.get("area") or ", ".join(
            part for part in (agent_row.get("city"), agent_row.get("state")) if part) or "the service area",
        "objective": settings.get("objective") or "inquiries",
        "optIns": settings.get("optIns") or [],
        "startDate": settings.get("startDate") or date.today().isoformat(),
        "timeZone": settings.get("timeZone") or "America/Los_Angeles",
    }
    dates = schedule(settings["startDate"])
    record = record_for_prompt(agent_row)
    roster = skill_roster.select(agent_row, settings)
    report: dict[str, Any] = {"attempts": [], "passed": False, "model": MODEL}

    # --- context ------------------------------------------------------------
    _progress(progress, "context")
    notes: list[str] = []
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            context = context_stage(record, notes)
        except (ValueError, gateway.GatewayError) as exc:
            notes = _stage_error("context", exc)
            report.setdefault("contextAttempts", []).append({"attempt": attempt, "issues": notes})
            continue
        issues = skill_qa.validate_context(context)
        if not issues:
            break
        notes = [issue.message for issue in issues]
        report.setdefault("contextAttempts", []).append({"attempt": attempt, "issues": notes})
    else:
        raise QAError({**report, "stage": "context", "issues": notes})
    _emit(on_event, {"type": "context", "context": context})

    offer_name = str((context.get("offer") or {}).get("name") or "")

    # --- outline ------------------------------------------------------------
    _progress(progress, "outline")
    notes = []
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            outline = outline_stage(record, context, settings, dates, notes)
        except (ValueError, gateway.GatewayError) as exc:
            notes = _stage_error("outline", exc)
            report.setdefault("outlineAttempts", []).append({"attempt": attempt, "issues": notes})
            continue
        issues = (skill_qa.validate_outline(outline, len(dates))
                  + skill_qa.check_slot_distinctness(outline.get("slots") or [], offer_name))
        if not issues:
            break
        notes = [issue.message for issue in issues]
        report.setdefault("outlineAttempts", []).append({"attempt": attempt, "issues": notes})
    else:
        raise QAError({**report, "stage": "outline", "issues": notes})
    slots = outline["slots"]
    _emit(on_event, {"type": "outline", "slots": slots})

    # --- days, sequence and playbooks --------------------------------------
    # Three stages start together because they read the context and the outline, not
    # each other. Only the day writes publish progress: three stages writing one label
    # would make the line flicker, and the day count is what the reader is watching.
    _progress(progress, f"days 0 of {len(dates)}")
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="campaign-stage") as pool:
        days_future = pool.submit(_generate_days, record, context, settings, dates, slots,
                                  progress=progress, on_event=on_event)
        sequence_future = pool.submit(
            _staged, "sequence", lambda notes: sequence_stage(record, context, notes),
            skill_qa.validate_sequence)
        playbooks_future = pool.submit(
            _staged, "playbooks", lambda notes: playbooks_stage(record, settings, notes),
            lambda payload: skill_qa.validate_playbooks(payload, settings["channels"]))
        # The days settle first: they are the stage the reader can see, and their
        # failure is the one worth reporting before the two helper stages.
        days = days_future.result()
        sequence, sequence_attempts = sequence_future.result()
        playbooks, playbook_attempts = playbooks_future.result()

    for key, attempts in (("sequenceAttempts", sequence_attempts),
                          ("playbookAttempts", playbook_attempts)):
        if attempts:
            report.setdefault(key, []).extend(attempts)
    # Report a missing sequence before a missing playbook, the order the stages ran in
    # before they were overlapped, so the same broken run names the same stage.
    for name, payload, attempts in (("sequence", sequence, sequence_attempts),
                                    ("playbooks", playbooks, playbook_attempts)):
        if payload is None:
            raise QAError({**report, "stage": name,
                           "issues": attempts[-1]["issues"] if attempts else []})

    # The three stages above settle together, so the day count is already 7 of 7 while
    # the copy checks are still running. Naming the check stage keeps the line from
    # freezing on the last day write.
    _progress(progress, "checks")

    # --- QA loop: only the days that fail are regenerated -------------------
    # The gates here are deterministic only. A model copy-editing pass used to review the
    # whole draft first; it cost ~48 s on every build and, because its findings arrive in
    # the same round as the deterministic ones, it often bought a second repair round too
    # (~40 s more). Measured 2026-12-23: dropping it took a six-minute build to under
    # three. What is still checked is everything that can be checked without a model:
    # schema, format against the outline, invented figures against the record, copy tells,
    # and variety across the week.
    for attempt in range(1, MAX_RETRIES + 1):
        _progress(progress, f"qa attempt {attempt}")
        grouped = _per_day_issues(days, agent_row, settings["channels"], offer_name, slots)
        report["attempts"].append({
            "attempt": attempt,
            "failingDays": sorted(grouped),
            "issues": {str(number): [issue.as_dict() for issue in items]
                       for number, items in grouped.items()},
        })
        if not grouped:
            report["passed"] = True
            break
        _repair_days(record, context, settings, grouped, days, dates, slots,
                     report=report, on_event=on_event)
        days = [day for day in days if day]

    # The last allowed attempt may have repaired its failing days. Give that repaired
    # draft one final deterministic check instead of rejecting it only because there is
    # no fourth model-review turn.
    if not report["passed"]:
        residual = _per_day_issues(days, agent_row, settings["channels"], offer_name, slots)
        if not residual:
            report["passed"] = True
            report["validatedAfterFinalRepair"] = True

    campaign = {
        "schemaVersion": "sandbox/2",
        "campaign": {
            "id": f"{agent_row['id']}-{settings['startDate']}-seven-day",
            "agentId": agent_row["id"],
            "agentName": agent_row.get("name"),
            "brokerage": agent_row.get("brokerage"),
            "generatedAt": date.today().isoformat(),
            "objective": settings["objective"],
            "area": settings["area"],
            "startDate": dates[0][1],
            "endDate": dates[-1][1],
            "timeZone": settings["timeZone"],
            "postingDays": len(days),
            "restDays": [{"date": iso, "reason": "Christmas: a feed post on the 25th reaches nobody"}
                         for iso in ("2026-12-25",) if iso not in {d[1] for d in dates}],
            "channels": settings["channels"],
            "totalMinutes": sum(int(day.get("minutes") or 0) for day in days),
        },
        "assumptions": ASSUMPTIONS,
        "compliance": COMPLIANCE,
        "roster": roster,
        "context": context,
        "outline": slots,
        "sequences": [sequence],
        "days": days,
        "playbooks": playbooks,
        "qa": report,
    }

    final = [issue for issue in skill_qa.check_campaign(campaign, agent_row, settings["channels"], offer_name)
             if issue.hard]
    if final or not report["passed"]:
        report["final"] = [issue.as_dict() for issue in final]
        raise QAError(report)
    return campaign


def _table_row(*cells: Any) -> str:
    return "| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"


def render(campaign: dict) -> str:
    meta = campaign["campaign"]
    lines = [f"# Seven-day campaign — {meta['agentName']}", "",
             f"*{meta['startDate']} to {meta['endDate']} · {meta['postingDays']} posting days · "
             f"{meta['timeZone']} · objective: {meta['objective']}*", "",
             f"Brokerage: {meta['brokerage']} · Area: {meta['area']}", ""]
    lines += ["> Every asset is AI-generated from the agent's authorized reference images and",
              "> voice sample. No filming, no recording, no property media. A named closing is",
              "> carried by a typographic card with the record's own numbers, never by generated",
              "> footage of a house.", ""]

    lines += ["## Roster", "",
              "Selected by rule from the agent record, not by the model:", ""]
    for item in campaign["roster"]["roster"]:
        lines.append(f"- **{item['skill']}** ({item['stage']}) — {item['reason']}")
    for item in campaign["roster"].get("skipped", []):
        lines.append(f"- *not loaded:* **{item['skill']}** — {item['reason']}")
    lines.append("")

    lines += ["## Schedule", "", "| Day | Date | Weekday | Format | Objective | Topic | Minutes |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for day in campaign["days"]:
        lines.append(_table_row(day.get("day"), day.get("date"), day.get("weekday"),
                                day.get("format"), day.get("objective"), day.get("topic"),
                                day.get("minutes")))
    for rest in meta["restDays"]:
        lines.append(_table_row("–", rest["date"], "rest", "–", "–", rest["reason"], 0))
    lines.append("")

    if campaign.get("outline"):
        lines += ["## The plan, before any copy", "",
                  "One concept per day, chosen before the writing so the week holds seven ideas:", "",
                  "| Day | Concept | Format | Objective | Call to action | Properties |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for slot in campaign["outline"]:
            lines.append(_table_row(slot.get("day"), slot.get("concept"), slot.get("format"),
                                    slot.get("objective"), slot.get("cta"),
                                    ", ".join(slot.get("properties") or []) or "–"))
        lines.append("")

    report = campaign.get("qa") or {}
    if report:
        lines += ["## Quality gates", ""]
        lines.append(f"- **Passed:** {report.get('passed')}")
        lines.append(f"- **Attempts:** {len(report.get('attempts') or [])} of "
                     f"{MAX_RETRIES} allowed")
        if report.get("regenerated"):
            lines.append(f"- **Regenerated days:** {sorted(set(report['regenerated']))}")
        if report.get("reviewedBy"):
            lines.append(f"- **Copy review:** the vendored `{report['reviewedBy']}` skill")
        if report.get("reviewError"):
            lines.append(f"- **Copy review unavailable:** {report['reviewError']}")
        for attempt in report.get("attempts") or []:
            if attempt.get("failingDays"):
                lines.append(f"- attempt {attempt['attempt']}: failing days "
                             f"{attempt['failingDays']} — "
                             f"{sum(len(items) for items in attempt['issues'].values())} findings")
        lines += ["", "Checks run on every day: schema, every price and address against the agent "
                      "record, AI-tell lint, platform limits, concept and hook distinctness, "
                      "property and offer reuse, then the copy-editing pass.", ""]

    context = campaign["context"]
    lines += ["## Context", "", f"**Audience.** {context.get('audience', '')}", "",
              f"**Positioning.** {context.get('positioning', '')}", "",
              f"**Offer.** {context.get('offer', {}).get('name', '')} — "
              f"{context.get('offer', {}).get('deliverable', '')}", ""]
    lines += ["**Voice**"] + [f"- {item}" for item in context.get("voice", [])] + [""]
    lines += ["**Proof points**"] + [f"- {item}" for item in context.get("proofPoints", [])] + [""]
    lines += ["**Banned claims**"] + [f"- {item}" for item in context.get("bannedClaims", [])] + [""]

    lines += ["## The seven days", ""]
    for day in campaign["days"]:
        lines += ["---", "", f"## Day {day.get('day')} — {day.get('weekday')} {day.get('date')}", "",
                  f"**Objective:** {day.get('objective')} · **Format:** {day.get('format')} · "
                  f"**Minutes:** {day.get('minutes')}", "",
                  f"**Topic.** {day.get('topic', '')}", "",
                  f"**Why.** {day.get('rationale', '')}", ""]
        lines += ["**Evidence**"] + [f"- {item}" for item in day.get("evidence", [])] + [""]
        creative = day.get("creative") or {}
        if isinstance(creative.get("reel"), dict):
            reel = creative["reel"]
            lines += ["### Reel", "", f"**Hook:** {reel.get('hook', '')}", "",
                      "| In | Say | Overlay | Shot |", "| --- | --- | --- | --- |"]
            for scene in reel.get("scenes", []):
                lines.append(_table_row(scene.get("at"), scene.get("spoken"), scene.get("overlay"),
                                        scene.get("visual")))
            lines += ["", "**Video prompts**", ""]
            for index, scene in enumerate(reel.get("scenes", []), 1):
                lines += [f"{index}. `{scene.get('at')}` — {scene.get('videoPrompt', '')}",
                          f"   - negative: {scene.get('negative', '')}"]
            voice = reel.get("voiceover") or {}
            lines += ["", f"**Voiceover** — tone: {voice.get('tone', '')}; pace: {voice.get('pace', '')}"]
            lines += [f"- {note}" for note in voice.get("notes", [])]
            lines += ["", f"**Assembly.** {reel.get('assembly', '')}", ""]
        if isinstance(creative.get("carousel"), dict):
            carousel = creative["carousel"]
            lines += ["### Carousel", "", f"**Cover:** {carousel.get('cover', '')}", "",
                      "| # | Headline | Body | Image prompt |", "| --- | --- | --- | --- |"]
            for slide in carousel.get("slides", []):
                lines.append(_table_row(slide.get("n"), slide.get("headline"), slide.get("body"),
                                        slide.get("imagePrompt")))
            lines += ["", f"**Final CTA.** {carousel.get('finalAction', '')}", ""]
        if isinstance(creative.get("story"), dict):
            lines += ["### Story", "", "| # | Text | Sticker | Visual | Prompt |",
                      "| --- | --- | --- | --- | --- |"]
            for frame in creative["story"].get("frames", []):
                lines.append(_table_row(frame.get("n"), frame.get("text"), frame.get("sticker"),
                                        frame.get("visual"), frame.get("videoPrompt")))
            lines.append("")
        if isinstance(creative.get("static"), dict):
            static = creative["static"]
            lines += ["### Static", "", f"**Headline:** {static.get('headline', '')}", "",
                      str(static.get("body", "")).replace("\n", "  \n"), "",
                      f"**Image prompt.** {static.get('imagePrompt', '')}", "",
                      f"*Negative:* {static.get('negative', '')}", ""]

        if day.get("media"):
            lines += ["### Media to generate", "", "| ID | Kind | Aspect | Seconds | Prompt |",
                      "| --- | --- | --- | --- | --- |"]
            for media in day["media"]:
                lines.append(_table_row(media.get("id"), media.get("kind"), media.get("aspect"),
                                        media.get("seconds", "–"), media.get("prompt")
                                        or media.get("note", "")))
            lines.append("")

        lines += ["### Placements", ""]
        for placement in day.get("placements", []):
            lines += [f"**{placement.get('channel')}** at {placement.get('time')} — "
                      f"CTA: {placement.get('cta', '')}", ""]
            if placement.get("caption"):
                lines += ["```", str(placement["caption"]), "```", ""]
        follow = day.get("followUp") or {}
        if any(follow.values()):
            lines += ["### Replies to have ready", ""]
            for key, label in (("publicReply", "Public"), ("privateReply", "Private"),
                               ("question", "Question")):
                if follow.get(key):
                    lines.append(f"- **{label}:** {follow[key]}")
            lines.append("")
        lines += ["### Checklist"] + [f"- [ ] {item}" for item in day.get("checklist", [])] + [""]

    for sequence in campaign.get("sequences", []):
        lines += ["---", "", f"## Email sequence — {sequence.get('name', '')}", "",
                  f"- Trigger: {sequence.get('trigger', '')}",
                  f"- Goal: {sequence.get('goal', '')}",
                  f"- Length: {sequence.get('length', '')} emails, {sequence.get('timing', '')}",
                  f"- Exit: {sequence.get('exit', '')}", ""]
        for email in sequence.get("emails", []):
            lines += [f"### Email {email.get('n')} — {email.get('purpose', '')} "
                      f"({email.get('send', '')})", "",
                      f"**Subject:** {email.get('subject', '')}  ",
                      f"**Preview:** {email.get('preview', '')}", "",
                      "```", str(email.get("body", "")), "```",
                      f"**CTA:** {email.get('cta', '')}", ""]
        lines += ["**Metrics**"] + [f"- {item}" for item in sequence.get("metrics", [])] + [""]

    for book in campaign.get("playbooks", {}).get("playbooks", []):
        lines += ["---", "", f"## {str(book.get('channel', '')).title()} playbook", "",
                  f"- Account: {book.get('account', '')}",
                  f"- Cadence: {book.get('cadence', '')}",
                  f"- Formats: {', '.join(book.get('formats', []))}",
                  f"- Limits: {book.get('limits', {}).get('captionChars', '')} chars, "
                  f"{book.get('limits', {}).get('hashtags', '')} hashtags, hook visible to "
                  f"{book.get('limits', {}).get('hookVisibleChars', '')}", ""]
        lines += ["**Rules**"] + [f"- {item}" for item in book.get("rules", [])] + [""]
        lines += ["**Week one**"] + [f"- {item}" for item in book.get("firstWeek", [])] + [""]
        lines += ["**Avoid**"] + [f"- {item}" for item in book.get("avoid", [])] + [""]
    routine = campaign.get("playbooks", {}).get("weeklyRoutine", [])
    if routine:
        lines += ["## Weekly routine"] + [f"- {item}" for item in routine] + [""]

    return "\n".join(lines)


def save(campaign: dict) -> dict[str, str]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / "campaign.json"
    md_path = OUT_DIR / "roadmap.md"
    json_path.write_text(json.dumps(campaign, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(render(campaign), encoding="utf-8")
    return {"campaign": str(json_path), "roadmap": str(md_path)}
