"""Planning and intelligence support: asset-library export, evidence records.

Owned by the calendar/intelligence agent, mounted by the lead. Everything here
is local: no provider call, no outbound fetch, no invented metric. The module
does three narrow jobs.

1. `GET /api/workspace/library/export` zips the assets that are already stored
   for one mode. Media is copied from this machine's `DATA_DIR` (the same files
   `/media/...` serves); a remote `http(s)` URL is never fetched — it is listed
   in the manifest as skipped with the reason. Content-only assets (copy, print,
   design, website, presentation) become `.txt` or `.html` files, so a zip is
   useful even when nothing has a rendered preview.

2. `GET/PUT/DELETE /api/workspace/insights/...` stores the two things the
   Insights studio needs to persist: competitor observations a person confirmed
   by hand, and hypothetical budget scenarios. Both live in their own table,
   mode-scoped exactly like the workspace collections, and carry no computed
   metric: the browser shows the arithmetic.

3. Nothing here scores, ranks, predicts or publishes. A missing observation is
   absent, never zero.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import math
import re
import sqlite3
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterator

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response

from . import config
from . import workspace_store as ws

__all__ = ["router", "SCHEMA", "init_planning"]

router = APIRouter(prefix="/api/workspace", tags=["workspace-planning"])

SCHEMA = """
CREATE TABLE IF NOT EXISTS planning_records (
    mode       TEXT    NOT NULL,
    kind       TEXT    NOT NULL,
    id         TEXT    NOT NULL,
    data       TEXT    NOT NULL,
    created_at REAL    NOT NULL,
    updated_at REAL    NOT NULL,
    PRIMARY KEY (mode, kind, id)
);
CREATE INDEX IF NOT EXISTS planning_mode_kind ON planning_records(mode, kind, updated_at DESC);
"""

KINDS = ("competitor", "scenario")
# Kinds whose `content` is markup render to a page; everything else with text is
# a note. An image or video asset that lost its file exports its description as
# .txt rather than a fake page.
CONTENT_EXTENSIONS = {"website": "html", "design": "html", "print": "html",
                      "presentation": "html"}
MAX_FIELD = 500
MAX_NOTE = 2000

_lock = threading.RLock()
_initialized_paths: set[str] = set()


# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #

def _connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextlib.contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_planning() -> None:
    path = str(config.DB_PATH)
    with _lock:
        if path in _initialized_paths:
            return
        with _conn() as conn:
            conn.executescript(SCHEMA)
        _initialized_paths.add(path)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _mode(value: Any) -> str:
    try:
        return ws.check_mode(value)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _id(value: Any) -> str:
    try:
        return ws.check_id(value)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _kind(value: Any) -> str:
    if not isinstance(value, str) or value not in KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {list(KINDS)}")
    return value


def _text(value: Any, field: str, *, limit: int = MAX_FIELD, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{field} must be a string")
    text = value.strip()
    if required and not text:
        raise HTTPException(status_code=422, detail=f"{field} is required")
    if len(text) > limit:
        raise HTTPException(status_code=422, detail=f"{field} is longer than {limit} characters")
    return text


def _link(value: Any, field: str) -> str:
    """A citation or source URL. Only http(s) is accepted; nothing is fetched."""
    text = _text(value, field, limit=1000)
    if not text:
        return ""
    if not re.match(r"^https?://", text):
        raise HTTPException(status_code=422, detail=f"{field} must be an http(s) URL")
    return text


def _count(value: Any, field: str) -> int | None:
    """An observation is a non-negative integer, or null for "not observed"."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HTTPException(status_code=422, detail=f"{field} must be a whole number or null")
    if not math.isfinite(value) or value < 0 or value != int(value):
        raise HTTPException(status_code=422, detail=f"{field} must be a whole number or null")
    return int(value)


def _rate(value: Any, field: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HTTPException(status_code=422, detail=f"{field} must be a number or null")
    if not math.isfinite(value) or value < 0 or value > 1:
        raise HTTPException(status_code=422, detail=f"{field} must be between 0 and 1")
    return float(value)


def _money(value: Any, field: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HTTPException(status_code=422, detail=f"{field} must be a number or null")
    if not math.isfinite(value) or value < 0 or value > 1e12:
        raise HTTPException(status_code=422, detail=f"{field} must be a non-negative number")
    return float(value)


def _date(value: Any, field: str) -> str:
    text = _text(value, field, limit=10)
    if not text:
        return ""
    try:
        dt.date.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{field} must be YYYY-MM-DD") from exc
    return text


def _competitor(record: dict) -> dict:
    """A manually confirmed observation. Every number is a person's reading of a
    source they link; the app neither verifies nor estimates any of them."""
    return {
        "id": record["id"],
        "name": _text(record.get("name"), "name", limit=120, required=True),
        "channel": _text(record.get("channel"), "channel", limit=40, required=True),
        "followers": _count(record.get("followers"), "followers"),
        "postsLast30d": _count(record.get("postsLast30d"), "postsLast30d"),
        "note": _text(record.get("note"), "note", limit=MAX_NOTE),
        "sourceUrl": _link(record.get("sourceUrl"), "sourceUrl"),
        "observedAt": _date(record.get("observedAt"), "observedAt"),
        "confirmedByHand": True,
        "updatedAt": _now(),
    }


def _scenario(record: dict) -> dict:
    """A hypothetical budget. Inputs only; the arithmetic is shown in the UI."""
    return {
        "id": record["id"],
        "name": _text(record.get("name"), "name", limit=120) or "Untitled scenario",
        "budget": _money(record.get("budget"), "budget"),
        "cpm": _money(record.get("cpm"), "cpm"),
        "ctr": _rate(record.get("ctr"), "ctr"),
        "conversionRate": _rate(record.get("conversionRate"), "conversionRate"),
        "showRate": _rate(record.get("showRate"), "showRate"),
        "note": _text(record.get("note"), "note", limit=MAX_NOTE),
        "hypothetical": True,
        "updatedAt": _now(),
    }


_NORMALIZERS = {"competitor": _competitor, "scenario": _scenario}


def _rows(mode: str, kind: str) -> list[dict]:
    init_planning()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT data FROM planning_records WHERE mode = ? AND kind = ? "
            "ORDER BY updated_at DESC",
            (mode, kind),
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        try:
            out.append(json.loads(row["data"]))
        except json.JSONDecodeError:
            continue
    return out


def _save(mode: str, kind: str, record_id: str, body: Any) -> dict:
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="request body must be a JSON object")
    payload = dict(body)
    payload["id"] = record_id
    cleaned = _NORMALIZERS[kind](payload)
    init_planning()
    now = time.time()
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO planning_records (mode, kind, id, data, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(mode, kind, id) DO UPDATE SET "
            "data = excluded.data, updated_at = excluded.updated_at",
            (mode, kind, record_id, json.dumps(cleaned, ensure_ascii=False), now, now),
        )
    return cleaned


# --------------------------------------------------------------------------- #
# insights records
# --------------------------------------------------------------------------- #

@router.get("/insights")
def insights(mode: str = "live") -> dict:
    mode = _mode(mode)
    return {
        "mode": mode,
        "competitors": _rows(mode, "competitor"),
        "scenarios": _rows(mode, "scenario"),
    }


@router.put("/insights/{kind}/{record_id}")
def put_insight(kind: str, record_id: str, mode: str = "live",
                body: Any = Body(default=None)) -> dict:
    mode = _mode(mode)
    kind = _kind(kind)
    record_id = _id(record_id)
    return {"mode": mode, "kind": kind, "record": _save(mode, kind, record_id, body)}


@router.delete("/insights/{kind}/{record_id}")
def delete_insight(kind: str, record_id: str, mode: str = "live") -> dict:
    mode = _mode(mode)
    kind = _kind(kind)
    record_id = _id(record_id)
    init_planning()
    with _lock, _conn() as conn:
        cursor = conn.execute(
            "DELETE FROM planning_records WHERE mode = ? AND kind = ? AND id = ?",
            (mode, kind, record_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404,
                                detail=f"{kind}/{record_id} does not exist in {mode}")
    return {"ok": True, "mode": mode, "kind": kind, "id": record_id}


# --------------------------------------------------------------------------- #
# asset library export
# --------------------------------------------------------------------------- #

_SAFE = re.compile(r"[^a-z0-9]+")


def _slug(value: str, fallback: str) -> str:
    slug = _SAFE.sub("-", (value or "").lower()).strip("-")[:60]
    return slug or fallback


def _local_media(url: str) -> Path | None:
    """Resolve a stored `/media/...` URL to a file inside `DATA_DIR`, or None.

    Anything outside `DATA_DIR` is refused rather than followed: the export must
    not become a file-read primitive, and a remote URL is never fetched.
    """
    if not isinstance(url, str) or not url.startswith("/media/"):
        return None
    relative = url[len("/media/"):]
    if ".." in relative.split("/") or relative.startswith("/"):
        return None
    candidate = (config.DATA_DIR / relative).resolve()
    try:
        candidate.relative_to(config.DATA_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _asset_file(asset: dict) -> tuple[str | None, str | None]:
    """(extension, None) when the asset can be written, else (None, reason)."""
    kind = asset.get("kind") or "design"
    source = asset.get("url") or asset.get("thumbnailUrl") or ""
    local = _local_media(source)
    if local is not None:
        return local.suffix.lower().lstrip("."), None
    if isinstance(source, str) and source.startswith(("http://", "https://")):
        return None, "remote URL is not fetched by this export"
    content = asset.get("content") or ""
    if content:
        return CONTENT_EXTENSIONS.get(kind, "txt"), None
    return None, "no local file and no editable content"


def _render_html(asset: dict, property_address: str, campaign_name: str) -> str:
    title = (asset.get("name") or "Asset").replace("&", "&amp;").replace("<", "&lt;")
    body = asset.get("content") or (
        f"<p>{asset.get('name') or 'Asset'}</p>"
    )
    disclosure = ""
    metadata = asset.get("metadata") or {}
    note = metadata.get("disclosure") if isinstance(metadata, dict) else None
    if isinstance(note, str) and note:
        disclosure = f'<p class="disclosure">{note}</p>'
    demo = '<p class="demo">Fictional demo asset — illustrative, not a real listing.</p>' if asset.get("isDemo") else ""
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{title}</title><style>"
        "body{font-family:Georgia,'Times New Roman',serif;max-width:720px;margin:40px auto;"
        "padding:0 20px;color:#222521;line-height:1.55}"
        ".meta{font-family:system-ui,sans-serif;font-size:12px;color:#6c726b}"
        ".disclosure,.demo{font-family:system-ui,sans-serif;font-size:12px;"
        "border-top:1px solid #e2e3dc;padding-top:8px;color:#6c726b}"
        "</style></head><body>"
        f"<h1>{title}</h1>"
        f'<p class="meta">{property_address or "No property"} · {campaign_name or "No campaign"}</p>'
        f"{body}{disclosure}{demo}"
        "</body></html>"
    )


@router.get("/library/export")
def export_library(mode: str = "live", ids: str | None = None) -> Response:
    """Zip the stored assets for one mode. Local files only; no fetch."""
    mode = _mode(mode)
    assets = ws.list_records(mode, "assets")
    wanted = {part.strip() for part in (ids or "").split(",") if part.strip()}
    if wanted:
        assets = [asset for asset in assets if asset.get("id") in wanted]
    if not assets:
        raise HTTPException(status_code=404, detail="No assets to export for this selection.")

    properties = {prop["id"]: prop.get("address") or "" for prop in ws.list_records(mode, "properties")}
    campaigns = {camp["id"]: camp.get("name") or "" for camp in ws.list_records(mode, "campaigns")}

    buffer = io.BytesIO()
    manifest: dict[str, Any] = {
        "mode": mode,
        "generatedAt": _now(),
        "notice": (
            "Demo assets are fictional and illustrative. Files here are whatever the "
            "workspace already stored; no remote URL was downloaded."
        ),
        "assets": [],
    }
    used: set[str] = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for asset in assets:
            asset_id = str(asset.get("id") or uuid.uuid4().hex[:8])
            address = properties.get(asset.get("propertyId") or "", "")
            campaign = campaigns.get(asset.get("campaignId") or "", "")
            base = f"{_slug(asset.get('name') or '', 'asset')}-{_slug(asset_id, 'id')[:12]}"
            unique = base
            counter = 2
            while unique in used:
                unique = f"{base}-{counter}"
                counter += 1
            used.add(unique)

            entry: dict[str, Any] = {
                "id": asset_id,
                "name": asset.get("name"),
                "kind": asset.get("kind"),
                "status": asset.get("status"),
                "version": asset.get("version"),
                "favorite": bool(asset.get("favorite")),
                "isDemo": bool(asset.get("isDemo")),
                "sourceAssetId": asset.get("sourceAssetId"),
                "property": address,
                "campaign": campaign,
            }

            extension, reason = _asset_file(asset)
            if extension is None:
                entry["skipped"] = reason
                manifest["assets"].append(entry)
                continue

            filename = f"{unique}.{extension}"
            if extension == "html":
                payload = _render_html(asset, address, campaign).encode("utf-8")
            elif extension == "txt":
                payload = (
                    (asset.get("content") or "") + "\n\n"
                    + (f"{address} · {campaign}\n" if address or campaign else "")
                    + ("Fictional demo asset.\n" if asset.get("isDemo") else "")
                ).encode("utf-8")
            elif extension in ("png", "jpg", "jpeg", "webp", "gif", "svg", "mp4", "webm", "mov", "pdf"):
                local = _local_media(asset.get("url") or asset.get("thumbnailUrl") or "")
                payload = local.read_bytes() if local else b""
                if not payload:
                    entry["skipped"] = "the stored file is missing on disk"
                    manifest["assets"].append(entry)
                    continue
            else:
                entry["skipped"] = f"unrecognized file type .{extension}"
                manifest["assets"].append(entry)
                continue

            archive.writestr(f"assets/{filename}", payload)
            entry["file"] = f"assets/{filename}"
            entry["bytes"] = len(payload)
            manifest["assets"].append(entry)

        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        archive.writestr(
            "README.txt",
            (
                "AI Marketing Studio — asset library export\n\n"
                f"Mode: {mode}\n"
                f"Exported: {manifest['generatedAt']}\n\n"
                "Every file is a copy of a stored workspace asset. The manifest lists "
                "each asset, its property and campaign, and any item that could not be "
                "included (a remote URL is never downloaded).\n\n"
                "Fictional demo assets are illustrative and do not depict a real "
                "property. Nothing here has been published by the app.\n"
            ).encode("utf-8"),
        )

    stamp = dt.date.today().isoformat()
    headers = {
        "Content-Disposition": f'attachment; filename="asset-library-{mode}-{stamp}.zip"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(buffer.getvalue(), media_type="application/zip", headers=headers)
