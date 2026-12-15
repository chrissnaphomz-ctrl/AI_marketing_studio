#!/usr/bin/env python3
"""
Address -> every detail RealEstateAPI can return.

Flow
  1. POST /v2/MLSSearch  {"address": ...}   -> every listing recorded at that address (any status)
  2. POST /v2/MLSDetail  {"listing_id": ...} -> full detail record, once per listing found
  3. POST /v2/MLSDetail  {"address": ...}    -> the "most recent listing" shortcut from the docs

Output goes to image_test/ as numbered files:
  01_mls_search.json
  02_mls_detail_01_<listingId>.json ...
  03_mls_detail_by_address.json
  04_summary.json
  04_summary.txt   <- flat key/value dump of every field the API returned
  05_photos/<listingId>_01.jpg ...   <- only with --download-photos

Photo downloads need REALESTATE_IMAGE_TOKEN sent as a Bearer token to
imagecdn.realty.dev.  The plain x-api-key is NOT accepted by that CDN.

Stdlib only, no pip install needed.

  python3 test_mls_address.py
  python3 test_mls_address.py --address "123 Main St, Austin, TX 78704" --download-photos
  python3 test_mls_address.py --download-photos --size 10 --max-photos 10
      ^ 10 listings, up to 10 photos each
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from env_config import load_key  # noqa: E402  (needs PROJECT on sys.path)

API_BASE = "https://api.realestateapi.com"
ROOT = Path(__file__).resolve().parent
DEFAULT_ADDRESS = "123 Main St, Austin, TX 78704"
DEFAULT_OUT = "image_test"
DEFAULT_KEY_VAR = "REAPI_KEY"
DEFAULT_IMAGE_KEY_VAR = "REALESTATE_IMAGE_TOKEN"

# imagecdn.realty.dev sits behind Cloudflare bot management: the request needs a
# normal browser User-Agent in addition to the Bearer token, otherwise it returns
# a 403 HTML challenge page instead of the JPEG.
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Lists longer than this (e.g. 40 photo URLs) are truncated in the .txt summary.
# The raw .json files always keep everything.
TEXT_LIST_CAP = 12


# --------------------------------------------------------------------------
# setup
# --------------------------------------------------------------------------
def post(endpoint: str, payload: dict, key: str, timeout: int = 90):
    """POST JSON to the API. Returns (http_status, parsed_body)."""
    request = urllib.request.Request(
        API_BASE + endpoint,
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
        return 0, {"error": f"network error: {exc.reason}"}

    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, {"error": "non-JSON response", "raw": raw[:2000]}


def save(out_dir: Path, name: str, payload) -> Path:
    path = out_dir / name
    if isinstance(payload, str):
        path.write_text(payload)
    else:
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return path


# --------------------------------------------------------------------------
# photos
# --------------------------------------------------------------------------
def fetch_image(url: str, token: str, timeout: int = 60):
    """Download one image from imagecdn.realty.dev.

    Returns (bytes, content_type) on success or (None, error_string) on failure.
    The CDN wants a Bearer token plus a browser User-Agent.
    """
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": BROWSER_UA,
            "Accept": "image/avif,image/webp,image/jpeg,image/png,*/*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:200].decode("utf-8", "replace")
        hint = " (Cloudflare challenge - token or User-Agent rejected)" if "html" in (exc.headers.get("content-type") or "") else ""
        return None, f"HTTP {exc.code}{hint}: {detail}"
    except urllib.error.URLError as exc:
        return None, f"network error: {exc.reason}"


def photo_urls(detail: dict, resolution: str) -> list[str]:
    """Pull the photo URLs out of an MLS Detail record, de-duplicated in order."""
    media = detail.get("media") if isinstance(detail.get("media"), dict) else {}
    urls: list[str] = []

    for entry in media.get("photosList") or []:
        if isinstance(entry, dict):
            url = entry.get(resolution) or entry.get("highRes")
        else:
            url = entry
        if isinstance(url, str) and url and url not in urls:
            urls.append(url)

    if not urls:
        primary = media.get("primaryListingImageUrl")
        if isinstance(primary, str) and primary:
            urls.append(primary)

    return urls


def download_photos(out_dir: Path, listing_id, urls: list[str], token: str, args) -> tuple[int, int, list[Path]]:
    """Download the given photo URLs for one listing. Returns (saved, failed, paths)."""
    if not urls:
        return 0, 0, []

    photo_dir = out_dir / "05_photos"
    photo_dir.mkdir(parents=True, exist_ok=True)

    saved = failed = 0
    paths: list[Path] = []
    for i, url in enumerate(urls, 1):
        blob, info = fetch_image(url, token, args.timeout)
        if blob is None:
            failed += 1
            print(f"          photo {i}: FAILED {info[:140]}")
            continue
        suffix = Path(url.split("?")[0]).suffix or ".jpg"
        path = photo_dir / f"{listing_id}_{i:02d}{suffix}"
        path.write_bytes(blob)
        saved += 1
        paths.append(path)
        print(f"          photo {i}: {len(blob):>8,} bytes -> {path.name}")

    return saved, failed, paths


# --------------------------------------------------------------------------
# summarising
# --------------------------------------------------------------------------
def flatten(obj, prefix: str = "") -> dict:
    """Turn arbitrarily nested JSON into a flat {'a.b.0.c': value} map."""
    out: dict = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        if not obj:
            out[prefix] = []
        elif all(not isinstance(i, (dict, list)) for i in obj):
            out[prefix] = obj
        else:
            for i, v in enumerate(obj):
                out.update(flatten(v, f"{prefix}.{i}"))
    else:
        out[prefix] = obj
    return out


def brief(value) -> str:
    if isinstance(value, list):
        if len(value) > TEXT_LIST_CAP:
            shown = ", ".join(str(v) for v in value[:TEXT_LIST_CAP])
            return f"[{len(value)} items] {shown}, ... (+{len(value) - TEXT_LIST_CAP} more)"
        return ", ".join(str(v) for v in value)
    return "" if value is None else str(value)


def render_text(title: str, flat: dict) -> str:
    """Render a flattened dict as grouped, readable text."""
    lines = [title, "=" * len(title), ""]
    groups: dict[str, list[tuple[str, object]]] = {}
    for key, value in flat.items():
        parts = key.split(".")
        # group on the first two levels so "listing.address.city" sits with "listing.address"
        section = ".".join(parts[:2]) if len(parts) > 1 else "(root)"
        groups.setdefault(section, []).append((key, value))

    for section, items in groups.items():
        lines.append(f"[{section}]")
        width = max(len(k) for k, _ in items)
        for key, value in items:
            lines.append(f"  {key.ljust(width)} : {brief(value)}")
        lines.append("")
    return "\n".join(lines)


def listing_rows(search_body: dict) -> list[dict]:
    data = search_body.get("data")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


STREET_SUFFIXES = {
    "st", "street", "ave", "avenue", "dr", "drive", "rd", "road", "ln", "lane",
    "blvd", "boulevard", "ct", "court", "pl", "place", "way", "cir", "circle",
    "ter", "terrace", "trl", "trail", "pkwy", "parkway", "hwy", "n", "s", "e", "w",
    "north", "south", "east", "west",
}


def street_terms(address: str) -> list[str]:
    """The street-name words a real match must contain (numbers/suffixes dropped)."""
    street_line = address.split(",")[0].lower()
    return [w for w in re.findall(r"[a-z]+", street_line) if w not in STREET_SUFFIXES]


def off_target(rows: list[dict], address: str) -> list[dict]:
    """Rows whose address does not contain every street-name word from the request.

    MLS Search matches loosely: an address that does not exist still returns
    listings sharing a house number or a zip, so this catches that case.
    """
    terms = street_terms(address)
    if not terms:
        return []
    misses = []
    for row in rows:
        blob = json.dumps(row.get("listing", {})).lower()
        if not all(term in blob for term in terms):
            misses.append(row)
    return misses


def primary_detail(details: list[dict]) -> dict | None:
    for body in details:
        data = body.get("data")
        if isinstance(data, dict) and data:
            return data
    return None


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch every detail available for a property address.")
    parser.add_argument("--address", default=DEFAULT_ADDRESS, help="full address to look up")
    parser.add_argument("--out-dir", default=DEFAULT_OUT, help="folder for the result files")
    parser.add_argument("--key-var", default=DEFAULT_KEY_VAR, help="which .env variable holds the API key")
    parser.add_argument("--size", type=int, default=50, help="how many listings to pull from MLS Search (1-250)")
    parser.add_argument("--photos", action="store_true", help="also return full photo lists from the search call")
    parser.add_argument("--download-photos", action="store_true", help="download the listing photos as JPEG/PNG files, for every listing found")
    parser.add_argument("--max-photos", type=int, default=10, help="how many photos to download per listing, 0 = all of them")
    parser.add_argument("--resolution", choices=("highRes", "midRes", "lowRes"), default="highRes", help="which photo size to download")
    parser.add_argument("--image-key-var", default=DEFAULT_IMAGE_KEY_VAR, help="which .env variable holds the image CDN token")
    parser.add_argument("--timeout", type=int, default=90, help="per-request timeout in seconds")
    args = parser.parse_args()

    key = load_key(args.key_var, ROOT)
    image_token = load_key(args.image_key_var, ROOT) if args.download_photos else None
    out_dir = (ROOT / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    address = args.address.strip()
    print(f"address : {address}")
    print(f"api     : {API_BASE}")
    print(f"output  : {out_dir}")
    print(f"key from: {args.key_var} (value not printed)")
    if args.download_photos:
        print(f"photos  : on, {args.resolution}, token from {args.image_key_var} (value not printed)")
    print()

    written: list[Path] = []
    search_body: dict = {}
    detail_bodies: list[dict] = []
    address_detail_body: dict = {}
    total_steps = 4 if args.download_photos else 3

    # ---- 1. MLS Search by address -----------------------------------------
    search_payload = {"address": address, "size": args.size}
    if args.photos:
        search_payload["include_photos"] = True

    print(f"[1/{total_steps}] MLS Search  {json.dumps(search_payload)}")
    search_status, search_body = post("/v2/MLSSearch", search_payload, key, args.timeout)
    written.append(save(out_dir, "01_mls_search.json", {"httpStatus": search_status, "request": search_payload, "response": search_body}))

    rows = listing_rows(search_body)
    misses = off_target(rows, address)
    print(f"      http {search_status}  live={search_body.get('live')}  listings={len(rows)}")
    if search_status != 200:
        print(f"      error: {json.dumps(search_body)[:400]}")
    if misses:
        print(
            f"      WARNING: {len(misses)}/{len(rows)} results do not contain the street name "
            f"{street_terms(address)} - those are loose house-number / zip matches, not this address."
        )

    for i, row in enumerate(rows, 1):
        listing = row.get("listing") if isinstance(row.get("listing"), dict) else {}
        print(
            f"      {i}. listingId={row.get('listingId')} id={row.get('id')} "
            f"status={listing.get('standardStatus') or listing.get('customStatus')} "
            f"price={listing.get('listPrice')} modified={row.get('modificationTimestamp')}"
        )
    print()

    # ---- 2. MLS Detail per listing ---------------------------------------
    print(f"[2/{total_steps}] MLS Detail per listing (listing_id)")
    for i, row in enumerate(rows, 1):
        listing_id = row.get("listingId")
        if listing_id in (None, ""):
            print(f"      {i}. skipped: no listingId on this search row")
            continue
        payload = {"listing_id": int(listing_id)} if str(listing_id).isdigit() else {"listing_id": listing_id}

        status, body = post("/v2/MLSDetail", payload, key, args.timeout)
        detail_bodies.append(body)
        label = f"02_mls_detail_{i:02d}_{listing_id}.json"
        written.append(save(out_dir, label, {"httpStatus": status, "request": payload, "response": body}))

        note = ""
        if status != 200 or not isinstance(body.get("data"), dict):
            note = f"  error/empty: {json.dumps(body)[:300]}"
        print(f"      {i}. listing_id={listing_id} -> {label}  http {status}{note}")
    print()

    # ---- 3. MLS Detail by raw address ------------------------------------
    address_payload = {"address": address}
    print(f"[3/{total_steps}] MLS Detail by address  {json.dumps(address_payload)}")
    status, address_detail_body = post("/v2/MLSDetail", address_payload, key, args.timeout)
    written.append(
        save(out_dir, "03_mls_detail_by_address.json", {"httpStatus": status, "request": address_payload, "response": address_detail_body})
    )
    data = address_detail_body.get("data")
    print(f"      http {status}  listingId={data.get('listingId') if isinstance(data, dict) else None}")
    print()

    # ---- 4. Photos (optional) ---------------------------------------------
    chosen = primary_detail(detail_bodies) or (data if isinstance(data, dict) else {})
    photo_stats = {"saved": 0, "failed": 0, "listings": 0}

    if args.download_photos:
        print(f"[4/{total_steps}] Photos ({args.resolution}, Bearer token from {args.image_key_var})")

        targets = [b["data"] for b in detail_bodies if isinstance(b.get("data"), dict) and b["data"]]

        if not targets:
            print("      no listing detail with media to download from")

        for detail in targets:
            listing_id = detail.get("listingId") or "unknown"
            urls = photo_urls(detail, args.resolution)
            photo_stats["listings"] += 1

            if not urls:
                print(f"      listingId={listing_id}  no photo URLs on this listing")
                continue

            want = args.max_photos if args.max_photos > 0 else len(urls)
            fetched = urls[:want]

            print(f"      listingId={listing_id}  {len(urls)} photo(s) on listing, fetching {len(fetched)}")
            saved, failed, paths = download_photos(out_dir, listing_id, fetched, image_token, args)
            photo_stats["saved"] += saved
            photo_stats["failed"] += failed
            written.extend(paths)

            if len(fetched) < len(urls):
                print(f"          ({len(urls) - len(fetched)} more photos on the listing not downloaded, --max-photos {args.max_photos})")

        print(f"      done: {photo_stats['listings']} listing(s), {photo_stats['saved']} photos saved, {photo_stats['failed']} failed")
        print()

    # ---- 5. Summary -------------------------------------------------------
    search_flat = flatten(search_body, "search")
    summary_flat = dict(search_flat)
    if chosen:
        summary_flat.update(flatten(chosen, "detail"))

    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    summary_json = {
        "generatedAt": generated,
        "addressRequested": address,
        "listingsFound": len(rows),
        "offTargetListings": len(misses),
        "searchHttpStatus": search_status,
        "primaryListingId": chosen.get("listingId") if chosen else None,
        "photosDownloaded": photo_stats["saved"],
        "photosFailed": photo_stats["failed"],
        "fields": summary_flat,
        "filesWritten": [p.name for p in written],
    }

    written.append(save(out_dir, "04_summary.json", summary_json))

    header = (
        f"ADDRESS          : {address}\n"
        f"GENERATED (UTC)  : {generated}\n"
        f"LISTINGS FOUND   : {len(rows)}\n"
        f"OFF-TARGET ROWS  : {len(misses)} of {len(rows)} (address does not contain {street_terms(address)})\n"
        f"PRIMARY LISTING  : {summary_json['primaryListingId']}\n"
    )
    if args.download_photos:
        header += f"PHOTOS           : {photo_stats['saved']} saved, {photo_stats['failed']} failed\n"
    text = header + "\n" + render_text("SEARCH RESPONSE (flattened)", search_flat)
    if chosen:
        text += "\n" + render_text(f"MLS DETAIL (listingId {chosen.get('listingId')}) (flattened)", flatten(chosen, "detail"))
    written.append(save(out_dir, "04_summary.txt", text))

    print("files written:")
    for path in written:
        print(f"  {path.relative_to(ROOT)}")
    print()
    print("open image_test/04_summary.txt for the readable dump, the 0x_*.json files for full raw data.")

    ok = bool(chosen) or bool(rows)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
