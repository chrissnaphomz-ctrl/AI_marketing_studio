"""SQLite persistence: listings, photos, jobs, reels.

One connection per call (check_same_thread=False + a lock) is plenty here: the
only concurrent writers are the image-edit and reel worker threads.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import config

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id           TEXT PRIMARY KEY,
    address      TEXT,
    headline     TEXT,
    payload      TEXT NOT NULL,
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
    id           TEXT PRIMARY KEY,
    listing_id   TEXT NOT NULL,
    idx          INTEGER NOT NULL,
    source_url   TEXT,
    path         TEXT NOT NULL,
    edited_path  TEXT,
    edit_prompt  TEXT,
    width        INTEGER,
    height       INTEGER,
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS photos_listing ON photos(listing_id, idx);
CREATE TABLE IF NOT EXISTS copies (
    listing_id   TEXT PRIMARY KEY,
    tone         TEXT,
    draft        TEXT,
    safe_text    TEXT,
    edits        TEXT,
    model        TEXT,
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    status       TEXT NOT NULL,
    photo_id     TEXT,
    listing_id   TEXT,
    request      TEXT,
    result       TEXT,
    error        TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_listing ON jobs(listing_id, created_at DESC);
CREATE TABLE IF NOT EXISTS reels (
    id          TEXT PRIMARY KEY,
    listing_id  TEXT NOT NULL,
    format      TEXT,
    music       TEXT,
    hook        TEXT,
    caption     TEXT,
    model       TEXT,
    scenes      TEXT,            -- JSON list
    path        TEXT,            -- absolute mp4 path
    poster_path TEXT,
    width       INTEGER,
    height      INTEGER,
    seconds     REAL,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS reels_listing ON reels(listing_id, created_at DESC);
"""


def _connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init() -> None:
    with _lock, _connect() as conn:
        conn.executescript(SCHEMA)


def _rows(sql: str, params: tuple = ()) -> list[dict]:
    with _lock, _connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# listings
# --------------------------------------------------------------------------- #

def save_listing(listing_id: str, address: str, headline: str, payload: dict) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO listings (id, address, headline, payload, created_at) "
            "VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "address=excluded.address, headline=excluded.headline, payload=excluded.payload",
            (listing_id, address, headline, json.dumps(payload), time.time()),
        )


def get_listing(listing_id: str) -> dict | None:
    rows = _rows("SELECT * FROM listings WHERE id = ?", (listing_id,))
    if not rows:
        return None
    row = rows[0]
    row["payload"] = json.loads(row["payload"])
    return row


def recent_listings(limit: int = 12) -> list[dict]:
    rows = _rows(
        "SELECT l.id, l.address, l.headline, l.created_at, "
        "       (SELECT path FROM photos p WHERE p.listing_id = l.id "
        "        ORDER BY idx LIMIT 1) AS thumb "
        "FROM listings l ORDER BY created_at DESC LIMIT ?",
        (limit,),
    )
    return rows


# --------------------------------------------------------------------------- #
# photos
# --------------------------------------------------------------------------- #

def save_photo(photo_id: str, listing_id: str, idx: int, source_url: str | None,
               path: str, width: int | None, height: int | None) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO photos (id, listing_id, idx, source_url, path, width, "
            "height, created_at) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET path=excluded.path, "
            "source_url=excluded.source_url",
            (photo_id, listing_id, idx, source_url, path, width, height, time.time()),
        )


def photos_for(listing_id: str) -> list[dict]:
    return _rows("SELECT * FROM photos WHERE listing_id = ? ORDER BY idx", (listing_id,))


def get_photo(photo_id: str) -> dict | None:
    rows = _rows("SELECT * FROM photos WHERE id = ?", (photo_id,))
    return rows[0] if rows else None


def set_edited(photo_id: str, edited_path: str | None, prompt: str | None = None) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE photos SET edited_path = ?, edit_prompt = ? WHERE id = ?",
            (edited_path, prompt, photo_id),
        )


# --------------------------------------------------------------------------- #
# generated copy
# --------------------------------------------------------------------------- #

def save_copy(listing_id: str, tone: str, draft: str, safe_text: str,
              edits: list[dict], model: str) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO copies (listing_id, tone, draft, safe_text, edits, model, "
            "created_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(listing_id) DO UPDATE SET "
            "tone=excluded.tone, draft=excluded.draft, safe_text=excluded.safe_text, "
            "edits=excluded.edits, model=excluded.model, created_at=excluded.created_at",
            (listing_id, tone, draft, safe_text, json.dumps(edits), model, time.time()),
        )


def get_copy(listing_id: str) -> dict | None:
    rows = _rows("SELECT * FROM copies WHERE listing_id = ?", (listing_id,))
    if not rows:
        return None
    row = rows[0]
    row["edits"] = json.loads(row["edits"] or "[]")
    return row


# --------------------------------------------------------------------------- #
# jobs
# --------------------------------------------------------------------------- #

def new_job(kind: str, listing_id: str | None, photo_id: str | None,
            request: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    now = time.time()
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO jobs (id, kind, status, photo_id, listing_id, request, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (job_id, kind, "queued", photo_id, listing_id, json.dumps(request), now, now),
        )
    return job_id


def update_job(job_id: str, status: str, *, result: dict | None = None,
               error: str | None = None) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, result = COALESCE(?, result), "
            "error = COALESCE(?, error), updated_at = ? WHERE id = ?",
            (status, json.dumps(result) if result is not None else None,
             error, time.time(), job_id),
        )


def get_job(job_id: str) -> dict | None:
    rows = _rows("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not rows:
        return None
    row = rows[0]
    for key in ("request", "result"):
        if row.get(key):
            row[key] = json.loads(row[key])
    return row


def jobs_for_listing(listing_id: str, limit: int = 20) -> list[dict]:
    rows = _rows(
        "SELECT id, kind, status, photo_id, error, created_at, updated_at "
        "FROM jobs WHERE listing_id = ? ORDER BY created_at DESC LIMIT ?",
        (listing_id, limit),
    )
    return rows


# --------------------------------------------------------------------------- #
# reels
# --------------------------------------------------------------------------- #

def new_reel_id() -> str:
    """An id can be minted before the render so the output files can share it."""
    return uuid.uuid4().hex[:12]


def save_reel(listing_id: str, fmt: str, music: str, hook: str, caption: str,
              model: str | None, scenes: list[dict], path: str, poster_path: str,
              width: int, height: int, seconds: float,
              reel_id: str | None = None) -> str:
    reel_id = reel_id or new_reel_id()
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO reels (id, listing_id, format, music, hook, caption, model, "
            "scenes, path, poster_path, width, height, seconds, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "format=excluded.format, music=excluded.music, hook=excluded.hook, "
            "caption=excluded.caption, model=excluded.model, scenes=excluded.scenes, "
            "path=excluded.path, poster_path=excluded.poster_path, width=excluded.width, "
            "height=excluded.height, seconds=excluded.seconds",
            (reel_id, listing_id, fmt, music, hook, caption, model,
             json.dumps(scenes), path, poster_path, width, height, seconds,
             time.time()),
        )
    return reel_id


def _reel_row(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    row = rows[0]
    row["scenes"] = json.loads(row["scenes"] or "[]")
    return row


def get_reel(reel_id: str) -> dict | None:
    return _reel_row(_rows("SELECT * FROM reels WHERE id = ?", (reel_id,)))


def latest_reel(listing_id: str) -> dict | None:
    return _reel_row(_rows(
        "SELECT * FROM reels WHERE listing_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (listing_id,),
    ))


def listing_disk_dir(listing_id: str) -> Path:
    path = config.LISTINGS_DIR / listing_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def media_url(absolute_path: str) -> str:
    """Map a stored absolute file path to a /media URL."""
    p = Path(absolute_path)
    try:
        return "/media/" + p.relative_to(config.DATA_DIR).as_posix()
    except ValueError:
        return "/media/" + p.name


def as_jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))
