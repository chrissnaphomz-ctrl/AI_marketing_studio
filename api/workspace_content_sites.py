"""Standalone property and agent websites with three fixed themes.

The output is a single self-contained HTML document: no scripts, no remote
assets, no forms. It is designed to be previewed in a sandboxed iframe and
downloaded as a file, and those two uses are why the document carries its own
Content-Security-Policy meta tag and uses only local `/media/...` images.

Every string that came from a user-editable record is escaped. Colours are
validated as hex and fonts are mapped onto three local stacks, because both are
interpolated into CSS where escaping does not apply.
"""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path

from . import config
from .workspace_content_copy import (
    date_text,
    fact_profile,
    number_text,
    resolve_contact,
    safe_media_url,
    time_text,
)

THEMES = {
    "editorial": {
        "label": "Editorial",
        "blurb": "Serif headlines, generous margins, a written-property feel.",
    },
    "gallery": {
        "label": "Gallery",
        "blurb": "A large photograph first; quiet, dark framing around it.",
    },
    "modern": {
        "label": "Modern",
        "blurb": "Colour-led blocks and a strong fact grid.",
    },
}

HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

_SERIF = "Georgia,'Iowan Old Style','Times New Roman',serif"
_SANS = "ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _colour(value, fallback: str) -> str:
    return value if isinstance(value, str) and HEX_RE.match(value.strip()) else fallback


def _font(value) -> str:
    """A brand kit's requested font -> one of two local stacks.

    Arbitrary font names cannot be fetched (no remote assets are allowed), and a
    raw string interpolated into CSS could break out of the declaration, so the
    mapping is a closed set.
    """
    text = (value or "").lower() if isinstance(value, str) else ""
    if any(token in text for token in ("georgia", "serif", "times", "garamond", "playfair", "merriweather")):
        return _SERIF
    return _SANS


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _money(value) -> str:
    return f"${value:,.0f}" if isinstance(value, (int, float)) and value > 0 else ""


_CHROME = {
    "en": {
        "skip": "Skip to content",
        "about": "About this property",
        "facts": "Property facts",
        "gallery": "Photographs",
        "contact": "Contact",
        "more": "Other listings",
        "beds": "Bedrooms",
        "baths": "Bathrooms",
        "sqft": "Living area",
        "price": "List price",
        "pps": "Price / sq ft",
        "status": "Status",
        "notRecorded": "Not recorded",
        "offered": "Offered at",
        "soldFor": "Sold for",
        "pendingAt": "Sale pending at",
        "open": "Open house",
        "openTimeTbc": "time to confirm",
        "photos": "photos",
        "photo": "photo",
        "noPhotos": "No photographs have been added yet.",
        "draft": "Draft preview",
        "draftNote": "Before publishing, confirm the facts, the rights to every photograph and "
                     "your brokerage's required disclosures.",
        "fine": "This page is provided for marketing review. Details are taken from a saved "
                "record and may change. Confirm current availability, price and measurements "
                "before relying on them.",
        "sample": "Sample property — fictional data for demonstration.",
        "edited": "Edited image",
        "galleryOf": "Photograph {n} of",
        "agentSite": "Listings",
        "noListings": "No other listings are saved yet.",
        "call": "Call",
        "email": "Email",
        "viewListing": "View this listing",
        "taglineFallback": "Real estate representation",
        "sold": "Sold",
        "available": "Available",
    },
    "es": {
        "skip": "Ir al contenido",
        "about": "Sobre esta propiedad",
        "facts": "Datos de la propiedad",
        "gallery": "Fotografías",
        "contact": "Contacto",
        "more": "Otras propiedades",
        "beds": "Recámaras",
        "baths": "Baños",
        "sqft": "Superficie",
        "price": "Precio",
        "pps": "Precio / pie²",
        "status": "Estatus",
        "notRecorded": "Sin registrar",
        "offered": "Precio de venta",
        "soldFor": "Vendida por",
        "pendingAt": "Venta pendiente por",
        "open": "Casa abierta",
        "openTimeTbc": "hora por confirmar",
        "photos": "fotos",
        "photo": "foto",
        "noPhotos": "Todavía no se agregaron fotografías.",
        "draft": "Vista previa del borrador",
        "draftNote": "Antes de publicar, confirma los datos, los derechos de cada fotografía y "
                     "los avisos requeridos por tu corretaje.",
        "fine": "Esta página es para revisión de mercadotecnia. Los datos provienen de un "
                "registro guardado y pueden cambiar. Confirma disponibilidad, precio y medidas "
                "antes de usarlos.",
        "sample": "Propiedad de muestra: datos ficticios para demostración.",
        "edited": "Imagen editada",
        "galleryOf": "Fotografía {n} de",
        "agentSite": "Propiedades",
        "noListings": "Aún no hay otras propiedades guardadas.",
        "call": "Llamar",
        "email": "Correo",
        "viewListing": "Ver esta propiedad",
        "taglineFallback": "Representación inmobiliaria",
        "sold": "Vendida",
        "available": "Disponible",
    },
}


def _brand(raw) -> dict:
    brand = raw if isinstance(raw, dict) else {}

    def text(key, limit=200):
        value = brand.get(key)
        return value.strip()[:limit] if isinstance(value, str) and value.strip() else ""

    return {
        "name": text("name", 120),
        "direction": text("direction", 60),
        "primary": _colour(brand.get("primary"), "#1f3d33"),
        "secondary": _colour(brand.get("secondary"), "#c9b48f"),
        "accent": _colour(brand.get("accent"), "#316650"),
        "heading": _font(brand.get("headingFont")),
        "body": _font(brand.get("bodyFont")),
        "tagline": text("tagline", 200),
        "tone": text("tone", 300),
        "agentName": text("agentName", 120),
        "brokerage": text("brokerage", 160),
        "email": text("email", 160),
        "phone": text("phone", 60),
        "logo": safe_media_url(brand.get("logoUrl")),
        "headshot": safe_media_url(brand.get("headshotUrl")),
    }


def _photo_list(prop: dict) -> list[dict]:
    photos = prop.get("photos") if isinstance(prop.get("photos"), list) else []
    out = []
    for photo in photos:
        if not isinstance(photo, dict):
            continue
        url = safe_media_url(photo.get("url")) or safe_media_url(photo.get("originalUrl"))
        if not url:
            continue
        out.append({
            "url": url,
            "disclosure": (photo.get("disclosure") or "").strip()[:300] or None,
            "edited": bool(photo.get("editedUrl")),
        })
    return out


def _photo_file(url: str) -> Path | None:
    """A `/media/...` URL -> the file it serves, refusing anything outside DATA_DIR."""
    if not url.startswith("/media/"):
        return None
    root = config.DATA_DIR.resolve()
    try:
        path = (root / url[len("/media/"):]).resolve()
    except (OSError, ValueError):
        return None
    if root != path and root not in path.parents:
        return None
    return path


def _data_uri(url: str, limit: int = 2_500_000) -> str | None:
    path = _photo_file(url)
    if path is None or not path.is_file():
        return None
    try:
        blob = path.read_bytes()
    except OSError:
        return None
    if not blob or len(blob) > limit:
        return None
    suffix = path.suffix.lower()
    mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
            ".svg": "image/svg+xml"}.get(suffix, "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"


def _theme_css(theme: str, b: dict, language: str) -> str:
    primary, secondary, accent = b["primary"], b["secondary"], b["accent"]
    base = f"""
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
:root{{color-scheme:light;--ink:#1c1e1b;--muted:#5c625b;--line:#dcdcd4;--paper:#fff;--wash:#f5f4ef;
  --primary:{primary};--secondary:{secondary};--accent:{accent};--serif:{_SERIF};--sans:{_SANS}}}
body{{margin:0;background:var(--wash);color:var(--ink);font:16px/1.65 {b['body']}}}
img{{max-width:100%;display:block;height:auto}}
a{{color:var(--accent);text-underline-offset:4px}}
a:focus-visible,button:focus-visible{{outline:3px solid var(--accent);outline-offset:4px}}
p,h1,h2,h3{{margin:0;max-width:66ch;color:var(--muted)}}
h1,h2,h3{{color:var(--ink);text-wrap:balance}}
h1{{font:400 clamp(34px,5vw,60px)/1.06 var(--head);letter-spacing:-.03em}}
h2{{font:400 clamp(24px,3vw,34px)/1.18 var(--head);letter-spacing:-.02em}}
h3{{font:600 17px/1.4 {b['body']}}}
.wrap{{max-width:1120px;margin:auto;padding:0 max(20px,env(safe-area-inset-left,0px)) 0 max(20px,env(safe-area-inset-right,0px))}}
.skip{{position:absolute;left:16px;top:-80px;background:var(--paper);color:var(--ink);padding:12px;z-index:5}}
.skip:focus{{top:12px}}
.draft{{background:var(--secondary);color:#231f17;font:600 12px/1.5 var(--sans);padding:9px 0}}
.draft span{{display:block;font-weight:400}}
.eyebrow{{font:700 11px/1.4 var(--sans);letter-spacing:.16em;text-transform:uppercase;color:var(--accent)}}
.fine{{font:12px/1.6 var(--sans);color:var(--muted)}}
.fact-grid{{display:grid;gap:1px;background:var(--line);border:1px solid var(--line);margin:0}}
.fact{{background:var(--paper);padding:16px 18px}}
.fact dt{{font:600 11px/1.4 var(--sans);letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}}
.fact dd{{margin:4px 0 0;color:var(--ink);font:400 19px/1.3 var(--head);font-variant-numeric:tabular-nums}}
.chips{{display:flex;flex-wrap:wrap;gap:8px;list-style:none;margin:0;padding:0}}
.chips li{{border:1px solid var(--line);background:var(--paper);padding:5px 10px;font:13px/1.4 var(--sans)}}
.gallery{{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));list-style:none;margin:0;padding:0}}
.gallery figure{{margin:0;background:var(--paper);border:1px solid var(--line)}}
.gallery img{{width:100%;aspect-ratio:4/3;object-fit:cover;background:var(--wash)}}
.gallery figcaption{{padding:8px 10px}}
.contact{{background:var(--paper);border:1px solid var(--line);padding:26px;display:grid;gap:14px}}
.contact a.button{{justify-self:start}}
.button{{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:10px 20px;
  background:var(--accent);color:#fff;text-decoration:none;font:600 14px/1.3 var(--sans)}}
.button.secondary{{background:transparent;color:var(--accent);border:1px solid var(--accent)}}
.mono{{display:grid;place-items:center;background:var(--wash);color:var(--accent);
  font:400 40px/1 var(--head);width:64px;height:64px;border:1px solid var(--line)}}
.disclosure{{font:11px/1.5 var(--sans);color:#6b5a2e;background:#fbf3d9;padding:2px 6px;display:inline-block}}
header{{background:var(--paper);border-bottom:1px solid var(--line)}}
.brandline{{display:flex;align-items:center;gap:14px;padding:18px 0;flex-wrap:wrap}}
.brandline img{{width:38px;height:38px;object-fit:contain}}
.brandline strong{{font:600 15px/1.3 var(--sans);color:var(--ink)}}
.brandline small{{display:block;font:400 12px/1.4 var(--sans);color:var(--muted)}}
nav{{margin-left:auto;display:flex;gap:18px;flex-wrap:wrap;font:13px/1.4 var(--sans)}}
nav a{{color:var(--muted);text-decoration:none}}
section{{padding:44px 0}}
footer{{border-top:1px solid var(--line);background:var(--paper);padding:26px 0;margin-top:20px}}
.card-grid{{display:grid;gap:18px;grid-template-columns:repeat(auto-fill,minmax(min(260px,100%),1fr))}}
.card{{background:var(--paper);border:1px solid var(--line);display:grid;align-content:start}}
.card img{{width:100%;aspect-ratio:3/2;object-fit:cover;background:var(--wash)}}
.card .body{{padding:14px 16px;display:grid;gap:6px}}
.card .price{{font:400 20px/1.3 var(--head);color:var(--ink);font-variant-numeric:tabular-nums}}
.card .specs{{font:12px/1.5 var(--sans);color:var(--muted)}}
.stack{{display:grid;gap:18px}}
.two{{display:grid;gap:28px;grid-template-columns:minmax(0,1fr) minmax(0,1fr);align-items:start}}
.open-badge{{display:inline-flex;gap:8px;align-items:baseline;background:var(--paper);border:1px solid var(--accent);
  padding:8px 12px;font:600 13px/1.4 var(--sans);color:var(--ink)}}
@media(max-width:760px){{.two{{grid-template-columns:1fr}}nav{{margin-left:0}}}}
"""
    if theme == "gallery":
        return base + f"""
:root{{--head:{_SANS};--ink:#101413;--wash:#0e1412;--paper:#16201c;--line:#2b3a34;--muted:#a9bbb3;
  --primary:{primary};--accent:{secondary}}}
body{{background:var(--wash);color:#eef3f0}}
h1,h2,h3{{font-family:{_SANS}}}
header{{background:transparent;border-bottom-color:var(--line)}}
.brandline strong{{color:#fff}}
section{{padding:52px 0}}
.hero{{position:relative;display:grid;gap:0;margin:0}}
.hero img{{width:100%;aspect-ratio:16/9;object-fit:cover;filter:saturate(.98)}}
.hero .plate{{background:linear-gradient(180deg,rgba(9,14,12,0) 0%,rgba(9,14,12,.86) 78%);
  padding:34px 0 26px;margin-top:-120px;position:relative}}
.hero h1{{max-width:20ch;color:#fff}}
h2,h3{{color:#eef3f0}}
.fact-grid{{grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr))}}
p,.fine,dd,dt{{color:var(--muted)}}
.fact{{background:var(--paper)}}.fact dd{{color:#fff}}
.chips li{{background:var(--paper);border-color:var(--line);color:#e8efeb}}
.gallery figure,.card{{background:var(--paper);border-color:var(--line)}}
.card .price,.card h3{{color:#fff}}
footer{{background:transparent}}
.draft{{background:var(--secondary);color:#12100b}}
.open-badge{{background:var(--paper);border-color:var(--secondary);color:#eef3f0}}
"""
    if theme == "modern":
        return base + f"""
:root{{--head:{_SANS}}}
.hero{{background:var(--primary);color:#fff;padding:0;overflow:hidden}}
.hero .inner{{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:0;align-items:stretch}}
.hero .copy{{padding:52px 0 52px 0;display:grid;gap:18px;align-content:center}}
.hero h1,.hero p{{color:#fff}}
.hero p{{opacity:.86}}
.hero .shot{{min-height:320px;position:relative}}
.hero .shot img{{width:100%;height:100%;object-fit:cover;position:absolute;inset:0}}
.hero .eyebrow{{color:var(--secondary)}}
.fact-grid{{border:0;background:var(--line)}}
.fact{{background:var(--paper)}}
.fact dd{{color:var(--primary)}}
h2{{letter-spacing:-.025em}}
section{{padding:40px 0}}
@media(max-width:760px){{.hero .inner{{grid-template-columns:1fr}}.hero .copy{{padding:32px 0}}.hero .shot{{min-height:230px}}}}
"""
    return base


def _facts_items(f: dict, c: dict, contact: dict, language: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    if f["price"]:
        items.append((c["price"], f["priceText"]))
    if f["beds"] is not None:
        items.append((c["beds"], number_text(f["beds"])))
    if f["baths"] is not None:
        items.append((c["baths"], number_text(f["baths"])))
    if f["sqft"]:
        items.append((c["sqft"], f"{number_text(f['sqft'])} sq ft"))
    if f["pricePerSqft"]:
        items.append((c["pps"], f"${f['pricePerSqft']:,.0f}"))
    if f["status"]:
        items.append((c["status"], f["status"]))
    return items


def _open_house_markup(f: dict, c: dict, language: str) -> str:
    info = f["openHouse"]
    if not info["ok"] or info["moment"] is None:
        return ""
    moment = info["moment"]
    when = date_text(moment, language)
    if info["hasTime"]:
        when = f"{when} · {time_text(moment, language)}"
    else:
        when = f"{when} · {c['openTimeTbc']}"
    return (f'<p class="open-badge"><span aria-hidden="true">■</span>'
            f'<span>{_esc(c["open"])}: {_esc(when)}</span></p>')


def _contact_markup(contact: dict, c: dict, *, button: bool = True) -> str:
    links = []
    if contact["emailOk"] and contact["email"]:
        links.append(f'<a class="button" href="mailto:{_esc(contact["email"])}">{_esc(c["email"])}</a>')
    if contact["phoneOk"] and contact["phone"]:
        links.append(f'<a class="button secondary" href="tel:{_esc(contact["phoneHref"])}">'
                     f'{_esc(c["call"] + " " + contact["phone"])}</a>')
    if not links:
        return '<p class="fine">Contact details are not saved yet.</p>'
    return f'<div class="actions" style="display:flex;gap:10px;flex-wrap:wrap">{"".join(links)}</div>'


def _gallery_markup(photos: list[dict], c: dict, *, address: str, limit: int = 8) -> str:
    if not photos:
        return f'<p class="fine">{_esc(c["noPhotos"])}</p>'
    figures = []
    for index, photo in enumerate(photos[:limit], 1):
        caption = f'{c["galleryOf"].format(n=index)} {len(photos)}'
        disclosure = (f'<span class="disclosure">{_esc(photo["disclosure"])}</span>'
                      if photo.get("disclosure") else "")
        alt = f'{address} — photograph {index}' if address else f'Photograph {index}'
        figures.append(
            f'<figure><img src="{_esc(photo["url"])}" alt="{_esc(alt)}" loading="lazy" '
            f'width="800" height="600"><figcaption class="fine">{_esc(caption)} '
            f'{disclosure}</figcaption></figure>'
        )
    return f'<ul class="gallery">{"".join(figures)}</ul>'


def _specs_line(f: dict, language: str) -> str:
    parts = []
    if f["beds"] is not None:
        parts.append(f'{number_text(f["beds"])} {"bd" if language == "en" else "rec"}')
    if f["baths"] is not None:
        parts.append(f'{number_text(f["baths"])} {"ba" if language == "en" else "baños"}')
    if f["sqft"]:
        parts.append(f'{number_text(f["sqft"])} {"sq ft" if language == "en" else "pies²"}')
    return " · ".join(parts)


def _status_chip(f: dict, c: dict) -> str:
    status = (f["status"] or "").strip()
    if not status:
        return ""
    return f'<span class="chips" style="display:inline-flex"><li>{_esc(status)}</li></span>'


def _headline(f: dict, copy: dict, language: str) -> str:
    headline = (copy.get("headline") or "").strip()
    if headline:
        return headline[:140]
    address = f["address"]
    if address:
        return address
    if f["city"]:
        return f["city"]
    return "Property" if language == "en" else "Propiedad"


def _intro(f: dict, copy: dict, language: str) -> str:
    intro = " ".join((copy.get("intro") or "").split())
    if intro:
        return intro[:900]
    parts = []
    if f["price"]:
        parts.append(f'{f["priceText"]}.')
    specs = _specs_line(f, language)
    if specs:
        parts.append(specs + ".")
    return " ".join(parts)


def _description_blocks(f: dict, copy: dict, language: str) -> list[str]:
    about = " ".join((copy.get("about") or "").split())
    if about:
        return [about[:1200]]
    text = f["description"]
    if not text:
        return []
    blocks = [block.strip() for block in re.split(r"\n{2,}", text) if block.strip()]
    return [block[:900] for block in blocks[:6]]


def _agent_header(b: dict, contact: dict, c: dict, language: str) -> str:
    name = contact.get("name") or b.get("agentName") or ""
    brokerage = contact.get("brokerage") or b.get("brokerage") or ""
    monogram = "".join(part[0] for part in name.split()[:2]).upper() or "—"
    mark = (f'<img src="{_esc(b["logo"])}" alt="" width="38" height="38">'
            if b.get("logo") else f'<span class="mono" aria-hidden="true">{_esc(monogram)}</span>')
    return f'''<div class="brandline">{mark}<div><strong>{_esc(name or brokerage or "Real estate")}</strong>
{"<small>" + _esc(brokerage) + "</small>" if brokerage and name else ""}</div></div>'''


def _nav(c: dict, *, has_gallery: bool, has_more: bool, has_contact: bool) -> str:
    links = ['<a href="#facts">' + _esc(c["facts"]) + "</a>"]
    if has_gallery:
        links.append('<a href="#gallery">' + _esc(c["gallery"]) + "</a>")
    if has_more:
        links.append('<a href="#more">' + _esc(c["more"]) + "</a>")
    if has_contact:
        links.append('<a href="#contact">' + _esc(c["contact"]) + "</a>")
    return '<nav aria-label="Page sections">' + "".join(links) + "</nav>"


def _document(*, title: str, description: str, theme: str, b: dict, language: str,
              body: str) -> str:
    css = _theme_css(theme, b, language)
    return f'''<!doctype html><html lang="{_esc(language)}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors *">
<meta name="robots" content="noindex">
<title>{_esc(title)}</title><meta name="description" content="{_esc(description)}">
<style>:root{{--head:{b['heading']}}}{css}</style></head><body>{body}</body></html>'''


def _draft_bar(f: dict, c: dict) -> str:
    extra = f"<span>{_esc(c['sample'])}</span>" if f.get("isDemo") else ""
    return (f'<div class="draft"><div class="wrap"><strong>{_esc(c["draft"])}</strong>'
            f" — {_esc(c['draftNote'])}{extra}</div></div>")


def render_property_site(*, prop: dict, brand: dict, agent: dict, theme: str,
                         language: str, copy: dict | None = None) -> dict:
    """One property. Returns {html, warnings}."""
    theme = theme if theme in THEMES else "editorial"
    language = language if language in _CHROME else "en"
    c = _CHROME[language]
    b = _brand(brand)
    contact = resolve_contact(brand, agent)
    f = fact_profile(prop)
    photos = _photo_list(prop)
    warnings: list[str] = []

    if not f["address"]:
        warnings.append("No street address is saved; the page title falls back to the city.")
    if not photos:
        warnings.append("No local photos are attached, so the hero shows a colour block "
                        "instead of an image.")
    headline = _headline(f, copy or {}, language)
    intro = _intro(f, copy or {}, language)
    facts = _facts_items(f, c, contact, language)
    description = _description_blocks(f, copy or {}, language)
    features = [item for item in f["features"] if isinstance(item, str)][:12]
    open_markup = _open_house_markup(f, c, language)

    hero_image = ""
    if photos:
        first = photos[0]
        hero_image = (f'<img src="{_esc(first["url"])}" alt="{_esc(headline)}" '
                      'width="1200" height="675">')
    else:
        initials = "".join(part[0] for part in (f["city"] or headline).split()[:2]).upper()
        hero_image = (f'<div style="display:grid;place-items:center;aspect-ratio:16/9;'
                      f'background:var(--primary);color:#fff;font:400 64px/1 var(--head)">'
                      f'{_esc(initials or "·")}<span class="fine" style="color:#fff;'
                      f'opacity:.75;font-size:13px">No photograph</span></div>')

    fact_markup = "".join(
        f'<div class="fact"><dt>{_esc(label)}</dt><dd>{_esc(value)}</dd></div>'
        for label, value in facts
    ) or f'<div class="fact"><dt>{_esc(c["facts"])}</dt><dd>{_esc(c["notRecorded"])}</dd></div>'

    features_markup = (f'<ul class="chips">{"".join(f"<li>{_esc(x)}</li>" for x in features)}</ul>'
                       if features else "")
    description_markup = "".join(f"<p>{_esc(block)}</p>" for block in description)
    about_block = (f'<section id="about" class="wrap"><div class="stack"><div class="eyebrow">'
                   f'{_esc(c["about"])}</div>{description_markup or f"<p>{_esc(intro)}</p>"}'
                   f'{features_markup}</div></section>')
    gallery_block = (f'<section id="gallery" class="wrap"><div class="stack">'
                     f'<div class="eyebrow">{_esc(c["gallery"])}</div>'
                     f'{_gallery_markup(photos, c, address=f["address"])}</div></section>')

    contact_name = contact.get("name") or b.get("agentName") or ""
    brokerage = contact.get("brokerage") or b.get("brokerage") or ""
    contact_block = f'''<section id="contact" class="wrap"><div class="contact">
<div class="eyebrow">{_esc(c["contact"])}</div>
<h2>{_esc(contact_name or (b.get("tagline") or c["contact"]))}</h2>
{"<p>" + _esc(brokerage) + "</p>" if brokerage else ""}
{_contact_markup(contact, c)}
<p class="fine">{_esc(c["fine"])}</p></div></section>'''

    if theme == "gallery":
        hero = f'<div class="hero">{hero_image}<div class="wrap plate"><div class="stack">' \
               f'<div class="eyebrow">{_esc(b.get("tagline") or c["taglineFallback"])}</div>' \
               f'<h1>{_esc(headline)}</h1><p>{_esc(intro)}</p>{open_markup}</div></div></div>'
        body = (f'{_draft_bar(f, c)}<header><div class="wrap">{_agent_header(b, contact, c, language)}</div></header>'
                f'<main id="main">{hero}'
                f'<section id="facts" class="wrap"><div class="fact-grid">{fact_markup}</div></section>'
                f'{about_block}{gallery_block}{contact_block}</main>'
                f'<footer><div class="wrap"><p class="fine">{_esc(f["address"])}</p></div></footer>')
    elif theme == "modern":
        hero = f'''<div class="hero"><div class="wrap"><div class="inner">
<div class="copy"><div class="stack"><div class="eyebrow">{_esc(b.get("tagline") or c["taglineFallback"])}</div>
<h1>{_esc(headline)}</h1><p>{_esc(intro)}</p>{open_markup}</div></div>
<div class="shot">{hero_image}</div></div></div></div>'''
        body = (f'{_draft_bar(f, c)}<header><div class="wrap">{_agent_header(b, contact, c, language)}</div></header>'
                f'<main id="main">{hero}'
                f'<section id="facts" class="wrap"><div class="fact-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(160px,100%),1fr))">{fact_markup}</div></section>'
                f'{about_block}{gallery_block}{contact_block}</main>'
                f'<footer><div class="wrap"><p class="fine">{_esc(f["address"])}</p></div></footer>')
    else:
        hero = f'''<div class="wrap"><div class="two" style="padding:44px 0">
<div class="stack"><div class="eyebrow">{_esc(b.get("tagline") or c["taglineFallback"])}</div>
<h1>{_esc(headline)}</h1><p>{_esc(intro)}</p>{open_markup}
{"<div class='stack'>" + _contact_markup(contact, c) + "</div>" if contact.get("hasContact") else ""}</div>
<figure style="margin:0;border:1px solid var(--line);background:var(--paper)">{hero_image}</figure>
</div></div>'''
        body = (f'{_draft_bar(f, c)}<header><div class="wrap"><div style="padding-bottom:0">'
                f'{_agent_header(b, contact, c, language)}</div>'
                f'<div style="padding:0 0 16px">{_nav(c, has_gallery=bool(photos), has_more=False, has_contact=True)}</div>'
                f'</div></header><main id="main">{hero}'
                f'<section id="facts" class="wrap"><div class="fact-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr))">{fact_markup}</div></section>'
                f'{about_block}{gallery_block}{contact_block}</main>'
                f'<footer><div class="wrap"><p class="fine">{_esc(f["address"])}</p></div></footer>')

    title = headline
    description = intro or (f["address"] or "")
    return {
        "html": _document(title=title, description=description, theme=theme, b=b,
                          language=language, body=body),
        "warnings": warnings,
        "photos": len(photos),
    }


def render_agent_site(*, prop: dict, properties: list, brand: dict, agent: dict,
                      theme: str, language: str, copy: dict | None = None) -> dict:
    """The agent's site: the featured property plus every other saved listing."""
    theme = theme if theme in THEMES else "editorial"
    language = language if language in _CHROME else "en"
    c = _CHROME[language]
    b = _brand(brand)
    contact = resolve_contact(brand, agent)
    f = fact_profile(prop)
    copy = copy or {}
    warnings: list[str] = []

    name = contact.get("name") or b.get("agentName") or ""
    brokerage = contact.get("brokerage") or b.get("brokerage") or ""
    tagline = (copy.get("headline") or "").strip() or b.get("tagline") or c["taglineFallback"]
    intro = " ".join((copy.get("intro") or "").split()) or ""
    about = " ".join((copy.get("about") or "").split()) or ""

    cards: list[str] = []
    others = [p for p in properties if isinstance(p, dict) and p.get("id") != f["id"]]
    for item in others[:9]:
        pf = fact_profile(item)
        if not (pf["address"] or pf["city"]):
            continue
        photos = _photo_list(item)
        image = (f'<img src="{_esc(photos[0]["url"])}" alt="{_esc(pf["address"] or pf["city"])}" '
                 'loading="lazy" width="600" height="400">'
                 if photos else '<div style="aspect-ratio:3/2;background:var(--wash);'
                                'display:grid;place-items:center;font:12px var(--sans);color:var(--muted)">'
                                'No photograph</div>')
        price = f'<span class="price">{_esc(pf["priceText"])}</span>' if pf["price"] else \
            f'<span class="price">{_esc(c["notRecorded"])}</span>'
        specs = _specs_line(pf, language)
        cards.append(
            f'<article class="card">{image}<div class="body">{price}'
            f'<h3>{_esc(pf["address"] or pf["city"])}</h3>'
            f'<p class="specs">{_esc(", ".join(x for x in (pf["city"], pf["state"]) if x))}</p>'
            f'{f"<p class=specs>{_esc(specs)}</p>" if specs else ""}'
            f'{f"<span class=disclosure>{_esc(pf["status"])}</span>" if pf["status"] else ""}'
            '</div></article>'
        )
    if not cards:
        warnings.append("No other saved listings, so the agent site's listings section is empty.")

    hero_photo = _photo_list(prop)
    hero_image = (f'<img src="{_esc(hero_photo[0]["url"])}" alt="{_esc(f["address"] or name)}" '
                  'width="1200" height="675">'
                  if hero_photo else
                  '<div style="aspect-ratio:16/9;background:var(--primary);display:grid;'
                  'place-items:center;color:#fff;font:400 56px/1 var(--head)">'
                  f'{_esc("".join(p[0] for p in name.split()[:2]).upper() or "·")}</div>')

    if b.get("headshot"):
        headshot = (f'<img src="{_esc(b["headshot"])}" alt="{_esc(name)}" width="96" height="96" '
                    'style="border-radius:50%;object-fit:cover;width:96px;height:96px">')
    else:
        initials_mark = "".join(part[0] for part in name.split()[:2]).upper() or "·"
        headshot = f'<span class="mono" aria-hidden="true">{_esc(initials_mark)}</span>'
    eyebrow = "" if tagline == (b.get("tagline") or "") else (b.get("tagline") or "")
    featured_specs = _specs_line(f, language)
    featured = f'''<section id="featured" class="wrap"><div class="stack">
<div class="eyebrow">{_esc(c["viewListing"])}</div>
<div class="card" style="max-width:720px">{hero_image}<div class="body">
{f'<span class="price">{_esc(f["priceText"])}</span>' if f["price"] else ""}
<h3>{_esc(f["address"] or f["city"])}</h3>
{f'<p class="specs">{_esc(featured_specs)}</p>' if featured_specs else ""}
<p class="specs">{_esc(", ".join(x for x in (f["city"], f["state"]) if x))}</p>
</div></div></div></section>''' if (f["address"] or f["city"]) else ""

    body = f'''{_draft_bar(f, c)}<header><div class="wrap"><div style="padding-bottom:16px">
{_agent_header(b, contact, c, language)}</div></div></header>
<main id="main">
<section class="wrap" style="padding-top:40px"><div class="two">
<div class="stack">{f'<div class="eyebrow">{_esc(eyebrow)}</div>' if eyebrow else ""}
<h1>{_esc(tagline)}</h1>{f'<p>{_esc(intro)}</p>' if intro else ""}
{f'<p class="fine">{_esc(about)}</p>' if about else ""}
{_contact_markup(contact, c)}</div>
<div class="contact">{headshot}<h2>{_esc(name or brokerage or "Real estate")}</h2>
{f'<p>{_esc(brokerage)}</p>' if brokerage else ""}
{f'<p class="fine">{_esc(about)}</p>' if about else ""}
{f'<p class="fine">{_esc(c["fine"])}</p>'}
</div></div></section>
{featured}
<section id="more" class="wrap"><div class="stack"><div class="eyebrow">{_esc(c["more"])}</div>
<h2>{_esc(c["agentSite"])}</h2>
{f'<div class="card-grid">{"".join(cards)}</div>' if cards else f'<p class="fine">{_esc(c["noListings"])}</p>'}
</div></section>
<section id="contact" class="wrap"><div class="contact"><div class="eyebrow">{_esc(c["contact"])}</div>
<h2>{_esc(name or c["contact"])}</h2>{_contact_markup(contact, c)}
<p class="fine">{_esc(c["fine"])}</p></div></section>
</main><footer><div class="wrap"><p class="fine">{_esc(brokerage)}</p></div></footer>'''

    return {
        "html": _document(title=(name or "Real estate") + " · " + c["agentSite"],
                          description=tagline, theme=theme, b=b, language=language, body=body),
        "warnings": warnings,
        "photos": len(hero_photo),
    }


def render_site(*, kind: str, prop: dict, properties: list | None, brand: dict | None,
                agent: dict | None, theme: str, language: str,
                copy: dict | None = None) -> dict:
    if kind not in ("property", "agent"):
        raise ValueError("site kind must be 'property' or 'agent'")
    if theme not in THEMES:
        raise ValueError(f"theme must be one of {sorted(THEMES)}")
    if language not in _CHROME:
        raise ValueError("language must be 'en' or 'es'")
    if kind == "agent":
        return render_agent_site(prop=prop, properties=properties or [], brand=brand or {},
                                 agent=agent or {}, theme=theme, language=language, copy=copy)
    return render_property_site(prop=prop, brand=brand or {}, agent=agent or {},
                                theme=theme, language=language, copy=copy)


# --------------------------------------------------------------------------- #
# export
# --------------------------------------------------------------------------- #

_IMG_SRC_RE = re.compile(r'src="(/media/[^"]+)"')


def inline_images(document: str, limit: int = 10) -> tuple[str, int]:
    """Replace `/media/...` image sources with data URIs for a standalone file.

    Returns the document and how many images were embedded, so the UI can say
    plainly that a very large gallery was left as paths rather than pretending
    the export is complete.
    """
    embedded = 0

    def replace(match: re.Match) -> str:
        nonlocal embedded
        if embedded >= limit:
            return match.group(0)
        url = html.unescape(match.group(1))
        uri = _data_uri(url)
        if not uri:
            return match.group(0)
        embedded += 1
        return f'src="{uri}"'

    return _IMG_SRC_RE.sub(replace, document), embedded


def announcement_summary(prop: dict) -> dict:
    info = validate_announcement((prop or {}).get("openHouse"))
    moment = info["moment"]
    return {
        "ok": info["ok"],
        "hasTime": info["hasTime"],
        "value": moment.isoformat(timespec="minutes") if moment else None,
        "issues": info["issues"],
    }
