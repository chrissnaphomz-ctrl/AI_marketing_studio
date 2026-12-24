"""Gateway client for the text models (listing copy) and gpt-image-2 (photo edits).

Only stdlib is used, matching the rest of the repo.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request

from . import config


class GatewayError(RuntimeError):
    """The gateway answered with an error we should surface to the user."""


class GatewayTimeout(GatewayError):
    """A text model request exceeded the configured socket timeout."""


# Statuses that mean "ask again": no image was produced, so a retry costs nothing.
_TRANSIENT_HTTP = {408, 409, 429, 500, 502, 503, 504}


# --------------------------------------------------------------------------- #
# transport
# --------------------------------------------------------------------------- #

def _headers(key: str) -> dict[str, str]:
    # A populated project allow-list 403s the image routes on this gateway.
    return {"Authorization": f"Bearer {key}", "OpenAI-Project": ""}


def chat(messages: list[dict], *, model: str | None = None, temperature: float = 0.7,
         max_tokens: int = 8000,
         reasoning_effort: str | None = "low", timeout_s: int | None = None) -> str:
    """One chat completion. Returns the assistant text.

    These models reason before they answer, and that reasoning is billed against
    `max_tokens`. Measured against this gateway: max_tokens=1200 on a long MLS
    record burned 12,352 characters of reasoning and returned empty content with
    finish_reason "length". With an 8000 budget the same prompt finishes in 4-15 s.
    An empty `content` is therefore treated as a hard failure, never as an answer.

    `reasoning_effort="low"` roughly halves latency (7.6 s vs 14.7 s) without
    shortening the output; "minimal" trims it further to ~4 s.

    Callers that need JSON ask for it in the prompt and strip a ``` fence.
    Never send `response_format` here: on this gateway the `openai/gpt-6.x`
    models answer it with empty `content` and `finish_reason="length"` in under
    2 s at any budget (1200-20000), with no reasoning counted — a rejected
    reply, not a truncated one.
    """
    key = config.gateway_key()
    payload = {
        "model": model or config.TEXT_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    # `response_format` is intentionally never sent — see the docstring.

    request = urllib.request.Request(
        f"{config.GATEWAY_BASE.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={**_headers(key), "Content-Type": "application/json"},
        method="POST",
    )
    timeout_s = config.TEXT_TIMEOUT_S if timeout_s is None else timeout_s
    timeout_message = f"text model request timed out after {timeout_s} seconds"
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise GatewayError(f"text model HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise GatewayTimeout(timeout_message) from exc
        raise GatewayError(f"text model network error: {exc.reason}") from exc
    except TimeoutError as exc:
        raise GatewayTimeout(timeout_message) from exc
    except json.JSONDecodeError as exc:
        raise GatewayError(f"text model returned non-JSON: {exc}") from exc

    if body.get("error"):
        raise GatewayError(f"text model error: {json.dumps(body['error'])[:300]}")

    try:
        choice = body["choices"][0]
        content = choice["message"].get("content") or ""
    except (KeyError, IndexError) as exc:
        raise GatewayError(f"unexpected text model reply: {json.dumps(body)[:300]}") from exc

    finish = choice.get("finish_reason")
    if finish == "length":
        raise GatewayError(
            f"text model response was truncated at the {max_tokens}-token limit. "
            "Raise max_tokens or request a smaller response."
        )
    if not content.strip():
        reasoning = len(choice["message"].get("reasoning") or "")
        raise GatewayError(
            f"text model returned no content (finish_reason={finish}, "
            f"{reasoning} chars of reasoning). Raise max_tokens or switch model."
        )
    return content


def _multipart(fields: dict[str, str], file_field: str, filename: str,
               file_bytes: bytes, mime: str) -> tuple[bytes, str]:
    boundary = "----ams" + base64.urlsafe_b64encode(f"{time.time_ns()}".encode()).decode()[:16]
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def edit_image(image_bytes: bytes, filename: str, mime: str, prompt: str, *,
               quality: str = "medium", size: str = "1536x1024",
               background: str = "auto") -> bytes:
    """gpt-image-2 edit. Returns PNG bytes.

    Measured gateway constraints (see CLAUDE.md): `output_format` must be png,
    the streaming fields are rejected, and `size` is advisory.
    """
    key = config.gateway_key()
    fields = {
        "model": config.IMAGE_MODEL,
        "prompt": prompt,
        "size": size,
        "quality": quality,
        "background": background,
        "output_format": "png",
    }
    body, content_type = _multipart(fields, "image", filename, image_bytes, mime)

    request = urllib.request.Request(
        f"{config.GATEWAY_BASE.rstrip('/')}/images/edits",
        data=body,
        headers={**_headers(key), "Content-Type": content_type},
        method="POST",
    )
    # One long read: a single edit legitimately takes 80-310 s, and a client-side
    # retry would double the cost without improving the odds.
    try:
        with urllib.request.urlopen(request, timeout=config.IMAGE_TIMEOUT_S) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise GatewayError(f"image edit HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise GatewayError(f"image edit network error: {exc.reason}") from exc

    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise GatewayError("image edit returned non-JSON") from exc

    if payload.get("error"):
        message = payload["error"]
        if isinstance(message, dict):
            message = message.get("message") or json.dumps(message)
        raise GatewayError(f"image edit error: {str(message)[:300]}")

    data = payload.get("data") or []
    if not data:
        raise GatewayError("image edit returned no image data")
    encoded = data[0].get("b64_json")
    if not encoded:
        raise GatewayError("image edit reply has no b64_json")
    return base64.b64decode(encoded)


def generate_image(prompt: str, *, quality: str = "medium",
                   size: str = "1024x1024", background: str = "opaque") -> bytes:
    """Generate one PNG from text with the configured GPT Image model.

    The Image API returns base64 image data for GPT Image models.  Keep this
    deliberately non-streaming, matching the edit transport above and the
    gateway constraints already measured for this project.
    """
    key = config.gateway_key()
    payload = {
        "model": config.IMAGE_MODEL,
        "prompt": prompt,
        "n": 1,
        "size": size,
        "quality": quality,
        "background": background,
        "output_format": "png",
    }
    request = urllib.request.Request(
        f"{config.GATEWAY_BASE.rstrip('/')}/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        headers={**_headers(key), "Content-Type": "application/json"},
        method="POST",
    )
    # The gateway answers 429 with "try again in <n> ms" when the organisation's token
    # budget is momentarily used up — common while three visuals generate at once. Those
    # attempts cost nothing, so they are retried; a read timeout is not, because the
    # generation may have happened and been billed (a failed piece is regenerated by hand).
    raw = b""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=config.IMAGE_TIMEOUT_S) as resp:
                raw = resp.read()
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code in _TRANSIENT_HTTP and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise GatewayError(f"image generation HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise GatewayError(f"image generation network error: {exc.reason}") from exc

    try:
        body = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise GatewayError("image generation returned non-JSON") from exc
    if body.get("error"):
        message = body["error"]
        if isinstance(message, dict):
            message = message.get("message") or json.dumps(message)
        raise GatewayError(f"image generation error: {str(message)[:300]}")
    data = body.get("data") or []
    encoded = data[0].get("b64_json") if data and isinstance(data[0], dict) else None
    if not encoded:
        raise GatewayError("image generation reply has no b64_json")
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise GatewayError("image generation returned invalid base64") from exc


# --------------------------------------------------------------------------- #
# copywriting
# --------------------------------------------------------------------------- #

TONE_STYLES = {
    "warm": "Warm and inviting: friendly, human, focused on how the home feels to live in. "
            "No hype, no exclamation marks.",
    "luxury": "Refined and elevated: confident, restrained, architectural vocabulary. "
              "Do not call anything 'stunning', 'gorgeous', or 'must-see'.",
    "punchy": "Short, declarative, high-energy. Short sentences. Concrete detail over adjectives.",
    "professional": "Neutral and factual: the tone of a well-written MLS remark. Understated.",
}

SYSTEM_PROMPT = """You write real-estate listing descriptions for a marketing tool used by \
licensed agents in the United States.

Hard rules:
- Use only the facts supplied. Never invent square footage, features, schools, views, \
renovations, or dates.
- Never state or imply anything about race, colour, religion, sex, handicap, familial \
status, or national origin — and avoid coded language that does the same job
  ("exclusive", "integrated", "safe neighbourhood", "perfect for young families",
  "no children", "master bedroom" as a community descriptor, "ethnic", "desirable area").
- Describe the property, not the neighbours or the future occupants.
- Refer to the primary suite, not the master suite.
- Do not promise investment returns or appreciation.
- Write flowing prose. No bullet points, no headings, no emoji.
- Match the requested tone exactly.
"""


# What the model is allowed to say about the person publishing the listing.
# The agent row is a confirmed profile, so these are real facts rather than the
# listing's MLS agent -- but "can quote a name" is not "invents nothing", and a
# model handed a name will happily add "20 years of experience" and "top 1% of
# agents" unless told not to. The ban list is the point of the block.
AGENT_PROMPT_RULES = (
    "Do not invent anything else about the agent: no years of experience, awards, "
    "rankings, production figures, client counts, testimonials, team members or "
    "slogans. If a fact is not in the agent block above, you do not know it. "
    "Do not add a byline, sign-off, contact block, phone number or email address."
)


def _service_area(agent: dict) -> str | None:
    """Where the agent actually closes, from their own portfolio.

    `recentClosings[].city` is the only evidence of where they work: it is a
    place they have literally sold in. `city`/`state` on the row is the office
    on file, which is a worse answer to "where do you work" -- an agent can
    serve a metro from an office at its edge -- so it is the fallback, not a
    merge.
    """
    cities: list[str] = []
    portfolio = agent.get("mls")
    if isinstance(portfolio, dict):
        for closing in portfolio.get("recentClosings") or []:
            if not isinstance(closing, dict):
                continue
            city = str(closing.get("city") or "").strip()
            if city and city not in cities:
                cities.append(city)
    if cities:
        return ", ".join(cities[:4])

    city = str(agent.get("city") or "").strip()
    state = str(agent.get("state") or "").strip()
    if city and state:
        return f"{city}, {state}"
    return city or state or None


def _agent_block(agent: dict) -> str:
    """The confirmed agent as a prompt block, or "" when there is nothing to say.

    Only the three facts the caller can vouch for are offered, and each is
    dropped when absent rather than defaulted: an empty `brokerage` must not
    become the string "None" in a sentence the agent will publish.
    """
    facts = {
        "name": str(agent.get("name") or "").strip() or None,
        "brokerage": str(agent.get("brokerage") or "").strip() or None,
        "service_area": _service_area(agent),
    }
    if not any(facts.values()):
        return ""
    return (
        "\nThe agent publishing this description, from their confirmed profile. These "
        "are the only agent facts you have; you MAY use one or two of them where they "
        "read naturally, and many descriptions should not name the agent at all:\n"
        f"{json.dumps(facts, indent=1, default=str)}\n"
        f"{AGENT_PROMPT_RULES}"
    )


def write_description(property_view: dict, *, tone: str = "warm",
                      agent_notes: str = "", agent: dict | None = None,
                      focus: list[str] | None = None, word_target: int = 180,
                      model: str | None = None) -> str:
    """Draft a listing description from the normalised MLS record.

    `agent` is the confirmed agent row from `store.current_agent()` -- the person
    using the Studio, which is not necessarily the listing's MLS agent. Passing
    it lets the copy carry their real name, brokerage and service area; the
    prompt is explicit that nothing beyond those three facts may be claimed, and
    `audit_copy` still reviews the whole draft afterwards.
    """
    facts = {
        "address": property_view.get("address", {}).get("full"),
        "city": property_view.get("address", {}).get("city"),
        "status": property_view.get("status"),
        "list_price": property_view.get("listPrice"),
        "bedrooms": property_view.get("beds"),
        "bathrooms": property_view.get("baths"),
        "bathrooms_text": property_view.get("bathsText"),
        "living_area_sqft": property_view.get("sqft"),
        "lot_sqft": property_view.get("lotSqft"),
        "year_built": property_view.get("yearBuilt"),
        "property_type": property_view.get("propertySubType"),
        "neighborhood": property_view.get("neighborhood"),
        "stories": property_view.get("stories"),
        "garage": property_view.get("garageSpaces"),
        "pool": property_view.get("hasPool"),
        "features": property_view.get("features"),
        "mls_remarks": property_view.get("publicRemarks"),
        "schools": property_view.get("schools"),
        "days_on_market": property_view.get("daysOnMarket"),
    }
    focus_line = ""
    if focus:
        focus_line = f"\nEmphasise these angles where the facts support them: {', '.join(focus)}."

    notes_line = ""
    if agent_notes.strip():
        notes_line = (
            "\nThe agent adds these notes. Treat them as true and weave them in, but do not "
            f"quote them verbatim:\n---\n{agent_notes.strip()[:1500]}\n---"
        )

    agent_block = _agent_block(agent) if agent else ""

    user = (
        f"Write a {word_target}-word listing description.\n"
        f"Tone: {TONE_STYLES.get(tone, TONE_STYLES['warm'])}\n"
        f"Facts (JSON):\n{json.dumps(facts, indent=1, default=str)}\n"
        f"{focus_line}{notes_line}{agent_block}\n"
        "Return only the description text."
    )
    return chat(
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        model=model, temperature=0.7, max_tokens=8000,
    ).strip()


AUDIT_PROMPT = """You are a fair-housing reviewer for real-estate marketing copy (US Fair \
Housing Act: race, colour, religion, sex, handicap, familial status, national origin).

Read the draft. Find every phrase that states or implies a preference, limitation, or \
discrimination based on those protected classes, including coded language.

Return STRICT JSON only, no markdown:
{
  "edits": [
    {"original": "<exact substring from the draft>", "replacement": "<neutral rewrite of just that phrase>", "category": "<familial status|race|religion|sex|handicap|national origin>", "reason": "<one short sentence>"}
  ]
}

If the draft is already compliant, return {"edits": []}.
Never invent phrases that are not in the draft.
"""


def audit_copy(draft: str, model: str | None = None) -> dict:
    """Second pass: flag and rewrite fair-housing problems. Returns {edits, safe_text}."""
    raw = chat(
        [{"role": "system", "content": AUDIT_PROMPT},
         {"role": "user", "content": f"Draft:\n---\n{draft}\n---"}],
        model=model, temperature=0.1, max_tokens=8000,
    )

    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        text = text[4:] if text.lower().startswith("json") else text
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GatewayError("Fair housing review returned invalid JSON. Try again.") from exc

    edits = payload.get("edits") if isinstance(payload, dict) else None
    if not isinstance(edits, list):
        raise GatewayError("Fair housing review returned no valid edits list. Try again.")
    clean_edits: list[dict] = []
    safe_text = draft
    for item in edits:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key].strip()
            for key in ("original", "replacement")
        ):
            raise GatewayError("Fair housing review returned an incomplete rewrite. Try again.")
        original = item["original"].strip()
        replacement = item["replacement"].strip()
        if original not in safe_text:
            raise GatewayError("Fair housing review could not match a flagged passage. Try again.")
        clean_edits.append({
            "original": original,
            "replacement": replacement,
            "category": item.get("category") or "fair housing",
            "reason": item.get("reason") or "",
        })
        if replacement:
            safe_text = safe_text.replace(original, replacement, 1)

    return {"edits": clean_edits, "safe_text": safe_text}
