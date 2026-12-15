"""Deterministic campaign engine: briefs, copy plans, assets and exports.

The engine is pure Python over records the caller already has. It renders:

* per-channel copy (caption, story line, carousel slides, email, print, website
  section, presentation, video scene list) from the campaign brief and the saved
  property facts;
* real, self-contained HTML preview documents and SVG artwork for every visual
  channel, written under `data/workspace/campaigns/<mode>/<campaignId>/`;
* a ZIP built with `zipfile` from those local files only.

Rules that the code enforces rather than documents:

* a fact the property does not record is omitted; it never becomes "0" or a
  placeholder ("Call for price" would be an invented claim);
* nothing is fetched: no remote image, font or stylesheet is referenced, and
  every document carries a `default-src 'none'` CSP;
* every string that reaches HTML or SVG is escaped; brand colours and font
  stacks are checked against closed sets before they are interpolated into CSS.

The optional AI path (`ai.py` in this package, used by the router) replaces the
deterministic copy with a model draft that then goes through the existing
fair-housing audit. A demo campaign never calls it.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import config
from .workspace_content_copy import screen_text

# ---------------------------------------------------------------------------
# channels
# ---------------------------------------------------------------------------

# Canonical channel ids, their asset kind and the template that renders them.
# `video` is delegated: this module never renders an MP4 itself.
CHANNELS: dict[str, dict[str, Any]] = {
    "instagram": {"label": "Instagram", "kind": "design", "template": "social-square",
                  "ratio": "1:1", "size": (1080, 1080), "limit": 2200},
    "facebook": {"label": "Facebook", "kind": "design", "template": "feed-landscape",
                 "ratio": "191:100", "size": (1200, 628), "limit": 1000},
    "linkedin": {"label": "LinkedIn", "kind": "design", "template": "feed-landscape",
                 "ratio": "191:100", "size": (1200, 628), "limit": 1300},
    "story": {"label": "Story", "kind": "design", "template": "story-vertical",
              "ratio": "9:16", "size": (1080, 1920), "limit": 220},
    "carousel": {"label": "Carousel", "kind": "design", "template": "carousel",
                 "ratio": "1:1", "size": (1080, 1080), "limit": 2200},
    "email": {"label": "Email", "kind": "copy", "template": "email",
              "ratio": None, "size": None, "limit": 4000},
    "print": {"label": "Print", "kind": "print", "template": "print-a4",
              "ratio": "210:297", "size": (1240, 1754), "limit": 1200},
    "website": {"label": "Website", "kind": "website", "template": "website-section",
                "ratio": None, "size": None, "limit": 1200},
    "presentation": {"label": "Presentation", "kind": "presentation", "template": "deck",
                     "ratio": "16:9", "size": (1280, 720), "limit": 2400},
    "video": {"label": "Video", "kind": "video", "template": "video",
              "ratio": None, "size": None, "limit": 0},
}

ALIASES = {
    "ig": "instagram", "insta": "instagram", "reels": "instagram", "reel": "story",
    "stories": "story", "tiktok": "video", "shorts": "video", "youtube": "video",
    "fb": "facebook", "meta": "facebook", "li": "linkedin", "mail": "email",
    "newsletter": "email", "flyer": "print", "postcard": "print", "mailer": "print",
    "web": "website", "site": "website", "slides": "presentation", "deck": "presentation",
}

DEFAULT_CHANNELS = ("instagram", "facebook", "email")

LANGUAGES = ("en", "es")
OBJECTIVE_MIN = 12


def canonical_channel(value: str) -> str | None:
    """Normalise a channel name; None means "this campaign cannot make that"."""
    key = str(value or "").strip().lower()
    if key in CHANNELS:
        return key
    return ALIASES.get(key)


# ---------------------------------------------------------------------------
# small validated helpers
# ---------------------------------------------------------------------------

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def colour(value: Any, fallback: str) -> str:
    return value if isinstance(value, str) and _HEX.match(value.strip()) else fallback


def font_stack(value: Any, fallback: str) -> str:
    """Only the brand kit's local stacks; a raw CSS string is never interpolated."""
    text = str(value or "").lower()
    if "serif" in text and "sans-serif" not in text.split(",")[0]:
        return "Georgia,'Times New Roman',serif"
    if "mono" in text:
        return "ui-monospace,SFMono-Regular,Menlo,monospace"
    if text:
        return "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    return fallback


def money(value: Any) -> str:
    return f"${value:,.0f}" if isinstance(value, (int, float)) and not isinstance(value, bool) else ""


def number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return f"{value:,.1f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def short_hash(*parts: Any) -> str:
    return hashlib.sha1("\x1f".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------------------
# facts
# ---------------------------------------------------------------------------

@dataclass
class Facts:
    address: str = ""
    city: str = ""
    state: str = ""
    status: str = ""
    price: float | None = None
    beds: float | None = None
    baths: float | None = None
    sqft: float | None = None
    description: str = ""
    features: list[str] = field(default_factory=list)
    open_house: str = ""
    photo_urls: list[str] = field(default_factory=list)
    photo_count: int = 0
    is_demo: bool = False

    @property
    def where(self) -> str:
        return ", ".join(part for part in (self.city, self.state) if part)

    @property
    def location(self) -> str:
        return ", ".join(part for part in (self.address, self.city, self.state) if part)

    @property
    def suitable(self) -> bool:
        """Whether there is enough to write a truthful caption at all."""
        return bool(self.address or self.city or self.price is not None
                    or self.beds is not None or self.sqft is not None)


def facts_from(prop: dict | None) -> Facts:
    if not isinstance(prop, dict):
        return Facts()

    def text(key: str) -> str:
        value = prop.get(key)
        return value.strip() if isinstance(value, str) else ""

    def num(key: str) -> float | None:
        value = prop.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    features = [f.strip() for f in (prop.get("features") or [])
                if isinstance(f, str) and f.strip()][:10]
    photos = [p for p in (prop.get("photos") or []) if isinstance(p, dict)]
    urls = [str(p.get("editedUrl") or p.get("url") or "") for p in photos]
    urls = [u for u in urls if u.startswith("/media/")]
    return Facts(
        address=text("address"), city=text("city"), state=text("state"),
        status=text("status"), price=num("price"), beds=num("beds"),
        baths=num("baths"), sqft=num("sqft"),
        description=text("description")[:1200], features=features,
        open_house=text("openHouse"), photo_urls=urls, photo_count=len(photos),
        is_demo=bool(prop.get("isDemo")),
    )


@dataclass
class Brand:
    name: str = ""
    direction: str = ""
    primary: str = "#316650"
    secondary: str = "#e9efe9"
    accent: str = "#c9a227"
    heading: str = "Georgia,'Times New Roman',serif"
    body: str = "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    tagline: str = ""
    tone: str = ""
    agent_name: str = ""
    brokerage: str = ""
    email: str = ""
    phone: str = ""
    logo_url: str | None = None
    headshot_url: str | None = None

    @property
    def contact_line(self) -> str:
        return " · ".join(part for part in (
            self.agent_name, self.brokerage,
            self.email if self.email else "", self.phone if self.phone else "",
        ) if part)


def brand_from(kit: dict | None) -> Brand:
    if not isinstance(kit, dict):
        return Brand()
    logo = kit.get("logoUrl")
    head = kit.get("headshotUrl")
    return Brand(
        name=str(kit.get("name") or "").strip(),
        direction=str(kit.get("direction") or "").strip(),
        primary=colour(kit.get("primary"), "#316650"),
        secondary=colour(kit.get("secondary"), "#e9efe9"),
        accent=colour(kit.get("accent"), "#c9a227"),
        heading=font_stack(kit.get("headingFont"), "Georgia,'Times New Roman',serif"),
        body=font_stack(kit.get("bodyFont"),
                        "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"),
        tagline=str(kit.get("tagline") or "").strip(),
        tone=str(kit.get("tone") or "").strip(),
        agent_name=str(kit.get("agentName") or "").strip(),
        brokerage=str(kit.get("brokerage") or "").strip(),
        email=str(kit.get("email") or "").strip(),
        phone=str(kit.get("phone") or "").strip(),
        logo_url=logo if isinstance(logo, str) and logo.startswith("/media/") else None,
        headshot_url=head if isinstance(head, str) and head.startswith("/media/") else None,
    )


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def validate_campaign(campaign: dict, state: dict) -> list[dict]:
    """Field-level problems as `{level, field, message}`. Error blocks generation."""
    issues: list[dict] = []

    def add(level: str, field_: str, message: str) -> None:
        issues.append({"level": level, "field": field_, "message": message})

    name = str(campaign.get("name") or "").strip()
    objective = str(campaign.get("objective") or "").strip()
    direction = str(campaign.get("direction") or "").strip()
    cta = str(campaign.get("cta") or "").strip()
    language = campaign.get("language")
    channels = campaign.get("channels") or []
    duration = campaign.get("duration")
    property_id = campaign.get("propertyId")

    if not name:
        add("error", "name", "Give the campaign a name.")
    elif len(name) > 160:
        add("error", "name", "Keep the campaign name under 160 characters.")

    if not objective:
        add("error", "objective", "State the objective in one sentence.")
    elif len(objective) < OBJECTIVE_MIN:
        add("warning", "objective",
            "The objective is very short; a sentence about what should happen is easier to plan against.")
    elif any(term in objective.lower() for term in ("guarantee", "100%", "viral", "go viral")):
        add("warning", "objective",
            "The objective promises an outcome no marketing plan can guarantee. State the "
            "action you want and how you will know it happened.")

    if language not in LANGUAGES:
        add("error", "language", "Choose English or Spanish.")

    if not isinstance(duration, (int, float)) or isinstance(duration, bool) \
            or not 1 <= duration <= 365:
        add("error", "duration", "Duration must be a whole number of days between 1 and 365.")
    elif duration > 90:
        add("warning", "duration",
            "Runs longer than 90 days. Plan review points instead of pre-writing every post.")

    if not channels:
        add("warning", "channels",
            "No channels are selected; the campaign will default to Instagram, Facebook and email.")
    else:
        unknown = [c for c in channels if canonical_channel(c) is None]
        if unknown:
            add("warning", "channels",
                "No template exists for: " + ", ".join(map(str, unknown)) + ".")
        if not any(canonical_channel(c) for c in channels):
            add("error", "channels", "Select at least one channel the studio can produce.")

    if not property_id:
        add("error", "propertyId", "Choose the property this campaign is about.")
    else:
        prop = next((p for p in state.get("properties", []) if p.get("id") == property_id), None)
        if prop is None:
            add("error", "propertyId", "That property is no longer in the workspace.")
        else:
            facts = facts_from(prop)
            if not facts.suitable:
                add("error", "propertyId",
                    "The property has no facts yet (no address, price, size or beds).")
            if not facts.address:
                add("warning", "property", "The property has no street address recorded.")
            if facts.price is None:
                add("warning", "property",
                    "No list price is recorded, so no piece will quote one.")

    if not cta:
        add("warning", "cta",
            "No call to action; the default is a request for a private tour.")
    if not direction:
        add("warning", "direction", "No direction; the creative uses the brand kit's tone.")

    # Fair-housing screening over the words the agent controls. These are review
    # warnings, not a clearance.
    for label, value in (("brief.headline", (campaign.get("brief") or {}).get("headline")),
                         ("brief.message", (campaign.get("brief") or {}).get("message")),
                         ("cta", cta), ("objective", objective)):
        if isinstance(value, str):
            for hit in screen_text(value)[:2]:
                add("warning", label, f"{hit['phrase']!r}: {hit['message']}")
    return issues


def has_errors(issues: list[dict]) -> bool:
    return any(i["level"] == "error" for i in issues)


# ---------------------------------------------------------------------------
# copy plan
# ---------------------------------------------------------------------------

_LABELS = {
    "en": {
        "justListed": "Just listed", "newHome": "New on the market",
        "openHouse": "Open house", "scheduled": "Scheduled showing",
        "sold": "Recently sold", "pending": "Sale pending",
        "price": "List price", "tourCta": "Book a private tour",
        "contactCta": "Reply for details", "highlights": "Highlights",
        "beds": "bed", "baths": "bath", "sqft": "sq ft",
        "subject": "A closer look at {address}",
        "greeting": "Hello,",
        "signoff": "Warm regards,",
        "unsubscribe": "You received this because you asked to hear about new listings.",
        "deckTitle": "Campaign plan", "deckSlide": "Slide",
        "siteHeading": "About this home", "flyerNote": "Details believed accurate at time of print.",
        "storyCta": "Tap to explore", "webCta": "View the full listing",
        "carouselSlides": ["The home", "The location", "The details", "Come see it"],
        "noPrice": "",
    },
    "es": {
        "justListed": "Recién en el mercado", "newHome": "Nueva en el mercado",
        "openHouse": "Casa abierta", "scheduled": "Visita programada",
        "sold": "Vendida recientemente", "pending": "Venta en trámite",
        "price": "Precio de lista", "tourCta": "Agenda una visita privada",
        "contactCta": "Responde para más detalles", "highlights": "Lo más destacado",
        "beds": "recámaras", "baths": "baños", "sqft": "pies cuadrados",
        "subject": "Un vistazo a {address}",
        "greeting": "Hola:",
        "signoff": "Saludos cordiales,",
        "unsubscribe": "Recibes este correo porque pediste información sobre nuevas propiedades.",
        "deckTitle": "Plan de campaña", "deckSlide": "Diapositiva",
        "siteHeading": "Sobre esta casa", "flyerNote": "Datos considerados correctos al momento de imprimir.",
        "storyCta": "Desliza para ver más", "webCta": "Ver la propiedad",
        "carouselSlides": ["La casa", "La ubicación", "Los detalles", "Ven a verla"],
        "noPrice": "",
    },
}


def _label(language: str, key: str) -> Any:
    return _LABELS.get(language, _LABELS["en"]).get(key, "")


def _spec_phrase(facts: Facts, language: str) -> str:
    parts: list[str] = []
    if facts.beds is not None:
        parts.append(f"{number(facts.beds)} {_label(language, 'beds')}")
    if facts.baths is not None:
        parts.append(f"{number(facts.baths)} {_label(language, 'baths')}")
    if facts.sqft is not None:
        parts.append(f"{number(facts.sqft)} {_label(language, 'sqft')}")
    return " · ".join(parts)


def _status_label(facts: Facts, language: str) -> str:
    status = facts.status.lower()
    if "sold" in status or "closed" in status:
        return _label(language, "sold")
    if "pending" in status or "under contract" in status:
        return _label(language, "pending")
    if "coming" in status or "upcoming" in status:
        return _label(language, "newHome")
    if "active" in status or not status:
        return _label(language, "justListed")
    return facts.status


def _human_date(value: str, language: str) -> str:
    """Parse a saved open-house value; return '' when it cannot be read."""
    text = str(value or "").strip()
    if not text:
        return ""
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            at = datetime.strptime(text[:19], fmt)
            break
        except ValueError:
            continue
    else:
        try:
            at = datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return ""
    months_en = ["January", "February", "March", "April", "May", "June", "July",
                 "August", "September", "October", "November", "December"]
    months_es = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
                 "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    if language == "es":
        return f"{at.day} de {months_es[at.month - 1]}"
    return f"{months_en[at.month - 1]} {at.day}"


def default_cta(brand: Brand, language: str) -> str:
    return _label(language, "tourCta")


def plan_copy(campaign: dict, facts: Facts, brand: Brand,
              *, ai_copy: dict | None = None) -> dict:
    """The one copy object every channel renderer reads.

    `ai_copy` (already fair-housing-audited) overrides headline/message and the
    per-channel caption where it supplies one; everything else is derived here.
    """
    language = campaign.get("language") if campaign.get("language") in LANGUAGES else "en"
    brief = campaign.get("brief") or {}
    headline = str(brief.get("headline") or "").strip()
    message = str(brief.get("message") or "").strip()
    cta = str(campaign.get("cta") or "").strip() or default_cta(brand, language)
    points = [p for p in (brief.get("sellingPoints") or []) if isinstance(p, str) and p.strip()]
    if not points:
        points = facts.features[:4]
    if not headline:
        if facts.beds is not None and facts.where:
            headline = (f"{number(facts.beds)}-{_label(language, 'beds')} home in {facts.where}"
                        if language == "en" else
                        f"Casa de {number(facts.beds)} {_label(language, 'beds')} en {facts.where}")
        elif facts.address:
            headline = facts.address
        elif facts.where:
            headline = f"{_label(language, 'newHome')} · {facts.where}"
        else:
            headline = _label(language, "newHome")
    if not message:
        message = facts.description[:400] if facts.description else ""
    copy = {
        "language": language,
        "headline": headline[:180],
        "message": message[:1200],
        "sellingPoints": points[:6],
        "cta": cta[:160],
        "status": _status_label(facts, language),
        "specs": _spec_phrase(facts, language),
        "price": money(facts.price),
        "location": facts.location,
        "where": facts.where,
        "openHouse": _human_date(facts.open_house, language),
        "agent": brand.agent_name,
        "brokerage": brand.brokerage,
        "email": brand.email,
        "phone": brand.phone,
        "captions": {},
        "source": "template",
    }
    if isinstance(ai_copy, dict):
        copy["source"] = "ai"
        if isinstance(ai_copy.get("headline"), str) and ai_copy["headline"].strip():
            copy["headline"] = ai_copy["headline"].strip()[:180]
        if isinstance(ai_copy.get("message"), str) and ai_copy["message"].strip():
            copy["message"] = ai_copy["message"].strip()[:1200]
        if isinstance(ai_copy.get("sellingPoints"), list):
            ai_points = [p.strip()[:200] for p in ai_copy["sellingPoints"]
                         if isinstance(p, str) and p.strip()][:6]
            if ai_points:
                copy["sellingPoints"] = ai_points
        if isinstance(ai_copy.get("captions"), dict):
            copy["captions"] = {str(k): str(v)[:2200] for k, v in ai_copy["captions"].items()
                                if isinstance(v, str) and v.strip()}
    return copy


def caption_for(channel: str, copy: dict, facts: Facts) -> str:
    """Plain-text copy for one channel; absent facts drop their clause."""
    language = copy["language"]
    limit = CHANNELS[channel]["limit"] or 1000
    if channel in ("instagram", "facebook", "linkedin", "carousel", "story"):
        supplied = copy["captions"].get(channel)
        if supplied:
            return supplied[:limit]
    lines: list[str] = []
    if channel == "story":
        lines.append(copy["headline"])
        if copy["price"]:
            lines.append(copy["price"])
        lines.append(copy["cta"])
        return " · ".join(line for line in lines if line)[:limit]
    lines.append(copy["headline"])
    if copy["specs"]:
        lines.append(copy["specs"])
    if copy["price"]:
        lines.append(f"{_label(language, 'price')}: {copy['price']}" if language == "es"
                     else f"Offered at {copy['price']}")
    if copy["where"]:
        lines.append(copy["where"])
    if copy["message"]:
        lines.append(copy["message"][:320])
    if copy["sellingPoints"]:
        lines.append("\n".join(f"• {point}" for point in copy["sellingPoints"][:4]))
    if channel == "carousel":
        for index, slide in enumerate(_carousel_slides(copy, facts), 1):
            lines.append(f"{index}. {slide['title']}")
    if copy["openHouse"]:
        lines.append(f"{_label(language, 'openHouse')}: {copy['openHouse']}")
    lines.append(copy["cta"])
    return "\n\n".join(line for line in lines if line)[:limit]


def _carousel_slides(copy: dict, facts: Facts) -> list[dict]:
    titles = _label(copy["language"], "carouselSlides")
    slides: list[dict] = [{"title": titles[0], "body": copy["headline"]}]
    if copy["specs"]:
        slides.append({"title": titles[2], "body": copy["specs"]})
    if copy["where"]:
        slides.append({"title": titles[1], "body": copy["where"]})
    if copy["sellingPoints"]:
        slides.append({"title": _label(copy["language"], "highlights"),
                       "body": "\n".join(copy["sellingPoints"][:3])})
    slides.append({"title": titles[3], "body": copy["cta"]})
    return slides[:5]


def email_content(copy: dict, facts: Facts) -> dict:
    language = copy["language"]
    address = facts.address or copy["where"] or ""
    subject = str(_label(language, "subject")).format(address=address) if address \
        else copy["headline"]
    parts = [copy["message"]] if copy["message"] else []
    if copy["specs"]:
        parts.append(copy["specs"])
    if copy["price"]:
        parts.append(copy["price"])
    body = "\n\n".join(parts) or copy["headline"]
    return {
        "subject": subject[:140],
        "preheader": copy["headline"][:140],
        "greeting": _label(language, "greeting"),
        "body": body,
        "bullets": copy["sellingPoints"][:4],
        "cta": copy["cta"],
        "signoff": _label(language, "signoff"),
        "footer": _label(language, "unsubscribe"),
    }


def schedule_days(campaign: dict) -> list[dict]:
    """The planned touchpoints. Deterministic from the duration and channels."""
    duration = int(campaign.get("duration") or 14)
    duration = max(1, min(365, duration))
    channels: list[str] = []
    for raw in campaign.get("channels") or []:
        key = canonical_channel(raw)
        if key and key != "video" and key not in channels:
            channels.append(key)
    channels = channels or list(DEFAULT_CHANNELS)
    brief = campaign.get("brief") or {}
    supplied = [s for s in (brief.get("schedule") or []) if isinstance(s, str) and s.strip()]
    if supplied:
        days = []
        for index, entry in enumerate(supplied[:12]):
            day = min(duration, 1 + index * max(1, duration // max(1, len(supplied))))
            days.append({"day": day, "channel": channels[index % len(channels)],
                         "note": entry})
        return days
    offsets = [1]
    if duration >= 4:
        offsets.append(max(2, duration // 3))
    if duration >= 7:
        offsets.append(max(3, (2 * duration) // 3))
    offsets.append(duration)
    notes_en = ["Announce the listing", "Remind about showings", "Share a detail",
                "Final reminder"]
    notes_es = ["Anuncia la propiedad", "Recuerda las visitas", "Comparte un detalle",
                "Recordatorio final"]
    notes = notes_es if campaign.get("language") == "es" else notes_en
    return [{"day": offset, "channel": channels[i % len(channels)],
             "note": notes[min(i, len(notes) - 1)]}
            for i, offset in enumerate(dict.fromkeys(offsets))]


# ---------------------------------------------------------------------------
# file layout
# ---------------------------------------------------------------------------

def campaign_dir(mode: str, campaign_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._:-]", "-", campaign_id)[:80]
    path = config.DATA_DIR / "workspace" / "campaigns" / mode / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._:-]", "-", value)[:80] or "asset"


def write_text(directory: Path, name: str, text: str) -> str:
    path = directory / _safe_name(name)
    path.write_text(text, encoding="utf-8")
    return "/media/" + path.relative_to(config.DATA_DIR).as_posix()


def remove_file(url: str | None) -> None:
    """Delete a previously written preview; only inside DATA_DIR."""
    if not isinstance(url, str) or not url.startswith("/media/"):
        return
    root = config.DATA_DIR.resolve()
    try:
        path = (root / url[len("/media/"):]).resolve()
    except (OSError, ValueError):
        return
    if root == path or root in path.parents:
        try:
            path.unlink()
        except OSError:
            pass
