"""Optional AI copy for campaigns: one draft, then the existing fair-housing audit.

This is the only place a campaign can spend a model call, and it is opt-in per
request (`useAI: true`, live mode only). Two calls happen at most:

1. one structured draft through `gateway.chat` -- headline, message, selling
   points and per-channel captions, answered as JSON in the prompt because the
   gateway rejects `response_format` (see `gateway.chat`'s docstring);
2. `gateway.audit_copy` over the joined draft, whose `original -> replacement`
   pairs are applied back to each piece.

The audited pairs are returned to the caller so the UI can show what was
rewritten. If a fact is missing it stays missing: the prompt says so, and the
template renderer drops the clause either way.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import gateway
from .workspace_campaign_engine import CHANNELS

SYSTEM = """You write marketing copy for one real-estate campaign.

Hard rules:
- Use ONLY the supplied facts. Never invent prices, square footage, bedrooms, bathrooms,
  schools, distances, views, renovations, dates, awards, agent history or statistics.
- `null` means "not recorded". Treat it as unknown, never as zero, and never invent a
  plausible value for it.
- Never state or imply anything about race, colour, religion, sex, handicap, familial status
  or national origin, and never use coded substitutes: safe neighbourhood, exclusive,
  family-friendly, perfect for young families, integrated, master bedroom, walking distance.
- Describe the property. Never describe the neighbours, the future occupants or the local
  demographic.
- Do not promise investment returns, appreciation, a quick sale or a price outcome.
- Do not add contact details, a brokerage or a licence number that were not supplied.
- Write only in the requested language. No markdown, no code fence, no commentary.

Return STRICT JSON with exactly this shape:
{"headline": "at most 12 words",
 "message": "one or two sentences",
 "sellingPoints": ["3-5 short points, each a fact from the record"],
 "captions": {"<channel id>": "the finished copy for that channel"}}
Include a caption only for the channel ids listed. Keep every caption within its
character limit, and give each one a call to action drawn from the campaign's cta."""


def _facts_payload(copy: dict, facts: dict) -> dict[str, Any]:
    """The record as the model sees it. Absent stays null."""
    return {
        "address": facts.get("address") or None,
        "city": facts.get("city") or None,
        "state": facts.get("state") or None,
        "status": facts.get("status") or None,
        "list_price": facts.get("price"),
        "bedrooms": facts.get("beds"),
        "bathrooms": facts.get("baths"),
        "living_area_sqft": facts.get("sqft"),
        "saved_description": facts.get("description") or None,
        "features": facts.get("features") or [],
        "photo_count": facts.get("photos") and len(facts["photos"]) or 0,
        "open_house": facts.get("openHouse") or None,
        "agent": copy.get("agent") or None,
        "brokerage": copy.get("brokerage") or None,
    }


def draft(campaign: dict, copy: dict, facts: dict, channels: list[str],
          model: str | None = None) -> dict:
    """One generation call. Raises ValueError when the reply is unusable."""
    usable = [c for c in channels if c in CHANNELS and c != "video"]
    if not usable:
        raise ValueError("there is no channel to write copy for")
    brief = campaign.get("brief") or {}
    user = (
        f"Objective: {campaign.get('objective') or 'introduce the listing'}\n"
        f"Direction: {campaign.get('direction') or 'calm and editorial'}\n"
        f"Language: {'Spanish' if copy.get('language') == 'es' else 'English'}\n"
        f"Duration: {campaign.get('duration') or 14} days\n"
        f"Call to action: {copy.get('cta') or 'book a private tour'}\n"
        f"Channels and limits:\n"
        + "\n".join(f"- {c}: {CHANNELS[c]['label']}, at most {CHANNELS[c]['limit']} characters"
                    for c in usable)
        + "\n\nSaved facts (JSON; null is unknown):\n"
        + json.dumps(_facts_payload(copy, facts), ensure_ascii=False, indent=1)
        + (f"\n\nExisting brief the agent wrote (improve, do not contradict):\n"
           + json.dumps({k: brief.get(k) for k in ("headline", "message",
                                                   "sellingPoints") if brief.get(k)},
                        ensure_ascii=False, indent=1)
           if any(brief.get(k) for k in ("headline", "message", "sellingPoints")) else "")
        + "\n\nWrite the JSON described in the system message."
    )
    reply = gateway.chat(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        model=model, temperature=0.5, max_tokens=8000, reasoning_effort="low",
    )
    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip())
    try:
        data, _ = json.JSONDecoder().raw_decode(clean)
    except json.JSONDecodeError as exc:
        raise ValueError("the model did not return usable JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("the model did not return a JSON object")

    def text(value: Any, limit: int) -> str:
        return value.strip()[:limit] if isinstance(value, str) and value.strip() else ""

    captions_raw = data.get("captions") if isinstance(data.get("captions"), dict) else {}
    captions: dict[str, str] = {}
    for channel in usable:
        value = text(captions_raw.get(channel), CHANNELS[channel]["limit"])
        if value:
            captions[channel] = value
    points = [text(p, 200) for p in (data.get("sellingPoints") or [])
              if isinstance(p, str)][:5]
    headline = text(data.get("headline"), 160)
    message = text(data.get("message"), 600)
    if not headline and not message and not captions:
        raise ValueError("the model returned no usable copy")
    return {"headline": headline, "message": message,
            "sellingPoints": [p for p in points if p], "captions": captions}


def audit(copy: dict) -> dict:
    """The project's existing fair-housing pass over everything the model wrote."""
    pieces: list[str] = [copy.get("headline") or "", copy.get("message") or ""]
    pieces.extend(copy.get("sellingPoints") or [])
    pieces.extend((copy.get("captions") or {}).values())
    joined = "\n\n[[[ASSET]]]\n\n".join(piece for piece in pieces if piece)
    if not joined.strip():
        return {"edits": [], "safeText": "", "applied": 0}
    result = gateway.audit_copy(joined)
    edits = [e for e in (result.get("edits") or []) if isinstance(e, dict)]
    return {
        "edits": edits,
        "safeText": result.get("safe_text") or joined,
        "applied": sum(1 for e in edits if e.get("original") and e.get("replacement")),
    }


def apply_edits(text: str, edits: list[dict]) -> str:
    """Apply only pairs the audit named; an edit is never guessed."""
    out = text
    for edit in edits:
        original = edit.get("original") or ""
        replacement = edit.get("replacement") or ""
        if isinstance(original, str) and isinstance(replacement, str) \
                and original and original in out:
            out = out.replace(original, replacement, 1)
    return out


def enhance(campaign: dict, copy: dict, facts: dict, channels: list[str],
            model: str | None = None) -> dict:
    """Draft + audit + apply. Returns the copy for `plan_copy` and the audit log."""
    drafted = draft(campaign, copy, facts, channels, model=model)
    audited = audit(drafted)
    edits = audited["edits"]
    cleaned = {
        "headline": apply_edits(drafted["headline"], edits),
        "message": apply_edits(drafted["message"], edits),
        "sellingPoints": [apply_edits(point, edits) for point in drafted["sellingPoints"]],
        "captions": {channel: apply_edits(text, edits)
                     for channel, text in drafted["captions"].items()},
    }
    return {"copy": cleaned, "audit": edits, "auditApplied": audited["applied"]}
