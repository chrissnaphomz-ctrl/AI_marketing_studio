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
CREATE TABLE IF NOT EXISTS agent_searches (
    id          TEXT PRIMARY KEY,
    query       TEXT NOT NULL,     -- JSON {name, zip, brokerage}
    candidates  TEXT NOT NULL,     -- JSON list, in rank order
    mls_error   TEXT,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agents (
    id                 TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    email              TEXT,
    phone              TEXT,
    mls_code           TEXT,
    mls_codes          TEXT,       -- JSON list
    brokerage          TEXT,
    city               TEXT,
    state              TEXT,
    zip                TEXT,
    boards             TEXT,       -- JSON list
    listing_side_count INTEGER,
    buyer_side_count   INTEGER,
    is_current         INTEGER NOT NULL DEFAULT 0,
    mls                TEXT,       -- JSON portfolio snapshot
    social             TEXT,       -- JSON presence snapshot
    dossier            TEXT,       -- JSON cited public-record write-up
    mls_fetched_at     REAL,
    social_fetched_at  REAL,
    dossier_fetched_at REAL,
    mls_error          TEXT,
    social_error       TEXT,
    dossier_error      TEXT,
    created_at         REAL NOT NULL,
    updated_at         REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS agents_current ON agents(is_current);
"""

# Columns added after the first run. `CREATE TABLE IF NOT EXISTS` does nothing
# to an existing table, so a new field needs its own ALTER; SQLite cannot add
# one with `IF NOT EXISTS`, hence the PRAGMA read below.
MIGRATIONS: list[tuple[str, str]] = [
    ("agents", "marketing TEXT"),
    ("agents", "dossier TEXT"),
    ("agents", "dossier_fetched_at REAL"),
    ("agents", "dossier_error TEXT"),
    # The 14-day campaign is additive: `marketing` keeps the legacy website and
    # strategy payload, so an existing profile still renders its documents.
    ("agents", "campaign TEXT"),
    # The skill-planned seven-day campaign. Stored beside `campaign` rather than in
    # it: the two have different shapes, different exports and different revision
    # rules, and a shared column would force one to be read as the other.
    ("agents", "skill_campaign TEXT"),
]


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
        for table, column in MIGRATIONS:
            existing = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if column.split()[0] not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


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


def fail_orphaned_jobs(reason: str = "interrupted by a service restart") -> int:
    """Settle jobs whose worker thread died with the previous process.

    Every job runs on a daemon thread inside this process, so a row still
    `queued` or `running` at process start cannot have a live worker: the
    thread went down with the old process (a `--reload` restart, a crash, an
    OOM kill). Left alone the row reads `running` forever and the UI polls a
    spinner that never resolves; marking it failed lets the page offer a retry.
    """
    with _lock, _connect() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status = 'failed', error = COALESCE(error, ?), "
            "updated_at = ? WHERE status IN ('queued', 'running')",
            (reason, time.time()),
        )
        return cur.rowcount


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


def running_enrich_job(agent_id: str) -> dict | None:
    """The agent's in-flight enrichment, if any.

    An `agent_enrich` job has no listing or photo (the agent id is inside
    `request`), so `jobs_for_listing` cannot find it — which is why a reloaded
    page used to show "Nothing pulled yet" over a job that was still running,
    and why two clicks could start two billed Monid runs.
    """
    return running_agent_job(agent_id, "agent_enrich")


def running_dossier_job(agent_id: str) -> dict | None:
    """The agent's in-flight dossier, if any. Same reattachment problem."""
    return running_agent_job(agent_id, "agent_dossier")


def running_agent_job(agent_id: str, kind: str, *, day_id: str | None = None) -> dict | None:
    """The agent's in-flight job of `kind`, optionally for one campaign day.

    Preview renders are per day, and two days may render at once, so a caller
    that needs "the job for day 2" cannot use the newest row of the kind: it
    would reuse day 3's render and never draw day 2's.
    """
    rows = _rows(
        "SELECT id, kind, status, request, error, created_at, updated_at FROM jobs "
        "WHERE kind = ? AND status IN ('queued', 'running') "
        "ORDER BY created_at DESC",
        (kind,),
    )
    for row in rows:
        try:
            request = json.loads(row.get("request") or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(request, dict) or request.get("agentId") != agent_id:
            continue
        if day_id is not None and request.get("dayId") != day_id:
            continue
        row["request"] = request
        return row
    return None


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


# --------------------------------------------------------------------------- #
# agents
# --------------------------------------------------------------------------- #

def save_search(search_id: str, query: dict, candidates: list[dict],
                mls_error: str | None = None) -> None:
    with _lock, _connect() as conn:
        # Every search would otherwise sit here forever. A candidate list is
        # only needed until the person picks one, which is seconds later; the
        # 404 says "expired", so prune searches nobody came back for.
        conn.execute("DELETE FROM agent_searches WHERE created_at < ?",
                     (time.time() - 86400,))
        conn.execute(
            "INSERT INTO agent_searches (id, query, candidates, mls_error, created_at) "
            "VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "candidates=excluded.candidates, mls_error=excluded.mls_error",
            (search_id, json.dumps(query), json.dumps(candidates), mls_error, time.time()),
        )


def get_search(search_id: str) -> dict | None:
    rows = _rows("SELECT * FROM agent_searches WHERE id = ?", (search_id,))
    if not rows:
        return None
    row = rows[0]
    row["query"] = json.loads(row["query"])
    row["candidates"] = json.loads(row["candidates"])
    return row


def current_agent() -> dict | None:
    rows = _rows("SELECT * FROM agents WHERE is_current = 1 ORDER BY updated_at DESC LIMIT 1")
    return _agent_row(rows)


def get_agent(agent_id: str) -> dict | None:
    return _agent_row(_rows("SELECT * FROM agents WHERE id = ?", (agent_id,)))


def _agent_row(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    row = rows[0]
    for key in ("mls_codes", "boards", "mls", "social", "dossier", "marketing", "campaign",
                "skill_campaign"):
        if row.get(key):
            try:
                row[key] = json.loads(row[key])
            except json.JSONDecodeError:
                row[key] = None
    return row


def upsert_agent(agent_id: str, identity: dict, *, is_current: bool = True) -> None:
    """Confirm an agent. Exactly one row is `is_current`, so the previous one is
    demoted rather than deleted -- "try another" must not destroy the old pick."""
    now = time.time()
    with _lock, _connect() as conn:
        if is_current:
            conn.execute("UPDATE agents SET is_current = 0 WHERE is_current = 1")
        conn.execute(
            "INSERT INTO agents (id, name, email, phone, mls_code, mls_codes, brokerage, "
            "city, state, zip, boards, listing_side_count, buyer_side_count, is_current, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, email=excluded.email, "
            "phone=excluded.phone, mls_code=excluded.mls_code, mls_codes=excluded.mls_codes, "
            "brokerage=excluded.brokerage, city=excluded.city, state=excluded.state, "
            "zip=excluded.zip, boards=excluded.boards, "
            "listing_side_count=excluded.listing_side_count, "
            "buyer_side_count=excluded.buyer_side_count, is_current=excluded.is_current, "
            "updated_at=excluded.updated_at",
            (agent_id, identity.get("name"), identity.get("email"), identity.get("phone"),
             identity.get("mlsCode"), json.dumps(identity.get("mlsCodes") or []),
             identity.get("brokerage"), identity.get("city"), identity.get("state"),
             identity.get("zip"), json.dumps(identity.get("boards") or []),
             identity.get("listingSideCount"), identity.get("buyerSideCount"),
             1 if is_current else 0, now, now),
        )


def set_agent_mls(agent_id: str, payload: dict | None, error: str | None) -> None:
    """Record a portfolio snapshot, or the error that stopped one.

    A failed refresh keeps the previous snapshot rather than blanking it: the
    row already carries `mls_error` and a `mls_fetched_at` that stops advancing,
    so the UI can show stale-but-real numbers beside the failure. Erasing them
    would turn a transient MLS outage into "this agent has no closed sales".
    """
    now = time.time()
    with _lock, _connect() as conn:
        if payload is not None:
            conn.execute(
                "UPDATE agents SET mls = ?, mls_error = NULL, mls_fetched_at = ?, "
                "updated_at = ? WHERE id = ?",
                (json.dumps(payload), now, now, agent_id),
            )
        else:
            conn.execute(
                "UPDATE agents SET mls_error = ?, updated_at = ? WHERE id = ?",
                (error, now, agent_id),
            )


def set_agent_social(agent_id: str, payload: dict | None, error: str | None) -> None:
    """Same rule as `set_agent_mls`: a failed check never deletes a real one."""
    now = time.time()
    with _lock, _connect() as conn:
        if payload is not None:
            conn.execute(
                "UPDATE agents SET social = ?, social_error = NULL, social_fetched_at = ?, "
                "updated_at = ? WHERE id = ?",
                (json.dumps(payload), now, now, agent_id),
            )
        else:
            conn.execute(
                "UPDATE agents SET social_error = ?, updated_at = ? WHERE id = ?",
                (error, now, agent_id),
            )


def set_agent_marketing(agent_id: str, payload: dict) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE agents SET marketing = ?, updated_at = ? WHERE id = ?",
            (json.dumps(payload), time.time(), agent_id),
        )


def set_agent_campaign(agent_id: str, payload: dict, *, not_newer_than: float | None = None,
                       touch: bool = True) -> bool:
    """Persist the 14-day campaign. Returns False when the write was refused.

    `not_newer_than` is the `updatedAt` the caller saw before it started. A
    campaign job runs for a minute or more while the page stays editable, and a
    preview render finishes on its own schedule, so a blind write erases an edit
    made after that work began. The guard is one conditional UPDATE rather than
    read-then-write: two threads that both read the same row would both write,
    which is exactly the race this has to lose.

    `touch=False` leaves `updatedAt` alone. Preview state is not a plan edit, so
    writing it must not look like a newer revision to a running plan job.
    """
    now = time.time()
    body = dict(payload)
    if touch:
        body["updatedAt"] = now
    with _lock, _connect() as conn:
        if not_newer_than is None:
            cur = conn.execute(
                "UPDATE agents SET campaign = ?, updated_at = ? WHERE id = ?",
                (json.dumps(body), now, agent_id),
            )
        else:
            cur = conn.execute(
                "UPDATE agents SET campaign = ?, updated_at = ? WHERE id = ? AND "
                "(campaign IS NULL OR json_extract(campaign, '$.updatedAt') IS NULL "
                " OR json_extract(campaign, '$.updatedAt') <= ?)",
                (json.dumps(body), now, agent_id, not_newer_than),
            )
        return cur.rowcount > 0


def update_agent_campaign(agent_id: str, mutate, *, touch: bool = True) -> dict | None:
    """Read, mutate and write the campaign under one lock.

    Needed because a preview render writes one day's `preview` while another
    render, an edit or a checkpoint may be writing the same row. A read outside
    the lock followed by a write inside it loses whichever change landed in
    between — and the loser here is a finished render, which costs seconds of
    CPU to redo and looks like a bug to the agent who just watched it complete.

    `mutate` receives the campaign dict and edits it in place; returning False
    from it aborts the write. Returns the stored campaign, or None when there is
    none or the mutation declined.
    """
    now = time.time()
    with _lock, _connect() as conn:
        row = conn.execute("SELECT campaign FROM agents WHERE id = ?",
                           (agent_id,)).fetchone()
        if not row or not row["campaign"]:
            return None
        try:
            campaign = json.loads(row["campaign"])
        except json.JSONDecodeError:
            return None
        if not isinstance(campaign, dict):
            return None
        if mutate(campaign) is False:
            return None
        if touch:
            campaign["updatedAt"] = now
        conn.execute("UPDATE agents SET campaign = ?, updated_at = ? WHERE id = ?",
                     (json.dumps(campaign), now, agent_id))
        return campaign


def set_agent_skill_campaign(agent_id: str, payload: dict) -> None:
    """Store the skill-planned campaign. Written only after its QA gates pass."""
    with _lock, _connect() as conn:
        conn.execute("UPDATE agents SET skill_campaign = ?, updated_at = ? WHERE id = ?",
                     (json.dumps(payload), time.time(), agent_id))


def update_agent_skill_campaign(agent_id: str, mutate) -> dict | None:
    """Atomically mutate the stored seven-day campaign.

    Generated creative jobs finish independently of the page. Keeping the
    read and write under one lock prevents one finished asset from erasing
    another campaign mutation.
    """
    now = time.time()
    with _lock, _connect() as conn:
        row = conn.execute("SELECT skill_campaign FROM agents WHERE id = ?",
                           (agent_id,)).fetchone()
        if not row or not row["skill_campaign"]:
            return None
        try:
            campaign = json.loads(row["skill_campaign"])
        except json.JSONDecodeError:
            return None
        if not isinstance(campaign, dict) or mutate(campaign) is False:
            return None
        conn.execute("UPDATE agents SET skill_campaign = ?, updated_at = ? WHERE id = ?",
                     (json.dumps(campaign), now, agent_id))
        return campaign


def set_agent_dossier(agent_id: str, payload: dict | None, error: str | None) -> None:
    """Same rule again: a failed refresh keeps the last good dossier."""
    now = time.time()
    with _lock, _connect() as conn:
        if payload is not None:
            conn.execute(
                "UPDATE agents SET dossier = ?, dossier_error = NULL, "
                "dossier_fetched_at = ?, updated_at = ? WHERE id = ?",
                (json.dumps(payload), now, now, agent_id),
            )
        else:
            conn.execute(
                "UPDATE agents SET dossier_error = ?, updated_at = ? WHERE id = ?",
                (error, now, agent_id),
            )


def clear_agents() -> None:
    with _lock, _connect() as conn:
        conn.execute("DELETE FROM agents")


def media_url(absolute_path: str) -> str:
    """Map a stored absolute file path to a /media URL."""
    p = Path(absolute_path)
    try:
        return "/media/" + p.relative_to(config.DATA_DIR).as_posix()
    except ValueError:
        return "/media/" + p.name
