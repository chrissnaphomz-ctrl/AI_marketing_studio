"""MCP web search that merges SearXNG and hosted Monid results."""

from __future__ import annotations

import concurrent.futures
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Annotated, Literal

from mcp.server import MCPServer
from pydantic import Field

from . import config, monid


mcp = MCPServer(
    "ai-marketing-studio-web-research",
    instructions=(
        "Search the public web through the configured research provider. "
        "Use returned URLs with the fetch MCP tool before making factual claims."
    ),
)


def _monid_search(query: str, limit: int) -> dict:
    payload = monid.run("context.dev", "/web/search", {
        "body": {"query": query, "numResults": limit, "country": "us"},
    })
    raw = payload.get("results") if isinstance(payload, dict) else None
    results = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        results.append({
            "title": str(item.get("title") or "").strip(),
            "url": item["url"],
            "snippet": str(item.get("description") or item.get("snippet") or "").strip(),
            "engines": ["context.dev"],
            "publishedAt": item.get("publishedAt"),
            "score": item.get("score"),
        })
        if len(results) >= limit:
            break
    return {"query": query, "results": results, "unresponsiveEngines": []}


def _searxng_search(query: str, limit: int, category: str,
                    time_range: str | None) -> dict:
    if not config.SEARXNG_URL:
        raise RuntimeError("SearXNG is not configured")
    params = {
        "q": query,
        "format": "json",
        "categories": category,
        "language": "en",
        "safesearch": "1",
    }
    if time_range:
        params["time_range"] = time_range
    url = f"{config.SEARXNG_URL}/search?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": config.BROWSER_UA,
            "X-Forwarded-For": "127.0.0.1",
            "X-Real-IP": "127.0.0.1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=config.RESEARCH_TIMEOUT_S) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"SearXNG HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            f"SearXNG is unavailable at {config.SEARXNG_URL}: "
            f"{getattr(exc, 'reason', exc)}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("SearXNG returned non-JSON; enable json in search.formats") from exc

    raw = payload.get("results") if isinstance(payload, dict) else None
    results: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        engines = item.get("engines") or item.get("engine") or []
        if isinstance(engines, str):
            engines = [engines]
        results.append({
            "title": str(item.get("title") or "").strip(),
            "url": item["url"],
            "snippet": str(item.get("content") or "").strip(),
            "engines": [str(value) for value in engines if value],
            "publishedAt": item.get("publishedDate"),
            "score": item.get("score"),
        })
        if len(results) >= limit:
            break
    return {
        "query": query,
        "results": results,
        "unresponsiveEngines": payload.get("unresponsive_engines", [])
        if isinstance(payload, dict) else [],
    }


def _merge_provider_results(query: str, payloads: list[dict], limit: int) -> dict:
    """Merge both indexes by URL while preserving every provider attribution."""
    merged: list[dict] = []
    by_url: dict[str, dict] = {}
    unresponsive: list[object] = []
    for payload in payloads:
        for engine in payload.get("unresponsiveEngines") or []:
            if engine not in unresponsive:
                unresponsive.append(engine)
        for item in payload.get("results") or []:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            key = item["url"].rstrip("/").lower()
            existing = by_url.get(key)
            if existing is None:
                existing = dict(item)
                existing["engines"] = list(dict.fromkeys(item.get("engines") or []))
                by_url[key] = existing
                merged.append(existing)
                continue
            existing["engines"] = list(dict.fromkeys([
                *(existing.get("engines") or []),
                *(item.get("engines") or []),
            ]))
            for field in ("title", "snippet"):
                value = item.get(field)
                if isinstance(value, str) and len(value) > len(existing.get(field) or ""):
                    existing[field] = value
    return {
        "query": query,
        "results": merged[:limit],
        "unresponsiveEngines": unresponsive,
    }


@mcp.tool()
def web_search(
    query: Annotated[str, Field(min_length=2, max_length=500)],
    limit: Annotated[int, Field(ge=1, le=20)] = 8,
    category: Literal["general", "news", "science", "it"] = "general",
    time_range: Literal["day", "month", "year"] | None = None,
) -> dict:
    """Run SearXNG and Monid together, then merge their independent results."""
    providers = [("monid", lambda: _monid_search(query, limit))]
    if config.SEARXNG_URL:
        providers.append((
            "searxng",
            lambda: _searxng_search(query, limit, category, time_range),
        ))
    payloads: list[dict] = []
    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = [(name, pool.submit(run)) for name, run in providers]
        for name, future in futures:
            try:
                payloads.append(future.result())
            except Exception as exc:  # noqa: BLE001 - the other index may answer
                errors.append(f"{name}: {exc}")
    if payloads:
        return _merge_provider_results(query, payloads, limit)
    raise RuntimeError("web search is unavailable: " + "; ".join(errors))


if __name__ == "__main__":
    mcp.run()
