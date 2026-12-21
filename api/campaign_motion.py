"""Designed motion for the five-second campaign teaser. Local only: no GPU, no model.

Every frame is drawn with Pillow from the day's own script: the cover line, the
point and its supporting sentence, and the call to action. The motion is part of
the design (type settles in, a progress ring sweeps, a lime glow drifts, a beat
bar fills), so nothing is generated and no lettering can appear that the script
did not write. Frames are piped to ffmpeg as raw RGB and encoded to H.264.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import campaign_video as cards
from .campaign_model import PREVIEW_FPS, PREVIEW_HEIGHT, PREVIEW_SECONDS, PREVIEW_WIDTH, preview_fingerprint

VERSION = "motion-v1"
MODE = "motion"
LABEL = "Motion teaser · branded from your script"

W, H = cards.CARD_W, cards.CARD_H  # drawn at 2x, scaled down on encode
M = cards.MARGIN
MUTED = (196, 198, 206)
GLOW_PAD = 160  # headroom so the glow can drift without an edge showing
EDGE_FADE_FRAMES = 8


def fingerprint(agent_name: str, day: dict) -> str:
    """Same inputs as the card teaser, plus the renderer version so the two never share a cache entry."""
    return hashlib.sha256(f"{VERSION}:{preview_fingerprint(agent_name, day)}".encode()).hexdigest()[:16]


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text or "") if part.strip()]


def scenes_copy(day: dict, agent_name: str) -> dict:
    """The three beats, lifted from the day's own script without rewording it."""
    creative = day.get("creative") or {}
    scenes = [scene for scene in creative.get("scenes") or [] if isinstance(scene, dict)]
    point_scene = scenes[1] if len(scenes) > 1 else (scenes[0] if scenes else {})
    cta = str(creative.get("cta") or "Save this for later")
    close_head, _, close_rest = cta.partition(" and ")
    return {
        "cover": str(creative.get("cover") or creative.get("hook") or day.get("objective") or ""),
        "pill": str((scenes[0].get("overlay") if scenes else "") or ""),
        "point": str(point_scene.get("overlay") or ""),
        "support": next(iter(_sentences(point_scene.get("spoken") or "")[1:2]), ""),
        "close": close_head.rstrip(".,"),
        "close_rest": close_rest.strip(),
        "name": cards._clean_text(agent_name, 120),
    }


# --------------------------------------------------------------------------- #
# backgrounds, computed once
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=1)
def _base() -> Image.Image:
    ramp = Image.new("RGB", (1, H))
    pixels = ramp.load()
    for y in range(H):
        t = y / max(1, H - 1)
        pixels[0, y] = tuple(
            round(cards.INK_SOFT[c] + (cards.INK_DEEP[c] - cards.INK_SOFT[c]) * t) for c in range(3)
        )
    return ramp.resize((W, H), Image.BILINEAR).convert("RGBA")


@lru_cache(maxsize=1)
def _glow() -> Image.Image:
    gw, gh = W + 2 * GLOW_PAD, H + 2 * GLOW_PAD
    small = Image.new("L", (gw // 6, gh // 6), 0)
    ImageDraw.Draw(small).ellipse(
        [gw / 12 - W * 0.62 / 6, gh * 0.30 / 6 - W * 0.62 / 6,
         gw / 12 + W * 0.62 / 6, gh * 0.30 / 6 + W * 0.62 / 6], fill=255)
    mask = small.resize((gw, gh), Image.BILINEAR).filter(ImageFilter.GaussianBlur(40))
    layer = Image.new("RGBA", (gw, gh), (*cards.LIME, 0))
    layer.putalpha(mask.point(lambda v: int(v * 0.16)))
    return layer


@lru_cache(maxsize=1)
def _scrim() -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    top = int(H * 0.42)
    for y in range(top, H):
        t = (y - top) / max(1, H - top)
        draw.line([(0, y), (W, y)], fill=(*cards.INK, int(200 * t ** 1.4)))
    return layer


def _frame_base(seconds: float) -> Image.Image:
    angle = 2 * math.pi * seconds / 5.0
    dx = int(GLOW_PAD * 0.5 * math.sin(angle))
    dy = int(GLOW_PAD * 0.3 * math.cos(angle))
    frame = _base().copy()
    frame.alpha_composite(_glow().crop((GLOW_PAD + dx, GLOW_PAD + dy,
                                        GLOW_PAD + dx + W, GLOW_PAD + dy + H)))
    frame.alpha_composite(_scrim())
    return frame


# --------------------------------------------------------------------------- #
# motion helpers
# --------------------------------------------------------------------------- #

def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _settle(frame: int, start: int, *, dur: int = 14, rise: int = 70) -> tuple[float, float]:
    """(vertical offset, opacity) for an element that eases into place."""
    p = _ease((frame - start) / dur)
    return (1 - p) * rise, p


def _reveal(draw, lines, font, x, top, line_h, rgb, frame, start, *, stagger=5, rise=70):
    for i, line in enumerate(lines):
        dy, alpha = _settle(frame, start + i * stagger, rise=rise)
        if alpha > 0:
            draw.text((x, top + i * line_h + dy), line, font=font, fill=(*rgb, int(255 * alpha)))


def _block(draw, text, weight, max_size, min_size, max_lines, line_scale):
    font, lines = cards._fit(draw, text, weight, max_size=max_size, min_size=min_size,
                             max_width=W - 2 * M, max_lines=max_lines)
    return font, lines, round(font.size * line_scale)


# --------------------------------------------------------------------------- #
# the three beats
# --------------------------------------------------------------------------- #

def _draw_opening(draw, frame, length, copy):
    font, lines, line_h = _block(draw, copy["cover"], "bold", 150, 76, 3, 1.1)
    top = round(H * 0.40 - line_h * len(lines) / 2)
    _reveal(draw, lines, font, M, top, line_h, cards.WHITE, frame, start=4)
    if copy["pill"]:
        pill_font = cards._font("bold", 40)
        text = cards._ellipsize(draw, copy["pill"], pill_font, W - 2 * M - 120)
        pill_w = int(draw.textlength(text, font=pill_font)) + 88
        pill_h = int(pill_font.size + 36)
        dy, alpha = _settle(frame, 24, rise=30)
        if alpha > 0:
            y = top + line_h * len(lines) + 56 + dy
            draw.rounded_rectangle([M, y, M + pill_w, y + pill_h], radius=pill_h // 2,
                                   fill=(*cards.LIME, int(255 * alpha)))
            draw.text((M + 44, y + pill_h / 2), text, font=pill_font,
                      fill=(*cards.LIME_INK, int(255 * alpha)), anchor="lm")


def _draw_point(draw, frame, length, copy):
    cx, cy, r = W * 0.5, H * 0.30, W * 0.24
    box = [cx - r, cy - r, cx + r, cy + r]
    draw.ellipse(box, outline=(*cards.LIME, 40), width=6)
    sweep = _ease(frame / max(1, length - 10))
    if sweep > 0:
        draw.arc(box, start=-90, end=-90 + 360 * sweep, fill=(*cards.LIME, 255), width=18)
        angle = math.radians(-90 + 360 * sweep)
        dot_x, dot_y = cx + r * math.cos(angle), cy + r * math.sin(angle)
        draw.ellipse([dot_x - 14, dot_y - 14, dot_x + 14, dot_y + 14], fill=(*cards.LIME, 255))

    font, lines, line_h = _block(draw, copy["point"], "semibold", 112, 58, 3, 1.16)
    top = round(H * 0.50)
    _reveal(draw, lines, font, M, top, line_h, cards.WHITE, frame, start=6)
    if copy["support"]:
        sub_font = cards._font("semibold", 46)
        sub_lines = cards._wrap(draw, copy["support"], sub_font, W - 2 * M)
        _reveal(draw, sub_lines, sub_font, M, top + line_h * len(lines) + 48,
                round(sub_font.size * 1.3), MUTED, frame, start=16, stagger=6, rise=40)


def _draw_close(draw, frame, length, copy):
    font, lines, line_h = _block(draw, copy["close"], "bold", 96, 54, 3, 1.12)
    top = round(H * 0.40)
    _reveal(draw, lines, font, M, top, line_h, cards.WHITE, frame, start=3)
    if copy["close_rest"]:
        sub_font = cards._font("semibold", 46)
        sub_lines = cards._wrap(draw, copy["close_rest"], sub_font, W - 2 * M)
        _reveal(draw, sub_lines, sub_font, M, top + line_h * len(lines) + 40,
                round(sub_font.size * 1.3), MUTED, frame, start=12, stagger=6, rise=40)
    dy, alpha = _settle(frame, 20, rise=40)
    if alpha > 0 and copy["name"]:
        y = round(H * 0.74 + dy)
        box = 110
        draw.rounded_rectangle([M, y, M + box, y + box], radius=30,
                               fill=(*cards.LIME, int(255 * alpha)))
        draw.text((M + box / 2, y + box / 2), cards._initials(copy["name"]),
                  font=cards._font("bold", 52), fill=(*cards.LIME_INK, int(255 * alpha)),
                  anchor="mm")
        name_font = cards._font("semibold", 54)
        name = cards._ellipsize(draw, copy["name"], name_font, W - 2 * M - box - 36)
        draw.text((M + box + 36, y + box / 2), name, font=name_font,
                  fill=(255, 255, 255, int(255 * alpha)), anchor="lm")


_BEATS = {"opening": _draw_opening, "point": _draw_point, "close": _draw_close}


def _chrome(draw, index, beats, day_no, name, show_name):
    gap = 14
    seg = (W - 2 * M - gap * (len(beats) - 1)) / len(beats)
    y = 96
    for i, (start, length, _) in enumerate(beats):
        x0 = M + i * (seg + gap)
        draw.rounded_rectangle([x0, y, x0 + seg, y + 8], radius=4, fill=(255, 255, 255, 46))
        progress = min(1.0, max(0.0, (index - start) / length))
        if progress > 0:
            draw.rounded_rectangle([x0, y, x0 + seg * progress, y + 8], radius=4,
                                   fill=(*cards.LIME, 255))
    if day_no:
        draw.text((M, y + 50), f"DAY {day_no}", font=cards._font("semibold", 34),
                  fill=(*MUTED, 255))
    if show_name and name:
        draw.text((M, H - 170), name, font=cards._font("semibold", 40), fill=(255, 255, 255, 150))


def _render_frame(index, beats, copy, day_no):
    frame = _frame_base(index / PREVIEW_FPS)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    chrome_draw = ImageDraw.Draw(layer)
    current = "close"
    for start, length, layout in beats:
        if start <= index < start + length:
            current = layout
            card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            card_draw = ImageDraw.Draw(card)
            position = index - start
            _BEATS[layout](card_draw, position, length, copy)
            # Each beat fades out before the next one starts, so no two sets of
            # type ever overlap.
            fade = min(1.0, (length - position) / EDGE_FADE_FRAMES)
            if fade < 1:
                card.putalpha(card.getchannel("A").point(lambda v, k=fade: int(v * k)))
            layer.alpha_composite(card)
            break
    _chrome(chrome_draw, index, beats, day_no, copy["name"], show_name=current != "close")
    frame.alpha_composite(layer)
    return frame


# --------------------------------------------------------------------------- #
# the public render
# --------------------------------------------------------------------------- #

def render_motion_preview(day: dict, agent_name: str, output_dir: Path, on_stage=None) -> dict:
    if not isinstance(day, dict):
        raise cards.VideoPreviewError("A campaign day is required to render a teaser")
    spec = cards.teaser_spec(day, agent_name)
    copy = scenes_copy(day, agent_name)
    key = fingerprint(agent_name, day)
    day_no = day.get("day")

    ffmpeg = cards._binary("ffmpeg", "motion teaser")
    cards._binary("ffprobe", "verify")
    output_dir.mkdir(parents=True, exist_ok=True)
    video_path = output_dir / f"{key}.mp4"
    poster_path = output_dir / f"{key}.jpg"

    total = round(PREVIEW_SECONDS * PREVIEW_FPS)
    beats = [(round(t["start"] * PREVIEW_FPS), round(t["seconds"] * PREVIEW_FPS), t["layout"])
             for t in spec["timings"]]

    work = Path(tempfile.mkdtemp(prefix=f".motion-{key}-", dir=str(output_dir)))
    try:
        encoded = work / "teaser.mp4"
        process = subprocess.Popen(
            [ffmpeg, "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{PREVIEW_WIDTH}x{PREVIEW_HEIGHT}",
             "-r", str(PREVIEW_FPS), "-i", "-",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(encoded)],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        try:
            for index in range(total):
                frame = _render_frame(index, beats, copy, day_no)
                small = frame.resize((PREVIEW_WIDTH, PREVIEW_HEIGHT), Image.Resampling.LANCZOS)
                process.stdin.write(small.convert("RGB").tobytes())
                if on_stage and index % 30 == 0:
                    on_stage("Drawing the teaser", round(0.1 + 0.8 * index / total, 3))
        except BrokenPipeError:
            pass  # ffmpeg exited early; its stderr explains why below
        finally:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
        stderr = process.stderr.read().decode("utf-8", "replace")
        if process.wait() != 0:
            raise cards.VideoPreviewError(f"The motion teaser did not encode: {stderr.strip()[-300:]}")

        probe = cards._verify(encoded, PREVIEW_SECONDS)
        cards._poster(encoded, work / "poster.jpg")
        os.replace(encoded, video_path)
        os.replace(work / "poster.jpg", poster_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    return {
        "videoPath": str(video_path.resolve()),
        "posterPath": str(poster_path.resolve()),
        "width": probe["width"],
        "height": probe["height"],
        "seconds": probe["duration"],
        "fps": PREVIEW_FPS,
        "mode": MODE,
        "label": LABEL,
        "fingerprint": key,
        "cards": spec["cards"],
    }
