"""Local, keyless MCP tools backed by a self-hosted SearXNG instance."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Annotated, Literal

from mcp.server import MCPServer
from pydantic import Field

from . import config


mcp = MCPServer(
    "ai-marketing-studio-web-research",
    instructions=(
        "Search the public web through the operator's self-hosted SearXNG. "
        "Use returned URLs with the fetch MCP tool before making factual claims."
    ),
)


@mcp.tool()
def web_search(
    query: Annotated[str, Field(min_length=2, max_length=500)],
    limit: Annotated[int, Field(ge=1, le=20)] = 8,
    category: Literal["general", "news", "science", "it"] = "general",
    time_range: Literal["day", "month", "year"] | None = None,
) -> dict:
    """Search the web. Refine the query and search again when results conflict."""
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


if __name__ == "__main__":
    mcp.run()
