"""MCP client host for local research tools and operator-added servers."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.types import TextContent

from . import mcp_web


class ResearchToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class ResearchTool:
    name: str
    description: str
    input_schema: dict


def _extra_servers() -> list[tuple[str, object]]:
    """Optional trusted MCP servers from an operator-owned JSON configuration.

    Example:
      [{"name":"playwright","url":"http://playwright:3001/mcp"}]
      [{"name":"other","command":"program","args":["--stdio"]}]
    """
    raw = os.environ.get("AMS_MCP_SERVERS", "").strip()
    if not raw:
        return []
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ResearchToolError(f"AMS_MCP_SERVERS is not valid JSON: {exc}") from exc
    if not isinstance(entries, list):
        raise ResearchToolError("AMS_MCP_SERVERS must be a JSON array")
    servers: list[tuple[str, object]] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise ResearchToolError("every AMS_MCP_SERVERS entry needs a name")
        name = entry["name"].strip()
        if isinstance(entry.get("url"), str):
            servers.append((name, entry["url"]))
            continue
        command = entry.get("command")
        args = entry.get("args", [])
        if not isinstance(command, str) or not isinstance(args, list):
            raise ResearchToolError(f"MCP server {name!r} needs url or command/args")
        env = entry.get("env") if isinstance(entry.get("env"), dict) else None
        servers.append((name, StdioServerParameters(command=command, args=args, env=env)))
    return servers


class MCPToolbox:
    """One research session across the API's search and page-fetch tools."""

    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self._clients: dict[str, Client] = {}
        self._routes: dict[str, tuple[Client, str]] = {}
        self._schemas: dict[str, ResearchTool] = {}

    async def __aenter__(self) -> "MCPToolbox":
        servers: list[tuple[str, object]] = [
            ("search", mcp_web.mcp),
            (
                "fetch",
                StdioServerParameters(
                    command=sys.executable,
                    args=["-m", "mcp_server_fetch", "--no-readability-js"],
                ),
            ),
            *_extra_servers(),
        ]
        try:
            for namespace, server in servers:
                if not namespace or "." in namespace or namespace in self._clients:
                    raise ResearchToolError(f"invalid or duplicate MCP namespace {namespace!r}")
                client = await self._stack.enter_async_context(Client(server))
                self._clients[namespace] = client
                listing = await client.list_tools()
                for tool in listing.tools:
                    public_name = f"{namespace}.{tool.name}"
                    self._routes[public_name] = (client, tool.name)
                    self._schemas[public_name] = ResearchTool(
                        name=public_name,
                        description=tool.description or "",
                        input_schema=tool.input_schema,
                    )
        except BaseException:
            await self._stack.aclose()
            raise
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._stack.aclose()

    def tools(self) -> list[ResearchTool]:
        return list(self._schemas.values())

    async def call(self, name: str, arguments: dict[str, Any]) -> dict:
        route = self._routes.get(name)
        if route is None:
            raise ResearchToolError(f"unknown MCP tool {name!r}")
        client, internal_name = route
        result = await client.call_tool(internal_name, arguments)
        text = "\n".join(
            block.text for block in result.content if isinstance(block, TextContent)
        )
        if result.is_error:
            raise ResearchToolError(text or f"MCP tool {name} failed")
        return {
            "structured": result.structured_content,
            "text": text,
        }


async def search_web(query: str, limit: int = 10) -> list[dict]:
    """Small adapter used by the existing agent-presence discovery path."""
    async with MCPToolbox() as toolbox:
        result = await toolbox.call("search.web_search", {"query": query, "limit": limit})
    structured = result.get("structured")
    if not isinstance(structured, dict):
        try:
            structured = json.loads(result.get("text") or "{}")
        except json.JSONDecodeError:
            structured = None
    rows = structured.get("results") if isinstance(structured, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def search_web_sync(query: str, limit: int = 10) -> list[dict]:
    return asyncio.run(search_web(query, limit))
