"""Campaign asset building, rebranding and ZIP export.

`documents()` renders one campaign into per-channel files on disk and returns
the `CreativeAsset` records the store will hold; `rebrand()` re-renders the
deterministic ones in a different brand kit and marks edited/AI assets stale;
`export_zip()` packs the files the module already wrote, with no network read.

Asset provenance lives in `metadata`, and three fields decide what happens on a
rebrand:

* `generator` -- `"template"` or `"ai"`;
* `generatedContent` -- exactly what the template produced;
* `disclosure` -- the honest caption shown with the asset.

An asset whose `content` no longer equals `generatedContent` has been edited by
the person, and a rebrand must not overwrite that work: the asset is marked
`stale` and left alone.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .workspace_campaign_engine import (
    CHANNELS,
    Brand,
    Facts,
    campaign_dir,
    canonical_channel,
    caption_for,
    email_content,
    esc,
    facts_from,
    iso_now,
    plan_copy,
    remove_file,
    schedule_days,
    short_hash,
    write_text,
)
from .workspace_campaign_render import render

MAX_ZIP_BYTES = 64 * 1024 * 1024
MAX_VIDEO_BYTES = 20 * 1024 * 1024

# Marks an asset this module produced. A campaign can also reference assets the
# library already held (the demo seed does), and those must never be rebuilt,
# rebranded or exported as if the generator had written them.
ENGINE = "campaign"


def is_generated(asset: dict) -> bool:
    return (asset.get("metadata") or {}).get("engine") == ENGINE


# ---------------------------------------------------------------------------
# disclosure
# ---------------------------------------------------------------------------

def disclosure_text(campaign: dict, facts: Facts, source: str, language: str) -> str:
    """What the asset says about itself. Never implies more than happened."""
    if campaign.get("isDemo") or facts.is_demo:
        return ("Illustrative demo artwork: a fictional property drawn on this machine. "
                "Not a photograph of any real home." if language == "en" else
                "Arte de demostración: una propiedad ficticia generada en esta máquina. "
                "No es la fotografía de una casa real.")
    if source == "ai":
        return ("Copy written with the AI model and reviewed for fair-housing language. "
                "Facts still need checking before publication." if language == "en" else
                "Texto redactado con el modelo de IA y revisado por lenguaje de vivienda "
                "justa. Confirma los datos antes de publicar.")
    return ("Template artwork generated locally from the saved property facts. "
            "Not published." if language == "en" else
            "Pieza generada localmente a partir de los datos guardados. Sin publicar.")


def _asset_id(campaign_id: str, channel: str) -> str:
    raw = f"{campaign_id}-{channel}".lower()
    cleaned = re.sub(r"[^a-z0-9._:-]+", "-", raw).strip("-")
    return cleaned[:120]


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------

def asset_for(mode: str, campaign: dict, prop: dict, brand_record: dict | None,
              channel: str, *, ai_copy: dict | None = None,
              existing: dict | None = None) -> dict:
    """Render one channel to files and return its CreativeAsset record (unsaved)."""
    spec = CHANNELS[channel]
    facts = facts_from(prop)
    brand = _brand(brand_record)
    copy = plan_copy(campaign, facts, brand, ai_copy=ai_copy)
    source = copy.get("source") or "template"
    language = copy["language"]
    disclosure = disclosure_text(campaign, facts, source, language)
    document, svg = render(channel, copy, facts, brand, disclosure, language, campaign)
    content = caption_for(channel, copy, facts)
    if channel == "email":
        mail = email_content(copy, facts)
        content = f"{mail['subject']}\n\n{mail['greeting']}\n\n{mail['body']}\n\n{mail['cta']}"

    directory = campaign_dir(mode, str(campaign["id"]))
    html_name = f"{channel}.html"
    svg_name = f"{channel}.svg"
    previous = existing or {}
    html_url = write_text(directory, html_name, document)
    svg_url = write_text(directory, svg_name, svg)

    layers = [
        {"name": "headline", "text": copy["headline"]},
        {"name": "message", "text": copy["message"][:400]},
        {"name": "cta", "text": copy["cta"]},
        {"name": "status", "text": copy["status"]},
    ]
    if copy["specs"]:
        layers.insert(1, {"name": "specs", "text": copy["specs"]})
    if copy["price"]:
        layers.insert(2, {"name": "price", "text": copy["price"]})

    return {
        "id": _asset_id(str(campaign["id"]), channel),
        "name": f"{campaign.get('name') or 'Campaign'} — {spec['label']}",
        "kind": spec["kind"],
        "agentId": campaign.get("agentId"),
        "propertyId": campaign.get("propertyId"),
        "campaignId": str(campaign["id"]),
        "brandKitId": campaign.get("brandKitId") or (brand_record or {}).get("id"),
        "status": "ready",
        "url": html_url,
        "thumbnailUrl": svg_url,
        "content": content,
        "metadata": {
            "engine": ENGINE,
            "template": spec["template"],
            "channel": channel,
            "channelLabel": spec["label"],
            "ratio": spec["ratio"],
            "formatStyle": f"{spec['size'][0]}x{spec['size'][1]}" if spec["size"] else "text",
            "language": language,
            "disclosure": disclosure,
            "generator": source,
            "generatedContent": content,
            "brandKitId": campaign.get("brandKitId"),
            "brandSnapshot": {
                "primary": brand.primary, "secondary": brand.secondary,
                "accent": brand.accent, "headingFont": brand.heading,
                "bodyFont": brand.body, "name": brand.name,
            },
            "facts": {
                "address": facts.address, "city": facts.city, "state": facts.state,
                "status": facts.status, "price": facts.price, "beds": facts.beds,
                "baths": facts.baths, "sqft": facts.sqft,
                "photoCount": facts.photo_count, "openHouse": facts.open_house,
            },
            "layers": layers,
            "files": {"html": html_name, "svg": svg_name},
            "editable": ["headline", "message", "cta", "price", "specs"],
            "synthetic": bool(campaign.get("isDemo")),
            "layoutSeed": short_hash(str(campaign["id"]), channel),
        },
        "favorite": bool(previous.get("favorite")),
        "sourceAssetId": previous.get("sourceAssetId"),
        "version": int(previous.get("version") or 0) + 1,
        "isDemo": bool(campaign.get("isDemo")),
    }


def _brand(record: dict | None) -> Brand:
    from .workspace_campaign_engine import brand_from
    return brand_from(record)


def mark_video(asset: dict) -> dict:
    """Stamp a video asset rendered by the video module as campaign output."""
    metadata = dict(asset.get("metadata") or {})
    metadata["engine"] = ENGINE
    metadata.setdefault("channel", "video")
    metadata.setdefault("generatedContent", asset.get("content") or "")
    return {**asset, "metadata": metadata}


def failed_asset(campaign: dict, channel: str, existing: dict | None,
                 message: str) -> dict:
    """A recorded failure with its reason, so the UI can offer only that retry."""
    spec = CHANNELS[channel]
    previous = existing or {}
    return {
        "id": _asset_id(str(campaign["id"]), channel),
        "name": f"{campaign.get('name') or 'Campaign'} — {spec['label']}",
        "kind": spec["kind"],
        "agentId": campaign.get("agentId"),
        "propertyId": campaign.get("propertyId"),
        "campaignId": str(campaign["id"]),
        "brandKitId": campaign.get("brandKitId"),
        "status": "failed",
        "url": previous.get("url"),
        "thumbnailUrl": previous.get("thumbnailUrl"),
        "content": "",
        "metadata": {
            "engine": ENGINE,
            "template": spec["template"], "channel": channel,
            "channelLabel": spec["label"], "error": message[:300],
            "generator": "template", "brandKitId": campaign.get("brandKitId"),
            "disclosure": "This output failed to build.",
        },
        "favorite": bool(previous.get("favorite")),
        "sourceAssetId": previous.get("sourceAssetId"),
        "version": int(previous.get("version") or 0) + 1,
        "isDemo": bool(campaign.get("isDemo")),
    }


def plan_channels(campaign: dict, *, include_video: bool = False) -> list[str]:
    keys: list[str] = []
    for raw in campaign.get("channels") or []:
        key = canonical_channel(raw)
        if key and key != "video" and key not in keys:
            keys.append(key)
    if not keys:
        keys = ["instagram", "facebook", "email"]
    if "print" not in keys and any(
        canonical_channel(c) == "print" for c in (campaign.get("channels") or [])
    ):
        keys.append("print")
    if include_video:
        keys.append("video")
    return keys


# ---------------------------------------------------------------------------
# rebrand
# ---------------------------------------------------------------------------

def edited(asset: dict) -> bool:
    metadata = asset.get("metadata") or {}
    if metadata.get("generator") == "ai":
        return True
    generated = metadata.get("generatedContent")
    return bool(generated is not None and asset.get("content") != generated)


def rebrand_plan(campaign: dict, props: dict[str, dict], brand_record: dict | None,
                 assets: list[dict], mode: str) -> dict:
    """What a rebrand would do, before doing it: `updated`, `kept`, `stale`.

    Deterministic assets that nobody touched are re-rendered now; edited or
    AI-drafted assets are marked stale and their content is preserved.
    """
    prop = props.get(str(campaign.get("propertyId") or ""))
    brand_id = (brand_record or {}).get("id")
    updated: list[dict] = []
    kept: list[str] = []
    stale: list[str] = []
    for asset in assets:
        metadata = asset.get("metadata") or {}
        channel = metadata.get("channel")
        if channel not in CHANNELS or channel == "video" or not is_generated(asset):
            kept.append(asset["id"])
            continue
        if edited(asset):
            stale.append(asset["id"])
            continue
        if metadata.get("brandKitId") == brand_id and brand_id:
            kept.append(asset["id"])
            continue
        if prop is None:
            continue
        rebuilt = asset_for(mode, campaign, prop, brand_record, channel, existing=asset)
        rebuilt["brandKitId"] = brand_id
        rebuilt["metadata"]["brandKitId"] = brand_id
        updated.append(rebuilt)
    return {"updated": updated, "kept": kept, "stale": stale}


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------

_README = """AI Marketing Studio — campaign export
=====================================

Campaign : {name}
Mode     : {mode}
Exported : {when}

{disclosure}

Files
-----
{files}

How these were made
-------------------
{provenance}

What this export is not
-----------------------
- Nothing here has been published. Posting, emailing and printing are the
  agent's own steps.
- Photos are embedded as data URIs so each file opens on its own, but the
  export contains no archive of the original photography.
- Confirm property facts, photo rights, licensing details and brokerage review
  before anything goes out.
"""


def export_zip(mode: str, campaign: dict, assets: list[dict]) -> tuple[bytes, str]:
    """Build the ZIP from local files. Returns (bytes, filename)."""
    directory = campaign_dir(mode, str(campaign["id"]))
    buffer = io.BytesIO()
    files: list[str] = []
    generators: set[str] = set()
    disclosure = ("Fictional demo content: a made-up property and artwork drawn on this "
                  "machine." if campaign.get("isDemo") else
                  "Rendered locally from the saved campaign brief and property facts.")

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for asset in assets:
            metadata = asset.get("metadata") or {}
            channel = str(metadata.get("channel") or "asset")
            generators.add(str(metadata.get("generator") or "template"))
            stem = _slug(asset.get("name") or channel)
            stored = metadata.get("files") if isinstance(metadata.get("files"), dict) else {}
            html_name = stored.get("html") or f"{channel}.html"
            svg_name = stored.get("svg") or f"{channel}.svg"
            for name, suffix, folder in ((html_name, ".html", "documents"),
                                         (svg_name, ".svg", "artwork")):
                path = directory / name
                if not path.is_file():
                    continue
                try:
                    archive.write(path, f"{folder}/{stem}{suffix}")
                except OSError:
                    continue
                files.append(f"{folder}/{stem}{suffix}")
            text = asset.get("content") or ""
            if text and asset.get("kind") in ("copy", "design", "print", "website",
                                              "presentation"):
                archive.writestr(f"copy/{stem}.txt", text)
                files.append(f"copy/{stem}.txt")
            if channel == "video":
                path = media_path(asset.get("url")) or media_path(asset.get("thumbnailUrl"))
                if path and path.is_file() and path.stat().st_size <= MAX_VIDEO_BYTES:
                    archive.write(path, f"video/{path.name}")
                    files.append(f"video/{path.name}")

        manifest = {
            "campaign": {key: campaign.get(key) for key in (
                "id", "name", "objective", "direction", "language", "channels",
                "duration", "cta", "status", "createdAt", "updatedAt", "isDemo")},
            "brief": campaign.get("brief"),
            "plan": schedule_days(campaign),
            "assets": [
                {
                    "id": asset.get("id"), "name": asset.get("name"),
                    "kind": asset.get("kind"), "status": asset.get("status"),
                    "version": asset.get("version"),
                    "channel": (asset.get("metadata") or {}).get("channel"),
                    "template": (asset.get("metadata") or {}).get("template"),
                    "generator": (asset.get("metadata") or {}).get("generator"),
                    "disclosure": (asset.get("metadata") or {}).get("disclosure"),
                    "files": (asset.get("metadata") or {}).get("files"),
                }
                for asset in assets
            ],
            "mode": mode,
            "exportedAt": iso_now(),
            "published": False,
        }
        archive.writestr("manifest.json", json.dumps(manifest, indent=1, default=str))
        files.append("manifest.json")

        provenance = (
            "Every document and SVG was rendered locally by api/workspace_campaign_render.py "
            "from the campaign brief and the saved property facts."
            + (" Some copy came from the AI model and passed the fair-housing audit."
               if "ai" in generators else
               " All copy is deterministic template output; no model was called.")
        )
        archive.writestr("README.txt", _README.format(
            name=campaign.get("name") or "Campaign", mode=mode, when=iso_now(),
            disclosure=disclosure,
            files="\n".join(f"  {name}" for name in files) or "  (no files)",
            provenance=provenance,
        ))

    blob = buffer.getvalue()
    if len(blob) > MAX_ZIP_BYTES:
        raise ValueError("the export is larger than the 64 MB limit")
    filename = f"{_slug(campaign.get('name') or 'campaign')}-{mode}.zip"
    return blob, filename


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return (text or "campaign")[:60]


def media_path(url: Any) -> Path | None:
    if not isinstance(url, str) or not url.startswith("/media/") or ".." in url:
        return None
    root = config.DATA_DIR.resolve()
    try:
        path = (root / url[len("/media/"):]).resolve()
    except (OSError, ValueError):
        return None
    if root != path and root not in parents(root, path):
        return None
    return path


def parents(root: Path, path: Path) -> list[Path]:
    return list(path.parents)
