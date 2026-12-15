"""Deterministic property copy, fact phrases and announcement checks.

Everything in this module is fixed text plus facts saved on the workspace
property record. No network calls happen here, so the same inputs always produce
the same output and the tests can assert it. The Spanish and English templates
share one fact model (`fact_profile`) rather than two parallel code paths, which
is what keeps the two languages from drifting when a field is missing.

The site renderer imports the coercion helpers from here as well, so a URL that
the copy tools refuse is also a URL the website refuses.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import unicodedata
from typing import Any

# --------------------------------------------------------------------------- #
# channels
# --------------------------------------------------------------------------- #

CHANNELS: dict[str, dict[str, Any]] = {
    "listing-remark": {
        "label": "MLS remark",
        "limit": 800,
        "format": "Flowing prose, no headings or bullets. The kind of remark that "
                  "sits in an MLS listing field.",
    },
    "instagram": {
        "label": "Instagram caption",
        "limit": 2200,
        "format": "Short lines separated by blank lines, a call to action and at "
                  "most three location hashtags.",
    },
    "facebook": {
        "label": "Facebook post",
        "limit": 1000,
        "format": "Two short paragraphs and a call to action.",
    },
    "email": {
        "label": "Email",
        "limit": 4000,
        "format": "A subject line plus a short email with a greeting and sign-off.",
    },
    "sms": {
        "label": "Text message",
        "limit": 320,
        "format": "One or two very short sentences that fit a text message.",
    },
    "event": {
        "label": "Open house announcement",
        "limit": 600,
        "format": "One short announcement that names the saved open house date "
                  "exactly as recorded.",
    },
    "website": {
        "label": "Website intro",
        "limit": 1200,
        "format": "One headline of at most 12 words and a two-sentence intro.",
    },
}

LANGUAGES = {"en": "English", "es": "Spanish"}

# Why a missing field matters, and which channels it visibly limits.
FIELD_LABELS = {
    "address": "street address",
    "city": "city",
    "state": "state",
    "price": "list price",
    "beds": "bedrooms",
    "baths": "bathrooms",
    "sqft": "living area",
    "description": "description",
    "features": "features",
    "photos": "photos",
    "openHouse": "open house date",
    "contact": "contact details",
}

FIELD_BLOCKS: dict[str, list[str]] = {
    "address": ["listing-remark", "instagram", "facebook", "email", "sms", "event", "website"],
    "city": ["instagram", "facebook", "sms", "event", "website"],
    "state": ["instagram", "facebook", "sms", "event", "website"],
    "price": ["listing-remark", "instagram", "facebook", "email", "sms", "website"],
    "beds": ["listing-remark", "instagram", "facebook", "email", "sms", "website"],
    "baths": ["listing-remark", "instagram", "facebook", "email", "sms", "website"],
    "sqft": ["listing-remark", "instagram", "facebook", "email", "sms", "website"],
    "description": ["listing-remark", "instagram", "website"],
    "features": ["listing-remark", "facebook"],
    "photos": ["instagram", "facebook", "website"],
    "openHouse": ["event"],
    "contact": ["email", "sms", "website"],
}

FIELD_WHY = {
    "address": "No street address is saved, so copy cannot say where the property is.",
    "city": "No city is saved; location wording and hashtags are omitted.",
    "state": "No state is saved; location wording and hashtags are omitted.",
    "price": "No price is saved, so no channel quotes one.",
    "beds": "The bedroom count is not saved, so copy makes no bedroom claim.",
    "baths": "The bathroom count is not saved, so copy makes no bathroom claim.",
    "sqft": "Living area is not saved, so copy makes no size claim and price per "
            "square foot cannot be computed.",
    "description": "No description is saved, so copy falls back to the recorded facts only.",
    "features": "No features are saved, so copy lists none.",
    "photos": "No photos are saved, so the website and social previews show a "
              "placeholder instead of an image.",
    "openHouse": "No valid open house date is saved, so announcement copy is blocked.",
    "contact": "The brand kit and agent profile have no usable phone or email, so "
               "calls to action cannot say how to reply.",
}

# --------------------------------------------------------------------------- #
# coercion
# --------------------------------------------------------------------------- #

MAX_DESCRIPTION = 8000
MAX_FEATURE = 120
MAX_FEATURES = 40
MEDIA_RE = re.compile(r"^/media/[A-Za-z0-9][A-Za-z0-9._/-]*$")
EMAIL_RE = re.compile(r'^[^\s<>"@]+@[^\s<>"@]+\.[^\s<>"@]+$')


def safe_media_url(value: Any) -> str | None:
    """Only a path this service itself serves. Never an off-site URL.

    The website is embedded in an iframe and can be exported as a file; an
    arbitrary remote image would leak the viewer's IP to a third party and could
    break the CSP, so anything that is not a local `/media/...` path is dropped.
    """
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not MEDIA_RE.match(url) or "//" in url or ".." in url:
        return None
    return url


def _text(value: Any, limit: int = 300) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _num(value: Any) -> float | None:
    """A saved number, or None. Strings like "$749,000" are accepted because a
    hand-entered manual property arrives from a text field."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        cleaned = value.replace(",", "").replace("$", "").strip()
        if not cleaned:
            return None
        try:
            number = float(cleaned)
        except ValueError:
            return None
    else:
        return None
    if number != number or number in (float("inf"), float("-inf")):  # NaN/inf
        return None
    return number


def _positive(value: Any) -> float | None:
    number = _num(value)
    return number if number is not None and number > 0 else None


def _non_negative(value: Any) -> float | None:
    number = _num(value)
    return number if number is not None and number >= 0 else None


def coerce_property(raw: Any) -> dict:
    """A request body's property -> the fields this module will use.

    The record is whichever mode the caller asked for; this function never adds
    facts that were not sent. A field that is absent stays `None`, never `0` --
    the UI prints "not recorded" rather than a zero that looks like a measurement.
    """
    if not isinstance(raw, dict):
        return {}
    photos: list[dict] = []
    raw_photos = raw.get("photos")
    if isinstance(raw_photos, list):
        for photo in raw_photos[:60]:
            if not isinstance(photo, dict):
                continue
            original = safe_media_url(photo.get("originalUrl")) or safe_media_url(photo.get("url"))
            edited = safe_media_url(photo.get("editedUrl"))
            if not original and not edited:
                continue
            photos.append({
                "id": _text(photo.get("id"), 80),
                "url": safe_media_url(photo.get("url")) or original or edited,
                "originalUrl": original or edited,
                "editedUrl": edited,
                "disclosure": _text(photo.get("disclosure"), 300) or None,
            })
    features: list[str] = []
    raw_features = raw.get("features")
    if isinstance(raw_features, list):
        for feature in raw_features[:MAX_FEATURES]:
            text = _text(feature, MAX_FEATURE)
            if text and text not in features:
                features.append(text)
    return {
        "id": _text(raw.get("id"), 80),
        "listingId": _text(raw.get("listingId"), 80) or None,
        "address": _text(raw.get("address"), 200),
        "city": _text(raw.get("city"), 100),
        "state": _text(raw.get("state"), 60),
        "status": _text(raw.get("status"), 60),
        "price": _positive(raw.get("price")),
        "beds": _non_negative(raw.get("beds")),
        "baths": _non_negative(raw.get("baths")),
        "sqft": _positive(raw.get("sqft")),
        "description": _text(raw.get("description"), MAX_DESCRIPTION),
        "features": features,
        "photos": photos,
        "openHouse": _text(raw.get("openHouse"), 80) or None,
        "isDemo": bool(raw.get("isDemo")),
    }


def resolve_contact(brand: Any, agent: Any) -> dict:
    """Who the copy tells people to contact, from the brand kit then the profile.

    The brand kit wins because it is what the agent last chose to publish; the
    confirmed profile is the fallback. Nothing is invented: an empty value stays
    empty and the templates drop the call-to-action line instead of guessing.
    """
    brand = brand if isinstance(brand, dict) else {}
    agent = agent if isinstance(agent, dict) else {}

    def pick(*keys: str) -> str:
        for source in (brand, agent):
            for key in keys:
                value = source.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()[:160]
        return ""

    name = pick("agentName", "name")
    email = pick("email")
    phone = pick("phone")
    email_ok = bool(EMAIL_RE.match(email))
    digits = re.sub(r"[^+\d]", "", phone)
    phone_ok = bool(re.fullmatch(r"\+?\d{7,15}", digits))
    return {
        "name": name,
        "first": name.split()[0] if name else "",
        "brokerage": pick("brokerage"),
        "email": email,
        "emailOk": email_ok,
        "phone": phone,
        "phoneOk": phone_ok,
        "phoneHref": digits if phone_ok else "",
        "hasContact": bool((email_ok and email) or (phone_ok and phone)),
    }


# --------------------------------------------------------------------------- #
# formatting
# --------------------------------------------------------------------------- #

_MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
           "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
}
_WEEKDAYS = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
}


def number_text(value: float | None) -> str:
    if value is None:
        return ""
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.1f}"


def money_text(value: float | None) -> str:
    return f"${value:,.0f}" if value is not None else ""


def time_text(moment: dt.datetime, language: str) -> str:
    hour, minute = moment.hour, moment.minute
    if language == "es":
        return f"{hour:02d}:{minute:02d}"
    suffix = "AM" if hour < 12 else "PM"
    display = hour % 12 or 12
    return f"{display}:{minute:02d} {suffix}"


def date_text(moment: dt.datetime, language: str, *, with_weekday: bool = True) -> str:
    month = _MONTHS[language][moment.month - 1]
    if language == "es":
        base = f"{moment.day} de {month} de {moment.year}"
    else:
        base = f"{month} {moment.day}, {moment.year}"
    if with_weekday:
        weekday = _WEEKDAYS[language][moment.weekday()]
        base = f"{weekday}, {base}" if language == "en" else f"{weekday} {base}"
    return base


# --------------------------------------------------------------------------- #
# open house
# --------------------------------------------------------------------------- #

_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M", "%Y-%m-%d",
)


def parse_open_house(value: Any) -> tuple[dt.datetime | None, bool]:
    """-> (moment, has_time). An unreadable value returns (None, False)."""
    if not isinstance(value, str) or not value.strip():
        return None, False
    text = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt), fmt != "%Y-%m-%d"
        except ValueError:
            continue
    try:  # ISO with an offset or "Z"; the offset is dropped, the wall time is kept.
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        has_time = bool(parsed.hour or parsed.minute)
        return parsed.replace(tzinfo=None), has_time
    except ValueError:
        return None, False


def validate_announcement(value: Any, today: dt.date | None = None) -> dict:
    """Deterministic gate for open house announcements.

    An announcement that names a date the record does not hold is exactly the
    kind of invented claim this project refuses, so the event channel is blocked
    rather than filled with a placeholder date.
    """
    today = today or dt.date.today()
    moment, has_time = parse_open_house(value)
    issues: list[dict] = []
    raw = value if isinstance(value, str) else ""

    if not raw.strip():
        issues.append({"level": "error",
                       "message": "No open house date is saved. Add one to the property "
                                  "record before announcing it."})
        return {"ok": False, "moment": None, "hasTime": False, "issues": issues}
    if moment is None:
        issues.append({"level": "error",
                       "message": "The saved open house date cannot be read. Use "
                                  "YYYY-MM-DD or YYYY-MM-DDTHH:MM."})
        return {"ok": False, "moment": None, "hasTime": False, "issues": issues}

    if moment.date() < today:
        issues.append({"level": "error",
                       "message": f"The saved open house date ({moment.date().isoformat()}) "
                                  "has already passed. Update it before announcing."})
    elif (moment.date() - today).days > 120:
        issues.append({"level": "warn",
                       "message": "The saved open house date is more than 120 days away; "
                                  "confirm it is still scheduled before publishing."})
    if not has_time:
        issues.append({"level": "warn",
                       "message": "No start time is saved, so the announcement says the "
                                  "time is to be confirmed."})
    return {"ok": not any(i["level"] == "error" for i in issues),
            "moment": moment, "hasTime": has_time, "issues": issues}


# --------------------------------------------------------------------------- #
# fact profile
# --------------------------------------------------------------------------- #

def fact_profile(prop: dict, *, today: dt.date | None = None) -> dict:
    """The one shape both languages and the website build from."""
    price = _positive(prop.get("price"))
    sqft = _positive(prop.get("sqft"))
    beds = _non_negative(prop.get("beds"))
    baths = _non_negative(prop.get("baths"))
    address = _text(prop.get("address"), 200)
    city = _text(prop.get("city"), 100)
    state = _text(prop.get("state"), 60)
    location = ", ".join(part for part in (address, city, state) if part)
    return {
        "id": _text(prop.get("id"), 80),
        "listingId": _text(prop.get("listingId"), 80) or None,
        "address": address,
        "city": city,
        "state": state,
        "location": location,
        "status": _text(prop.get("status"), 60),
        "price": price,
        "priceText": money_text(price),
        "beds": beds,
        "baths": baths,
        "sqft": sqft,
        "pricePerSqft": round(price / sqft, 2) if price and sqft else None,
        "description": _text(prop.get("description"), MAX_DESCRIPTION),
        "features": [f for f in prop.get("features", []) if isinstance(f, str)][:MAX_FEATURES],
        "photos": len([p for p in prop.get("photos", []) if isinstance(p, dict)]),
        "openHouse": validate_announcement(prop.get("openHouse"), today),
        "isDemo": bool(prop.get("isDemo")),
    }


def has_copy_facts(f: dict) -> bool:
    return any(f.get(key) for key in ("price", "beds", "baths", "sqft", "description", "features"))


def _photo_count(f: dict) -> int:
    return int(f.get("photos") or 0)


# --------------------------------------------------------------------------- #
# phrase builders
# --------------------------------------------------------------------------- #

def _excerpt(text: str, limit: int) -> str:
    """A quote of the saved description that stops on a sentence or word edge."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    window = text[:limit]
    cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if cut >= limit * 0.45:
        return window[:cut + 1]
    space = window.rfind(" ")
    return (window[:space] if space > 0 else window).rstrip(",;:") + "…"


def _specs(f: dict, language: str) -> str:
    """A grammatical spec phrase, or "" when no spec is recorded."""
    beds, baths, sqft = f["beds"], f["baths"], f["sqft"]
    if language == "en":
        heads = []
        if beds:
            heads.append(f"{number_text(beds)}-bedroom")
        if baths:
            heads.append(f"{number_text(baths)}-bathroom")
        head = ("A " + ", ".join(heads) + " home") if heads else ""
        tail = f"{number_text(sqft)} square feet of living area" if sqft else ""
        if head and tail:
            return f"{head} with {tail}"
        return head or (f"A home with {tail}" if tail else "")
    heads = []
    if beds:
        heads.append(f"{number_text(beds)} recámaras")
    if baths:
        heads.append(f"{number_text(baths)} baños")
    head = ("Una casa de " + " y ".join(heads)) if heads else ""
    tail = f"{number_text(sqft)} pies cuadrados de superficie habitable" if sqft else ""
    if head and tail:
        return f"{head} con {tail}"
    return head or (f"Una casa con {tail}" if tail else "")


def _specs_short(f: dict, language: str) -> str:
    if language == "en":
        parts = []
        if f["beds"]:
            parts.append(f"{number_text(f['beds'])} bd")
        if f["baths"]:
            parts.append(f"{number_text(f['baths'])} ba")
        if f["sqft"]:
            parts.append(f"{number_text(f['sqft'])} sq ft")
        return " · ".join(parts)
    parts = []
    if f["beds"]:
        parts.append(f"{number_text(f['beds'])} rec")
    if f["baths"]:
        parts.append(f"{number_text(f['baths'])} baños")
    if f["sqft"]:
        parts.append(f"{number_text(f['sqft'])} pies²")
    return " · ".join(parts)


def _sentence(text: str) -> str:
    return text if not text or text.endswith((".", "!", "?", "…")) else text + "."


def _status_lower(f: dict) -> str:
    return (f.get("status") or "").strip().lower()


def _price_sentence(f: dict, language: str) -> str:
    if not f["price"]:
        return ""
    status = _status_lower(f)
    if language == "en":
        if "sold" in status or "closed" in status:
            return f"Recorded list price: {f['priceText']}. The property is marked sold; the closing price is not recorded here."
        if "pending" in status:
            return f"Listed at {f['priceText']}; the sale is pending."
        return f"Offered at {f['priceText']}."
    if "sold" in status or "closed" in status:
        return f"Precio de lista registrado: {f['priceText']}. La propiedad figura como vendida; el precio de cierre no está registrado aquí."
    if "pending" in status:
        return f"En venta por {f['priceText']}, con venta pendiente."
    return f"Disponible por {f['priceText']}."


def _location_sentence(f: dict, language: str) -> str:
    location = f["location"]
    if not location:
        return ""
    return f"at {location}" if language == "en" else f"en {location}"


def _features_sentence(f: dict, language: str) -> str:
    features = f["features"][:6]
    if not features:
        return ""
    if language == "en":
        joined = ", ".join(features[:-1]) + (f" and {features[-1]}" if len(features) > 1 else features[0])
        return f"Recorded features include {joined}."
    joined = ", ".join(features[:-1]) + (f" y {features[-1]}" if len(features) > 1 else features[0])
    return f"Entre las características registradas: {joined}."


def _specs_sentence(f: dict, language: str) -> str:
    specs = _specs(f, language)
    if not specs:
        return ""
    where = _location_sentence(f, language)
    return _sentence(f"{specs} {where}".strip())


def _cta(f: dict, contact: dict, language: str, *, brief: bool = False) -> str:
    name = contact.get("first") or ""
    if language == "en":
        if name:
            return (f"Message {name} to arrange a showing."
                    if brief else f"Contact {name} to arrange a private showing.")
        return "Message to arrange a showing." if brief else "Reply to arrange a private showing."
    if name:
        return (f"Escribe a {name} para coordinar una visita."
                if brief else f"Comunícate con {name} para coordinar una visita privada.")
    return "Responde para coordinar una visita."


def _hashtags(f: dict) -> str:
    tags = []
    for value in (f["city"], f["state"]):
        if not value:
            continue
        normalized = unicodedata.normalize("NFKD", value)
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
        token = re.sub(r"[^0-9A-Za-z]", "", ascii_text)
        if token and f"#{token.lower()}" not in {t.lower() for t in tags}:
            tags.append(f"#{token}")
    return " ".join(tags[:3])


def _signature(contact: dict) -> list[str]:
    lines = [line for line in (contact.get("name"), contact.get("brokerage")) if line]
    contact_line = " · ".join(
        part for part in (contact.get("phone") if contact.get("phoneOk") else "",
                          contact.get("email") if contact.get("emailOk") else "") if part
    )
    if contact_line:
        lines.append(contact_line)
    return lines


# --------------------------------------------------------------------------- #
# templates
# --------------------------------------------------------------------------- #

def template_body(channel: str, language: str, f: dict, contact: dict) -> str:
    """Fixed copy for one channel and language. Missing facts drop their clause."""
    if language not in LANGUAGES or channel not in CHANNELS:
        raise ValueError("unsupported channel or language")

    if channel == "listing-remark":
        paragraphs = [text for text in
                      (_price_sentence(f, language), _specs_sentence(f, language),
                       _features_sentence(f, language)) if text]
        if f["description"]:
            paragraphs.append(_excerpt(f["description"], 320))
        if not paragraphs:
            return ""
        return "\n\n".join(paragraphs)

    if channel == "instagram":
        lines: list[str] = []
        if _specs_short(f, language):
            lines.append(_specs_short(f, language))
        if f["priceText"]:
            lines.append(f["priceText"] if language == "es" else f"Offered at {f['priceText']}")
        if f["location"]:
            lines.append(f["location"])
        if f["features"]:
            prefix = "Características: " if language == "es" else "Features: "
            lines.append(prefix + ", ".join(f["features"][:4]))
        if f["description"]:
            lines.append(_excerpt(f["description"], 220))
        lines.append(_cta(f, contact, language, brief=True))
        tags = _hashtags(f)
        if tags:
            lines.append(tags)
        return "\n\n".join(lines)

    if channel == "facebook":
        status = _status_lower(f)
        where = f["location"] or ("this property" if language == "en" else "esta propiedad")
        if language == "en":
            if "sold" in status or "closed" in status:
                hook = f"Marked sold: {where}."
            elif "pending" in status:
                hook = f"Sale pending at {where}."
            else:
                hook = f"Property details: {where}."
        else:
            if "sold" in status or "closed" in status:
                hook = f"Vendida: {where}."
            elif "pending" in status:
                hook = f"Venta pendiente en {where}."
            else:
                hook = f"Detalles de la propiedad: {where}."
        paragraphs = [hook]
        for text in (_price_sentence(f, language), _specs_sentence(f, language)):
            if text:
                paragraphs.append(text)
        if f["description"]:
            paragraphs.append(_excerpt(f["description"], 300))
        elif f["features"]:
            paragraphs.append(_features_sentence(f, language))
        paragraphs.append(_cta(f, contact, language))
        return "\n\n".join(paragraphs)

    if channel == "email":
        if language == "en":
            greeting, closing = "Hello,", "Best regards,"
        else:
            greeting, closing = "Hola,", "Saludos,"
        paragraphs = [greeting]
        if f["description"]:
            paragraphs.append(_excerpt(f["description"], 420))
        for text in (_specs_sentence(f, language), _price_sentence(f, language),
                     _features_sentence(f, language)):
            if text:
                paragraphs.append(text)
        paragraphs.append(_cta(f, contact, language))
        signature = _signature(contact)
        if signature:
            paragraphs.append(closing + "\n" + "\n".join(signature))
        else:
            paragraphs.append(closing)
        return "\n\n".join(paragraphs)

    if channel == "sms":
        line = " · ".join(part for part in (_specs_short(f, language), f["priceText"],
                                            f["location"]) if part)
        cta = _cta(f, contact, language, brief=True)
        return f"{line}. {cta}" if line else cta

    if channel == "event":
        info = f["openHouse"]
        if not info["ok"] or info["moment"] is None:
            return ""
        moment = info["moment"]
        when = date_text(moment, language)
        if language == "en":
            time_phrase = f" starting at {time_text(moment, language)}" if info["hasTime"] \
                else "; time to be confirmed"
            place = f" at {f['location']}" if f["location"] else ""
            specs = f" ({_specs_short(f, language)})" if _specs_short(f, language) else ""
            return f"Open house{place} on {when}{time_phrase}.{specs} {_cta(f, contact, language, brief=True)}"
        time_phrase = f" a partir de las {time_text(moment, language)}" if info["hasTime"] \
            else "; hora por confirmar"
        place = f" en {f['location']}" if f["location"] else ""
        return f"Casa abierta{place} el {when}{time_phrase}. {_cta(f, contact, language, brief=True)}"

    if channel == "website":
        intro_parts = [text for text in (_specs_sentence(f, language),
                                         _price_sentence(f, language)) if text]
        if f["features"]:
            intro_parts.append(_features_sentence(f, language))
        elif f["description"]:
            intro_parts.append(_excerpt(f["description"], 220))
        return " ".join(intro_parts)

    raise ValueError("unsupported channel")


def template_headline(channel: str, language: str, f: dict) -> str:
    """Only the website channel has a separate headline. Capped for the hero."""
    if channel != "website":
        return ""
    city = f["city"] or f["state"] or ""
    if language == "en":
        if f["beds"]:
            headline = f"{number_text(f['beds'])}-bedroom home" + (f" in {city}" if city else "")
        elif f["location"]:
            headline = f"Property details for {f['location']}"
        else:
            headline = "A closer look at this property"
    else:
        if f["beds"]:
            headline = f"Casa de {number_text(f['beds'])} recámaras" + (f" en {city}" if city else "")
        elif f["location"]:
            headline = f"Detalles de la propiedad en {f['location']}"
        else:
            headline = "Conoce esta propiedad"
    return headline[:90]


def template_notes(channel: str, f: dict, contact: dict, language: str = "en") -> list[str]:
    """What the template deliberately left out, so the editor is not guessing."""
    notes: list[str] = []
    if language == "es" and (f["description"] or f["features"]):
        notes.append("The saved description and features are reproduced as recorded; a "
                     "template does not translate them. Edit the copy, or use AI generation "
                     "for Spanish.")
    if not f["price"] and channel != "event":
        notes.append("Price is not saved, so no price appears.")
    if not f["sqft"] and channel in ("listing-remark", "instagram", "facebook", "email", "website"):
        notes.append("Living area is not saved, so the copy makes no size claim.")
    if not f["features"] and channel in ("listing-remark", "facebook"):
        notes.append("No features are saved, so none are listed.")
    if channel == "email" and not contact.get("hasContact"):
        notes.append("The brand kit and agent profile have no usable phone or email, so the "
                     "sign-off has no contact line.")
    if channel == "sms" and not contact.get("hasContact"):
        notes.append("No contact details are saved; the reply call to action is generic.")
    if channel == "event":
        info = f["openHouse"]
        if info["ok"] and not info["hasTime"]:
            notes.append("The saved date has no time, so the announcement says the time is to "
                         "be confirmed.")
    return notes


# --------------------------------------------------------------------------- #
# language screening
# --------------------------------------------------------------------------- #

# Deterministic, review-level checks. These are not a fair-housing clearance --
# the AI path also runs `gateway.audit_copy` -- but they catch the common coded
# phrases the templates themselves must never produce and that an edit can.
_SCREEN_RULES: tuple[tuple[str, str, str], ...] = (
    (r"\b(for|perfect for|great for|ideal for) (young |retired )?(families|family|kids)\b",
     "familial status",
     "Describes the property as suited to families. Describe the home instead."),
    (r"\bfamily[- ]friendly\b", "familial status",
     "Suggests a preference about who should live there."),
    (r"\bno (kids|children)\b", "familial status",
     "Names a group the property excludes."),
    (r"\b(ideal|perfecto|perfecta|ideal para) (para )?(la )?familias?\b", "familial status",
     "Suggests the home suits a particular household type."),
    (r"\bfamilias?\b", "familial status",
     "Mentions families as the intended occupant."),
    (r"\bsafe (neighborhood|neighbourhood|area|street|community)\b", "race",
     "Coded language about who lives nearby."),
    (r"\bzona segura\b", "race", "Coded language about who lives nearby."),
    (r"\bexclusive\b", "coded language",
     "Commonly used as exclusionary coded language. Consider a factual alternative."),
    (r"\bexclusivo\b", "coded language",
     "Commonly used as exclusionary coded language. Consider a factual alternative."),
    (r"\bmaster (bedroom|suite)\b", "sex",
     "Use 'primary bedroom' or 'primary suite'."),
    (r"\bwalking distance\b", "handicap",
     "An accessibility claim; say 'near' with a measured distance only if known."),
    (r"\bintegrated\b", "race", "Coded language about neighbourhood composition."),
    (r"\bethnic\b", "national origin", "Refers to protected-class composition."),
    (r"\b(christian|catholic|jewish|muslim|church|synagogue|mosque)\b", "religion",
     "Religion is a protected class; do not describe places of worship as a selling point."),
    (r"\bseniors? only\b", "familial status", "Restricts occupancy by age."),
)


def screen_text(text: Any) -> list[dict]:
    """Coded-language scan for any copy, template or hand-edited."""
    if not isinstance(text, str) or not text.strip():
        return []
    issues: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for pattern, category, advice in _SCREEN_RULES:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        key = (category, match.group(0).lower())
        if key in seen:
            continue
        seen.add(key)
        start = max(0, match.start() - 30)
        excerpt = text[start:match.end() + 30].replace("\n", " ")
        issues.append({
            "level": "warn",
            "category": category,
            "phrase": match.group(0),
            "excerpt": excerpt.strip(),
            "message": advice,
        })
    return issues


def channel_limits(channel: str) -> dict:
    spec = CHANNELS.get(channel, {})
    return {"limit": spec.get("limit"), "label": spec.get("label")}


def validate_item(item: dict) -> dict:
    """Attach the deterministic checks any channel item must pass."""
    body = item.get("body") or ""
    channel = item.get("channel") or ""
    issues: list[dict] = list(item.get("issues") or [])
    limit = (CHANNELS.get(channel) or {}).get("limit")
    if not body.strip():
        if not any(i["level"] == "error" for i in issues):
            issues.append({"level": "error", "message": "Nothing was generated for this channel."})
    if limit and len(body) > limit:
        issues.append({"level": "warn",
                       "message": f"{len(body):,} characters — over the {limit:,}-character "
                                  f"{CHANNELS[channel]['label']} guideline."})
    issues.extend(screen_text(body))
    if item.get("headline"):
        issues.extend(screen_text(item["headline"]))
    return {
        "characterCount": len(body),
        "characterLimit": limit,
        "overLimit": bool(limit and len(body) > limit),
        "validation": {"ok": not any(i["level"] == "error" for i in issues),
                       "issues": issues},
    }


def announcement_preview(f: dict) -> dict:
    info = f["openHouse"]
    moment = info["moment"]
    return {
        "ok": info["ok"],
        "hasTime": info["hasTime"],
        "value": moment.isoformat(timespec="minutes") if moment else None,
        "label": ({"en": date_text(moment, "en"), "es": date_text(moment, "es")}
                  if moment else {"en": "", "es": ""}),
        "issues": info["issues"],
    }


# --------------------------------------------------------------------------- #
# facts audit
# --------------------------------------------------------------------------- #

def analyze_facts(prop: dict, *, portfolio: list | None = None,
                  brand: dict | None = None, agent: dict | None = None,
                  today: dt.date | None = None) -> dict:
    """What the record supports, what it is missing, and what to do next.

    Every sentence is derived from the record or from arithmetic over it. There
    are no market statistics here: the only comparison offered is against the
    other listings saved in this workspace, and it says so.
    """
    f = fact_profile(prop, today=today)
    contact = resolve_contact(brand, agent)
    verified: list[dict] = []
    missing: list[dict] = []
    warnings: list[dict] = []

    if f["address"]:
        verified.append({"label": "Street address", "value": f["address"],
                         "source": "saved property record"})
    if f["city"] or f["state"]:
        verified.append({"label": "City and state",
                         "value": ", ".join(p for p in (f["city"], f["state"]) if p),
                         "source": "saved property record"})
    if f["status"]:
        verified.append({"label": "Status", "value": f["status"],
                         "source": "saved property record"})
    if f["price"]:
        verified.append({"label": "List price", "value": f["priceText"],
                         "source": "saved property record"})
    for key, label in (("beds", "Bedrooms"), ("baths", "Bathrooms")):
        if f[key] is not None:
            verified.append({"label": label, "value": number_text(f[key]),
                             "source": "saved property record"})
    if f["sqft"]:
        verified.append({"label": "Living area", "value": f"{number_text(f['sqft'])} sq ft",
                         "source": "saved property record"})
    if f["pricePerSqft"]:
        verified.append({
            "label": "Price per square foot",
            "value": f"${f['pricePerSqft']:,.0f}",
            "source": "computed here",
            "note": "List price ÷ saved living area. Not an MLS figure and not a market "
                    "benchmark.",
        })
    if f["features"]:
        verified.append({"label": "Features", "value": "; ".join(f["features"][:8]),
                         "source": "saved property record"})
    if _photo_count(f):
        verified.append({"label": "Photos on file",
                         "value": f"{_photo_count(f)} local image{'s' if _photo_count(f) != 1 else ''}",
                         "source": "local media on this machine"})
    info = f["openHouse"]
    if info["ok"] and info["moment"]:
        verified.append({
            "label": "Open house",
            "value": info["moment"].strftime("%Y-%m-%d %H:%M") if info["hasTime"]
            else info["moment"].strftime("%Y-%m-%d"),
            "source": "saved property record",
            "note": "Time not saved." if not info["hasTime"] else None,
        })

    # missing facts -----------------------------------------------------------
    if not f["address"]:
        missing.append({"field": "address", "label": FIELD_LABELS["address"],
                        "why": FIELD_WHY["address"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["address"]]})
    for key in ("city", "state"):
        if not f[key]:
            missing.append({"field": key, "label": FIELD_LABELS[key], "why": FIELD_WHY[key],
                            "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS[key]]})
    for key in ("price", "beds", "baths", "sqft"):
        if f[key] is None:
            missing.append({"field": key, "label": FIELD_LABELS[key], "why": FIELD_WHY[key],
                            "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS[key]]})
    if not f["description"]:
        missing.append({"field": "description", "label": FIELD_LABELS["description"],
                        "why": FIELD_WHY["description"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["description"]]})
    if not f["features"]:
        missing.append({"field": "features", "label": FIELD_LABELS["features"],
                        "why": FIELD_WHY["features"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["features"]]})
    if not _photo_count(f):
        missing.append({"field": "photos", "label": FIELD_LABELS["photos"],
                        "why": FIELD_WHY["photos"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["photos"]]})
    if not info["ok"]:
        missing.append({"field": "openHouse", "label": FIELD_LABELS["openHouse"],
                        "why": FIELD_WHY["openHouse"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["openHouse"]]})
    if not contact["hasContact"]:
        missing.append({"field": "contact", "label": FIELD_LABELS["contact"],
                        "why": FIELD_WHY["contact"],
                        "blocks": [CHANNELS[c]["label"] for c in FIELD_BLOCKS["contact"]]})

    # warnings ---------------------------------------------------------------
    if not info["ok"]:
        warnings.extend({"level": i["level"], "message": i["message"]} for i in info["issues"])
    elif not info["hasTime"]:
        warnings.append({"level": "warn",
                         "message": "The open house date has no time; announcements will say "
                                    "the time is to be confirmed."})
    if f["price"] is not None and (f["price"] < 1000 or f["price"] > 100_000_000):
        warnings.append({"level": "warn",
                         "message": "The saved price is outside the range this tool expects "
                                    "for a home. Check the value before publishing."})
    if f["sqft"] is not None and (f["sqft"] < 100 or f["sqft"] > 30_000):
        warnings.append({"level": "warn",
                         "message": "The saved living area looks unusual. Check the value "
                                    "before copy quotes it."})
    for key in ("beds", "baths"):
        if f[key] is not None and f[key] > 20:
            warnings.append({"level": "warn",
                             "message": f"The saved {FIELD_LABELS[key]} count is very high. "
                                        "Check the value."})
    description_lower = f["description"].lower()
    feature_text = " ".join(f["features"]).lower()
    for keyword, label in (("pool", "pool"), ("garage", "garage"), ("fireplace", "fireplace")):
        if keyword in description_lower and keyword not in feature_text:
            warnings.append({"level": "info",
                             "message": f"The description mentions a {label}, but no {label} "
                                        "feature is recorded. Confirm it before copy repeats it."})

    # internal comparison ----------------------------------------------------
    comparisons: list[dict] = []
    comps = [p for p in (portfolio or []) if isinstance(p, dict) and p.get("id") != f["id"]]
    if f["pricePerSqft"]:
        same_city = [p for p in comps
                     if str(p.get("city") or "").strip().casefold() == f["city"].casefold()
                     and (p.get("city") or "").strip()
                     and _positive(p.get("price")) and _positive(p.get("sqft"))]
        values = [(_positive(p.get("price")) or 0) / (_positive(p.get("sqft")) or 1)
                  for p in same_city]
        if len(values) >= 3:
            median = statistics.median(values)
            delta = (f["pricePerSqft"] - median) / median * 100 if median else 0
            comparisons.append({
                "kind": "price-per-sqft",
                "sampleSize": len(values),
                "median": round(median, 2),
                "deltaPct": round(delta, 1),
                "message": f"At ${f['pricePerSqft']:,.0f}/sq ft this record is "
                           f"{abs(delta):.0f}% {'above' if delta >= 0 else 'below'} the median "
                           f"of {len(values)} other saved listings in {f['city']}. This compares "
                           "only records in this workspace; it is not a market statistic.",
            })
        else:
            comparisons.append({
                "kind": "insufficient",
                "sampleSize": len(values),
                "message": f"Not enough saved listings in {f['city'] or 'this city'} to compare "
                           f"price per square foot (3 needed; {len(values)} available).",
            })
    if not f["city"]:
        comparisons.append({"kind": "insufficient", "sampleSize": 0,
                            "message": "Add a city to enable any internal comparison."})

    # recommendations --------------------------------------------------------
    recommendations: list[dict] = []

    def recommend(title: str, detail: str, unblocks: list[str]) -> None:
        recommendations.append({"title": title, "detail": detail, "unblocks": unblocks})

    if f["sqft"] is None:
        recommend("Record the living area",
                  "No square footage is saved, so size claims and price per square foot are "
                  "blocked.", [CHANNELS[c]["label"] for c in FIELD_BLOCKS["sqft"]])
    if f["price"] is None:
        recommend("Record the list price",
                  "Every pricing channel currently omits a price because none is saved.",
                  [CHANNELS[c]["label"] for c in FIELD_BLOCKS["price"]])
    if f["beds"] is None or f["baths"] is None:
        recommend("Confirm the bedroom and bathroom counts",
                  "Copy only states a count that is saved; missing counts leave the spec line "
                  "incomplete.", [CHANNELS[c]["label"] for c in FIELD_BLOCKS["beds"]])
    if not _photo_count(f):
        recommend("Upload photos",
                  "The website and social previews show a placeholder until at least one photo "
                  "is uploaded.", [CHANNELS[c]["label"] for c in FIELD_BLOCKS["photos"]])
    if not f["description"]:
        recommend("Write a description",
                  "Without a description the remark and website copy fall back to facts only.",
                  [CHANNELS[c]["label"] for c in FIELD_BLOCKS["description"]])
    if not f["features"]:
        recommend("Record the property's features",
                  "Features are the only source for the feature line; nothing is inferred from "
                  "photos.", [CHANNELS[c]["label"] for c in FIELD_BLOCKS["features"]])
    if not contact["hasContact"]:
        recommend("Add contact details to the brand kit",
                  "Calls to action cannot say who to contact until a phone or email is saved.",
                  [CHANNELS[c]["label"] for c in FIELD_BLOCKS["contact"]])
    if not info["ok"] or not info["hasTime"]:
        recommend("Set a complete open house date and time",
                  "Announcements need a readable future date; the time is optional but "
                  "recommended.", [CHANNELS["event"]["label"]])
    if not f["address"]:
        recommend("Add the street address",
                  "Location wording is omitted everywhere until an address is saved.",
                  [CHANNELS[c]["label"] for c in FIELD_BLOCKS["address"]])

    # channel readiness ------------------------------------------------------
    readiness: dict[str, dict] = {}
    for key, spec in CHANNELS.items():
        blockers: list[str] = []
        if key == "event" and not info["ok"]:
            blockers.append("a readable, future open house date")
        if not has_copy_facts(f) and key != "event":
            blockers.append("at least one of price, beds, baths, living area, description or features")
        if key == "website" and not _photo_count(f):
            blockers.append("a photo for the hero")  # a warning, not a hard block
        readiness[key] = {
            "label": spec["label"],
            "ready": not blockers or (key == "website" and blockers == ["a photo for the hero"]),
            "warnings": blockers,
        }

    return {
        "propertyId": f["id"],
        "profile": {
            "address": f["address"], "city": f["city"], "state": f["state"],
            "status": f["status"], "price": f["price"], "priceText": f["priceText"],
            "beds": f["beds"], "baths": f["baths"], "sqft": f["sqft"],
            "pricePerSqft": f["pricePerSqft"], "photos": _photo_count(f),
            "isDemo": f["isDemo"],
        },
        "verified": verified,
        "missing": missing,
        "warnings": warnings,
        "recommendations": recommendations[:6],
        "comparisons": comparisons,
        "channels": readiness,
        "announcement": announcement_preview(f),
        "hasCopyFacts": has_copy_facts(f),
    }


# --------------------------------------------------------------------------- #
# AI prompt
# --------------------------------------------------------------------------- #

AI_SYSTEM = """You write marketing copy for exactly one channel for a real-estate agent \
using a local marketing tool.

Rules, all mandatory:
- Use ONLY the facts in the supplied record. Never invent square footage, bedrooms, bathrooms, \
schools, distances, renovations, views, dates, prices, awards or agent history.
- Never state or imply anything about race, colour, religion, sex, handicap, familial status or \
national origin, and never use coded substitutes (safe neighbourhood, exclusive, family-friendly, \
perfect for young families, integrated, master bedroom, walking distance).
- Describe the property, not the neighbours or future occupants.
- Do not promise investment returns, appreciation or a quick sale.
- Do not add contact details that are not supplied, and do not invent a brokerage.
- If a fact is missing, leave it out rather than filling the gap. Never use placeholder text.
- Write in the requested language only. Return only the channel copy, with no heading, no \
explanation and no markdown code fence.
"""


def ai_user_prompt(channel: str, language: str, prop: dict, f: dict,
                   contact: dict) -> str:
    facts = {
        "address": f["address"] or None,
        "city": f["city"] or None,
        "state": f["state"] or None,
        "status": f["status"] or None,
        "list_price": f["price"],
        "bedrooms": f["beds"],
        "bathrooms": f["baths"],
        "living_area_sqft": f["sqft"],
        "saved_description": f["description"] or None,
        "features": f["features"],
        "photo_count": _photo_count(f),
        "open_house": (f["openHouse"]["moment"].isoformat(timespec="minutes")
                       if f["openHouse"]["ok"] and f["openHouse"]["moment"] else None),
        "contact_name": contact.get("name") or None,
        "brokerage": contact.get("brokerage") or None,
        "contact_phone": contact["phone"] if contact.get("phoneOk") else None,
        "contact_email": contact["email"] if contact.get("emailOk") else None,
    }
    spec = CHANNELS[channel]
    return (
        f"Channel: {spec['label']}\n"
        f"Language: {LANGUAGES[language]}\n"
        f"Format: {spec['format']}\n"
        f"Length guideline: at most {spec['limit']} characters.\n\n"
        f"Property facts (JSON). null means not recorded; treat it as unknown, never as zero:\n"
        f"{json.dumps(facts, ensure_ascii=False, indent=1)}\n\n"
        "Write only the copy for this channel. Translate the saved description and "
        "features into the requested language; keep proper nouns (place names, street "
        "names) as recorded."
    )
