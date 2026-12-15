"""Workspace video tool: an editable storyboard rendered to a real MP4.

This module owns two things:

* the HTTP surface the `/workspace/video` tool talks to — options, a script
  draft, an optional audio upload, a background render, a list of finished
  renders, and the deterministic demo reel;
* `render_campaign_video(mode, campaign, property, brand)`, the synchronous
  entry point the campaign agent calls so a campaign's video asset is a real
  file, not a placeholder.

It deliberately does not read `workspace_store`: every render is described by
the document the caller passes in (the browser holds the workspace state through
`useWorkspace()`, the campaign module holds its own records), so this module
never has to guess another agent's table names. Finished renders are files under
`data/workspace-video/` with a JSON sidecar beside each one; the browser saves
the returned CreativeAsset with `saveRecord`. The only dependency on existing
code is `store.new_job` / `store.update_job` for the job the UI already polls at
`GET /api/jobs/{id}`, and the `video` renderer, which is extended, not changed.

Nothing here calls a model, a paid API or a remote URL: a storyboard is text and
photo references the browser already has, and the render is local `ffmpeg`.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from . import config, store, video

router = APIRouter(prefix="/api/workspace/video", tags=["workspace-video"])

VIDEO_DIR = config.DATA_DIR / "workspace-video"
RENDER_DIR = VIDEO_DIR / "renders"
AUDIO_DIR = VIDEO_DIR / "audio"
FRAME_DIR = VIDEO_DIR / "frames"

MAX_SCENES = video.MAX_SCENES  # 8
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
AUDIO_SUFFIXES = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac"}

# How many scenes a target length starts with. The editor can change both, but
# a fresh 15 s cut should not be eight 1.9-second flashes.
DEMO_SEED = 20261215


class StoryboardError(RuntimeError):
    """The document cannot be rendered; the message is shown to the user."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _hex(value: str | None, fallback: str) -> str:
    """A colour from the brand kit, or the fallback. Only #rrggbb gets through,
    because PIL raises a confusing error on anything else."""
    return value if isinstance(value, str) and _HEX.match(value) else fallback


def _ensure_dirs() -> None:
    for path in (RENDER_DIR, AUDIO_DIR, FRAME_DIR):
        path.mkdir(parents=True, exist_ok=True)


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def media_path(url_or_path: str | None) -> Path:
    """A `/media/...` URL or an absolute path -> the file on disk.

    Only files under DATA_DIR are accepted. The renderer opens what this
    returns, so a document must not be able to name an arbitrary file path.
    """
    if not url_or_path:
        raise StoryboardError("a photo reference is missing")
    raw = str(url_or_path).strip()
    if raw.startswith("/media/"):
        candidate = (config.DATA_DIR / raw[len("/media/"):]).resolve()
    elif raw.startswith("/"):
        candidate = (config.DATA_DIR / raw.lstrip("/")).resolve()
    else:
        raise StoryboardError(f"unsupported media reference {raw!r}")
    if not _under(candidate, config.DATA_DIR):
        raise StoryboardError("a photo reference points outside the media folder")
    return candidate


def allocation(scene_count: int, target_seconds: int,
               cards: int = 0) -> list[float]:
    """Even scene durations whose cross-faded total lands on the target length.

    `scene_seconds` subtracts one cross-fade per join, so the time each scene
    needs is (target + joins * fade - card time) / n. `cards` is how many brand
    cards the cut opens and closes with (0, 1 or 2): they are fixed-length, so
    each one takes 2.6 s of the target.

    Clamped to what the renderer will honour. A target that cannot be reached
    at the ceiling (three 12 s scenes cannot fill a minute) saturates instead of
    raising; the caller shows its own total from `video.scene_seconds`, so the
    editor never claims a length it did not get.
    """
    count = max(1, min(MAX_SCENES, scene_count))
    cards = max(0, min(2, cards))
    joins = max(0, count + cards - 1)
    each = (target_seconds - cards * video.BRAND_CARD_SECONDS
            + joins * video.XFADE_S) / count
    each = max(video.MIN_SCENE_S, min(video.MAX_SCENE_S, each))
    return [round(each, 2)] * count


def _facts_text(property: dict) -> list[str]:
    """Fact badges, in priority order, from whatever the record actually has.

    `null` means "not known" and produces no badge — never a zero.
    """
    facts: list[str] = []
    price = property.get("price")
    if isinstance(price, (int, float)) and price:
        facts.append(f"${price:,.0f}")
    beds, baths = property.get("beds"), property.get("baths")
    if isinstance(beds, (int, float)):
        facts.append(f"{int(beds)} bed")
    if isinstance(baths, (int, float)):
        bath = int(baths) if float(baths).is_integer() else baths
        facts.append(f"{bath} bath")
    sqft = property.get("sqft")
    if isinstance(sqft, (int, float)) and sqft:
        facts.append(f"{int(sqft):,} sq ft")
    city, state = property.get("city"), property.get("state")
    if city and state:
        facts.append(f"{city}, {state}")
    elif city:
        facts.append(str(city))
    status = property.get("status")
    if status:
        facts.append(str(status))
    for feature in (property.get("features") or [])[:6]:
        if isinstance(feature, str) and feature.strip():
            facts.append(feature.strip()[:28])
    return facts[:8]


# Neutral, fair-housing-safe lines. They describe a property, never occupants,
# and none of them asserts a fact about the home beyond "there is a room".
SCENE_LINES = [
    "Step inside",
    "Room to live",
    "Light through the day",
    "The heart of the home",
    "Space to spread out",
    "Made for slow mornings",
    "The details matter",
    "See it in person",
]


def draft_storyboard(property: dict, brand: dict, fmt: str, target_seconds: int,
                     music: str, *, demo: bool = False) -> dict:
    """A deterministic first cut the editor opens with.

    No model is involved: the sequence of lines is fixed, the badges come from
    the record's own facts, and the last scene is a call to action. Every field
    is meant to be edited.
    """
    spec = video.storyboard_format(fmt)
    photos = [photo for photo in (property.get("photos") or [])
              if isinstance(photo, dict) and photo.get("url")]
    if not photos:
        raise StoryboardError("this property has no photos to build a storyboard from")

    count = min(len(photos), MAX_SCENES,
                4 if target_seconds <= 15 else 6 if target_seconds <= 30 else 8)
    durations = allocation(count, target_seconds, cards=2)
    facts = _facts_text(property)
    address = property.get("address") or "This home"
    city = property.get("city") or ""
    street = str(address).split(",")[0] or str(address)

    scenes: list[dict] = []
    for index in range(count):
        photo = photos[index % len(photos)]
        line = _clean_line(street if index == 0 else SCENE_LINES[index % len(SCENE_LINES)], 6)
        if index == count - 1:
            line = "See it in person"
        badge = "" if index == 0 else (facts[(index - 1) % len(facts)] if facts else "")
        if index == 0 and facts:
            badge = facts[0]
        elif index == count - 1 and len(facts) > 1:
            badge = city or facts[-1]
        scenes.append({
            "id": f"scene_{index + 1}",
            "photoUrl": photo.get("url"),
            "photoId": photo.get("id"),
            "seconds": durations[index],
            "headline": line,
            "sub": badge,
            "motion": "in" if index % 2 == 0 else "out",
        })

    agent = brand.get("agentName") or brand.get("name") or "Your agent"
    return {
        "name": f"{street} · {spec['ratio']}",
        "format": fmt,
        "music": music if music in video.MUSIC_STYLES else "warm",
        "targetSeconds": target_seconds,
        "footer": f"{agent} · {brand.get('brokerage') or ''}".strip(" ·"),
        "scenes": scenes,
        "opening": {
            "enabled": True,
            "headline": street,
            "sub": f"{city} · Just listed" if city else "Just listed",
            "tagline": brand.get("tagline") or "",
        },
        "closing": {
            "enabled": True,
            "headline": "Schedule a showing",
            "sub": street,
            "tagline": brand.get("tagline") or "",
        },
        "brand": brand,
        "demo": demo,
    }


def _clean_line(text: str, max_words: int) -> str:
    line = " ".join(str(text or "").replace("\n", " ").split()).strip(" \"'.,!?:;-—")
    return " ".join(line.split(" ")[:max_words])


# --------------------------------------------------------------------------- #
# resolving an incoming storyboard document
# --------------------------------------------------------------------------- #

def _brand(raw: dict | None) -> dict:
    raw = raw or {}
    tagline = str(raw.get("tagline") or "")[:120]
    return {
        "name": str(raw.get("name") or "Your agent")[:80],
        "agentName": str(raw.get("agentName") or "")[:80],
        "brokerage": str(raw.get("brokerage") or "")[:80],
        "email": str(raw.get("email") or "")[:120],
        "phone": str(raw.get("phone") or "")[:40],
        "tagline": tagline,
        "primary": _hex(raw.get("primary"), "#316650"),
        "secondary": _hex(raw.get("secondary"), "#e9efe9"),
        "accent": _hex(raw.get("accent"), "#dcf763"),
    }


def _resolve_document(doc: dict) -> dict:
    """Validate the document and turn photo references into files on disk."""
    fmt = str(doc.get("format") or "vertical")
    if fmt not in video.STORYBOARD_FORMATS:
        raise StoryboardError(
            f"format must be one of {sorted(video.STORYBOARD_FORMATS)}")
    music = str(doc.get("music") or "warm")
    if music not in video.MUSIC_STYLES:
        raise StoryboardError(f"music must be one of {sorted(video.MUSIC_STYLES)}")

    raw_scenes = doc.get("scenes") or []
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise StoryboardError("a storyboard needs at least one scene")
    if len(raw_scenes) > MAX_SCENES:
        raise StoryboardError(f"a storyboard can have at most {MAX_SCENES} scenes")

    scenes: list[dict] = []
    for index, raw in enumerate(raw_scenes):
        if not isinstance(raw, dict):
            raise StoryboardError(f"scene {index + 1} is not an object")
        try:
            photo = media_path(raw.get("photoUrl"))
        except StoryboardError as exc:
            raise StoryboardError(f"scene {index + 1}: {exc}") from exc
        if not photo.exists():
            raise StoryboardError(f"scene {index + 1}: the photo file is missing")
        try:
            seconds = float(raw.get("seconds") or 0)
        except (TypeError, ValueError) as exc:
            raise StoryboardError(f"scene {index + 1}: duration is not a number") from exc
        motion = str(raw.get("motion") or "in")
        scenes.append({
            "photo": photo,
            "seconds": max(video.MIN_SCENE_S, min(video.MAX_SCENE_S, seconds or 3.0)),
            "headline": _clean_line(raw.get("headline") or "", 12),
            "sub": _clean_line(raw.get("sub") or "", 8),
            "motion": motion if motion in video.STORYBOARD_MOTIONS else "in",
            "photoUrl": str(raw.get("photoUrl") or ""),
        })

    def card(raw: dict | None) -> dict | None:
        if not isinstance(raw, dict) or not raw.get("enabled", True):
            return None
        headline = str(raw.get("headline") or "").strip()[:120]
        sub = str(raw.get("sub") or "").strip()[:160]
        if not (headline or sub):
            return None
        return {
            "headline": headline,
            "sub": sub,
            "tagline": str(raw.get("tagline") or "").strip()[:160],
        }

    audio_file: Path | None = None
    if doc.get("audio"):
        audio_file = media_path(str(doc["audio"]))
        if not _under(audio_file, AUDIO_DIR):
            raise StoryboardError("only an uploaded track can be used as the music bed")
        if not audio_file.exists():
            raise StoryboardError("the uploaded track is missing from disk")

    brand = _brand(doc.get("brand"))
    footer = str(doc.get("footer") or "").strip()[:120] or (
        f"{brand.get('agentName') or brand['name']} · {brand.get('brokerage') or ''}"
    ).strip(" ·")

    return {
        "format": fmt,
        "music": music,
        "scenes": scenes,
        "opening": card(doc.get("opening")),
        "closing": card(doc.get("closing")),
        "brand": brand,
        "footer": footer,
        "audio_file": audio_file,
        "name": str(doc.get("name") or "Video")[:120],
        "demo": bool(doc.get("demo")),
    }


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #

def _sidecar(render_id: str) -> Path:
    return RENDER_DIR / f"{render_id}.json"


def _read_sidecar(render_id: str) -> dict | None:
    path = _sidecar(render_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def render_document(doc: dict, *, property_id: str | None = None,
                    campaign_id: str | None = None,
                    brand_kit_id: str | None = None,
                    job_id: str | None = None,
                    render_id: str | None = None) -> dict:
    """Render one storyboard document and return a CreativeAsset-shaped dict.

    Raises `StoryboardError` with a message the caller can show. The file and
    its sidecar land under DATA_DIR before the asset is returned, so the URL is
    usable the moment the caller persists the asset.
    """
    _ensure_dirs()
    resolved = _resolve_document(doc)
    render_id = render_id or uuid.uuid4().hex[:12]
    out = RENDER_DIR / f"{render_id}.mp4"
    poster = RENDER_DIR / f"{render_id}.jpg"

    def on_stage(stage: str, progress: float) -> None:
        if job_id:
            store.update_job(job_id, "running",
                             result={"stage": stage, "progress": round(progress, 3)})

    try:
        stats = video.render_storyboard(
            resolved["scenes"], resolved["format"], resolved["music"],
            resolved["brand"], out, poster,
            opening=resolved["opening"], closing=resolved["closing"],
            footer=resolved["footer"], on_stage=on_stage,
            audio_file=resolved["audio_file"],
        )
    except video.VideoError as exc:
        raise StoryboardError(str(exc)) from exc

    scenes_meta = [
        {
            "photoUrl": scene["photoUrl"],
            "seconds": round(scene["seconds"], 2),
            "headline": scene["headline"],
            "sub": scene["sub"],
            "motion": scene["motion"],
            "at": round(_scene_start(resolved["scenes"], index, bool(resolved["opening"])), 2),
        }
        for index, scene in enumerate(resolved["scenes"])
    ]

    asset = {
        "id": f"vid_{render_id}",
        "name": resolved["name"] or f"Video · {stats['ratio']}",
        "kind": "video",
        "agentId": None,
        "propertyId": property_id,
        "campaignId": campaign_id,
        "brandKitId": brand_kit_id,
        "status": "ready",
        "url": store.media_url(str(out)),
        "thumbnailUrl": store.media_url(str(poster)),
        "content": "",
        "metadata": {
            "format": resolved["format"],
            "ratio": stats["ratio"],
            "music": resolved["music"],
            "musicLabel": video.MUSIC_STYLES[resolved["music"]]["label"],
            "seconds": stats["seconds"],
            "width": stats["width"],
            "height": stats["height"],
            "sceneCount": len(resolved["scenes"]),
            "targetSeconds": doc.get("targetSeconds"),
            "storyboard": {
                "scenes": scenes_meta,
                "opening": resolved["opening"],
                "closing": resolved["closing"],
                "brand": resolved["brand"],
                "footer": resolved["footer"],
                "audio": doc.get("audio"),
            },
            "disclosure": (
                "Illustrative demo: a fictional listing drawn locally, not a photograph."
                if resolved["demo"] else
                "Rendered locally from this property's photos."
            ),
            "renderer": "ffmpeg via api/video.py",
        },
        "favorite": False,
        "sourceAssetId": None,
        "version": 1,
        "createdAt": _now(),
        "updatedAt": _now(),
        "isDemo": resolved["demo"],
    }

    _sidecar(render_id).write_text(json.dumps({
        "id": render_id,
        "assetId": asset["id"],
        "name": asset["name"],
        "format": resolved["format"],
        "music": resolved["music"],
        "seconds": stats["seconds"],
        "sceneCount": len(resolved["scenes"]),
        "url": asset["url"],
        "thumbnailUrl": asset["thumbnailUrl"],
        "propertyId": property_id,
        "campaignId": campaign_id,
        "brandKitId": brand_kit_id,
        "isDemo": resolved["demo"],
        "createdAt": asset["createdAt"],
        "storyboard": doc,
    }, indent=1))
    return asset


def _scene_start(scenes: list[dict], index: int, has_opening: bool) -> float:
    """When scene `index` starts, accounting for a leading brand card."""
    at = 0.0
    if has_opening:
        at += video.BRAND_CARD_SECONDS - video.XFADE_S
    for prior in scenes[:index]:
        at += prior["seconds"] - video.XFADE_S
    return max(0.0, at)


# --------------------------------------------------------------------------- #
# the campaign entry point
# --------------------------------------------------------------------------- #

def render_campaign_video(mode: str, campaign: dict, property: dict,
                          brand: dict) -> dict:
    """Render a campaign's video from the campaign brief and property record.

    Called by `api/workspace_campaign.py` from inside its own background job, so
    this is synchronous and returns the finished CreativeAsset. `campaign`,
    `property` and `brand` are the workspace records themselves (BrandKit /
    Campaign / WorkspaceProperty shapes); only the fields a storyboard needs are
    read.

    Format and length come from the campaign (15/30/60 s, 9:16 by default) and
    the script is the deterministic draft, never a model call: the campaign's own
    brief provides the headline and CTA, the property provides the facts.

    Raises `StoryboardError` when there is nothing to render (no photos, an
    unknown format) so the campaign job can record one clear failure.
    """
    campaign = campaign or {}
    property = property or {}
    brand = dict(brand or {})

    fmt = _campaign_format(campaign)
    target = campaign.get("duration")
    target = int(target) if isinstance(target, (int, float)) and target in video.STORYBOARD_DURATIONS else 30

    if not property.get("photos"):
        raise StoryboardError("this property has no photos, so the campaign video cannot be cut")

    doc = draft_storyboard(property, brand, fmt, target, "warm",
                           demo=bool(campaign.get("isDemo") or property.get("isDemo")))

    brief = campaign.get("brief") or {}
    headline = _clean_line(brief.get("headline") or campaign.get("name") or "", 6)
    cta = _clean_line(campaign.get("cta") or "Schedule a showing", 6)
    if headline and doc["scenes"]:
        doc["scenes"][0]["headline"] = headline
    if doc["scenes"]:
        doc["scenes"][-1]["headline"] = cta
    points = [p for p in (brief.get("sellingPoints") or []) if isinstance(p, str) and p.strip()]
    if points:
        for scene in doc["scenes"][1:-1]:
            scene["sub"] = _clean_line(points[0], 8)
    if doc.get("opening"):
        doc["opening"]["headline"] = _clean_line(campaign.get("name") or doc["opening"]["headline"], 8)
        doc["opening"]["sub"] = _clean_line(brief.get("message") or doc["opening"]["sub"], 12)
    if doc.get("closing"):
        doc["closing"]["headline"] = cta or "Schedule a showing"
        doc["closing"]["sub"] = _clean_line(campaign.get("name") or "", 12)

    doc["name"] = f"{campaign.get('name') or property.get('address') or 'Campaign'} · {video.STORYBOARD_FORMATS[fmt]['ratio']}"
    return render_document(
        doc,
        property_id=property.get("id"),
        campaign_id=campaign.get("id"),
        brand_kit_id=campaign.get("brandKitId") or brand.get("id"),
    )


def _campaign_format(campaign: dict) -> str:
    """A campaign channel picks the cut; the first known one wins."""
    channels = [str(c).lower() for c in (campaign.get("channels") or [])]
    joined = " ".join(channels) + " " + str(campaign.get("direction") or "").lower()
    if "1:1" in joined or "square" in joined or "feed" in joined:
        return "square"
    if "16:9" in joined or "landscape" in joined or "youtube" in joined or "website" in joined:
        return "landscape"
    return "vertical"


# --------------------------------------------------------------------------- #
# demo: illustrative frames drawn locally
# --------------------------------------------------------------------------- #

ILLUSTRATION_NOTES = [
    "Illustrative concept — not a photograph",
]


def _illustrative_frame(index: int, size: tuple[int, int] = (1080, 1920)) -> Path:
    """A deterministic, obviously synthetic frame. No photo, no model, no network.

    Drawn at the reel's own aspect so nothing is cropped away, and labelled in
    the corner so nobody mistakes it for a listing photo. The geometry differs
    per frame, so the scenes do not look like one still repeated.
    """
    _ensure_dirs()
    width, height = size
    path = FRAME_DIR / f"illustrative_{width}x{height}_{index:02d}.png"
    if path.exists():
        return path

    palettes = [
        ((238, 232, 220), (197, 182, 160), (49, 102, 80)),
        ((228, 236, 233), (176, 197, 189), (49, 102, 80)),
        ((240, 228, 216), (196, 164, 138), (120, 84, 52)),
        ((230, 226, 240), (176, 168, 203), (60, 58, 96)),
        ((236, 238, 224), (186, 196, 158), (66, 86, 52)),
    ]
    wall, floor, accent = palettes[index % len(palettes)]
    image = Image.new("RGB", (width, height), wall)
    draw = ImageDraw.Draw(image)

    # Floor line sits high enough to leave room for the caption card.
    horizon = int(height * 0.55)
    draw.rectangle([0, horizon, width, height], fill=floor)

    # Window: two panes, position and width vary with the frame.
    panel_w = int(width * (0.34 + 0.05 * (index % 3)))
    left = int(width * (0.10 + 0.04 * (index % 2)))
    top = int(height * 0.10)
    panel_h = int(height * 0.26)
    draw.rectangle([left, top, left + panel_w, top + panel_h],
                   fill=(246, 246, 240), outline=accent, width=8)
    draw.line([left + panel_w // 2, top, left + panel_w // 2, top + panel_h],
              fill=accent, width=6)

    # A sofa block and a hanging light: two more shapes to tell scenes apart.
    sofa_w = int(width * 0.52)
    sofa_h = int(height * 0.13)
    draw.rounded_rectangle(
        [width - sofa_w - int(width * 0.08), horizon - sofa_h,
         width - int(width * 0.08), horizon + int(height * 0.03)],
        radius=22, fill=accent)
    lamp_r = int(width * 0.09)
    draw.ellipse([left + panel_w - lamp_r, top + panel_h + int(height * 0.05),
                  left + panel_w + lamp_r, top + panel_h + int(height * 0.05) + lamp_r * 2],
                 fill=(250, 236, 180))
    # A rug line under the furniture, so frames three and up differ.
    if index % 2:
        draw.rectangle([int(width * 0.06), int(height * 0.66),
                        int(width * 0.94), int(height * 0.70)], fill=floor)

    # Top corner, not the bottom: the caption card owns the lower third.
    font = video._font("semibold", max(16, int(height * 0.013)))
    draw.text((int(width * 0.05), int(height * 0.03)), ILLUSTRATION_NOTES[0].upper(),
              font=font, fill=accent)
    tag = f"DEMO {index + 1:02d}"
    tw = draw.textlength(tag, font=font)
    draw.text((width - tw - int(width * 0.05), int(height * 0.03)), tag,
              font=font, fill=accent)
    image.save(path)
    return path


def demo_document() -> dict:
    """The fictional demo storyboard: five illustrative frames, no model calls."""
    size = video.STORYBOARD_FORMATS["vertical"]["size"]
    frames = [_illustrative_frame(i, size) for i in range(5)]
    brand = {
        "name": "Demo Agent",
        "agentName": "Demo Agent",
        "brokerage": "Fictional Brokerage",
        "email": "demo@example.invalid",
        "phone": "(555) 010-0100",
        "tagline": "A fictional listing built to show the video tool",
        "primary": "#316650",
        "accent": "#dcf763",
    }
    durations = allocation(len(frames), 30, cards=2)
    scenes = []
    lines = ["Step inside", "Light through the day", "Room to live",
             "The details matter", "See it in person"]
    badges = ["$425,000", "3 bed", "2 bath", "1,840 sq ft", "Demo, TX"]
    for index, frame in enumerate(frames):
        scenes.append({
            "id": f"scene_{index + 1}",
            "photoUrl": store.media_url(str(frame)),
            "seconds": durations[index],
            "headline": lines[index],
            "sub": badges[index],
            "motion": "in" if index % 2 == 0 else "out",
        })
    return {
        "name": "Demo reel · 9:16",
        "format": "vertical",
        "music": "warm",
        "targetSeconds": 30,
        "footer": "Illustrative demo · fictional listing",
        "scenes": scenes,
        "opening": {"enabled": True, "headline": "Maple Street, Demo", "sub": "Fictional listing",
                    "tagline": brand["tagline"]},
        "closing": {"enabled": True, "headline": "Schedule a showing", "sub": "(555) 010-0100",
                    "tagline": brand["tagline"]},
        "brand": brand,
        "demo": True,
    }


def demo_render() -> dict | None:
    """The newest finished demo render, if one is already on disk."""
    rows = [row for row in list_renders() if row.get("isDemo")]
    return rows[0] if rows else None


# --------------------------------------------------------------------------- #
# jobs
# --------------------------------------------------------------------------- #

def _spawn(job_id: str, runner, *args) -> None:
    """Run a render on a daemon thread that cannot leave the job `running`.

    `SystemExit` and `KeyboardInterrupt` are `BaseException`, so a runner that
    lets one escape would otherwise strand the job and the UI would poll it
    forever.
    """
    def target() -> None:
        try:
            runner(*args)
        except BaseException as exc:  # noqa: BLE001 - a dead thread must still settle
            traceback.print_exc()
            try:
                current = store.get_job(job_id)
                if current and current.get("status") in ("queued", "running"):
                    store.update_job(job_id, "failed",
                                     error=(str(exc) or exc.__class__.__name__)[:500])
            except Exception:  # noqa: BLE001 - nothing left to report to
                pass

    threading.Thread(target=target, daemon=True).start()


def _run_render(job_id: str, doc: dict, listing_id: str | None,
                property_id: str | None, campaign_id: str | None,
                brand_kit_id: str | None, render_id: str | None) -> None:
    store.update_job(job_id, "running",
                     result={"stage": "Preparing the storyboard", "progress": 0.02})
    try:
        asset = render_document(doc, property_id=property_id,
                                campaign_id=campaign_id,
                                brand_kit_id=brand_kit_id,
                                job_id=job_id, render_id=render_id)
    except Exception as exc:  # noqa: BLE001 - a job failure must never kill the app
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0, "asset": asset,
        "seconds": asset["metadata"]["seconds"],
        "url": asset["url"], "thumbnailUrl": asset["thumbnailUrl"],
    })


# --------------------------------------------------------------------------- #
# request models
# --------------------------------------------------------------------------- #

class SceneIn(BaseModel):
    id: str | None = None
    photoUrl: str
    photoId: str | None = None
    seconds: float = Field(4.0, ge=0.5, le=30)
    headline: str = ""
    sub: str = ""
    motion: str = "in"


class CardIn(BaseModel):
    enabled: bool = True
    headline: str = ""
    sub: str = ""
    tagline: str = ""


class BrandIn(BaseModel):
    id: str | None = None
    name: str = ""
    agentName: str = ""
    brokerage: str = ""
    email: str = ""
    phone: str = ""
    tagline: str = ""
    primary: str = "#316650"
    secondary: str = "#e9efe9"
    accent: str = "#dcf763"


class StoryboardIn(BaseModel):
    name: str = "Video"
    format: str = "vertical"
    music: str = "warm"
    targetSeconds: int = 30
    footer: str = ""
    scenes: list[SceneIn] = []
    opening: CardIn | None = None
    closing: CardIn | None = None
    brand: BrandIn = BrandIn()
    audio: str | None = None
    demo: bool = False


class RenderRequest(BaseModel):
    storyboard: StoryboardIn
    propertyId: str | None = None
    campaignId: str | None = None
    brandKitId: str | None = None
    listingId: str | None = None
    name: str | None = None


class DraftRequest(BaseModel):
    property: dict = {}
    brand: BrandIn = BrandIn()
    format: str = "vertical"
    duration: int = 30
    music: str = "warm"


def _mode(mode: str | None) -> str:
    return "demo" if mode == "demo" else "live"


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #

@router.get("/options")
def options() -> dict:
    """Everything the editor needs to render its controls, from one place."""
    return {
        "formats": [
            {"id": key, "label": spec["label"], "ratio": spec["ratio"],
             "size": list(spec["size"])}
            for key, spec in video.STORYBOARD_FORMATS.items()
        ],
        "durations": list(video.STORYBOARD_DURATIONS),
        "motions": [{"id": key, "label": video.MOTION_LABELS[key]}
                    for key in video.STORYBOARD_MOTIONS],
        "music": [{"id": key, "label": spec["label"]}
                  for key, spec in video.MUSIC_STYLES.items()],
        "limits": {
            "minScenes": 1,
            "maxScenes": MAX_SCENES,
            "minSceneSeconds": video.MIN_SCENE_S,
            "maxSceneSeconds": video.MAX_SCENE_S,
            "fadeSeconds": video.XFADE_S,
            "brandCardSeconds": video.BRAND_CARD_SECONDS,
            "maxUploadBytes": MAX_UPLOAD_BYTES,
            "audioSuffixes": sorted(AUDIO_SUFFIXES),
        },
        "supported": {"ffmpeg": video._ffmpeg() is not None},
    }


@router.post("/draft")
def draft(req: DraftRequest) -> dict:
    """A deterministic first cut for a property. No model, no render."""
    fmt = req.format if req.format in video.STORYBOARD_FORMATS else "vertical"
    target = req.duration if req.duration in video.STORYBOARD_DURATIONS else 30
    try:
        doc = draft_storyboard(req.property, _brand(req.brand.model_dump()), fmt,
                               target, req.music)
    except StoryboardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    doc["targetSeconds"] = target
    # The length the renderer will produce: scenes joined, plus each brand card
    # held minus the cross-fade into it.
    cards = int(bool(doc["opening"])) + int(bool(doc["closing"]))
    doc["expectedSeconds"] = round(
        video.scene_seconds(doc["scenes"])
        + cards * (video.BRAND_CARD_SECONDS - video.XFADE_S), 2)
    return {"storyboard": doc}


@router.post("/render")
def render(req: RenderRequest, mode: str | None = None) -> dict:
    """Queue a render; poll `GET /api/jobs/{jobId}` as the rest of the app does."""
    doc = req.storyboard.model_dump()
    doc["demo"] = _mode(mode) == "demo" or doc.get("demo", False)
    if req.name:
        doc["name"] = req.name
    try:
        # Validate before spending a job, so a bad document answers 422 at once
        # rather than failing a job the UI then has to interpret.
        _resolve_document(doc)
    except StoryboardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    job_id = store.new_job("workspace_video", req.listingId, None, {
        "storyboard": doc, "propertyId": req.propertyId,
        "campaignId": req.campaignId, "brandKitId": req.brandKitId,
        "mode": _mode(mode),
    })
    _spawn(job_id, _run_render, job_id, doc, req.listingId, req.propertyId,
           req.campaignId, req.brandKitId, None)
    return {"jobId": job_id, "status": "queued"}


@router.get("/renders")
def renders(mode: str | None = None) -> dict:
    """Finished renders on disk, newest first, filtered by mode."""
    wanted_demo = _mode(mode) == "demo"
    rows = [row for row in list_renders() if bool(row.get("isDemo")) == wanted_demo]
    return {"renders": rows}


@router.get("/demo")
def demo(mode: str | None = None) -> dict:
    """The seeded demo reel, or `null` so the client can offer to build it."""
    row = demo_render()
    return {"render": row}


@router.post("/demo")
def build_demo(mode: str | None = None) -> dict:
    """Build the demo reel once, locally; a second call reuses the file."""
    existing = demo_render()
    if existing:
        return {"jobId": None, "status": "done", "render": existing, "reused": True}
    doc = demo_document()
    job_id = store.new_job("workspace_video", None, None,
                           {"storyboard": doc, "demo": True, "mode": "demo"})
    _spawn(job_id, _run_render, job_id, doc, None, None, None, None, "demo-reel-1")
    return {"jobId": job_id, "status": "queued"}


@router.post("/audio")
def upload_audio(file: UploadFile = File(...)) -> dict:
    """Store a track for the music bed. Optional, size- and type-checked.

    The file is decoded with `ffprobe` before it is kept, so a mislabelled
    upload fails here rather than halfway through a render.
    """
    _ensure_dirs()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in AUDIO_SUFFIXES:
        raise HTTPException(status_code=422,
                            detail=f"unsupported audio type {suffix or '(none)'}; "
                                   f"use one of {sorted(AUDIO_SUFFIXES)}")
    blob = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(blob) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"the track is over the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")
    if not blob:
        raise HTTPException(status_code=422, detail="the uploaded file is empty")

    track_id = uuid.uuid4().hex[:12]
    path = AUDIO_DIR / f"{track_id}{suffix}"
    path.write_bytes(blob)
    seconds = _probe(path)
    if seconds is None:
        try:
            path.unlink()
        except OSError:
            pass
        raise HTTPException(status_code=422,
                            detail="that file did not decode as audio")
    return {
        "url": store.media_url(str(path)),
        "name": Path(file.filename or "track").stem[:80],
        "seconds": seconds,
    }


def _probe(path: Path) -> float | None:
    """Duration in seconds via ffprobe, or None when it is not an audio file."""
    import shutil
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return None
    try:
        return round(float(result.stdout.strip()), 2)
    except ValueError:
        return None


def list_renders() -> list[dict]:
    """Sidecar metadata for every finished render, newest first."""
    rows: list[dict] = []
    if not RENDER_DIR.exists():
        return rows
    for sidecar in RENDER_DIR.glob("*.json"):
        try:
            row = json.loads(sidecar.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        video_file = sidecar.with_suffix(".mp4")
        if not video_file.exists():
            continue
        rows.append({
            "id": row.get("id"),
            "assetId": row.get("assetId"),
            "name": row.get("name"),
            "format": row.get("format"),
            "music": row.get("music"),
            "seconds": row.get("seconds"),
            "sceneCount": row.get("sceneCount"),
            "url": row.get("url"),
            "thumbnailUrl": row.get("thumbnailUrl"),
            "propertyId": row.get("propertyId"),
            "campaignId": row.get("campaignId"),
            "isDemo": bool(row.get("isDemo")),
            "createdAt": row.get("createdAt"),
            "storyboard": row.get("storyboard"),
        })
    rows.sort(key=lambda row: str(row.get("createdAt") or ""), reverse=True)
    return rows
