"""Configuration for the AI Marketing Studio API.

Everything the service needs from the outside world is resolved here: paths,
gateway credentials, model ids. Nothing else in the package reads env vars.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent
REPO_ROOT = API_DIR.parent
DATA_DIR = Path(os.environ.get("AMS_DATA_DIR", REPO_ROOT / "data")).resolve()
LISTINGS_DIR = DATA_DIR / "listings"
DB_PATH = Path(os.environ.get("AMS_DB_PATH", DATA_DIR / "app.db"))

# Reuse the repo's existing .env lookup so credentials have one precedence rule.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from env_config import load_key  # noqa: E402

MLS_API_BASE = "https://api.realestateapi.com"
MLS_KEY_VAR = "REAPI_KEY"
CDN_TOKEN_VAR = "REALESTATE_IMAGE_TOKEN"

# The OpenAI-compatible gateway that serves both the text models and gpt-image-2.
GATEWAY_BASE = os.environ.get("AMS_GATEWAY_BASE", "https://api.freeaiapikey.com/v1")
GATEWAY_KEY_VAR = "API_TEST_KEY"

# Cheapest text model enabled on this key. Only three of the 14 listed models
# answer 200 for this organization: claude-sonnet-5.5, claude-opus-5.5,
# gpt-6.1-sol, gpt-6.2-sol. gpt-6.1-sol is the fastest and token-lightest.
TEXT_MODEL = os.environ.get("AMS_TEXT_MODEL", "openai/gpt-6.1-sol")
IMAGE_MODEL = os.environ.get("AMS_IMAGE_MODEL", "gpt-image-2")

# Photo editing takes 80-310 s per image on this gateway; a blocking HTTP call
# would tie up the event loop, so edits run as background jobs.
IMAGE_TIMEOUT_S = int(os.environ.get("AMS_IMAGE_TIMEOUT", "600"))
TEXT_TIMEOUT_S = int(os.environ.get("AMS_TEXT_TIMEOUT", "120"))

DEFAULT_MAX_PHOTOS = int(os.environ.get("AMS_MAX_PHOTOS", "20"))

# imagecdn.realty.dev sits behind Cloudflare bot management and rejects anything
# that does not look like a browser, even with a valid Bearer token.
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def mls_key() -> str:
    return load_key(MLS_KEY_VAR, REPO_ROOT)


def cdn_token() -> str:
    return load_key(CDN_TOKEN_VAR, REPO_ROOT)


def gateway_key() -> str:
    return load_key(GATEWAY_KEY_VAR, REPO_ROOT)
