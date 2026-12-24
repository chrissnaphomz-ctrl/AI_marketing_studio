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

# Sandbox routes exist to try the skill pipeline without touching the shipped campaign
# flow. Off unless asked for: a route that writes a whole campaign on a POST is not
# something the running app should expose by accident.
SANDBOX = os.environ.get("AMS_SANDBOX", "").strip().lower() in {"1", "true", "yes", "on"}

# Reuse the repo's existing .env lookup so credentials have one precedence rule.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from env_config import load_key  # noqa: E402


class MissingKey(RuntimeError):
    """A credential that was never provisioned.

    `env_config.load_key` raises `SystemExit`, which is right for a script whose
    next act is to die and wrong for a running service: `SystemExit` is not an
    `Exception`, so it slips through every `except Exception` in the job
    runners and kills the thread with the job still marked `running` — the UI
    then polls a job that will never finish. Converting it here means one
    missing variable degrades to a reported error everywhere.
    """


def _key(var: str) -> str:
    try:
        return load_key(var, REPO_ROOT)
    except SystemExit as exc:
        raise MissingKey(str(exc)) from None


MLS_API_BASE = "https://api.realestateapi.com"
MLS_KEY_VAR = "REAPI_KEY"
CDN_TOKEN_VAR = "REALESTATE_IMAGE_TOKEN"

# The OpenAI-compatible gateway that serves both the text models and gpt-image-2.
GATEWAY_BASE = os.environ.get("AMS_GATEWAY_BASE", "https://api.freeaiapikey.com/v1")
GATEWAY_KEY_VAR = "API_TEST_KEY"

# Monid, the paid agent/vendor API. Base URL has a default and is not a secret.
MONID_BASE_DEFAULT = "https://api.monid.ai"
MONID_KEY_VAR = "MONID_API_KEY"
MONID_TIMEOUT_S = int(os.environ.get("AMS_AGENT_TIMEOUT", "180"))

# Search stack. Docker Compose supplies SearXNG locally and the Render Blueprint
# supplies it in production; the API runs it alongside Monid.
_searxng_address = os.environ.get("SEARXNG_URL", "").strip()
if _searxng_address and "://" not in _searxng_address:
    _searxng_scheme = "https" if _searxng_address.endswith(".onrender.com") else "http"
    _searxng_address = f"{_searxng_scheme}://{_searxng_address}"
SEARXNG_URL = _searxng_address.rstrip("/") or None
RESEARCH_TIMEOUT_S = max(5, int(os.environ.get("AMS_RESEARCH_TIMEOUT", "75")))
# Still the model the cited writers use (marketing, dossier, campaign planning).
RESEARCH_MODEL = os.environ.get("AMS_RESEARCH_MODEL", "anthropic/claude-sonnet-5.5")

# Cheapest text model enabled on this key. Only three of the 14 listed models
# answer 200 for this organization: claude-sonnet-5.5, claude-opus-5.5,
# gpt-6.1-sol, gpt-6.2-sol. gpt-6.1-sol is the fastest and token-lightest.
TEXT_MODEL = os.environ.get("AMS_TEXT_MODEL", "openai/gpt-6.1-sol")
IMAGE_MODEL = os.environ.get("AMS_IMAGE_MODEL", "gpt-image-2")

# Photo editing takes 80-310 s per image on this gateway; a blocking HTTP call
# would tie up the event loop, so edits run as background jobs.
IMAGE_TIMEOUT_S = int(os.environ.get("AMS_IMAGE_TIMEOUT", "600"))
TEXT_TIMEOUT_S = int(os.environ.get("AMS_TEXT_TIMEOUT", "120"))
# Campaign stages send longer prompts and several day requests can queue at the gateway.
CAMPAIGN_TEXT_TIMEOUT_S = int(os.environ.get("AMS_CAMPAIGN_TEXT_TIMEOUT", str(max(300, TEXT_TIMEOUT_S))))
# Measured 2026-12-23: three at a time returns each visual in ~45 s; six at a time
# returned two in half a minute and then ~285 s per piece, because the gateway serialises
# image work past a narrow width. More workers do not shorten artwork here -- fewer
# pieces do. Keep three unless a measurement against the live gateway says otherwise.
CAMPAIGN_IMAGE_WORKERS = max(1, min(4, int(os.environ.get("AMS_CAMPAIGN_IMAGE_WORKERS", "3"))))
# One model call writes one day of the plan, and the days are independent, so the week
# takes as many rounds as seven calls need at this width: seven is one round where five
# was two. Every day retries on its own, so a rejected call costs that day, not the run.
CAMPAIGN_DAY_WORKERS = max(1, min(7, int(os.environ.get("AMS_CAMPAIGN_DAY_WORKERS", "7"))))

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
    return _key(MLS_KEY_VAR)


def cdn_token() -> str:
    return _key(CDN_TOKEN_VAR)


def gateway_key() -> str:
    return _key(GATEWAY_KEY_VAR)


def monid_base() -> str:
    return os.environ.get("MONID_BASE_URL", MONID_BASE_DEFAULT)


def monid_key() -> str:
    return _key(MONID_KEY_VAR)


def paid_log_dir() -> Path:
    """Where every paid Monid call's request and output is written.

    Deliberately under DATA_DIR so it is gitignored already, and deliberately
    best-effort: the caller wraps the write so a full disk cannot break a call.
    """
    path = Path(os.environ.get("AMS_PAID_LOG_DIR", DATA_DIR / "paid-calls"))
    return path
