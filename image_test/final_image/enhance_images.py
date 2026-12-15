#!/usr/bin/env python3
"""
Edit MLS listing photos with `gpt-image-2` through a OpenAI-compatible gateway.

Flow
  1. pick the photos from ../05_photos (all of them, or --images/--limit)
  2. you type the edit instructions in the terminal (or pass --prompt)
  3. POST each photo to {base_url}/images/edits as a multipart image edit,
     one blocking request per photo
  4. the finished image is written next to this script

Reads API_TEST_KEY from the environment or from the project .env.

  python3 enhance_images.py
      ^ interactive: asks for the prompt, then edits every photo

  python3 enhance_images.py --limit 1
      ^ quick single-photo test

  python3 enhance_images.py --images 10630145691_01 --prompt "Brighten the room, warm evening light"
  python3 enhance_images.py --per-image
      ^ one prompt per photo (Enter reuses the previous prompt)

  python3 enhance_images.py --limit 1 --dry-run --prompt "..."
      ^ print the multipart fields that would be sent, call nothing

Endpoint: an OpenAI-compatible gateway, configured as
    provider: openai
    model:    gpt-image-2
    base_url: https://api.freeaiapikey.com/v1
    key:      API_TEST_KEY
    header:   OpenAI-Project: ""   (a populated project allow-list 403s the
                                    image routes on this gateway)
  POST {base_url}/images/edits
  multipart: image, prompt, model, size, quality, background, output_format
  gpt-image-2 here takes size 1024x1024, 1536x1024 (landscape, the default),
  or 1024x1536 (portrait); quality low|medium|high; n=1.
  Do not send `response_format`; the image comes back as b64_json.
  This gateway accepts only `output_format=png` (jpeg and webp come back as
  "output_format must be equal to constant") and rejects the streaming fields:
  a multipart `stream=true` arrives as a string and fails "must be boolean",
  and `partial_images` fails "must NOT have additional properties". So the
  request is always blocking, the reply is plain JSON, and nothing streams.
  It also does not always honour `size`: the output keeps the source photo's
  aspect ratio with a long edge near 1536 px, so a landscape photo asked for
  1024x1024 came back 1535x1025. The response echoes the size it did make,
  which is what gets logged as `returned_size`.
  `gpt-image-2-medium` is a Hermes label, not a model id.
  The vendor guide in claude/context/gpt_image_generation.md covers
  gpt-image-2.5/2.6 instead: there `quality` also accepts auto/xhigh/max and
  `size` accepts any WIDTHxHEIGHT with edges that are multiples of 16 and at
  most 3840, a long:short ratio of at most 3:1, and 655,360-8,294,400 px.
  check_size() enforces that wider rule, which passes all three gpt-image-2
  sizes above. Omit `input_fidelity` on an edit.
  API_TEST_KEY is a gateway key (its `sk-org-` prefix is not an
  api.openai.com key shape), so the base_url must point at the issuer.

Streaming previews are what the brief asked for, but this gateway cannot do
them (see the field notes above). Every request is blocking: one JSON reply
carrying `data[0].b64_json`. The server-sent-events parser below is kept
because it costs nothing and would start working if the gateway ever accepted
`stream` and `partial_images`.

Output layout
  final_image/<photo>.<ext>                  final edits
  final_image/partials/<photo>_p1.png ...    previews; unused, since the
                                             gateway rejects the stream fields
  final_image/logs/run_<timestamp>.json      prompt + params + usage per run

Only stdlib + requests; the OpenAI SDK is not needed.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("requests is required: pip install requests")

DEFAULT_BASE_URL = "https://api.freeaiapikey.com/v1"
ROOT = Path(__file__).resolve().parent          # image_test/final_image
PROJECT = ROOT.parent.parent                    # repo root
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from env_config import load_key  # noqa: E402  (needs PROJECT on sys.path)

DEFAULT_PHOTOS = ROOT.parent / "05_photos"
DEFAULT_MODEL = "gpt-image-2"
KEY_VAR = "API_TEST_KEY"

# A populated project allow-list 403s the image routes on this gateway.
EXTRA_HEADERS = {"OpenAI-Project": ""}
MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
FORMAT_EXT = {"png": "png", "jpeg": "jpg", "webp": "webp"}
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = 600

# Limits from the 2.5 size table in the vendor guide.
MAX_EDGE = 3840
MIN_PIXELS = 655_360
MAX_PIXELS = 8_294_400
MAX_RATIO = 3.0


class GenerationTimeout(RuntimeError):
    """The model did not answer inside the time budget; the run stops here."""


# --------------------------------------------------------------------------- #
# setup
# --------------------------------------------------------------------------- #

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Edit listing photos with gpt-image-2 via an "
                    "OpenAI-compatible gateway.")
    ap.add_argument("--photos-dir", type=Path, default=DEFAULT_PHOTOS,
                    help=f"source photos (default: {DEFAULT_PHOTOS})")
    ap.add_argument("--out", type=Path, default=ROOT,
                    help="where final images land (default: this folder)")
    ap.add_argument("--images", nargs="+", metavar="NAME",
                    help="only these photos, by stem, filename, or glob")
    ap.add_argument("--limit", type=int, help="process at most N photos")
    ap.add_argument("--prompt", help="edit instructions; skips the interactive prompt")
    ap.add_argument("--per-image", action="store_true",
                    help="ask for a prompt per photo instead of one for all")
    ap.add_argument("--model", default=DEFAULT_MODEL,
                    help=f"image model id served by the gateway (default: {DEFAULT_MODEL})")
    ap.add_argument("--size", default="1536x1024",
                    help="1024x1024, 1536x1024 landscape, 1024x1536 portrait, "
                         "or auto/custom (default: 1536x1024)")
    ap.add_argument("--quality", default="medium",
                    choices=["auto", "low", "medium", "high", "xhigh", "max"],
                    help="gpt-image-2 takes low|medium|high (default: medium)")
    ap.add_argument("--background", default="auto",
                    choices=["auto", "opaque", "transparent"],
                    help="transparent needs --format png or webp (default: auto)")
    ap.add_argument("--format", default="png", choices=["png"],
                    help="output format; the gateway serves png only")
    ap.add_argument("--partials", type=int, default=0, metavar="N",
                    help="streaming previews, 0-3; this gateway rejects the "
                         "streaming fields, so any value above 0 is dropped with "
                         "a warning (default: 0)")
    ap.add_argument("--no-partials", action="store_true",
                    help="turn streaming off, one blocking request per photo")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL,
                    help=f"API root (default: {DEFAULT_BASE_URL})")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace existing outputs instead of writing <name>_v2")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                    help=f"seconds to wait for one image (default: {DEFAULT_TIMEOUT}); "
                         "on timeout the run stops")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the request that would be sent, call nothing")
    args = ap.parse_args()

    if args.no_partials:
        args.partials = 0
    if not 0 <= args.partials <= 3:
        ap.error("--partials must be between 0 and 3")
    if args.partials:
        # Measured 2026-12-09: the gateway answers 400 "Image request field
        # stream must be boolean" (a multipart value is always a string) and
        # 400 "field partial_images must NOT have additional properties", so
        # no request carrying them can ever succeed.
        print("note: this gateway rejects stream/partial_images; "
              "sending one blocking request instead", file=sys.stderr)
        args.partials = 0

    problem = check_size(args.size)
    if problem:
        ap.error(problem)
    if args.background == "transparent" and args.format == "jpeg":
        ap.error("--background transparent needs --format png or webp")
    return args


def check_size(value: str) -> str | None:
    """Validate a custom size against the documented limits; None when valid."""
    if value == "auto":
        return None
    width_text, _, height_text = value.lower().partition("x")
    try:
        width, height = int(width_text), int(height_text)
    except ValueError:
        return f"--size must be 'auto' or WIDTHxHEIGHT, got {value!r}"

    if width % 16 or height % 16:
        return f"both edges must be multiples of 16, got {value}"
    if max(width, height) > MAX_EDGE:
        return f"each edge must be at most {MAX_EDGE} px, got {value}"
    if max(width, height) / min(width, height) > MAX_RATIO:
        return f"the long:short ratio must not exceed 3:1, got {value}"
    total = width * height
    if not MIN_PIXELS <= total <= MAX_PIXELS:
        return (f"total pixels must be {MIN_PIXELS}-{MAX_PIXELS}, "
                f"got {total} for {value}")
    return None


def select_photos(folder: Path, wanted: list[str] | None, limit: int | None) -> list[Path]:
    if not folder.is_dir():
        sys.exit(f"no such folder: {folder}")
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in MIME)

    if wanted:
        picked: list[Path] = []
        for name in wanted:
            hits = [p for p in files if p.stem == name or p.name == name]
            if not hits:
                hits = sorted(folder.glob(name))
            if not hits:
                sys.exit(f"no photo matches {name!r} in {folder}")
            picked.extend(h for h in hits if h not in picked)
        files = picked

    if limit is not None:
        files = files[:limit]
    return files


# --------------------------------------------------------------------------- #
# prompts
# --------------------------------------------------------------------------- #

def ask_prompt(label: str = "") -> str:
    if label:
        print(f"\n--- {label} ---")
    print("Describe the change you want. The photo is edited, not regenerated,")
    print("so say what to keep as well as what to change.")
    print("Type as many lines as you like, then press Enter on an empty line.")
    lines: list[str] = []
    while True:
        try:
            line = input("> " if not lines else "  ")
        except EOFError:
            if not lines:
                sys.exit("\nno prompt entered (stdin closed).\n"
                         "Run this in an interactive terminal, or pass --prompt \"...\".")
            break
        if not line.strip():
            if lines:
                break
            print("(the prompt cannot be empty)")
            continue
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


# --------------------------------------------------------------------------- #
# request / response
# --------------------------------------------------------------------------- #

def build_fields(args: argparse.Namespace, prompt: str,
                 partials: int) -> dict[str, str]:
    """The multipart text fields; `response_format` is deliberately omitted."""
    fields = {
        "model": args.model,
        "prompt": prompt,
        "size": args.size,
        "quality": args.quality,
        "background": args.background,
        "output_format": args.format,
    }
    if partials:
        fields["stream"] = "true"
        fields["partial_images"] = str(partials)
    return fields


def post_edit(args: argparse.Namespace, key: str, photo: Path,
              fields: dict[str, str], partials: int):
    """POST the edit with up to 3 attempts on network blips / 429 / 5xx.

    A timeout is never retried: the per-image budget is spent, so it aborts.
    """
    url = f"{args.base_url.rstrip('/')}/images/edits"
    headers = {"Authorization": f"Bearer {key}", **EXTRA_HEADERS}
    files = {"image": (photo.name, photo.read_bytes(), MIME[photo.suffix.lower()])}
    last_error: Exception | None = None

    for attempt in range(1, 4):
        try:
            resp = requests.post(
                url, headers=headers, data=fields, files=files,
                stream=bool(partials), timeout=(30, args.timeout),
            )
        except requests.Timeout as exc:
            raise GenerationTimeout(
                f"no response within {args.timeout}s ({exc.__class__.__name__})"
            ) from exc
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 3:
                raise
            print(f"    network error ({exc.__class__.__name__}), retry {attempt}/2")
            time.sleep(2 * attempt)
            continue

        if resp.status_code in RETRY_STATUS and attempt < 3:
            print(f"    HTTP {resp.status_code}, retry {attempt}/2")
            resp.close()
            time.sleep(2 * attempt)
            continue
        return resp

    raise last_error  # pragma: no cover


def error_text(payload) -> str:
    if not isinstance(payload, dict):
        return str(payload)[:600]
    err = payload.get("error", payload)
    if isinstance(err, dict):
        message = err.get("message") or err.get("detail") or json.dumps(err)
        code = err.get("code") or err.get("type") or ""
        return f"{message[:600]} [{code}]" if code else message[:600]
    return str(err)[:600]


def iter_sse(resp):
    """Yield the JSON payload of each `data:` line in a server-sent stream."""
    for raw in resp.iter_lines(decode_unicode=True):
        if raw is None:
            continue
        line = raw.strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            line = line[len("data:"):].strip()
        if line == "[DONE]":
            return
        if not line:
            continue
        try:
            yield json.loads(line)
        except ValueError:
            continue


def find_b64(node, depth: int = 0) -> str | None:
    """First long base64 image payload anywhere in the event tree."""
    if depth > 6:
        return None
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("b64_json", "b64", "base64"):
                if isinstance(value, str) and len(value) > 200:
                    return value
            found = find_b64(value, depth + 1)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = find_b64(value, depth + 1)
            if found:
                return found
    return None


def sniff_ext(data: bytes) -> str:
    """Extension from the magic bytes, so a preview is never mislabelled."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:2] == b"\xff\xd8":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "png"


def consume(resp, stem: str, partial_dir: Path) -> tuple[bytes, dict]:
    """Read the reply, save any previews, and return the final image bytes."""
    meta = {"previews": 0, "usage": None, "events": []}

    if "text/event-stream" not in (resp.headers.get("content-type") or ""):
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("error"):
            raise RuntimeError(error_text(payload))
        encoded = find_b64(payload)
        if not encoded:
            raise RuntimeError(f"no image in the response: {json.dumps(payload)[:400]}")
        if isinstance(payload, dict):
            meta["usage"] = payload.get("usage")
            meta["response"] = {k: v for k, v in payload.items() if k != "data"}
        return base64.b64decode(encoded), meta

    final: str | None = None
    for event in iter_sse(resp):
        if not isinstance(event, dict):
            continue
        if event.get("error"):
            raise RuntimeError(error_text(event))

        kind = str(event.get("type") or "")
        meta["events"].append(kind)
        encoded = find_b64(event)
        if not encoded:
            continue

        if "partial" in kind:
            data = base64.b64decode(encoded)
            meta["previews"] += 1
            partial_dir.mkdir(parents=True, exist_ok=True)
            path = partial_dir / f"{stem}_p{meta['previews']}.{sniff_ext(data)}"
            path.write_bytes(data)
            print(f"    preview {meta['previews']}: {path.name} "
                  f"({len(data) // 1024} KB)")
        elif "completed" in kind or "done" in kind or not kind:
            final = encoded
            meta["usage"] = event.get("usage") or meta["usage"]
        else:
            # Unknown event type carrying an image: keep it as the newest result.
            final = encoded

    if not final:
        raise RuntimeError(
            "the stream ended without a final image "
            f"(events seen: {', '.join(meta['events']) or 'none'})")
    return base64.b64decode(final), meta


# --------------------------------------------------------------------------- #
# run
# --------------------------------------------------------------------------- #

def target_path(args: argparse.Namespace, stem: str) -> Path:
    ext = FORMAT_EXT[args.format]
    candidate = args.out / f"{stem}.{ext}"
    version = 2
    while candidate.exists() and not args.overwrite:
        candidate = args.out / f"{stem}_v{version}.{ext}"
        version += 1
    return candidate


def edit_one(args: argparse.Namespace, key: str, photo: Path, prompt: str) -> dict:
    partials = args.partials
    record = {
        "source": str(photo),
        "prompt": prompt,
        "model": args.model,
        "size": args.size,
        "quality": args.quality,
        "background": args.background,
        "output_format": args.format,
        "partial_images": partials,
    }

    started = time.monotonic()
    resp = post_edit(args, key, photo, build_fields(args, prompt, partials), partials)

    # A gateway that does not implement the streaming fields rejects the whole
    # request; nothing was generated, so one plain retry costs nothing.
    if resp.status_code == 400 and partials and _blames_streaming(resp):
        note = "gateway rejected stream/partial_images; retried without previews"
        print(f"    {note}")
        resp.close()
        partials = 0
        record.update({"partial_images": 0, "fallback": note})
        resp = post_edit(args, key, photo, build_fields(args, prompt, 0), 0)

    if resp.status_code != 200:
        url = f"{args.base_url.rstrip('/')}/images/edits"
        if resp.status_code in (404, 405):
            raise RuntimeError(
                f"HTTP {resp.status_code} from {url}: the gateway did not route "
                "/images/edits. The route is live (verified 2026-12-09), so this "
                "is a gateway-side blip or a wrong --base-url, not a missing "
                "endpoint; retry before touching credentials.")
        raise RuntimeError(f"HTTP {resp.status_code}: {error_text(_safe_json(resp))}")

    image_bytes, meta = consume(resp, photo.stem, args.out / "partials")
    elapsed = round(time.monotonic() - started, 1)
    out = target_path(args, photo.stem)
    out.write_bytes(image_bytes)

    record.update({
        "output": str(out),
        "returned_size": (meta.get("response") or {}).get("size"),
        "seconds": elapsed,
        "bytes": len(image_bytes),
        "previews": meta["previews"],
        "usage": meta["usage"],
    })
    print(f"    saved {out.name} ({len(image_bytes) // 1024} KB, {elapsed}s, "
          f"{meta['previews']} preview(s))")
    return record


def _safe_json(resp) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {"error": resp.text[:600]}
    return body if isinstance(body, dict) else {"error": str(body)[:600]}


def _blames_streaming(resp) -> bool:
    """True when a 400 looks like it is about the preview fields."""
    message = json.dumps(_safe_json(resp)).lower()
    return any(token in message for token in ("partial_images", "partials", "stream"))


def write_log(args: argparse.Namespace, records: list[dict], started: str) -> Path:
    log_dir = args.out / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = log_dir / f"run_{stamp}.json"
    payload = {
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "endpoint": f"{args.base_url.rstrip('/')}/images/edits",
        "model": args.model,
        "params": {
            "size": args.size,
            "quality": args.quality,
            "background": args.background,
            "output_format": args.format,
            "partial_images": args.partials,
            "timeout_seconds": args.timeout,
        },
        "results": records,
    }
    path.write_text(json.dumps(payload, indent=2))
    return path


def main() -> None:
    args = parse_args()
    key = load_key(KEY_VAR, ROOT)

    photos = select_photos(args.photos_dir, args.images, args.limit)
    if not photos:
        sys.exit(f"no photos found in {args.photos_dir}")
    args.out.mkdir(parents=True, exist_ok=True)

    print(f"{len(photos)} photo(s) from {args.photos_dir}")
    for photo in photos:
        print(f"  - {photo.name}")

    prompts: dict[Path, str] = {}
    if args.per_image:
        last = args.prompt or ""
        for photo in photos:
            print(f"\n[{photo.name}]" + (f"\n  current: {last}" if last else ""))
            answer = input("Press Enter to reuse the previous prompt, or type a new one: ").strip()
            if answer:
                last = answer
            if not last:
                last = ask_prompt(photo.name)
            prompts[photo] = last
    else:
        shared = args.prompt or ask_prompt()
        prompts = {photo: shared for photo in photos}

    empty = [photo.name for photo, text in prompts.items() if not text.strip()]
    if empty:
        sys.exit(f"empty prompt for: {', '.join(empty)}")

    print(f"\nmodel       : {args.model}")
    print(f"endpoint    : {args.base_url.rstrip('/')}/images/edits")
    print(f"size        : {args.size}")
    print(f"quality     : {args.quality}")
    print(f"background  : {args.background}")
    print(f"format      : {args.format}")
    print(f"partials    : {args.partials or 'off (blocking request)'}")
    print(f"timeout     : {args.timeout}s per image")
    print(f"out         : {args.out}")

    if args.dry_run:
        sample = build_fields(args, prompts[photos[0]], args.partials)
        print("\ndry run, multipart fields that would be sent:")
        print(json.dumps(sample, indent=2))
        print(f"image part: {photos[0].name} "
              f"({photos[0].stat().st_size // 1024} KB, "
              f"{MIME[photos[0].suffix.lower()]})")
        return

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records: list[dict] = []
    failures = 0

    for position, photo in enumerate(photos, 1):
        print(f"\n[{position}/{len(photos)}] {photo.name}")
        try:
            records.append(edit_one(args, key, photo, prompts[photo]))
        except GenerationTimeout as exc:
            failures += 1
            print(f"    TIMEOUT: {exc}")
            records.append({
                "source": str(photo),
                "prompt": prompts[photo],
                "error": str(exc),
            })
            log = write_log(args, records, started)
            print(f"\nstopped after timeout; {position - 1} image(s) written, "
                  f"{len(photos) - position} not attempted")
            print(f"run log: {log.relative_to(PROJECT) if PROJECT in log.parents else log}")
            sys.exit(1)
        except (RuntimeError, requests.RequestException) as exc:
            failures += 1
            print(f"    FAILED: {exc}")
            records.append({
                "source": str(photo),
                "prompt": prompts[photo],
                "error": str(exc),
            })

    log = write_log(args, records, started)
    done = len(records) - failures
    print(f"\n{done}/{len(photos)} image(s) written to {args.out}")
    print(f"run log: {log.relative_to(PROJECT) if PROJECT in log.parents else log}")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\ninterrupted")
        sys.exit(130)
