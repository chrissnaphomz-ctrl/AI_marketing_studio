"""RealEstateAPI MLS client: search, detail, photo download, normalisation.

The request logic mirrors image_test/test_mls_address.py (same endpoints, same
envelope quirks) but returns data instead of writing numbered artifacts.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import config

# Rows whose status means "not currently for sale" — used only as a last resort
# when an address has no active listing.
CLOSED_STATUSES = {"closed", "sold", "expired", "canceled", "cancelled", "withdrawn"}

STREET_SUFFIXES = {
    "st", "street", "ave", "avenue", "dr", "drive", "rd", "road", "ln", "lane",
    "blvd", "boulevard", "ct", "court", "pl", "place", "way", "cir", "circle",
    "ter", "terrace", "trl", "trail", "pkwy", "parkway", "hwy", "n", "s", "e", "w",
    "north", "south", "east", "west",
}

# "Unit E", "Unit 4", "Apt 12", "#5", "Ste 200" — a unit designator is not part
# of the street name, and must match separately (see `unit_term`).
UNIT_RE = re.compile(r"(?:^|\s)(?:unit|apt|apartment|ste|suite|#)\s*#?\s*([a-z0-9]+)\b")


class MlsError(RuntimeError):
    """The MLS API answered but the answer is unusable."""


# --------------------------------------------------------------------------- #
# transport
# --------------------------------------------------------------------------- #

def post(endpoint: str, payload: dict, key: str, timeout: int = 90) -> tuple[int, dict]:
    """POST JSON to RealEstateAPI. Returns (http_status, parsed_body)."""
    request = urllib.request.Request(
        config.MLS_API_BASE + endpoint,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-api-key": key,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except urllib.error.URLError as exc:
        raise MlsError(f"network error reaching the MLS API: {exc.reason}") from exc
    except TimeoutError as exc:
        # A stall *while reading the body* is not a URLError: urllib only wraps the
        # connect and the response headers, so a slow answer arrives as a bare socket
        # timeout. It has to become an MlsError, or it escapes the callers that turn one
        # bad query into a warning and takes the whole record with it -- which is
        # exactly what one 90 s stall did to a complete closed-sales pull.
        raise MlsError(f"the MLS API did not finish answering within {timeout} s") from exc
    except OSError as exc:
        # A reset or closed connection mid-read is the same kind of event.
        raise MlsError(f"the MLS API connection failed while reading the answer: {exc}") from exc

    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, {"error": "non-JSON response", "raw": raw[:2000]}


def fetch_image(url: str, token: str, timeout: int = 60) -> bytes:
    """Download one photo from imagecdn.realty.dev (Bearer token + browser UA)."""
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": config.BROWSER_UA,
            "Accept": "image/avif,image/webp,image/jpeg,image/png,*/*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()[:200].decode("utf-8", "replace")
        raise MlsError(f"photo CDN HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise MlsError(f"photo CDN network error: {exc.reason}") from exc
    except TimeoutError as exc:
        raise MlsError(f"photo CDN did not finish within {timeout} s") from exc
    except OSError as exc:
        raise MlsError(f"photo CDN connection failed while reading: {exc}") from exc


# --------------------------------------------------------------------------- #
# address matching
# --------------------------------------------------------------------------- #

def street_terms(address: str) -> list[str]:
    """Street-name words a real match must contain (numbers and suffixes dropped).

    A unit designator ("Unit E") is not part of the street name, so it is split
    off and checked separately by `unit_term()` — otherwise "unit" becomes a
    required term that any record mentioning the word satisfies.
    """
    street_line = address.split(",")[0].lower()
    street_line = UNIT_RE.sub(" ", street_line)
    return [w for w in re.findall(r"[a-z]+", street_line) if w not in STREET_SUFFIXES]


def unit_term(address: str) -> str | None:
    """The unit designator in `address`, lowercased ("unit e" -> "e")."""
    match = UNIT_RE.search(address.split(",")[0].lower())
    return match.group(1).strip() if match else None


def address_line(record: dict) -> str:
    """The record's street line, lowercased, from either MLS shape."""
    raw = record.get("address")
    if isinstance(raw, dict):
        for key in ("unparsedAddress", "line"):
            value = raw.get(key)
            if isinstance(value, str) and value:
                return value.lower()
    return ""


def is_off_target(detail_or_row: dict, address: str) -> bool:
    """True when the record does not match the address that was asked for.

    MLS Search matches loosely: a fabricated address still returns listings that
    share a house number or ZIP, so every candidate is checked against the
    street name before it is presented as a match.

    The check reads the record's own street line, not a dump of the whole
    record. A whole-record substring test passes on words that merely appear in
    a listing's remarks — "2716 E Southmore A Avenue" was accepted for a "Unit E"
    query because its public remarks mention a "living unit".
    """
    line = address_line(detail_or_row)
    haystack = line or json.dumps(detail_or_row).lower()

    terms = street_terms(address)
    if terms and not all(term in haystack for term in terms):
        return True

    # A unit the caller named must appear as a unit on the record. A bare "e" is
    # not enough: in "2716 E Southmore Avenue" that letter is the directional,
    # so the record has no unit and is not the unit that was asked for.
    wanted = unit_term(address)
    if wanted:
        found = unit_term(line)
        if found != wanted:
            return True

    return False


def looks_like_listing_id(query: str) -> bool:
    q = query.strip().replace(" ", "")
    return q.isdigit() and len(q) >= 6


# --------------------------------------------------------------------------- #
# lookups
# --------------------------------------------------------------------------- #

def search(address: str, size: int = 20) -> tuple[list[dict], int]:
    """MLSSearch by address. Returns (rows, http_status)."""
    status, body = post("/v2/MLSSearch", {"address": address, "size": size},
                        config.mls_key())
    data = body.get("data")
    rows = [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    if status != 200 and not rows:
        raise MlsError(f"MLS search failed (HTTP {status}): {json.dumps(body)[:300]}")
    return rows, status


def detail_by_id(listing_id: str) -> dict:
    payload = {"listing_id": int(listing_id)} if str(listing_id).isdigit() else {"listing_id": listing_id}
    status, body = post("/v2/MLSDetail", payload, config.mls_key())
    data = body.get("data")
    if status != 200 or not isinstance(data, dict) or not data:
        raise MlsError(f"MLS detail failed for listing {listing_id} "
                       f"(HTTP {status}, statusCode {body.get('statusCode')}): "
                       f"{body.get('errorMessage') or json.dumps(body)[:200]}")
    return data


def detail_by_address(address: str) -> dict | None:
    """The documented 'most recent listing' shortcut. Returns None on a miss.

    A miss is HTTP 200 carrying statusCode 404 / 'Address mismatch'.
    """
    status, body = post("/v2/MLSDetail", {"address": address}, config.mls_key())
    data = body.get("data")
    if status == 200 and isinstance(data, dict) and data:
        return data
    return None


def photo_urls(detail: dict, resolution: str = "highRes") -> list[str]:
    raw_media = detail.get("media")
    media: dict = raw_media if isinstance(raw_media, dict) else {}
    urls: list[str] = []
    for entry in media.get("photosList") or []:
        if isinstance(entry, dict):
            url = entry.get(resolution) or entry.get("highRes") or entry.get("midRes")
        else:
            url = entry
        if isinstance(url, str) and url and url not in urls:
            urls.append(url)
    if not urls:
        primary = media.get("primaryListingImageUrl")
        if isinstance(primary, str) and primary:
            urls.append(primary)
    return urls


def resolve(query: str) -> tuple[dict, dict]:
    """Turn a user query into (detail, meta).

    `query` is either an MLS listing id (digits) or an address. For an address
    the candidate list is filtered by street name, then ranked so a listing that
    is actually for sale wins over a closed one.
    """
    query = query.strip()
    if not query:
        raise MlsError("no address or listing id given")

    if looks_like_listing_id(query):
        detail = detail_by_id(query.strip())
        return detail, {"match": "listing_id", "candidates": 1, "off_target": 0}

    rows, _ = search(query)
    if not rows:
        shortcut = detail_by_address(query)
        if shortcut:
            return shortcut, {"match": "address_shortcut", "candidates": 0, "off_target": 0}
        raise MlsError(f"no listing found for {query!r}")

    scored: list[tuple[int, dict]] = []
    off_target = 0
    for row in rows:
        raw_listing = row.get("listing")
        listing: dict = raw_listing if isinstance(raw_listing, dict) else {}
        listing_id = row.get("listingId")
        if not listing_id:
            continue
        if is_off_target(listing, query):
            off_target += 1
            continue
        status_text = str(listing.get("standardStatus") or "").lower()
        score = 0
        if status_text not in CLOSED_STATUSES:
            score += 100
        if status_text in {"active", "coming soon"}:
            score += 20
        scored.append((score, {"listing_id": listing_id,
                               "modified": row.get("modificationTimestamp") or ""}))

    if not scored:
        raise MlsError(
            f"{len(rows)} listings came back but none is {query!r} — they only "
            "share a house number or ZIP. Check the street name."
        )

    scored.sort(key=lambda pair: (pair[0], str(pair[1]["modified"])), reverse=True)
    best = scored[0][1]
    detail = detail_by_id(best["listing_id"])
    return detail, {
        "match": "address",
        "candidates": len(scored),
        "off_target": off_target,
    }


# --------------------------------------------------------------------------- #
# normalisation
# --------------------------------------------------------------------------- #

def _num(value):
    return value if isinstance(value, (int, float)) else None


def _first(*values):
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


def summarize_features(detail: dict) -> list[dict]:
    """Labelled factual features for the UI and the copywriter.

    Returns [{"label": ..., "value": ...}] so the UI can render a real table
    instead of a raw `key: value` dump, and so the model receives facts it can
    quote without inventing an adjective.
    """
    prop = detail.get("property") or {}
    home = detail.get("homedetails") or {}
    facts: list[dict] = []

    def add(label: str, value) -> None:
        if value not in (None, "", [], {}):
            facts.append({"label": label, "value": value})

    highlights = [
        (prop.get("hasPool"), "Pool"),
        (prop.get("isCityView"), "City view"),
        (prop.get("isMountainView"), "Mountain view"),
        (prop.get("isWaterview"), "Water view"),
        (prop.get("isParkView"), "Park view"),
        (prop.get("isWaterfront"), "Waterfront"),
        (prop.get("hasBasement"), "Basement"),
    ]
    for flag, label in highlights:
        if flag:
            facts.append({"label": label, "value": "Yes"})

    if _num(home.get("fireplacesTotal")):
        add("Fireplaces", int(home["fireplacesTotal"]))
    if _num(prop.get("garageSpaces")):
        add("Garage", f"{int(prop['garageSpaces'])} car")
    if _num(prop.get("stories")):
        add("Stories", int(prop["stories"]))
    if prop.get("propertyType"):
        add("Type", prop.get("propertyType"))

    for key, label in (("appliances", "Appliances"), ("cooling", "Cooling"),
                       ("heating", "Heating"), ("flooring", "Flooring"),
                       ("roof", "Roof"), ("exteriorFeatures", "Exterior"),
                       ("lotFeatures", "Lot"), ("sewer", "Sewer"),
                       ("watersource", "Water"), ("zoning", "Zoning")):
        value = home.get(key)
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value[:6] if v)
        if isinstance(value, str) and value.strip():
            add(label, value.strip()[:120])
    return facts


def normalize(detail: dict) -> dict:
    """MLS detail record -> the flat shape the UI and the copywriter consume."""
    address = detail.get("address") or {}
    prop = detail.get("property") or {}
    home = detail.get("homedetails") or {}
    media = detail.get("media") or {}
    agent = detail.get("listingAgent") or {}
    office = detail.get("listingOffice") or {}
    schools = detail.get("schools") or {}

    lot_sqft = _num(prop.get("lotSizeSquareFeet")) or _num(home.get("lotSizeArea"))
    sqft = _num(prop.get("livingArea"))

    listing_id = str(_first(detail.get("listingId"), detail.get("mlsNumber")) or "")
    line = _first(address.get("unparsedAddress"), detail.get("address", {}).get("address"))
    city = address.get("city")
    state = address.get("stateOrProvince")
    zip_code = address.get("zipCode")

    return {
        "listingId": listing_id,
        "mlsNumber": detail.get("mlsNumber"),
        "status": _first(detail.get("standardStatus"), detail.get("customStatus")),
        "listPrice": _num(detail.get("listPrice")),
        "pricePerSqFt": _num(detail.get("pricePerSqFt")),
        "daysOnMarket": _num(detail.get("daysOnMarket")),
        "listingContractDate": detail.get("listingContractDate"),
        "modificationTimestamp": detail.get("modificationTimestamp"),
        "address": {
            "line": line,
            "city": city,
            "state": state,
            "zip": zip_code,
            "county": address.get("countyOrParish"),
            "full": ", ".join(p for p in [line, city, f"{state} {zip_code}".strip() if state else None] if p),
        },
        "beds": _num(prop.get("bedroomsTotal")),
        "baths": _num(prop.get("bathroomsTotal")),
        "bathsText": prop.get("bathroomsText"),
        "sqft": sqft,
        "lotSqft": lot_sqft,
        "lotAcres": round(lot_sqft / 43560, 2) if lot_sqft else _num(home.get("lotSizeAcres")),
        "yearBuilt": _num(prop.get("yearBuilt")),
        "propertyType": prop.get("propertyType"),
        "propertySubType": prop.get("propertySubType"),
        "neighborhood": _first(prop.get("neighborhood"), prop.get("subdivisionName")),
        "subdivision": prop.get("subdivisionName"),
        "stories": _num(prop.get("stories")),
        "garageSpaces": _num(prop.get("garageSpaces")),
        "hasPool": bool(prop.get("hasPool")),
        "latitude": _num(prop.get("latitude")),
        "longitude": _num(prop.get("longitude")),
        "publicRemarks": detail.get("publicRemarks") or "",
        "features": summarize_features(detail),
        "taxAmount": _num(home.get("taxAmount")),
        "schools": {
            "elementary": schools.get("elementarySchool"),
            "middle": schools.get("middleOrJuniorSchool"),
            "high": schools.get("highSchool"),
            "district": schools.get("schoolDistrict"),
        },
        "agent": {
            "name": agent.get("fullName"),
            "email": agent.get("email"),
            "phone": agent.get("phone"),
        },
        "office": {"name": office.get("name")},
        "photoCount": _num(media.get("photosCount")),
        "mlsUrl": detail.get("url"),
        "openHouses": detail.get("openHouses") or [],
        "rawFeatures": {k: v for k, v in home.items() if v not in (None, "", [])},
    }


def headline(detail: dict) -> str:
    addr = detail.get("address") or {}
    parts = [addr.get("unparsedAddress"), addr.get("city")]
    return ", ".join(p for p in parts if p)
