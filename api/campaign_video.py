"""The five-second campaign teaser: branded cards, rendered by ffmpeg.

`video.py` cuts a reel out of a listing's photographs. This module is the
campaign counterpart and deliberately shares none of its state: it reuses the
same *patterns* (Geist fonts with the DejaVu fallback, Pillow text cards, an
argument-array ffmpeg call with a shell disabled, a poster frame lifted from the
finished file), so the listing reel keeps rendering exactly as it did before.

There are no photos, no clips, no network call and no model call here. Every
frame is a card drawn from `campaign_model.teaser_cards`, which means the teaser
renders for an agent who has no media at all and for a machine that holds no
credentials. The text never reaches a filter expression: Pillow rasterizes it
into a PNG and ffmpeg only scales and fades that PNG, which is the existing,
safe pattern.

The rule the specs insist on: a 25-second narration cannot be honest in five
seconds. The teaser shows the hook, one visual point and the close; the full
script stays in the recording guide.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config
from .campaign_model import (
    PREVIEW_FPS,
    PREVIEW_HEIGHT,
    PREVIEW_LABEL,
    PREVIEW_MODE,
    PREVIEW_SECONDS,
    PREVIEW_WIDTH,
    preview_fingerprint,
    teaser_cards,
)

# --------------------------------------------------------------------------- #
# geometry and palette
# --------------------------------------------------------------------------- #

# Cards are drawn at 2x and scaled down by ffmpeg, which is what keeps type
# crisp without asking ffmpeg to composite text.
SCALE = 2
CANVAS = (PREVIEW_WIDTH * SCALE, PREVIEW_HEIGHT * SCALE)
CARD_W, CARD_H = CANVAS
MARGIN = round(CARD_W * 0.098)  # keep 7.5% safe even at the tight end of zoompan

INK = (14, 14, 12)  # `video.py` INK, the near-black canvas
INK_SOFT = (26, 26, 22)  # the top of the gradient
INK_DEEP = (9, 9, 8)  # the bottom of the gradient
LIME = (220, 247, 99)  # `video.py` LIME, the accent
LIME_INK = (29, 38, 0)  # type on lime
WHITE = (255, 255, 255)

# Card 1 is the hook, card 2 holds the middle for two seconds, card 3 is the
# close and holds to the last frame. 45 + 60 + 45 frames at 30 fps is exactly
# 5.0 s, which is what the contract and the ffprobe check both expect.
CARD_SECONDS = (1.5, 2.0, 1.5)
TRANSITION_S = 0.18  # a dip through black between cards, not an xfade

TIMEOUT_S = 90
KIND_LABELS = {
    "opening": "Opening",
    "point": "One point",
    "close": "Close",
}

FONT_DIR = config.API_DIR / "assets"
FONT_FILES = {
    "regular": FONT_DIR / "Geist-Regular.ttf",
    "semibold": FONT_DIR / "Geist-SemiBold.ttf",
    "bold": FONT_DIR / "Geist-Bold.ttf",
}


class VideoPreviewError(RuntimeError):
    """The teaser could not be rendered. The message is shown to the agent."""


# --------------------------------------------------------------------------- #
# text
# --------------------------------------------------------------------------- #

_EMOJI_CATEGORIES = frozenset({"So", "Cs", "Co", "Cn", "Cf"})


def _clean_text(value: Any, limit: int = 240) -> str:
    """Whitespace-collapsed, glyph-safe text.

    Dropped categories are the ones a font has no glyph for anyway: emoji and
    other "symbol, other" (So), private use, unassigned, and the zero-width
    joiners (Cf) that glue emoji sequences together. Everything a caption
    legitimately uses -- letters, marks, punctuation, currency -- survives.
    """
    text = str(value or "")
    kept: list[str] = []
    for char in text:
        if char in "\n\r\t":
            kept.append(" ")
            continue
        if unicodedata.category(char) in _EMOJI_CATEGORIES:
            continue
        kept.append(char)
    return " ".join("".join(kept).split())[:limit].strip()


@lru_cache(maxsize=128)
def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(8, int(size))
    path = FONT_FILES.get(weight)
    if path and path.exists():
        return ImageFont.truetype(str(path), size)
    # DejaVu ships with most Linux distributions; PIL's default would be tiny.
    for candidate in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _measure(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return draw.textlength(text, font=font)


def _split_long_word(draw: ImageDraw.ImageDraw, word: str, font, max_width: int) -> list[str]:
    """Break a single word that cannot fit a line, so nothing ever overflows."""
    pieces: list[str] = []
    current = ""
    for char in word:
        probe = current + char
        if not current or _measure(draw, probe, font) <= max_width:
            current = probe
        else:
            pieces.append(current)
            current = char
    if current:
        pieces.append(current)
    return pieces


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    """Greedy wrap with no line cap: callers decide how many lines they can show."""
    words: list[str] = []
    for word in text.split():
        if _measure(draw, word, font) <= max_width:
            words.append(word)
        else:
            words.extend(_split_long_word(draw, word, font, max_width))
    lines: list[str] = []
    current = ""
    for word in words:
        probe = f"{current} {word}".strip()
        if _measure(draw, probe, font) <= max_width or not current:
            current = probe
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _ellipsize(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if _measure(draw, text, font) <= max_width:
        return text
    clipped = text
    while clipped and _measure(draw, clipped + "…", font) > max_width:
        clipped = clipped[:-1]
    clipped = clipped.rstrip(" ,.;:—-")
    return f"{clipped}…" if clipped else "…"


def _fit(draw: ImageDraw.ImageDraw, text: str, weight: str, *, max_size: int, min_size: int,
         max_width: int, max_lines: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """The largest size at which `text` fits `max_lines` of `max_width`.

    Shrinks first, then truncates at a word boundary: an overflowing card is a
    failed card, and a card that silently clips a headline is worse than one
    that shortens it.
    """
    size = max_size
    while size >= min_size:
        font = _font(weight, size)
        lines = _wrap(draw, text, font, max_width)
        if lines and len(lines) <= max_lines:
            return font, lines
        size -= 4
    font = _font(weight, min_size)
    lines = _wrap(draw, text, font, max_width)[:max_lines] or [""]
    lines[-1] = _ellipsize(draw, lines[-1], font, max_width)
    return font, lines


def _draw_tracked(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font,
                  fill, tracking: int) -> float:
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=font, fill=fill, anchor="lm")
        x += _measure(draw, char, font) + tracking
    return x


def _tracked_width(draw: ImageDraw.ImageDraw, text: str, font, tracking: int) -> float:
    if not text:
        return 0.0
    return sum(_measure(draw, char, font) for char in text) + tracking * (len(text) - 1)


def _initials(name: str) -> str:
    words = [word.strip("'’.,-") for word in name.replace("-", " ").split()]
    letters = [word[0] for word in words if word and word[0].isalnum()][:2]
    return "".join(letters).upper()


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


# --------------------------------------------------------------------------- #
# planning (pure: no ffmpeg, no files)
# --------------------------------------------------------------------------- #

_FALLBACK_LINES = ("Today's work", "How it's done", "Follow along")


def _plan(day: dict, agent_name: str) -> list[dict]:
    """The three cards, after the presentation rules are applied.

    `teaser_cards` owns what the cards *say*; this function only resolves empty
    fields so the storyboard the UI shows is the thing that gets drawn. The
    fingerprint is not derived from this, so resolving an empty card never
    invalidates a preview that already exists.
    """
    name = _clean_text(agent_name, 120)
    resolved: list[dict] = []
    for index, card in enumerate(teaser_cards(day if isinstance(day, dict) else {}, name)):
        label = _clean_text(card.get("label"), 40) or KIND_LABELS["opening"]
        headline = _clean_text(card.get("headline"), 240)
        overlay = _clean_text(card.get("overlay"), 240)
        if not headline:
            # An empty headline falls back to the overlay, which then stops
            # being a badge -- printing it twice would read as a stutter.
            headline, overlay = overlay, ""
        if not headline:
            headline = name or _FALLBACK_LINES[index % len(_FALLBACK_LINES)]
        if overlay and _norm(overlay) == _norm(headline):
            overlay = ""
        resolved.append({"label": label, "headline": headline, "overlay": overlay})
    return resolved


def _layout_for(index: int, total: int) -> str:
    if total <= 1 or index == 0:
        return "opening"
    if index == total - 1:
        return "close"
    return "point"


def _seconds_for(total: int) -> tuple[float, ...]:
    if total == 3:
        return CARD_SECONDS
    # `teaser_cards` always returns three; this keeps an unexpected length
    # renderable rather than crashing, and the sum still lands on the contract's
    # duration.
    weights = [1.5] + [2.0] * max(0, total - 2) + [1.5]
    weights = weights[:total] if total > 1 else [1.0]
    scale = PREVIEW_SECONDS / sum(weights)
    exact = [round(w * scale, 3) for w in weights]
    exact[-1] = round(PREVIEW_SECONDS - sum(exact[:-1]), 3)
    return tuple(exact)


def teaser_spec(day: dict, agent_name: str) -> dict:
    """What `render_preview` will produce, without touching ffmpeg.

    Pure and cheap, so the UI can show the storyboard and the exact lengths
    before anyone presses Render.
    """
    cards = _plan(day, agent_name)
    seconds = _seconds_for(len(cards))
    start = 0.0
    timings: list[dict] = []
    for index, length in enumerate(seconds):
        timings.append({
            "index": index,
            "layout": _layout_for(index, len(cards)),
            "start": round(start, 3),
            "end": round(start + length, 3),
            "seconds": round(length, 3),
        })
        start += length
    return {
        "mode": PREVIEW_MODE,
        "label": PREVIEW_LABEL,
        "width": PREVIEW_WIDTH,
        "height": PREVIEW_HEIGHT,
        "fps": PREVIEW_FPS,
        "seconds": round(sum(seconds), 3),
        "audio": False,
        "fingerprint": preview_fingerprint(agent_name, day if isinstance(day, dict) else {}),
        "agentName": _clean_text(agent_name, 120),
        "cards": cards,
        "timings": timings,
        "source": "branded text cards drawn with Pillow and rendered by ffmpeg; "
                  "no photos, clips or narration",
    }


# --------------------------------------------------------------------------- #
# drawing
# --------------------------------------------------------------------------- #

def _background(glow_at: tuple[float, float], glow_radius: float) -> Image.Image:
    """Ink gradient plus one soft lime glow. Fixed, not random: the same day
    must always produce the same poster."""
    ramp = Image.new("RGB", (1, CARD_H))
    pixels = ramp.load()
    for y in range(CARD_H):
        t = y / max(1, CARD_H - 1)
        pixels[0, y] = tuple(
            round(INK_SOFT[channel] + (INK_DEEP[channel] - INK_SOFT[channel]) * t)
            for channel in range(3)
        )
    image = ramp.resize((CARD_W, CARD_H), Image.BILINEAR).convert("RGBA")

    # The glow is drawn at 1/6 scale and blurred there: a 2.5K Gaussian blur
    # costs real time and a blurred low-res disc scaled up is indistinguishable.
    small = (max(1, CARD_W // 6), max(1, CARD_H // 6))
    mask = Image.new("L", small, 0)
    mask_draw = ImageDraw.Draw(mask)
    cx, cy, radius = glow_at[0] / 6, glow_at[1] / 6, glow_radius / 6
    # 38/255 is a whisper of lime: enough to keep the canvas from reading flat
    # black, weak enough that it stays ink rather than turning olive.
    mask_draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=38)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1.0, radius / 2))).resize(CANVAS, Image.LANCZOS)

    layer = Image.new("RGBA", CANVAS, (*LIME, 255))
    layer.putalpha(mask)
    return Image.alpha_composite(image, layer)


def _corner_marks(draw: ImageDraw.ImageDraw) -> None:
    """Two thin viewfinder corners: enough to read as designed, not decorated."""
    length, thickness, pad = 44, 3, round(MARGIN * 0.55)
    ink = (*LIME, 70)
    draw.line([(pad, pad), (pad + length, pad)], fill=ink, width=thickness)
    draw.line([(pad, pad), (pad, pad + length)], fill=ink, width=thickness)
    draw.line([(CARD_W - pad, CARD_H - pad), (CARD_W - pad - length, CARD_H - pad)],
              fill=ink, width=thickness)
    draw.line([(CARD_W - pad, CARD_H - pad), (CARD_W - pad, CARD_H - pad - length)],
              fill=ink, width=thickness)


def _kicker(draw: ImageDraw.ImageDraw, index: int, total: int, label: str) -> int:
    """`02 / ONE POINT` with a lime dot. Returns the y the kicker occupies."""
    y = round(CARD_H * 0.105)
    dot = 15
    draw.rounded_rectangle([MARGIN, y - dot // 2, MARGIN + dot, y + dot // 2],
                           radius=dot // 2, fill=(*LIME, 255))
    font = _font("regular", 30)
    text = f"{index + 1:02d} / {label.upper()}"
    _draw_tracked(draw, (MARGIN + dot + 22, y), text, font, (255, 255, 255, 150), tracking=5)
    return y


def _footer(draw: ImageDraw.ImageDraw, index: int, total: int, agent_name: str,
            *, show_name: bool) -> None:
    rule_y = round(CARD_H * 0.885)
    draw.line([(MARGIN, rule_y), (CARD_W - MARGIN, rule_y)], fill=(255, 255, 255, 30), width=2)

    text_y = rule_y + 46
    counter = f"{index + 1:02d} / {total:02d}"
    counter_font = _font("regular", 28)
    draw.text((CARD_W - MARGIN, text_y), counter, font=counter_font,
              fill=(255, 255, 255, 120), anchor="rm")

    if show_name and agent_name:
        # The name shares this line with the counter, so it gets only the room
        # the counter leaves. A 96-character agency name must never run through
        # the "02 / 03": it shrinks, then truncates at a word.
        tracking = 3
        room = max(1, (CARD_W - MARGIN) - round(_measure(draw, counter, counter_font)) - 56 - MARGIN)
        font = _font("semibold", 30)
        text = agent_name.upper()
        width = _tracked_width(draw, text, font, tracking)
        if width > room:
            font = _font("semibold", 24)
            tracking = 2
            text = _ellipsize(draw, text, font, room - tracking * 4)
            if _tracked_width(draw, text, font, tracking) > room:
                text = _ellipsize(draw, text, font, room)
                tracking = 0
        _draw_tracked(draw, (MARGIN, text_y), text, font, (255, 255, 255, 165), tracking)

    # Progress ticks: where this card sits in the cut.
    bar_w, bar_h, gap = 46, 8, 14
    y = round(CARD_H * 0.947)
    for slot in range(total):
        x = MARGIN + slot * (bar_w + gap)
        active = slot == index
        draw.rounded_rectangle([x, y, x + bar_w, y + bar_h], radius=bar_h // 2,
                               fill=(*LIME, 255) if active else (255, 255, 255, 45))


def _pill(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, font, *,
          pad_x: int, pad_y: int, fill, ink) -> int:
    width = int(_measure(draw, text, font))
    height = int(font.size + pad_y * 2)
    draw.rounded_rectangle([x, y, x + width + pad_x * 2, y + height],
                           radius=height // 2, fill=fill)
    draw.text((x + pad_x, y + height // 2), text, font=font, fill=ink, anchor="lm")
    return height


def _arrow(draw: ImageDraw.ImageDraw, x: int, cy: int, length: int, ink, thickness: int = 4) -> None:
    """A drawn arrow, because a font may not carry U+2192."""
    draw.line([(x, cy), (x + length, cy)], fill=ink, width=thickness)
    head = length // 3
    draw.line([(x + length - head, cy - head // 2), (x + length, cy)], fill=ink, width=thickness)
    draw.line([(x + length - head, cy + head // 2), (x + length, cy)], fill=ink, width=thickness)


def _draw_opening(image: Image.Image, draw: ImageDraw.ImageDraw, card: dict, index: int,
                  total: int, agent_name: str) -> None:
    _kicker(draw, index, total, card["label"])
    max_width = CARD_W - MARGIN * 2
    font, lines = _fit(draw, card["headline"], "bold", max_size=150, min_size=76,
                       max_width=max_width, max_lines=3)

    overlay = card["overlay"]
    pill_font = pill_text = None
    pill_h = 0
    if overlay:
        pill_font = _font("bold", 34)
        pill_text = _ellipsize(draw, overlay, pill_font, max_width - 96)
        pill_h = int(pill_font.size + 40)

    line_h = round(font.size * 1.1)
    block_h = line_h * len(lines) + (pill_h + 38 if pill_text else 0)
    top = round(CARD_H * 0.46 - block_h / 2)
    top = max(top, round(CARD_H * 0.20))
    top = min(top, round(CARD_H * 0.885) - block_h - 90)

    for offset, line in enumerate(lines):
        draw.text((MARGIN, top + offset * line_h), line, font=font, fill=(*WHITE, 255))

    if pill_text:
        _pill(draw, MARGIN, top + line_h * len(lines) + 38, pill_text, pill_font,
              pad_x=44, pad_y=20, fill=(*LIME, 255), ink=(*LIME_INK, 255))

    _footer(draw, index, total, agent_name, show_name=True)


def _draw_point(image: Image.Image, draw: ImageDraw.ImageDraw, card: dict, index: int,
                total: int, agent_name: str) -> None:
    # A single large ring, low contrast, so the middle card has its own posture.
    ring = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    ring_draw = ImageDraw.Draw(ring)
    cx, cy, radius = round(CARD_W * 0.92), round(CARD_H * 0.30), round(CARD_W * 0.46)
    ring_draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                      outline=(*LIME, 40), width=4)
    ring_draw.ellipse([cx - radius + 46, cy - radius + 46, cx + radius - 46, cy + radius - 46],
                      outline=(*LIME, 18), width=2)
    image.alpha_composite(ring)

    _kicker(draw, index, total, card["label"])
    max_width = CARD_W - MARGIN * 2
    font, lines = _fit(draw, card["headline"], "semibold", max_size=112, min_size=58,
                       max_width=max_width, max_lines=4)

    rule_w, rule_h, rule_gap = 96, 7, 46
    line_h = round(font.size * 1.16)
    block_h = rule_h + rule_gap + line_h * len(lines)
    top = round(CARD_H * 0.48 - block_h / 2)
    top = max(top, round(CARD_H * 0.22))

    draw.rounded_rectangle([MARGIN, top, MARGIN + rule_w, top + rule_h],
                           radius=rule_h // 2, fill=(*LIME, 255))
    text_top = top + rule_h + rule_gap
    for offset, line in enumerate(lines):
        draw.text((MARGIN, text_top + offset * line_h), line, font=font,
                  fill=(255, 255, 255, 235))

    _footer(draw, index, total, agent_name, show_name=True)


def _draw_close(image: Image.Image, draw: ImageDraw.ImageDraw, card: dict, index: int,
                total: int, agent_name: str) -> None:
    _kicker(draw, index, total, card["label"])
    max_width = CARD_W - MARGIN * 2
    font, lines = _fit(draw, card["headline"], "bold", max_size=96, min_size=54,
                       max_width=max_width, max_lines=3)

    line_h = round(font.size * 1.12)
    block_h = line_h * len(lines)
    top = round(CARD_H * 0.42 - block_h / 2)
    top = max(top, round(CARD_H * 0.22))
    top = min(top, round(CARD_H * 0.72) - block_h)
    for offset, line in enumerate(lines):
        draw.text((MARGIN, top + offset * line_h), line, font=font, fill=(*WHITE, 255))

    # Signature row: monogram plus name. The overlay is the agent's name on a
    # close card; when it is empty the name is already in the footer.
    signature = card["overlay"] or agent_name
    y = top + line_h * len(lines) + 60
    show_footer_name = True
    if signature:
        box = 96
        initials = _initials(signature)
        draw.rounded_rectangle([MARGIN, y, MARGIN + box, y + box], radius=26,
                               fill=(*LIME, 255))
        if initials:
            initial_font = _font("bold", 46)
            draw.text((MARGIN + box // 2, y + box // 2), initials, font=initial_font,
                      fill=(*LIME_INK, 255), anchor="mm")
        name_font = _font("semibold", 42)
        name_x = MARGIN + box + 30
        room = CARD_W - MARGIN - name_x
        name_text = _ellipsize(draw, signature, name_font, room)
        draw.text((name_x, y + box // 2), name_text, font=name_font,
                  fill=(255, 255, 255, 235), anchor="lm")
        show_footer_name = False
        y += box + 54

    # The follow badge: a lime pill with a drawn arrow.
    badge_font = _font("bold", 32)
    badge_text = "FOLLOW FOR MORE"
    text_w = _tracked_width(draw, badge_text, badge_font, 2)
    arrow_len = 42
    pad_x, gap = 40, 26
    badge_w = pad_x * 2 + int(text_w) + gap + arrow_len
    badge_h = int(badge_font.size + 40)
    y = min(y, round(CARD_H * 0.885) - badge_h - 34)
    draw.rounded_rectangle([MARGIN, y, MARGIN + badge_w, y + badge_h],
                           radius=badge_h // 2, fill=(*LIME, 255))
    _draw_tracked(draw, (MARGIN + pad_x, y + badge_h // 2), badge_text, badge_font,
                  (*LIME_INK, 255), tracking=2)
    _arrow(draw, MARGIN + pad_x + int(text_w) + gap, y + badge_h // 2, arrow_len,
           (*LIME_INK, 255))

    _footer(draw, index, total, agent_name, show_name=show_footer_name)


_DRAWERS = {
    "opening": _draw_opening,
    "point": _draw_point,
    "close": _draw_close,
}

_GLOW_AT = {
    "opening": ((0.22, 0.30), 0.62),
    "point": ((0.86, 0.34), 0.52),
    "close": ((0.50, 0.30), 0.58),
}


def _card_image(card: dict, index: int, total: int, agent_name: str) -> Image.Image:
    layout = _layout_for(index, total)
    centre, radius = _GLOW_AT[layout]
    image = _background((centre[0] * CARD_W, centre[1] * CARD_H), radius * CARD_W)
    draw = ImageDraw.Draw(image)
    _corner_marks(draw)
    _DRAWERS[layout](image, draw, card, index, total, agent_name)
    return image.convert("RGB")


# --------------------------------------------------------------------------- #
# ffmpeg
# --------------------------------------------------------------------------- #

def _binary(name: str, what: str) -> str:
    path = shutil.which(name)
    if not path:
        raise VideoPreviewError(
            f"{name} is not installed; the preview cannot be rendered. "
            f"Install ffmpeg on the machine running the API ({what})."
        )
    return path


def _run(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    """One ffmpeg/ffprobe call: argument array, no shell, bounded."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except FileNotFoundError:
        raise VideoPreviewError(f"{what}: {cmd[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise VideoPreviewError(
            f"{what} timed out after {TIMEOUT_S} s. A five-second teaser should take "
            "seconds; check that ffmpeg is not waiting on a device."
        ) from None
    if result.returncode != 0:
        tail = " | ".join((result.stderr or "").strip().splitlines()[-6:])
        raise VideoPreviewError(f"{what} failed (exit {result.returncode}): {tail[:600]}")
    return result


def _card_clip(card_png: Path, out: Path, *, seconds: float, frames: int,
               fade_in: bool, fade_out: bool, zoom: str) -> None:
    if zoom == "out":
        z_expr = f"1.045-0.045*on/{frames}"
    else:
        z_expr = f"1+0.045*on/{frames}"
    chain = (
        f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={PREVIEW_WIDTH}x{PREVIEW_HEIGHT}:fps={PREVIEW_FPS},"
        f"setsar=1"
    )
    if fade_in:
        chain += f",fade=t=in:st=0:d={TRANSITION_S:.2f}"
    if fade_out:
        chain += f",fade=t=out:st={seconds - TRANSITION_S:.2f}:d={TRANSITION_S:.2f}"
    chain += ",format=yuv420p"
    _run([
        _binary("ffmpeg", "card render"), "-y", "-loglevel", "error",
        "-i", str(card_png),
        "-filter_complex", chain,
        "-frames:v", str(frames), "-r", str(PREVIEW_FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", str(out),
    ], f"Rendering a teaser card ({out.name})")


def _join(clips: list[Path], work: Path, out: Path) -> None:
    """Stream-copy concat: the clips already share codec, size, fps and SAR."""
    listing = work / "clips.txt"
    # The concat demuxer reads quoted paths; these are generated names in our own
    # temp dir, so only the quote itself needs escaping.
    listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips), encoding="utf-8")
    _run([
        _binary("ffmpeg", "join"), "-y", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(out),
    ], "Joining the teaser cards")


def _poster(video: Path, out: Path) -> None:
    _run([
        _binary("ffmpeg", "poster"), "-y", "-loglevel", "error",
        "-ss", "2.2", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out),
    ], "Extracting the poster frame")
    if not out.exists() or out.stat().st_size == 0:
        raise VideoPreviewError(
            "The poster frame came out empty. The MP4 may be shorter than 2.2 s; "
            "retry the render and report this if it repeats."
        )


def _probe(path: Path) -> dict:
    result = _run([
        _binary("ffprobe", "verify"), "-v", "error",
        "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,nb_frames:format=duration",
        "-of", "json", str(path),
    ], "Inspecting the rendered preview")
    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        raise VideoPreviewError("ffprobe returned unreadable output for the rendered preview") from None


def _verify(path: Path, expected_seconds: float) -> dict:
    """ffprobe the finished file. A render we cannot measure is not a render."""
    info = _probe(path)
    streams = info.get("streams") or []
    if len(streams) != 1 or streams[0].get("codec_type") != "video":
        raise VideoPreviewError("The rendered preview must contain exactly one video stream and no audio")
    stream = streams[0]
    if stream.get("avg_frame_rate") != f"{PREVIEW_FPS}/1" or stream.get("nb_frames") != str(round(expected_seconds * PREVIEW_FPS)):
        raise VideoPreviewError("The preview has an unexpected frame rate or frame count. Retry the render.")
    width, height = stream.get("width"), stream.get("height")
    if (width, height) != (PREVIEW_WIDTH, PREVIEW_HEIGHT):
        raise VideoPreviewError(
            f"The preview came out {width}x{height}; it must be "
            f"{PREVIEW_WIDTH}x{PREVIEW_HEIGHT}. Retry the render."
        )
    if stream.get("codec_name") != "h264":
        raise VideoPreviewError(f"The preview is {stream.get('codec_name')}, not h264")
    if stream.get("pix_fmt") != "yuv420p":
        raise VideoPreviewError(f"The preview is {stream.get('pix_fmt')}, not yuv420p")

    raw = (info.get("format") or {}).get("duration")
    try:
        duration = float(raw)
    except (TypeError, ValueError):
        raise VideoPreviewError("ffprobe reported no duration for the preview") from None
    if abs(duration - expected_seconds) > 0.1:
        raise VideoPreviewError(
            f"The preview is {duration:.2f} s; it must be {expected_seconds:.2f} s. "
            "The join dropped frames."
        )
    return {"width": width, "height": height, "duration": round(duration, 3),
            "codec": stream.get("codec_name"), "pix_fmt": stream.get("pix_fmt"),
            "frames": round(duration * PREVIEW_FPS)}


# --------------------------------------------------------------------------- #
# the public render
# --------------------------------------------------------------------------- #

def render_preview(day: dict, agent_name: str, output_dir: Path) -> dict:
    """Render the 5-second vertical teaser for one campaign day.

    No photos, no clips, no network, no model call: the teaser is built from
    branded text cards derived from the day's own validated script.

    Returns:
      {"videoPath": str, "posterPath": str, "width": int, "height": int,
       "seconds": float, "fps": int, "mode": "cards", "label": str,
       "fingerprint": str, "cards": [{"label","headline","overlay"}]}
    Raises VideoPreviewError with an actionable message on any failure.
    """
    if not isinstance(day, dict):
        raise VideoPreviewError("A campaign day is required to render a preview")

    try:
        spec = teaser_spec(day, agent_name)
        return _render(spec, Path(output_dir))
    except VideoPreviewError:
        raise
    except (OSError, TypeError, ValueError, AttributeError) as exc:
        raise VideoPreviewError(f"Could not render the teaser. Check the saved day and preview directory: {exc}") from None


def _render(spec: dict, target: Path) -> dict:
    agent = spec["agentName"]
    cards = spec["cards"]
    fingerprint = spec["fingerprint"]

    _binary("ffmpeg", "render")
    _binary("ffprobe", "verify")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise VideoPreviewError(f"Cannot create the preview directory {target}: {exc}") from None

    video_path = target / f"{fingerprint}.mp4"
    poster_path = target / f"{fingerprint}.jpg"

    # Everything is built beside its destination and moved into place at the
    # end, so a half-finished render never appears at the served path.
    try:
        work = Path(tempfile.mkdtemp(prefix=f".preview-{fingerprint}-", dir=str(target)))
    except OSError as exc:
        raise VideoPreviewError(f"Cannot write to the preview directory {target}: {exc}") from None

    try:
        clips: list[Path] = []
        for index, card in enumerate(cards):
            length = spec["timings"][index]["seconds"]
            frames = max(1, round(length * PREVIEW_FPS))
            card_png = work / f"card_{index:02d}.png"
            try:
                _card_image(card, index, len(cards), agent).save(card_png, "PNG")
            except OSError as exc:
                raise VideoPreviewError(f"Could not draw teaser card {index + 1}: {exc}") from None
            clip = work / f"clip_{index:02d}.mp4"
            _card_clip(
                card_png, clip,
                seconds=frames / PREVIEW_FPS,
                frames=frames,
                fade_in=True,
                # The last card holds to the final frame: a teaser that fades to
                # black ends before the badge is read.
                fade_out=index < len(cards) - 1,
                zoom=("out" if _layout_for(index, len(cards)) == "point" else "in"),
            )
            clips.append(clip)

        stitched = work / "teaser.mp4"
        _join(clips, work, stitched)
        probe = _verify(stitched, spec["seconds"])

        poster = work / "poster.jpg"
        _poster(stitched, poster)

        try:
            os.replace(stitched, video_path)
            os.replace(poster, poster_path)
        except OSError as exc:
            raise VideoPreviewError(
                f"Could not move the finished preview into {target}: {exc}"
            ) from None
    finally:
        shutil.rmtree(work, ignore_errors=True)

    return {
        "videoPath": str(video_path.resolve()),
        "posterPath": str(poster_path.resolve()),
        "width": probe["width"],
        "height": probe["height"],
        "seconds": probe["duration"],
        "fps": PREVIEW_FPS,
        "mode": PREVIEW_MODE,
        "label": PREVIEW_LABEL,
        "fingerprint": fingerprint,
        "cards": cards,
    }
