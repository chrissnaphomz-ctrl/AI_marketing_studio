"""Durable, mode-scoped storage for the `/workspace` product.

Every table here carries `mode` as part of its primary key, so `live` and `demo`
can never read or write each other's records. Each record is a JSON document
validated against the shared contracts in `docs/IMPLEMENTATION-studio.md`; the
columns outside `data` exist only for ordering and provenance.

No network, no model calls: this module is SQLite + JSON only. The demo seed
(`workspace_demo.py`) is generated on this machine so a demo never depends on a
paid provider.

Every public entry point calls `init_workspace()` itself, so the router does not
need a startup hook. Values are read from `config` at call time (not import
time), which is what lets a test point `config.DB_PATH` at a temporary file.

Exported surface other agents should use:

    list_records(mode, collection)        -> list[dict]
    get_record(mode, collection, id)      -> dict | None
    save_record(mode, collection, record) -> dict          (insert or replace)
    patch_record(mode, collection, id, patch) -> dict      (merge)
    delete_record(mode, collection, id)   -> None          (raises NotFound)
    count_records(mode, collection)       -> int
    get_state(mode)                       -> WorkspaceState dict
    init_workspace()                      -> None
    seed_demo(force=False)                -> state
    reset_demo()                          -> state
    ensure_demo_seeded()                  -> state

Plus the small meta helpers (`get_meta`, `set_meta`, `set_active_brand_kit`,
`set_agent`), the clock (`now_iso`) and `media_url`, plus `check_mode` /
`check_collection` / `check_id`, which a router calls to validate path
parameters before touching the database.

`delete_record` raises `WorkspaceValidationError` (not NotFound) for a live
property that exists only because the MLS import produced it: that is the
legacy listing, and removing it is the Properties flow's job. `patch_record`
accepts such a property and stores the edit, which makes it a normal,
deletable workspace record.

Validation rules, in one place:

* modes are exactly `live` and `demo`; collections are exactly the five names
  in the shared `WorkspaceCollection` type;
* ids are 1-128 characters of `[A-Za-z0-9._:-]` starting alphanumeric;
* a record must serialize to at most 256 KiB, metadata to 48 KiB, `content` to
  40,000 characters, ordinary text to 4,000, lists to 400 items;
* fields that the shared type declares as unions are checked against those
  unions, and `isDemo` is derived from the mode, never from the payload;
* keys outside the shared type are dropped. The contract is the source of
  truth, and a silent extra key is how a typo becomes permanent.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import math
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from . import config, store

__all__ = [
    "WorkspaceError",
    "WorkspaceValidationError",
    "WorkspaceNotFound",
    "MODES",
    "COLLECTIONS",
    "MAX_RECORD_BYTES",
    "init_workspace",
    "list_records",
    "get_record",
    "save_record",
    "patch_record",
    "delete_record",
    "count_records",
    "get_state",
    "get_meta",
    "set_meta",
    "set_active_brand_kit",
    "set_agent",
    "seed_demo",
    "reset_demo",
    "ensure_demo_seeded",
    "clear_mode",
    "media_url",
    "now_iso",
    "check_mode",
    "check_collection",
    "check_id",
]

# --------------------------------------------------------------------------- #
# limits and enums
# --------------------------------------------------------------------------- #

MODES: tuple[str, ...] = ("live", "demo")
COLLECTIONS: tuple[str, ...] = ("brandKits", "properties", "campaigns", "assets", "events")

# Collections whose record type carries `isDemo`.
DEMO_FLAGGED = ("properties", "campaigns", "assets", "events")

MAX_RECORD_BYTES = 256 * 1024
MAX_METADATA_BYTES = 48 * 1024
MAX_CONTENT_CHARS = 40_000
MAX_TEXT_CHARS = 4_000
MAX_LIST_ITEMS = 400
MAX_LIST_ITEM_CHARS = 400
MAX_PHOTOS = 60

ASSET_KINDS = ("design", "image", "video", "copy", "website", "print", "presentation")
ASSET_STATUSES = ("draft", "ready", "failed", "stale")
CAMPAIGN_STATUSES = ("draft", "generating", "partial", "ready", "failed")
EVENT_STATUSES = ("draft", "review", "approved", "planned", "published_manual")
LANGUAGES = ("en", "es")

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COLOR_RE = re.compile(
    r"^(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|[a-zA-Z][a-zA-Z -]{0,31})$"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_records (
    mode       TEXT    NOT NULL,
    collection TEXT    NOT NULL,
    id         TEXT    NOT NULL,
    position   INTEGER NOT NULL,
    is_demo    INTEGER NOT NULL,
    data       TEXT    NOT NULL,
    created_at REAL    NOT NULL,
    updated_at REAL    NOT NULL,
    PRIMARY KEY (mode, collection, id)
);
CREATE INDEX IF NOT EXISTS workspace_records_order
    ON workspace_records(mode, collection, position);
CREATE TABLE IF NOT EXISTS workspace_meta (
    mode       TEXT NOT NULL,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (mode, key)
);
"""


# --------------------------------------------------------------------------- #
# errors
# --------------------------------------------------------------------------- #

class WorkspaceError(RuntimeError):
    """Base class so a router can catch one type and map it to a status code."""


class WorkspaceValidationError(WorkspaceError, ValueError):
    """A mode, collection, id or payload that the shared contract rejects."""


class WorkspaceNotFound(WorkspaceError):
    """The record does not exist in this mode."""


# --------------------------------------------------------------------------- #
# connection
# --------------------------------------------------------------------------- #

_lock = threading.RLock()
_initialized_paths: set[str] = set()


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


def init_workspace(force: bool = False) -> None:
    """Create the workspace tables once per database file.

    Keyed by path rather than a boolean: a test that repoints `config.DB_PATH`
    must get its own schema, and a boolean would silently skip it.
    """
    path = str(config.DB_PATH)
    with _lock:
        if not force and path in _initialized_paths:
            return
        with _conn() as conn:
            conn.executescript(SCHEMA)
        _initialized_paths.add(path)


# --------------------------------------------------------------------------- #
# scalar validation
# --------------------------------------------------------------------------- #

def check_mode(mode: Any) -> str:
    if not isinstance(mode, str) or mode not in MODES:
        raise WorkspaceValidationError(f"mode must be one of {list(MODES)}")
    return mode


def check_collection(collection: Any) -> str:
    if not isinstance(collection, str) or collection not in COLLECTIONS:
        raise WorkspaceValidationError(f"collection must be one of {list(COLLECTIONS)}")
    return collection


def check_id(record_id: Any) -> str:
    if not isinstance(record_id, str) or not ID_RE.match(record_id.strip()):
        raise WorkspaceValidationError(
            "id must be 1-128 characters of letters, digits, '.', '_', ':' or '-'"
        )
    return record_id.strip()


def _text(value: Any, field: str, *, max_chars: int = MAX_TEXT_CHARS,
          allow_none: bool = False, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise WorkspaceValidationError(f"{field} is required")
        return None if allow_none else ""
    if not isinstance(value, str):
        raise WorkspaceValidationError(f"{field} must be a string")
    text = value.strip()
    if required and not text:
        raise WorkspaceValidationError(f"{field} is required")
    if len(text) > max_chars:
        raise WorkspaceValidationError(f"{field} is longer than {max_chars} characters")
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in text):
        raise WorkspaceValidationError(f"{field} contains control characters")
    return text


def _number(value: Any, field: str, *, lo: float | None = None,
            hi: float | None = None) -> int | float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WorkspaceValidationError(f"{field} must be a number or null")
    if not math.isfinite(value):
        raise WorkspaceValidationError(f"{field} must be a finite number")
    if lo is not None and value < lo:
        raise WorkspaceValidationError(f"{field} must be at least {lo}")
    if hi is not None and value > hi:
        raise WorkspaceValidationError(f"{field} must be at most {hi}")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _flag(value: Any, field: str, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise WorkspaceValidationError(f"{field} must be a boolean")
    return value


def _as_dict(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        raise WorkspaceValidationError(f"{field} must be an object")
    return value


def _enum(value: Any, field: str, allowed: tuple[str, ...], default: str) -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or value not in allowed:
        raise WorkspaceValidationError(f"{field} must be one of {list(allowed)}")
    return value


def _text_list(value: Any, field: str, *, max_items: int = MAX_LIST_ITEMS,
               item_chars: int = MAX_LIST_ITEM_CHARS) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise WorkspaceValidationError(f"{field} must be a list of strings")
    if len(value) > max_items:
        raise WorkspaceValidationError(f"{field} holds more than {max_items} items")
    out: list[str] = []
    for index, item in enumerate(value):
        text = _text(item, f"{field}[{index}]", max_chars=item_chars)
        if text:
            out.append(text)
    return out


def _url(value: Any, field: str) -> str | None:
    text = _text(value, field, max_chars=1000, allow_none=True)
    if text is None:
        return None
    if text.startswith("//"):
        raise WorkspaceValidationError(f"{field} must not be protocol-relative")
    if not (text.startswith("/") or text.startswith("http://") or text.startswith("https://")):
        raise WorkspaceValidationError(
            f"{field} must be a local /media path or an http(s) URL"
        )
    return text


def _iso(value: Any, field: str, default: str | None = None) -> str | None:
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise WorkspaceValidationError(f"{field} must be an ISO date string")
    text = value.strip()
    if len(text) > 40:
        raise WorkspaceValidationError(f"{field} must be an ISO date string")
    try:
        dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise WorkspaceValidationError(f"{field} must be an ISO date string") from exc
    return text


def _date(value: Any, field: str, default: str) -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not DATE_RE.match(value.strip()):
        raise WorkspaceValidationError(f"{field} must be a YYYY-MM-DD date")
    text = value.strip()
    try:
        dt.date.fromisoformat(text)
    except ValueError as exc:
        raise WorkspaceValidationError(f"{field} must be a real calendar date") from exc
    return text


def _color(value: Any, field: str, default: str) -> str:
    text = _text(value, field, max_chars=32) or default
    if text and not COLOR_RE.match(text):
        raise WorkspaceValidationError(f"{field} must be a hex colour or a CSS colour name")
    return text


def _font(value: Any, field: str, default: str) -> str:
    text = _text(value, field, max_chars=120) or default
    lowered = text.lower()
    if "http" in lowered or "url(" in lowered or "@import" in lowered:
        raise WorkspaceValidationError(
            f"{field} must be a local/system font stack (no webfont URLs)"
        )
    return text


def _json_document(value: Any, field: str, *, max_bytes: int,
                   default: Any) -> Any:
    if value is None:
        return default
    try:
        blob = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise WorkspaceValidationError(
            f"{field} must contain only JSON values ({exc})"
        ) from exc
    if len(blob.encode("utf-8")) > max_bytes:
        raise WorkspaceValidationError(f"{field} is larger than {max_bytes} bytes")
    return json.loads(blob)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def now_iso() -> str:
    """An ISO-8601 UTC timestamp; the same clock every record's `updatedAt` uses."""
    return _now_iso()


def _today() -> str:
    return dt.date.today().isoformat()


# --------------------------------------------------------------------------- #
# entity normalizers (exact shapes from the shared contract)
# --------------------------------------------------------------------------- #

def _photo(value: Any, field: str) -> dict:
    data = _as_dict(value, field)
    url = _url(data.get("url"), f"{field}.url") or ""
    photo = {
        "id": _text(data.get("id"), f"{field}.id", max_chars=128, required=True),
        "url": url,
        "originalUrl": _url(data.get("originalUrl"), f"{field}.originalUrl") or url,
        "editedUrl": _url(data.get("editedUrl"), f"{field}.editedUrl"),
        "disclosure": _text(data.get("disclosure"), f"{field}.disclosure",
                            max_chars=400, allow_none=True),
    }
    versions = data.get("versions")
    if versions is not None:
        if not isinstance(versions, (list, tuple)):
            raise WorkspaceValidationError(f"{field}.versions must be a list")
        if len(versions) > 20:
            raise WorkspaceValidationError(f"{field}.versions holds more than 20 items")
        cleaned: list[dict] = []
        for index, item in enumerate(versions):
            entry = _as_dict(item, f"{field}.versions[{index}]")
            cleaned.append({
                "id": _text(entry.get("id"), f"{field}.versions[{index}].id",
                            max_chars=128, required=True),
                "url": _url(entry.get("url"), f"{field}.versions[{index}].url") or "",
                "prompt": _text(entry.get("prompt"), f"{field}.versions[{index}].prompt",
                                max_chars=MAX_TEXT_CHARS) or "",
                "createdAt": _iso(entry.get("createdAt"),
                                  f"{field}.versions[{index}].createdAt") or "",
            })
        photo["versions"] = cleaned
    return photo


def _brand_kit(record: dict, mode: str) -> dict:
    return {
        "name": _text(record.get("name"), "name", max_chars=120) or "Untitled brand",
        "direction": _text(record.get("direction"), "direction", max_chars=300),
        "primary": _color(record.get("primary"), "primary", "#316650"),
        "secondary": _color(record.get("secondary"), "secondary", "#e9efe9"),
        "accent": _color(record.get("accent"), "accent", "#c9a227"),
        "headingFont": _font(record.get("headingFont"), "headingFont",
                             "Georgia, 'Times New Roman', serif"),
        "bodyFont": _font(record.get("bodyFont"), "bodyFont",
                          "system-ui, -apple-system, 'Segoe UI', sans-serif"),
        "tagline": _text(record.get("tagline"), "tagline", max_chars=200),
        "tone": _text(record.get("tone"), "tone", max_chars=200),
        "agentName": _text(record.get("agentName"), "agentName", max_chars=120),
        "brokerage": _text(record.get("brokerage"), "brokerage", max_chars=160),
        "email": _text(record.get("email"), "email", max_chars=160),
        "phone": _text(record.get("phone"), "phone", max_chars=60),
        "logoUrl": _url(record.get("logoUrl"), "logoUrl"),
        "headshotUrl": _url(record.get("headshotUrl"), "headshotUrl"),
    }


def _property(record: dict, mode: str) -> dict:
    photos_value = record.get("photos")
    if photos_value is None:
        photos_value = []
    if not isinstance(photos_value, (list, tuple)):
        raise WorkspaceValidationError("photos must be a list")
    if len(photos_value) > MAX_PHOTOS:
        raise WorkspaceValidationError(f"photos holds more than {MAX_PHOTOS} items")
    return {
        "listingId": _text(record.get("listingId"), "listingId", max_chars=64,
                           allow_none=True),
        "address": _text(record.get("address"), "address", max_chars=300),
        "city": _text(record.get("city"), "city", max_chars=120),
        "state": _text(record.get("state"), "state", max_chars=60),
        "price": _number(record.get("price"), "price", lo=0, hi=1e10),
        "beds": _number(record.get("beds"), "beds", lo=0, hi=100),
        "baths": _number(record.get("baths"), "baths", lo=0, hi=100),
        "sqft": _number(record.get("sqft"), "sqft", lo=0, hi=1e8),
        "status": _text(record.get("status"), "status", max_chars=60) or "Active",
        "description": _text(record.get("description"), "description",
                             max_chars=MAX_TEXT_CHARS),
        "features": _text_list(record.get("features"), "features", max_items=60,
                               item_chars=300),
        "photos": [_photo(item, f"photos[{i}]") for i, item in enumerate(photos_value)],
        "openHouse": _text(record.get("openHouse"), "openHouse", max_chars=120,
                           allow_none=True),
        "isDemo": mode == "demo",
    }


def _campaign_brief(value: Any) -> dict:
    if value is None:
        return {"message": "", "headline": "", "sellingPoints": [],
                "concept": "", "schedule": [], "requirements": []}
    data = _as_dict(value, "brief")
    return {
        "message": _text(data.get("message"), "brief.message", max_chars=2000),
        "headline": _text(data.get("headline"), "brief.headline", max_chars=200),
        "sellingPoints": _text_list(data.get("sellingPoints"), "brief.sellingPoints",
                                    max_items=12, item_chars=200),
        "concept": _text(data.get("concept"), "brief.concept", max_chars=2000),
        "schedule": _text_list(data.get("schedule"), "brief.schedule", max_items=30,
                               item_chars=200),
        "requirements": _text_list(data.get("requirements"), "brief.requirements",
                                   max_items=30, item_chars=200),
    }


def _campaign(record: dict, mode: str) -> dict:
    return {
        "name": _text(record.get("name"), "name", max_chars=160) or "Untitled campaign",
        "agentId": _text(record.get("agentId"), "agentId", max_chars=128, allow_none=True),
        "propertyId": _text(record.get("propertyId"), "propertyId", max_chars=128,
                            allow_none=True),
        "brandKitId": _text(record.get("brandKitId"), "brandKitId", max_chars=128) or "",
        "objective": _text(record.get("objective"), "objective", max_chars=500),
        "direction": _text(record.get("direction"), "direction", max_chars=300),
        "language": _enum(record.get("language"), "language", LANGUAGES, "en"),
        "channels": _text_list(record.get("channels"), "channels", max_items=12,
                               item_chars=40),
        "duration": _number(record.get("duration"), "duration", lo=1, hi=365) or 14,
        "cta": _text(record.get("cta"), "cta", max_chars=300),
        "brief": _campaign_brief(record.get("brief")),
        "status": _enum(record.get("status"), "status", CAMPAIGN_STATUSES, "draft"),
        "assetIds": _text_list(record.get("assetIds"), "assetIds", max_items=200,
                               item_chars=128),
        "isDemo": mode == "demo",
    }


def _asset(record: dict, mode: str) -> dict:
    metadata = record.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        raise WorkspaceValidationError("metadata must be an object")
    return {
        "name": _text(record.get("name"), "name", max_chars=160) or "Untitled asset",
        "kind": _enum(record.get("kind"), "kind", ASSET_KINDS, "design"),
        "agentId": _text(record.get("agentId"), "agentId", max_chars=128, allow_none=True),
        "propertyId": _text(record.get("propertyId"), "propertyId", max_chars=128,
                            allow_none=True),
        "campaignId": _text(record.get("campaignId"), "campaignId", max_chars=128,
                            allow_none=True),
        "brandKitId": _text(record.get("brandKitId"), "brandKitId", max_chars=128,
                            allow_none=True),
        "status": _enum(record.get("status"), "status", ASSET_STATUSES, "draft"),
        "url": _url(record.get("url"), "url"),
        "thumbnailUrl": _url(record.get("thumbnailUrl"), "thumbnailUrl"),
        "content": _text(record.get("content"), "content", max_chars=MAX_CONTENT_CHARS),
        "metadata": _json_document(record.get("metadata"), "metadata",
                                   max_bytes=MAX_METADATA_BYTES, default={}),
        "favorite": _flag(record.get("favorite"), "favorite", False),
        "sourceAssetId": _text(record.get("sourceAssetId"), "sourceAssetId", max_chars=128,
                               allow_none=True),
        "version": _number(record.get("version"), "version", lo=1, hi=10_000) or 1,
        "isDemo": mode == "demo",
    }


def _event(record: dict, mode: str) -> dict:
    return {
        "title": _text(record.get("title"), "title", max_chars=200) or "Untitled event",
        "date": _date(record.get("date"), "date", _today()),
        "channel": _text(record.get("channel"), "channel", max_chars=40),
        "status": _enum(record.get("status"), "status", EVENT_STATUSES, "draft"),
        "caption": _text(record.get("caption"), "caption", max_chars=2000),
        "assetId": _text(record.get("assetId"), "assetId", max_chars=128, allow_none=True),
        "propertyId": _text(record.get("propertyId"), "propertyId", max_chars=128,
                            allow_none=True),
        "campaignId": _text(record.get("campaignId"), "campaignId", max_chars=128,
                            allow_none=True),
        "isDemo": mode == "demo",
    }


_NORMALIZERS = {
    "brandKits": _brand_kit,
    "properties": _property,
    "campaigns": _campaign,
    "assets": _asset,
    "events": _event,
}


def _normalize(collection: str, record: dict, mode: str) -> dict:
    body = _NORMALIZERS[collection](record, mode)
    return {"id": record["id"], **body}


# campaign/asset carry both timestamps; the brand kit only `updatedAt`.
_STAMPED = {
    "brandKits": ("updatedAt",),
    "campaigns": ("createdAt", "updatedAt"),
    "assets": ("createdAt", "updatedAt"),
}


# --------------------------------------------------------------------------- #
# records: CRUD
# --------------------------------------------------------------------------- #

def list_records(mode: str, collection: str) -> list[dict]:
    """All records of one collection in one mode, in insertion order."""
    mode = check_mode(mode)
    collection = check_collection(collection)
    init_workspace()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT data, is_demo FROM workspace_records "
            "WHERE mode = ? AND collection = ? ORDER BY position, id",
            (mode, collection),
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        record = json.loads(row["data"])
        if collection in DEMO_FLAGGED:
            record["isDemo"] = bool(row["is_demo"])
        out.append(record)
    return out


def get_record(mode: str, collection: str, record_id: str) -> dict | None:
    mode = check_mode(mode)
    collection = check_collection(collection)
    record_id = check_id(record_id)
    init_workspace()
    with _conn() as conn:
        row = conn.execute(
            "SELECT data, is_demo FROM workspace_records "
            "WHERE mode = ? AND collection = ? AND id = ?",
            (mode, collection, record_id),
        ).fetchone()
    if row is None:
        return None
    record = json.loads(row["data"])
    if collection in DEMO_FLAGGED:
        record["isDemo"] = bool(row["is_demo"])
    return record


def save_record(mode: str, collection: str, record: dict) -> dict:
    """Insert or replace one record, validated against the shared contract."""
    mode = check_mode(mode)
    collection = check_collection(collection)
    if not isinstance(record, dict):
        raise WorkspaceValidationError("record must be an object")
    record_id = check_id(record.get("id"))
    init_workspace()

    existing = get_record(mode, collection, record_id)
    now_iso = _now_iso()
    normalized = _normalize(collection, {**record, "id": record_id}, mode)

    for field in _STAMPED.get(collection, ()):
        if field == "createdAt":
            created = (existing or {}).get("createdAt")
            if not created:
                created = _iso(record.get("createdAt"), "createdAt", now_iso)
            normalized[field] = created
        else:
            normalized[field] = now_iso

    data = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_RECORD_BYTES:
        raise WorkspaceValidationError(
            f"record is larger than {MAX_RECORD_BYTES} bytes"
        )

    now = time.time()
    with _lock, _conn() as conn:
        conn.execute(
            """
            INSERT INTO workspace_records
                (mode, collection, id, position, is_demo, data, created_at, updated_at)
            VALUES
                (:mode, :collection, :id,
                 (SELECT COALESCE(MAX(position), 0) + 1 FROM workspace_records
                  WHERE mode = :mode AND collection = :collection),
                 :is_demo, :data, :created_at, :updated_at)
            ON CONFLICT(mode, collection, id) DO UPDATE SET
                data = excluded.data,
                is_demo = excluded.is_demo,
                updated_at = excluded.updated_at
            """,
            {
                "mode": mode,
                "collection": collection,
                "id": record_id,
                "is_demo": 1 if mode == "demo" else 0,
                "data": data,
                # Only read on INSERT; the ON CONFLICT branch keeps the original.
                "created_at": now,
                "updated_at": now,
            },
        )
    return normalized


MERGE_NESTED = ("brief", "metadata")


def _merge(base: dict, patch: dict) -> dict:
    merged = dict(base)
    for key, value in patch.items():
        if (
            key in MERGE_NESTED
            and isinstance(value, dict)
            and isinstance(merged.get(key), dict)
        ):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def patch_record(mode: str, collection: str, record_id: str, patch: dict) -> dict:
    """Merge fields into an existing record. `brief` and `metadata` merge one level
    deep so a caller can change one brief field without resending the rest."""
    mode = check_mode(mode)
    collection = check_collection(collection)
    record_id = check_id(record_id)
    if not isinstance(patch, dict):
        raise WorkspaceValidationError("patch must be an object")
    if "id" in patch and patch["id"] != record_id:
        raise WorkspaceValidationError("a patch cannot change the record id")

    existing = get_record(mode, collection, record_id)
    if existing is None:
        # A live property that came from the MLS import is editable: it has no
        # stored row yet, so the patch is applied over the imported record and
        # that becomes the stored (edited) copy. Every other collection 404s.
        existing = _imported_property(mode, collection, record_id)
    if existing is None:
        raise WorkspaceNotFound(f"{collection}/{record_id} does not exist in {mode}")

    body = _merge(existing, {k: v for k, v in patch.items() if k != "id"})
    body["id"] = record_id
    return save_record(mode, collection, body)


def _imported_property(mode: str, collection: str, record_id: str) -> dict | None:
    if mode != "live" or collection != "properties":
        return None
    for prop in _live_properties():
        if prop["id"] == record_id:
            return prop
    return None


def delete_record(mode: str, collection: str, record_id: str) -> None:
    """Remove the stored record. An imported-only live property is not deletable
    here — it is not workspace data, it is the legacy listing itself. The UI
    removes an imported property from its saved set through the Properties flow.
    """
    mode = check_mode(mode)
    collection = check_collection(collection)
    record_id = check_id(record_id)
    init_workspace()
    with _lock, _conn() as conn:
        cursor = conn.execute(
            "DELETE FROM workspace_records WHERE mode = ? AND collection = ? AND id = ?",
            (mode, collection, record_id),
        )
        if cursor.rowcount == 0:
            if _imported_property(mode, collection, record_id) is not None:
                raise WorkspaceValidationError(
                    "this property is an imported live listing, not a workspace record; "
                    "it cannot be deleted from the workspace"
                )
            raise WorkspaceNotFound(f"{collection}/{record_id} does not exist in {mode}")


def clear_mode(mode: str) -> None:
    """Delete every record and meta entry in one namespace. Never the other one."""
    mode = check_mode(mode)
    with _conn() as conn:
        conn.execute("DELETE FROM workspace_records WHERE mode = ?", (mode,))
        conn.execute("DELETE FROM workspace_meta WHERE mode = ?", (mode,))


def count_records(mode: str, collection: str) -> int:
    mode = check_mode(mode)
    collection = check_collection(collection)
    init_workspace()
    with _conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM workspace_records WHERE mode = ? AND collection = ?",
            (mode, collection),
        ).fetchone()
    return int(row["n"]) if row else 0


# --------------------------------------------------------------------------- #
# meta: active brand kit and the workspace agent
# --------------------------------------------------------------------------- #

def get_meta(mode: str, key: str, default: Any = None) -> Any:
    mode = check_mode(mode)
    init_workspace()
    with _conn() as conn:
        row = conn.execute(
            "SELECT value FROM workspace_meta WHERE mode = ? AND key = ?",
            (mode, key),
        ).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except json.JSONDecodeError:
        return default


def set_meta(mode: str, key: str, value: Any) -> None:
    mode = check_mode(mode)
    key = _text(key, "key", max_chars=60, required=True)
    init_workspace()
    blob = json.dumps(value, ensure_ascii=False, allow_nan=False)
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO workspace_meta (mode, key, value, updated_at) "
            "VALUES (?,?,?,?) ON CONFLICT(mode, key) DO UPDATE SET "
            "value = excluded.value, updated_at = excluded.updated_at",
            (mode, key, blob, time.time()),
        )


def set_active_brand_kit(mode: str, brand_kit_id: str | None) -> None:
    """Point the workspace at one brand kit; `None` clears the choice."""
    mode = check_mode(mode)
    if brand_kit_id is None:
        set_meta(mode, "activeBrandKitId", None)
        return
    set_meta(mode, "activeBrandKitId", check_id(brand_kit_id))


def _agent(value: Any) -> dict:
    data = _as_dict(value, "agent")
    return {
        "id": _text(data.get("id"), "agent.id", max_chars=128, required=True),
        "name": _text(data.get("name"), "agent.name", max_chars=120),
        "brokerage": _text(data.get("brokerage"), "agent.brokerage", max_chars=160),
        "email": _text(data.get("email"), "agent.email", max_chars=160),
        "phone": _text(data.get("phone"), "agent.phone", max_chars=60),
        "city": _text(data.get("city"), "agent.city", max_chars=120),
        "state": _text(data.get("state"), "agent.state", max_chars=60),
    }


def set_agent(mode: str, agent: dict | None) -> None:
    """Store the workspace agent for a mode. `None` removes the override.

    In `live` the confirmed profile from the legacy `agents` table still wins;
    this is the fallback, and it is what the demo uses for its fictional agent.
    """
    mode = check_mode(mode)
    set_meta(mode, "agent", None if agent is None else _agent(agent))


def _agent_for(mode: str) -> dict | None:
    if mode == "live":
        try:
            row = store.current_agent()
        except Exception:  # noqa: BLE001 - a missing legacy table is not fatal here
            row = None
        if row:
            return {
                "id": str(row["id"]),
                "name": row.get("name") or "",
                "brokerage": row.get("brokerage") or "",
                "email": row.get("email") or "",
                "phone": row.get("phone") or "",
                "city": row.get("city") or "",
                "state": row.get("state") or "",
            }
    stored = get_meta(mode, "agent")
    return stored if isinstance(stored, dict) else None


# --------------------------------------------------------------------------- #
# live import (read-only): saved listings and photos become live properties
# --------------------------------------------------------------------------- #

def _property_features(view: dict) -> list[str]:
    features: list[str] = []
    for item in view.get("features") or []:
        if not isinstance(item, dict):
            continue
        label = item.get("label")
        value = item.get("value")
        if not label:
            continue
        if value in (None, "", "Yes", True):
            features.append(str(label))
        else:
            features.append(f"{label}: {value}")
    return features


def media_url(path: str) -> str:
    """Absolute file path -> `/media/...` URL, checked against the real mounts.

    `store.media_url` maps only paths under `DATA_DIR`. Photo files live under
    `LISTINGS_DIR`, which is normally `DATA_DIR/listings` but is not when a
    deployment sets `AMS_DATA_DIR` explicitly, so that case is handled here too:
    it is served at `/media/listings/...` because `LISTINGS_DIR` is `DATA_DIR/listings`
    in the default layout and nothing else is mounted.
    """
    p = Path(path)
    for root, prefix in ((config.DATA_DIR, "/media/"), (config.LISTINGS_DIR, "/media/listings/")):
        try:
            return prefix + p.relative_to(root).as_posix()
        except ValueError:
            continue
    return "/media/" + p.name


def _property_photos(listing_id: str) -> list[dict]:
    photos: list[dict] = []
    try:
        rows = store.photos_for(listing_id)
    except Exception:  # noqa: BLE001 - legacy tables may not exist yet
        return photos
    for photo in rows[:MAX_PHOTOS]:
        path = photo.get("path")
        if not path:
            continue
        edited = photo.get("edited_path")
        photos.append({
            "id": str(photo["id"]),
            "url": media_url(path),
            "originalUrl": media_url(path),
            "editedUrl": media_url(edited) if edited else None,
            "disclosure": None,
        })
    return photos


def _open_house(view: dict) -> str | None:
    for entry in view.get("openHouses") or []:
        if not isinstance(entry, dict):
            continue
        when = entry.get("openHouseStartTime") or entry.get("openHouseDate")
        if isinstance(when, str) and when:
            return when[:32]
    return None


def _live_properties(limit: int = 100) -> list[dict]:
    """Saved MLS listings as `WorkspaceProperty`s. Never writes anything.

    Stored workspace records always win in `get_state`; this list is the import
    half of "import saved listings without overwriting local edits".
    """
    try:
        rows = store.recent_listings(limit=limit)
    except Exception:  # noqa: BLE001 - no legacy DB means an empty import
        return []

    out: list[dict] = []
    for row in rows:
        try:
            full = store.get_listing(row["id"])
        except Exception:  # noqa: BLE001 - one broken row must not hide the rest
            full = None
        if not full:
            continue
        payload = full.get("payload") or {}
        view = payload.get("property") if isinstance(payload, dict) else None
        if not isinstance(view, dict):
            continue
        address = view.get("address") or {}
        listing_id = str(row["id"])
        try:
            prop = {
                "id": listing_id,
                "listingId": str(view.get("listingId") or listing_id),
                "address": address.get("full") or row.get("address") or "",
                "city": address.get("city") or "",
                "state": address.get("state") or "",
                "price": _number(view.get("listPrice"), "listPrice"),
                "beds": _number(view.get("beds"), "beds"),
                "baths": _number(view.get("baths"), "baths"),
                "sqft": _number(view.get("sqft"), "sqft"),
                "status": view.get("status") or "Unknown",
                "description": view.get("publicRemarks") or "",
                "features": _property_features(view)[:60],
                "photos": _property_photos(listing_id),
                "openHouse": _open_house(view),
                "isDemo": False,
            }
        except (WorkspaceValidationError, TypeError, ValueError):
            # A stored payload that predates validation must not take the whole
            # dashboard down; skip it and keep the rest of the import.
            continue
        out.append(prop)
    return out


# --------------------------------------------------------------------------- #
# state
# --------------------------------------------------------------------------- #

def get_state(mode: str) -> dict:
    """The whole workspace for one mode, shaped as the shared `WorkspaceState`."""
    mode = check_mode(mode)
    init_workspace()

    brand_kits = list_records(mode, "brandKits")
    brand_ids = {kit["id"] for kit in brand_kits}
    active = get_meta(mode, "activeBrandKitId")
    if not isinstance(active, str) or active not in brand_ids:
        active = brand_kits[0]["id"] if brand_kits else None

    properties = list_records(mode, "properties")
    if mode == "live":
        known = {prop["id"] for prop in properties}
        properties = properties + [
            prop for prop in _live_properties() if prop["id"] not in known
        ]

    return {
        "mode": mode,
        "brandKits": brand_kits,
        "activeBrandKitId": active,
        "properties": properties,
        "campaigns": list_records(mode, "campaigns"),
        "assets": list_records(mode, "assets"),
        "events": list_records(mode, "events"),
        "agent": _agent_for(mode),
    }


# --------------------------------------------------------------------------- #
# demo seed (delegated; see workspace_demo.py for the fixtures and imagery)
# --------------------------------------------------------------------------- #

def seed_demo(force: bool = False) -> dict:
    """Seed the fictional demo namespace and return its state. Never touches live."""
    init_workspace()
    from . import workspace_demo

    return workspace_demo.seed_demo(force=force)


def reset_demo() -> dict:
    """Discard every demo record (and only demo records) and reseed."""
    init_workspace()
    from . import workspace_demo

    return workspace_demo.reset_demo()


def ensure_demo_seeded() -> dict:
    """Seed on first use so `/demo` opens populated. A no-op once seeded."""
    init_workspace()
    from . import workspace_demo

    return workspace_demo.ensure_seeded()
