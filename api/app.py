"""FastAPI application: lookup, copywriting, photo editing, reels.

Run from the repo root:
    uvicorn api.app:app --reload --port 8000
"""

from __future__ import annotations

import io
import threading
import traceback
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import config, gateway, mls, store, video

app = FastAPI(title="AI Marketing Studio API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.init()
    app.mount("/media", StaticFiles(directory=config.DATA_DIR), name="media")


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #

class LookupRequest(BaseModel):
    query: str = Field(..., description="Street address or MLS listing id")
    max_photos: int = Field(config.DEFAULT_MAX_PHOTOS, ge=0, le=60)


class DescribeRequest(BaseModel):
    tone: str = Field("warm")
    agent_notes: str = ""
    focus: list[str] = []
    word_target: int = Field(180, ge=80, le=400)


class EditRequest(BaseModel):
    prompt: str = ""
    preset: str = Field("", description="'brighten' or '' for a free-text edit")
    quality: str = Field("medium", pattern="^(low|medium|high)$")


class ReelRequest(BaseModel):
    photoIds: list[str] = []
    format: str = Field("vertical", pattern="^(vertical|landscape|square)$")
    music: str = Field("warm", pattern="^(warm|upbeat|cinematic)$")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

PRESET_PROMPTS = {
    "brighten": (
        "Brighten this interior real-estate photo to neutral daylight. Lift the shadows, "
        "correct any colour cast toward neutral white balance, keep the room's real "
        "materials and colours, and do not add, remove, or move any furniture, fixtures, "
        "or structural elements. Keep the exact framing and perspective."
    ),
}


def photo_payload(photo: dict) -> dict:
    # cutUrl is the file the reel renderer will actually cut from: normally the
    # edit, but the original when the edit came back as a swatch board. `graphic`
    # flags floor plans / annotated aerials / collages so picks match the cut.
    try:
        cut_path = video.photo_file(photo)
        cut = {
            "cutUrl": store.media_url(str(cut_path)),
            "graphic": video.looks_like_graphic(cut_path),
        }
    except video.VideoError:
        cut = {"cutUrl": None, "graphic": True}
    return {
        "id": photo["id"],
        "idx": photo["idx"],
        "url": store.media_url(photo["path"]),
        "editedUrl": store.media_url(photo["edited_path"]) if photo.get("edited_path") else None,
        "editPrompt": photo.get("edit_prompt"),
        "width": photo.get("width"),
        "height": photo.get("height"),
        **cut,
    }


def download_photos(listing_id: str, urls: list[str]) -> list[dict]:
    """Fetch listing photos onto disk and register them. Never fails the lookup."""
    directory = store.listing_disk_dir(listing_id) / "photos"
    directory.mkdir(parents=True, exist_ok=True)
    token = config.cdn_token()
    saved: list[dict] = []

    for idx, url in enumerate(urls, 1):
        photo_id = f"{listing_id}_{idx:02d}"
        suffix = Path(url.split("?")[0]).suffix or ".jpg"
        path = directory / f"{photo_id}{suffix}"
        try:
            if not path.exists():
                path.write_bytes(mls.fetch_image(url, token))
            width = height = None
            try:
                with Image.open(path) as im:
                    width, height = im.size
            except Exception:  # noqa: BLE001 - a broken image should not kill the lookup
                if path.exists():
                    path.unlink()
                continue
            store.save_photo(photo_id, listing_id, idx, url, str(path), width, height)
            saved.append(store.get_photo(photo_id) or {})
        except mls.MlsError:
            continue
    return saved


def _reel_scenes(scenes: list[dict], photos: list[dict]) -> list[dict]:
    """Pair each planned scene with the photo the renderer cut it from."""
    step = video.SCENE_S - video.FADE_S
    payload: list[dict] = []
    for index, scene in enumerate(scenes):
        photo = photos[index] if index < len(photos) else {}
        payload.append({
            "line": scene.get("line") or "",
            "sub": scene.get("sub") or "",
            "photoId": photo.get("id"),
            "at": round(index * step, 2),
        })
    return payload


def _reel_payload(row: dict) -> dict:
    """A reels row -> the camelCase payload the UI consumes."""
    music = row.get("music") or "warm"
    return {
        "id": row["id"],
        "format": row.get("format"),
        "music": music,
        "musicLabel": video.MUSIC_STYLES.get(music, video.MUSIC_STYLES["warm"])["label"],
        "hook": row.get("hook") or "",
        "caption": row.get("caption") or "",
        "model": row.get("model"),
        "width": row.get("width"),
        "height": row.get("height"),
        "seconds": row.get("seconds"),
        "videoUrl": store.media_url(row["path"]) if row.get("path") else None,
        "posterUrl": store.media_url(row["poster_path"]) if row.get("poster_path") else None,
        "createdAt": row.get("created_at"),
        "scenes": [
            {"line": s.get("line") or "", "sub": s.get("sub") or "",
             "photoId": s.get("photoId"),
             "at": round(i * (video.SCENE_S - video.FADE_S), 2)}
            for i, s in enumerate(row.get("scenes") or [])
        ],
    }


def _reel_photos(listing_id: str, photo_ids: list[str]) -> list[dict]:
    """Requested photos in the requested order, else Snappy's own pick."""
    available = {photo["id"]: photo for photo in store.photos_for(listing_id)}
    chosen: list[dict] = []
    seen: set[str] = set()
    for photo_id in photo_ids:
        photo = available.get(photo_id)
        if photo and photo_id not in seen:
            seen.add(photo_id)
            chosen.append(photo)
    if len(chosen) < 2:
        return video.pick_photos(list(available.values()), 5)
    return chosen[: video.MAX_SCENES]


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #

@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "textModel": config.TEXT_MODEL, "imageModel": config.IMAGE_MODEL}


@app.post("/api/lookup")
def lookup(req: LookupRequest) -> dict:
    try:
        detail, meta = mls.resolve(req.query)
    except mls.MlsError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    view = mls.normalize(detail)
    listing_id = view["listingId"]
    if not listing_id:
        raise HTTPException(status_code=422, detail="the MLS record has no listing id")

    urls = mls.photo_urls(detail)[: req.max_photos] if req.max_photos else []
    photos = download_photos(listing_id, urls) if urls else []

    payload = {"property": view, "meta": meta}
    store.save_listing(listing_id, view["address"]["full"] or req.query,
                       mls.headline(detail), payload)

    return {
        "listingId": listing_id,
        "property": view,
        "photos": [photo_payload(p) for p in photos],
        "meta": meta,
    }


@app.get("/api/listings")
def listings() -> dict:
    # `thumb` is a stored absolute filesystem path; the browser needs a /media URL.
    rows = store.recent_listings()
    for row in rows:
        row["thumb"] = store.media_url(row["thumb"]) if row.get("thumb") else None
    return {"listings": rows}


@app.get("/api/listings/{listing_id}")
def get_listing(listing_id: str) -> dict:
    row = store.get_listing(listing_id)
    if not row:
        raise HTTPException(status_code=404, detail="listing not found")
    photos = [photo_payload(p) for p in store.photos_for(listing_id)]
    copy = store.get_copy(listing_id)
    reel = store.latest_reel(listing_id)
    return {
        "listingId": listing_id,
        "property": row["payload"]["property"],
        "meta": row["payload"].get("meta", {}),
        "photos": photos,
        "copy": copy,
        "jobs": store.jobs_for_listing(listing_id),
        "reel": _reel_payload(reel) if reel else None,
    }


@app.post("/api/listings/{listing_id}/describe")
def describe(listing_id: str, req: DescribeRequest) -> dict:
    row = store.get_listing(listing_id)
    if not row:
        raise HTTPException(status_code=404, detail="listing not found")
    if req.tone not in gateway.TONE_STYLES:
        raise HTTPException(status_code=422,
                            detail=f"tone must be one of {sorted(gateway.TONE_STYLES)}")

    view = row["payload"]["property"]
    try:
        draft = gateway.write_description(
            view, tone=req.tone, agent_notes=req.agent_notes,
            focus=req.focus, word_target=req.word_target,
        )
        audit = gateway.audit_copy(draft)
    except gateway.GatewayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    store.save_copy(listing_id, req.tone, draft, audit["safe_text"],
                    audit["edits"], config.TEXT_MODEL)
    return {
        "draft": draft,
        "safeText": audit["safe_text"],
        "edits": audit["edits"],
        "tone": req.tone,
        "model": config.TEXT_MODEL,
    }


@app.get("/api/listings/{listing_id}/copy")
def get_copy(listing_id: str) -> dict:
    copy = store.get_copy(listing_id)
    if not copy:
        raise HTTPException(status_code=404, detail="no copy generated yet")
    return copy


@app.post("/api/listings/{listing_id}/reel")
def make_reel(listing_id: str, req: ReelRequest) -> dict:
    row = store.get_listing(listing_id)
    if not row:
        raise HTTPException(status_code=404, detail="listing not found")
    if len(store.photos_for(listing_id)) < 2:
        raise HTTPException(status_code=422, detail="a reel needs at least two photos")

    request = req.model_dump()
    job_id = store.new_job("reel", listing_id, None, request)
    threading.Thread(target=_run_reel, args=(job_id, listing_id, request),
                     daemon=True).start()
    return {"jobId": job_id, "status": "queued"}


@app.get("/api/listings/{listing_id}/reel")
def get_reel(listing_id: str) -> dict:
    if not store.get_listing(listing_id):
        raise HTTPException(status_code=404, detail="listing not found")
    row = store.latest_reel(listing_id)
    return {"reel": _reel_payload(row) if row else None}


@app.post("/api/photos/{photo_id}/edit")
def edit_photo(photo_id: str, req: EditRequest) -> dict:
    photo = store.get_photo(photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="photo not found")

    prompt = (req.prompt or "").strip()
    if req.preset:
        preset = PRESET_PROMPTS.get(req.preset)
        if not preset:
            raise HTTPException(status_code=422, detail=f"unknown preset {req.preset!r}")
        prompt = f"{preset} {prompt}".strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="a prompt or preset is required")

    job_id = store.new_job("image_edit", photo["listing_id"], photo_id,
                           {"prompt": prompt, "quality": req.quality,
                            "preset": req.preset})
    threading.Thread(target=_run_edit, args=(job_id, photo, prompt, req.quality),
                     daemon=True).start()
    return {"jobId": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
def job(job_id: str) -> dict:
    record = store.get_job(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="job not found")
    result = record.get("result")
    if record["status"] == "done" and isinstance(result, dict) and result.get("path"):
        photo = store.get_photo(record["photo_id"]) if record.get("photo_id") else None
        if photo:
            result = {**result, "url": store.media_url(photo["path"]),
                      "editedUrl": store.media_url(photo["edited_path"]) if photo.get("edited_path") else None,
                      "photoId": photo["id"], "idx": photo["idx"]}
    return {
        "id": record["id"],
        "kind": record["kind"],
        "status": record["status"],
        "photoId": record.get("photo_id"),
        "error": record.get("error"),
        "result": result,
        "createdAt": record["created_at"],
        "updatedAt": record["updated_at"],
    }


@app.post("/api/jobs/{job_id}/reset")
def reset_job(job_id: str) -> dict:
    """Retry is just a fresh job; the old one is left as history."""
    record = store.get_job(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="job not found")
    photo = store.get_photo(record["photo_id"]) if record.get("photo_id") else None
    if not photo:
        raise HTTPException(status_code=404, detail="photo not found")
    request = record.get("request") or {}
    new_id = store.new_job("image_edit", photo["listing_id"], photo["id"], request)
    threading.Thread(
        target=_run_edit,
        args=(new_id, photo, request.get("prompt", ""), request.get("quality", "medium")),
        daemon=True,
    ).start()
    return {"jobId": new_id, "status": "queued"}


def _run_edit(job_id: str, photo: dict, prompt: str, quality: str) -> None:
    store.update_job(job_id, "running")
    source = Path(photo["path"])
    try:
        if not source.exists():
            raise gateway.GatewayError("source photo is missing from disk")
        blob = gateway.edit_image(source.read_bytes(), source.name, "image/jpeg",
                                  prompt, quality=quality)
        edited_dir = store.listing_disk_dir(photo["listing_id"]) / "edited"
        edited_dir.mkdir(parents=True, exist_ok=True)
        out = edited_dir / f"{photo['id']}_edited.png"
        out.write_bytes(blob)
        try:
            with Image.open(io.BytesIO(blob)) as im:
                width, height = im.size
        except Exception:  # noqa: BLE001
            width = height = None
        store.set_edited(photo["id"], str(out), prompt)
        store.update_job(job_id, "done", result={
            "path": str(out),
            "bytes": len(blob),
            "width": width,
            "height": height,
            "prompt": prompt,
            "quality": quality,
        })
    except Exception as exc:  # noqa: BLE001 - a job failure must never kill the app
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])


def _run_reel(job_id: str, listing_id: str, request: dict) -> None:
    store.update_job(job_id, "running", result={"stage": "Reading the listing", "progress": 0.0})
    try:
        listing = store.get_listing(listing_id)
        if not listing:
            raise video.VideoError("listing not found")
        view = listing["payload"]["property"]

        photos = _reel_photos(listing_id, request.get("photoIds") or [])
        if len(photos) < 2:
            raise video.VideoError("a reel needs at least two photos")

        copy_text = (store.get_copy(listing_id) or {}).get("safe_text") or ""
        name = (view.get("agent") or {}).get("name") \
            or (view.get("office") or {}).get("name") or "Listing"
        footer = "Snappy · " + name

        fmt = request.get("format") or "vertical"
        music = request.get("music") or "warm"

        store.update_job(job_id, "running",
                         result={"stage": "Planning the script", "progress": 0.05})
        plan = video.plan_reel(view, len(photos), copy_text=copy_text)
        scenes = plan["scenes"][: len(photos)]

        reel_id = store.new_reel_id()
        reel_dir = store.listing_disk_dir(listing_id) / "reels"
        reel_dir.mkdir(parents=True, exist_ok=True)
        out = reel_dir / f"{reel_id}.mp4"
        poster = reel_dir / f"{reel_id}.jpg"

        stats = video.render_reel(
            photos, scenes, fmt, music, footer, out, poster,
            on_stage=lambda msg, p: store.update_job(
                job_id, "running", result={"stage": msg, "progress": round(p, 3)}),
        )

        store.save_reel(
            listing_id, fmt, music, plan.get("hook") or "", plan.get("caption") or "",
            plan.get("model"), _reel_scenes(scenes, photos), str(out), str(poster),
            stats["width"], stats["height"], stats["seconds"], reel_id=reel_id,
        )
        reel = store.get_reel(reel_id)
        if not reel:
            raise video.VideoError("the reel row did not persist")
        store.update_job(job_id, "done", result=_reel_payload(reel))
    except Exception as exc:  # noqa: BLE001 - a job failure must never kill the app
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])
