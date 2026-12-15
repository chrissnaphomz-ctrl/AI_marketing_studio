"""Reel builder: the text model plans the cut, ffmpeg renders it.

A "reel" is a short vertical (or landscape / square) video cut from a listing's
photos: an ordered set of scenes, each with a slow Ken Burns move and a baked-in
caption card, joined with cross-fades and a synthesized music bed.

The model never sees the photos, so it writes the *sequence of lines* and the
renderer pairs them, in order, with the photos the agent selected. Every line is
derived from MLS facts already on the listing.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, gateway

# Output geometry per format. 1080-wide vertical is the Reels/TikTok/Shorts size.
FORMATS = {
    "vertical": (1080, 1920),
    "landscape": (1920, 1080),
    "square": (1080, 1080),
}

# Baked into the card as a small footer line; the music itself is synthesized.
MUSIC_STYLES = {
    "warm": {"label": "Warm acoustic", "chord": (220.0, 277.18, 329.63), "tremolo": 0.6},
    "upbeat": {"label": "Upbeat", "chord": (261.63, 329.63, 392.0), "tremolo": 1.7},
    "cinematic": {"label": "Cinematic", "chord": (196.0, 246.94, 293.66), "tremolo": 0.3},
}

SCENE_S = 3.5
FADE_S = 0.35
FPS = 30
MAX_SCENES = 8

INK = (14, 14, 12)
LIME = (220, 247, 99)
LIME_INK = (29, 38, 0)

FONT_DIR = config.API_DIR / "assets"
FONT_FILES = {
    "regular": FONT_DIR / "Geist-Regular.ttf",
    "semibold": FONT_DIR / "Geist-SemiBold.ttf",
    "bold": FONT_DIR / "Geist-Bold.ttf",
}


class VideoError(RuntimeError):
    """The reel could not be planned or rendered."""


# --------------------------------------------------------------------------- #
# planning
# --------------------------------------------------------------------------- #

PLAN_PROMPT = """You are a short-form video editor for a US real-estate listing.

You cannot see the photos. You are given the listing facts and the number of
scenes. Write the on-screen text for each scene, in the order the photos will
appear: the first is the front of the home, the last is a closing shot or CTA.

Rules:
- Each `line` is 2-7 words, no punctuation at the end, no emoji, no hashtag.
  It is set in large type over a photo.
- Each `sub` is a 1-4 word fact badge shown under the line: the price, beds/baths,
  sqft, or neighbourhood. Never repeat the badge twice in one script, and leave it
  "" when the scene has no new fact to add.
- Use only the supplied facts. Never invent a price, date, open house, feature,
  school, view, renovation or square footage.
- No fair-housing language: describe the property, never the occupants, and
  avoid "family", "safe", "exclusive", "desirable", "integrated".
- `hook` is a ≤ 6-word title for the cut. `caption` is a 1-3 sentence social
  caption for the reel with 3-5 tasteful hashtags built from the city and state.

Return STRICT JSON, no markdown:
{"hook": "...", "caption": "...", "scenes": [{"line": "...", "sub": "..."}]}"""


def _facts(view: dict) -> dict:
    address = view.get("address") or {}
    return {
        "address": address.get("full"),
        "city": address.get("city"),
        "state": address.get("state"),
        "status": view.get("status"),
        "price": view.get("listPrice"),
        "beds": view.get("beds"),
        "baths": view.get("bathsText") or view.get("baths"),
        "sqft": view.get("sqft"),
        "lot_sqft": view.get("lotSqft"),
        "year_built": view.get("yearBuilt"),
        "property_type": view.get("propertySubType"),
        "neighborhood": view.get("neighborhood"),
        "features": [f"{f.get('label')}: {f.get('value')}" for f in (view.get("features") or [])[:14]],
        "mls_remarks": (view.get("publicRemarks") or "")[:900],
    }


def _clean_line(text: str, max_words: int) -> str:
    line = " ".join(str(text or "").replace("\n", " ").split())
    line = line.strip(' "\'.,!?:;-—')
    words = line.split(" ")
    return " ".join(words[:max_words])


def _fallback_plan(view: dict, count: int) -> dict:
    """Deterministic captions when the model is unavailable or unusable."""
    address = view.get("address") or {}
    price = view.get("listPrice")
    beds, baths, sqft = view.get("beds"), view.get("bathsText") or view.get("baths"), view.get("sqft")
    sub_price = f"${price:,.0f}" if isinstance(price, (int, float)) and price else ""
    sub_facts = " · ".join(
        part for part in (
            f"{int(beds)} bd" if isinstance(beds, (int, float)) else "",
            f"{baths} ba" if baths else "",
            f"{int(sqft):,} sqft" if isinstance(sqft, (int, float)) else "",
        ) if part
    )
    name = _clean_line(str(address.get("line") or address.get("city") or "Just listed"), 6)
    lines = [
        (_clean_line(f"Just listed: {address.get('city') or 'new to market'}", 6), sub_price or sub_facts),
        (name, f"{address.get('city') or ''} {address.get('state') or ''}".strip()),
        ("Room to live well", sub_facts),
        ("Light through every window", sub_facts),
        ("Made for slow mornings", sub_facts),
        ("See it in person", address.get("city") or ""),
        ("The details matter", sub_facts),
        ("Book your showing", address.get("city") or ""),
    ]
    scenes = [{"line": line, "sub": sub} for line, sub in lines[:count]]
    return {
        "hook": f"{address.get('city') or 'New listing'} in motion",
        "caption": f"Just listed: {address.get('full') or ''}. Schedule a showing today.",
        "scenes": scenes,
    }


def plan_reel(view: dict, count: int, copy_text: str = "", model: str | None = None) -> dict:
    """Ask the text model for the on-screen script; fall back if it fails."""
    count = max(2, min(MAX_SCENES, count))
    user = (
        f"Scenes: {count}.\n"
        f"Listing facts (JSON):\n{json.dumps(_facts(view), indent=1, default=str)}\n"
    )
    if copy_text.strip():
        user += f"\nAlready-approved listing description (reuse its phrasing):\n---\n{copy_text[:1200]}\n---\n"
    user += f"\nReturn exactly {count} scenes, in order."

    try:
        raw = gateway.chat(
            [{"role": "system", "content": PLAN_PROMPT}, {"role": "user", "content": user}],
            model=model, temperature=0.8, max_tokens=8000,
        ).strip()
    except (gateway.GatewayError, config.MissingKey, OSError):
        return {**_fallback_plan(view, count), "model": None}

    if raw.startswith("```"):
        raw = raw.split("```")[1]
        raw = raw[4:] if raw.lower().startswith("json") else raw
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {**_fallback_plan(view, count), "model": None}

    if not isinstance(payload, dict) or not isinstance(payload.get("scenes"), list):
        return {**_fallback_plan(view, count), "model": None}

    scenes: list[dict] = []
    for item in payload["scenes"]:
        if not isinstance(item, dict):
            continue
        line = _clean_line(item.get("line"), 8)
        if not line:
            continue
        scenes.append({"line": line, "sub": _clean_line(item.get("sub"), 5)})
        if len(scenes) == count:
            break

    if len(scenes) < count:
        # Top up from the fallback rather than show a shorter reel than asked for.
        filler = _fallback_plan(view, count)["scenes"][len(scenes):]
        scenes.extend(filler)
    if not scenes:
        return {**_fallback_plan(view, count), "model": None}

    return {
        "hook": _clean_line(payload.get("hook"), 7) or _fallback_plan(view, count)["hook"],
        "caption": str(payload.get("caption") or "").strip()[:600]
        or _fallback_plan(view, count)["caption"],
        "scenes": scenes,
        "model": config.TEXT_MODEL,
    }


def _collage_score(image: Image.Image) -> float:
    """How much the four quadrants of an image look like the same picture.

    A vendor paint-swatch board is a grid of room renders: the four quadrants
    share layout, so their edge maps correlate. Real photographs have one
    horizon and one subject, so the quadrants correlate far less. Measured on
    listing 10679227811: the swatch collage scores 0.45 (mean of the six
    quadrant pairs) while every true photograph stays at or below 0.22.
    """
    edges = image.convert("L").resize((192, 192), Image.LANCZOS)
    edges = edges.filter(ImageFilter.FIND_EDGES)
    pixels = edges.load()
    flat = [pixels[x, y] for y in range(192) for x in range(192)]
    scale = (sum(flat) / len(flat)) or 1.0
    halves = ((range(0, 96), range(0, 96)), (range(0, 96), range(96, 192)),
              (range(96, 192), range(0, 96)), (range(96, 192), range(96, 192)))
    quadrants = [[pixels[x, y] / scale for x in cols for y in rows] for cols, rows in halves]

    def corr(a: list[float], b: list[float]) -> float:
        mean_a = sum(a) / len(a)
        mean_b = sum(b) / len(b)
        var_a = sum((v - mean_a) ** 2 for v in a)
        var_b = sum((v - mean_b) ** 2 for v in b)
        if var_a <= 0 or var_b <= 0:
            return 0.0
        return sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b)) / (var_a * var_b) ** 0.5

    pairs = [corr(quadrants[i], quadrants[j])
             for i in range(4) for j in range(i + 1, 4)]
    return sum(pairs) / len(pairs)


def _has_red_annotation(image: Image.Image) -> bool:
    """Saturated red in a compact block is an arrow or a "call us" sticker.

    An annotated aerial of listing 10679227811 paints 0.86% of the frame red and
    the red pixels fill 41% of their own bounding box; the only other photo with
    red in it (a brick dining room) spreads out at 18% fill.
    """
    thumb = image.convert("RGB").resize((96, 64), Image.LANCZOS)
    pixels = thumb.load()
    hits = [(x, y) for y in range(64) for x in range(96)
            for r, g, b in (pixels[x, y],)
            if r >= 140 and g <= 90 and b <= 90 and r - g >= 90 and r - b >= 90]
    if len(hits) < 96 * 64 * 0.004:
        return False
    xs = [x for x, _ in hits]
    ys = [y for _, y in hits]
    box = (max(xs) - min(xs) + 1) * (max(ys) - min(ys) + 1)
    return len(hits) / box >= 0.30


_GRAPHIC_CACHE: dict[tuple[str, int, int], bool] = {}


def looks_like_graphic(path: Path) -> bool:
    """Floor plans, annotated aerials and paint-swatch collages read badly full-bleed.

    This is a preference, never a hard filter: `pick_photos` still returns
    `count` photos when nothing else is available. Results are cached per
    (path, mtime, size): a listing detail request scores 20 photos twice.
    """
    try:
        stat = path.stat()
    except OSError:
        return True
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _GRAPHIC_CACHE.get(key)
    if cached is not None:
        return cached
    verdict = _score_graphic(path)
    if len(_GRAPHIC_CACHE) > 4096:
        _GRAPHIC_CACHE.clear()
    _GRAPHIC_CACHE[key] = verdict
    return verdict


def _score_graphic(path: Path) -> bool:
    try:
        with Image.open(path) as im:
            width, height = im.size
            if width <= 0 or height <= 0:
                return True
            ratio = width / height
            if ratio < 0.95 or ratio > 2.1:
                return True
            thumb = im.convert("RGB").resize((64, 42), Image.LANCZOS)
            colors = thumb.getcolors(64 * 42) or []
            if colors:
                # A poster or floor plan is mostly one flat colour plus text.
                dominant = max(colors)[0]
                if dominant > 64 * 42 * 0.45:
                    return True
            if _collage_score(im) >= 0.30:
                return True
            if _has_red_annotation(im):
                return True
    except (OSError, VideoError):
        return True
    return False


def _photo_files(photo: dict) -> list[Path]:
    """The files a photo could be cut from, best first.

    The edited version normally wins, but an editor asked to "restyle this room"
    sometimes returns a swatch board of four variants; when that happens the
    original photograph is the better frame.
    """
    candidates = [photo.get("edited_path"), photo.get("path")]
    files: list[Path] = []
    for raw in candidates:
        if raw and Path(raw) not in files:
            files.append(Path(raw))
    return files


def _best_file(photo: dict) -> Path:
    files = [path for path in _photo_files(photo) if path.exists()]
    if not files:
        raise VideoError(f"photo {photo.get('id')!r} has no file on disk")
    for path in files:
        if not looks_like_graphic(path):
            return path
    return files[0]


def _looks_like_graphic(photo: dict) -> bool:
    try:
        return looks_like_graphic(_best_file(photo))
    except VideoError:
        return True


def pick_photos(photos: list[dict], count: int) -> list[dict]:
    """Edited photos first (they are the best-looking), then MLS order.

    Non-photographic graphics sink to the end of the queue rather than being cut.
    """
    count = max(2, min(MAX_SCENES, count))
    ordered = sorted(
        photos,
        key=lambda p: (_looks_like_graphic(p), 0 if p.get("edited_path") else 1,
                       p.get("idx") or 0),
    )
    return ordered[:count]


# --------------------------------------------------------------------------- #
# caption cards
# --------------------------------------------------------------------------- #

def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_FILES.get(weight)
    if path and path.exists():
        return ImageFont.truetype(str(path), size)
    # DejaVu ships with most Linux distributions; PIL's default would be tiny.
    for candidate in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        probe = f"{current} {word}".strip()
        if draw.textlength(probe, font=font) <= max_width or not current:
            current = probe
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:3]


def caption_card(size: tuple[int, int], line: str, sub: str, footer: str,
                 path: Path) -> None:
    """Transparent PNG: bottom scrim, headline, lime badge, small footer."""
    width, height = size
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Scrim: transparent at mid-height, near-opaque behind the type.
    top = int(height * 0.42)
    for y in range(top, height):
        t = (y - top) / max(1, height - top)
        draw.line([(0, y), (width, y)], fill=(0, 0, 0, int(210 * (t ** 1.5))))

    scale = height / 1920
    head_font = _font("semibold", max(28, int(78 * scale)))
    sub_font = _font("semibold", max(18, int(34 * scale)))
    foot_font = _font("regular", max(14, int(26 * scale)))

    margin = int(width * 0.075)
    max_text_width = width - margin * 2

    pad_x, pad_y = int(30 * scale), int(14 * scale)
    sub = sub.strip()
    pill_w = int(draw.textlength(sub, font=sub_font) + pad_x * 2) if sub else 0
    pill_h = int(34 * scale + pad_y * 2)

    footer_h = int(30 * scale) if footer else 0
    footer_y = height - int(height * 0.055) - footer_h
    pill_bottom = footer_y - int(34 * scale)
    pill_top = pill_bottom - pill_h

    head_lines = _wrap(draw, line, head_font, max_text_width)
    line_h = int(head_font.size * 1.14)
    head_bottom = pill_top - int(26 * scale)
    head_top = head_bottom - line_h * len(head_lines)

    for index, text_line in enumerate(head_lines):
        draw.text((margin, head_top + index * line_h), text_line,
                  font=head_font, fill=(255, 255, 255, 255))

    if sub and pill_w:
        draw.rounded_rectangle(
            [margin, pill_top, margin + pill_w, pill_bottom],
            radius=pill_h // 2, fill=(*LIME, 255),
        )
        draw.text((margin + pad_x, pill_top + pad_y - int(2 * scale)), sub,
                  font=sub_font, fill=(*LIME_INK, 255))

    if footer:
        draw.text((margin, footer_y), footer, font=foot_font,
                  fill=(255, 255, 255, 150))

    image.save(path)


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #

def _ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        raise VideoError("ffmpeg is not installed; the reel cannot be rendered")
    return binary


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-6:]
        raise VideoError("ffmpeg failed: " + " | ".join(tail)[:600])


def _scene_clip(photo: Path, overlay: Path, size: tuple[int, int], out: Path,
                zoom_in: bool) -> None:
    width, height = size
    frames = int(SCENE_S * FPS)
    big_w, big_h = width * 2, height * 2
    # Zoom 1.00 -> 1.09 (or the reverse), centred, so the frame drifts slowly.
    z_expr = (f"1+0.09*on/{frames}" if zoom_in else f"1.09-0.09*on/{frames}")
    chain = (
        f"[0:v]scale={big_w}:{big_h}:force_original_aspect_ratio=increase,"
        f"crop={big_w}:{big_h},"
        f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={width}x{height}:fps={FPS},setsar=1[bg];"
        # The card must fade out before the cut, so two cards never overlap mid-xfade.
        f"[1:v]format=rgba,fade=t=in:st=0.10:d=0.25:alpha=1,"
        f"fade=t=out:st={SCENE_S - 0.45:.2f}:d=0.35:alpha=1[fg];"
        f"[bg][fg]overlay=0:0:format=auto,format=yuv420p[v]"
    )
    _run([
        _ffmpeg(), "-y", "-loglevel", "error",
        "-i", str(photo),
        # The card is a still, so loop it: a single-frame input would let `fade`
        # sample alpha once (at t=0) and hold that transparent frame all scene.
        "-loop", "1", "-framerate", str(FPS), "-t", f"{SCENE_S:.2f}", "-i", str(overlay),
        "-filter_complex", chain, "-map", "[v]",
        "-frames:v", str(frames), "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", str(out),
    ])


def _music_bed(style: str, seconds: float, out: Path) -> None:
    """A quiet synthesized pad. No licensed audio is bundled with this repo."""
    spec = MUSIC_STYLES.get(style, MUSIC_STYLES["warm"])
    chord = spec["chord"]
    inputs: list[str] = []
    for freq in chord:
        inputs += ["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={seconds:.2f}"]
    fade_out_at = max(0.0, seconds - 1.4)
    _run([
        _ffmpeg(), "-y", "-loglevel", "error", *inputs,
        "-filter_complex",
        f"[0:a][1:a][2:a]amix=inputs=3:normalize=1,"
        f"tremolo=f={spec['tremolo']}:d=0.25,"
        f"volume=0.22,afade=t=in:st=0:d=1.2,"
        f"afade=t=out:st={fade_out_at:.2f}:d=1.4[a]",
        "-map", "[a]", "-c:a", "aac", "-b:a", "128k", str(out),
    ])


def photo_file(photo: dict | Path) -> Path:
    """The file to cut from: the edited version when there is one, else the original.

    Falls back to the original when the edit is missing or is a swatch board, so
    the frame that gets cut is the same one `pick_photos` ranked.
    """
    if isinstance(photo, Path):
        return photo
    return _best_file(photo)


def render_reel(photos: list[dict | Path], scenes: list[dict], fmt: str, music: str,
                footer: str, out: Path, poster: Path,
                on_stage=None) -> dict:
    """Cut the reel. Returns {width, height, seconds, scenes}."""
    size = FORMATS.get(fmt)
    if not size:
        raise VideoError(f"unknown format {fmt!r}")
    if len(photos) < 2:
        raise VideoError("a reel needs at least two photos")
    _ffmpeg()

    scenes = scenes[: len(photos)]
    # Progress runs 0..1 across the whole render: the scenes fill (1..n)/(n+3),
    # the join and the encode take the last two slots. Both counters start at 1
    # so the first scene (0.125 at n=5) stays above the 0.05 "Planning" tick the
    # caller already reported — otherwise the UI percentage visibly drops back
    # to zero the moment rendering starts.
    slots = len(photos) + 3
    work = Path(tempfile.mkdtemp(prefix="ams-reel-"))
    try:
        clips: list[Path] = []
        for index, (photo, scene) in enumerate(zip(photos, scenes)):
            overlay = work / f"card_{index:02d}.png"
            caption_card(size, scene.get("line") or "", scene.get("sub") or "",
                         footer, overlay)
            clip = work / f"clip_{index:02d}.mp4"
            if on_stage:
                on_stage(f"Rendering scene {index + 1} of {len(photos)}",
                         (index + 1) / slots)
            _scene_clip(photo_file(photo), overlay, size, clip, zoom_in=index % 2 == 0)
            clips.append(clip)

        if on_stage:
            on_stage("Joining the cuts", (len(photos) + 1) / slots)

        total = len(clips) * SCENE_S - (len(clips) - 1) * FADE_S
        audio = work / "bed.m4a"
        _music_bed(music, total, audio)

        inputs: list[str] = []
        for clip in clips:
            inputs += ["-i", str(clip)]
        inputs += ["-i", str(audio)]

        # Chain the cross-fades: offset_k = k * (scene - fade).
        chain = ""
        last = "[0:v]"
        offset = 0.0
        for index in range(1, len(clips)):
            offset += SCENE_S - FADE_S
            label = f"[v{index}]" if index < len(clips) - 1 else "[vout]"
            chain += (f"{last}[{index}:v]xfade=transition=fade:duration={FADE_S}:"
                      f"offset={offset:.3f}{label};")
            last = label
        chain = chain.rstrip(";")

        if on_stage:
            on_stage("Encoding the MP4", (len(photos) + 2) / slots)

        _run([
            _ffmpeg(), "-y", "-loglevel", "error", *inputs,
            "-filter_complex", chain,
            "-map", "[vout]", "-map", f"{len(clips)}:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(out),
        ])

        _run([
            _ffmpeg(), "-y", "-loglevel", "error",
            "-ss", "0.6", "-i", str(out), "-frames:v", "1",
            "-q:v", "3", str(poster),
        ])
    finally:
        shutil.rmtree(work, ignore_errors=True)

    return {
        "width": size[0],
        "height": size[1],
        "seconds": round(total, 2),
        "scenes": len(clips),
    }
