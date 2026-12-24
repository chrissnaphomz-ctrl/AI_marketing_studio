"""FastAPI application: lookup, copywriting, photo editing, reels.

Run from the repo root:
    uvicorn api.app:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import json
import io
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import (agent, campaign_model, config, dossier, gateway, marketing, mls, skill_campaign,
               skill_campaign_export, skill_campaign_kit, social, store, video)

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
    store.fail_orphaned_jobs()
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


class CampaignStartRequest(BaseModel):
    """`settings` is stored both normalized and raw (see `_run_campaign`).

    The raw copy is what makes "no secondary channel" stick: normalization
    promotes a second chosen channel into the slot, so re-normalizing the
    normalized pair would quietly undo the agent's own choice on the next build.
    """
    refresh: bool = False
    settings: dict | None = None


class DayStatusRequest(BaseModel):
    status: str
    placementId: str | None = None


class CheckpointRequest(BaseModel):
    day: int
    metrics: list[dict] = Field(default_factory=list)
    observations: str = ""


class ProposalRequest(BaseModel):
    day: int


def _accepted_list(value: Any) -> list[str]:
    """`accepted` is a list of dotted paths; a bare string is one path."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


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
    return _agent_panel(store.current_agent())


@app.get("/api/agents/{agent_id}")
def get_agent_panel(agent_id: str) -> dict:
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    return _agent_panel(row)


def _agent_panel(row: dict | None) -> dict:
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

    def pull(source: str) -> None:
        if source == "mls":
            store.set_agent_mls(agent_id, agent.portfolio(identity), None)
        else:
            # `social.presence` runs the configured SearXNG and Monid providers
            # together. It is deliberately not a fallback chain.
            store.set_agent_social(agent_id, social.presence(identity), None)

    labels = {"mls": "closed sales", "social": "online presence"}
    starting = "Pulling " + " and ".join(labels[source] for source in sources)
    store.update_job(job_id, "running", result={"stage": starting, "progress": 0.05,
                                                  "agent": agent_payload(row)})

    # The two sources are unrelated network calls. Running them together makes
    # total time the slower source rather than their sum; each completion is
    # written to the profile and published immediately for the live UI.
    with ThreadPoolExecutor(max_workers=len(sources),
                            thread_name_prefix="agent-enrichment") as pool:
        pending = {pool.submit(pull, source): source for source in sources}
        completed_sources: set[str] = set()
        for completed, future in enumerate(as_completed(pending), 1):
            source = pending[future]
            completed_sources.add(source)
            succeeded = True
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001 - one half must not kill the other
                succeeded = False
                traceback.print_exc()
                if source == "mls":
                    store.set_agent_mls(agent_id, None, str(exc)[:500])
                    failures.append(f"MLS: {exc}")
                else:
                    store.set_agent_social(agent_id, None, str(exc)[:500])
                    failures.append(f"Presence: {exc}")

            fresh = store.get_agent(agent_id)
            remaining = [labels[item] for item in sources if item not in completed_sources]
            stage = (f"{labels[source].capitalize()} ready" if succeeded else
                     f"{labels[source].capitalize()} could not be loaded")
            if remaining:
                stage += f" · still checking {' and '.join(remaining)}"
            store.update_job(job_id, "running", result={
                "stage": stage,
                "progress": round(0.05 + (0.85 * completed / len(sources)), 3),
                "agent": agent_payload(fresh) if fresh else None,
            })

    fresh = store.get_agent(agent_id)
    if failures and len(failures) == len(sources):
        store.update_job(job_id, "failed",
                         result={"stage": "Profile sources failed", "progress": 1.0,
                                 "agent": agent_payload(fresh) if fresh else None},
                         error="; ".join(failures)[:500])
        return
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0,
        "agent": agent_payload(fresh) if fresh else None,
    })


@app.post("/api/agents/{agent_id}/dossier")
def agent_dossier(agent_id: str, req: DossierRequest) -> dict:
    """Queue the cited public-record write-up.

    It searches through the API's configured provider and reads public pages.
    It is still a job, because six searches and eight page reads plus two model
    passes take 40-90 s.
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
# 14-day campaign
# --------------------------------------------------------------------------- #

def _maybe(module_name: str):
    """Import a sibling workstream's module lazily.

    The planner, the video renderer and the HTML export are separate files with
    separate owners. Importing them at module scope would make one missing file
    take down every route in this app (a 500 on `/api/health`, not just on the
    campaign), so each is resolved at call time and a missing one becomes an
    actionable 503 instead of an ImportError at startup.

    A missing dependency *inside* one of them is deliberately not swallowed: that
    is a broken install, and reporting "not installed yet" for it would send the
    next reader looking for the wrong file.
    """
    try:
        return importlib.import_module(f".{module_name}", __package__)
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.rsplit(".", 1)[-1] == module_name:
            return None
        raise


MISSING_MODULE_HINT = {
    "campaign_planner": "The 14-day planner is not installed yet — the plan cannot be "
                        "generated or revised in this build",
    "campaign_video": "The preview renderer is not installed yet — the plan is saved, "
                      "but this build cannot draw the teaser",
    "campaign_export": "The export renderer is not installed yet — the plan is saved, "
                       "but this build cannot print it",
}


def _hint(module_name: str) -> str:
    return MISSING_MODULE_HINT.get(
        module_name, f"The {module_name.replace('_', ' ')} module is not installed yet")


def _agent_for_campaign(agent_id: str) -> dict:
    """One place to enforce that the campaign belongs to a real agent.

    The campaign lives on the agent row and days are addressed by id inside it,
    so every route resolves the agent first and never trusts a free index from
    the client.
    """
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    return row


def _campaign_for(agent_id: str) -> tuple[dict, dict]:
    row = _agent_for_campaign(agent_id)
    campaign = row.get("campaign")
    if not isinstance(campaign, dict) or not campaign.get("days"):
        raise HTTPException(status_code=404, detail="no campaign yet")
    return row, campaign


def _day_index(campaign: dict, day_id: str) -> int:
    for index, day in enumerate(campaign.get("days") or []):
        if isinstance(day, dict) and day.get("id") == day_id:
            return index
    raise HTTPException(status_code=404, detail="day not found in this campaign")


def _agent_name(row: dict) -> str:
    return str(row.get("name") or "").strip()


def _campaign_save(agent_id: str, campaign: dict, *,
                   not_newer_than: float | None = None, touch: bool = True) -> None:
    """Persist and refuse a write that would revert a newer edit (409)."""
    if not store.set_agent_campaign(agent_id, campaign, not_newer_than=not_newer_than,
                                    touch=touch):
        current = (store.get_agent(agent_id) or {}).get("campaign") or {}
        raise HTTPException(
            status_code=409,
            detail=f"this campaign changed while you were editing it "
                   f"(revision {current.get('revision')}); reload and try again",
        )


def _empty_preview() -> dict:
    return {
        "previewId": None, "status": "none", "videoUrl": None, "posterUrl": None,
        "seconds": None, "width": None, "height": None, "fingerprint": None,
        "createdAt": None, "error": None, "mode": None, "label": None,
        "fps": None, "cards": [],
    }


@app.get("/api/agents/{agent_id}/campaign")
def get_agent_campaign(agent_id: str) -> dict:
    """The saved plan plus the id of any generation still in flight.

    `jobId` is what lets the page reattach after a reload: a campaign job has no
    listing or photo id, so nothing else could find it. `proposalJobId` is
    reported separately because a reload cannot otherwise tell a plan build from
    a revision proposal, and the two finish with different messages.
    """
    row = _agent_for_campaign(agent_id)
    running = store.running_agent_job(agent_id, "agent_campaign")
    proposal = store.running_agent_job(agent_id, "agent_campaign_proposal")
    return {
        "campaign": row.get("campaign") or None,
        "jobId": running["id"] if running else None,
        "jobStatus": running["status"] if running else None,
        "proposalJobId": proposal["id"] if proposal else None,
        "proposalJobStatus": proposal["status"] if proposal else None,
    }


@app.post("/api/agents/{agent_id}/campaign")
def make_agent_campaign(agent_id: str, req: CampaignStartRequest) -> dict:
    """Start (or join) the 14-day plan.

    Three answers, in this order: an identical job already running (join it),
    a stored campaign and no refresh request (nothing to do, nothing to bill),
    and otherwise a new job. The order matters — the cache check must not run
    before the running check, or a second click during a refresh would report
    "cached" for the plan that refresh is replacing.
    """
    row = _agent_for_campaign(agent_id)

    running = store.running_agent_job(agent_id, "agent_campaign")
    if running:
        # Same work: joining is free and idempotent. A different `refresh` or a
        # changed settings object is different work, and doing it twice at once
        # would bill two generations and race two writes.
        request = running.get("request") or {}
        same = bool(request.get("refresh")) == bool(req.refresh) and \
            (request.get("settings") or {}) == (req.settings or {})
        if same:
            return {"jobId": running["id"], "status": running["status"], "reused": True}
        raise HTTPException(status_code=409,
                            detail="a campaign is already being generated for this "
                                   "agent; wait for it to finish")

    stored = row.get("campaign")
    if isinstance(stored, dict) and stored.get("days") and not req.refresh:
        return {"campaign": stored, "status": "done", "cached": True}

    # Reaching here means either a refresh was asked for or nothing is stored
    # yet, so those are the only two modes. The UI shows "Rebuilding" vs
    # "Building" from this, and a third value would never be produced.
    mode = "refresh" if req.refresh else "create"

    settings_input = req.settings if isinstance(req.settings, dict) else {}
    job_id = store.new_job("agent_campaign", None, None, {
        "agentId": agent_id,
        "refresh": req.refresh,
        "settings": settings_input,
    })
    _spawn(job_id, _run_campaign, job_id, agent_id, settings_input)
    return {"jobId": job_id, "status": "queued", "mode": mode}


def _run_campaign(job_id: str, agent_id: str, settings_input: dict) -> None:
    """Generate the plan on a worker thread.

    The whole point is that a failure is not destructive: the job records the
    reason and the previously saved campaign is left exactly as it was. A
    ValueError from the planner is the expected shape of "the model returned
    something unusable", so it reads as a sentence in the UI, not a stack trace.
    """
    store.update_job(job_id, "running", result={"stage": "Reading the profile", "progress": 0.02})
    row = store.get_agent(agent_id)
    if not row:
        store.update_job(job_id, "failed", error="agent not found")
        return

    previous = row.get("campaign") if isinstance(row.get("campaign"), dict) else None
    # The `updatedAt` this job can safely build on. Anything newer written while
    # it runs is a user edit and wins; the job then declines to overwrite it.
    started_from = float(previous.get("updatedAt") or 0.0) if previous else None

    def progress(stage: str, fraction: float) -> None:
        store.update_job(job_id, "running",
                         result={"stage": stage, "progress": round(max(0.0, min(1.0, fraction)), 3)})

    planner = _maybe("campaign_planner")
    if planner is None:
        store.update_job(job_id, "failed", error=_hint("campaign_planner"))
        return

    try:
        area = ", ".join(part for part in (row.get("city"), row.get("state")) if part)
        handles = campaign_model.default_settings(row).get("handles") or {}
        # `settingsInput` is the round-trip carrier: the client-shaped dict, never
        # the normalized one. Normalization promotes a second chosen channel into
        # the secondary slot, so re-normalizing what we *stored as normalized*
        # would undo an agent's explicit "no secondary channel" on the next
        # reload. A submit that names no settings inherits the carrier rather
        # than starting from `{}`, because `{}` would normalize to the defaults
        # and change channels the agent never touched.
        basis = settings_input or previous.get("settingsInput") or previous.get("settings") or {}
        settings = campaign_model.normalize_settings(basis, agents_area=area, handles=handles)
    except campaign_model.CampaignError as exc:
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return
    except Exception as exc:  # noqa: BLE001 - settle the job, never leave it open
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return

    try:
        proposed = planner.build_campaign(row, settings, progress)
        if not isinstance(proposed, dict):
            raise campaign_model.CampaignError("the planner returned no plan")
        campaign = campaign_model.validate_campaign(
            proposed,
            agent_id=agent_id,
            agent_name=_agent_name(row),
            settings=settings,
            revision=int((previous or {}).get("revision") or 0) + 1,
        )
    except (campaign_model.CampaignError, ValueError) as exc:
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return
    except Exception as exc:  # noqa: BLE001 - a gateway failure must not erase the plan
        traceback.print_exc()
        store.update_job(job_id, "failed", error=f"{exc}"[:500])
        return

    # The plan is new, so every day's preview starts empty: the old files belong
    # to the old copy and carrying their fingerprint forward would claim they
    # still match. The files themselves stay on disk and are simply unreferenced.
    campaign["settingsInput"] = basis
    campaign["generatedAt"] = time.time()
    campaign["updatedAt"] = time.time()
    for day in campaign["days"]:
        day["preview"] = _empty_preview()

    if not store.set_agent_campaign(agent_id, campaign, not_newer_than=started_from):
        store.update_job(job_id, "done", result={
            "stage": "Kept your newer edits",
            "progress": 1.0,
            "discarded": True,
            "note": "the saved plan was edited while this was generating, so it was kept",
        })
        return
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0,
        "revision": campaign["revision"],
        "campaign": campaign,
    })


DAY_EDIT_FIELDS = ("objective", "rationale", "rationaleKind", "minutes", "prepare",
                   "creative", "placements", "followUp", "checklist", "locked",
                   "status", "evidence", "kind", "format")


@app.put("/api/agents/{agent_id}/campaign/days/{day_id}")
def update_campaign_day(agent_id: str, day_id: str, patch: dict = Body(...)) -> dict:
    """Edit exactly one day.

    The stored day is merged with the patch, then the whole day is re-validated:
    a partial edit to a reel must still leave a reel with scenes, and merging
    before validating is the only way to check that. Anything the client did not
    name keeps its stored value.
    """
    row, campaign = _campaign_for(agent_id)
    index = _day_index(campaign, day_id)
    stored_day = campaign["days"][index]
    if not isinstance(patch, dict) or not patch:
        raise HTTPException(status_code=422, detail="send at least one field to change")

    unknown = sorted(set(patch) - set(DAY_EDIT_FIELDS) - {"expectedRevision"})
    if unknown:
        raise HTTPException(status_code=422,
                            detail=f"these fields cannot be edited here: {', '.join(unknown)}")

    expected = patch.get("expectedRevision")
    if expected is not None:
        try:
            expected_int = int(expected)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="expectedRevision must be a number") from None
        if expected_int != int(campaign.get("revision") or 0):
            raise HTTPException(
                status_code=409,
                detail=f"this plan is now revision {campaign.get('revision')}; "
                       f"you edited revision {expected_int}",
            )

    if stored_day.get("status") == "done":
        # A finished day is a record of what happened, not a draft. Its checklist
        # and its locks stay editable; the copy does not.
        blocked = sorted(set(patch) - {"checklist", "locked", "expectedRevision"})
        if blocked:
            raise HTTPException(
                status_code=422,
                detail=f"day {day_id} is marked done; only its checklist and locks "
                       f"can change ({', '.join(blocked)})",
            )

    if "locked" in patch:
        try:
            patch = {**patch, "locked": _normalize_locks(patch["locked"])}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    protected = _locked_field_in(patch, stored_day.get("locked"))
    if protected:
        raise HTTPException(
            status_code=422,
            detail=f"{protected} is locked on this day; unlock it before editing",
        )

    merged = _merge_day(stored_day, patch)
    try:
        checked = campaign_model.validate_day(merged, index,
                                              channels=list(campaign["settings"]["channels"]))
    except campaign_model.CampaignError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Validation rebuilds the day from its inputs, so server-owned state is put
    # back afterwards: the preview record and the day's identity.
    checked["preview"] = _stale_if_changed(_agent_name(row), stored_day, checked)
    campaign["days"][index] = checked
    campaign["revision"] = int(campaign.get("revision") or 0) + 1
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign}


def _normalize_locks(value: Any) -> list[str]:
    """A day's lock list, from either shape a client may send.

    Accepts one dotted path or a list of them, drops blanks, trims stray dots and
    caps the count. A `"."` is dropped as well as an empty string: `path_is_locked`
    treats an entry as a prefix, and `.` (or an entry that trims down to nothing)
    would match every path and lock the whole day with no way to see why.
    """
    if value is None:
        return []
    if isinstance(value, str):
        entries: list[Any] = [value]
    elif isinstance(value, list):
        entries = value
    else:
        raise ValueError("locked must be a list of field paths, or one path")

    cleaned: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            raise ValueError("each lock must be a field path like 'creative'")
        text = entry.strip().strip(".").replace("..", ".")
        if not text:
            # "" and "." both mean "protect everything", which is never what a
            # user meant toggling one field.
            continue
        if text not in cleaned:
            cleaned.append(text)
        if len(cleaned) == 12:
            break
    return cleaned


def _merge_day(stored: dict, patch: dict) -> dict:
    """Merge a partial edit into the stored day.

    Objects merge one level deep so a client can send only `creative.hook`.
    A list replaces, item by item: an item that names an `id` the day already
    has merges into that item — which is how a ticked checklist row or a
    placement already marked `posted` survives an unrelated save — and an item
    without one is taken as new, so a placement for a different channel can
    never inherit the previous channel's id by sitting in the same position.
    """
    merged = copy.deepcopy(stored)
    for key, value in patch.items():
        if key == "expectedRevision":
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        elif isinstance(value, list):
            prior = [item for item in (merged.get(key) or []) if isinstance(item, dict)]
            by_id = {str(item["id"]): item for item in prior if item.get("id")}
            by_position = prior if all(not item.get("id") for item in prior) else None
            merged[key] = [
                _merge_item(item, by_id, by_position, pos)
                for pos, item in enumerate(value)
            ]
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _merge_item(item: Any, by_id: dict, by_position: list | None, pos: int) -> Any:
    if not isinstance(item, dict):
        return copy.deepcopy(item)
    base = by_id.get(str(item.get("id"))) if item.get("id") else None
    if base is None and by_position is not None and pos < len(by_position):
        base = by_position[pos]
    if base is None:
        return copy.deepcopy(item)
    return {**base, **item}


def _patch_paths(patch: Any, prefix: str = "") -> list[tuple[str, list[str]]]:
    """Flatten an edit into dotted paths, so a nested lock can be checked.

    `{"creative": {"hook": "..."}}` becomes `[("creative", ["creative"]),
    ("creative.hook", ["creative", "hook"])]` — both entries matter: replacing
    all of `creative` rewrites a locked `creative.hook` just as surely as
    addressing the hook directly would.
    """
    out: list[tuple[str, list[str]]] = []
    if isinstance(patch, dict):
        for key, value in patch.items():
            dotted = f"{prefix}.{key}".strip(".")
            parts = [part for part in dotted.split(".") if part]
            out.append((dotted, parts))
            out.extend(_patch_paths(value, dotted))
    elif isinstance(patch, list):
        for item in patch:
            out.extend(_patch_paths(item, prefix))
    return out


def _locked_field_in(patch: dict, locked: Any) -> str | None:
    """The first field the patch would rewrite that a lock protects.

    Both directions of overlap count: editing below a lock is caught by
    `path_is_locked`, and replacing a whole object that contains a lock is
    caught by the dotted comparison. A patch that only carries `locked` is the
    agent unlocking, which is always allowed — otherwise a lock could never be
    lifted.
    """
    if not isinstance(locked, list) or not locked:
        return None
    entries = [str(item).strip(".") for item in locked if str(item or "").strip(".")]
    if not entries:
        return None
    for dotted, parts in _patch_paths({k: v for k, v in patch.items()
                                       if k not in ("locked", "expectedRevision")}):
        for entry in entries:
            if dotted == entry or dotted.startswith(entry + ".") or entry.startswith(dotted + "."):
                return dotted
    return None


def _preview_fingerprint(agent_name: str, day: dict) -> str:
    from . import campaign_motion

    return campaign_motion.fingerprint(agent_name, day)


def _stale_if_changed(agent_name: str, before: dict, after: dict) -> dict:
    """Carry the old preview forward, relabelled stale if its inputs moved.

    Only `status` changes: the file and its URLs stay, because a five-second
    render is cheap to repeat but the agent may still want to show the clip they
    had while the new one is drawn. A fingerprint that already differed was
    stale before this edit, so it is not relabelled a second time.
    """
    preview = dict(before.get("preview") or _empty_preview())
    if preview.get("status") in ("ready", "stale"):
        was = preview.get("fingerprint")
        now = _preview_fingerprint(agent_name, after)
        if was and now != was:
            preview["status"] = "stale"
    return preview


@app.post("/api/agents/{agent_id}/campaign/days/{day_id}/status")
def set_campaign_day_status(agent_id: str, day_id: str, req: DayStatusRequest) -> dict:
    """Record what the agent did. Never an account connection, never a publish.

    With `placementId`, only that placement moves; the day's own status is left
    alone, because finishing one channel's post is not finishing the day.
    """
    _, campaign = _campaign_for(agent_id)
    index = _day_index(campaign, day_id)
    day = campaign["days"][index]

    if req.placementId:
        if req.status not in campaign_model.PLACEMENT_STATES:
            raise HTTPException(
                status_code=422,
                detail=f"a placement status is one of "
                       f"{', '.join(campaign_model.PLACEMENT_STATES)}",
            )
        for placement in day.get("placements") or []:
            if placement.get("id") == req.placementId:
                placement["status"] = req.status
                break
        else:
            raise HTTPException(status_code=404, detail="placement not found on this day")
        # A placement change is progress, not a plan edit; it must not make a
        # running generation think the plan changed underneath it.
        campaign["revision"] = int(campaign.get("revision") or 0) + 1
        _campaign_save(agent_id, campaign)
        return {"campaign": campaign}

    if req.status not in campaign_model.DAY_STATUS:
        raise HTTPException(
            status_code=422,
            detail=f"day status is one of {', '.join(campaign_model.DAY_STATUS)}",
        )
    day["status"] = req.status
    campaign["revision"] = int(campaign.get("revision") or 0) + 1
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign}


# --- preview --------------------------------------------------------------- #

@app.get("/api/agents/{agent_id}/campaign/days/{day_id}/preview")
def get_campaign_preview(agent_id: str, day_id: str) -> dict:
    _, campaign = _campaign_for(agent_id)
    day = campaign["days"][_day_index(campaign, day_id)]
    running = store.running_agent_job(agent_id, "agent_campaign_preview", day_id=day_id)
    return {
        "preview": day.get("preview") or _empty_preview(),
        "jobId": running["id"] if running else None,
        "jobStatus": running["status"] if running else None,
    }


@app.post("/api/agents/{agent_id}/campaign/days/{day_id}/preview")
def make_campaign_preview(agent_id: str, day_id: str) -> dict:
    """Render the five-second teaser, or hand back the one that still matches.

    Three short-circuits, all before any work: an identical render already in
    flight is joined, a ready preview with the same fingerprint is returned as
    it stands, and only then is a job started. Each one is a wasted CPU render
    the UI would otherwise pay for by double-clicking or reloading.
    """
    row, campaign = _campaign_for(agent_id)
    index = _day_index(campaign, day_id)
    day = campaign["days"][index]

    running = store.running_agent_job(agent_id, "agent_campaign_preview", day_id=day_id)
    if running:
        return {"jobId": running["id"], "status": running["status"], "reused": True}

    fingerprint = _preview_fingerprint(_agent_name(row), day)
    preview = day.get("preview") or {}
    if preview.get("status") == "ready" and preview.get("fingerprint") == fingerprint \
            and preview.get("videoUrl"):
        return {"jobId": None, "status": "ready", "cached": True, "preview": preview}

    if _maybe("campaign_video") is None:
        raise HTTPException(status_code=503, detail=_hint("campaign_video"))

    preview_dir = config.DATA_DIR / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    job_id = store.new_job("agent_campaign_preview", None, None, {
        "agentId": agent_id, "dayId": day_id, "revision": campaign.get("revision"),
    })
    _spawn(job_id, _run_campaign_preview, job_id, agent_id, day_id,
           fingerprint, str(preview_dir))
    return {"jobId": job_id, "status": "queued"}


def _run_campaign_preview(job_id: str, agent_id: str, day_id: str,
                          fingerprint: str, preview_dir: str) -> None:
    """Render one day's teaser.

    The renderer is handed a copy of the day, not the live object: `ffmpeg`
    spawning is a background side effect and must not race an edit that lands
    mid-render. A dirty write guard then keeps the result off a plan that moved
    on while it rendered.
    """
    store.update_job(job_id, "running", result={"stage": "Drawing the teaser", "progress": 0.1})
    row = store.get_agent(agent_id)
    campaign = (row or {}).get("campaign")
    if not isinstance(campaign, dict):
        store.update_job(job_id, "failed", error="the campaign is gone")
        return
    try:
        index = _day_index(campaign, day_id)
    except HTTPException:
        store.update_job(job_id, "failed", error="that day is no longer in the campaign")
        return

    day = copy.deepcopy(campaign["days"][index])
    prior = day.get("preview") or {}
    if prior.get("status") == "ready" and prior.get("fingerprint") == fingerprint:
        # Identical work finished first — the second click or a second tab
        # already drew this exact file.
        store.update_job(job_id, "done", result={"stage": "Done", "progress": 1.0,
                                                 "preview": prior})
        return

    renderer = _maybe("campaign_video")
    if renderer is None:
        store.update_job(job_id, "failed", error=_hint("campaign_video"))
        return

    # Keep the previous fingerprint attached to the previous file until success.
    # Show the in-flight state on the day so a second tab (or a reload) sees
    # "rendering" instead of the previous preview with no sign of the job. The
    # last good file is kept, so the player still has something to show.
    _set_preview(agent_id, day_id, {"status": "rendering", "error": None}, touch=False)

    def on_stage(message: str, fraction: float) -> None:
        stage = {"stage": message, "progress": round(max(0.0, min(1.0, fraction)), 3)}
        store.update_job(job_id, "running", result=stage)

    try:
        from . import campaign_motion

        try:
            result = campaign_motion.render_motion_preview(
                day, _agent_name(row), Path(preview_dir), on_stage=on_stage)
            if not isinstance(result, dict) or not result.get("videoPath"):
                raise RuntimeError("the renderer returned no video")
        except Exception as motion_exc:  # noqa: BLE001 - the card teaser is the fallback
            # The motion renderer draws every frame itself with Pillow, which
            # can fail where FFmpeg's own text cards would not (a missing font
            # asset, an unsupported filter). Fall back rather than leave the day
            # without a preview; the stored `mode` and `label` say which
            # renderer drew the file, so the substitution is never invisible.
            traceback.print_exc()
            if on_stage:
                on_stage("Drawing text cards instead", 0.35)
            result = renderer.render_preview(day, _agent_name(row), Path(preview_dir))
            if not isinstance(result, dict) or not result.get("videoPath"):
                raise RuntimeError("the card renderer returned no video") from motion_exc
        video_path = Path(result["videoPath"])
        poster_path = Path(result["posterPath"]) if result.get("posterPath") else None
        preview = {
            "previewId": result.get("previewId") or video_path.stem,
            "status": "ready",
            "mode": result.get("mode") or campaign_model.PREVIEW_MODE,
            "label": result.get("label") or campaign_model.PREVIEW_LABEL,
            "videoUrl": store.media_url(str(video_path)),
            "posterUrl": store.media_url(str(poster_path)) if poster_path else None,
            "seconds": result.get("seconds"),
            "width": result.get("width"),
            "height": result.get("height"),
            "fps": result.get("fps"),
            "fingerprint": result.get("fingerprint") or fingerprint,
            "createdAt": time.time(),
            "error": None,
            "cards": result.get("cards") or [],
        }
    except Exception as exc:  # noqa: BLE001 - a failed render is a shown error
        traceback.print_exc()
        message = _preview_error(exc)
        _set_preview(agent_id, day_id, {"status": "failed", "error": message}, touch=False)
        store.update_job(job_id, "failed", error=message)
        return

    _set_preview(agent_id, day_id, preview, touch=False)
    store.update_job(job_id, "done", result={"stage": "Done", "progress": 1.0,
                                             "preview": preview})


def _preview_error(exc: Exception) -> str:
    """Turn a renderer failure into something the agent can act on."""
    text = str(exc).strip() or exc.__class__.__name__
    lowered = text.lower()
    if "ffmpeg" in lowered and ("not found" in lowered or "no such file" in lowered):
        return "ffmpeg is not installed on the server, so a preview cannot be drawn"
    if "timeout" in lowered or "timed out" in lowered:
        return "the preview took too long to render; try again"
    return text[:400]


def _set_preview(agent_id: str, day_id: str, changes: dict, *, touch: bool) -> None:
    """Update only the day's preview, under the store's lock.

    Two properties come from the read-modify-write. Concurrent preview jobs stay
    safe, because each write starts from whatever is stored and so carries the
    other day's finished render. And a failure is never destructive: only the
    keys in `changes` move, so a failed re-render keeps `videoUrl` and
    `posterUrl` of the last good file while its `status` says it is out of date
    — the UI can still play what used to work.
    """
    def mutate(campaign: dict) -> bool:
        days = campaign.get("days") or []
        for day in days:
            if isinstance(day, dict) and day.get("id") == day_id:
                day["preview"] = {**_empty_preview(), **(day.get("preview") or {}), **changes}
                return True
        return False  # the day is gone; nothing to write

    store.update_agent_campaign(agent_id, mutate, touch=touch)


# --- checkpoints ----------------------------------------------------------- #

@app.post("/api/agents/{agent_id}/campaign/checkpoints")
def submit_campaign_checkpoint(agent_id: str, req: CheckpointRequest) -> dict:
    """Record one results window and the change since the previous one.

    Submitting the same day twice replaces it: a typo corrected five minutes
    later must not become a second data point, or every later delta would be
    measured against the mistake.
    """
    row, campaign = _campaign_for(agent_id)
    try:
        checkpoint = campaign_model.normalize_checkpoint(
            {"day": req.day, "metrics": req.metrics, "observations": req.observations},
            campaign=campaign,
        )
    except campaign_model.CampaignError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    checkpoints = [c for c in (campaign.get("checkpoints") or []) if isinstance(c, dict)]
    previous = _previous_checkpoint(checkpoints, checkpoint["day"])
    replaced = any(int(c.get("day") or 0) == checkpoint["day"] for c in checkpoints)
    checkpoints = [c for c in checkpoints if int(c.get("day") or 0) != checkpoint["day"]]
    checkpoints.append(checkpoint)
    checkpoints.sort(key=lambda c: int(c.get("day") or 0))
    campaign["checkpoints"] = checkpoints

    deltas = campaign_model.compare_windows(previous, checkpoint)
    campaign["revision"] = int(campaign.get("revision") or 0) + 1
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign, "deltas": deltas, "replaced": replaced}


def _previous_checkpoint(checkpoints: list[dict], day: int) -> dict | None:
    """The latest earlier window. Same-day submissions are not a baseline."""
    earlier = [c for c in checkpoints if int(c.get("day") or 0) < day]
    if not earlier:
        return None
    return max(earlier, key=lambda c: int(c.get("day") or 0))


# --- proposals ------------------------------------------------------------- #

@app.post("/api/agents/{agent_id}/campaign/proposal")
def make_campaign_proposal(agent_id: str, req: ProposalRequest) -> dict:
    """Ask for a revision of the remaining days, given what the results show.

    A proposal is stored, never applied: the agent sees the current and the
    proposed text side by side and accepts a subset. So the model call is safe
    to run whenever it is asked for, and a bad answer costs nothing but a retry.
    """
    _, campaign = _campaign_for(agent_id)
    if req.day >= len(campaign["days"]):
        raise HTTPException(status_code=422, detail="no campaign days remain to revise")
    if req.day not in campaign_model.REVIEW_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"a revision is offered on days "
                   f"{', '.join(str(d) for d in campaign_model.REVIEW_DAYS)}",
        )
    if not any(int(c.get("day") or 0) == req.day
               for c in (campaign.get("checkpoints") or []) if isinstance(c, dict)):
        raise HTTPException(
            status_code=422,
            detail=f"enter the day {req.day} results first — a revision needs evidence",
        )

    running = store.running_agent_job(agent_id, "agent_campaign_proposal")
    if running:
        return {"jobId": running["id"], "status": running["status"], "reused": True}

    if _maybe("campaign_planner") is None:
        raise HTTPException(status_code=503, detail=_hint("campaign_planner"))

    job_id = store.new_job("agent_campaign_proposal", None, None,
                           {"agentId": agent_id, "day": req.day})
    _spawn(job_id, _run_campaign_proposal, job_id, agent_id, req.day)
    return {"jobId": job_id, "status": "queued"}


def _run_campaign_proposal(job_id: str, agent_id: str, day: int) -> None:
    store.update_job(job_id, "running", result={"stage": "Reading your results", "progress": 0.1})
    row = store.get_agent(agent_id)
    campaign = (row or {}).get("campaign")
    if not isinstance(campaign, dict):
        store.update_job(job_id, "failed", error="the campaign is gone")
        return
    started_from = float(campaign.get("updatedAt") or 0.0)

    planner = _maybe("campaign_planner")
    if planner is None:
        store.update_job(job_id, "failed", error=_hint("campaign_planner"))
        return
    if not callable(getattr(planner, "build_proposal", None)):
        # The planner exists but this build of it predates revisions. Saying so
        # points at the one missing function instead of the whole module.
        store.update_job(job_id, "failed",
                         error="Revisions are not available in this build — the "
                               "planner has no proposal step yet")
        return

    try:
        proposal = planner.build_proposal(copy.deepcopy(campaign), day)
        proposal = _validated_proposal(proposal, campaign, day)
    except campaign_model.CampaignError as exc:
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return
    except Exception as exc:  # noqa: BLE001 - a gateway failure is a message
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return

    fresh = store.get_agent(agent_id)
    latest = (fresh or {}).get("campaign")
    if not isinstance(latest, dict):
        store.update_job(job_id, "failed", error="the campaign is gone")
        return
    latest["proposal"] = proposal
    if not store.set_agent_campaign(agent_id, latest, not_newer_than=started_from):
        store.update_job(job_id, "done", result={
            "stage": "Kept your newer edits", "progress": 1.0, "discarded": True})
        return
    store.update_job(job_id, "done", result={
        "stage": "Done", "progress": 1.0, "proposal": proposal,
        "campaign": latest,
    })


def _validated_proposal(raw: Any, campaign: dict, day: int) -> dict:
    """Keep only changes that still point at something real.

    A path that does not resolve would make "current" disagree with the plan and
    an apply would write into a hole. Dropping the change is better than
    rejecting the whole proposal: the model typically gets most of them right.
    """
    if not isinstance(raw, dict):
        raise campaign_model.CampaignError("the planner returned no proposal")
    changes: list[dict] = []
    dropped: list[dict] = []
    for item in raw.get("changes") or []:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        if isinstance(path, str):
            path = _parse_path(path)
        if not path:
            dropped.append({"path": item.get("path"), "reason": "it cannot be read as a path"})
            continue
        current = campaign_model.resolve_path(campaign, path)
        if current is campaign_model._MISSING:
            dropped.append({"path": path, "reason": "this field is not in the plan"})
            continue
        locked = campaign_model.campaign_path_locked(campaign, path)
        changes.append({
            "path": path,
            "current": current if current is not campaign_model._MISSING else None,
            "proposed": item.get("proposed"),
            "label": campaign_model.clean_text(item.get("label"), 80),
            "reason": campaign_model.clean_text(item.get("reason"), 400),
            "locked": locked,
        })
    if not changes:
        raise campaign_model.CampaignError(
            "the planner proposed no usable changes; keep the current plan"
        )
    # `forDay` is the earliest day the proposal actually touches, derived from
    # the surviving changes rather than copied from the checkpoint day: the
    # planner's own value is computed before any change is dropped, so a proposal
    # whose only day-7 change was rejected would otherwise claim to start at 7.
    # The UI compares it against today's date to say "this is ahead of you".
    affected = sorted({item["path"][1] + 1 for item in changes
                       if len(item["path"]) > 1 and isinstance(item["path"][1], int)})
    proposal = {
        "id": campaign_model.clean_text(raw.get("id"), 40) or f"p-{int(time.time())}",
        "at": time.time(),
        "forDay": affected[0] if affected else day,
        "observation": campaign_model.clean_text(raw.get("observation"), 800),
        "hypothesis": campaign_model.clean_text(raw.get("hypothesis"), 600),
        "evidence": [
            {"label": campaign_model.clean_text(e.get("label"), 240),
             "source": campaign_model.clean_text(e.get("source"), 80) or "agent-entered"}
            for e in (raw.get("evidence") or [])[:6] if isinstance(e, dict)
        ],
        "changes": changes,
        "affectedDays": affected,
        "note": campaign_model.clean_text(raw.get("note"), 600),
        "dropped": dropped,
    }
    return proposal


def _parse_path(text: str) -> list | None:
    """`days.7.creative.hook` -> `["days", 7, "creative", "hook"]`.

    A path is a list of dotted tokens; `None` means "not a path at all" and an
    empty list means the same. Callers check both, because a model that answers
    with `""` for a field it could not fill must not become a no-op change.
    """
    parts: list = []
    for chunk in str(text or "").split("."):
        if not chunk:
            return None
        parts.append(int(chunk) if chunk.isdigit() else chunk)
    return parts or None


@app.post("/api/agents/{agent_id}/campaign/proposal/apply")
def apply_campaign_proposal(agent_id: str, body: dict = Body(...)) -> dict:
    """Apply only the accepted, unlocked, future-dated changes.

    Three things are refused, each for a different reason and each reported
    separately, because the UI has to explain an accepted line that did not
    change: a locked path, a day that is already finished (applying to it would
    rewrite a record of what happened), and a path that no longer exists.
    """
    _, campaign = _campaign_for(agent_id)
    proposal = campaign.get("proposal")
    if not isinstance(proposal, dict):
        raise HTTPException(status_code=404, detail="there is no proposal to apply")

    accepted = _accepted_list(body.get("accepted"))
    if not accepted:
        raise HTTPException(status_code=422,
                            detail="send the changes you accept, as dotted paths")

    changes = {
        ".".join(str(part) for part in item["path"]): item
        for item in (proposal.get("changes") or [])
        if isinstance(item, dict) and isinstance(item.get("path"), list)
    }
    applied: list[dict] = []
    skipped: list[dict] = []
    for dotted in accepted:
        change = changes.get(dotted)
        path = _parse_path(dotted)
        if change is None or path is None:
            skipped.append({"path": dotted, "reason": "not part of this proposal"})
            continue
        if campaign_model.campaign_path_locked(campaign, path):
            skipped.append({"path": dotted, "reason": "locked"})
            continue
        if _day_is_finished(path, campaign):
            skipped.append({"path": dotted, "reason": "that day is already done"})
            continue
        if not campaign_model.set_path(campaign, path, change.get("proposed")):
            skipped.append({"path": dotted, "reason": "this field is not in the plan"})
            continue
        applied.append({"path": dotted, "value": change.get("proposed")})

    if not applied:
        # Nothing landed, so this is not a revision: leave the plan and the
        # proposal exactly as they were and let the UI explain the skips.
        return {"campaign": campaign, "applied": [], "skipped": skipped}

    # An applied change to a publishing day invalidates its teaser. Rehashed
    # here rather than trusting the proposal to list the days it moved.
    for index, day in enumerate(campaign["days"]):
        if not any(_path_hits_day(item["path"], index) for item in applied):
            continue
        if (day.get("preview") or {}).get("status") in ("ready", "stale"):
            day["preview"] = {**_empty_preview(), **day["preview"], "status": "stale"}

    campaign["revision"] = int(campaign.get("revision") or 0) + 1
    campaign.setdefault("revisions", []).append({
        "at": time.time(),
        "revision": campaign["revision"],
        "proposalId": proposal.get("id"),
        "forDay": proposal.get("forDay"),
        "applied": [item["path"] for item in applied],
        "skipped": [item["path"] for item in skipped],
    })
    campaign["proposal"] = None
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign, "applied": applied, "skipped": skipped}


def _day_is_finished(path: list, campaign: dict) -> bool:
    """A finished day is a record of what happened, so a revision never rewrites it.

    Deliberately only `status == "done"`, not "any day at or before the
    checkpoint": the planner's own `forDay` is the earliest day it proposes to
    change, so comparing against it would skip the proposal's own first change.
    The planner already refuses to propose anything before the checkpoint.
    """
    if len(path) < 2 or path[0] != "days" or not isinstance(path[1], int):
        return False
    days = campaign.get("days") or []
    if not 0 <= path[1] < len(days):
        return False
    return days[path[1]].get("status") == "done"


def _path_hits_day(path: list, index: int) -> bool:
    return len(path) > 1 and path[0] == "days" and path[1] == index


@app.delete("/api/agents/{agent_id}/campaign/proposal")
def dismiss_campaign_proposal(agent_id: str) -> dict:
    """Keep the current plan. The suggestion is discarded, the plan is untouched."""
    _, campaign = _campaign_for(agent_id)
    campaign["proposal"] = None
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign}


@app.post("/api/agents/{agent_id}/campaign/settings")
def update_campaign_settings(agent_id: str, body: dict = Body(...)) -> dict:
    """Change the schedule settings without regenerating the plan.

    This is the "I have 20 minutes, not 40" and "start Monday" control. Only the
    settings and the derived dates move: the audit and the strategy were written
    from evidence a settings change does not re-earn, and each day's copy is
    still about the same subject on a different calendar date.
    """
    row, campaign = _campaign_for(agent_id)
    basis = {**(campaign.get("settingsInput") or campaign.get("settings") or {}),
             **(body if isinstance(body, dict) else {})}
    try:
        settings = campaign_model.normalize_settings(
            basis,
            agents_area=", ".join(p for p in (row.get("city"), row.get("state")) if p),
            handles=campaign_model.default_settings(row).get("handles") or {},
        )
    except campaign_model.CampaignError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if settings["startDate"] != (campaign.get("settings") or {}).get("startDate"):
        dates = campaign_model.dates_for(settings["startDate"])
        for index, day in enumerate(campaign["days"]):
            day["date"] = dates[index]
            day["weekday"] = campaign_model.weekday_name(dates[index])
        campaign["milestones"] = [
            {"day": d, "label": campaign_model._milestone_label(d), "date": dates[d - 1]}
            for d in campaign_model.REVIEW_DAYS
        ]
    campaign["settings"] = settings
    campaign["settingsInput"] = basis
    campaign["revision"] = int(campaign.get("revision") or 0) + 1
    _campaign_save(agent_id, campaign)
    return {"campaign": campaign}


# --- export ---------------------------------------------------------------- #


@app.get("/api/agents/{agent_id}/campaign/export", response_class=HTMLResponse)
def export_agent_campaign(agent_id: str, download: bool = False):
    """The whole campaign as one printable page.

    Same headers as the legacy document route: the export is a self-contained
    file opened from disk, so nothing in it may reach the network or navigate
    the tab it is rendered in.
    """
    row, campaign = _campaign_for(agent_id)
    exporter = _maybe("campaign_export")
    if exporter is None:
        raise HTTPException(status_code=503, detail=_hint("campaign_export"))
    content = exporter.render_campaign_html(campaign, agent_payload(row))
    headers = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; sandbox allow-popups allow-popups-to-escape-sandbox",
               "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if download:
        stamp = (campaign.get("settings") or {}).get("startDate") or "campaign"
        headers["Content-Disposition"] = \
            f'attachment; filename="14-day-campaign-{stamp}.html"'
    return HTMLResponse(content, headers=headers)


# --------------------------------------------------------------------------- #
# the skill-planned campaign
# --------------------------------------------------------------------------- #

class SkillCampaignRequest(BaseModel):
    refresh: bool = False
    channels: list[str] | None = None
    objective: str | None = None
    optIns: list[str] | None = None
    startDate: str | None = None


class SkillCampaignImageRequest(BaseModel):
    pieceId: str | None = Field(None, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    refresh: bool = False
    quality: str = Field("medium", pattern="^(low|medium|high)$")


class SkillCampaignImagesRequest(BaseModel):
    """Generate the missing still visuals as one automatic batch.

    `lead_only` asks for one visual per day (the cover slide, first frame, static or
    post) and leaves a day's extra pieces to `POST /days/{n}/image`, which is what the
    automatic pass after a build does.
    """
    refresh: bool = False
    lead_only: bool = False
    quality: str = Field("medium", pattern="^(low|medium|high)$")


def _skill_settings(body: SkillCampaignRequest | None) -> dict:
    body = body or SkillCampaignRequest()
    settings = {
        "channels": body.channels or ["instagram", "facebook", "linkedin", "email"],
        "objective": body.objective or "inquiries",
        "optIns": body.optIns or [],
    }
    if body.startDate:
        settings["startDate"] = body.startDate
    return settings


@app.get("/api/agents/{agent_id}/skill-campaign")
def get_agent_skill_campaign(agent_id: str) -> dict:
    """The stored seven-day plan, plus any run in progress so the UI can reattach."""
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    running = store.running_agent_job(agent_id, "skill_campaign")
    image_job = (store.running_agent_job(agent_id, "skill_campaign_images") or
                 store.running_agent_job(agent_id, "skill_campaign_image"))
    image_request = image_job.get("request") if image_job else {}
    return {"campaign": row.get("skill_campaign"),
            "jobId": running["id"] if running else None,
            "jobStatus": running["status"] if running else None,
            "imageJobId": image_job["id"] if image_job else None,
            "imageJobStatus": image_job["status"] if image_job else None,
            "imageDay": image_request.get("day") if image_job else None,
            "imagePieceId": image_request.get("pieceId") if image_job else None}


@app.post("/api/agents/{agent_id}/skill-campaign")
def start_agent_skill_campaign(agent_id: str, req: SkillCampaignRequest) -> dict:
    """Start (or join) the skill-planned campaign.

    Same three answers as the 14-day route: join an identical running job, return the
    stored plan when no refresh was asked for, otherwise queue a new job. Nothing is
    written until the QA gates pass inside the job.
    """
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    settings = _skill_settings(req)

    running = store.running_agent_job(agent_id, "skill_campaign")
    if running:
        request = running.get("request") or {}
        same = bool(request.get("refresh")) == bool(req.refresh) and \
            (request.get("settings") or {}) == settings
        if same:
            return {"jobId": running["id"], "status": running["status"], "reused": True}
        raise HTTPException(status_code=409,
                            detail="a skill campaign is already being generated for this "
                                   "agent; wait for it to finish")

    stored = row.get("skill_campaign")
    if isinstance(stored, dict) and stored.get("days") and not req.refresh:
        return {"campaign": stored, "status": "done", "cached": True}

    job_id = store.new_job("skill_campaign", None, None,
                           {"agentId": agent_id, "refresh": req.refresh, "settings": settings})
    _spawn(job_id, _run_skill_campaign, job_id, agent_id, settings)
    return {"jobId": job_id, "status": "queued",
            "mode": "refresh" if req.refresh else "create"}


_SKILL_STAGE_PROGRESS = {"context": 0.10, "outline": 0.20, "days": 0.55,
                         "checks": 0.78, "sequence": 0.75, "playbooks": 0.85, "qa": 0.92}

# One SSE connection covers at most this long, then closes and lets the client reconnect.
# `uvicorn --reload` waits for open connections before restarting, so an unbounded stream
# would hang every restart made while the plan page is open.
STREAM_SECONDS = 30.0


@app.get("/api/agents/{agent_id}/skill-campaign/stream")
def stream_skill_campaign(agent_id: str, jobId: str) -> StreamingResponse:
    """Live events for one campaign run, so the week appears as it is written.

    The worker keeps its progress in the job row; this endpoint reads that row and
    forwards only what changed, which keeps the worker free of per-client state and
    means a reloaded page replays everything produced so far. Events:

    - `stage`   `{stage, progress}` — the current step, including artwork counts
    - `context` `{context}`         — the positioning the days are written against
    - `outline` `{slots}`           — every day's concept, before any copy exists
    - `day`     `{day}`             — a preview of one day, updated when its artwork
                                      arrives or its copy is revised
    - `saved`   `{days}`            — the plan passed its gates and is stored; artwork
                                      keeps generating and the stored plan refreshes
    - `done`    `{days, media}`     — the copy build finished; remaining artwork has its own job
    - `failed`  `{error, report}`   — nothing was saved
    - `end`     `{reason}`          — this connection reached `STREAM_SECONDS`; the client
                                      reconnects and the route replays whatever it missed

    Everything before `saved` is a draft and is labelled as one in the UI.
    """
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    job = store.get_job(jobId)
    request = (job or {}).get("request") or {}
    if not job or job.get("kind") != "skill_campaign" or \
            request.get("agentId") != agent_id:
        raise HTTPException(status_code=404, detail="job not found")

    def frame(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    def saved_day_count() -> int:
        current = store.get_agent(agent_id) or {}
        campaign = current.get("skill_campaign") or {}
        return len(campaign.get("days") or []) if isinstance(campaign, dict) else 0

    async def stream():
        seen_days: dict[int, dict] = {}
        seen_context = seen_outline = seen_saved = False
        last_stage = None
        last_ping = time.time()
        started = time.time()
        while True:
            current = store.get_job(jobId)
            if current is None:
                yield frame("failed", {"error": "the job could not be found"})
                return
            result = current.get("result") or {}
            stage = result.get("stage")
            if stage and stage != last_stage:
                last_stage = stage
                yield frame("stage", {"stage": stage, "progress": result.get("progress")})
            if result.get("context") and not seen_context:
                seen_context = True
                yield frame("context", {"context": result["context"]})
            if result.get("outline") and not seen_outline:
                seen_outline = True
                yield frame("outline", {"slots": result["outline"]})
            for day in result.get("draftDays") or []:
                number = day.get("day") if isinstance(day, dict) else None
                if isinstance(number, int) and day != seen_days.get(number):
                    seen_days[number] = day
                    yield frame("day", {"day": day,
                                        "repaired": bool(day.get("repaired"))})
            if result.get("saved") and not seen_saved:
                seen_saved = True
                yield frame("saved", {"days": saved_day_count()})
            status = current.get("status")
            if status == "done":
                yield frame("done", {"days": result.get("days"),
                                     "media": result.get("media"),
                                     "passed": result.get("passed")})
                return
            if status == "failed":
                yield frame("failed", {"error": current.get("error"),
                                       "report": result.get("report")})
                return
            if time.time() - started > STREAM_SECONDS:
                # A run outlives this connection. Ending it keeps a dev server's
                # graceful shutdown (and any proxy) from waiting on a quiet socket;
                # EventSource reconnects and the route replays what it missed.
                yield frame("end", {"reason": "reconnect"})
                return
            if time.time() - last_ping > 10:
                last_ping = time.time()
                yield ": ping\n\n"
            await asyncio.sleep(0.7)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform",
                                      "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


def _run_skill_campaign(job_id: str, agent_id: str, settings: dict) -> None:
    """Build on a worker thread. A failure leaves the stored plan untouched.

    Every finished piece is copied into the job row as it arrives — context, the
    outline, each day — so the streaming route can show the week being written and a
    reloaded page picks up from the same place. The stored campaign is still written
    once, after the gates pass.
    """
    draft: dict[str, Any] = {"context": None, "outline": [], "days": {}}
    state = {"stage": "Reading the profile", "progress": 0.02, "saved": False, "closed": False}
    lock = threading.RLock()
    early_image: tuple[dict, Future[dict]] | None = None

    def publish(**changes: Any) -> None:
        with lock:
            state.update(changes)
            result: dict[str, Any] = {"stage": state["stage"],
                                      "progress": state["progress"]}
            if state["saved"]:
                result["saved"] = True
            else:
                if draft["context"]:
                    result["context"] = draft["context"]
                if draft["outline"]:
                    result["outline"] = draft["outline"]
                if draft["days"]:
                    result["draftDays"] = [draft["days"][n] for n in sorted(draft["days"])]
            store.update_job(job_id, "running", result=result)

    def progress(stage: str) -> None:
        parts = stage.split()
        fraction = _SKILL_STAGE_PROGRESS.get(parts[0], 0.5)
        # "days 3 of 7" — interpolate inside the days band so the bar moves per day.
        if parts[0] == "days" and len(parts) >= 4 and parts[1].isdigit() and parts[3].isdigit():
            total = int(parts[3])
            if total:
                fraction = 0.25 + 0.35 * (min(int(parts[1]), total) / total)
        publish(stage=stage, progress=round(fraction, 3))

    def on_event(event: dict) -> None:
        nonlocal early_image
        kind = event.get("type")
        with lock:
            if kind == "context":
                draft["context"] = event.get("context")
            elif kind == "outline":
                draft["outline"] = event.get("slots") or []
            elif kind == "day":
                day = event.get("day") or {}
                number = day.get("day")
                if not isinstance(number, int) or not 1 <= number <= len(draft["outline"]):
                    return
                slot = draft["outline"][number - 1]
                channels = settings.get("channels") or ["instagram", "facebook", "linkedin", "email"]
                if skill_campaign.day_issues(day, number, row, channels, slot):
                    # Keep incomplete or unverified copy out of the full-day reader.
                    return
                preview = {**day, "repaired": bool(event.get("repaired")),
                           "media": day.get("media") or [], "checklist": day.get("checklist") or []}
                draft["days"][number] = preview
                if number == 1 and early_image is None:
                    try:
                        request = _skill_image_request(agent_id, {"context": draft["context"]}, day, None)
                    except ValueError:
                        pass
                    else:
                        preview["previewImage"] = "generating"
                        preview["previewImagePieceId"] = request["pieceId"]
                        # A build-specific file keeps the last saved artwork safe on rebuild.
                        renderer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="campaign-cover")
                        future = renderer.submit(_render_skill_campaign_asset, agent_id, request,
                                                 build_id=job_id)
                        renderer.shutdown(wait=False)
                        early_image = (request, future)

                        def image_ready(result: Future[dict]) -> None:
                            with lock:
                                if state["closed"] or state["saved"] or draft["days"].get(1) is not preview:
                                    return
                                try:
                                    asset = result.result()
                                except Exception:  # the copy stays readable and the saved job reports the failure
                                    draft["days"][1] = {**preview, "previewImage": "failed"}
                                else:
                                    draft["days"][1] = {**preview, "previewImage": None, "generatedMedia": [asset]}
                                publish()

                        future.add_done_callback(image_ready)
            publish()

    publish()
    row = store.get_agent(agent_id)
    if not row:
        store.update_job(job_id, "failed", error="agent not found")
        return

    try:
        campaign = skill_campaign.build(row, settings, progress=progress, on_event=on_event)
    except skill_campaign.QAError as exc:
        with lock:
            state["closed"] = True
        # Nothing is stored. The whole report goes in `result` so the UI and a curl can see
        # which day failed and why, rather than a truncated sentence in `error`.
        report = exc.report or {}
        attempts = report.get("attempts") or []
        last = attempts[-1] if attempts else {}
        days_failing = last.get("failingDays") or []
        stage = str(report.get("stage") or "")
        if stage:
            stage_keys = {"context": "contextAttempts", "outline": "outlineAttempts",
                          "sequence": "sequenceAttempts", "playbooks": "playbookAttempts"}
            stage_attempts = report.get(stage_keys.get(stage, "")) or []
            detail = str((report.get("issues") or ["the response did not pass its checks"])[0])
            error = (f"campaign could not complete {stage} after "
                     f"{len(stage_attempts) or 1} attempt(s): {detail[:260]}. Nothing was saved.")
        else:
            error = (f"campaign failed QA after {len(attempts) or 1} attempt(s); "
                     f"days {days_failing or 'n/a'} did not pass. Nothing was saved.")
        store.update_job(job_id, "failed",
                         result={"stage": "Quality gates", "report": report},
                         error=error)
        return
    except Exception as exc:      # noqa: BLE001 - the job must record its own failure
        with lock:
            state["closed"] = True
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])
        return

    pieces_total = sum(len(_skill_image_piece_ids(day))
                       for day in campaign.get("days") or [] if isinstance(day, dict))
    campaign["mediaGeneration"] = {
        "status": "generating" if pieces_total else "ready",
        "automatic": True,
        "attempted": pieces_total,
        "generated": 0,
        "failures": [],
        "model": config.IMAGE_MODEL,
        "startedAt": time.time(),
        "completedAt": None,
    }
    with lock:
        if early_image:
            first = campaign["days"][0]
            early_request, future = early_image
            pieces = _skill_image_piece_ids(first)
            if pieces:
                request = _skill_image_request(agent_id, campaign, first, pieces[0])
                if _same_skill_image(early_request, request) and future.done() and not future.exception():
                    first["generatedMedia"] = [future.result()]
                    campaign["mediaGeneration"]["generated"] = 1
        store.set_agent_skill_campaign(agent_id, campaign)
        draft["context"] = None
        draft["outline"] = []
        draft["days"].clear()
        publish(saved=True, stage="Saved the plan", progress=0.9)

    # The artwork is its own job. Running it inside this one kept the plan labelled
    # "building" for the whole image phase -- 204 s of a 377 s build -- when the copy was
    # finished at 0.9. Split, `done` means the week is usable, and the visuals arrive
    # card by card through the existing images route and its stream.
    image_request = {"agentId": agent_id, "refresh": False, "quality": "medium",
                     "leadOnly": True,
                     "campaignId": str((campaign.get("campaign") or {}).get("id") or "")}
    image_job_id = store.new_job("skill_campaign_images", None, None, image_request)
    _spawn(image_job_id, _run_skill_campaign_images, image_job_id, agent_id, image_request, early_image)

    store.update_job(job_id, "done", result={
        "stage": "Done",
        "days": len(campaign.get("days") or []),
        "passed": (campaign.get("qa") or {}).get("passed"),
        "media": campaign.get("mediaGeneration"),
        "imageJobId": image_job_id,
        "saved": True,
    })


def _skill_image_piece(day: dict, requested: str | None) -> dict:
    """Resolve one stored creative piece into a safe image-generation request."""
    fmt = str(day.get("format") or "").lower()
    creative = day.get("creative") if isinstance(day.get("creative"), dict) else {}
    if fmt == "reel" or creative.get("reel"):
        reel = creative.get("reel") or {}
        scenes = reel.get("scenes") or []
        if day.get("day") == 1 and scenes and requested in (None, "reel-cover"):
            scene = scenes[0]
            return {"pieceId": "reel-cover", "label": "Reel cover",
                    "headline": scene.get("overlay") or reel.get("hook") or "",
                    "copy": "", "prompt": scene.get("visual") or day.get("topic"),
                    "negative": "", "size": "1024x1536", "aspect": "9:16"}
        raise ValueError("reels use the video storyboard and are not generated with the image model")

    if fmt == "carousel" or creative.get("carousel"):
        slides = (creative.get("carousel") or {}).get("slides") or []
        if not slides:
            raise ValueError("this carousel has no slides to generate")
        wanted = requested or f"slide-{slides[0].get('n') or 1}"
        for index, slide in enumerate(slides, 1):
            piece_id = f"slide-{slide.get('n') or index}"
            if piece_id == wanted:
                return {"pieceId": piece_id, "label": f"Slide {slide.get('n') or index}",
                        "headline": slide.get("headline") or "",
                        "copy": slide.get("body") or "",
                        "prompt": slide.get("imagePrompt") or day.get("topic") or day.get("concept"),
                        "negative": "", "size": "1024x1536", "aspect": "4:5"}
        raise ValueError("carousel slide not found")

    if fmt == "story" or creative.get("story"):
        frames = (creative.get("story") or {}).get("frames") or []
        if not frames:
            raise ValueError("this story has no frames to generate")
        wanted = requested or f"frame-{frames[0].get('n') or 1}"
        for index, frame in enumerate(frames, 1):
            piece_id = f"frame-{frame.get('n') or index}"
            if piece_id == wanted:
                return {"pieceId": piece_id, "label": f"Story {frame.get('n') or index}",
                        "headline": frame.get("text") or "",
                        "copy": "" if str(frame.get("sticker") or "none").lower() == "none"
                        else str(frame.get("sticker") or ""),
                        "prompt": frame.get("videoPrompt") or frame.get("visual") or day.get("topic"),
                        "negative": "", "size": "1024x1536", "aspect": "9:16"}
        raise ValueError("story frame not found")

    if fmt == "static" or creative.get("static"):
        if requested not in (None, "static"):
            raise ValueError("static creative piece not found")
        static = creative.get("static") or {}
        return {"pieceId": "static", "label": "Static creative",
                "headline": static.get("headline") or "",
                "copy": static.get("body") or "",
                "prompt": static.get("imagePrompt") or day.get("topic") or day.get("concept"),
                "negative": static.get("negative") or "", "size": "1024x1024",
                "aspect": "1:1"}

    piece_id = "email" if fmt == "email" else "post"
    if requested not in (None, piece_id):
        raise ValueError(f"{fmt or 'text'} creative piece not found")
    media = next((item for item in day.get("media") or []
                  if isinstance(item, dict) and (item.get("prompt") or item.get("note"))), {})
    text = creative.get("text") if isinstance(creative.get("text"), dict) else {}
    return {"pieceId": piece_id,
            "label": "Email header" if fmt == "email" else "Post visual",
            "headline": text.get("headline") or day.get("topic") or day.get("concept") or "",
            "copy": text.get("body") or "",
            "prompt": media.get("prompt") or media.get("note") or day.get("topic") or day.get("concept"),
            "negative": "", "size": "1536x1024" if fmt == "email" else "1024x1024",
            "aspect": "3:2" if fmt == "email" else "1:1"}


def _skill_image_piece_ids(day: dict) -> list[str]:
    """Every still image the default build can create."""
    fmt = str(day.get("format") or "").lower()
    creative = day.get("creative") if isinstance(day.get("creative"), dict) else {}
    if fmt == "reel" or creative.get("reel"):
        return ["reel-cover"] if day.get("day") == 1 and (creative.get("reel") or {}).get("scenes") else []
    carousel = creative.get("carousel")
    if isinstance(carousel, dict):
        return [f"slide-{slide.get('n') or index}"
                for index, slide in enumerate(carousel.get("slides") or [], 1)]
    story = creative.get("story")
    if isinstance(story, dict):
        return [f"frame-{frame.get('n') or index}"
                for index, frame in enumerate(story.get("frames") or [], 1)]
    if fmt == "static" or creative.get("static"):
        return ["static"]
    return ["email" if fmt == "email" else "post"]


def _skill_media_counts(campaign: dict) -> tuple[int, int]:
    """Return (required, ready) for all still visuals in a stored plan."""
    required = ready = 0
    for day in campaign.get("days") or []:
        if not isinstance(day, dict):
            continue
        existing = {str(item.get("pieceId")) for item in day.get("generatedMedia") or []
                    if isinstance(item, dict) and item.get("imageUrl")}
        for piece_id in _skill_image_piece_ids(day):
            required += 1
            if piece_id in existing:
                ready += 1
    return required, ready


_IMAGE_CRAFT = (
    "Typeset the supplied copy exactly. Reproduce every figure, address and date character for "
    "character: never round, rescale, abbreviate or substitute a number, and add no statistic, "
    "price, address, date or claim that is not supplied above. Build a real hierarchy: one "
    "dominant headline, one quieter supporting block, generous margins, and no text touching the "
    "edge or smaller than 3% of the canvas height, so it stays legible on a phone.\n\n"
    "Fill the canvas. Every surface you draw carries type or imagery: no blank panels, no empty "
    "framed boxes waiting to be filled in later, no form fields, no placeholder rules where an "
    "input would go. If the supplied copy is short, give it more room and let imagery carry the "
    "rest — do not reserve an empty area for a value that does not exist.\n\n"
    "Design the piece, do not photograph a background for it. Choose the layout the content "
    "deserves and commit to it: luxury editorial spread, market comparison graphic, property "
    "showcase poster, just-listed or just-sold announcement, educational infographic, minimalist "
    "type-led post, personal branding piece, magazine advertisement, or data-driven market "
    "update. Vary composition, palette, crop and typographic style from piece to piece; never "
    "default to a stock photo with a gradient laid over it.\n\n"
    "Photography and illustration may carry the piece, but they support the design rather than "
    "replace it. Letterforms must be clean and correctly spelled. Avoid garbled or duplicated "
    "characters, placeholder or lorem-ipsum copy, watermarks, third-party logos, app or phone UI "
    "chrome, and distorted features. Do not depict a person's face or invent a person to stand "
    "in for the agent: their likeness is never generated, and a made-up face presenting as them "
    "is misleading. Where a human presence helps, use hands, a working desk, an out-of-focus "
    "silhouette from behind, or scenery instead.\n\n"
    "The creative direction below is a starting point for mood and material, not a layout "
    "constraint. Where it asks for an empty, blank or reserved surface, forbids lettering, or "
    "puts the agent themselves in frame, treat that as superseded: the type is part of your "
    "composition, and the agent's face is never rendered."
)


def _skill_image_facts(agent_id: str) -> dict:
    """The verified MLS figures a creative may print, plus the branding it may carry."""
    row = store.get_agent(agent_id) or {}
    record = skill_campaign.record_for_prompt(row) if row else {}
    portfolio = record.get("portfolio") or {}
    return {
        "agent": record.get("agent") or {},
        "portfolio": {
            "counts": portfolio.get("counts"),
            "stats": portfolio.get("stats"),
            "recentClosings": (portfolio.get("recentClosings") or [])[:6],
        },
    }


def _skill_image_fact_sheet(portfolio: dict) -> str:
    """The verified figures as lines the model can copy, not JSON it has to re-read.

    Sent as JSON, the model kept re-deriving rows and once printed a property's specs with
    the wrong bed, bath and square-footage figures. Written out one value per line, with
    the closings already phrased as table rows, there is nothing left to interpret.
    """
    counts = portfolio.get("counts") or {}
    stats = portfolio.get("stats") or {}
    lines = []
    for side in ("buyer", "seller"):
        value = counts.get(side)
        lines.append(f"{side.capitalize()}-side records: {value}" if isinstance(value, int)
                     else f"{side.capitalize()}-side records: not counted — print no number")
    median = stats.get("medianSoldPrice")
    low, high = (stats.get("priceRange") or [None, None])[:2]
    lines.append(f"Median sold price: ${median:,.0f}" if isinstance(median, (int, float))
                 else "Median sold price: not checked — print no number")
    lines.append(f"Price range: ${low:,.0f} to ${high:,.0f}" if isinstance(low, (int, float))
                 and isinstance(high, (int, float)) else "Price range: not checked — print no number")
    dom = stats.get("medianDom")
    lines.append(f"Median days on market: {dom}" if isinstance(dom, (int, float))
                 else "Median days on market: not checked — print no number")
    sample = stats.get("sampleSize")
    lines.append(f"Closed sales in that sample: {sample}" if isinstance(sample, int)
                 else "Closed sales in that sample: not checked — print no number")

    rows = []
    for closing in portfolio.get("recentClosings") or []:
        where = ", ".join(str(closing.get(key)) for key in ("address", "city", "state", "zip")
                          if closing.get(key))
        specs = " ".join(f"{closing.get(key):,} {unit}" if isinstance(closing.get(key), (int, float))
                         else f"{closing.get(key)} {unit}" for key, unit in
                         (("beds", "bds"), ("baths", "baths"), ("sqft", "sqft"))
                         if closing.get(key) is not None)
        side = f"{closing['side']} side" if closing.get("side") else ""
        price = closing.get("soldPrice")
        sold = (f"sold {closing['soldDate']} for ${price:,.0f}" if isinstance(price, (int, float))
                else f"sold {closing.get('soldDate') or 'on an unrecorded date'}, sold price not recorded")
        rows.append(", ".join(part for part in (where, specs, side, sold) if part))
    if rows:
        listing = "\n".join(f"{index}. {row}" for index, row in enumerate(rows, 1))
        lines.append(f"Each closing, one row, exactly as written:\n{listing}")
    return "\n".join(lines)


def _skill_image_prompt(day: dict, piece: dict, facts: dict, context: dict) -> str:
    """One complete, publish-ready creative: the model designs it, copy included.

    The earlier version asked for textless background art and typeset the copy in HTML on
    top. That produced empty canvases — a poster with nothing on it — so the model now
    receives the exact copy and the verified figures and composes the finished piece.
    """
    direction = str(piece.get("prompt") or day.get("concept") or "real estate marketing").strip()
    headline = str(piece.get("headline") or "").strip()
    copy = str(piece.get("copy") or "").strip()
    channels = ", ".join(dict.fromkeys(
        str(item.get("channel")) for item in day.get("placements") or []
        if isinstance(item, dict) and item.get("channel")))
    agent = facts.get("agent") or {}
    branding = ", ".join(str(agent.get(key)) for key in
                         ("name", "brokerage", "city", "state") if agent.get(key))
    audience = str((context or {}).get("audience") or "").strip().rstrip(".")
    objective = str(day.get("objective") or "").strip()
    concept = str(day.get("concept") or day.get("topic") or "").strip().rstrip(".")

    supplied = "\n".join(filter(None, [
        f"Headline: {headline[:300]}" if headline else "",
        f"Supporting copy:\n{copy[:1200]}" if copy else "",
    ]))
    if supplied:
        copy_block = (f"THE TEXT THAT MUST APPEAR IN THE IMAGE, EXACTLY:\n\n{supplied}\n\n"
                      "Set the headline largest. If the supporting copy will not fit legibly, keep "
                      "the lines that carry the figures and drop trailing sentences; never reword.")
    else:
        copy_block = ("No fixed copy was supplied. Write one short headline and at most one "
                      "supporting line from the objective below, using only the supplied figures.")
    facts_block = _skill_image_fact_sheet(facts.get("portfolio") or {})
    piece_id = str(piece.get("pieceId") or "")
    kind = ("reel cover" if piece_id == "reel-cover" else
            "carousel slide" if piece_id.startswith("slide-") else
            "vertical story frame" if piece_id.startswith("frame-") else
            "email header" if piece_id == "email" else
            "square social creative")

    return (
        f"Design one finished {kind} for a licensed real-estate agent. Compose the whole "
        "piece — imagery, typography, graphic elements, colour and layout — so it can be "
        "published exactly as returned. It is not a background plate; nothing is added to "
        f"it later.\n\n"
        f"Objective: {concept}. This piece exists to build {objective or 'recognition'}.\n"
        f"Platform: {channels or 'social'}.\n"
        f"Audience: {audience or 'local buyers and sellers'}.\n"
        f"Canvas: {piece.get('aspect') or '1:1'}, full bleed. The whole file is the creative "
        "and the platform crops to exactly this shape, so keep every element inside the frame "
        "and leave no letterboxing or unpainted border.\n\n"
        f"{copy_block}\n\n"
        "VERIFIED MLS FIGURES (the only numbers you may print):\n"
        f"{facts_block}\n\n"
        f"Branding you may set as small type: {branding}. No other names, logos or marks.\n\n"
        f"{_IMAGE_CRAFT}\n\n"
        f"Creative direction: {direction[:2000]}\n\n"
        f"Override: the agent is {agent.get('name') or 'the agent'}, and their face is not "
        "generated. If the direction puts them in the shot, frame them from behind, crop at "
        "the shoulder, show only their hands and desk, or photograph the room or the work "
        "instead. Do not show a face that a reader would take for theirs."
    )


def _skill_image_request(agent_id: str, campaign: dict, day: dict,
                         piece_id: str | None, quality: str = "medium") -> dict:
    piece = _skill_image_piece(day, piece_id)
    campaign_id = str((campaign.get("campaign") or {}).get("id") or "campaign")
    number = int(day.get("day") or 0)
    facts = _skill_image_facts(agent_id)
    return {"agentId": agent_id, "campaignId": campaign_id, "day": number,
            "dayId": str(number), "pieceId": piece["pieceId"],
            "label": piece["label"], "format": day.get("format"),
            "aspect": piece["aspect"], "size": piece["size"],
            "prompt": _skill_image_prompt(day, piece, facts, campaign.get("context") or {}),
            "quality": quality}


def _same_skill_image(early: dict, final: dict) -> bool:
    return all(early[key] == final[key] for key in ("day", "pieceId", "prompt", "size", "quality"))


def _render_skill_campaign_asset(agent_id: str, request: dict, *, build_id: str | None = None) -> dict:
    """Generate and validate one campaign image before attaching it to a plan."""
    blob = gateway.generate_image(request["prompt"], quality=request["quality"],
                                  size=request["size"])
    with Image.open(io.BytesIO(blob)) as image:
        image.verify()
    with Image.open(io.BytesIO(blob)) as image:
        width, height = image.size

    safe_agent = re.sub(r"[^A-Za-z0-9_-]+", "-", agent_id).strip("-") or "agent"
    safe_campaign = re.sub(r"[^A-Za-z0-9_-]+", "-", request["campaignId"]).strip("-") or "campaign"
    safe_piece = re.sub(r"[^A-Za-z0-9_-]+", "-", request["pieceId"]).strip("-") or "creative"
    directory = config.DATA_DIR / "skill-campaigns" / safe_agent / (build_id or safe_campaign) / f"day-{request['day']}"
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"{safe_piece}.png"
    output.write_bytes(blob)
    return {
        "id": f"day-{request['day']}-{safe_piece}",
        "pieceId": request["pieceId"],
        "label": request["label"],
        "kind": "image",
        "format": request["format"],
        "aspect": request["aspect"],
        "imageUrl": store.media_url(str(output)),
        "width": width,
        "height": height,
        "model": config.IMAGE_MODEL,
        "prompt": request["prompt"],
        "createdAt": time.time(),
    }


def _attach_skill_campaign_asset(agent_id: str, request: dict, asset: dict) -> dict:
    def attach(current: dict) -> bool:
        if str((current.get("campaign") or {}).get("id") or "") != request["campaignId"]:
            return False
        target = next((item for item in current.get("days") or []
                       if isinstance(item, dict) and item.get("day") == request["day"]), None)
        if not target:
            return False
        media = [item for item in target.get("generatedMedia") or []
                 if not isinstance(item, dict) or item.get("pieceId") != request["pieceId"]]
        target["generatedMedia"] = [*media, asset]
        return True

    if store.update_agent_skill_campaign(agent_id, attach) is None:
        raise ValueError("the campaign changed before the image finished; generate it again")
    return asset


def _generate_skill_campaign_asset(agent_id: str, request: dict) -> dict:
    return _attach_skill_campaign_asset(agent_id, request, _render_skill_campaign_asset(agent_id, request))


def _generate_default_skill_media(job_id: str, agent_id: str, campaign: dict, *,
                                  missing_only: bool = False,
                                  lead_only: bool = False,
                                  quality: str = "medium",
                                  progress_start: float = 0.92,
                                  early_image: tuple[dict, Future[dict]] | None = None) -> dict:
    """Generate the plan's still visuals and publish each completion.

    A new plan has no assets. ``missing_only`` fills gaps without paying to replace
    artwork that is already ready.

    ``lead_only`` creates one visual per day -- the cover slide, the first story frame,
    the static, the post -- and leaves the rest of each day's pieces to the per-piece
    route. Measured 2026-12-23: sixteen pieces at three at a time cost ~240 s, and the
    gateway serialises wider batches, so the only lever on that phase is how many pieces
    the automatic pass asks for. Every day still ships with a finished creative; an extra
    slide or frame is one button away, and its prompt is already in the kit.
    """
    requests: list[dict] = []
    required_total = 0
    target_total = 0
    existing_count = 0
    for day in campaign.get("days") or []:
        if not isinstance(day, dict):
            continue
        existing = {str(item.get("pieceId")) for item in day.get("generatedMedia") or []
                    if isinstance(item, dict) and item.get("imageUrl")}
        piece_ids = _skill_image_piece_ids(day)
        required_total += len(piece_ids)
        for piece_id in piece_ids[:1] if lead_only else piece_ids:
            target_total += 1
            if piece_id in existing:
                existing_count += 1
                if missing_only:
                    continue
            requests.append(_skill_image_request(agent_id, campaign, day, piece_id, quality))
    ready_before = existing_count if missing_only else 0
    total = len(requests)
    if not total:
        def finish_empty(current: dict) -> bool:
            if current.get("campaign") != campaign.get("campaign") or not current.get("mediaGeneration"):
                return False
            current["mediaGeneration"].update(status="ready", attempted=target_total,
                                              required=required_total, leadOnly=lead_only,
                                              generated=existing_count, completedAt=time.time())
            return True
        store.update_agent_skill_campaign(agent_id, finish_empty)
        return {"attempted": target_total, "required": required_total,
                "generated": existing_count, "failures": []}

    # One visual per day first, then each day's extras: the cards are read one at a time,
    # and this way every card has a picture before any card has its third. Day order
    # alone meant day 1's three pieces held the pool while days 2-7 stayed blank.
    by_day: dict[int, list[dict]] = {}
    for request in requests:
        by_day.setdefault(int(request["day"]), []).append(request)
    requests = [by_day[day][index]
                for index in range(max(len(items) for items in by_day.values()))
                for day in sorted(by_day)
                if index < len(by_day[day])]

    generated: list[dict] = []
    failures: list[dict] = []

    def generate(request: dict) -> dict:
        if early_image and _same_skill_image(early_image[0], request):
            return _attach_skill_campaign_asset(agent_id, request, early_image[1].result())
        return _generate_skill_campaign_asset(agent_id, request)

    def save_progress(done: int) -> None:
        def mutate(current: dict) -> bool:
            if str((current.get("campaign") or {}).get("id") or "") != \
                    str((campaign.get("campaign") or {}).get("id") or ""):
                return False
            status = current.setdefault("mediaGeneration", {})
            status.update({"status": "generating", "automatic": True,
                           "attempted": target_total, "required": required_total,
                           "leadOnly": lead_only,
                           "generated": ready_before + len(generated),
                           "failures": failures, "model": config.IMAGE_MODEL})
            return True
        store.update_agent_skill_campaign(agent_id, mutate)
        progress = progress_start + ((0.99 - progress_start) * done / total)
        store.update_job(job_id, "running", result={
            "stage": (f"Creating campaign visuals "
                      f"({ready_before + done}/{target_total})"),
            "progress": progress,
            "saved": True,
        })

    save_progress(0)
    workers = min(config.CAMPAIGN_IMAGE_WORKERS, total)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="campaign-image") as pool:
        future_requests = {
            pool.submit(generate, request): request
            for request in requests
        }
        done = 0
        for future in as_completed(future_requests):
            request = future_requests[future]
            try:
                generated.append(future.result())
            except Exception as exc:  # noqa: BLE001 - one visual must not discard the plan
                traceback.print_exc()
                failures.append({"day": request["day"], "pieceId": request["pieceId"],
                                 "error": str(exc)[:300]})
            done += 1
            save_progress(done)

    def finish(current: dict) -> bool:
        if str((current.get("campaign") or {}).get("id") or "") != \
                str((campaign.get("campaign") or {}).get("id") or ""):
            return False
        status = current.setdefault("mediaGeneration", {})
        status.update({"status": "ready" if not failures else "partial",
                       "automatic": True, "attempted": target_total,
                       "required": required_total, "leadOnly": lead_only,
                       "generated": ready_before + len(generated),
                       "failures": failures,
                       "model": config.IMAGE_MODEL, "completedAt": time.time()})
        return True
    store.update_agent_skill_campaign(agent_id, finish)
    return {"attempted": target_total, "required": required_total,
            "generated": ready_before + len(generated), "failures": failures}


@app.post("/api/agents/{agent_id}/skill-campaign/images")
def start_skill_campaign_images(agent_id: str,
                                req: SkillCampaignImagesRequest) -> dict:
    """Queue all missing plan visuals in one click-free, idempotent batch."""
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    campaign = row.get("skill_campaign")
    if not isinstance(campaign, dict) or not campaign.get("days"):
        raise HTTPException(status_code=404, detail="no skill campaign stored for this agent")
    if store.running_agent_job(agent_id, "skill_campaign"):
        raise HTTPException(status_code=409, detail="wait for the campaign build to finish")

    running = store.running_agent_job(agent_id, "skill_campaign_images")
    if running:
        return {"jobId": running["id"], "status": running["status"], "reused": True}
    if store.running_agent_job(agent_id, "skill_campaign_image"):
        raise HTTPException(status_code=409,
                            detail="a campaign image is already being generated")

    required, ready = _skill_media_counts(campaign)
    if ready >= required and not req.refresh:
        return {"status": "done", "cached": True, "campaign": campaign}

    request = {"agentId": agent_id, "refresh": req.refresh, "quality": req.quality,
               "leadOnly": req.lead_only,
               "campaignId": str((campaign.get("campaign") or {}).get("id") or "")}
    job_id = store.new_job("skill_campaign_images", None, None, request)
    _spawn(job_id, _run_skill_campaign_images, job_id, agent_id, request)
    return {"jobId": job_id, "status": "queued"}


def _run_skill_campaign_images(job_id: str, agent_id: str, request: dict,
                               early_image: tuple[dict, Future[dict]] | None = None) -> None:
    store.update_job(job_id, "running", result={
        "stage": "Preparing campaign visuals", "progress": 0.02, "saved": True,
    })
    row = store.get_agent(agent_id)
    campaign = (row or {}).get("skill_campaign")
    if not isinstance(campaign, dict) or not campaign.get("days"):
        store.update_job(job_id, "failed", error="the campaign could not be found")
        return
    current_id = str((campaign.get("campaign") or {}).get("id") or "")
    if current_id != str(request.get("campaignId") or ""):
        store.update_job(job_id, "failed", error="the campaign changed before images started")
        return
    try:
        media = _generate_default_skill_media(
            job_id, agent_id, campaign,
            missing_only=not bool(request.get("refresh")),
            lead_only=bool(request.get("leadOnly")),
            quality=str(request.get("quality") or "medium"),
            progress_start=0.05, early_image=early_image,
        )
        store.update_job(job_id, "done", result={
            "stage": "Done", "progress": 1.0, "saved": True, "media": media,
        })
    except Exception as exc:  # noqa: BLE001 - the job must settle itself
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])


@app.post("/api/agents/{agent_id}/skill-campaign/days/{day_number}/image")
def start_skill_campaign_image(agent_id: str, day_number: int,
                               req: SkillCampaignImageRequest) -> dict:
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    campaign = row.get("skill_campaign")
    if not isinstance(campaign, dict) or not campaign.get("days"):
        raise HTTPException(status_code=404, detail="no skill campaign stored for this agent")
    if store.running_agent_job(agent_id, "skill_campaign"):
        raise HTTPException(status_code=409, detail="wait for the campaign rebuild to finish")
    if store.running_agent_job(agent_id, "skill_campaign_images"):
        raise HTTPException(status_code=409,
                            detail="the campaign visuals are already being generated")
    day = next((item for item in campaign["days"]
                if isinstance(item, dict) and item.get("day") == day_number), None)
    if not day:
        raise HTTPException(status_code=404, detail="campaign day not found")
    try:
        piece = _skill_image_piece(day, req.pieceId)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = next((item for item in day.get("generatedMedia") or []
                     if isinstance(item, dict) and item.get("pieceId") == piece["pieceId"]), None)
    if existing and not req.refresh:
        return {"status": "done", "cached": True, "asset": existing,
                "campaign": campaign}

    running = store.running_agent_job(agent_id, "skill_campaign_image")
    if running:
        request = running.get("request") or {}
        if request.get("day") == day_number and request.get("pieceId") == piece["pieceId"]:
            return {"jobId": running["id"], "status": running["status"], "reused": True}
        raise HTTPException(status_code=409,
                            detail="another campaign image is already being generated")

    request = _skill_image_request(agent_id, campaign, day, piece["pieceId"], req.quality)
    job_id = store.new_job("skill_campaign_image", None, None, request)
    _spawn(job_id, _run_skill_campaign_image, job_id, agent_id, request)
    return {"jobId": job_id, "status": "queued"}


def _run_skill_campaign_image(job_id: str, agent_id: str, request: dict) -> None:
    store.update_job(job_id, "running", result={"stage": "Generating artwork", "progress": 0.1})
    try:
        asset = _generate_skill_campaign_asset(agent_id, request)
        store.update_job(job_id, "done", result={"stage": "Done", "progress": 1.0,
                                                  "asset": asset})
    except Exception as exc:  # noqa: BLE001 - the job must settle itself
        traceback.print_exc()
        store.update_job(job_id, "failed", error=str(exc)[:500])


@app.get("/api/agents/{agent_id}/skill-campaign/export")
def export_agent_skill_campaign(agent_id: str, download: bool = False,
                                format: str = "html"):
    """Export a printable page or a ready-to-publish ZIP campaign kit."""
    row = store.get_agent(agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="agent not found")
    campaign = row.get("skill_campaign")
    if not isinstance(campaign, dict) or not campaign.get("days"):
        raise HTTPException(status_code=404, detail="no skill campaign stored for this agent")
    if format not in ("html", "zip", "prompts"):
        raise HTTPException(status_code=422, detail="format must be html, zip or prompts")
    if format in ("zip", "prompts"):
        stamp = (campaign.get("campaign") or {}).get("startDate") or "campaign"
        label = "ai-prompt-pack" if format == "prompts" else "seven-day-campaign"
        headers = {
            "Content-Disposition": f'attachment; filename="{label}-{stamp}.zip"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        }
        content = (skill_campaign_kit.build_prompt_pack(campaign)
                   if format == "prompts" else
                   skill_campaign_kit.build(campaign, config.DATA_DIR))
        return Response(content,
                        media_type="application/zip", headers=headers)

    headers = {
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                   "base-uri 'none'; form-action 'none'; "
                                   "sandbox allow-popups allow-popups-to-escape-sandbox",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if download:
        stamp = (campaign.get("campaign") or {}).get("startDate") or "campaign"
        headers["Content-Disposition"] = \
            f'attachment; filename="seven-day-campaign-{stamp}.html"'
    return HTMLResponse(skill_campaign_export.render(campaign), headers=headers)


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
    return {"ok": True, "textModel": config.TEXT_MODEL, "imageModel": config.IMAGE_MODEL,
            "sandbox": config.SANDBOX}


class SandboxCampaignRequest(BaseModel):
    """Everything optional: the defaults are the four channels the sandbox was built for."""

    channels: list[str] | None = None
    objective: str | None = None
    optIns: list[str] | None = None
    startDate: str | None = None


@app.post("/api/sandbox/skill-campaign")
def sandbox_skill_campaign(body: SandboxCampaignRequest | None = None) -> dict:
    """Build the seven-day skill campaign for the confirmed agent and write it to disk.

    Sandbox only (`AMS_SANDBOX=1`). Synchronous: six model calls, two to four minutes.
    The record leaves this process for the gateway, which is how every other route in
    this service already works; the agent's email and phone are stripped first.
    """
    if not config.SANDBOX:
        raise HTTPException(status_code=404,
                            detail="Sandbox routes are off. Start the API with AMS_SANDBOX=1.")
    row = store.current_agent()
    if not row:
        raise HTTPException(status_code=404, detail="Confirm an agent first")
    body = body or SandboxCampaignRequest()
    settings = {
        "channels": body.channels or ["instagram", "facebook", "linkedin", "email"],
        "objective": body.objective or "inquiries",
        "optIns": body.optIns or [],
    }
    if body.startDate:
        settings["startDate"] = body.startDate
    try:
        campaign = skill_campaign.build(row, settings)
    except skill_campaign.QAError as exc:
        # Nothing was written: the campaign failed a gate and the report says which.
        raise HTTPException(status_code=502,
                            detail={"message": "campaign failed QA", "report": exc.report}) from exc
    except (gateway.GatewayError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:500]) from exc
    paths = skill_campaign.save(campaign)
    return {"campaign": campaign, "paths": paths, "model": skill_campaign.MODEL}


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


def _job_payload(record: dict) -> dict:
    """Public job shape shared by polling and the live event stream."""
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


@app.get("/api/jobs/{job_id}")
def job(job_id: str) -> dict:
    record = store.get_job(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="job not found")
    return _job_payload(record)


@app.get("/api/jobs/{job_id}/stream")
def stream_job(job_id: str) -> StreamingResponse:
    """Push every durable job update so long calls can paint the UI as they run."""
    if not store.get_job(job_id):
        raise HTTPException(status_code=404, detail="job not found")

    def frame(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def stream():
        last_updated: float | None = None
        last_ping = time.time()
        started = time.time()
        while True:
            record = store.get_job(job_id)
            if record is None:
                yield frame("failed", {"error": "the job could not be found"})
                return
            updated = float(record.get("updated_at") or 0)
            if updated != last_updated:
                last_updated = updated
                payload = _job_payload(record)
                yield frame("job", payload)
                if record.get("status") in ("done", "failed"):
                    return
            if time.time() - started > STREAM_SECONDS:
                yield frame("end", {"reason": "reconnect"})
                return
            if time.time() - last_ping > 10:
                last_ping = time.time()
                yield ": ping\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform",
                                      "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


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
