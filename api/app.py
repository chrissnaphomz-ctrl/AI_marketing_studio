"""FastAPI application: lookup, copywriting, photo editing, reels.

Run from the repo root:
    uvicorn api.app:app --reload --port 8000
"""

from __future__ import annotations

import io
import threading
import traceback
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import agent, config, dossier, gateway, marketing, mls, research, social, store, video
from .workspace import router as workspace_router
from .workspace_content import router as workspace_content_router
from .workspace_video import router as workspace_video_router
from .workspace_campaign import router as workspace_campaign_router
from .workspace_brand import router as workspace_brand_router
from .workspace_planning import router as workspace_planning_router
from .workspace_presentations import router as workspace_presentations_router

app = FastAPI(title="AI Marketing Studio API", version="0.1.0")
app.include_router(workspace_router)
app.include_router(workspace_content_router)
app.include_router(workspace_video_router)
app.include_router(workspace_campaign_router)
app.include_router(workspace_brand_router)
app.include_router(workspace_planning_router)
app.include_router(workspace_presentations_router)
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


class AgentSearchRequest(BaseModel):
    """v3 searches by agent name, so a location is a SCOPING and RANKING hint,
    not a precondition -- measured: a bare first+last name returns 200 with
    nationwide matches, and adding an address narrows it. A single token is the
    only fatal input, and v3 itself answers that with a 400, so it is caught
    here first to save a round trip.
    """
    name: str = Field(..., min_length=3)
    zip: str | None = Field(None, pattern=r"^\d{5}$")
    brokerage: str | None = Field(None, max_length=120)


class AgentConfirmRequest(BaseModel):
    searchId: str
    index: int = Field(..., ge=0)


class AgentEnrichRequest(BaseModel):
    sources: list[str] = Field(default_factory=lambda: ["mls", "social"])


class DossierRequest(BaseModel):
    """`refresh` re-runs even when a dossier is already stored."""
    refresh: bool = False


class ResearchRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)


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
# agent profile
# --------------------------------------------------------------------------- #

def _spawn(job_id: str, runner, *args) -> None:
    """Run a job body on a daemon thread that cannot leave the job `running`.

    Every runner already catches `Exception` and writes its own failure, but
    `SystemExit` and `KeyboardInterrupt` derive from `BaseException`, not
    `Exception`. Before this wrapper existed, a credential that was never
    provisioned (`env_config.load_key` raises `SystemExit`) killed the thread
    with the job still marked `running` — and the UI polls a `running` job
    forever, showing "Pulling…" with no error. This is the last line: whatever
    escapes, the job is settled as failed before the thread ends.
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


def agent_payload(row: dict) -> dict:
    """An agents row -> the camelCase shape the profile page consumes."""
    return {
        "id": row["id"],
        "name": row.get("name"),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "mlsCode": row.get("mls_code"),
        "mlsCodes": row.get("mls_codes") or [],
        "brokerage": row.get("brokerage"),
        "city": row.get("city"),
        "state": row.get("state"),
        "zip": row.get("zip"),
        "boards": row.get("boards") or [],
        "listingSideCount": row.get("listing_side_count"),
        "buyerSideCount": row.get("buyer_side_count"),
        "portfolio": row.get("mls"),
        "social": row.get("social"),
        "dossier": row.get("dossier"),
        "mlsFetchedAt": row.get("mls_fetched_at"),
        "socialFetchedAt": row.get("social_fetched_at"),
        "dossierFetchedAt": row.get("dossier_fetched_at"),
        "mlsError": row.get("mls_error"),
        "socialError": row.get("social_error"),
        "dossierError": row.get("dossier_error"),
        "isCurrent": bool(row.get("is_current")),
    }


@app.post("/api/agents/search")
def agent_search(req: AgentSearchRequest) -> dict:
    """v3 name search. One 400 from v3 is an ANSWER ("no results", or a name it
    refuses), so its message is passed through verbatim rather than retried."""
    if len(req.name.split()) < 2:
        raise HTTPException(status_code=422,
                            detail="enter the agent's first and last name")
    try:
        candidates, failures = agent.search_by_name(req.name, zip=req.zip,
                                                    brokerage=req.brokerage)
    except agent.AgentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # A degraded search (one side of the deal failed) still returns the other
    # side's candidates, so this is a warning rather than a 422 — hiding the
    # partial list would be worse than showing it with the reason.
    side_error = "; ".join(failures)[:500] if failures else None
    search_id = uuid.uuid4().hex[:12]
    store.save_search(search_id, req.model_dump(), candidates, side_error)
    return {"searchId": search_id, "candidates": candidates, "mlsError": side_error}


@app.post("/api/agents/confirm")
def agent_confirm(req: AgentConfirmRequest) -> dict:
    """Persist one candidate as the current profile. The candidate comes from
    the stored search, never from the client, so a caller cannot hand the server
    an identity it was never offered."""
    search = store.get_search(req.searchId)
    if not search:
        raise HTTPException(status_code=404, detail="search not found or expired")
    candidates = search["candidates"]
    if req.index >= len(candidates):
        raise HTTPException(status_code=422, detail="candidate index out of range")

    chosen = candidates[req.index]
    agent_id = uuid.uuid4().hex[:12]
    store.upsert_agent(agent_id, chosen, is_current=True)
    row = store.get_agent(agent_id)
    return {"agentId": agent_id, "agent": agent_payload(row)}


@app.get("/api/agents/current")
def agent_current() -> dict:
    """The confirmed profile, plus any enrichment still running.

    `job` is what lets the page reattach after a reload. The job carries no
    listing or photo id, so nothing else could find it — a reload during a 60 s
    presence pull showed an idle "Pull my profile" button over a live job, and
    pressing it again bought the scrape a second time.
    """
    row = store.current_agent()
    agent = agent_payload(row) if row else None
    job = store.running_enrich_job(row["id"]) if row else None
    dossier_job = store.running_dossier_job(row["id"]) if row else None
    return {
        "agent": agent,
        "job": {"jobId": job["id"], "status": job["status"],
                "sources": job["request"].get("sources") or []} if job else None,
        "dossierJob": {"jobId": dossier_job["id"], "status": dossier_job["status"]}
        if dossier_job else None,
    }


@app.delete("/api/agents/current")
def agent_clear() -> dict:
    store.clear_agents()
    return {"ok": True}


@app.post("/api/agents/{agent_id}/enrich")
def agent_enrich(agent_id: str, req: AgentEnrichRequest) -> dict:
    """Queue the (slow) enrichment. MLS is ~5 s and Monid is 30-90 s, so this
    follows the same job pattern as photo edits and reels rather than blocking."""
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    # Deduped: `_run_enrich` compares the failure count to the source count to
    # decide "both halves failed", so a repeated source would skew that test.
    # An unknown name is refused rather than widened to both halves: a typo in
    # a social-only refresh would otherwise spend MLS calls it was not asked to.
    unknown = [s for s in req.sources if s not in ("mls", "social")]
    if unknown:
        raise HTTPException(status_code=422,
                            detail=f"unknown source(s) {sorted(set(unknown))}; "
                                   "use 'mls' and/or 'social'")
    sources = list(dict.fromkeys(req.sources)) or ["mls", "social"]

    # Presence costs real money per run, so a second request while one is in
    # flight joins the running job instead of starting a second. Measured: two
    # clicks queued two jobs and fired two billed Monid runs. The UI also
    # reattaches with this jobId after a reload, where the job is otherwise
    # invisible (it has no listing or photo id).
    running = store.running_enrich_job(agent_id)
    if running:
        if set(running["request"].get("sources") or []) == set(sources):
            return {"jobId": running["id"], "status": running["status"],
                    "reused": True}
        raise HTTPException(status_code=409,
                            detail="this profile is already being enriched; "
                                   "wait for it to finish")

    job_id = store.new_job("agent_enrich", None, None,
                           {"agentId": agent_id, "sources": sources})
    _spawn(job_id, _run_enrich, job_id, agent_id, sources)
    return {"jobId": job_id, "status": "queued"}


def _run_enrich(job_id: str, agent_id: str, sources: list[str]) -> None:
    """Run each half independently and write it the moment it finishes.

    A Monid failure must not throw away a successful MLS pull, so each half
    records its own error and the job still ends `done`. Only when BOTH fail is
    the job marked failed -- the UI needs to say which half is stale, and a
    single "enrichment failed" cannot.
    """
    store.update_job(job_id, "running", result={"stage": "Reading the profile", "progress": 0.0})
    row = store.get_agent(agent_id)
    if not row:
        store.update_job(job_id, "failed", error="agent not found")
        return

    identity = {
        "name": row.get("name"), "email": row.get("email"), "phone": row.get("phone"),
        "mlsCode": row.get("mls_code"), "mlsCodes": row.get("mls_codes") or [],
        "brokerage": row.get("brokerage"), "city": row.get("city"),
        "state": row.get("state"), "zip": row.get("zip"),
    }
    failures: list[str] = []

    if "mls" in sources:
        store.update_job(job_id, "running",
                         result={"stage": "Pulling closed sales", "progress": 0.1})
        try:
            portfolio = agent.portfolio(identity)
            store.set_agent_mls(agent_id, portfolio, None)
        except Exception as exc:  # noqa: BLE001 - one half must not kill the other
            traceback.print_exc()
            store.set_agent_mls(agent_id, None, str(exc)[:500])
            failures.append(f"MLS: {exc}")

    if "social" in sources:
        store.update_job(job_id, "running",
                         result={"stage": "Finding their online presence",
                                 "progress": 0.4})
        try:
            found = social.presence(identity)
            store.set_agent_social(agent_id, found, None)
        except Exception as exc:  # noqa: BLE001 - see above
            traceback.print_exc()
            store.set_agent_social(agent_id, None, str(exc)[:500])
            failures.append(f"Presence: {exc}")

    fresh = store.get_agent(agent_id)
    if failures and len(failures) == len(sources):
        store.update_job(job_id, "failed", error="; ".join(failures)[:500])
        return
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0,
        "agent": agent_payload(fresh) if fresh else None,
    })


@app.post("/api/agents/{agent_id}/dossier")
def agent_dossier(agent_id: str, req: DossierRequest) -> dict:
    """Queue the cited public-record write-up.

    Free where presence is billed: it reads SearXNG and public pages, so it can
    be refreshed as often as wanted. It is still a job, because six searches and
    eight page reads plus two model passes take 40-90 s.
    """
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")

    running = store.running_dossier_job(agent_id)
    if running:
        return {"jobId": running["id"], "status": running["status"], "reused": True}
    if row.get("dossier") and not req.refresh:
        return {"jobId": None, "status": "done", "cached": True}

    job_id = store.new_job("agent_dossier", None, None, {"agentId": agent_id})
    _spawn(job_id, _run_dossier, job_id, agent_id)
    return {"jobId": job_id, "status": "queued"}


def _run_dossier(job_id: str, agent_id: str) -> None:
    row = store.get_agent(agent_id)
    if not row:
        store.update_job(job_id, "failed", error="agent not found")
        return
    identity = {
        "name": row.get("name"), "email": row.get("email"), "phone": row.get("phone"),
        "mlsCode": row.get("mls_code"), "mlsCodes": row.get("mls_codes") or [],
        "brokerage": row.get("brokerage"), "city": row.get("city"),
        "state": row.get("state"), "zip": row.get("zip"),
        "boards": row.get("boards") or [],
        "listingSideCount": row.get("listing_side_count"),
        "buyerSideCount": row.get("buyer_side_count"),
    }

    def progress(stage: str, fraction: float) -> None:
        store.update_job(job_id, "running", result={"stage": stage, "progress": fraction})

    store.update_job(job_id, "running",
                     result={"stage": "Searching for public records", "progress": 0.05})
    try:
        payload = dossier.build(identity, row.get("mls"), presence=row.get("social"),
                                progress=progress)
        store.set_agent_dossier(agent_id, payload, None)
    except Exception as exc:  # noqa: BLE001 - settle the job, never leave it open
        traceback.print_exc()
        store.set_agent_dossier(agent_id, None, str(exc)[:500])
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return

    fresh = store.get_agent(agent_id)
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0,
        "agent": agent_payload(fresh) if fresh else None,
    })


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #

@app.get("/api/agents/{agent_id}/marketing")
def get_agent_marketing(agent_id: str) -> dict:
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    running = store.running_agent_job(agent_id, "agent_marketing")
    return {"marketing": row.get("marketing"),
            "jobId": running["id"] if running else None}


@app.get("/api/agents/{agent_id}/marketing/{document}", response_class=HTMLResponse)
def agent_marketing_document(agent_id: str, document: str, download: bool = False):
    if document not in ("portfolio", "strategy"):
        raise HTTPException(status_code=404, detail="document not found")
    row = store.get_agent(agent_id)
    if not row or not row.get("marketing"):
        raise HTTPException(status_code=404, detail="Generate the website and strategy first")
    saved = row["marketing"]
    content = (marketing.render_website(agent_payload(row), row.get("social") or {},
                                        saved["website"], row.get("mls"))
               if document == "portfolio" else
               marketing.render_strategy(row.get("name") or "Agent", saved["strategy"],
                                         saved.get("sources", [])))
    headers = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; sandbox allow-popups allow-popups-to-escape-sandbox",
               "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{document}.html"'
    return HTMLResponse(content, headers=headers)


@app.post("/api/agents/{agent_id}/marketing")
def make_agent_marketing(agent_id: str, req: DossierRequest) -> dict:
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    running = store.running_agent_job(agent_id, "agent_marketing")
    if running:
        return {"jobId": running["id"], "status": running["status"]}
    if row.get("marketing") and not req.refresh:
        return {"jobId": None, "status": "done", "cached": True}
    job_id = store.new_job("agent_marketing", None, None, {"agentId": agent_id})
    _spawn(job_id, _run_marketing, job_id, agent_id)
    return {"jobId": job_id, "status": "queued"}


def _run_marketing(job_id: str, agent_id: str) -> None:
    try:
        row = store.get_agent(agent_id)
        if not row:
            raise ValueError("agent not found")
        store.update_job(job_id, "running", result={"stage": "Creating your website and presence strategy"})
        record = dict(row)
        record["identity"] = agent_payload(row)
        record["identity"] = {key: record["identity"].get(key) for key in
                              ("name", "email", "phone", "brokerage", "city", "state", "mlsCode")}
        payload = marketing.build(record)
        store.set_agent_marketing(agent_id, payload)
        store.update_job(job_id, "done", result={"stage": "Done"})
    except Exception as exc:
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "textModel": config.TEXT_MODEL, "imageModel": config.IMAGE_MODEL}


@app.post("/api/research")
async def web_research(req: ResearchRequest) -> dict:
    try:
        return await research.run_research(req.query)
    except (research.ResearchError, research.ResearchToolError, gateway.GatewayError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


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
        # The confirmed agent, not the listing's MLS agent: the copy is published
        # by whoever is using the Studio. None until a profile is confirmed, and
        # write_description treats that as "say nothing about the agent".
        draft = gateway.write_description(
            view, tone=req.tone, agent_notes=req.agent_notes, agent=store.current_agent(),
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
    _spawn(job_id, _run_reel, job_id, listing_id, request)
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
    _spawn(job_id, _run_edit, job_id, photo, prompt, req.quality)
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
    _spawn(new_id, _run_edit, new_id, photo,
           request.get("prompt", ""), request.get("quality", "medium"))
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
        # The confirmed agent outranks the listing's MLS agent: the person using
        # the Studio is the one the reel should be branded to, and until a
        # profile is confirmed the listing agent is the only identity we have.
        confirmed = store.current_agent()
        name = str((confirmed or {}).get("name") or "").strip() \
            or (view.get("agent") or {}).get("name") \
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
