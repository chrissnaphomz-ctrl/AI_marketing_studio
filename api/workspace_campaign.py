"""`/api/workspace` campaign routes and the Snappy assistant.

The lead mounts this module's `router` alongside `workspace.router`:

    from . import workspace, workspace_campaign
    app.include_router(workspace.router)
    app.include_router(workspace_campaign.router)

Routes (all under `/api/workspace`, `?mode=live|demo`):

    POST /campaigns/validate                     body: campaign draft -> issues
    POST /campaigns/generate                     -> {jobId} | 422 with the real blocker
    POST /campaigns/{id}/assets/{assetId}/retry  -> {jobId}: rebuilds one asset only
    POST /campaigns/{id}/rebrand                 -> updated / kept / stale asset ids
    GET  /campaigns/{id}/export                 -> ZIP of local files
    GET  /campaigns/{id}/preview                -> brief facts, plan, issues, assets
    POST /assistant                              -> grounded reply + allowlisted actions
    POST /assistant/actions                      -> performs a cheap action for real

Generation runs as a `store.new_job` background job so the browser polls the
existing `GET /api/jobs/{id}` at 2 s. Each asset is saved the moment it exists:
a failure half-way leaves `status: partial` on the campaign with the failed
asset carrying its own message, and the retry route rebuilds only that one.

The AI path is opt-in (`useAI`) and refused in demo mode. It is two calls, one
draft and one fair-housing audit, both through the existing gateway.
"""

from __future__ import annotations

import json
import re
import threading
import time
import traceback
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import config, store
from . import workspace_store as ws
from .workspace_campaign_build import (
    asset_for,
    export_zip,
    failed_asset,
    is_generated,
    mark_video,
    plan_channels,
    rebrand_plan,
)
from .workspace_campaign_engine import (
    CHANNELS,
    DEFAULT_CHANNELS,
    brand_from,
    canonical_channel,
    caption_for,
    facts_from,
    has_errors,
    plan_copy,
    schedule_days,
    validate_campaign,
)
from .workspace_content_copy import screen_text

router = APIRouter(prefix="/api/workspace", tags=["workspace-campaign"])

LANGUAGES = ("en", "es")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _mode(value: str | None) -> str:
    try:
        return ws.check_mode(value)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _campaign(mode: str, campaign_id: str) -> tuple[dict, dict]:
    try:
        campaign = ws.get_record(mode, "campaigns", campaign_id)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if campaign is None:
        raise HTTPException(status_code=404, detail="campaign not found")
    return campaign, ws.get_state(mode)


def _context(campaign: dict, state: dict) -> tuple[dict, dict | None]:
    prop = next((p for p in state["properties"]
                 if p.get("id") == campaign.get("propertyId")), None)
    if prop is None:
        raise HTTPException(status_code=422,
                            detail="the campaign's property is not in this workspace")
    brand = next((k for k in state["brandKits"]
                  if k.get("id") == campaign.get("brandKitId")), None)
    if brand is None:
        brand = next((k for k in state["brandKits"]
                      if k.get("id") == state.get("activeBrandKitId")), None)
    return prop, brand


def _assets(mode: str, campaign_id: str) -> list[dict]:
    """Assets this module generated for the campaign.

    A campaign may also point at library assets the seed attached (the demo
    does); those are not the generator's to rebuild or export as its own output.
    """
    return [a for a in ws.list_records(mode, "assets")
            if a.get("campaignId") == campaign_id and is_generated(a)]


def _settle(mode: str, campaign_id: str) -> str:
    """Derive the campaign status from its assets and persist it.

    `assetIds` keeps any library assets the campaign already referenced and adds
    the generated ones, so a rebrand or export never silently unlinks work the
    person attached by hand.
    """
    generated = _assets(mode, campaign_id)
    statuses = {a.get("status") for a in generated}
    if not generated:
        status = "draft"
    elif statuses <= {"ready"}:
        status = "ready"
    elif "ready" in statuses:
        status = "partial"
    elif "failed" in statuses:
        status = "failed"
    else:
        status = "draft"
    current = ws.get_record(mode, "campaigns", campaign_id) or {}
    previous = set(current.get("assetIds") or [])
    ids = [a["id"] for a in generated]
    for asset_id in previous:
        if asset_id in ids:
            continue
        known = ws.get_record(mode, "assets", asset_id)
        if known is not None:
            ids.append(asset_id)
    ws.patch_record(mode, "campaigns", campaign_id,
                    {"status": status, "assetIds": ids})
    return status


def _spawn(job_id: str, runner, *args) -> None:
    """Daemon thread that cannot leave the job in `running` if it crashes."""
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


def _stage(job_id: str, stage: str, progress: float) -> None:
    store.update_job(job_id, "running",
                     result={"stage": stage, "progress": round(min(0.99, progress), 3)})


# --------------------------------------------------------------------------- #
# generation job
# --------------------------------------------------------------------------- #

def _run_generate(job_id: str, mode: str, campaign_id: str, render_video: bool,
                  use_ai: bool) -> None:
    _stage(job_id, "Reading the campaign brief", 0.04)
    campaign = ws.get_record(mode, "campaigns", campaign_id)
    if campaign is None:
        store.update_job(job_id, "failed", error="campaign not found")
        return
    state = ws.get_state(mode)
    issues = validate_campaign(campaign, state)
    if has_errors(issues):
        message = next(i["message"] for i in issues if i["level"] == "error")
        ws.patch_record(mode, "campaigns", campaign_id, {"status": "failed"})
        store.update_job(job_id, "failed", error=message)
        return

    try:
        prop, brand = _context(campaign, state)
    except HTTPException as exc:
        store.update_job(job_id, "failed", error=str(exc.detail))
        return

    facts = facts_from(prop)
    brand_obj = brand_from(brand)
    language = campaign.get("language") if campaign.get("language") in LANGUAGES else "en"
    base_copy = plan_copy(campaign, facts, brand_obj)
    channels = plan_channels(campaign)
    outputs = channels + (["video"] if render_video else [])

    ws.patch_record(mode, "campaigns", campaign_id, {"status": "generating"})

    ai_copy: dict | None = None
    ai_log: dict | None = None
    ai_error: str | None = None
    if use_ai:
        if mode == "demo":
            ai_error = ("Demo mode is local only; the deterministic templates were used "
                        "instead of a model call.")
        else:
            _stage(job_id, "Drafting copy with the AI model", 0.10)
            try:
                from . import workspace_campaign_ai

                result = workspace_campaign_ai.enhance(campaign, base_copy,
                                                     _facts_dict(facts), channels,
                                                     model=config.TEXT_MODEL)
                ai_copy = result["copy"]
                ai_log = {"edits": result["audit"],
                          "applied": result["auditApplied"],
                          "model": config.TEXT_MODEL}
                if ai_copy.get("headline") or ai_copy.get("message"):
                    ws.patch_record(mode, "campaigns", campaign_id, {
                        "brief": {
                            **(campaign.get("brief") or {}),
                            "headline": ai_copy.get("headline") or
                            (campaign.get("brief") or {}).get("headline", ""),
                            "message": ai_copy.get("message") or
                            (campaign.get("brief") or {}).get("message", ""),
                            "sellingPoints": ai_copy.get("sellingPoints") or
                            (campaign.get("brief") or {}).get("sellingPoints", []),
                        },
                    })
            except Exception as exc:  # noqa: BLE001 - one bad reply is not a dead job
                ai_error = str(exc)[:300]
                _stage(job_id, "AI copy failed; using the templates", 0.12)

    failures: list[str] = []
    saved_ids: list[str] = []
    started = time.time()

    for index, channel in enumerate(outputs):
        progress = 0.16 + 0.78 * (index / max(1, len(outputs)))
        existing = next((a for a in _assets(mode, campaign_id)
                         if (a.get("metadata") or {}).get("channel") == channel), None)
        if channel == "video":
            _stage(job_id, "Rendering the campaign video", progress)
            asset, failure = _video(mode, campaign, prop, brand, existing)
            if not failure and asset:
                asset = ws.save_record(mode, "assets", asset)
        else:
            _stage(job_id, f"Building the {CHANNELS[channel]['label'].lower()}", progress)
            try:
                asset = asset_for(mode, campaign, prop, brand, channel,
                                  ai_copy=ai_copy, existing=existing)
                asset = ws.save_record(mode, "assets", asset)
                failure = None
            except Exception as exc:  # noqa: BLE001 - recorded, then continue
                asset = ws.save_record(
                    mode, "assets",
                    failed_asset(campaign, channel, existing, str(exc)))
                failure = str(exc)[:300]
        if asset:
            saved_ids.append(asset["id"])
        if failure:
            failures.append(f"{channel}: {failure}")

    status = _settle(mode, campaign_id)
    result = {
        "campaignId": campaign_id,
        "status": status,
        "assetIds": saved_ids,
        "channels": outputs,
        "failed": failures,
        "ai": ai_log,
        "aiError": ai_error,
        "seconds": round(time.time() - started, 1),
    }
    store.update_job(job_id, "done" if status != "failed" else "failed",
                     result=result,
                     error="; ".join(failures)[:500] if status == "failed" else None)


def _facts_dict(facts: Any) -> dict:
    return {
        "address": facts.address, "city": facts.city, "state": facts.state,
        "status": facts.status, "price": facts.price, "beds": facts.beds,
        "baths": facts.baths, "sqft": facts.sqft, "description": facts.description,
        "features": facts.features, "photos": facts.photo_urls,
        "openHouse": facts.open_house,
    }


def _video(mode: str, campaign: dict, prop: dict, brand: dict | None,
           existing: dict | None) -> tuple[dict | None, str | None]:
    """Delegate to `workspace_video.render_campaign_video`; never fake a video."""
    try:
        from . import workspace_video
    except Exception as exc:  # noqa: BLE001 - the video module may not be merged
        return None, f"the video renderer is unavailable ({exc})"
    try:
        asset = workspace_video.render_campaign_video(mode, campaign, prop,
                                                      dict(brand or {}))
    except Exception as exc:  # noqa: BLE001 - ffmpeg missing, no photos, etc.
        saved = ws.save_record(mode, "assets",
                               failed_asset(campaign, "video", existing, str(exc)))
        return saved, str(exc)[:300]
    asset = mark_video(asset)
    asset["id"] = str(existing["id"]) if existing and existing.get("id") else asset["id"]
    return asset, None


# --------------------------------------------------------------------------- #
# HTTP models
# --------------------------------------------------------------------------- #

class GenerateRequest(BaseModel):
    campaignId: str = Field(..., min_length=1, max_length=128)
    renderVideo: bool = False
    useAI: bool = False


# --------------------------------------------------------------------------- #
# campaigns
# --------------------------------------------------------------------------- #

@router.post("/campaigns/validate")
def validate(body: Any = Body(default=None), mode: str | None = "live") -> dict:
    """Validate an unsaved draft so the form can explain a blocker before saving."""
    mode = _mode(mode)
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="body must be a campaign object")
    issues = validate_campaign(body, ws.get_state(mode))
    return {"ok": not has_errors(issues), "issues": issues}


@router.post("/campaigns/generate")
def generate(req: GenerateRequest, mode: str | None = "live") -> dict:
    """Start a progressive generation job; poll `GET /api/jobs/{id}`.

    A campaign that cannot produce a truthful asset is refused here with the
    actual reason, not with a job that fails three seconds later.
    """
    mode = _mode(mode)
    campaign, state = _campaign(mode, req.campaignId)
    issues = validate_campaign(campaign, state)
    if has_errors(issues):
        raise HTTPException(status_code=422,
                            detail=next(i["message"] for i in issues
                                        if i["level"] == "error"))
    use_ai = bool(req.useAI) and mode != "demo"
    job_id = store.new_job("campaign_generate", None, None,
                           {"campaignId": req.campaignId,
                            "renderVideo": bool(req.renderVideo),
                            "useAI": use_ai, "mode": mode})
    _spawn(job_id, _run_generate, job_id, mode, req.campaignId,
           bool(req.renderVideo), use_ai)
    return {
        "jobId": job_id, "status": "queued", "mode": mode,
        "channels": plan_channels(campaign) + (["video"] if req.renderVideo else []),
        "issues": issues,
        "aiRequested": bool(req.useAI),
        "aiEnabled": use_ai,
        "aiNotice": ("Demo mode is fully local: this generation uses the deterministic "
                     "templates, not the model." if req.useAI and mode == "demo" else ""),
    }


@router.get("/campaigns/{campaign_id}/preview")
def preview(campaign_id: str, mode: str | None = "live") -> dict:
    mode = _mode(mode)
    campaign, state = _campaign(mode, campaign_id)
    issues = validate_campaign(campaign, state)
    assets = _assets(mode, campaign_id)
    prop = next((p for p in state["properties"]
                 if p.get("id") == campaign.get("propertyId")), None)
    brand = next((k for k in state["brandKits"]
                  if k.get("id") == campaign.get("brandKitId")), None)
    language = campaign.get("language") if campaign.get("language") in LANGUAGES else "en"
    planned = []
    for channel in plan_channels(campaign):
        spec = CHANNELS[channel]
        recorded = next((a for a in assets
                         if (a.get("metadata") or {}).get("channel") == channel), None)
        planned.append({
            "channel": channel, "label": spec["label"], "kind": spec["kind"],
            "template": spec["template"], "ratio": spec["ratio"],
            "status": recorded.get("status") if recorded else "planned",
            "assetId": recorded.get("id") if recorded else None,
        })
    brief = campaign.get("brief") or {}
    if prop is not None:
        filled = plan_copy(campaign, facts_from(prop), brand_from(brand))
        brief = {
            "message": brief.get("message") or filled["message"],
            "headline": brief.get("headline") or filled["headline"],
            "sellingPoints": brief.get("sellingPoints") or filled["sellingPoints"],
            "concept": brief.get("concept") or "",
            "schedule": brief.get("schedule") or [],
            "requirements": brief.get("requirements") or [],
        }
    return {
        "campaign": campaign,
        "issues": issues,
        "assets": assets,
        "planned": planned,
        "brief": brief,
        "schedule": schedule_days(campaign),
        "facts": _facts_dict(facts_from(prop)) if prop else None,
        "brand": {
            "name": (brand or {}).get("name"), "primary": (brand or {}).get("primary"),
            "secondary": (brand or {}).get("secondary"),
            "accent": (brand or {}).get("accent"),
        } if brand else None,
        "exportUrl": f"/api/workspace/campaigns/{campaign_id}/export?mode={mode}",
    }


def _run_retry(job_id: str, mode: str, campaign_id: str, asset_id: str,
               channel: str) -> None:
    _stage(job_id, f"Rebuilding the {CHANNELS.get(channel, {}).get('label', channel).lower()}",
           0.2)
    campaign = ws.get_record(mode, "campaigns", campaign_id)
    if campaign is None:
        store.update_job(job_id, "failed", error="campaign not found")
        return
    state = ws.get_state(mode)
    try:
        prop, brand = _context(campaign, state)
    except HTTPException as exc:
        store.update_job(job_id, "failed", error=str(exc.detail))
        return
    existing = ws.get_record(mode, "assets", asset_id)
    try:
        if channel == "video":
            asset, failure = _video(mode, campaign, prop, brand, existing)
            if failure:
                raise RuntimeError(failure)
            ws.save_record(mode, "assets", asset)
        else:
            saved = asset_for(mode, campaign, prop, brand, channel, existing=existing)
            ws.save_record(mode, "assets", saved)
    except Exception as exc:  # noqa: BLE001 - the job records its own failure
        ws.save_record(mode, "assets",
                       failed_asset(campaign, channel, existing, str(exc)))
        _settle(mode, campaign_id)
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return
    status = _settle(mode, campaign_id)
    store.update_job(job_id, "done",
                     result={"campaignId": campaign_id, "assetId": asset_id,
                             "status": status})


@router.post("/campaigns/{campaign_id}/assets/{asset_id}/retry")
def retry_asset(campaign_id: str, asset_id: str, mode: str | None = "live") -> dict:
    """Rebuild exactly one asset. Nothing else in the campaign is touched."""
    mode = _mode(mode)
    campaign, _state = _campaign(mode, campaign_id)
    try:
        asset = ws.get_record(mode, "assets", asset_id)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if asset is None or asset.get("campaignId") != campaign_id:
        raise HTTPException(status_code=404, detail="asset not found on this campaign")
    if not is_generated(asset):
        raise HTTPException(status_code=422,
                            detail="this asset came from the library, not the campaign "
                                   "generator, so there is nothing to rebuild")
    channel = (asset.get("metadata") or {}).get("channel")
    if channel not in CHANNELS:
        raise HTTPException(status_code=422,
                            detail="this asset has no template that can be rebuilt")
    job_id = store.new_job("campaign_asset", None, None,
                           {"campaignId": campaign_id, "assetId": asset_id,
                            "channel": channel, "mode": mode})
    _spawn(job_id, _run_retry, job_id, mode, campaign_id, asset_id, channel)
    return {"jobId": job_id, "status": "queued", "campaignId": campaign["id"],
            "assetId": asset_id, "channel": channel}


@router.post("/campaigns/{campaign_id}/rebrand")
def rebrand(campaign_id: str, body: Any = Body(default=None),
            mode: str | None = "live") -> dict:
    """Re-render template assets in another brand kit.

    Three outcomes, all reported: `updated` (deterministic, untouched, rebuilt),
    `kept` (already in that palette or not a template) and `stale` (the copy was
    edited or AI-drafted, so it is preserved and flagged rather than overwritten).
    No model call, no video re-render, no publication.
    """
    mode = _mode(mode)
    payload = body if isinstance(body, dict) else {}
    campaign, state = _campaign(mode, campaign_id)
    brand_id = payload.get("brandKitId") or state.get("activeBrandKitId")
    brand_record = next((k for k in state["brandKits"] if k.get("id") == brand_id), None)
    if brand_record is None:
        raise HTTPException(status_code=422,
                            detail="choose a brand kit that exists in this workspace")
    assets = _assets(mode, campaign_id)
    result = rebrand_plan(campaign, {p["id"]: p for p in state["properties"]},
                          brand_record, assets, mode)
    for asset in result["updated"]:
        ws.save_record(mode, "assets", asset)
    for asset_id in result["stale"]:
        current = next((a for a in assets if a["id"] == asset_id), None)
        if current and current.get("status") != "stale":
            ws.patch_record(mode, "assets", asset_id, {"status": "stale"})
    updated_campaign = ws.patch_record(mode, "campaigns", campaign_id,
                                       {"brandKitId": brand_id})
    return {
        "campaignId": campaign_id,
        "brandKitId": brand_id,
        "updated": [a["id"] for a in result["updated"]],
        "kept": result["kept"],
        "stale": result["stale"],
        "campaign": updated_campaign,
        "note": ("Edited and AI-drafted pieces were kept as they were and marked stale; "
                 "rebuild one from its own retry to apply the new palette."
                 if result["stale"] else ""),
    }


@router.get("/campaigns/{campaign_id}/export")
def export(campaign_id: str, mode: str | None = "live") -> Response:
    """ZIP built with `zipfile` from local files. No remote fetch, ever."""
    mode = _mode(mode)
    campaign, _state = _campaign(mode, campaign_id)
    assets = _assets(mode, campaign_id)
    if not any(a.get("status") == "ready" for a in assets):
        raise HTTPException(status_code=409,
                            detail="this campaign has no finished assets to export yet")
    try:
        blob, filename = export_zip(mode, campaign, assets)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    return Response(content=blob, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/campaigns/{campaign_id}/assets/{asset_id}/document")
def asset_document(campaign_id: str, asset_id: str, mode: str | None = "live") -> Response:
    """The rendered HTML as `text/html`, for previews that must not use /media.

    Same content as `asset.url`; useful when a proxy rewrites media paths.
    """
    mode = _mode(mode)
    asset = ws.get_record(mode, "assets", asset_id)
    if asset is None or asset.get("campaignId") != campaign_id:
        raise HTTPException(status_code=404, detail="asset not found on this campaign")
    files = (asset.get("metadata") or {}).get("files") or {}
    name = files.get("html")
    if not name:
        raise HTTPException(status_code=404, detail="this asset has no HTML document")
    from .workspace_campaign_engine import campaign_dir

    path = campaign_dir(mode, campaign_id) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="the document file is missing")
    return Response(content=path.read_text(encoding="utf-8"), media_type="text/html")


# --------------------------------------------------------------------------- #
# assistant
# --------------------------------------------------------------------------- #

# The complete set of actions Snappy can offer. The model's reply is filtered
# against this table, so an invented action never reaches the browser.
ACTION_TYPES = (
    "open_tool", "open_asset", "set_property", "create_campaign", "draft_caption",
    "schedule_post", "generate_campaign", "export_campaign", "review_campaign",
)

# Only the browser can confirm one of these; the API never starts it from chat.
CONFIRM_TYPES = ("generate_campaign",)

TOOL_ROUTES = {
    "home": "/workspace", "brand": "/workspace/brand", "agent": "/workspace/agent",
    "properties": "/workspace/properties", "content": "/workspace/content",
    "website": "/workspace/websites", "design": "/workspace/design",
    "photos": "/workspace/photos", "video": "/workspace/video",
    "campaign": "/workspace/campaigns", "calendar": "/workspace/calendar",
    "insights": "/workspace/insights", "assets": "/workspace/assets",
    "presentation": "/workspace/presentation", "tour": "/workspace/tour",
}

# The executable subset of `/assistant/actions`: cheap, reversible, draft-only.
EXECUTABLE = ("create_campaign", "draft_caption", "schedule_post")


def _action(kind: str, label: str, payload: dict) -> dict:
    return {"type": kind, "label": label[:120], "payload": payload,
            "confirm": kind in CONFIRM_TYPES}


class AssistantRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    propertyId: str | None = None
    campaignId: str | None = None
    useAI: bool = False


class AssistantActionRequest(BaseModel):
    type: str = Field(..., max_length=40)
    payload: dict = Field(default_factory=dict)


# Words that appear in most addresses and so identify nothing on their own.
_ADDRESS_NOISE = {
    "unit", "street", "st", "avenue", "ave", "road", "drive", "lane", "court",
    "circle", "place", "terrace", "boulevard", "parkway", "trail", "north",
    "south", "east", "west", "suite", "home", "house", "listing", "property",
    "campaign", "the", "and", "for", "with", "this", "that", "from",
}


def _address_tokens(value: str) -> list[str]:
    return [word for word in re.split(r"[^a-z]+", value.lower())
            if len(word) > 3 and word.isalpha() and word not in _ADDRESS_NOISE]


def _find_property(state: dict, text: str, explicit: str | None) -> dict | None:
    """The property the message is about, or None.

    An explicit id wins; then a full address; then distinctive words. A tie is a
    tie: guessing between two properties named alike would put the wrong home in
    a caption, so it returns None and the caller says which one it used instead.
    """
    if explicit:
        match = next((p for p in state["properties"] if p.get("id") == explicit), None)
        if match:
            return match
    lowered = text.lower()
    for prop in state["properties"]:
        address = str(prop.get("address") or "").lower()
        if address and address in lowered:
            return prop
    scored: list[tuple[int, dict]] = []
    for prop in state["properties"]:
        tokens = _address_tokens(str(prop.get("address") or ""))
        hits = sum(1 for token in tokens if token in lowered)
        if hits:
            scored.append((hits, prop))
    if not scored:
        return None
    best = max(score for score, _ in scored)
    winners = [prop for score, prop in scored if score == best]
    return winners[0] if len(winners) == 1 else None


def _find_campaign(state: dict, text: str, explicit: str | None) -> dict | None:
    if explicit:
        match = next((c for c in state["campaigns"] if c.get("id") == explicit), None)
        if match:
            return match
    lowered = text.lower()
    for campaign in state["campaigns"]:
        name = str(campaign.get("name") or "").lower()
        if name and name in lowered:
            return campaign
    return None


def _new_id(prefix: str) -> str:
    return f"{prefix}-{int(time.time())}-{int(time.time() * 1000) % 100000:05d}"


def _empty_brief() -> dict:
    return {"message": "", "headline": "", "sellingPoints": [], "concept": "",
            "schedule": [], "requirements": []}


def create_campaign_record(state: dict, prop: dict, channels: list[str],
                           brand_id: str | None) -> dict:
    facts = facts_from(prop)
    return {
        "id": _new_id("camp"),
        "name": f"{facts.city or facts.address or 'Property'} campaign",
        "agentId": (state.get("agent") or {}).get("id"),
        "propertyId": prop["id"],
        "brandKitId": brand_id or "",
        "objective": "Introduce the listing and invite private showings.",
        "direction": "Calm and editorial; describe the home, not the neighbours.",
        "language": "en",
        "channels": list(dict.fromkeys(channels)) or list(DEFAULT_CHANNELS),
        "duration": 14,
        "cta": "Book a private walkthrough",
        "brief": _empty_brief(),
        "status": "draft",
        "assetIds": [],
    }


def draft_caption_record(state: dict, prop: dict, brand: dict | None) -> dict:
    facts = facts_from(prop)
    copy = plan_copy({"language": "en", "brief": {}, "cta": "", "duration": 14},
                     facts, brand_from(brand))
    caption = caption_for("instagram", copy, facts)
    return {
        "id": _new_id("copy"),
        "name": f"{facts.address or 'Property'} — caption draft",
        "kind": "copy",
        "agentId": (state.get("agent") or {}).get("id"),
        "propertyId": prop["id"],
        "campaignId": None,
        "brandKitId": (brand or {}).get("id"),
        "status": "draft",
        "url": None,
        "thumbnailUrl": None,
        "content": caption,
        "metadata": {
            "template": "caption-short", "channel": "instagram",
            "generator": "template",
            "disclosure": "Drafted locally from the saved facts. Not published.",
            "screening": screen_text(caption),
        },
        "favorite": False,
        "sourceAssetId": None,
        "version": 1,
    }


def schedule_record(state: dict, prop: dict | None, campaign: dict | None,
                    days: int) -> dict:
    when = date.today() + timedelta(days=max(1, min(30, days)))
    facts = facts_from(prop) if prop else None
    return {
        "id": _new_id("evt"),
        "title": ((facts.address + " post") if facts and facts.address else "Campaign post"),
        "date": when.isoformat(),
        "channel": "instagram",
        "status": "draft",
        "caption": ("Added here as a reminder. Nothing is published by this app; post it "
                    "yourself once it is approved."),
        "assetId": None,
        "propertyId": prop["id"] if prop else None,
        "campaignId": campaign["id"] if campaign else None,
    }


def deterministic_reply(message: str, state: dict, property_id: str | None,
                        campaign_id: str | None) -> dict:
    """Keyword routing that produces real, grounded answers and safe actions.

    Everything it says comes from the loaded workspace. The only writes it makes
    directly are low-cost drafts (a campaign, a caption, a calendar entry); the
    expensive operations come back as actions the browser must confirm.
    """
    text = message.strip()
    lowered = text.lower()
    # Say when a specific property was asked for but could not be pinned down, so
    # the reply never silently builds from a different home.
    matched = _find_property(state, text, property_id)
    ambiguous = matched is None and property_id is None and any(
        token in lowered
        for prop in state["properties"]
        for token in _address_tokens(str(prop.get("address") or ""))
    )
    prop = matched
    # Anything that used to fall back to "the property in focus" now inherits
    # that explicit id only when the message named no address at all.
    fallback_id = None if ambiguous else (
        property_id or state.get("activePropertyId"))
    campaign = _find_campaign(state, text, campaign_id)
    brand = next((k for k in state["brandKits"]
                  if k.get("id") == state.get("activeBrandKitId")),
                 state["brandKits"][0] if state["brandKits"] else None)

    def wants(*words: str) -> bool:
        return any(word in lowered for word in words)

    # --- create a campaign draft ------------------------------------------
    if wants("campaign") and wants("create", "new", "start", "make", "build", "launch"):
        target = prop or (state["properties"][0] if state["properties"] else None)
        if target is None:
            return {"message": "There is no property in this workspace yet, so a campaign has "
                               "nothing to be built from. Add a property first.",
                    "actions": [_action("open_tool", "Open properties",
                                        {"tool": "properties",
                                         "href": TOOL_ROUTES["properties"]})],
                    "assets": []}
        requested = [canonical_channel(c) for c in (campaign or {}).get("channels", [])]
        named = [canonical_channel(w) for w in lowered.split()]
        channels = [c for c in named if c] or [c for c in requested if c] \
            or list(DEFAULT_CHANNELS)
        record = create_campaign_record(state, target, channels, (brand or {}).get("id"))
        saved = ws.save_record(state["mode"], "campaigns", record)
        facts = facts_from(target)
        return {
            "message": f"Created a draft campaign, “{saved['name']}”, for "
                       f"{facts.address or 'the saved property'} across "
                       f"{', '.join(saved['channels'])}. Nothing has been generated or "
                       "published; confirm when you want the assets built.",
            "actions": [
                _action("open_tool", "Open the new campaign",
                        {"tool": "campaign", "href": TOOL_ROUTES["campaign"],
                         "campaignId": saved["id"]}),
                _action("generate_campaign", "Generate its assets",
                        {"campaignId": saved["id"], "renderVideo": False}),
            ],
            "assets": [],
            "created": {"campaigns": [saved["id"]]},
        }

    # --- draft a caption ---------------------------------------------------
    if wants("caption", "copy", "post", "write", "draft", "text"):
        target = prop or next((p for p in state["properties"]
                               if p.get("id") == fallback_id), None) \
            or (state["properties"][0] if state["properties"] else None)
        if target is None:
            return {"message": "No property is saved yet, so there is nothing to write about.",
                    "actions": [], "assets": []}
        if ambiguous:
            return {"message": "That name matches more than one saved property, and writing "
                               "a caption about the wrong home is worse than asking. Tell me "
                               "which one, then I will draft it.",
                    "actions": [_action("open_tool", "Open properties",
                                        {"tool": "properties",
                                         "href": TOOL_ROUTES["properties"]})],
                    "assets": []}
        record = draft_caption_record(state, target, brand)
        saved = ws.save_record(state["mode"], "assets", record)
        issues = (saved.get("metadata") or {}).get("screening") or []
        note = (" The deterministic fair-housing check flagged a phrase for review."
                if issues else " The deterministic fair-housing check found nothing to flag.")
        return {
            "message": f"Drafted a caption from the saved facts for "
                       f"{facts_from(target).address or 'the property'}.{note}",
            "actions": [_action("open_asset", "Open the caption",
                                {"assetId": saved["id"]}),
                        _action("open_tool", "Open Content",
                                {"tool": "content", "href": TOOL_ROUTES["content"]})],
            "assets": [saved],
            "created": {"assets": [saved["id"]]},
        }

    # --- schedule a post ---------------------------------------------------
    if wants("schedule", "calendar", "remind", "add a post", "put it on the"):
        target = prop or next((p for p in state["properties"]
                               if p.get("id") == fallback_id), None)
        record = schedule_record(state, target, campaign, 3)
        saved = ws.save_record(state["mode"], "events", record)
        return {
            "message": f"Added a calendar entry dated {saved['date']} as a local reminder. "
                       "Nothing is published by this app; you post it yourself.",
            "actions": [_action("open_tool", "Open the calendar",
                                {"tool": "calendar", "href": TOOL_ROUTES["calendar"],
                                 "date": saved["date"]})],
            "assets": [],
            "created": {"events": [saved["id"]]},
        }

    # --- generate / export --------------------------------------------------
    if campaign and wants("generate", "build", "produce", "make the assets"):
        return {
            "message": f"“{campaign.get('name')}” can be generated now. It writes real "
                       "template files on this machine and publishes nothing. Confirm "
                       "below to start.",
            "actions": [_action("generate_campaign", "Generate this campaign",
                                {"campaignId": campaign["id"], "renderVideo": False})],
            "assets": [],
        }
    if campaign and wants("export", "download", "zip"):
        return {
            "message": f"“{campaign.get('name')}” can be exported as a ZIP built from the "
                       "files already on this machine.",
            "actions": [_action("export_campaign", "Download the ZIP",
                                {"campaignId": campaign["id"],
                                 "url": f"/api/workspace/campaigns/{campaign['id']}"
                                        f"/export?mode={state['mode']}"})],
            "assets": [],
        }

    # --- open a studio ------------------------------------------------------
    if wants("open", "go to", "show me", "take me"):
        for name, route in TOOL_ROUTES.items():
            if name in lowered:
                return {"message": f"Opening the {name} studio.",
                        "actions": [_action("open_tool", f"Open {name}",
                                            {"tool": name, "href": route})],
                        "assets": []}

    # --- grounded facts -----------------------------------------------------
    if prop and wants("about", "facts", "price", "how many", "tell me", "summar",
                      "what is saved"):
        facts = facts_from(prop)
        missing = [label for label, value in (
            ("list price", facts.price), ("bedrooms", facts.beds),
            ("bathrooms", facts.baths), ("living area", facts.sqft))
            if value is None]
        if not facts.photo_count:
            missing.append("photos")
        parts = [p for p in (
            f"{facts.beds:g} bed" if facts.beds is not None else "",
            f"{facts.baths:g} bath" if facts.baths is not None else "",
            f"{facts.sqft:,.0f} sq ft" if facts.sqft is not None else "",
            f"${facts.price:,.0f}" if facts.price is not None else "",
            facts.where) if p]
        note = (" Not recorded: " + ", ".join(missing) + ".") if missing else ""
        return {
            "message": f"{facts.address or 'This property'}: "
                       f"{' · '.join(parts) or 'no facts are saved yet'}.{note}",
            "actions": [_action("open_tool", "Open the property facts",
                                {"tool": "properties",
                                 "href": TOOL_ROUTES["properties"]})],
            "assets": [],
        }

    # --- fallback -----------------------------------------------------------
    counts = {name: len(state[name]) for name in
              ("properties", "campaigns", "assets", "events")}
    suggestions = [
        _action("open_tool", "Open Campaigns",
                {"tool": "campaign", "href": TOOL_ROUTES["campaign"]}),
        _action("open_tool", "Open Content",
                {"tool": "content", "href": TOOL_ROUTES["content"]}),
        _action("open_tool", "Open the Calendar",
                {"tool": "calendar", "href": TOOL_ROUTES["calendar"]}),
    ]
    if campaign:
        suggestions.insert(0, _action("generate_campaign", "Generate this campaign",
                                      {"campaignId": campaign["id"], "renderVideo": False}))
    prefix = ("This is the demo workspace: everything in it is fictional and drawn on this "
              "machine. " if state["mode"] == "demo" else "")
    return {
        "message": f"{prefix}This workspace holds {counts['properties']} properties, "
                   f"{counts['campaigns']} campaigns, {counts['assets']} assets and "
                   f"{counts['events']} calendar entries. I can draft a caption, plan a post, "
                   "create a campaign or open a studio — ask for one of those.",
        "actions": suggestions[:4],
        "assets": [],
    }


ASSISTANT_SYSTEM = """You are Snappy, the assistant inside a local real-estate marketing studio.

Answer ONLY from the supplied workspace snapshot. Never invent listings, prices, sales figures,
statistics, publication status, appointments, credentials or account access. `null` means not
recorded; never describe it as zero. This app publishes nothing to social media or email and
sends no messages; a calendar entry is a local reminder.

Reply as STRICT JSON, no markdown fence:
{"message": "two or three sentences, plain language",
 "actions": [{"type": "<allowed type>", "label": "<button text>", "payload": {}}]}

Allowed types and payloads:
- open_tool: {"tool": "<one of the studio keys in toolRoutes>"}
- open_asset: {"assetId": "<id from assets>"}
- set_property: {"propertyId": "<id from properties>"}
- create_campaign: {"propertyId": "<id>", "channels": ["<channel>"]}
- draft_caption: {"propertyId": "<id>"}
- schedule_post: {"propertyId": "<id>", "daysFromToday": <1-30>}
- generate_campaign: {"campaignId": "<id>"}
- export_campaign: {"campaignId": "<id>"}
- review_campaign: {"campaignId": "<id>"}

Offer at most three actions, and only ones the snapshot supports. `generate_campaign` costs
real time (and a model call when AI copy is on), so propose it — never claim it already ran.
Match the user's language. Be concise."""


def ai_reply(message: str, state: dict, property_id: str | None,
             campaign_id: str | None) -> dict | None:
    """One grounded model reply filtered through the allowlist; None on failure."""
    from . import gateway

    snapshot = {
        "mode": state["mode"],
        "agent": state.get("agent"),
        "activeBrandKitId": state.get("activeBrandKitId"),
        "brandKits": [{k: kit.get(k) for k in ("id", "name", "tagline")}
                      for kit in state["brandKits"]],
        "properties": [{k: p.get(k) for k in ("id", "address", "city", "state",
                                              "price", "beds", "baths", "sqft",
                                              "status", "isDemo")}
                       for p in state["properties"]],
        "campaigns": [{k: c.get(k) for k in ("id", "name", "status", "channels",
                                             "propertyId", "language", "duration")}
                      for c in state["campaigns"]],
        "assets": [{k: a.get(k) for k in ("id", "name", "kind", "status",
                                          "campaignId", "version")}
                   for a in state["assets"][:40]],
        "events": [{k: e.get(k) for k in ("id", "title", "date", "channel", "status")}
                   for e in state["events"][:40]],
        "focus": {"propertyId": property_id, "campaignId": campaign_id},
        "toolRoutes": TOOL_ROUTES,
    }
    try:
        reply = gateway.chat(
            [{"role": "system", "content": ASSISTANT_SYSTEM},
             {"role": "user", "content": json.dumps(
                 {"message": message[:1500], "workspace": snapshot},
                 default=str)[:20000]}],
            temperature=0.3, max_tokens=8000, reasoning_effort="low",
        )
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply.strip())
        data, _ = json.JSONDecoder().raw_decode(clean)
    except Exception:  # noqa: BLE001 - the deterministic reply already answered
        return None
    if not isinstance(data, dict) or not isinstance(data.get("message"), str):
        return None

    actions: list[dict] = []
    # Filter first, then cap: the model often leads with a proposal the allowlist
    # rejects, and dropping the whole reply for that would be a worse answer.
    for raw in (data.get("actions") or [])[:8]:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("type")
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
        if kind not in ACTION_TYPES:
            continue
        clean: dict[str, Any] = {}
        if kind == "open_tool":
            if payload.get("tool") not in TOOL_ROUTES:
                continue
            clean = {"tool": payload["tool"], "href": TOOL_ROUTES[payload["tool"]]}
        elif kind == "open_asset":
            if not any(a.get("id") == payload.get("assetId") for a in state["assets"]):
                continue
            clean = {"assetId": payload["assetId"]}
        elif kind == "set_property":
            if not any(p.get("id") == payload.get("propertyId") for p in state["properties"]):
                continue
            clean = {"propertyId": payload["propertyId"]}
        elif kind == "create_campaign":
            if not any(p.get("id") == payload.get("propertyId") for p in state["properties"]):
                continue
            channels = [canonical_channel(c) for c in (payload.get("channels") or [])]
            clean = {"propertyId": payload["propertyId"],
                     "channels": [c for c in channels if c] or list(DEFAULT_CHANNELS)}
        elif kind in ("draft_caption", "schedule_post"):
            if not any(p.get("id") == payload.get("propertyId") for p in state["properties"]):
                continue
            clean = {"propertyId": payload["propertyId"]}
            if kind == "schedule_post":
                days = payload.get("daysFromToday")
                clean["daysFromToday"] = days if isinstance(days, int) and 1 <= days <= 30 else 3
        else:
            if not any(c.get("id") == payload.get("campaignId") for c in state["campaigns"]):
                continue
            clean = {"campaignId": payload["campaignId"]}
            if kind == "generate_campaign":
                clean["renderVideo"] = False
            if kind == "export_campaign":
                clean["url"] = (f"/api/workspace/campaigns/{payload['campaignId']}"
                                f"/export?mode={state['mode']}")
        actions.append(_action(kind, str(raw.get("label") or kind), clean))
    return {"message": data["message"].strip()[:1200], "actions": actions[:3]}


@router.post("/assistant")
def assistant(req: AssistantRequest, mode: str | None = "live") -> dict:
    """Snappy's turn: grounded, allowlisted, and the model is opt-in.

    The deterministic path answers every message and can perform the cheap draft
    actions for real. `useAI` adds one model pass in live mode only, and even
    then the reply's actions are filtered against the allowlist and the
    expensive ones come back for the browser to confirm.
    """
    mode = _mode(mode)
    state = ws.get_state(mode)
    reply = dict(deterministic_reply(req.message, state, req.propertyId, req.campaignId))
    reply["engine"] = "deterministic"
    reply["mode"] = mode

    if req.useAI:
        if mode == "demo":
            reply["aiNotice"] = ("Demo mode is entirely local, so this reply is generated "
                                 "deterministically rather than by the model.")
        else:
            polished = ai_reply(req.message, state, req.propertyId, req.campaignId)
            if polished is None:
                reply["aiNotice"] = ("The model did not return a usable answer, so the "
                                     "grounded deterministic reply is shown instead.")
            else:
                reply["message"] = polished["message"]
                reply["engine"] = "ai"
                if polished["actions"]:
                    reply["actions"] = polished["actions"]

    reply.setdefault("actions", [])
    reply.setdefault("assets", [])
    # The allowlist is published so the UI can render only what the server agrees
    # to execute; nothing here is client-defined.
    reply["executable"] = list(EXECUTABLE)
    reply["confirm"] = list(CONFIRM_TYPES)
    return reply


@router.post("/assistant/actions")
def assistant_action(req: AssistantActionRequest, mode: str | None = "live") -> dict:
    """Perform one cheap, reversible draft action for real.

    Generation, export and rebrand have their own endpoints, so this route cannot
    be used to skip a confirmation or trigger an expensive operation.
    """
    mode = _mode(mode)
    if req.type not in EXECUTABLE:
        raise HTTPException(
            status_code=422,
            detail=f"'{req.type}' is not executable here; use its own endpoint so the "
                   "confirmation cannot be skipped")
    state = ws.get_state(mode)
    payload = req.payload if isinstance(req.payload, dict) else {}
    brand = next((k for k in state["brandKits"]
                  if k.get("id") == state.get("activeBrandKitId")),
                 state["brandKits"][0] if state["brandKits"] else None)

    if req.type == "create_campaign":
        prop = next((p for p in state["properties"]
                     if p.get("id") == payload.get("propertyId")), None)
        if prop is None:
            raise HTTPException(status_code=422, detail="choose a property that exists")
        channels = [canonical_channel(c) for c in (payload.get("channels") or [])]
        record = create_campaign_record(state, prop, [c for c in channels if c],
                                        (brand or {}).get("id"))
        saved = ws.save_record(mode, "campaigns", record)
        return {"ok": True, "type": req.type, "collection": "campaigns", "record": saved}

    if req.type == "draft_caption":
        prop = next((p for p in state["properties"]
                     if p.get("id") == payload.get("propertyId")), None)
        if prop is None:
            raise HTTPException(status_code=422, detail="choose a property that exists")
        saved = ws.save_record(mode, "assets", draft_caption_record(state, prop, brand))
        return {"ok": True, "type": req.type, "collection": "assets", "record": saved}

    prop = next((p for p in state["properties"]
                 if p.get("id") == payload.get("propertyId")), None)
    days = payload.get("daysFromToday")
    campaign = next((c for c in state["campaigns"]
                     if c.get("id") == payload.get("campaignId")), None)
    saved = ws.save_record(mode, "events",
                           schedule_record(state, prop, campaign,
                                           days if isinstance(days, int) else 3))
    return {"ok": True, "type": req.type, "collection": "events", "record": saved}
