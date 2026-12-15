"""Property facts, multichannel copy, photo uploads and website previews.

Mounted by the lead at `/api/workspace/content`. Nothing here writes the shared
workspace tables: a property, a copy asset or a photo reference is saved through
`/api/workspace/records/...` by the client, which is why every endpoint below is
a pure function of the body it is handed (plus, for a photo, one new file on
disk).

AI generation is opt-in per item. `useAI` is refused in demo mode, so a demo
never spends a gateway call and never passes template text off as live output.
"""

from __future__ import annotations

import io
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from . import config, gateway, store
from .workspace_content_copy import (
    AI_SYSTEM,
    CHANNELS,
    LANGUAGES,
    ai_user_prompt,
    analyze_facts,
    coerce_property,
    fact_profile,
    resolve_contact,
    screen_text,
    template_body,
    template_headline,
    template_notes,
    validate_item,
)
from .workspace_content_sites import THEMES, inline_images, render_site

router = APIRouter(prefix="/api/workspace/content", tags=["workspace-content"])

MODES = ("live", "demo")
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_PIXELS = 60_000_000
UPLOAD_MAX_EDGE = 2400
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,60}$")


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #

def _mode(value: str) -> str:
    if value not in MODES:
        raise HTTPException(status_code=422, detail="mode must be 'live' or 'demo'")
    return value


class PropertyBody(BaseModel):
    """A property as the client holds it. `portfolio` is the other saved records
    in the same workspace, used only for the internal comparison, never as a
    market statistic."""
    property: dict
    portfolio: list[dict] = Field(default_factory=list)
    brandKit: dict | None = None
    agent: dict | None = None


class TemplateCopyBody(BaseModel):
    property: dict
    channels: list[str] = Field(default_factory=lambda: list(CHANNELS))
    languages: list[str] = Field(default_factory=lambda: ["en", "es"])
    portfolio: list[dict] = Field(default_factory=list)
    brandKit: dict | None = None
    agent: dict | None = None


class AiCopyBody(BaseModel):
    property: dict
    channel: str
    language: str
    brandKit: dict | None = None
    agent: dict | None = None
    useAI: bool = False
    instructions: str = ""


class SiteBody(BaseModel):
    kind: str = Field("property", pattern="^(property|agent)$")
    theme: str = "editorial"
    language: str = Field("en", pattern="^(en|es)$")
    property: dict
    properties: list[dict] = Field(default_factory=list)
    brandKit: dict | None = None
    agent: dict | None = None
    siteCopy: dict | None = None


class AnnouncementBody(BaseModel):
    openHouse: str | None = None


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _channels(values: list[str]) -> list[str]:
    unknown = sorted({value for value in values if value not in CHANNELS})
    if unknown:
        raise HTTPException(status_code=422,
                            detail=f"unknown channel(s) {unknown}; use {sorted(CHANNELS)}")
    ordered = [key for key in CHANNELS if key in set(values)]
    if not ordered:
        raise HTTPException(status_code=422, detail="select at least one channel")
    return ordered


def _languages(values: list[str]) -> list[str]:
    unknown = sorted({value for value in values if value not in LANGUAGES})
    if unknown:
        raise HTTPException(status_code=422,
                            detail=f"unknown language(s) {unknown}; use {sorted(LANGUAGES)}")
    ordered = [key for key in ("en", "es") if key in set(values)]
    if not ordered:
        raise HTTPException(status_code=422, detail="select at least one language")
    return ordered


def _clean_model_text(text: str) -> str:
    body = (text or "").strip()
    if body.startswith("```"):
        body = body.strip("`")
        body = body.split("\n", 1)[1] if "\n" in body else ""
    return body.strip().strip('"').strip()


def _media_dir(mode: str, property_id: str) -> Path:
    path = config.DATA_DIR / "workspace" / mode / "photos" / property_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _site_copy(copy: dict | None) -> dict:
    copy = copy if isinstance(copy, dict) else {}
    return {
        "headline": str(copy.get("headline") or "")[:140],
        "intro": str(copy.get("intro") or "")[:900],
        "about": str(copy.get("about") or "")[:1200],
    }


def _item(channel: str, language: str, headline: str, body: str, *, source: str,
          notes: list[str] | None = None, model: str | None = None,
          edits: list | None = None) -> dict:
    item = {
        "channel": channel,
        "language": language,
        "headline": headline,
        "body": body,
        "source": source,
        "notes": notes or [],
        "issues": [],
        "model": model,
        "edits": edits or [],
    }
    item.update(validate_item(item))
    item.pop("issues", None)
    return item


# --------------------------------------------------------------------------- #
# catalogue
# --------------------------------------------------------------------------- #

@router.get("/catalog")
def catalog() -> dict:
    """What the tools can produce, so the UI never hard-codes a channel list."""
    return {
        "channels": [{"id": key, "label": spec["label"], "limit": spec["limit"],
                      "format": spec["format"]} for key, spec in CHANNELS.items()],
        "languages": [{"id": key, "label": value} for key, value in LANGUAGES.items()],
        "themes": [{"id": key, **spec} for key, spec in THEMES.items()],
        "limits": {"description": 8000, "feature": 120, "features": 40, "photos": 60},
    }


# --------------------------------------------------------------------------- #
# facts
# --------------------------------------------------------------------------- #

@router.post("/facts")
def facts(body: PropertyBody, mode: str = Query("live")) -> dict:
    _mode(mode)
    prop = coerce_property(body.property)
    if not prop:
        raise HTTPException(status_code=422, detail="a property record is required")
    return analyze_facts(prop, portfolio=body.portfolio, brand=body.brandKit,
                         agent=body.agent)


@router.post("/announcement")
def announcement(body: AnnouncementBody) -> dict:
    from .workspace_content_copy import validate_announcement

    info = validate_announcement(body.openHouse)
    moment = info["moment"]
    return {
        "ok": info["ok"],
        "hasTime": info["hasTime"],
        "value": moment.isoformat(timespec="minutes") if moment else None,
        "issues": info["issues"],
    }


# --------------------------------------------------------------------------- #
# copy
# --------------------------------------------------------------------------- #

@router.post("/copy/templates")
def copy_templates(body: TemplateCopyBody, mode: str = Query("live")) -> dict:
    """Deterministic templates. No gateway call, identical output every time."""
    _mode(mode)
    prop = coerce_property(body.property)
    if not prop:
        raise HTTPException(status_code=422, detail="a property record is required")
    channels = _channels(body.channels)
    languages = _languages(body.languages)
    f = fact_profile(prop)
    contact = resolve_contact(body.brandKit, body.agent)

    items: list[dict] = []
    for language in languages:
        for channel in channels:
            generated = template_body(channel, language, f, contact)
            headline = template_headline(channel, language, f)
            notes = template_notes(channel, f, contact, language)
            if channel == "event" and not generated:
                notes = [issue["message"] for issue in f["openHouse"]["issues"]] or \
                    ["No readable open house date is saved."]
            items.append(_item(channel, language, headline, generated,
                               source="template", notes=notes))
    return {
        "items": items,
        "propertyId": f["id"],
        "facts": analyze_facts(prop, portfolio=body.portfolio, brand=body.brandKit,
                               agent=body.agent),
        "deterministic": True,
    }


@router.post("/copy/ai")
def copy_ai(body: AiCopyBody, mode: str = Query("live")) -> dict:
    """One channel and language, generated once through the existing gateway.

    It is one item per request on purpose: a full matrix would be a dozen calls
    at ~10 s each, well past an HTTP request. The UI shows a spinner per channel
    and keeps every other item untouched. Demo mode refuses, because a demo must
    not spend a billed call.
    """
    _mode(mode)
    if body.channel not in CHANNELS:
        raise HTTPException(status_code=422, detail=f"unknown channel {body.channel!r}")
    if body.language not in LANGUAGES:
        raise HTTPException(status_code=422, detail=f"unknown language {body.language!r}")
    if not body.useAI:
        raise HTTPException(status_code=422,
                            detail="AI generation is opt-in; send useAI=true to confirm "
                                   "the gateway call")
    if mode == "demo":
        raise HTTPException(status_code=422,
                            detail="Demo mode uses the deterministic templates only and never "
                                   "calls the generation gateway. Switch to live mode to use AI.")
    prop = coerce_property(body.property)
    if not prop:
        raise HTTPException(status_code=422, detail="a property record is required")

    f = fact_profile(prop)
    if body.channel == "event" and not f["openHouse"]["ok"]:
        raise HTTPException(status_code=422, detail="Save a valid future open house date before generating an announcement.")
    contact = resolve_contact(body.brandKit, body.agent)
    prompt = ai_user_prompt(body.channel, body.language, prop, f, contact)
    if body.instructions.strip():
        prompt += ("\n\nThe agent asks for this emphasis where the facts support it: "
                   + body.instructions.strip()[:600])
    try:
        raw = gateway.chat(
            [{"role": "system", "content": AI_SYSTEM},
             {"role": "user", "content": prompt}],
            model=config.TEXT_MODEL, temperature=0.6, max_tokens=8000,
            reasoning_effort="low",
        )
        text = _clean_model_text(raw)
        if not text:
            raise gateway.GatewayError("the model returned an empty reply")
        audit = gateway.audit_copy(text)
    except gateway.GatewayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except config.MissingKey as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    headline = ""
    safe_text = audit["safe_text"]
    if body.channel == "website":
        first, _, rest = safe_text.partition("\n")
        headline, safe_text = first.strip()[:140], rest.strip()
        if not safe_text:
            safe_text, headline = first.strip(), template_headline("website", body.language, f)
    item = _item(body.channel, body.language, headline, safe_text,
                 source="ai", model=config.TEXT_MODEL, edits=audit["edits"],
                 notes=[note["message"] if isinstance(note, dict) else str(note)
                        for note in screen_text(audit["safe_text"])])
    item["draft"] = text
    item["audited"] = bool(audit["edits"])
    return item


# --------------------------------------------------------------------------- #
# photos
# --------------------------------------------------------------------------- #

@router.post("/photos")
def upload_photo(
    mode: str = Query("live"),
    propertyId: str = Query(..., min_length=1, max_length=60),
    file: UploadFile = File(...),
) -> dict:
    """Store one photo locally, re-encoded so no EXIF/GPS metadata survives.

    The photo is not attached to a property by this endpoint -- it returns the
    `WorkspacePhoto` the client appends to the record it then saves through the
    shared records API.
    """
    _mode(mode)
    if not SAFE_ID.match(propertyId):
        raise HTTPException(status_code=422,
                            detail="propertyId must be 1-60 characters of letters, digits, "
                                   "'_' or '-'")
    content_type = (file.content_type or "").lower()
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(status_code=422, detail="only image files can be uploaded")

    blob = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(blob) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"that file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not blob:
        raise HTTPException(status_code=422, detail="the uploaded file is empty")

    try:
        with Image.open(io.BytesIO(blob)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(blob)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=422, detail="that image is too large to process")
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                background = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            else:
                image = image.convert("RGB")
            image.thumbnail((UPLOAD_MAX_EDGE, UPLOAD_MAX_EDGE), Image.LANCZOS)
            buffer = io.BytesIO()
            # Re-encoding drops EXIF entirely: an unmodified phone photo carries
            # the seller's GPS coordinates into anything it is published in.
            image.save(buffer, format="JPEG", quality=88, optimize=True, progressive=True)
            width, height = image.size
    except HTTPException:
        raise
    except Image.DecompressionBombError as exc:
        raise HTTPException(status_code=422, detail="that image is too large to process") from exc
    except Exception as exc:  # noqa: BLE001 - bad bytes are a client error, not a crash
        raise HTTPException(status_code=422,
                            detail=f"that file could not be read as an image ({exc})") from exc

    photo_id = f"{propertyId}_{uuid.uuid4().hex[:8]}"
    directory = _media_dir(mode, propertyId)
    path = directory / f"{photo_id}.jpg"
    path.write_bytes(buffer.getvalue())

    return {
        "id": photo_id,
        "url": store.media_url(str(path)),
        "originalUrl": store.media_url(str(path)),
        "editedUrl": None,
        "disclosure": None,
        "width": width,
        "height": height,
        "bytes": path.stat().st_size,
        "note": "Re-encoded locally at up to 2400 px with all metadata removed.",
    }


@router.delete("/photos/{photo_id}")
def delete_photo(photo_id: str, mode: str = Query("live"),
                 propertyId: str = Query(..., min_length=1, max_length=60)) -> dict:
    _mode(mode)
    if not SAFE_ID.match(propertyId) or not SAFE_ID.match(photo_id):
        raise HTTPException(status_code=422, detail="invalid photo or property id")
    directory = _media_dir(mode, propertyId)
    target = directory / f"{photo_id}.jpg"
    if not target.is_file():
        raise HTTPException(status_code=404, detail="photo not found")
    root = (config.DATA_DIR / "workspace").resolve()
    if root not in target.resolve().parents:
        raise HTTPException(status_code=422, detail="that path is not a workspace photo")
    target.unlink()
    return {"ok": True, "removed": store.media_url(str(target))}


# --------------------------------------------------------------------------- #
# websites
# --------------------------------------------------------------------------- #

@router.post("/site")
def site_preview(body: SiteBody, mode: str = Query("live")) -> dict:
    """The HTML for the sandboxed iframe preview, plus what it could not show."""
    _mode(mode)
    prop = coerce_property(body.property)
    if not prop:
        raise HTTPException(status_code=422, detail="a property record is required")
    portfolio = [coerce_property(item) for item in body.properties if isinstance(item, dict)]
    try:
        rendered = render_site(
            kind=body.kind, prop=prop, properties=[p for p in portfolio if p],
            brand=body.brandKit, agent=body.agent, theme=body.theme,
            language=body.language, copy=_site_copy(body.siteCopy),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "html": rendered["html"],
        "warnings": rendered["warnings"],
        "photos": rendered["photos"],
        "theme": body.theme,
        "kind": body.kind,
        "language": body.language,
    }


@router.post("/site/export")
def site_export(body: SiteBody, mode: str = Query("live")) -> Response:
    """The same page as a single downloadable file with images embedded.

    Images are read from local disk as data URIs rather than fetched, so the
    export works offline and never requests a third-party URL. A gallery over
    the embed limit keeps those `<img>` paths as-is, and the filename says so.
    """
    _mode(mode)
    prop = coerce_property(body.property)
    if not prop:
        raise HTTPException(status_code=422, detail="a property record is required")
    portfolio = [coerce_property(item) for item in body.properties if isinstance(item, dict)]
    try:
        rendered = render_site(
            kind=body.kind, prop=prop, properties=[p for p in portfolio if p],
            brand=body.brandKit, agent=body.agent, theme=body.theme,
            language=body.language, copy=_site_copy(body.siteCopy),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    document, embedded = inline_images(rendered["html"])
    slug = re.sub(r"[^a-z0-9]+", "-", (prop.get("address") or prop.get("city") or "property").lower())
    slug = slug.strip("-")[:48] or "property"
    filename = f"{body.kind}-site-{slug}-{body.theme}-{body.language}.html"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Embedded-Images": str(embedded),
        "X-Page-Photos": str(rendered["photos"]),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(document, media_type="text/html; charset=utf-8", headers=headers)
