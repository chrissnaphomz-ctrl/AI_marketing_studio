"""Native campaign templates: social, feed, story, carousel, email, print,
website and presentation documents (HTML) plus SVG artwork per asset.

Everything here is a pure function of the copy plan and the brand. No remote
asset is referenced: photographs are embedded as data URIs from local
`/media/...` files, and every document carries `default-src 'none'`.

Two products come out of each call:

* the document the browser previews in a sandboxed iframe and the export writes
  to disk, sized for its channel;
* an SVG thumbnail, which the asset library shows without booting an iframe.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

from . import config
from .workspace_campaign_engine import (
    CHANNELS,
    Brand,
    Facts,
    _carousel_slides,
    email_content,
    esc,
    number,
)

_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        "base-uri 'none'; form-action 'none'")
MAX_EMBED = 2_500_000
EMBED_LIMIT = 6


# ---------------------------------------------------------------------------
# assets
# ---------------------------------------------------------------------------

def data_uri(url: str | None) -> str | None:
    """A local `/media/...` file as a data URI. Refuses anything else."""
    if not isinstance(url, str) or not url.startswith("/media/") or ".." in url:
        return None
    root = config.DATA_DIR.resolve()
    try:
        path = (root / url[len("/media/"):]).resolve()
    except (OSError, ValueError):
        return None
    if root != path and root not in path.parents:
        return None
    if not path.is_file():
        return None
    try:
        blob = path.read_bytes()
    except OSError:
        return None
    if not blob or len(blob) > MAX_EMBED:
        return None
    suffix = path.suffix.lower()
    mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
            ".svg": "image/svg+xml"}.get(suffix, "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"


def embedded_photos(facts: Facts, limit: int = EMBED_LIMIT) -> list[str]:
    out: list[str] = []
    for url in facts.photo_urls:
        uri = data_uri(url)
        if uri:
            out.append(uri)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# shared chrome
# ---------------------------------------------------------------------------

def _root_css(brand: Brand, language: str) -> str:
    return (
        f":root{{--p:{brand.primary};--s:{brand.secondary};--a:{brand.accent};"
        f"--ink:#20241f;--muted:#5c635b;--line:#d9dbd2;"
        f"--h:{brand.heading};--b:{brand.body}}}"
        f"*{{box-sizing:border-box}}body{{margin:0;background:var(--s);color:var(--ink);"
        f"font-family:var(--b);line-height:1.5}}"
        f"img{{max-width:100%;display:block}}"
        f".eyebrow{{letter-spacing:.12em;text-transform:uppercase;font-size:11px;"
        f"color:var(--p);font-weight:700;margin:0}}"
        f".cta{{display:inline-block;background:var(--p);color:#fff;padding:12px 20px;"
        f"font-weight:600;text-decoration:none;border-radius:2px}}"
    )


def _doc(title: str, body: str, css: str, language: str) -> str:
    return (
        f'<!doctype html><html lang="{esc(language)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'
        f"<title>{esc(title)}</title><style>{css}</style></head><body>{body}</body></html>"
    )


def _footer(copy: dict) -> str:
    return (
        '<footer class="foot">'
        + (f'<strong>{esc(copy["agent"])}</strong>' if copy["agent"] else "")
        + (f'<span>{esc(copy["brokerage"])}</span>' if copy["brokerage"] else "")
        + (f'<span>{esc(copy["phone"])}</span>' if copy["phone"] else "")
        + (f'<span>{esc(copy["email"])}</span>' if copy["email"] else "")
        + "</footer>"
    )


def _disclosure(copy: dict, extra: str) -> str:
    return (f'<p class="disclosure"><strong>Note.</strong> {esc(extra)}</p>'
            if extra else "")


# ---------------------------------------------------------------------------
# social / feed / story
# ---------------------------------------------------------------------------

def social_document(channel: str, copy: dict, facts: Facts, brand: Brand,
                    disclosure: str) -> str:
    spec = CHANNELS[channel]
    width, height = spec["size"]
    photos = embedded_photos(facts)
    hero = (
        f'<img class="hero" src="{photos[0]}" alt="{esc(copy["headline"])}" '
        'width="1200" height="800">' if photos else
        '<div class="hero-fallback" role="img" aria-label="No photo saved"><span>'
        + esc(copy["headline"][:60]) + "</span></div>"
    )
    meta = " · ".join(part for part in (copy["specs"], copy["price"]) if part)
    caption = copy["headline"] if channel == "story" else copy["message"][:280]
    wide = channel in ("instagram", "facebook", "linkedin")
    css = _root_css(brand, copy["language"]) + f"""
.frame{{width:{width}px;max-width:100%;aspect-ratio:{width}/{height};margin:0 auto;
display:grid;grid-template-rows:auto 1fr auto;background:var(--s);position:relative;
overflow:hidden;box-shadow:0 18px 48px -30px rgb(0 0 0 / 45%)}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:12px;
padding:{'34px 44px' if wide else '48px 56px'};background:var(--p);color:#fff}}
.top .eyebrow{{color:#fff;opacity:.85}}
.brand-name{{font-family:var(--h);font-size:{'20px' if wide else '26px'}}}
.media{{position:relative;min-height:0}}
.hero{{width:100%;height:100%;object-fit:cover}}
.hero-fallback{{width:100%;height:100%;display:grid;place-items:center;background:
linear-gradient(135deg,var(--p),var(--a));color:#fff;padding:24px;text-align:center;
font-family:var(--h)}}
.copy{{padding:{'36px 44px 40px' if wide else '52px 56px 56px'};display:grid;gap:14px;
align-content:start;background:var(--s)}}
h1{{font-family:var(--h);font-size:{'clamp(28px,3.4vw,46px)' if wide else 'clamp(38px,5vw,64px)'};
line-height:1.06;margin:0;letter-spacing:-.01em}}
.lede{{font-size:{'17px' if wide else '21px'};color:var(--muted);margin:0;max-width:52ch}}
.meta{{font-size:{'15px' if wide else '19px'};font-weight:700;margin:0}}
.foot{{display:flex;flex-wrap:wrap;gap:6px 18px;padding:{'18px 44px' if wide else '24px 56px'};
border-top:1px solid var(--line);font-size:13px;color:var(--muted);background:#fff}}
.foot strong{{color:var(--ink)}}
.disclosure{{margin:0;padding:12px 44px;background:{brand.accent};color:#fff;font-size:12px}}
.story-stack{{display:grid;gap:18px;align-content:end;padding:0 56px 56px}}
"""
    body = f"""
<main class="frame" aria-label="{esc(CHANNELS[channel]['label'])} artwork">
  <div class="top"><p class="eyebrow">{esc(copy['status'])}</p>
    <span class="brand-name">{esc(brand.name or brand.agent_name or '')}</span></div>
  <div class="media">{hero}</div>
  <div class="copy">
    <h1>{esc(copy['headline'])}</h1>
    <p class="lede">{esc(caption)}</p>
    {f'<p class="meta">{esc(meta)}</p>' if meta else ''}
    {f'<p class="meta">{esc(copy["where"])}</p>' if copy['where'] else ''}
    <p><span class="cta">{esc(copy['cta'])}</span></p>
  </div>
  {_footer(copy)}
  {_disclosure(copy, disclosure)}
</main>"""
    return _doc(copy["headline"], body, css, copy["language"])


def carousel_document(copy: dict, facts: Facts, brand: Brand, disclosure: str) -> str:
    slides = _carousel_slides(copy, facts)
    photos = embedded_photos(facts)
    cards = []
    for index, slide in enumerate(slides, 1):
        photo = f'<img class="slide-img" src="{photos[(index - 1) % len(photos)]}" alt="">' \
            if photos else ""
        cards.append(f"""
<figure class="slide">
  <div class="slide-media">{photo}</div>
  <figcaption>
    <p class="eyebrow">{esc(slide['title'])} · {index}/{len(slides)}</p>
    <h2>{esc(slide['body'])}</h2>
  </figcaption>
</figure>""")
    css = _root_css(brand, copy["language"]) + """
.track{display:flex;gap:22px;overflow-x:auto;padding:28px;scroll-snap-type:x mandatory}
.slide{flex:0 0 min(86vw,540px);margin:0;scroll-snap-align:center;background:#fff;
border:1px solid var(--line);display:grid;grid-template-rows:1fr auto}
.slide-media{aspect-ratio:1/1;background:linear-gradient(135deg,var(--p),var(--a));overflow:hidden}
.slide-img{width:100%;height:100%;object-fit:cover}
figcaption{padding:22px;display:grid;gap:8px}
h2{font-family:var(--h);font-size:clamp(20px,2.4vw,30px);margin:0;line-height:1.15;
white-space:pre-line}
.disclosure{padding:14px 28px;font-size:12px;color:var(--muted)}
"""
    body = (f'<div class="track" role="list">{"".join(cards)}</div>'
            + _footer(copy) + _disclosure(copy, disclosure))
    return _doc(copy["headline"], body, css, copy["language"])


# ---------------------------------------------------------------------------
# email
# ---------------------------------------------------------------------------

def email_document(copy: dict, facts: Facts, brand: Brand, disclosure: str) -> str:
    mail = email_content(copy, facts)
    photos = embedded_photos(facts, 1)
    bullets = "".join(f"<li>{esc(point)}</li>" for point in mail["bullets"])
    css = _root_css(brand, copy["language"]) + """
.paper{max-width:640px;margin:24px auto;background:#fff;border:1px solid var(--line)}
.head{background:var(--p);color:#fff;padding:26px 30px;display:flex;justify-content:space-between;
align-items:baseline;gap:14px}
.head strong{font-family:var(--h);font-size:20px}
.head span{opacity:.8;font-size:13px}
.hero{width:100%}
.body{padding:30px;display:grid;gap:16px;font-size:16px}
.subject{font-family:var(--h);font-size:24px;margin:0;line-height:1.2}
.body p{margin:0;white-space:pre-line}
ul{margin:0;padding-left:20px;display:grid;gap:6px}
.signoff{color:var(--muted)}
.foot{border-top:1px solid var(--line);padding:20px 30px;font-size:13px;color:var(--muted);
display:grid;gap:4px}
.legal{font-size:11px;color:var(--muted);padding:0 30px 20px;margin:0}
.disclosure{padding:12px 30px;font-size:12px;background:#f4f4ee;color:var(--muted)}
"""
    hero = f'<img class="hero" src="{photos[0]}" alt="" width="1200" height="600">' if photos else ""
    body = f"""
<div class="paper">
  <div class="head"><strong>{esc(brand.name or copy['agent'] or 'Campaign')}</strong>
    <span>{esc(copy['status'])}</span></div>
  {hero}
  <div class="body">
    <p class="eyebrow">Subject</p>
    <h1 class="subject">{esc(mail['subject'])}</h1>
    <p>{esc(mail['greeting'])}</p>
    <p>{esc(mail['body'])}</p>
    {f'<ul>{bullets}</ul>' if bullets else ''}
    <p><span class="cta">{esc(mail['cta'])}</span></p>
    <p class="signoff">{esc(mail['signoff'])}<br>{esc(copy['agent'])}</p>
  </div>
  <div class="foot">
    {f'<strong>{esc(copy["brokerage"])}</strong>' if copy['brokerage'] else ''}
    {f'<span>{esc(copy["phone"])}</span>' if copy['phone'] else ''}
    {f'<span>{esc(copy["email"])}</span>' if copy['email'] else ''}
  </div>
  <p class="legal">{esc(mail['footer'])}</p>
  {_disclosure(copy, disclosure)}
</div>"""
    return _doc(mail["subject"], body, css, copy["language"])


# ---------------------------------------------------------------------------
# print
# ---------------------------------------------------------------------------

def print_document(copy: dict, facts: Facts, brand: Brand, disclosure: str,
                   language: str) -> str:
    photos = embedded_photos(facts, 2)
    hero = f'<img class="hero" src="{photos[0]}" alt="">' if photos else ""
    points = "".join(f"<li>{esc(point)}</li>" for point in copy["sellingPoints"][:6])
    details = "".join(
        f"<tr><th>{esc(label)}</th><td>{esc(value)}</td></tr>"
        for label, value in (
            ("Beds", number(facts.beds) or "—"), ("Baths", number(facts.baths) or "—"),
            ("Living area", f"{number(facts.sqft)} sq ft" if facts.sqft else "—"),
            ("Price", copy["price"] or "—"), ("Open house", copy["openHouse"] or "—"))
    )
    css = _root_css(brand, language) + """
.sheet{width:210mm;min-height:297mm;max-width:100%;margin:0 auto;background:#fff;
display:grid;grid-template-rows:auto auto 1fr auto;box-shadow:0 24px 60px -40px #0003}
.hero{width:100%;aspect-ratio:16/10;object-fit:cover}
.mast{padding:16mm 16mm 8mm;display:grid;gap:10px}
.mast h1{font-family:var(--h);font-size:38pt;line-height:1.05;margin:0}
.mast .lede{color:var(--muted);font-size:12pt;margin:0;max-width:48ch}
.cols{padding:0 16mm;display:grid;grid-template-columns:1.3fr 1fr;gap:10mm;align-content:start}
table{width:100%;border-collapse:collapse;font-size:10pt}
th{text-align:left;color:var(--muted);font-weight:500;padding:3mm 0;border-bottom:1px solid var(--line);
width:40%}
td{padding:3mm 0;border-bottom:1px solid var(--line);font-weight:600}
ul{margin:0;padding-left:5mm;display:grid;gap:2mm;font-size:11pt}
.cta{margin-top:6mm}
.foot{padding:8mm 16mm;border-top:2px solid var(--a);font-size:9pt;color:var(--muted);
display:flex;flex-wrap:wrap;gap:4mm}
.disclosure{font-size:8pt;color:var(--muted);padding:0 16mm 8mm;margin:0}
@media print{body{background:#fff}.sheet{box-shadow:none;width:auto}.cta{display:none}}
@page{size:A4;margin:0}
"""
    body = f"""
<article class="sheet">
  {hero}
  <header class="mast">
    <p class="eyebrow">{esc(copy['status'])}</p>
    <h1>{esc(copy['headline'])}</h1>
    <p class="lede">{esc(copy['message'][:300])}</p>
  </header>
  <div class="cols">
    <div>
      <p class="eyebrow">{esc('Highlights' if language == 'en' else 'Lo más destacado')}</p>
      <ul>{points}</ul>
    </div>
    <table>{details}</table>
  </div>
  <div>
    <footer class="foot">{_footer(copy)}<span class="cta">{esc(copy['cta'])}</span></footer>
    <p class="disclosure">{esc(disclosure)}</p>
  </div>
</article>"""
    return _doc(copy["headline"], body, css, language)


# ---------------------------------------------------------------------------
# website section
# ---------------------------------------------------------------------------

def website_document(copy: dict, facts: Facts, brand: Brand, disclosure: str) -> str:
    photos = embedded_photos(facts)
    gallery = "".join(f'<img src="{uri}" alt="" loading="lazy">' for uri in photos[1:5])
    hero = f'<img class="hero" src="{photos[0]}" alt="{esc(copy["headline"])}">' if photos else ""
    points = "".join(f"<li>{esc(point)}</li>" for point in copy["sellingPoints"][:6])
    css = _root_css(brand, copy["language"]) + """
.wrap{max-width:1120px;margin:0 auto;background:#fff}
.nav{display:flex;justify-content:space-between;align-items:center;padding:18px 32px;
border-bottom:1px solid var(--line)}
.nav strong{font-family:var(--h);font-size:18px}
.hero-block{display:grid;grid-template-columns:1.15fr .85fr;min-height:62vh}
.hero{width:100%;height:100%;object-fit:cover}
.intro{padding:clamp(24px,5vw,56px);display:grid;align-content:center;gap:16px}
h1{font-family:var(--h);font-size:clamp(32px,4.6vw,58px);line-height:1.04;margin:0}
.facts{display:flex;flex-wrap:wrap;gap:10px;list-style:none;padding:0;margin:0;font-size:14px}
.facts li{border:1px solid var(--line);padding:8px 12px;border-radius:2px}
section{padding:clamp(24px,4vw,48px) 32px;border-top:1px solid var(--line)}
h2{font-family:var(--h);font-size:clamp(22px,2.6vw,32px);margin:0 0 12px}
.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}
.gallery img{aspect-ratio:4/3;object-fit:cover;width:100%}
.foot{padding:24px 32px;background:var(--p);color:#fff;display:flex;flex-wrap:wrap;gap:6px 18px;
font-size:13px}
.disclosure{padding:14px 32px;font-size:12px;color:var(--muted);margin:0}
@media(max-width:760px){.hero-block{grid-template-columns:1fr}}
"""
    body = f"""
<div class="wrap">
  <nav class="nav"><strong>{esc(brand.name or copy['agent'] or '')}</strong>
    <span class="cta">{esc(copy['cta'])}</span></nav>
  <div class="hero-block">
    <div class="intro">
      <p class="eyebrow">{esc(copy['status'])}</p>
      <h1>{esc(copy['headline'])}</h1>
      <p>{esc(copy['message'][:400])}</p>
      <ul class="facts">
        {f'<li>{esc(copy["specs"])}</li>' if copy['specs'] else ''}
        {f'<li>{esc(copy["price"])}</li>' if copy['price'] else ''}
        {f'<li>{esc(copy["where"])}</li>' if copy['where'] else ''}
      </ul>
    </div>
    {hero}
  </div>
  <section>
    <h2>{esc('About this home' if copy['language'] == 'en' else 'Sobre esta casa')}</h2>
    <ul class="facts" style="flex-direction:column;align-items:flex-start">{points}</ul>
  </section>
  {f'<section class="gallery">{gallery}</section>' if gallery else ''}
  {_disclosure(copy, disclosure)}
  {_footer(copy)}
</div>"""
    return _doc(copy["headline"], body, css, copy["language"])


# ---------------------------------------------------------------------------
# presentation
# ---------------------------------------------------------------------------

def presentation_document(copy: dict, facts: Facts, brand: Brand, disclosure: str,
                          campaign: dict) -> str:
    label = "Campaign plan" if copy["language"] == "en" else "Plan de campaña"
    slides: list[dict] = [
        {"title": label, "body": copy["headline"]},
        {"title": "Objective" if copy["language"] == "en" else "Objetivo",
         "body": str(campaign.get("objective") or "")},
        {"title": "Message" if copy["language"] == "en" else "Mensaje",
         "body": copy["message"][:400]},
        {"title": "Highlights" if copy["language"] == "en" else "Lo más destacado",
         "body": "\n".join(copy["sellingPoints"][:5])},
        {"title": "Channels" if copy["language"] == "en" else "Canales",
         "body": ", ".join(
             CHANNELS[canonical].get("label", canonical)
             if (canonical := _canon(c)) else str(c)
             for c in (campaign.get("channels") or []))},
        {"title": "Schedule" if copy["language"] == "en" else "Calendario",
         "body": "\n".join(f"Day {entry['day']} · {entry['channel']} · {entry['note']}"
                           for entry in _schedule(campaign))},
    ]
    cards = "".join(
        f'<section class="slide"><p class="eyebrow">{esc(slide["title"])}</p>'
        f'<h2>{esc(slide["body"] or "—")}</h2>'
        f'<span class="num">{index}/{len(slides)}</span></section>'
        for index, slide in enumerate(slides, 1)
    )
    css = _root_css(brand, copy["language"]) + """
.deck{display:grid;gap:18px;padding:26px;justify-items:center}
.slide{width:min(94vw,1280px);aspect-ratio:16/9;background:#fff;position:relative;
padding:clamp(24px,4vw,64px);display:grid;align-content:center;gap:16px;
border-left:10px solid var(--p);box-shadow:0 16px 40px -34px #0006}
h2{font-family:var(--h);font-size:clamp(22px,3.2vw,44px);line-height:1.1;margin:0;
white-space:pre-line}
.num{position:absolute;right:26px;bottom:18px;font-size:12px;color:var(--muted)}
.disclosure{padding:12px 26px;font-size:12px;color:var(--muted)}
"""
    body = (f'<div class="deck">{cards}</div>' + _disclosure(copy, disclosure))
    return _doc(label, body, css, copy["language"])


def _canon(value: str) -> str | None:
    from .workspace_campaign_engine import canonical_channel
    return canonical_channel(value)


def _schedule(campaign: dict) -> list[dict]:
    from .workspace_campaign_engine import schedule_days
    return schedule_days(campaign)


# ---------------------------------------------------------------------------
# SVG thumbnails
# ---------------------------------------------------------------------------

def svg_thumb(channel: str, copy: dict, brand: Brand, disclosure: str) -> str:
    """Vector artwork for the asset library and the ZIP.

    A real composition in the brand palette -- headline, supporting facts and a
    visible provenance line -- not a screen capture of the HTML document.
    """
    spec = CHANNELS.get(channel) or CHANNELS["instagram"]
    width, height = spec["size"] or (1200, 1200)
    scale = 600 / max(width, height)
    w = max(240, int(width * scale))
    h = max(240, int(height * scale))
    sub_size = max(10, int(h * 0.028))
    pad = int(w * 0.07)
    band = int(h * 0.46)

    def wrap(text: str, per_line: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        line = ""
        for word in words:
            if len(line) + len(word) + 1 > per_line and line:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            lines.append(line)
        return lines

    # Fit the headline inside the coloured band: pick the largest type size
    # whose wrapped block (at most three lines) clears the label and the band
    # edge, then ellipsize anything that still does not fit.
    label_y = int(band * 0.30)
    top = label_y + int(h * 0.06)
    room = band - top - int(h * 0.055)
    headline = copy["headline"].strip() or copy["property"]
    lines: list[str] = [headline]
    title_size = max(13, int(h * 0.05))
    for size in range(max(13, int(h * 0.062)), max(12, int(h * 0.030)) - 1, -1):
        per_line = max(10, int((w - pad * 2) / (size * 0.56)))
        candidate = wrap(headline, per_line)
        if len(candidate) <= 3 and len(candidate) * size * 1.18 <= room:
            title_size, lines = size, candidate
            break
    else:
        per_line = max(10, int((w - pad * 2) / (title_size * 0.56)))
        wrapped = wrap(headline, per_line)
        lines = [line for line in wrapped[:3]]
        if len(wrapped) > 3 and lines:
            room_px = w - pad * 2 - title_size * 2
            last = lines[-1]
            while last and len(last) * title_size * 0.56 > room_px:
                last = last[:-1]
            lines[-1] = f"{last.rstrip(' ,.;:-')}…"

    heading = "".join(
        f'<text x="{pad}" y="{top + title_size + i * int(title_size * 1.18)}" '
        f'fill="#ffffff" font-family="Georgia,serif" font-size="{title_size}">{esc(line)}</text>'
        for i, line in enumerate(lines)
    )
    meta = " · ".join(part for part in (copy["specs"], copy["price"]) if part)
    meta_y = band + int(h * 0.085)

    def fit(text: str, size: int, room: float = 1.0, weight: float = 0.56) -> str:
        """Trim to what the available width can hold, with an ellipsis."""
        budget = (w - pad * 2) * room
        max_chars = max(6, int(budget / (size * weight)))
        if len(text) <= max_chars:
            return text
        return f"{text[: max_chars - 1].rstrip(' ,.;:-')}…"

    meta = fit(meta, sub_size, weight=0.58)
    cta = fit(copy["cta"], sub_size, weight=0.58)
    note = fit(disclosure, max(8, sub_size - 2), weight=0.55)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="{esc(copy["headline"])}" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
        f'<title>{esc(copy["headline"])}</title>'
        f'<rect width="{w}" height="{h}" fill="{brand.secondary}"/>'
        f'<rect width="{w}" height="{band}" fill="{brand.primary}"/>'
        f'<rect x="0" y="{band}" width="{w}" height="{max(3, int(h * .008))}" fill="{brand.accent}"/>'
        f'<text x="{pad}" y="{label_y}" fill="#ffffff" opacity=".85" '
        f'font-family="system-ui,sans-serif" font-size="{sub_size}" letter-spacing="2">'
        f'{esc(spec["label"].upper())}</text>'
        + heading +
        f'<text x="{pad}" y="{meta_y}" fill="#20241f" '
        f'font-family="system-ui,sans-serif" font-size="{sub_size}">{esc(meta)}</text>'
        f'<text x="{pad}" y="{meta_y + int(sub_size * 1.5)}" fill="#20241f" '
        f'font-family="Georgia,serif" font-size="{sub_size}">{esc(cta)}</text>'
        f'<text x="{pad}" y="{h - int(h * .04)}" fill="#5c635b" '
        f'font-family="system-ui,sans-serif" font-size="{max(8, sub_size - 2)}">'
        f'{esc(note)}</text>'
        "</svg>"
    )


# ---------------------------------------------------------------------------
# dispatcher
# ---------------------------------------------------------------------------

def render(channel: str, copy: dict, facts: Facts, brand: Brand,
           disclosure: str, language: str, campaign: dict) -> tuple[str, str]:
    """-> (html_document, svg_document) for one channel."""
    key = "instagram" if channel in ("instagram", "facebook", "linkedin", "story") else channel
    if key in ("instagram", "facebook", "linkedin", "story"):
        document = social_document(channel if channel in CHANNELS else "instagram",
                                   copy, facts, brand, disclosure)
    elif key == "carousel":
        document = carousel_document(copy, facts, brand, disclosure)
    elif key == "email":
        document = email_document(copy, facts, brand, disclosure)
    elif key == "print":
        document = print_document(copy, facts, brand, disclosure, language)
    elif key == "website":
        document = website_document(copy, facts, brand, disclosure)
    elif key == "presentation":
        document = presentation_document(copy, facts, brand, disclosure, campaign)
    else:
        document = social_document("instagram", copy, facts, brand, disclosure)
    return document, svg_thumb(channel if channel in CHANNELS else "instagram",
                               copy, brand, disclosure)
