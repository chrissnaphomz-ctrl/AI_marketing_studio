"""Real-estate agent online presence, resolved through Monid.

A port of leadscan-re's ``src/lib/social.ts`` plus the website-search half of
``maps.ts`` and the domain rules of ``seo.ts``. Dropped from the reference, on
purpose: Google Maps, PageSpeed and Ahrefs. Each needs one more credential and
real spend for a signal that does not change the marketing output, and each can
be added later without touching this module's shape.

Three things here are load-bearing, and all three were learned the hard way in
the reference repo:

* ``None`` means "not checked"; ``0`` means "checked and genuinely zero", and
  the two are never collapsed. The reference's own comment: collapsing them
  "is how a blocked scraper becomes 'they have no social presence' in a rep's
  script." Every field we could not verify is ``None`` *and* carries an entry
  in ``failures`` (the call threw) or ``notes`` (why it is empty, in words a
  rep can read).
* The order is fixed. The agent's website is searched first because a link on
  that page is the strongest free source of an Instagram/TikTok handle. When a
  site blocks direct reads, the search result can still establish the website;
  it just cannot supply social links.
* Search results are attributed from corroborating evidence, not a single hard
  phone-number gate. An exact full-name match plus a name-bearing handle and
  real-estate, brokerage or city context is enough; a matching phone remains
  decisive when a snippet happens to carry it. A handle scraped off a page
  still survives only if it names the agent.
* "Their website" requires identity evidence. Search results must carry the
  exact name plus professional, brokerage or location context; article and
  directory shapes are dropped. Direct page reads are still attempted for
  social links, but bot protection no longer erases a verified result URL.

Everything is synchronous and stdlib-only: ``urllib.request`` speaks to Monid
(through the sibling ``monid`` module) and to the agent's own site. ``api/``
has no asyncio, so the paid pulls run on a small thread pool instead.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import math
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import config
from . import monid
from . import research_mcp


class SocialError(RuntimeError):
    """A presence lookup could not be completed as asked.

    Never raised for "the agent has no account": an empty result is data, this
    is the case where the question itself could not be put to the world.
    """


# --------------------------------------------------------------------------- #
# constants
# --------------------------------------------------------------------------- #

# Brokerage, franchise and directory domains. Ported from the reference's
# ``seo.ts``. An agent's profile page on one of these carries the platform's
# traffic, not theirs, so it is not "their website" and its SEO is not theirs
# either. This list is inherently incomplete — a scan in a new market meets a
# new local brokerage every time — which is why the URL-shape rule
# (``AGENT_PROFILE_SEGMENTS``) and the host-shape rule (``_is_association_host``)
# exist alongside it.
#
# Two additions to the reference's list, both from live runs:
#   * State/local REALTOR associations and MLS member directories (the block
#     below the main set). ``har.com`` — the Houston Association of Realtors
#     member directory — was returned as "Kristie Bryant's website", and the
#     page's own links handed us ``@harmembers`` (29,482 followers) and
#     ``HARFans`` (58,924) as *hers*. The association's audience on an
#     individual agent's report is the exact failure this module exists to stop.
#   * People-data brokers (``zoominfo.com`` and friends), which publish a
#     profile *about* the agent that links the broker's own social accounts.
BLOCKED_DOMAINS: set[str] = {
    "kw.com", "kwrealty.com", "remax.com", "compass.com", "coldwellbanker.com",
    "cbrealty.com", "sothebysrealty.com", "berkshirehathaway.com",
    "realtyonegroup.com", "exprealty.net", "exprealty.com", "home.smart.com",
    "realtrac.com", "ziprealty.com", "movoto.com", "redfin.com", "zillow.com",
    "realtor.com", "loopnet.com", "trulia.com", "homes.com", "homesnap.com",
    "homelight.com", "nextdoor.com", "ratemyagent.com", "listwithclever.com",
    "agentpronto.com", "yelp.com", "facebook.com", "linkedin.com",
    "instagram.com", "tiktok.com", "youtube.com", "youtu.be",
    "twitter.com", "x.com", "threads.net", "pinterest.com",
    "linktr.ee", "bio.site", "crexi.com", "costar.com", "showcase.com",
    "biggerpockets.com", "commercialsearch.com", "ten-x.com", "apartments.com",
    "mlslistings.com", "idxbroker.com", "zeemaps.com", "point2homes.com",
    "century21.com", "homesandland.com", "totalcommercial.com", "traded.co",
    # REALTOR associations and MLS member directories, named explicitly. The
    # host rule below generalises; these are the ones met so far.
    "har.com", "abor.com", "actris.com", "ntreis.net", "mred.com",
    "brightmls.com", "crmls.org", "onekeymls.com", "nwmls.com", "flexmls.com",
    "realtor.org", "nar.realtor",
    # People-data brokers: a page about the agent on somebody else's site.
    "zoominfo.com", "rocketreach.co", "spokeo.com", "apollo.io",
    # Encyclopedias and social aggregators: an entry about the agent, whose
    # outbound links belong to nobody in particular.
    "wikipedia.org", "fandom.com", "muckrack.com", "aboutme.com",
}

# Path segments that mean "a roster entry on somebody else's site". The domain
# list can only hold brokerages we have already met; the URL *shape* generalises:
# a personal site puts the agent at the root, a brokerage puts them at
# /agents/jane-doe. Ported from ``seo.ts`` with the production cases it records.
AGENT_PROFILE_SEGMENTS: set[str] = {
    "agent", "agents", "our-agents", "find-an-agent", "find-agent",
    "agent-search", "agentsearch", "team", "our-team", "meet-the-team", "realtors", "realtor",
    "associates", "profile", "profiles", "staff", "roster", "people", "bio",
    "bios", "sales-associates", "our-people", "directory",
    "broker", "brokers", "real-estate-agent", "real-estate-agents",
    "realestateagent", "agent-profile", "member", "members", "listing-agent",
    "agent-detail", "agent-details", "agent-bio",
}

# Instagram path segments that are site furniture, not accounts. A footer's
# "instagram.com/p/<id>" post link or an "explore" link would otherwise be
# read as a handle, and we would pay a profile scrape on a name that cannot
# exist — and show a rep a handle that is not anybody's.
_IG_RESERVED: set[str] = {
    "p", "reel", "reels", "explore", "tv", "stories", "accounts", "direct",
    "about", "legal", "privacy", "developer", "directory",
}

# A path segment that starts with a roster word and then continues with
# something that is not a lowercase letter: ``agent_BOALklb``,
# ``agent-detail-6259``, ``agents/jane-doe`` handled by the exact match. Built
# from the same words so the two rules cannot drift apart.
_PROFILE_SEGMENT_PREFIX = re.compile(
    r"^(?:" + "|".join(sorted(map(re.escape, AGENT_PROFILE_SEGMENTS), key=len, reverse=True))
    + r")(?![a-z])"
)

# Path shapes that mean "an article *about* somebody", not "somebody's site".
# A search for an agent's name matches press coverage at least as eagerly as it
# matches the agent, and press coverage carries the *publication's* social
# accounts. Measured 2026-12-15 on a control identity: an Architectural Digest
# story ("Martha Stewart's Homes: From the Hamptons to…") was accepted as
# "their website" with ``websiteKind: "personal"``, so the name guard that only
# runs for a ``profile`` page never ran, and the magazine's TikTok
# (``admiddleeast``, 79,234 followers) and Facebook (``ADMiddleEast``, 11,227)
# were reported as hers. A personal domain puts the agent at the root or a
# roster path; a newsroom puts them under /story/, /article/, /news/ or behind
# a dated slug.
_ARTICLE_SEGMENTS: set[str] = {
    "story", "stories", "article", "articles", "news", "press", "magazine",
    "features", "feature", "insider", "trends", "celebrity", "entertainment",
}

# A path carrying a run of five or more digits is a CMS article id, a listing
# record or a street address, not a personal site:
# ``/846262/all-the-homes…``, ``/…/a61775325/martha-stewart-homes…``,
# ``/12345-main-st``. A phone number lives in a query string, never the path,
# so a real agent's own page is untouched. Where this guesses wrong it drops
# one candidate and the next one is tried, which is the direction this module
# is built to fail in.
_ARTICLE_ID = re.compile(r"\d{5,}")


def _looks_like_article(path: str) -> bool:
    """True for a publisher's story about the agent, not the agent's own site."""
    segments = [segment.lower() for segment in path.split("/") if segment]
    if any(segment in _ARTICLE_SEGMENTS for segment in segments):
        return True
    return bool(_ARTICLE_ID.search(path.lower()))


def _has_profile_segment(path: str) -> bool:
    segments = [segment.lower() for segment in path.split("/") if segment]
    return any(
        segment in AGENT_PROFILE_SEGMENTS or _PROFILE_SEGMENT_PREFIX.search(segment)
        for segment in segments
    )

# Redirects followed by hand so every hop goes back through the SSRF guard.
_MAX_REDIRECTS = 5

# A scraped third-party URL is not something we can trust to answer promptly.
# 15 s matches the reference's own bound.
_FETCH_TIMEOUT_S = 15

# An agent's home page is a few hundred KB. Reading a stream without a cap is
# how one hostile (or merely huge) page turns into a memory incident.
_MAX_HTML_BYTES = 2_000_000

# Website candidates tried in rank order before the site read is given up. Two
# is enough for the observed case (the top hit had a broken cert, the next one
# read fine) and small enough that a string of dead hosts cannot make a run
# slow: every attempt is bounded by _FETCH_TIMEOUT_S and costs nothing.
_WEBSITE_CANDIDATES = 3

# Paid profile pulls in flight at once. The reference lowered its own cap
# (``src/lib/scan.ts:21``, ENRICH_CONCURRENCY) to 3 after transient Monid 503s
# under load: a moderate cap trades wall-clock for not tripping rate limits on
# every run, and a burned run costs money.
_MAX_IN_FLIGHT = 3

_POSTS_WINDOW_DAYS = 30

# A search found accounts under this name but none carried the agent's number,
# and none accumulated enough identity evidence to attribute. Saying "Not
# found" here would tell a rep the agent has no account when several of that
# name plainly exist.
_UNCONFIRMED_NOTE = (
    "Not confirmed — same-named accounts exist but none matches enough of this "
    "agent's identity to attribute safely"
)

_REAL_ESTATE_TERMS = (
    "realtor", "real estate", "realty", "broker", "property", "properties",
    "homes", "listing agent", "buyers agent", "seller agent",
)

# A broken wallet fails every source at once and the fix is billing, not code,
# so it is worth saying so in the reason instead of repeating five timeouts.
_FUNDS_ERRORS: tuple[type[BaseException], ...] = tuple(
    candidate for candidate in (getattr(monid, "MonidFundsError", None),)
    if isinstance(candidate, type)
)

_BLOCKED_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "0.0.0.0/8",       # "this network" — 0.0.0.0 and friends
    "10.0.0.0/8",      # private
    "100.64.0.0/10",   # CGNAT
    "127.0.0.0/8",     # loopback
    "169.254.0.0/16",  # link-local
    "172.16.0.0/12",   # private
    "192.168.0.0/16",  # private
    "::/128",          # unspecified
    "::1/128",         # loopback
    "fc00::/7",        # IPv6 unique local
    "fe80::/10",       # IPv6 link-local
))


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

def _norm(value: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace. The reference's ``norm``."""
    cleaned = re.sub(r"[^a-z0-9 ]", " ", value.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _digits(value: object) -> str:
    """The last 10 digits of ``value`` — a US phone number, normalised.

    Trailing ten are taken rather than leading because the same number arrives
    as "512-555-1234", "(512) 555-1234" and "+1 512 555 1234"; dropping the
    country code is the whole point. Anything shorter than ten digits comes
    back as-is, so a caller can test ``len(...) == 10`` to mean "a real number".
    """
    if value is None:
        return ""
    return re.sub(r"\D", "", str(value))[-10:]


def _root_domain(host: str) -> str:
    """``www.Example.com`` -> ``example.com``. Two-level TLDs only, as in seo.ts."""
    cleaned = host.lower().removeprefix("www.")
    parts = cleaned.split(".")
    return cleaned if len(parts) <= 2 else ".".join(parts[-2:])


# Root-domain shapes that mean "a REALTOR association or an MLS", which no
# individual agent owns. ``BLOCKED_DOMAINS`` can only list the ones already met
# — har.com was met on 2026-12-15 and handed us the association's own Instagram
# and Facebook accounts — so the shape generalises where the list cannot:
# austinrealtors.org, northtexasrealtors.com, abor.com (Austin Board of
# REALTORS), caor.com, brightmls.com. False positives (a surname like "tabor"
# under bor) only skip a candidate website, which is the direction this module
# is built to fail in.
_ASSOCIATION_LABEL_SUFFIXES = ("aor", "bor", "mls", "realtor", "realtors")


def _is_association_host(host: str) -> bool:
    """True for a state/local REALTOR association or an MLS member directory."""
    root = _root_domain(host or "")
    labels = root.split(".")
    if not labels or not labels[0]:
        return False
    first = labels[0]
    if "realtor" in first:
        return True
    return len(first) >= 4 and first.endswith(_ASSOCIATION_LABEL_SUFFIXES)


def _as_int(value: object) -> int | None:
    """A count from a vendor payload, or None when the field is absent or mangled."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    return None


def _reason(exc: Exception) -> str:
    """One line a rep (or the next debugger) can act on, from any vendor throw."""
    if _FUNDS_ERRORS and isinstance(exc, _FUNDS_ERRORS):
        return "Monid wallet is out of funds — top up; nothing was scraped"
    text = str(exc).strip()
    return text or exc.__class__.__name__


def _epoch_ms(value: object) -> int | None:
    """Epoch milliseconds from an ISO-8601 string or an epoch s/ms number.

    Mirrors the reference's ``ts()``: the scraper has answered with epoch
    seconds, epoch milliseconds and ISO strings across payload versions, and a
    silent null here is what made the posting rate read null for a whole class
    of accounts.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value <= 1e9:
            return None
        return int(value if value >= 1e12 else value * 1000)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.timestamp() * 1000)
        try:
            number = float(text)
        except ValueError:
            return None
        if math.isfinite(number) and number > 1e9:
            return int(number if number >= 1e12 else number * 1000)
    return None


def _iso(epoch_ms: int) -> str:
    """Epoch ms -> ``2026-10-07T20:28:00.000Z``, the shape the scraper emits."""
    stamp = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S") + f".{epoch_ms % 1000:03d}Z"


def _first_item(out: object) -> dict:
    """The first record of a vendor payload.

    Apify actors answer with a list of records and we take ``[0]``, exactly as
    the reference does. A bare dict is accepted too — one actor answers that way
    and reading it changes nothing for the list-shaped ones.
    """
    if isinstance(out, list):
        for item in out:
            if isinstance(item, dict):
                return item
        return {}
    return out if isinstance(out, dict) else {}


# --------------------------------------------------------------------------- #
# the SSRF guard and the direct fetch
# --------------------------------------------------------------------------- #

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow redirects inside urllib so each hop can be re-checked.

    ``urllib`` follows redirects transparently, which would let a public URL
    bounce to ``127.0.0.1`` after the guard has already approved the first hop.
    Returning ``None`` turns every 3xx into an ``HTTPError`` we read by hand.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _is_blocked_address(address: str) -> bool:
    if not address:
        return True
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return True
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        parsed = mapped
    return any(parsed in network for network in _BLOCKED_NETWORKS)


def _guard_url(url: str) -> None:
    """Refuse a URL that would make this server fetch something internal.

    The URL comes from a search result, so it is attacker-influenced: a page
    titled "Meg Alley" can point at ``http://169.254.169.254/`` (instance
    metadata) or at a host that resolves into the private network. Resolving
    the host now and refusing loopback, private, link-local, CGNAT and IPv6
    unique-local answers is the reference's guard, kept because it defends
    against a live vulnerability rather than a hypothetical one.

    Known gap, inherited with the port: the address is checked at request time,
    not pinned, so a DNS answer that changes between this check and the actual
    TCP connect (a rebinding race) is not caught. Closing that needs a custom
    connection that connects to the checked address only.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise SocialError(f"unparsable URL: {exc}") from exc
    if parsed.scheme not in ("http", "https"):
        raise SocialError(f"refusing a non-HTTP URL: {parsed.scheme or 'no scheme'}")
    host = parsed.hostname
    if not host:
        raise SocialError("refusing a URL with no host")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise SocialError(f"could not resolve {host}: {exc}") from exc
    if not infos:
        raise SocialError(f"could not resolve {host}")
    for info in infos:
        address = info[4][0]
        if _is_blocked_address(address):
            raise SocialError(
                f"refusing to fetch {host}: it resolves to the blocked address {address}"
            )


def _fetch_html(url: str) -> str:
    """GET a page and return its HTML, following redirects under the guard.

    No Monid call and no cost. A browser User-Agent is sent because realtor
    sites sit behind bot management that answers the default
    ``Python-urllib/x.y`` with a 403 (the same reason ``config.BROWSER_UA``
    exists for the photo CDN).
    """
    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        _guard_url(current)
        request = urllib.request.Request(current, headers={
            "User-Agent": config.BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        try:
            with opener.open(request, timeout=_FETCH_TIMEOUT_S) as response:
                return response.read(_MAX_HTML_BYTES).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            code = exc.code
            location = exc.headers.get("Location") if exc.headers else None
            exc.close()
            if 300 <= code < 400:
                if not location:
                    raise SocialError(f"website HTTP {code} without a Location") from exc
                current = urllib.parse.urljoin(current, location)
                continue
            raise SocialError(f"website HTTP {code}") from exc
        except urllib.error.URLError as exc:
            raise SocialError(f"website network error: {exc.reason}") from exc
    raise SocialError(f"website redirected more than {_MAX_REDIRECTS} times")


# --------------------------------------------------------------------------- #
# search
# --------------------------------------------------------------------------- #

def _monid_search_results(query: str) -> list[dict]:
    """One context.dev web search through Monid, normalized with provenance."""
    out = monid.run("context.dev", "/web/search", {
        "body": {"query": query, "numResults": 10, "country": "us"},
    })
    raw = out.get("results") if isinstance(out, dict) else None
    if not isinstance(raw, list):
        return []
    return [dict(item, _source="monid/context.dev") for item in raw if isinstance(item, dict)]


def _mcp_search_results(query: str) -> list[dict]:
    """Merged results from the MCP search providers."""
    try:
        raw = research_mcp.search_web_sync(query, 10)
    except Exception as exc:  # noqa: BLE001 — normalized for provider fallback
        raise SocialError(f"MCP web search failed: {exc}") from exc
    return [
        {
            "url": item.get("url"),
            "title": item.get("title"),
            "description": item.get("snippet") or "",
            "_source": "mcp/" + "+".join(item.get("engines") or ["research"]),
        }
        for item in raw
        if isinstance(item.get("url"), str)
    ]


def _merge_search_results(groups: list[list[dict]]) -> list[dict]:
    """Deduplicate providers/query variants by normalized URL, preserving rank."""
    merged: list[dict] = []
    by_url: dict[str, dict] = {}
    for group in groups:
        for item in group:
            url = item.get("url")
            if not isinstance(url, str) or not url:
                continue
            key = url.rstrip("/").lower()
            existing = by_url.get(key)
            if existing is None:
                copy = dict(item)
                copy["_sources"] = [str(item.get("_source") or "unknown")]
                by_url[key] = copy
                merged.append(copy)
                continue
            source = str(item.get("_source") or "unknown")
            if source not in existing["_sources"]:
                existing["_sources"].append(source)
            for field in ("title", "description"):
                value = item.get(field)
                current = existing.get(field)
                if isinstance(value, str) and len(value) > len(current or ""):
                    existing[field] = value
    return merged


def _search_results(query: str) -> list[dict]:
    """Search Monid and SearXNG in parallel through the MCP merger."""
    providers = [_mcp_search_results]
    groups: list[list[dict]] = []
    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = [
            (getattr(provider, "__name__", provider.__class__.__name__), pool.submit(provider, query))
            for provider in providers
        ]
        for name, future in futures:
            try:
                groups.append(future.result())
            except Exception as exc:  # noqa: BLE001 — the other index may answer
                errors.append(f"{name}: {_reason(exc)}")
    if groups:
        return _merge_search_results(groups)
    raise SocialError("all web-search providers failed: " + "; ".join(errors))


def _search_many(queries: list[str]) -> list[dict]:
    """Run a small set of identity query variants and merge their candidates."""
    unique = list(dict.fromkeys(query for query in queries if query.strip()))
    if not unique:
        return []
    groups: list[list[dict]] = []
    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(unique))) as pool:
        futures = [(query, pool.submit(_search_results, query)) for query in unique]
        for query, future in futures:
            try:
                groups.append(future.result())
            except Exception as exc:  # noqa: BLE001 — another query may answer
                errors.append(f"{query}: {_reason(exc)}")
    if groups:
        return _merge_search_results(groups)
    raise SocialError("all identity searches failed: " + "; ".join(errors))


def _has_phrase(text: str, phrase: str) -> bool:
    """A normalized whole-phrase match, so ``Ann Lee`` does not match Joann Lee."""
    needle = _norm(phrase)
    return bool(needle) and f" {needle} " in f" {_norm(text)} "


def _name_matches(text: str, name: str) -> bool:
    """Full-name tokens in order, allowing a middle name or quoted nickname."""
    wanted = _norm(name).split()
    words = _norm(text).split()
    if not wanted or not words:
        return False
    cursor = 0
    for token in wanted:
        try:
            cursor = words.index(token, cursor) + 1
        except ValueError:
            return False
    return True


def _result_matches_identity(result: dict, identity: dict,
                             handle: str | None = None) -> bool:
    """Whether a Monid search result carries enough evidence for this agent.

    Phone is decisive when present. Otherwise the result must name the exact
    person, carry real-estate/brokerage/location context, and — for a social
    result — use a handle that contains one of their name tokens. This accepts
    a result such as ``Todd Fernandes Realtor (@tfernandes19)`` without making
    a same-named personal account somebody's professional profile.
    """
    name = str(identity.get("name") or "").strip()
    if not name:
        return False
    title = result.get("title") if isinstance(result.get("title"), str) else ""
    description = (
        result.get("description")
        if isinstance(result.get("description"), str)
        else ""
    )
    combined = " ".join((title, description))

    phone = _digits(identity.get("phone"))
    if len(phone) == 10 and phone in _digits(combined):
        return True

    if not _name_matches(title, name):
        return False

    normalized = _norm(combined)
    professional = any(term in normalized for term in _REAL_ESTATE_TERMS)
    brokerage = str(identity.get("brokerage") or "").strip()
    brokerage_match = bool(brokerage) and _has_phrase(combined, brokerage)
    city = str(identity.get("city") or "").strip()
    city_match = bool(city) and _has_phrase(combined, city)
    if handle is not None:
        professional_handle = any(
            term in _norm(handle) for term in ("realtor", "realty", "realestate", "homes")
        )
        if not _handle_names_agent(handle, name) and not professional_handle:
            return False
    return professional or brokerage_match or city_match


def _website_search_results(identity: dict) -> list[dict]:
    """Identity-matched general results reused for website choice and references."""
    name = str(identity.get("name") or "").strip()
    brokerage = str(identity.get("brokerage") or "").strip() or None
    city = str(identity.get("city") or "").strip()
    state = str(identity.get("state") or "").strip()
    email = str(identity.get("email") or "").strip()
    queries = [
        f'"{name}" "{brokerage}" realtor' if brokerage else f'"{name}" realtor',
        " ".join(part for part in (f'"{name}"', city, state, "real estate") if part),
    ]
    if email:
        queries.append(f'"{email}" realtor')
    return [
        result for result in _search_many(queries)
        if _result_matches_identity(result, identity)
    ]


def _reference_kind(url: str) -> str:
    try:
        host = _root_domain(urllib.parse.urlsplit(url).hostname or "")
    except ValueError:
        return "web"
    social_kind = {
        "instagram.com": "instagram",
        "tiktok.com": "tiktok",
        "facebook.com": "facebook",
        "linkedin.com": "linkedin",
        "youtube.com": "youtube",
        "youtu.be": "youtube",
    }.get(host)
    if social_kind:
        return social_kind
    return "profile" if host in BLOCKED_DOMAINS or _looks_like_agent_profile(url) else "website"


def _web_references(results: list[dict], limit: int = 10) -> list[dict]:
    references: list[dict] = []
    seen: set[str] = set()
    seen_hosts: set[str] = set()
    for result in results:
        url = result.get("url")
        if not isinstance(url, str) or not url or url.rstrip("/").lower() in seen:
            continue
        seen.add(url.rstrip("/").lower())
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
        except ValueError:
            continue
        if host in seen_hosts:
            continue
        seen_hosts.add(host)
        references.append({
            "title": str(result.get("title") or host).strip(),
            "url": url,
            "host": host,
            "kind": _reference_kind(url),
            "snippet": str(result.get("description") or "").strip()[:400],
            "sources": list(result.get("_sources") or []),
        })
        if len(references) >= limit:
            break
    return references


def _find_website(identity: dict, limit: int = _WEBSITE_CANDIDATES,
                  results: list[dict] | None = None) -> list[str]:
    """The agent's website candidates, best first. Never Maps; name+brokerage search.

    Maps was dropped with the SEO half; it added a credential for a website
    field that is usually the brokerage's own site anyway. The search finds the
    agent's own page even when they have no Maps listing at all.

    A result is only a candidate when its title carries the agent's name — the
    query matches directory pages and same-named strangers at least as eagerly
    as the agent — and its host is not a brokerage/aggregator/association,
    because a directory link stored as "their website" is a lie a rep would
    repeat on a call.

    A list, not one URL, because the top result is not always readable: a live
    run on 2026-12-15 ranked ``www.bestofaustinhouses.com`` first, whose
    certificate does not match its own hostname, so the whole site read failed
    and the report said "Couldn't check" for every social field. The very next
    candidate, ``bestofaustinliving.com``, fetched fine and answered the
    question (a roster page with no personal handles). The caller tries these
    in order and reports the one that actually answered; ``limit`` keeps a
    string of broken hosts from becoming a slow run.
    """
    candidates: list[str] = []
    seen_hosts: set[str] = set()
    for result in results if results is not None else _website_search_results(identity):
        title = result.get("title")
        url = result.get("url")
        if not isinstance(title, str) or not isinstance(url, str):
            continue
        try:
            host = urllib.parse.urlsplit(url).hostname
        except ValueError:
            continue
        # A search engine occasionally answers with a relative redirect
        # (`http:///go/v1/…`, no host). No host means no website, and storing
        # one put a dead URL in the profile's website field.
        if not host or _root_domain(host) in BLOCKED_DOMAINS:
            continue
        if _is_association_host(host):
            continue
        # A press story about the agent is not the agent's site, and every
        # account it links belongs to the publisher (see _ARTICLE_SEGMENTS).
        try:
            path = urllib.parse.urlsplit(url).path
        except ValueError:
            continue
        # Numeric licence/profile ids are common in agent-directory URLs. Keep
        # them when the path explicitly says agent/profile; only an otherwise
        # publisher-shaped numeric URL is treated as an article/listing record.
        if _looks_like_article(path) and not _has_profile_segment(path):
            continue
        # One candidate per site: a second page on the same host answers the
        # same question about the same owner, and a host that refused one page
        # usually refuses the next.
        if host in seen_hosts:
            continue
        seen_hosts.add(host)
        candidates.append(url)
        if len(candidates) >= limit:
            break
    return candidates


def _read_website(candidates: list[str]) -> tuple[str | None, str | None, str | None, str]:
    """Fetch the first candidate that answers, and read its social links.

    Returns ``(url_read, instagram, tiktok, facebook)``. ``url_read`` is the URL
    that actually answered — never one that failed — so ``websiteKind`` is
    computed from a page we really opened, and stays ``None`` when none did.
    The last failure's reason is raised so the caller can record it; a candidate
    that fetches but is not a web page (a PDF, an image) is skipped like a
    broken one, because no social link can be read out of it.
    """
    last_error: Exception | None = None
    for url in candidates:
        try:
            html = _fetch_html(url)
        except Exception as exc:  # noqa: BLE001 — try the next candidate
            last_error = exc
            continue
        if not _looks_like_html(html):
            last_error = SocialError(f"{url} did not return a web page")
            continue
        instagram, tiktok, facebook = _extract_social_links(html)
        return url, instagram, tiktok, facebook
    if last_error is not None:
        raise last_error
    raise SocialError("no website candidate to read")


def _find_handle_via_search(platform: str, identity: dict) -> tuple[str | None, bool]:
    """A profile handle from web search, accepted after identity cross-checking.

    Returns ``(handle, saw_candidate)``. ``saw_candidate`` is True when the
    search returned at least one profile-shaped URL for the name, so the caller
    can tell "nothing to find" from "found, could not confirm". Measured live on
    2026-12-15: a search for "Kristie Bryant" returned ``kristiebryant``,
    ``kristieleebryant`` and ``kbryant_3``, none carrying her number. Reporting
    that as "Not found" told a rep she has no Instagram when three accounts of
    that name plainly exist — the exact None-read-as-none failure this module
    is built to prevent.

    Instagram/TikTok search results are noisy, so a bare name match is not
    enough. ``_result_matches_identity`` requires the exact full name in the
    title, professional/location evidence, and a handle carrying a name token;
    a matching phone number is still decisive when one appears.
    """
    name = str(identity.get("name") or "").strip()
    brokerage = str(identity.get("brokerage") or "").strip()
    city = str(identity.get("city") or "").strip()
    site = "instagram.com" if platform == "instagram" else "tiktok.com"
    queries = [f'site:{site} "{name}" realtor OR real estate']
    context = brokerage or city
    if context:
        queries.append(f'site:{site} "{name}" "{context}"')
    saw_candidate = False
    for result in _search_many(queries):
        url = result.get("url")
        if not isinstance(url, str):
            continue
        try:
            path = urllib.parse.urlsplit(url).path
        except ValueError:
            continue
        if platform == "instagram":
            handle = path.strip("/")
        else:
            match = re.search(r"@([a-z0-9._]+)", path, re.IGNORECASE)
            handle = match.group(1) if match else None
        # A post or a discover page is not a profile; only a bare handle counts.
        if not handle or "/" in handle:
            continue
        saw_candidate = True
        if not _result_matches_identity(result, identity, handle):
            continue
        return handle, True
    return None, saw_candidate


def _find_facebook_via_search(identity: dict) -> tuple[str | None, bool]:
    """A Facebook page URL from cross-checked search results.

    Facebook pages often appear in web search even when an agent's own site is
    bot-blocked. The page slug must name the agent and the result must pass the
    same exact-name/professional-context check as Instagram and TikTok.
    """
    name = str(identity.get("name") or "").strip()
    brokerage = str(identity.get("brokerage") or "").strip()
    city = str(identity.get("city") or "").strip()
    queries = [f'site:facebook.com "{name}" realtor OR real estate']
    context = brokerage or city
    if context:
        queries.append(f'site:facebook.com "{name}" "{context}"')
    saw_candidate = False
    for result in _search_many(queries):
        url = result.get("url")
        if not isinstance(url, str):
            continue
        try:
            parsed = urllib.parse.urlsplit(url)
        except ValueError:
            continue
        if _root_domain(parsed.hostname or "") != "facebook.com":
            continue
        segments = [segment for segment in parsed.path.split("/") if segment]
        if len(segments) != 1 or segments[0].lower() in {
            "share", "sharer", "groups", "events", "watch", "marketplace",
        }:
            continue
        page = segments[0]
        saw_candidate = True
        if _result_matches_identity(result, identity, page):
            return f"https://www.facebook.com/{page}", True
    return None, saw_candidate


def _find_linkedin_via_search(identity: dict) -> tuple[str | None, bool]:
    """Cross-checked public LinkedIn URL used when the structured actor misses."""
    name = str(identity.get("name") or "").strip()
    brokerage = str(identity.get("brokerage") or "").strip()
    city = str(identity.get("city") or "").strip()
    queries = [f'site:linkedin.com/in "{name}" realtor OR real estate']
    context = brokerage or city
    if context:
        queries.append(f'site:linkedin.com/in "{name}" "{context}"')
    saw_candidate = False
    for result in _search_many(queries):
        url = result.get("url")
        if not isinstance(url, str):
            continue
        try:
            parsed = urllib.parse.urlsplit(url)
        except ValueError:
            continue
        if _root_domain(parsed.hostname or "") != "linkedin.com":
            continue
        segments = [segment for segment in parsed.path.split("/") if segment]
        if len(segments) < 2 or segments[0].lower() != "in":
            continue
        slug = segments[1]
        saw_candidate = True
        if _result_matches_identity(result, identity, slug):
            return f"https://www.linkedin.com/in/{slug}", True
    return None, saw_candidate


# --------------------------------------------------------------------------- #
# reading the agent's own site
# --------------------------------------------------------------------------- #

def _looks_like_html(text: str) -> bool:
    """True when a fetched body is a web page rather than a PDF or an image.

    A search result can point at a brochure PDF or a headshot; those decode to
    mojibake and every social-link regex misses, which reads as "this site has
    no accounts". Treating them as unreadable makes the caller try the next
    candidate instead.
    """
    head = text[:2048].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<head" in head or "<body" in head


def _extract_social_links(html: str) -> tuple[str | None, str | None, str | None]:
    """Instagram handle, TikTok handle and Facebook page URL linked from a page.

    Links an agent's own site points at are the only free source of a handle:
    nothing else discovers one from a bare name (§8.3). The Facebook negative
    lookahead skips the paths that are not pages — the share dialog, the plugins
    iframe, the ``tr`` tracking pixel and groups — since scraping those pays for
    a page read that can only return junk.
    """
    instagram = None
    for match in re.finditer(r"instagram\.com/([a-z0-9._]{2,30})", html, re.IGNORECASE):
        if match.group(1).lower() not in _IG_RESERVED:
            instagram = match.group(1)
            break
    tiktok = re.search(r"tiktok\.com/@([a-z0-9._]{2,30})", html, re.IGNORECASE)
    facebook = re.search(
        r"facebook\.com/(?!sharer|share\.php|plugins|tr\b|dialog|groups/)"
        r"([a-z0-9.]{2,50})",
        html,
        re.IGNORECASE,
    )
    return (
        instagram,
        tiktok.group(1) if tiktok else None,
        f"https://www.facebook.com/{facebook.group(1)}" if facebook else None,
    )


def _looks_like_agent_profile(url: str) -> bool:
    """True when the URL is a roster entry rather than the agent's own site.

    A segment counts when it *is* one of the roster words, or when it starts
    with one and continues with a non-letter (``agent_BOALklb``,
    ``agent-detail-6259``, ``profile_1234``). The exact-match test the reference
    used missed every slug the directories actually emit: har.com answers with
    ``/kristie-bryant/agent_BOALklb``, which read as a personal site, which is
    what let the association's own Instagram and Facebook accounts through the
    ``_handle_names_agent`` guard that only runs for ``websiteKind == "profile"``.
    The trailing-non-letter test keeps a genuine personal site like
    ``agentsmith.com`` from matching.

    An article path (``/story/…``, ``/news/…``, a CMS id) also answers True:
    it is somebody else's page *about* the agent, and the accounts it links
    belong to that publisher. ``_find_website`` already drops those before they
    become candidates; this is the second layer, for any that arrives another
    way.
    """
    try:
        path = urllib.parse.urlsplit(url).path
    except ValueError:
        return False
    if _looks_like_article(path):
        return True
    return _has_profile_segment(path)


def _looks_like_article(path: str) -> bool:
    """True for a publisher's story about the agent, not the agent's own site."""
    segments = [segment.lower() for segment in path.split("/") if segment]
    if any(segment in _ARTICLE_SEGMENTS for segment in segments):
        return True
    return bool(_ARTICLE_ID.search(path))


def _website_kind(url: str, brokerage: str | None) -> str:
    """``"profile"`` or ``"personal"`` — what kind of page ``url`` is.

    ``"personal"`` is a claim that the agent owns the site, and only two shapes
    support it: a root/person path on a host that is neither the brokerage's
    nor an association's. Everything else is ``"profile"`` — a page *about* the
    agent on somebody else's site. That includes a roster path
    (``/agents/jane-doe``, ``/agent_BOALklb``) and a host whose name, normalised,
    contains the brokerage's (or vice versa):

    * ``bestofaustinliving.com/agents/kristie-bryant`` is the confirmed
      brokerage's own site with the agent under a path, so it is a profile page
      on the brokerage's site, not hers. Path shape alone sees nothing
      roster-like in ``/kristie-bryant`` — a live run on 2026-12-15 labelled it
      "personal", which tells a rep she owns a site that belongs to the team.
    * ``bestofaustinhouses.com`` is the same team's other domain; its name
      normalises to ``best of austin houses``, which does not contain "best of
      austin living", so the name test alone would still say "personal". That
      host is a publisher-shaped article host and is dropped as a candidate
      before it gets here; when one does arrive it is at least labelled from
      what was read.

    A host that is not the brokerage and carries no roster or article path is
    the only case called ``"personal"``, and it is still only a *shape* claim —
    the handle guard no longer trusts it (see ``discover_handles``).
    """
    if _looks_like_agent_profile(url):
        return "profile"
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return "profile"
    if _is_association_host(host):
        return "profile"
    root = _root_domain(host)
    brand = _norm(brokerage or "")
    if brand and brand.replace(" ", "") in root.replace(".", ""):
        return "profile"
    # A two-token brand is often abbreviated on its domain ("best of austin
    # living" -> bestofaustinliving); require the first and last word of the
    # brand to appear, so "keller williams realty" does not match every
    # "…realty" host and "best of austin living" does match the team's.
    words = [word for word in brand.split(" ") if len(word) >= 3]
    if len(words) >= 2:
        squashed = root.replace(".", "")
        if squashed.startswith(words[0]) and words[-1] in squashed:
            return "profile"
    return "personal"


def _handle_names_agent(handle: str | None, name: str) -> bool:
    """Whether a handle carries any of the agent's name tokens (3+ letters).

    The reference's rule, and the one that stops a brokerage's roster page
    handing us its own Instagram account: the brokerage's 8,914 followers on an
    agent's report is worse than no number at all.
    """
    if not handle:
        return False
    lowered = handle.lower()
    tokens = re.split(r"[^a-z]+", name.lower())
    return any(len(token) >= 3 and token in lowered for token in tokens)


# --------------------------------------------------------------------------- #
# handle discovery — the one seam (docs/PLAN-agent-profile.md §8.3)
# --------------------------------------------------------------------------- #

def discover_handles(identity: dict) -> dict:
    """Find an agent's social handle(s), returning also the site they came from.

    This is the seam the plan reserves: swapping its body for a paid
    people-enrichment lookup (PDL ``/v5/person/enrich``, Apollo
    ``/people/match``) replaces the whole handle-discovery *strategy* without
    touching ``presence()``. Phase 1 keeps the cheap route — an
    identity-cross-checked web search plus whatever the agent's own site links
    to — because neither enrichment provider has been probed against real
    agents, and PDL at $0.28/call is ~300× an Instagram profile scrape.

    Returns ``instagramHandle``, ``tiktokHandle`` and ``facebookUrl`` always,
    plus ``website``, ``websiteKind`` (``"personal"`` / ``"profile"`` /
    ``None``), ``failures`` and ``notes`` when this strategy learned them. A
    replacement strategy may return only the three handles; ``presence()``
    reads the extras defensively.

    Handles are ``None`` unless attributed, and every None that a rep could
    misread as "they have nothing" is explained in ``notes``.

    ``website`` is an identity-matched Monid search result, preferably one that
    was also fetched and read. A fetch failure is kept in ``failures`` while the
    verified result URL remains available to the user.
    """
    name = str(identity.get("name") or "").strip()
    if not name:
        raise SocialError("discover_handles() needs at least the agent's name")
    brokerage = str(identity.get("brokerage") or "").strip() or None
    failures: list[dict] = []
    notes: dict[str, str] = {}
    website: str | None = None
    website_kind: str | None = None
    instagram = tiktok = facebook = None
    site_read = False
    references: list[dict] = []

    try:
        general_results = _website_search_results(identity)
        references = _web_references(general_results)
        candidates = _find_website(identity, results=general_results)
    except Exception as exc:  # noqa: BLE001 — a failed search is data, not a crash
        failures.append({"source": "website", "reason": _reason(exc)})
        candidates = []
    if not candidates:
        notes["website"] = "Couldn't check" if failures else "Not found"
    else:
        # Try the ranked candidates in order and keep the one that answered.
        # Naming the top hit while reading a different page would put
        # websiteKind on a page we never opened.
        try:
            website, instagram, tiktok, facebook = _read_website(candidates)
            site_read = True
        except Exception as exc:  # noqa: BLE001
            failures.append({"source": "website", "reason": _reason(exc)})
            # Monid already returned an identity-matched result. Keep that URL
            # even when bot protection prevents us from scraping its links.
            website = candidates[0]

    if website is not None:
        website_kind = _website_kind(website, brokerage)

    # A scraped handle is the agent's only when the page that carried it is
    # either theirs or a roster entry that names them. "Their own site" is a
    # claim the search cannot make: a live control run on 2026-12-15 accepted
    # an Architectural Digest story about Martha Stewart as "their website"
    # with websiteKind "personal", so the name guard never ran and the
    # magazine's Instagram, TikTok and Facebook were reported as hers. The old
    # rule was "a personal site's links are theirs by construction"; the rule is
    # now "the links are theirs when the page, or the link itself, names them",
    # which needs no enumeration of publishers and no trust in websiteKind.
    if site_read:
        if not _handle_names_agent(instagram, name):
            instagram = None
        if not _handle_names_agent(tiktok, name):
            tiktok = None
        if facebook and not _handle_names_agent(facebook.rsplit("/", 1)[-1], name):
            facebook = None

    if instagram is None or tiktok is None:
        if instagram is None:
            try:
                instagram, saw = _find_handle_via_search("instagram", identity)
                if instagram is None:
                    notes["instagram"] = _UNCONFIRMED_NOTE if saw else "Not found"
            except Exception as exc:  # noqa: BLE001
                failures.append({"source": "instagram", "reason": _reason(exc)})
                notes["instagram"] = "Couldn't check"
        if tiktok is None:
            try:
                tiktok, saw = _find_handle_via_search("tiktok", identity)
                if tiktok is None:
                    notes["tiktok"] = _UNCONFIRMED_NOTE if saw else "Not found"
            except Exception as exc:  # noqa: BLE001
                failures.append({"source": "tiktok", "reason": _reason(exc)})
                notes["tiktok"] = "Couldn't check"

    if facebook is None:
        try:
            facebook, saw = _find_facebook_via_search(identity)
            if facebook is None:
                notes["facebook"] = _UNCONFIRMED_NOTE if saw else "Not found"
        except Exception as exc:  # noqa: BLE001
            failures.append({"source": "facebook", "reason": _reason(exc)})
            notes["facebook"] = "Couldn't check"

    return {
        "instagramHandle": instagram,
        "tiktokHandle": tiktok,
        "facebookUrl": facebook,
        "website": website,
        "websiteKind": website_kind,
        "references": references,
        "failures": failures,
        "notes": notes,
    }


# --------------------------------------------------------------------------- #
# paid profile pulls
# --------------------------------------------------------------------------- #

def _latest_posts(profile: dict) -> list[dict]:
    raw = profile.get("latestPosts")
    return [post for post in raw if isinstance(post, dict)] if isinstance(raw, list) else []


def _instagram_posts_30d(profile: dict, now_ms: int | None = None) -> tuple[int | None, bool | None]:
    """(posts in the last 30 days, is-that-a-floor) from the profile's own posts.

    ``postsCount`` is the account's LIFETIME total, and reading it as a 30-day
    figure made a 900-post account with no activity in two years render as "900
    posts a month" — a real bug in the reference. The rate is computed from the
    timestamps of the posts the scraper returned.

    Verified against a live payload (reference's 2026-10-12 probe, thejacobgreene):
    the top-level profile carries ``latestPosts: [...]`` and each post has an
    ISO-8601 ``timestamp``; there is no ``earlierPostsTimestamp`` field (an
    earlier assumed shape that never existed, and the rate silently read null
    because of it). The scraper caps its window around 12 posts, so when *every*
    returned post is inside 30 days the true count is at least that many — the
    number then rides with ``isFloor: True`` and should render as "12+".

    No usable timestamps at all is NOT a zero: it is unmeasured, so both values
    are None.
    """
    posts = _latest_posts(profile)
    stamps = [
        stamp for stamp in (_epoch_ms(post.get("timestamp")) for post in posts)
        if stamp is not None
    ]
    if not stamps:
        return None, None
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    cutoff = now - _POSTS_WINDOW_DAYS * 24 * 3600 * 1000
    recent = sum(1 for stamp in stamps if stamp >= cutoff)
    return recent, recent == len(stamps)


def _instagram_engagement(profile: dict) -> tuple[float | None, str | None]:
    """(engagement rate in percent, ISO timestamp of the newest post).

    Mean of ``(likes + comments) / followers`` across the posts already in hand —
    no extra call. ``likesCount`` is ``-1`` when an account hides likes; those
    posts are left out rather than counted as zero, which would drag the mean
    down for exactly the accounts whose engagement we cannot see. Fewer than 3
    usable posts is null: a rate off one post is noise.
    """
    posts = _latest_posts(profile)
    followers = _as_int(profile.get("followersCount"))
    usable: list[int] = []
    if followers is not None and followers > 0:
        for post in posts:
            likes = _as_int(post.get("likesCount"))
            comments = _as_int(post.get("commentsCount"))
            if likes is None or likes < 0 or comments is None or comments < 0:
                continue
            usable.append(likes + comments)
    rate = round(sum(usable) / len(usable) / followers * 100, 2) if len(usable) >= 3 and followers else None
    stamps = [
        stamp for stamp in (_epoch_ms(post.get("timestamp")) for post in posts)
        if stamp is not None
    ]
    return rate, _iso(max(stamps)) if stamps else None


def _instagram_profile(handle: str) -> dict:
    """Followers, a 30-day posting rate, engagement and recency for one handle.

    The lifetime post count is deliberately not returned: the shape has one
    posting field and it means 30 days. A number that could be mistaken for a
    rate is how the reference's "900 posts a month" happened.
    """
    out = monid.run("apify", "/apify/instagram-profile-scraper", {"usernames": [handle]})
    profile = _first_item(out)
    posts_30d, is_floor = _instagram_posts_30d(profile)
    engagement, last_post = _instagram_engagement(profile)
    return {
        "instagramFollowers": _as_int(profile.get("followersCount")),
        "instagramPosts30d": posts_30d,
        # None when the rate is unmeasured, so "no marker" never reads as a
        # measured zero (the reference's hasNewPostingFormat contract).
        "instagramPosts30dIsFloor": is_floor,
        "instagramEngagementRate": engagement,
        "instagramLastPostAt": last_post,
    }


def _tiktok_profile(handle: str) -> dict:
    """TikTok follower count. Followers live on each post's nested ``channel``.

    The endpoint returns posts, not a profile object, so the count is read from
    ``[0].channel.followers``; one post is enough, which is why the input asks
    for ``maxItems: 1``. Reading the top level finds nothing and would report
    "no followers" for every account.
    """
    out = monid.run("apify", "/apidojo/tiktok-profile-scraper", {
        "usernames": [handle], "maxItems": 1,
    })
    post = _first_item(out)
    channel = post.get("channel")
    followers = _as_int(channel.get("followers")) if isinstance(channel, dict) else None
    return {"tiktokFollowers": followers}


def _facebook_page(url: str) -> dict:
    """Facebook page followers. ``likes`` is never read.

    ``likes`` is a dead field in this actor's payload — it comes back 0 even on
    pages with tens of thousands of followers, so reading it would hand a rep
    "0 likes" for an active page. ``followers`` is the only live count.
    """
    out = monid.run("apify", "/apify/facebook-pages-scraper", {
        "startUrls": [{"url": url}],
    })
    page = _first_item(out)
    return {"facebookFollowers": _as_int(page.get("followers"))}


def _linkedin_profile(first_name: str, last_name: str, brokerage: str | None,
                      location: str | None = None) -> dict:
    """The agent's LinkedIn profile URL, from a name search narrowed by employer.

    Two things the reference got wrong, both caught by a live run on
    2026-12-15 (run 01M9WKK375GYMT6ZVN66AVMAT7):

    * ``profileScraperMode`` is **required** by the actor. The reference's
      payload omitted it and Monid returned a COMPLETED run carrying
      ``providerResponse.httpStatus: 400`` — "Field input.profileScraperMode is
      required" — an empty output and a null URL. A 400 inside a COMPLETED run
      is invisible to a reader that only looks at ``output``.
    * The company filter is ``currentCompanies`` (an array of LinkedIn company
      URLs, not a name string); the reference's ``companyName`` is not a field
      the actor has and is silently ignored, so the "narrowed" search was never
      narrowed. ``companyName`` is dropped rather than sent alongside, because a
      field the schema does not declare may be rejected outright.
    * The result field is ``linkedinUrl``, not ``profileUrl``. Reading the wrong
      name returned null on a payload that did contain the answer.

    ``locations`` is matched by the actor against LinkedIn's own location
    text, and a two-letter state code silently matches nothing: on a live probe
    2026-12-15, ``"Austin, TX"`` and ``"Austin, TX, United States"`` both
    returned zero profiles while ``"Austin"`` and ``"Austin, Texas, United
    States"`` both returned the right one. The city is therefore what is sent —
    the specific half, and the form that needs no state-name table.
    """
    payload: dict = {
        "profileScraperMode": "Short",
        "firstName": first_name,
        "lastName": last_name,
        # strictSearch=false also returns profiles whose last name differs, and
        # every returned profile is billed — leave it on.
        "strictSearch": True,
        # One profile is all this reads, and each result costs $0.008.
        "maxItems": 1,
    }
    location = (location or "").strip()
    if location:
        payload["locations"] = [location]
    out = monid.run("apify", "/harvestapi/linkedin-profile-search-by-name", payload)
    person = _first_item(out)
    url = person.get("linkedinUrl")
    if not isinstance(url, str) or not url:
        return {"linkedinUrl": None}
    return {"linkedinUrl": url}


def _linkedin_with_search(identity: dict) -> dict:
    """Prefer Monid's structured actor, then fall back to verified web search."""
    name = str(identity.get("name") or "").strip()
    parts = name.split()
    if len(parts) < 2:
        return {"linkedinUrl": None}
    first, last = parts[0], " ".join(parts[1:])
    structured_error: Exception | None = None
    try:
        result = _linkedin_profile(
            first,
            last,
            str(identity.get("brokerage") or "").strip() or None,
            str(identity.get("city") or "").strip(),
        )
        if result.get("linkedinUrl"):
            return result
    except Exception as exc:  # noqa: BLE001 — independent search can recover
        structured_error = exc

    url, _saw = _find_linkedin_via_search(identity)
    if url:
        return {"linkedinUrl": url}
    if structured_error is not None:
        raise structured_error
    return {"linkedinUrl": None}


def _ads_page_name(ad: dict) -> str | None:
    """The page that ran an ad. The actor has answered with all three spellings."""
    snapshot = ad.get("snapshot")
    candidates = (
        ad.get("page_name"),
        ad.get("pageName"),
        snapshot.get("page_name") if isinstance(snapshot, dict) else None,
    )
    for value in candidates:
        if isinstance(value, str) and value:
            return value
    return None


def _page_name_matches_agent(ad: dict, name: str) -> bool:
    """The running page must carry the agent's first AND last name.

    An unordered keyword match is useless here: "Julie Martinez" as loose words
    counted 32 strangers' ads as hers in the reference. An ad with no page name
    at all cannot be attributed and is not counted.
    """
    page = _ads_page_name(ad)
    if not page:
        return False
    tokens = _norm(name).split()
    if len(tokens) < 2:
        return False
    words = _norm(page).split()
    return tokens[0] in words and tokens[-1] in words


def _ad_links(ads: list[dict], limit: int = 5) -> list[str]:
    """Up to ``limit`` links to the ads found. Only the list is capped.

    A wall of 50 links helps nobody on a call-prep sheet; the count still
    reports the truth.

    The link must point at *one* ad. Measured on a live payload (2026-12-15),
    this actor's per-ad ``url`` is the **search URL the request sent**, copied
    onto every row — so reading it first handed a rep the same search link five
    times, and none of them opened an ad. ``ad_library_url`` is the per-ad
    permalink (``/ads/library/?id=<ad_archive_id>``) and is what is read first;
    ``url`` is no longer trusted at all, because it is only ever the query.
    The reference had the same bug and could not have seen it: its actors
    spelled the id ``adArchiveID``, this one spells it ``ad_archive_id``.
    """
    links: list[str] = []
    for ad in ads:
        if len(links) >= limit:
            break
        candidates = (ad.get("ad_library_url"), ad.get("ad_snapshot_url"))
        url = next(
            (value for value in candidates if isinstance(value, str) and value),
            None,
        )
        if url is None:
            snapshot = ad.get("snapshot")
            value = snapshot.get("url") if isinstance(snapshot, dict) else None
            if isinstance(value, str) and value:
                url = value
        if url is None:
            archive_id = ad.get("ad_archive_id", ad.get("adArchiveID"))
            if isinstance(archive_id, (str, int)) and not isinstance(archive_id, bool):
                url = f"https://www.facebook.com/ads/library/?id={archive_id}"
        if url:
            links.append(url)
    return links


def _meta_ads(name: str) -> dict:
    """Live Meta ads attributable to the agent: a count and a few links.

    The actor's schema has no search-by-name field, only ``urls`` (real Ads
    Library search URLs), so a real search URL is built rather than passing a
    ``searchTerms`` field it silently ignores. The search is exact-phrase:
    ``keyword_unordered`` matched any ad mentioning both words anywhere.

    "No ads" is not a failure. The actor answers one item with
    ``errorCode: "ADS_NOT_FOUND"``, which is a genuine zero and is reported as
    ``0``. Any *other* error item is a failure and raises, because a failed
    scrape reported as "no ads" is the false negative this module exists to
    prevent. So does a payload whose results carry no page name: "0 ads" would
    then be a guess.

    Nor does an unreadable payload count as zero. A run can come back
    ``COMPLETED`` with a null output, and an empty list or a non-list body says
    the same thing: nothing was read. Returning ``0`` for those would print "no
    active ads" over a scrape that never answered, which is the one failure this
    module exists to prevent — so they raise and the UI says "Couldn't check".
    Only ``ADS_NOT_FOUND``, or a list of real ad items, is an answer.

    Still a lower bound: an ad run under the brokerage's own page cannot be
    attributed to one agent. TikTok is deliberately not checked — TikTok's Ads
    Library covers only the EU and EEA, so a US miss would say nothing.
    """
    search_url = (
        "https://www.facebook.com/ads/library/?active_status=active&ad_type=all"
        "&country=US&q=" + urllib.parse.quote(f'"{name}"', safe="")
        + "&search_type=keyword_exact_phrase&media_type=all"
    )
    out = monid.run("apify", "/curious_coder/facebook-ads-library-scraper", {
        "body": {"urls": [{"url": search_url}], "count": 50},
    })
    if not isinstance(out, list) or not out:
        raise SocialError(
            "ad library returned no readable answer — the count is unknown, not zero")
    items = [item for item in out if isinstance(item, dict)]
    if not items:
        raise SocialError(
            "ad library returned no readable answer — the count is unknown, not zero")
    for item in items:
        error_code = item.get("errorCode")
        if error_code == "ADS_NOT_FOUND":
            continue
        if error_code or item.get("error"):
            raise SocialError(f"ad library: {error_code or item.get('error')}")
    ads = [item for item in items if not item.get("errorCode") and not item.get("error")]
    if ads and not any(_ads_page_name(ad) for ad in ads):
        raise SocialError("ad results carry no page name to attribute them")
    mine = [ad for ad in ads if _page_name_matches_agent(ad, name)]
    return {"activeAdCount": len(mine), "adLinks": _ad_links(mine)}


# --------------------------------------------------------------------------- #
# the pool
# --------------------------------------------------------------------------- #

def _attempt(source: str, run) -> tuple[dict, str | None]:
    """Run one paid pull so a throw becomes a recorded failure, never a crash.

    A source that fails must not turn into a false negative ("no Instagram") and
    must not take the other four sources down with it.
    """
    try:
        return run() or {}, None
    except Exception as exc:  # noqa: BLE001 — this is the wrapping the reference calls attempt()
        return {}, _reason(exc)


def _run_pulls(tasks: list[tuple[str, object]]) -> tuple[dict, list[dict]]:
    """Dispatch the paid pulls concurrently, at most ``_MAX_IN_FLIGHT`` at once.

    Results are read back in submission order so the output (and its failure
    list) is stable across runs; every task is submitted before the first result
    is waited on, so the cap is what bounds the flight count, not the read-back.
    """
    merged: dict = {}
    failures: list[dict] = []
    if not tasks:
        return merged, failures
    with concurrent.futures.ThreadPoolExecutor(max_workers=_MAX_IN_FLIGHT) as pool:
        futures = [pool.submit(_attempt, source, run) for source, run in tasks]
        for (source, _run), future in zip(tasks, futures):
            data, reason = future.result()
            if reason is not None:
                failures.append({"source": source, "reason": reason})
            elif data:
                merged.update(data)
    return merged, failures


# --------------------------------------------------------------------------- #
# presence
# --------------------------------------------------------------------------- #

def presence(identity: dict) -> dict:
    """Everything the Studio can honestly say about an agent's online presence.

    ``identity`` is ``{name, email, phone, mlsCode, brokerage, city, state, zip}``;
    name, brokerage, city and phone are usable identity evidence. Phone is a
    strong signal when present, not a prerequisite for searching.

    ``None`` means not checked; ``0`` means checked and genuinely zero. Every
    None is explained in ``notes`` ("Not found", "Couldn't check", or
    "Not searched — …") and every throw is in ``failures`` with its reason, so
    the report can never render "no social presence" for an agent whose scraper
    was merely blocked.

    Cost, per call: one website search, up to two handle searches (when the site
    gave no handle), then the paid pulls —
    Instagram, TikTok and Facebook only when a handle was actually found, ads
    always. Nothing is sent with an idempotency key: this module has no agent
    id to key on, and a name-derived key would replay a *failed* run for seven
    days (Monid's window). The caller's cached snapshot with its own
    ``social_fetched_at`` is what stops a re-spend.
    """
    name = str(identity.get("name") or "").strip()
    if not name:
        raise SocialError("presence() needs at least the agent's name")
    found = discover_handles(identity)
    instagram = found.get("instagramHandle")
    tiktok = found.get("tiktokHandle")
    facebook = found.get("facebookUrl")

    failures: list[dict] = list(found.get("failures") or [])
    notes: dict[str, str] = dict(found.get("notes") or {})

    tasks: list[tuple[str, object]] = []
    if instagram:
        tasks.append(("instagram", lambda handle=instagram: _instagram_profile(handle)))
    if tiktok:
        tasks.append(("tiktok", lambda handle=tiktok: _tiktok_profile(handle)))
    if facebook:
        tasks.append(("facebook", lambda url=facebook: _facebook_page(url)))

    parts = name.split()
    if len(parts) >= 2:
        # The MLS city is the one disambiguator the actor actually honours for
        # a common name. Measured against the live actor on 2026-12-15:
        #   "Austin, TX, United States"       -> 0 results (no match)
        #   "Austin, TX"                      -> 0 results
        #   "Austin, Texas, United States"    -> the right profile
        #   "Austin"                          -> the right profile
        # The two-letter state code silently matches nothing, which would have
        # turned a working search into a permanent "Not found", so the city
        # alone is sent — it is the form that works without a state-name table
        # and the city is the specific half anyway. Without any filter a live
        # search for "Kristie Bryant" returned a Canton, OH marketer and a
        # Tallahassee adjuster ahead of the Austin broker; every returned
        # profile is billed, so filtering also keeps the cost at one.
        tasks.append(("linkedin", lambda: _linkedin_with_search(identity)))
    else:
        # A first name alone matches every person with that name; paying to
        # attribute one of them to this agent is exactly the wrong-profile
        # failure the rest of this module guards against.
        notes["linkedin"] = "Not searched — name on record has no surname to match"

    tasks.append(("ads", lambda: _meta_ads(name)))

    merged, pull_failures = _run_pulls(tasks)
    failures.extend(pull_failures)
    failed_sources = {entry["source"] for entry in failures}

    followers = merged.get("instagramFollowers")
    tiktok_followers = merged.get("tiktokFollowers")
    facebook_followers = merged.get("facebookFollowers")

    # A handle exists but its count does not: the pull ran and could not be
    # read. That is "couldn't check", never "zero".
    if instagram and followers is None:
        notes.setdefault("instagram", "Couldn't check")
    if tiktok and tiktok_followers is None:
        notes.setdefault("tiktok", "Couldn't check")
    if facebook and facebook_followers is None:
        notes.setdefault("facebook", "Couldn't check")
    if "linkedin" not in notes and merged.get("linkedinUrl") is None:
        notes["linkedin"] = (
            "Couldn't check" if "linkedin" in failed_sources else "Not found"
        )
    active_ads = merged.get("activeAdCount")
    if active_ads is None:
        notes["ads"] = "Couldn't check"
    elif active_ads == 0:
        notes["ads"] = "Not found — no active ads run by a page carrying this name"

    references = list(found.get("references") or [])
    reference_urls = {
        str(item.get("url") or "").rstrip("/").lower()
        for item in references if isinstance(item, dict)
    }

    def add_reference(kind: str, url: str | None, title: str) -> None:
        if not url or url.rstrip("/").lower() in reference_urls:
            return
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
        except ValueError:
            return
        references.append({
            "title": title,
            "url": url,
            "host": host,
            "kind": kind,
            "snippet": "",
            "sources": ["verified enrichment"],
        })
        reference_urls.add(url.rstrip("/").lower())

    add_reference("website", found.get("website"), f"{name} website")
    add_reference("instagram", f"https://www.instagram.com/{instagram}" if instagram else None,
                  f"{name} on Instagram")
    add_reference("tiktok", f"https://www.tiktok.com/@{tiktok}" if tiktok else None,
                  f"{name} on TikTok")
    add_reference("facebook", facebook, f"{name} on Facebook")
    add_reference("linkedin", merged.get("linkedinUrl"), f"{name} on LinkedIn")
    for index, link in enumerate(merged.get("adLinks") or [], 1):
        add_reference("ad", link, f"Active ad {index}")

    return {
        "website": found.get("website"),
        "websiteKind": found.get("websiteKind"),
        "instagramHandle": instagram,
        "instagramFollowers": followers,
        "instagramPosts30d": merged.get("instagramPosts30d"),
        "instagramPosts30dIsFloor": merged.get("instagramPosts30dIsFloor"),
        "instagramEngagementRate": merged.get("instagramEngagementRate"),
        "instagramLastPostAt": merged.get("instagramLastPostAt"),
        "tiktokHandle": tiktok,
        "tiktokFollowers": tiktok_followers,
        "facebookUrl": facebook,
        "facebookFollowers": facebook_followers,
        "linkedinUrl": merged.get("linkedinUrl"),
        "activeAdCount": active_ads,
        "adLinks": merged.get("adLinks") or [],
        "references": references[:12],
        "failures": failures,
        "notes": notes,
    }
