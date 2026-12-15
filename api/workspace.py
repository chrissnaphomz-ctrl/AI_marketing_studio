"""`/api/workspace` router: durable state, record CRUD, demo reset.

This module is the transport half of the workspace foundation; all storage and
validation lives in `workspace_store.py`. It deliberately does not touch
`api/app.py` — the lead integrates it with one `app.include_router(...)` call
(the snippet is in the module docstring of `router`), which is what keeps every
other agent's work off this file.

Routes (all under `/api/workspace`):

    GET    /state?mode=live|demo          -> WorkspaceState
    GET    /records/{collection}?mode=    -> {mode, collection, records}
    GET    /records/{collection}/{id}     -> {mode, collection, record}
    PUT    /records/{collection}/{id}     -> saved record
    PATCH  /records/{collection}/{id}     -> merged, saved record
    DELETE /records/{collection}/{id}     -> {ok, mode, collection, id}
    POST   /demo/reset                    -> demo WorkspaceState
    GET    /health                        -> counts per collection per mode

Errors are JSON `{"detail": ...}` like the rest of the service: 422 for a bad
mode/collection/payload, 404 for a missing record.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from . import workspace_store as ws

__all__ = ["router"]


router = APIRouter(prefix="/api/workspace", tags=["workspace"])


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _mode(mode: str | None) -> str:
    try:
        return ws.check_mode(mode)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _collection(collection: str) -> str:
    try:
        return ws.check_collection(collection)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _id(record_id: str) -> str:
    try:
        return ws.check_id(record_id)
    except ws.WorkspaceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _record(collection: str, record_id: str, body: Any) -> dict:
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="request body must be a JSON object")
    body = dict(body)
    body["id"] = record_id
    return body


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _not_found(collection: str, record_id: str, mode: str) -> HTTPException:
    return HTTPException(status_code=404,
                         detail=f"{collection}/{record_id} does not exist in {mode}")


# --------------------------------------------------------------------------- #
# state
# --------------------------------------------------------------------------- #

@router.get("/state")
def state(mode: str = "live") -> dict:
    """The whole workspace for one mode.

    `demo` seeds itself on first use, which writes only to the demo namespace.
    `live` merges the saved MLS listings the legacy tables already hold; a
    stored workspace record with the same id always wins, so a local edit is
    never overwritten by the import.
    """
    mode = _mode(mode)
    try:
        if mode == "demo":
            return ws.ensure_demo_seeded()
        return ws.get_state(mode)
    except ws.WorkspaceError as exc:
        raise _bad_request(exc) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"workspace storage failed: {exc}") from exc


# --------------------------------------------------------------------------- #
# demo
# --------------------------------------------------------------------------- #

@router.post("/demo/reset")
def demo_reset(mode: str | None = None) -> dict:
    """Reset the demo namespace only. `mode` is accepted and must be `demo`.

    The shared contract's path carries no query string, but a client that
    appends one (the wrapper appends mode automatically) should not get a 422:
    dropping mode-specific data is exactly what this route does, and `live` is
    refused rather than silently accepted.
    """
    if mode is not None and mode != "demo":
        raise HTTPException(status_code=422,
                            detail="demo/reset only accepts mode=demo; live data is never reset")
    try:
        return ws.reset_demo()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"workspace storage failed: {exc}") from exc


# --------------------------------------------------------------------------- #
# records
# --------------------------------------------------------------------------- #

@router.get("/records/{collection}")
def records(collection: str, mode: str = "live") -> dict:
    mode = _mode(mode)
    collection = _collection(collection)
    try:
        return {"mode": mode, "collection": collection,
                "records": ws.list_records(mode, collection)}
    except ws.WorkspaceError as exc:
        raise _bad_request(exc) from exc


@router.get("/records/{collection}/{record_id}")
def record(collection: str, record_id: str, mode: str = "live") -> dict:
    mode = _mode(mode)
    collection = _collection(collection)
    record_id = _id(record_id)
    try:
        found = ws.get_record(mode, collection, record_id)
    except ws.WorkspaceError as exc:
        raise _bad_request(exc) from exc
    if found is None:
        raise _not_found(collection, record_id, mode)
    return {"mode": mode, "collection": collection, "record": found}


@router.put("/records/{collection}/{record_id}")
def put_record(collection: str, record_id: str, mode: str = "live",
               body: Any = Body(default=None)) -> dict:
    """Insert or replace one record and return it. The path id wins over a body id."""
    mode = _mode(mode)
    collection = _collection(collection)
    record_id = _id(record_id)
    payload = _record(collection, record_id, body)
    try:
        return ws.save_record(mode, collection, payload)
    except ws.WorkspaceValidationError as exc:
        raise _bad_request(exc) from exc


@router.patch("/records/{collection}/{record_id}")
def patch(collection: str, record_id: str, mode: str = "live",
          body: Any = Body(default=None)) -> dict:
    """Merge fields into an existing record and return it. 404 when absent."""
    mode = _mode(mode)
    collection = _collection(collection)
    record_id = _id(record_id)
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="request body must be a JSON object")
    if "id" in body and body["id"] != record_id:
        raise HTTPException(status_code=422, detail="a patch cannot change the record id")
    try:
        return ws.patch_record(mode, collection, record_id, body)
    except ws.WorkspaceNotFound as exc:
        raise _not_found(collection, record_id, mode) from exc
    except ws.WorkspaceValidationError as exc:
        raise _bad_request(exc) from exc


@router.delete("/records/{collection}/{record_id}")
def delete(collection: str, record_id: str, mode: str = "live") -> dict:
    mode = _mode(mode)
    collection = _collection(collection)
    record_id = _id(record_id)
    try:
        ws.delete_record(mode, collection, record_id)
    except ws.WorkspaceNotFound as exc:
        raise _not_found(collection, record_id, mode) from exc
    except ws.WorkspaceValidationError as exc:
        raise _bad_request(exc) from exc
    return {"ok": True, "mode": mode, "collection": collection, "id": record_id}


# --------------------------------------------------------------------------- #
# health
# --------------------------------------------------------------------------- #

@router.get("/health")
def health() -> dict:
    """Counts per collection per mode, plus whether the demo is seeded.

    Useful to the lead and QA as a one-line check that both namespaces exist and
    stayed separate.
    """
    counts = {
        mode: {collection: ws.count_records(mode, collection) for collection in ws.COLLECTIONS}
        for mode in ws.MODES
    }
    return {
        "ok": True,
        "modes": list(ws.MODES),
        "collections": list(ws.COLLECTIONS),
        "counts": counts,
        "demoSeeded": bool(ws.get_meta("demo", "demoSeeded")),
    }
