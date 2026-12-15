"""Fictional demo fixtures for `/demo`, drawn on this machine.

Everything here is invented: three made-up properties, a made-up agent and a
made-up brokerage. The imagery is generated locally with Pillow and SVG so the
demo opens with real files and no provider call; every picture carries a visible
"ILLUSTRATIVE" band and every record carries `isDemo: true`, because a synthetic
render must never be mistaken for a photograph of a real house.

The demo lives in its own SQLite namespace (`mode = 'demo'`) and its own media
folder (`data/workspace/demo/`), so resetting it cannot touch live records.

Seeding is idempotent through a `demoSeeded` meta flag rather than a row count:
deleting one demo record on purpose must not trigger a reseed on the next load,
while `reset_demo()` clears the flag and rebuilds from scratch.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config
from . import workspace_store as ws

__all__ = ["seed_demo", "reset_demo", "ensure_seeded", "DEMO_NOTE", "media_dir"]

DEMO_NOTE = (
    "Illustrative demo content: fictional properties, a fictional agent and "
    "locally generated artwork. Not a photograph of any real property."
)

MEDIA_SUBDIR = Path("workspace") / "demo"

# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #

AGENT = {
    "id": "demo-agent-avery",
    "name": "Avery Sandoval",
    "brokerage": "Marlow & Pine Realty",
    "email": "avery.sandoval@marlowpine.example",
    "phone": "+1 (555) 010-4477",
    "city": "Willow Bend",
    "state": "TX",
}

BRAND = {
    "id": "demo-brand-marlow-pine",
    "name": "Marlow & Pine",
    "direction": (
        "Quiet editorial: deep pine green, warm off-white, a brass accent, and "
        "generous white space around a serif headline."
    ),
    "primary": "#316650",
    "secondary": "#e9efe9",
    "accent": "#b9902f",
    "headingFont": "Georgia, 'Times New Roman', serif",
    "bodyFont": "system-ui, -apple-system, 'Segoe UI', sans-serif",
    "tagline": "Neighbourhood knowledge, quietly delivered.",
    "tone": "Warm, plain-spoken, never pushy. Short sentences. No exclamation marks.",
    "agentName": AGENT["name"],
    "brokerage": AGENT["brokerage"],
    "email": AGENT["email"],
    "phone": AGENT["phone"],
    "logoUrl": None,       # filled from the generated SVG
    "headshotUrl": None,   # filled from the generated PNG
}

PROPERTIES = [
    {
        "id": "demo-prop-alder-grove",
        "slug": "alder-grove",
        "address": "4107 Alder Grove Lane",
        "city": "Willow Bend",
        "state": "TX",
        "price": 689000,
        "beds": 4,
        "baths": 3,
        "sqft": 2780,
        "status": "Active",
        "openHouse": "2026-12-20T14:00:00Z",
        "description": (
            "Fictional demo listing. A two-storey home with a screened porch, a "
            "long kitchen island and a fenced back garden. Invented for this "
            "walkthrough; it does not describe any real address."
        ),
        "features": [
            "Screened porch",
            "Kitchen island",
            "Fenced garden",
            "Two-car garage",
            "Dedicated studio",
        ],
        "palette": ("#316650", "#e9efe9", "#b9902f"),
        "variant": 0,
    },
    {
        "id": "demo-prop-juniper-row",
        "slug": "juniper-row",
        "address": "2218 Juniper Row, Unit B",
        "city": "Willow Bend",
        "state": "TX",
        "price": 425000,
        "beds": 3,
        "baths": 2.5,
        "sqft": 1640,
        "status": "Active",
        "openHouse": None,
        "description": (
            "Fictional demo listing. A corner townhome with tall south-facing "
            "windows, an open stair and a small courtyard. Invented for this "
            "walkthrough; it does not describe any real address."
        ),
        "features": [
            "Corner unit",
            "Courtyard",
            "Open stair",
            "South-facing windows",
            "Attached garage",
        ],
        "palette": ("#3f5d73", "#e8eef2", "#c07a4a"),
        "variant": 2,
    },
    {
        "id": "demo-prop-hillcrest",
        "slug": "hillcrest",
        "address": "905 Hillcrest Bend",
        "city": "Willow Bend",
        "state": "TX",
        "price": 1150000,
        "beds": 5,
        "baths": 4,
        "sqft": 3950,
        "status": "Coming Soon",
        "openHouse": None,
        "description": (
            "Fictional demo listing. A low modern house with a long gallery "
            "hall, a shaded terrace and a garden studio. Invented for this "
            "walkthrough; it does not describe any real address."
        ),
        "features": [
            "Terrace",
            "Garden studio",
            "Gallery hall",
            "Double-height living room",
            "Three-car garage",
        ],
        "palette": ("#4a4a42", "#efece3", "#8f6a3c"),
        "variant": 1,
    },
]

# Two synthetic pictures per property: a hero and an interior.
PROPERTY_VIEWS = [
    ("hero", "Exterior view (illustrative)", 0),
    ("interior", "Interior view (illustrative)", 1),
]

ASSETS = [
    {
        "id": "demo-asset-flyer-alder",
        "name": "Alder Grove — just listed flyer",
        "kind": "print",
        "propertyId": "demo-prop-alder-grove",
        "status": "ready",
        "favorite": True,
        "content": (
            "<article class=\"ws-flyer\">\n"
            "  <p class=\"eyebrow\">Just listed · illustrative demo</p>\n"
            "  <h1>4107 Alder Grove Lane</h1>\n"
            "  <p>4 bed · 3 bath · 2,780 sq ft</p>\n"
            "  <p>Screened porch, long kitchen island, fenced garden.</p>\n"
            "  <footer>Avery Sandoval · Marlow &amp; Pine Realty · fictional demo</footer>\n"
            "</article>"
        ),
        "metadata": {
            "template": "flyer-a4",
            "channel": "print",
            "format": "A4",
            "disclosure": DEMO_NOTE,
            "layers": [
                {"name": "heading", "text": "4107 Alder Grove Lane"},
                {"name": "subhead", "text": "Just listed · illustrative demo"},
                {"name": "photo", "source": "generated"},
            ],
        },
    },
    {
        "id": "demo-asset-social-alder",
        "name": "Alder Grove — square social post",
        "kind": "design",
        "propertyId": "demo-prop-alder-grove",
        "status": "ready",
        "favorite": False,
        "content": (
            "Just listed in Willow Bend: 4107 Alder Grove Lane. 4 bed, 3 bath, "
            "2,780 sq ft, screened porch and a fenced garden. Illustrative demo, "
            "not a real listing."
        ),
        "metadata": {
            "template": "social-square",
            "channel": "instagram",
            "format": "1080x1080",
            "disclosure": DEMO_NOTE,
            "layers": [
                {"name": "headline", "text": "Just listed"},
                {"name": "price", "text": "$689,000"},
            ],
        },
    },
    {
        "id": "demo-asset-copy-juniper",
        "name": "Juniper Row — listing caption",
        "kind": "copy",
        "propertyId": "demo-prop-juniper-row",
        "status": "ready",
        "favorite": False,
        "content": (
            "Corner townhome in Willow Bend: 2218 Juniper Row, Unit B. Three "
            "bedrooms, two and a half baths, 1,640 sq ft, tall south-facing "
            "windows and a small courtyard. Invented for this demo; it does not "
            "describe a real home."
        ),
        "metadata": {
            "template": "caption-short",
            "channel": "listing",
            "disclosure": DEMO_NOTE,
            "words": 41,
        },
    },
    {
        "id": "demo-asset-cover-hillcrest",
        "name": "Hillcrest — coming soon cover",
        "kind": "image",
        "propertyId": "demo-prop-hillcrest",
        "status": "ready",
        "favorite": False,
        "content": "Coming soon: 905 Hillcrest Bend, a low modern house with a garden studio.",
        "metadata": {
            "template": "cover-wide",
            "channel": "web",
            "format": "1200x630",
            "disclosure": DEMO_NOTE,
            "layers": [
                {"name": "headline", "text": "Coming soon"},
                {"name": "place", "text": "Hillcrest Bend"},
            ],
        },
    },
]

CAMPAIGN = {
    "id": "demo-campaign-alder-winter",
    "name": "Alder Grove — Winter launch",
    "propertyId": "demo-prop-alder-grove",
    "objective": "Fill the first weekend of showings for a fictional just-listed home.",
    "direction": "Calm, editorial, neighbourhood-first. No urgency language.",
    "language": "en",
    "channels": ["instagram", "facebook", "email", "print"],
    "duration": 14,
    "cta": "Book a private walkthrough",
    "brief": {
        "message": (
            "A spacious home on a fictional street in Willow Bend, "
            "open for private walkthroughs this month."
        ),
        "headline": "Just listed on Alder Grove Lane",
        "sellingPoints": [
            "Screened porch for long evenings",
            "Kitchen island",
            "Fenced garden",
        ],
        "concept": (
            "Two-week editorial launch: one hero picture, one social square, one "
            "print flyer and a short email, all in the Marlow & Pine palette."
        ),
        "schedule": [
            "Day 1 — announcement post and email to the saved-search list",
            "Day 3 — print flyer drop to the fictional neighbourhood",
            "Day 7 — walkthrough reminder post",
            "Day 12 — final showing-hours post",
        ],
        "requirements": [
            "Use the pine/off-white/brass palette only",
            "Label every image as illustrative",
            "No price in the first social post",
        ],
    },
    "status": "ready",
    "assetIds": [
        "demo-asset-flyer-alder",
        "demo-asset-social-alder",
        "demo-asset-copy-juniper",
    ],
}

EVENTS = [
    {
        "id": "demo-event-open-house",
        "title": "Alder Grove open house",
        "offset_days": 5,
        "channel": "in-person",
        "status": "approved",
        "caption": "Illustrative demo event. Private walkthrough, 2-4 pm.",
        "assetId": "demo-asset-flyer-alder",
        "propertyId": "demo-prop-alder-grove",
    },
    {
        "id": "demo-event-social",
        "title": "Juniper Row caption post",
        "offset_days": 2,
        "channel": "instagram",
        "status": "planned",
        "caption": "Corner townhome caption, scheduled locally. Nothing is published by this app.",
        "assetId": "demo-asset-copy-juniper",
        "propertyId": "demo-prop-juniper-row",
    },
    {
        "id": "demo-event-email",
        "title": "Winter launch email",
        "offset_days": -1,
        "channel": "email",
        "status": "published_manual",
        "caption": "Sent by hand from the agent's own mail client in this story.",
        "assetId": "demo-asset-social-alder",
        "propertyId": "demo-prop-alder-grove",
    },
]


# --------------------------------------------------------------------------- #
# imagery
# --------------------------------------------------------------------------- #

def media_dir() -> Path:
    return config.DATA_DIR / MEDIA_SUBDIR


def _rgb(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Pillow's bundled default (Aileron) — no webfonts, no extra dependency."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _house(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], variant: int,
           wall: tuple[int, int, int], roof: tuple[int, int, int],
           glass: tuple[int, int, int]) -> None:
    x0, y0, x1, y1 = box
    width = x1 - x0
    height = y1 - y0
    if variant == 1:  # low modern: two offset boxes and a flat roof line
        draw.rectangle([x0, y0 + int(height * 0.18), x1, y1], fill=wall)
        draw.rectangle([x0 - int(width * 0.12), y0 + int(height * 0.42),
                        x0 + int(width * 0.38), y1], fill=_mix(wall, roof, 0.18))
        draw.rectangle([x0, y0 + int(height * 0.18), x1, y0 + int(height * 0.24)], fill=roof)
        for i in range(4):
            gx = x0 + int(width * (0.10 + i * 0.21))
            draw.rectangle([gx, y0 + int(height * 0.38), gx + int(width * 0.13),
                            y1 - int(height * 0.10)], fill=glass)
    elif variant == 2:  # townhome: tall, narrow, gabled
        draw.rectangle([x0, y0 + int(height * 0.22), x1, y1], fill=wall)
        draw.polygon([(x0 - int(width * 0.06), y0 + int(height * 0.22)),
                      ((x0 + x1) // 2, y0),
                      (x1 + int(width * 0.06), y0 + int(height * 0.22))], fill=roof)
        for row in range(3):
            for col in range(2):
                gx = x0 + int(width * (0.14 + col * 0.46))
                gy = y0 + int(height * (0.32 + row * 0.2))
                draw.rectangle([gx, gy, gx + int(width * 0.26), gy + int(height * 0.12)],
                               fill=glass)
        door_w = int(width * 0.16)
        draw.rectangle([(x0 + x1) // 2 - door_w // 2, y1 - int(height * 0.24),
                        (x0 + x1) // 2 + door_w // 2, y1], fill=roof)
    else:  # gabled family home with a porch
        draw.rectangle([x0, y0 + int(height * 0.30), x1, y1], fill=wall)
        draw.polygon([(x0 - int(width * 0.05), y0 + int(height * 0.30)),
                      ((x0 + x1) // 2, y0),
                      (x1 + int(width * 0.05), y0 + int(height * 0.30))], fill=roof)
        for i in range(3):
            gx = x0 + int(width * (0.12 + i * 0.29))
            draw.rectangle([gx, y0 + int(height * 0.40), gx + int(width * 0.19),
                            y0 + int(height * 0.60)], fill=glass)
        draw.rectangle([x0 - int(width * 0.04), y1 - int(height * 0.22),
                        x1 + int(width * 0.04), y1 - int(height * 0.14)], fill=roof)
        for i in range(5):
            px = x0 + int(width * (0.02 + i * 0.24))
            draw.rectangle([px, y1 - int(height * 0.14), px + int(width * 0.02), y1],
                           fill=roof)


def _scene_png(path: Path, palette: tuple[str, str, str], variant: int,
               caption: str, interior: bool) -> None:
    width, height = 1200, 800
    primary, secondary, accent = (_rgb(palette[0]), _rgb(palette[1]), _rgb(palette[2]))
    img = Image.new("RGB", (width, height), secondary)
    draw = ImageDraw.Draw(img)

    sky_top = _mix(secondary, (255, 255, 255), 0.45)
    sky_bottom = secondary
    for y in range(height):
        draw.line([(0, y), (width, y)], fill=_mix(sky_top, sky_bottom, y / height))

    if interior:
        # A room: back wall, floor, a tall window and a low sofa block.
        floor_y = int(height * 0.70)
        draw.rectangle([0, floor_y, width, height], fill=_mix(secondary, primary, 0.22))
        draw.rectangle([int(width * 0.10), int(height * 0.12), int(width * 0.46),
                        floor_y], fill=_mix(sky_top, (255, 255, 255), 0.2))
        draw.rectangle([int(width * 0.10), int(height * 0.12), int(width * 0.46),
                        floor_y], outline=_mix(primary, secondary, 0.4), width=10)
        draw.line([(int(width * 0.28), int(height * 0.12)),
                   (int(width * 0.28), floor_y)], fill=_mix(primary, secondary, 0.4), width=10)
        draw.rectangle([int(width * 0.56), int(height * 0.58), int(width * 0.92),
                        int(height * 0.80)], fill=_mix(primary, secondary, 0.25))
        draw.rectangle([int(width * 0.58), int(height * 0.50), int(width * 0.90),
                        int(height * 0.60)], fill=_mix(primary, secondary, 0.45))
        draw.ellipse([int(width * 0.70), int(height * 0.86), int(width * 0.86),
                      int(height * 0.94)], fill=_mix(accent, secondary, 0.55))
    else:
        draw.ellipse([int(width * 0.70), int(height * 0.10), int(width * 0.86),
                      int(height * 0.30)], fill=_mix(accent, (255, 255, 255), 0.35))
        ground_y = int(height * 0.72)
        draw.rectangle([0, ground_y, width, height], fill=_mix(primary, secondary, 0.55))
        # a soft hill line
        draw.polygon([(0, ground_y + 40), (int(width * 0.35), ground_y - 40),
                      (int(width * 0.7), ground_y + 20), (width, ground_y - 30),
                      (width, ground_y + 120), (0, ground_y + 120)],
                     fill=_mix(primary, secondary, 0.42))
        _house(draw, (int(width * 0.16), int(height * 0.26), int(width * 0.62),
                      ground_y), variant, _mix(secondary, primary, 0.18),
               _mix(primary, (0, 0, 0), 0.15), _mix(primary, secondary, 0.65))
        # trees
        for tx, scale in ((0.74, 1.0), (0.86, 0.75), (0.08, 0.7)):
            cx = int(width * tx)
            trunk_top = int(height * (0.52 + (1 - scale) * 0.12))
            draw.rectangle([cx - 8, trunk_top, cx + 8, ground_y],
                           fill=_mix(primary, (0, 0, 0), 0.28))
            draw.ellipse([cx - int(70 * scale), trunk_top - int(120 * scale),
                          cx + int(70 * scale), trunk_top + int(20 * scale)],
                         fill=_mix(primary, secondary, 0.15))

    # caption band — the label that stops a render being read as photography
    band_top = height - 82
    draw.rectangle([0, band_top, width, height], fill=_mix(primary, (0, 0, 0), 0.55))
    badge = "DEMO"
    small = _font(22)
    label = _font(24)
    draw.rectangle([28, band_top + 20, 118, band_top + 58], fill=accent)
    draw.text((44, band_top + 25), badge, font=small, fill=(255, 255, 255))
    draw.text((134, band_top + 16), caption, font=label, fill=(245, 246, 240))
    draw.text((134, band_top + 44),
              "Locally generated illustration - not a photograph of a real property",
              font=_font(19), fill=_mix(secondary, primary, 0.30))
    img.save(path, format="PNG", optimize=True)


def _headshot_png(path: Path) -> None:
    size = 512
    primary = _rgb(BRAND["primary"])
    secondary = _rgb(BRAND["secondary"])
    img = Image.new("RGB", (size, size), secondary)
    draw = ImageDraw.Draw(img)
    for y in range(size):
        draw.line([(0, y), (size, y)], fill=_mix(secondary, (255, 255, 255), y / size * 0.5))
    draw.ellipse([40, 40, size - 40, size - 40], fill=_mix(primary, secondary, 0.12))
    # abstract monogram avatar, not a face
    initials = _font(150)
    text = "AS"
    tw = draw.textlength(text, font=initials)
    draw.text(((size - tw) / 2, size * 0.24), text, font=initials, fill=secondary)
    draw.arc([size * 0.22, size * 0.58, size * 0.78, size * 1.02], 180, 360,
             fill=_mix(primary, secondary, 0.55), width=18)
    draw.rectangle([0, size - 62, size, size], fill=_mix(primary, (0, 0, 0), 0.5))
    label = "DEMO AVATAR - NOT A PHOTOGRAPH"
    font = _font(20)
    tw = draw.textlength(label, font=font)
    draw.text(((size - tw) / 2, size - 44), label, font=font, fill=(245, 246, 240))
    img.save(path, format="PNG", optimize=True)


def _logo_svg(path: Path) -> None:
    primary, accent = BRAND["primary"], BRAND["accent"]
    path.write_text(
        f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 160" role="img" aria-label="Marlow and Pine — fictional demo brand">
  <rect width="520" height="160" fill="#f5f4f0"/>
  <rect x="0" y="0" width="8" height="160" fill="{accent}"/>
  <g fill="{primary}">
    <path d="M40 112 L88 52 L136 112 Z" opacity="0.9"/>
    <path d="M96 112 L132 64 L168 112 Z" opacity="0.55"/>
  </g>
  <text x="196" y="86" font-family="Georgia, 'Times New Roman', serif" font-size="42" fill="{primary}">Marlow &amp; Pine</text>
  <text x="198" y="118" font-family="system-ui, -apple-system, 'Segoe UI', sans-serif" font-size="17" fill="#6c726b">REALTY · FICTIONAL DEMO BRAND</text>
</svg>
""",
        encoding="utf-8",
    )


def _write_media(force: bool = False) -> dict[str, str]:
    """Draw the demo pictures once and return their /media URLs by key.

    Rewriting is skipped unless `force`, so a page load never re-renders files
    that are already on disk.
    """
    directory = media_dir()
    directory.mkdir(parents=True, exist_ok=True)
    urls: dict[str, str] = {}

    logo = directory / "marlow-pine-logo.svg"
    if force or not logo.exists():
        _logo_svg(logo)
    urls["logoUrl"] = ws.media_url(str(logo))

    headshot = directory / "agent-avery-avatar.png"
    if force or not headshot.exists():
        _headshot_png(headshot)
    urls["headshotUrl"] = ws.media_url(str(headshot))

    for prop in PROPERTIES:
        for index, (view, caption, shift) in enumerate(PROPERTY_VIEWS, 1):
            target = directory / f"{prop['slug']}-{view}.png"
            if force or not target.exists():
                _scene_png(target, prop["palette"], (prop["variant"] + shift) % 3,
                           caption, interior=view == "interior")
            urls[f"{prop['id']}:{view}"] = ws.media_url(str(target))

    manifest = directory / "manifest.json"
    if force or not manifest.exists():
        manifest.write_text(
            json.dumps({"note": DEMO_NOTE, "generated": True, "files": len(urls)},
                       indent=2) + "\n",
            encoding="utf-8",
        )
    return urls


# --------------------------------------------------------------------------- #
# seeding
# --------------------------------------------------------------------------- #

DEFAULT_PHOTO_DISCLOSURE = (
    "Locally generated illustration for demo purposes — not a photograph of a "
    "real property."
)


def _photos(prop: dict, urls: dict[str, str]) -> list[dict]:
    photos: list[dict] = []
    for index, (view, _caption, _shift) in enumerate(PROPERTY_VIEWS, 1):
        url = urls[f"{prop['id']}:{view}"]
        photos.append({
            "id": f"{prop['id']}-photo-{index}",
            "url": url,
            "originalUrl": url,
            "editedUrl": None,
            "disclosure": DEFAULT_PHOTO_DISCLOSURE,
        })
    return photos


def _today() -> dt.date:
    return dt.date.today()


def _seed_into(mode: str) -> None:
    ws.check_mode(mode)
    urls = _write_media()

    kit = dict(BRAND)
    kit["logoUrl"] = urls["logoUrl"]
    kit["headshotUrl"] = urls["headshotUrl"]
    ws.save_record(mode, "brandKits", kit)
    ws.set_active_brand_kit(mode, kit["id"])
    ws.set_agent(mode, AGENT)

    for prop in PROPERTIES:
        record = {key: value for key, value in prop.items()
                  if key not in ("slug", "palette", "variant")}
        record["listingId"] = None
        record["photos"] = _photos(prop, urls)
        ws.save_record(mode, "properties", record)

    cover = {
        "demo-prop-alder-grove": urls["demo-prop-alder-grove:hero"],
        "demo-prop-juniper-row": urls["demo-prop-juniper-row:hero"],
        "demo-prop-hillcrest": urls["demo-prop-hillcrest:hero"],
    }

    for asset in ASSETS:
        record = dict(asset)
        record["brandKitId"] = kit["id"]
        record["agentId"] = AGENT["id"]
        record["campaignId"] = CAMPAIGN["id"]
        record["url"] = cover.get(record.get("propertyId") or "", urls["logoUrl"])
        record["thumbnailUrl"] = record["url"]
        record["version"] = 1
        record["sourceAssetId"] = None
        record["metadata"] = {**record["metadata"], "synthetic": True}
        ws.save_record(mode, "assets", record)

    campaign = dict(CAMPAIGN)
    campaign["brandKitId"] = kit["id"]
    campaign["agentId"] = AGENT["id"]
    ws.save_record(mode, "campaigns", campaign)

    today = _today()
    for event in EVENTS:
        record = {key: value for key, value in event.items() if key != "offset_days"}
        record["date"] = (today + dt.timedelta(days=event["offset_days"])).isoformat()
        record["campaignId"] = CAMPAIGN["id"]
        ws.save_record(mode, "events", record)


def seed_demo(force: bool = False) -> dict:
    """Seed the demo namespace. `force` clears the demo records first."""
    ws.init_workspace()
    if force:
        ws.clear_mode("demo")
    elif ws.get_meta("demo", "demoSeeded"):
        return ws.get_state("demo")
    else:
        # A partial demo (some rows, no flag) is treated as a broken seed and
        # rebuilt rather than left half-populated.
        ws.clear_mode("demo")

    _seed_into("demo")
    ws.set_meta("demo", "demoSeeded", {"seededAt": ws.now_iso(), "version": 1})
    return ws.get_state("demo")


def reset_demo() -> dict:
    """Drop every demo record and rebuild the seed. Live records are untouched."""
    return seed_demo(force=True)


def ensure_seeded() -> dict:
    """Seed on first visit only; never rewrites a demo the person has edited."""
    ws.init_workspace()
    if not ws.get_meta("demo", "demoSeeded"):
        return seed_demo()
    return ws.get_state("demo")
