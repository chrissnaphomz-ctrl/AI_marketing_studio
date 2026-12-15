"""`/api/workspace/presentations`: the seller-facing "Win the Listing" deck.

The deck is a list of editable, deterministic slides. It is built from the
records already in the workspace — one property, the active brand kit and,
optionally, one campaign — and rendered twice from the same template:

* inside the app, as an iframe `srcdoc` preview / presentation surface;
* as a standalone printable HTML document (`?download=true`), with print CSS
  and no scripts, no webfonts and no remote stylesheet.

Grounding rules that the template enforces rather than trusting the author:

* every number on a `facts` slide (price, beds, baths, sq ft, status, open
  house) is read from the `WorkspaceProperty` at render time, never typed;
* a missing fact is omitted, never printed as a zero or a guess;
* the renderer never invents a school, view, renovation or date, and the
  `check` pass reports performance or fair-housing phrasing for the author to
  fix before the deck is shown;
* demo records carry a visible "illustrative" note so a locally drawn scene is
  never presented as a photograph.

Nothing here calls a model, a research service or the network. The only disk
reads are local `/media/...` files already stored under `config.DATA_DIR`,
embedded as data URIs for the downloadable copy.
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import mimetypes
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import config
from . import workspace_store as ws

__all__ = ["router", "normalize_deck", "render_deck", "scan_deck", "default_deck"]

router = APIRouter(prefix="/api/workspace/presentations", tags=["workspace-presentations"])

MODES = ("live", "demo")
SLIDE_KINDS = ("cover", "facts", "features", "photo", "campaign", "steps", "contact", "text")
MAX_SLIDES = 20
MAX_BULLETS = 8
EMBED_MAX_BYTES = 3 * 1024 * 1024
EMBED_TOTAL_BYTES = 12 * 1024 * 1024

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
COLOR_RE = re.compile(
    r"^(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|[a-zA-Z][a-zA-Z -]{0,31})$"
)
FONT_BAD = ("http", "url(", "@import", "<", ">", "{", "}", ";")

# Phrases this template may not present as fact. Two families: outcomes the
# workspace cannot evidence, and fair-housing language that describes people
# rather than the property (the same list `api/video.py` gives its planner).
CLAIM_TERMS = (
    (r"\bguarantee(d|s|ing)?\b", "A result cannot be guaranteed."),
    (r"\brisk[- ]free\b", "A result cannot be guaranteed."),
    (r"\b100% (sold|success)\b", "A result cannot be guaranteed."),
    (r"\b(top|best|#1|number one|leading|premier)\b", "Superlatives need proof; describe the home instead."),
    (r"\baward[- ]winning\b", "Credentials must be verified before they are claimed."),
    (r"\b(proven|track record)\b", "Describe services, not unverified results."),
    (r"\bsold (fast|faster|fastest)\b", "Sales speed is not in the workspace data."),
    (r"\b(highest|top) price\b", "Price outcomes are not in the workspace data."),
    (r"\b\d+(\.\d+)?\s?%", "Percentages need a stated, sourced measure."),
    (r"\b(safe|famil(y|ies)|desirable|exclusive|integrated|christian|adult|senior)\b",
     "Describe the property, never its occupants: this wording raises fair-housing risk."),
)
_CLAIM_RES = tuple((re.compile(pattern, re.IGNORECASE), message) for pattern, message in CLAIM_TERMS)

DEMO_DISCLOSURE = (
    "Illustrative demo content: fictional property, fictional agent and locally "
    "generated artwork — not a photograph of a real home."
)


class DeckError(ValueError):
    """The deck payload does not fit the shared slide shape."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

def _mode(value: str | None) -> str:
    if value is None:
        return "live"
    if value not in MODES:
        raise HTTPException(status_code=422, detail="mode must be 'live' or 'demo'")
    return value


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:limit]


def _multiline(value: Any, limit: int) -> str:
    """Paragraph text keeps its line breaks; the renderer escapes it either way."""
    if not isinstance(value, str):
        return ""
    cleaned = "\n".join(line.strip() for line in value.replace("\r\n", "\n").split("\n"))
    return cleaned.strip()[:limit]


def _bullets(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split("\n")
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = _text(item, 200)
        if text:
            out.append(text)
        if len(out) >= MAX_BULLETS:
            break
    return out


def _identifier(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if ID_RE.match(text) else None


def _image_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 1000 or text.startswith("//"):
        return None
    if text.startswith("/") or text.startswith("https://") or text.startswith("http://"):
        return text
    return None


def _color(value: Any, default: str) -> str:
    if isinstance(value, str) and COLOR_RE.match(value.strip()):
        return value.strip()
    return default


def _font(value: Any, default: str) -> str:
    if not isinstance(value, str):
        return default
    text = re.sub(r"\s+", " ", value).strip()[:120]
    if not text or any(bad in text.lower() for bad in FONT_BAD):
        return default
    return text


def _num(value: Any) -> str | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        return f"{value:,}"
    return f"{value:g}"


def _money(value: Any) -> str | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return f"${value:,.0f}"


def _open_house(value: str | None) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        at = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:60]
    # Locale-independent, portable: "Dec 20, 2026, 2:00 PM (as listed)".
    hour = at.hour % 12 or 12
    today = "AM" if at.hour < 12 else "PM"
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[at.month - 1]
    return f"{month} {at.day}, {at.year}, {hour}:{at.minute:02d} {today} (as listed)"


# --------------------------------------------------------------------------- #
# deck shape
# --------------------------------------------------------------------------- #

def normalize_deck(raw: Any) -> dict:
    """Validate and trim a deck payload. Raises `DeckError` with a readable reason."""
    if not isinstance(raw, dict):
        raise DeckError("the deck must be a JSON object")
    slides_raw = raw.get("slides")
    if not isinstance(slides_raw, list) or not slides_raw:
        raise DeckError("the deck needs at least one slide")
    if len(slides_raw) > MAX_SLIDES:
        raise DeckError(f"a deck holds at most {MAX_SLIDES} slides")

    slides: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(slides_raw):
        if not isinstance(item, dict):
            raise DeckError(f"slide {index + 1} must be an object")
        kind = item.get("kind")
        if kind not in SLIDE_KINDS:
            raise DeckError(f"slide {index + 1} has an unknown kind")
        slide_id = _identifier(item.get("id")) or f"slide-{index + 1}"
        while slide_id in seen:
            slide_id = f"{slide_id}-{index + 1}"
        seen.add(slide_id)
        slides.append({
            "id": slide_id,
            "kind": kind,
            "include": item.get("include", True) is not False,
            "eyebrow": _text(item.get("eyebrow"), 90),
            "headline": _text(item.get("headline"), 160),
            "body": _multiline(item.get("body"), 900),
            "bullets": _bullets(item.get("bullets")),
            "imageUrl": _image_url(item.get("imageUrl")),
            "imageCaption": _text(item.get("imageCaption"), 240),
            "notes": _multiline(item.get("notes"), 2000),
        })

    return {
        "version": 1,
        "title": _text(raw.get("title"), 160),
        "subtitle": _text(raw.get("subtitle"), 200),
        "propertyId": _identifier(raw.get("propertyId")),
        "brandKitId": _identifier(raw.get("brandKitId")),
        "campaignId": _identifier(raw.get("campaignId")),
        "slides": slides,
    }


def _visible(deck: dict) -> list[dict]:
    return [slide for slide in deck["slides"] if slide["include"]]


# --------------------------------------------------------------------------- #
# workspace resolution
# --------------------------------------------------------------------------- #

def _state(mode: str) -> dict:
    try:
        return ws.get_state(mode)
    except ws.WorkspaceError as exc:  # pragma: no cover - storage failure
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _property(state: dict, property_id: str | None) -> dict | None:
    if property_id:
        for prop in state.get("properties") or []:
            if prop.get("id") == property_id:
                return prop
    return None


def _brand(state: dict, brand_id: str | None) -> dict | None:
    kits = state.get("brandKits") or []
    if brand_id:
        for kit in kits:
            if kit.get("id") == brand_id:
                return kit
    active = state.get("activeBrandKitId")
    for kit in kits:
        if kit.get("id") == active:
            return kit
    return kits[0] if kits else None


def _campaign(state: dict, campaign_id: str | None) -> dict | None:
    campaigns = state.get("campaigns") or []
    if campaign_id:
        for item in campaigns:
            if item.get("id") == campaign_id:
                return item
    return None


def _facts(prop: dict | None) -> list[tuple[str, str]]:
    """The fact strip, read from the record. Absent facts are absent, never zero."""
    out: list[tuple[str, str]] = []
    if not prop:
        return out
    price = _money(prop.get("price"))
    if price:
        out.append(("Price", price))
    beds = _num(prop.get("beds"))
    if beds:
        out.append(("Bedrooms", beds))
    baths = _num(prop.get("baths"))
    if baths:
        out.append(("Bathrooms", baths))
    sqft = _num(prop.get("sqft"))
    if sqft:
        out.append(("Interior", f"{sqft} sq ft"))
    status = _text(prop.get("status"), 40)
    if status:
        out.append(("Status", status))
    when = _open_house(prop.get("openHouse"))
    if when:
        out.append(("Open house", when))
    return out


def _place(prop: dict | None) -> str:
    if not prop:
        return ""
    return ", ".join(part for part in (_text(prop.get("city"), 80), _text(prop.get("state"), 60)) if part)


def _summary_line(prop: dict | None) -> str:
    if not prop:
        return ""
    bits = []
    beds = _num(prop.get("beds"))
    baths = _num(prop.get("baths"))
    sqft = _num(prop.get("sqft"))
    if beds:
        bits.append(f"{beds}-bedroom")
    if baths:
        bits.append(f"{baths}-bath")
    if sqft:
        bits.append(f"{sqft} sq ft")
    if not bits:
        return ""
    place = _place(prop)
    return ", ".join(bits) + (f" home in {place}" if place else " home")


def _contact(brand: dict | None, agent: dict | None) -> dict:
    brand = brand or {}
    agent = agent or {}
    return {
        "name": _text(brand.get("agentName"), 120) or _text(agent.get("name"), 120),
        "brokerage": _text(brand.get("brokerage"), 160) or _text(agent.get("brokerage"), 160),
        "email": _text(brand.get("email"), 160) or _text(agent.get("email"), 160),
        "phone": _text(brand.get("phone"), 60) or _text(agent.get("phone"), 60),
    }


# --------------------------------------------------------------------------- #
# starter deck (deterministic template, no model)
# --------------------------------------------------------------------------- #

def default_deck(state: dict, property_id: str | None, campaign_id: str | None) -> dict:
    prop = _property(state, property_id)
    if prop is None:
        raise DeckError("choose a property in the workspace before building a deck")
    brand = _brand(state, None)
    campaign = _campaign(state, campaign_id)
    if campaign is None and prop:
        for item in state.get("campaigns") or []:
            if item.get("propertyId") == prop.get("id"):
                campaign = item
                break

    address = _text(prop.get("address"), 160) or "Your listing"
    place = _place(prop)
    slides: list[dict] = [{
        "id": "cover",
        "kind": "cover",
        "include": True,
        "eyebrow": "A private preview",
        "headline": address,
        "body": (_summary_line(prop) + ".") if _summary_line(prop) else
                "A first look at how this home will be presented.",
        "bullets": [],
        "imageUrl": None,
        "imageCaption": "",
        "notes": "Open by naming what the seller already knows about the home, then walk the deck.",
    }, {
        "id": "facts",
        "kind": "facts",
        "include": True,
        "eyebrow": "At a glance",
        "headline": "The home in numbers",
        "body": "Figures below are read from the saved listing record. Anything not on the record is left out on purpose.",
        "bullets": [],
        "imageUrl": None,
        "imageCaption": "",
        "notes": "Every number on this slide comes from the property record; edit the record, not the slide.",
    }]

    features = [f for f in (prop.get("features") or []) if isinstance(f, str)][:MAX_BULLETS]
    if features:
        slides.append({
            "id": "features",
            "kind": "features",
            "include": True,
            "eyebrow": "What stands out",
            "headline": "Details worth a closer look",
            "body": "",
            "bullets": features,
            "imageUrl": None,
            "imageCaption": "",
            "notes": "Keep only the features the seller can stand behind.",
        })

    photos = prop.get("photos") or []
    first = next((p for p in photos if isinstance(p, dict) and p.get("url")), None)
    if first:
        slides.append({
            "id": "photo",
            "kind": "photo",
            "include": True,
            "eyebrow": "The first impression",
            "headline": "How buyers meet the home",
            "body": "",
            "bullets": [],
            "imageUrl": first.get("editedUrl") or first.get("url"),
            "imageCaption": _text(first.get("disclosure"), 240) if prop.get("isDemo") else "",
            "notes": "Swap in a final edit before any public use; confirm photo rights.",
        })

    if campaign:
        brief = campaign.get("brief") or {}
        slides.append({
            "id": "campaign",
            "kind": "campaign",
            "include": True,
            "eyebrow": "Launch plan",
            "headline": _text(brief.get("headline"), 160) or _text(campaign.get("name"), 160),
            "body": _multiline(brief.get("message"), 900),
            "bullets": _bullets(brief.get("sellingPoints")),
            "imageUrl": None,
            "imageCaption": "",
            "notes": "Schedule for reference only — this app does not publish anywhere.\n" +
                     "\n".join(str(item) for item in (brief.get("schedule") or [])[:6]),
        })

    slides.extend([{
        "id": "steps",
        "kind": "steps",
        "include": True,
        "eyebrow": "Working together",
        "headline": "What happens next",
        "body": "A proposed sequence — edit it to match how you actually work.",
        "bullets": [
            "Agree the pricing and presentation plan",
            "Confirm photography, copy and required disclosures",
            "Choose launch dates and showing availability",
            "Review the first weeks together and adjust",
        ],
        "imageUrl": None,
        "imageCaption": "",
        "notes": "These are steps, not outcomes. Do not promise results or timing.",
    }, {
        "id": "contact",
        "kind": "contact",
        "include": True,
        "eyebrow": "Stay in touch",
        "headline": "Questions before we start?",
        "body": "Happy to talk through any part of this plan.",
        "bullets": [],
        "imageUrl": None,
        "imageCaption": "",
        "notes": "Close by agreeing the one next action.",
    }])

    return {
        "version": 1,
        "title": address,
        "subtitle": place or "",
        "propertyId": prop.get("id"),
        "brandKitId": (brand or {}).get("id"),
        "campaignId": (campaign or {}).get("id"),
        "slides": slides,
    }


# --------------------------------------------------------------------------- #
# claim scan
# --------------------------------------------------------------------------- #

def scan_deck(deck: dict) -> list[dict]:
    """Flag phrasing the template must not assert. Advisory, never blocking."""
    issues: list[dict] = []
    for index, slide in enumerate(_visible(deck), 1):
        pieces = [slide["eyebrow"], slide["headline"], slide["body"], slide["imageCaption"], *slide["bullets"]]
        for pattern, message in _CLAIM_RES:
            for piece in pieces:
                match = pattern.search(piece)
                if match:
                    issues.append({
                        "slideId": slide["id"],
                        "slideIndex": index,
                        "term": match.group(0),
                        "text": piece[:160],
                        "message": message,
                    })
                    break
    return issues


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #

def _media_embed(url: str | None, budget: list[int]) -> str | None:
    """Embed a local `/media/...` file so a downloaded deck still shows it.

    Only files already stored under the data directory are read; a remote CDN
    URL is left as a URL (the printed copy then needs a connection for that
    picture). Nothing is fetched.
    """
    if not url or not url.startswith("/media/"):
        return None
    root = config.DATA_DIR.resolve()
    try:
        path = (root / url[len("/media/"):]).resolve()
    except (OSError, ValueError):
        return None
    if not path.is_relative_to(root) or not path.is_file():
        return None
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > EMBED_MAX_BYTES or budget[0] + size > EMBED_TOTAL_BYTES:
        return None
    try:
        blob = path.read_bytes()
    except OSError:
        return None
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    if not mime.startswith("image/"):
        return None
    budget[0] += size
    return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"


def _paragraphs(text: str) -> str:
    return "".join(f"<p>{_esc(line)}</p>" for line in text.split("\n") if line.strip())


def _slide_inner(slide: dict, prop: dict | None, brand: dict | None,
                 agent: dict | None, *, embed: bool, budget: list[int]) -> str:
    kind = slide["kind"]
    eyebrow = f'<p class="eyebrow">{_esc(slide["eyebrow"])}</p>' if slide["eyebrow"] else ""
    headline = f"<h2>{_esc(slide['headline'])}</h2>" if slide["headline"] else ""
    body = f'<div class="body">{_paragraphs(slide["body"])}</div>' if slide["body"].strip() else ""
    bullets = ""
    if slide["bullets"]:
        tag = "ol" if kind == "steps" else "ul"
        bullets = f'<{tag} class="bullets">' + "".join(
            f"<li>{_esc(item)}</li>" for item in slide["bullets"]) + f"</{tag}>"

    if kind in ("cover", "facts"):
        headline = f"<h1>{_esc(slide['headline'])}</h1>" if slide["headline"] else ""
    if kind == "cover":
        facts = _facts(prop)
        chips = "".join(f'<li><span>{_esc(label)}</span><b>{_esc(value)}</b></li>'
                        for label, value in facts[:4])
        chips_html = f'<ul class="chips">{chips}</ul>' if chips else ""
        meta = ""
        if brand:
            meta = (f'<p class="brandline">{_esc(brand.get("name"))}'
                    f'{(" · " + _esc(brand.get("tagline"))) if brand.get("tagline") else ""}</p>')
        mark = ""
        logo = _media_embed((brand or {}).get("logoUrl"), budget) if embed else (brand or {}).get("logoUrl")
        if logo:
            mark = f'<img class="logo" src="{_esc(logo)}" alt="{_esc((brand or {}).get("name"))} logo">'
        return f'<div class="cover-mark">{mark}</div>{eyebrow}{headline}{body}{chips_html}{meta}'
    if kind == "facts":
        facts = _facts(prop)
        grid = "".join(
            f'<div class="fact"><dt>{_esc(label)}</dt><dd>{_esc(value)}</dd></div>'
            for label, value in facts)
        grid_html = f'<dl class="facts">{grid}</dl>' if grid else '<p class="empty">No figures are saved for this listing yet.</p>'
        return f"{eyebrow}{headline}{grid_html}{body}"
    if kind == "photo":
        url = _image_url(slide["imageUrl"])
        image = _media_embed(url, budget) if embed else url
        caption = _text(slide["imageCaption"], 240)
        # Never substitute or draw a picture: a slide with no photo says so.
        if not image:
            return f"{eyebrow}{headline}{body}<p class=\"empty\">Choose a photo from the property record to show here.</p>"
        fig_caption = f"<figcaption>{_esc(caption)}</figcaption>" if caption else ""
        return (f'<figure class="shot"><img src="{_esc(image)}" alt="{_esc(slide["headline"] or "Property photo")}">'
                f"{fig_caption}</figure>{eyebrow}{headline}{body}")
    if kind == "contact":
        who = _contact(brand, agent)
        rows = []
        if who["name"]:
            rows.append(f'<p class="contact-name">{_esc(who["name"])}</p>')
        if who["brokerage"]:
            rows.append(f'<p class="contact-line">{_esc(who["brokerage"])}</p>')
        if who["email"]:
            rows.append(f'<p class="contact-line"><a href="mailto:{_esc(who["email"])}">{_esc(who["email"])}</a></p>')
        if who["phone"]:
            digits = re.sub(r"[^+\d]", "", who["phone"])
            if re.fullmatch(r"\+?\d{7,15}", digits):
                rows.append(f'<p class="contact-line"><a href="tel:{_esc(digits)}">{_esc(who["phone"])}</a></p>')
            else:
                rows.append(f'<p class="contact-line">{_esc(who["phone"])}</p>')
        contact = f'<div class="contact">{"".join(rows)}</div>' if rows else ""
        return f"{eyebrow}{headline}{body}{contact}{bullets}"
    return f"{eyebrow}{headline}{body}{bullets}"


def _style(brand: dict | None) -> str:
    primary = _color((brand or {}).get("primary"), "#316650")
    secondary = _color((brand or {}).get("secondary"), "#f5f4f0")
    accent = _color((brand or {}).get("accent"), "#b9902f")
    heading = _font((brand or {}).get("headingFont"), "Georgia, 'Times New Roman', serif")
    body = _font((brand or {}).get("bodyFont"), "system-ui, -apple-system, 'Segoe UI', sans-serif")
    return (
        ":root{--ink:#222521;--muted:#6c726b;--line:#e2e3dc;--paper:#fff;--soft:" + secondary +
        ";--brand:" + primary + ";--accent:" + accent + ";--display:" + heading + ";--body:" + body +
        ";color-scheme:light}"
        "*{box-sizing:border-box}html,body{margin:0;background:#d9d8d2}"
        "body{color:var(--ink);font:16px/1.6 var(--body);-webkit-font-smoothing:antialiased}"
        ".deck{counter-reset:slide;margin:0 auto;max-width:1240px}"
        ".slide{counter-increment:slide;position:relative;display:flex;flex-direction:column;"
        "justify-content:center;gap:20px;min-height:100vh;padding:64px clamp(28px,7vw,104px) 78px;"
        "background:var(--paper);border-bottom:1px solid var(--line);scroll-snap-align:start;"
        "scroll-snap-stop:always;overflow:hidden}"
        ".deck{height:100vh;overflow-y:auto;scroll-snap-type:y mandatory}"
        ".slide::after{content:counter(slide);position:absolute;right:clamp(20px,4vw,44px);"
        "bottom:24px;font:12px/1 var(--body);color:var(--muted);letter-spacing:.12em}"
        ".slide[data-kind=cover]{background:linear-gradient(160deg,var(--soft) 0%,var(--paper) 62%)}"
        ".slide[data-kind=cover]::before{content:\"\";position:absolute;left:0;top:0;bottom:0;width:6px;"
        "background:var(--brand)}"
        ".slide[data-kind=facts]{background:var(--soft)}"
        ".slide[data-kind=contact]{background:var(--brand);color:#fff}"
        ".slide[data-kind=contact] a{color:#fff}"
        ".slide[data-kind=contact]::after{color:rgba(255,255,255,.7)}"
        ".eyebrow{margin:0;font:700 11px/1.4 var(--body);letter-spacing:.17em;text-transform:uppercase;"
        "color:var(--accent)}"
        ".slide[data-kind=contact] .eyebrow{color:rgba(255,255,255,.72)}"
        "h1{margin:0;font:400 clamp(34px,5.4vw,62px)/1.08 var(--display);letter-spacing:-.025em;"
        "max-width:20ch;text-wrap:balance}"
        "h2{margin:0;font:400 clamp(26px,3.4vw,42px)/1.14 var(--display);letter-spacing:-.02em;"
        "max-width:26ch;text-wrap:balance}"
        ".body{max-width:62ch;color:var(--muted);font-size:clamp(15px,1.5vw,18px)}"
        ".body p{margin:0 0 10px}"
        ".slide[data-kind=contact] .body{color:rgba(255,255,255,.85)}"
        ".bullets{margin:0;padding:0;list-style:none;display:grid;gap:12px;max-width:62ch}"
        ".bullets li{position:relative;padding-left:30px;font-size:clamp(15px,1.6vw,19px);"
        "color:var(--ink)}"
        ".bullets li::before{content:\"\";position:absolute;left:0;top:.55em;width:14px;height:2px;"
        "background:var(--accent)}"
        "ol.bullets{counter-reset:item}ol.bullets li{counter-increment:item}"
        "ol.bullets li::before{content:counter(item);top:0;width:auto;height:auto;background:none;"
        "font:700 12px/1.7 var(--body);color:var(--accent)}"
        ".chips{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 0;padding:0;list-style:none}"
        ".chips li{display:flex;flex-direction:column;gap:2px;border:1px solid var(--line);"
        "background:var(--paper);padding:10px 16px;min-width:112px}"
        ".chips span{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}"
        ".chips b{font-weight:600;font-size:17px;font-variant-numeric:tabular-nums}"
        ".facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;"
        "margin:0;background:var(--line);border:1px solid var(--line)}"
        ".fact{background:var(--paper);padding:18px 20px;display:grid;gap:4px}"
        ".fact dt{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}"
        ".fact dd{margin:0;font:400 clamp(20px,2.4vw,28px)/1.2 var(--display);"
        "font-variant-numeric:tabular-nums}"
        ".shot{margin:0;display:grid;gap:10px;max-width:840px}"
        ".shot img{width:100%;max-height:52vh;object-fit:cover;display:block;border:1px solid var(--line)}"
        ".shot figcaption{font-size:12.5px;color:var(--muted)}"
        ".contact{display:grid;gap:4px;margin-top:8px;font-size:17px}"
        ".contact-name{font:400 24px/1.3 var(--display)}"
        ".contact p{margin:0}"
        ".brandline{margin:10px 0 0;font-size:13px;letter-spacing:.06em;text-transform:uppercase;"
        "color:var(--muted)}"
        ".cover-mark{min-height:0}.logo{max-height:56px;max-width:240px;display:block;margin-bottom:8px}"
        ".empty{color:var(--muted);font-size:14px;border-left:2px solid var(--line);padding-left:14px}"
        ".foot{margin-top:auto;font-size:11.5px;color:var(--muted);letter-spacing:.02em;max-width:80ch}"
        ".slide[data-kind=contact] .foot{color:rgba(255,255,255,.7)}"
        "@media (max-width:640px){.slide{padding:40px 22px 64px;min-height:100svh}"
        ".chips li{min-width:96px}}"
        "@media print{@page{size:11in 8.5in;margin:0}"
        "html,body{background:#fff}.deck{height:auto;max-width:none;overflow:visible}"
        ".slide{width:11in;height:8.5in;min-height:0;padding:.62in .72in .8in;"
        "border:0;break-after:page;page-break-after:always;break-inside:avoid}"
        ".slide:last-child{break-after:auto;page-break-after:auto}"
        "h1{font-size:36pt}h2{font-size:25pt}.body,.bullets li{font-size:13pt}"
        ".chips b{font-size:13pt}.fact dd{font-size:17pt}.shot img{max-height:4.6in}"
        ".deck{scroll-snap-type:none}.slide::after{color:#6c726b}"
        ".slide[data-kind=contact]{-webkit-print-color-adjust:exact;print-color-adjust:exact}"
        ".slide[data-kind=facts]{-webkit-print-color-adjust:exact;print-color-adjust:exact}}"
    )


def render_deck(deck: dict, state: dict, *, embed_images: bool = False) -> str:
    prop = _property(state, deck.get("propertyId"))
    brand = _brand(state, deck.get("brandKitId"))
    agent = state.get("agent")
    slides = _visible(deck)
    if not slides:
        raise DeckError("every slide is hidden; show at least one to present")

    budget = [0]
    parts: list[str] = []
    demo = bool(prop and prop.get("isDemo")) or state.get("mode") == "demo"
    total = len(slides)
    for index, slide in enumerate(slides, 1):
        inner = _slide_inner(slide, prop, brand, agent, embed=embed_images, budget=budget)
        note = ""
        if demo and slide["kind"] in ("cover", "photo", "contact"):
            note = f'<p class="foot">{_esc(DEMO_DISCLOSURE)}</p>'
        parts.append(
            f'<section class="slide" data-slide="{index - 1}" data-kind="{_esc(slide["kind"])}" '
            f'aria-label="Slide {index} of {total}">{inner}{note}</section>'
        )

    title = deck.get("title") or (prop or {}).get("address") or "Seller presentation"
    subtitle = deck.get("subtitle") or _place(prop)
    body = "".join(parts)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data: https:; base-uri 'none'; form-action 'none'">
<title>{_esc(title)}{(" · " + _esc(subtitle)) if subtitle else ""}</title>
<meta name="description" content="Seller presentation for {_esc(title)}.">
<style>{_style(brand)}</style></head><body><main class="deck" data-slides="{total}" data-mode="{_esc(state.get("mode"))}">{body}</main></body></html>'''


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #

class DraftRequest(BaseModel):
    propertyId: str | None = None
    campaignId: str | None = None


def _deck_or_400(raw: Any) -> dict:
    try:
        return normalize_deck(raw)
    except DeckError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/draft")
def draft(body: DraftRequest = Body(default=DraftRequest()), mode: str = Query("live")) -> dict:
    """Starter deck for one property, built from workspace facts only."""
    mode = _mode(mode)
    state = _state(mode)
    try:
        deck = default_deck(state, body.propertyId, body.campaignId)
    except DeckError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    prop = _property(state, deck.get("propertyId"))
    return {"deck": deck, "facts": _facts(prop), "issues": scan_deck(deck)}


@router.post("/preview")
def preview(body: Any = Body(default=None), mode: str = Query("live")) -> dict:
    """Render an unsaved deck for the in-app preview / presentation surface."""
    mode = _mode(mode)
    raw = body.get("deck") if isinstance(body, dict) else body
    deck = _deck_or_400(raw)
    state = _state(mode)
    try:
        html_text = render_deck(deck, state)
    except DeckError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"html": html_text, "slides": len(_visible(deck)), "issues": scan_deck(deck)}


@router.get("/{asset_id}", response_class=HTMLResponse)
def deck_document(asset_id: str, mode: str = Query("live"), download: bool = False) -> HTMLResponse:
    """Printable HTML for a deck saved as a `presentation` asset.

    The asset row is the source of truth — the client saves the deck with
    `/api/workspace/records/assets/...` first, so what is downloaded is exactly
    what the workspace holds.
    """
    mode = _mode(mode)
    try:
        asset = ws.get_record(mode, "assets", asset_id)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ws.WorkspaceError as exc:  # pragma: no cover - storage failure
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if asset is None:
        raise HTTPException(status_code=404,
                            detail="save the deck before downloading it (asset not found)")
    if asset.get("kind") != "presentation":
        raise HTTPException(status_code=404, detail="that asset is not a presentation")
    metadata = asset.get("metadata") or {}
    raw = metadata.get("deck") if isinstance(metadata, dict) else None
    if not isinstance(raw, dict):
        raise HTTPException(status_code=404, detail="this presentation holds no deck yet")
    deck = _deck_or_400(raw)
    state = _state(mode)
    try:
        html_text = render_deck(deck, state, embed_images=download)
    except DeckError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    slug = re.sub(r"[^a-z0-9]+", "-", (deck.get("title") or "seller-presentation").lower()).strip("-")
    slug = (slug or "seller-presentation")[:60]
    headers = {
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data: https:; "
            "base-uri 'none'; form-action 'none'"
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{slug}.html"'
    return HTMLResponse(html_text, headers=headers)
