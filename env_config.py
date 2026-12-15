#!/usr/bin/env python3
"""Shared credential lookup for the project scripts.

Precedence, highest first:

  1. the process environment
  2. `.env` next to the calling script
  3. `image_test/.env`
  4. the repo-root `.env`

Standard library only. No credentials are stored in this file; values are read
from the locations above and never printed by this module.

Usage from a script:

    sys.path.insert(0, str(PROJECT))       # repo root
    from env_config import load_key
    key = load_key("REAPI_KEY", Path(__file__).resolve().parent)
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
IMAGE_TEST_DIR = REPO_ROOT / "image_test"


def env_files(script_dir: Path) -> list[Path]:
    """Candidate `.env` paths, highest precedence first, de-duplicated."""
    candidates = [
        Path(script_dir) / ".env",
        IMAGE_TEST_DIR / ".env",
        REPO_ROOT / ".env",
    ]
    ordered: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return ordered


def parse_env_file(path: Path) -> dict[str, str]:
    """Read simple `KEY=value` lines. Unreadable files yield an empty mapping."""
    try:
        text = Path(path).read_text()
    except OSError:
        return {}

    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name and value:
            values[name] = value
    return values


def load_key(var: str, script_dir: Path, hint: str | None = None) -> str:
    """Return the credential named by `var`, or exit listing the paths searched."""
    from_environment = os.environ.get(var)
    if from_environment:
        return from_environment.strip()

    searched = env_files(script_dir)
    for path in searched:
        value = parse_env_file(path).get(var)
        if value:
            return value

    message = f"[fatal] {var} is not set in the environment or in any .env file:"
    for path in searched:
        message += f"\n  {path}"
    if hint:
        message += f"\n{hint}"
    raise SystemExit(message)


def describe_sources(script_dir: Path) -> str:
    """Human-readable precedence list, for startup banners."""
    parts = ["the process environment"] + [str(p) for p in env_files(script_dir)]
    return " > ".join(parts)
