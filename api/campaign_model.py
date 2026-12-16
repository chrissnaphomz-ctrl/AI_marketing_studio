"""The 14-day campaign contract: vocabulary, settings, validation, teaser plan.

One module owns the shape of a campaign payload so the planner, the routes, the
FFmpeg preview and the HTML export cannot drift apart. It knows nothing about
the gateway or the database -- it is pure validation and pure derivation, which
is what makes it safe to import from every layer.

The rule that shapes most of this file: a field is `None` when nobody checked
it, and `0` when someone checked and found zero. Validation never turns one
into the other.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA_VERSION = 1
DAY_COUNT = 14

# The guide's checkpoints. A campaign always has these four milestones, and only
# those days offer a results card.
REVIEW_DAYS = (3, 7, 10, 14)

CHANNELS = ("instagram", "facebook", "youtube", "tiktok", "linkedin", "email", "in-person")
CHANNEL_LABELS = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "linkedin": "LinkedIn",
    "email": "Email",
    "in-person": "In person",
}
FORMATS = ("reel", "carousel", "story", "static", "work")
FORMAT_LABELS = {
    "reel": "Reel / short video",
    "carousel": "Carousel",
    "story": "Story",
    "static": "Static or text post",
    "work": "Work-only day",
}
OBJECTIVES = ("visibility", "recognition", "inquiries")
PRODUCTIONS = ("on-camera", "voiceover", "text-only")
BOTTLENECKS = (
    "unknown",
    "launch",
    "restart",
    "consistency",
    "reach",
    "usefulness",
    "recognition",
    "invitation",
    "extend",
)
CHANNEL_STATUS = (
    "confirmed",
    "unverified",
    "could-not-check",
    "no-account",
    "no-posts",
    "team-account",
)
PREVIEW_STATES = ("none", "queued", "rendering", "ready", "stale", "failed")
PLACEMENT_STATES = ("suggested", "ready", "copied", "posted")
DAY_STATUS = ("planned", "done", "skipped")

# Numeric results an agent can enter at a checkpoint. Every one is optional and
# an absent value stays `None` -- "I did not look" is not "zero people saw it".
METRIC_FIELDS = (
    "hoursLive",
    "reach",
    "nonFollowerReach",
    "watchTimeSeconds",
    "saves",
    "shares",
    "profileVisits",
    "follows",
    "inquiries",
)
# Counts; `hoursLive` is a duration and `watchTimeSeconds` is a duration, so
# they share the non-negative rule but not the integer rule.
METRIC_COUNT_FIELDS = tuple(f for f in METRIC_FIELDS if f not in ("hoursLive", "watchTimeSeconds"))

PREVIEW_WIDTH = 720
PREVIEW_HEIGHT = 1280
PREVIEW_SECONDS = 5.0
PREVIEW_FPS = 30
PREVIEW_MODE = "cards"
PREVIEW_LABEL = "FFmpeg preview • assembled from existing media"


class CampaignError(ValueError):
    """The campaign (or one of its inputs) is not usable. The message is shown."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

_WS = re.compile(r"\s+")


def clean_text(value: Any, limit: int = 240) -> str:
    text = _WS.sub(" ", str(value or "")).strip()
    return text[:limit].strip()


def normalize_text_list(value: Any, limit: int = 240, count: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = clean_text(item, limit)
        if text and text not in out:
            out.append(text)
        if len(out) == count:
            break
    return out


def _choice(value: Any, options: tuple[str, ...], field: str, default: str | None = None) -> str:
    text = str(value or "").strip()
    if text in options:
        return text
    if default is not None:
        return default
    raise CampaignError(f"{field} must be one of {', '.join(options)}")


def normalize_iso_date(value: Any, field: str = "date") -> str:
    text = str(value or "").strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise CampaignError(f"{field} must be an ISO date (YYYY-MM-DD)") from None


def normalize_time(value: Any, field: str = "time") -> str:
    """`HH:MM` in 24-hour local time. Rejects 24:00 and 12:60."""
    text = str(value or "").strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        raise CampaignError(f"{field} must be a local time like 12:15")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise CampaignError(f"{field} must be a real local time like 12:15")
    return f"{hour:02d}:{minute:02d}"


def check_zone(value: Any) -> str:
    """A named IANA zone. `UTC` is valid; `PST` is not."""
    text = str(value or "").strip()
    # Some browser/ICU builds still return legacy IANA links. The slim tzdata
    # installed in the API image may omit those links even though the browser
    # can format them, so normalize the aliases observed at this boundary.
    text = {
        "Asia/Calcutta": "Asia/Kolkata",
        "Asia/Katmandu": "Asia/Kathmandu",
        "Europe/Kiev": "Europe/Kyiv",
    }.get(text, text)
    try:
        ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        raise CampaignError(
            "timeZone must be an IANA name such as America/Los_Angeles"
        ) from None
    return text


def today_in(time_zone: str) -> str:
    from datetime import datetime

    try:
        return datetime.now(ZoneInfo(time_zone)).date().isoformat()
    except (ZoneInfoNotFoundError, ValueError):
        return date.today().isoformat()


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

DEFAULT_SETTINGS = {
    "objective": "visibility",
    "audience": "buyers",
    "area": "",
    "channels": ["instagram"],
    "primaryChannel": "instagram",
    "secondaryChannel": None,
    "dailyMinutes": 20,
    "recordingBlockMinutes": 60,
    "production": "on-camera",
    "startDate": "",
    "timeZone": "America/New_York",
    "handles": {},
    "notes": "",
}


def normalize_settings(raw: Any, *, agents_area: str = "", handles: dict | None = None) -> dict:
    """Validate the decisions that change the schedule. Everything here is
    prefilled from the agent record where the record actually knows it."""
    raw = raw if isinstance(raw, dict) else {}
    merged = {**DEFAULT_SETTINGS, **{k: raw[k] for k in raw if k in DEFAULT_SETTINGS}}

    merged["objective"] = _choice(merged.get("objective"), OBJECTIVES, "objective", "visibility")
    merged["production"] = _choice(merged.get("production"), PRODUCTIONS, "production", "on-camera")

    channels = merged.get("channels")
    if not isinstance(channels, list) or not channels:
        raise CampaignError("Choose at least one channel")
    picked: list[str] = []
    for item in channels:
        channel = str(item or "").strip().lower()
        if channel not in CHANNELS:
            raise CampaignError(f"Unknown channel {item!r}")
        if channel not in picked:
            picked.append(channel)
    if len(picked) > 3:
        raise CampaignError("Pick at most three channels; two is usually enough")
    merged["channels"] = picked

    primary = str(raw.get("primaryChannel") or "").strip().lower() or picked[0]
    if primary not in picked:
        raise CampaignError("The primary channel must be one of the chosen channels")
    merged["primaryChannel"] = primary

    secondary = merged.get("secondaryChannel")
    secondary = str(secondary).strip().lower() if secondary else None
    if secondary in ("", "none", "null"):
        secondary = None
    if secondary and secondary not in CHANNELS:
        raise CampaignError(f"Unknown channel {secondary!r}")
    if secondary not in picked:
        # A channel the agent has just removed. Dropping it is the only sane
        # answer: rejecting the settings would trap them in the old channel
        # set, and keeping it would place copy on a channel they turned off.
        secondary = None
    if secondary == primary:
        secondary = None
    if not secondary:
        # A second chosen channel is the default supporting channel.
        secondary = next((c for c in picked if c != primary), None)
    # A third channel is allowed to be chosen but not promoted to a slot.
    merged["secondaryChannel"] = secondary
    merged["extraChannels"] = [c for c in picked if c not in {primary, secondary}]

    for key, low, high in (("dailyMinutes", 5, 240), ("recordingBlockMinutes", 0, 480)):
        try:
            value = int(merged.get(key))
        except (TypeError, ValueError):
            raise CampaignError(f"{key} must be a whole number of minutes") from None
        if value < low or value > high:
            raise CampaignError(f"{key} must be between {low} and {high} minutes")
        merged[key] = value

    merged["area"] = clean_text(merged.get("area") or agents_area, 120)
    if not merged["area"]:
        merged["area"] = "your service area"

    merged["timeZone"] = check_zone(merged.get("timeZone") or "America/New_York")
    start = str(merged.get("startDate") or "").strip()
    merged["startDate"] = normalize_iso_date(start, "startDate") if start else today_in(merged["timeZone"])

    chosen_handles = handles if isinstance(handles, dict) else {}
    given = merged.get("handles") if isinstance(merged.get("handles"), dict) else {}
    merged["handles"] = {
        channel: clean_text(given.get(channel) or chosen_handles.get(channel), 80)
        for channel in picked
        if clean_text(given.get(channel) or chosen_handles.get(channel), 80)
    }
    merged["notes"] = clean_text(merged.get("notes"), 600)
    merged["audience"] = clean_text(merged.get("audience"), 80) or "buyers"
    return merged


def default_settings(agent_row: dict) -> dict:
    """Prefill from what the record confirms. No account is invented."""
    social = agent_row.get("social") or {}
    handles: dict[str, str] = {}
    if social.get("instagramHandle"):
        handles["instagram"] = str(social["instagramHandle"])
    if social.get("tiktokHandle"):
        handles["tiktok"] = str(social["tiktokHandle"])
    for channel, key in (("facebook", "facebookUrl"), ("linkedin", "linkedinUrl"), ("website", "website")):
        if social.get(key):
            handles[channel] = str(social[key])
    area = ", ".join(part for part in (agent_row.get("city"), agent_row.get("state")) if part)
    channels = [c for c in ("instagram", "facebook") if c in handles] or ["instagram"]
    return {
        **DEFAULT_SETTINGS,
        "area": area,
        "channels": channels,
        "primaryChannel": channels[0],
        "secondaryChannel": channels[1] if len(channels) > 1 else None,
        "startDate": today_in(DEFAULT_SETTINGS["timeZone"]),
        "handles": handles,
    }


def dates_for(start: str, count: int = DAY_COUNT) -> list[str]:
    """Consecutive local calendar dates. A DST change never skips or repeats a
    date; only the wall clock shifts, which is what the agent's calendar does."""
    first = date.fromisoformat(start)
    return [(first + timedelta(days=offset)).isoformat() for offset in range(count)]


def weekday_name(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%A")


# --------------------------------------------------------------------------- #
# the five-second teaser
# --------------------------------------------------------------------------- #

_CARD_HEADLINE = 64
_CARD_OVERLAY = 46


def _short(text: str, limit: int) -> str:
    text = clean_text(text, limit)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:—-")
    return (cut or text[:limit]).rstrip()


def teaser_cards(day: dict, agent_name: str = "") -> list[dict]:
    """The three cards of the 5-second teaser, derived from the selected script.

    Deliberately not a compression of the whole narration: 25 seconds of spoken
    script cannot be honest in five seconds, so the teaser shows the hook, one
    visual point and the close. The full script stays in the recording guide.
    """
    creative = day.get("creative") or {}
    kind = creative.get("type") or day.get("format") or "work"
    first = agent_name.split(" ")[0] if agent_name else ""

    if kind == "reel":
        scenes = creative.get("scenes") or []
        hook = creative.get("hook") or creative.get("cover") or day.get("objective") or ""
        middle = ""
        if len(scenes) > 1 and isinstance(scenes[1], dict):
            middle = scenes[1].get("overlay") or scenes[1].get("spoken") or ""
        if not middle and scenes and isinstance(scenes[0], dict):
            middle = scenes[0].get("overlay") or ""
        closing = creative.get("cta") or "Save this for later"
    elif kind == "carousel":
        slides = [s for s in (creative.get("slides") or []) if isinstance(s, dict)]
        hook = creative.get("cover") or (slides[0].get("headline") if slides else "") or day.get("objective") or ""
        middle = (slides[1].get("headline") if len(slides) > 1 else "") or (
            slides[0].get("body") if slides else ""
        )
        closing = creative.get("finalAction") or "Save this checklist"
    elif kind == "story":
        frames = [f for f in (creative.get("frames") or []) if isinstance(f, dict)]
        hook = (frames[0].get("text") if frames else "") or day.get("objective") or ""
        middle = (frames[1].get("text") if len(frames) > 1 else "") or ""
        closing = (frames[-1].get("fallback") if frames else "") or "Reply to this"
    elif kind == "static":
        hook = creative.get("headline") or day.get("objective") or ""
        middle = creative.get("body") or ""
        closing = creative.get("cta") or "Save this"
    else:  # work-only day: the teaser still renders, from the day's own title
        hook = day.get("objective") or "A look behind the work"
        middle = (day.get("prepare") or {}).get("location") or ""
        closing = first and f"Follow for more from {first}" or "Follow for more"

    return [
        {"label": "Opening", "headline": _short(hook, _CARD_HEADLINE),
         "overlay": _short(day.get("objective") or "", _CARD_OVERLAY)},
        {"label": "One point", "headline": _short(middle, _CARD_HEADLINE), "overlay": ""},
        {"label": "Close", "headline": _short(closing, _CARD_HEADLINE),
         "overlay": _short(agent_name, _CARD_OVERLAY)},
    ]


def preview_fingerprint(agent_name: str, day: dict) -> str:
    """What the rendered file was cut from.

    Changing a caption is not part of this hash on purpose: a caption never
    appears in the video, so editing one must not mark a good preview stale.
    """
    creative = day.get("creative") or {}
    material = {
        "agent": agent_name,
        "mode": PREVIEW_MODE,
        "cards": teaser_cards(day, agent_name),
        "hook": creative.get("hook"),
        "overlay": creative.get("overlay"),
        "format": day.get("format"),
    }
    blob = json.dumps(material, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


# --------------------------------------------------------------------------- #
# proposal paths
# --------------------------------------------------------------------------- #

_MISSING = object()


def resolve_path(root: Any, path: list) -> Any:
    """Read a value by path. Returns `_MISSING` (not None) when absent, so a
    change can tell "the field is null" from "the field is gone"."""
    node = root
    for step in path:
        if isinstance(node, dict) and isinstance(step, str):
            if step not in node:
                return _MISSING
            node = node[step]
        elif isinstance(node, list) and isinstance(step, int) and 0 <= step < len(node):
            node = node[step]
        else:
            return _MISSING
    return node


def set_path(root: Any, path: list, value: Any) -> bool:
    """Write a value by path. Refuses to create new keys or indexes: a proposal
    may change copy and times, never the structure of the campaign."""
    if not path:
        return False
    parent = resolve_path(root, path[:-1])
    if parent is _MISSING:
        return False
    last = path[-1]
    if isinstance(parent, dict) and isinstance(last, str) and last in parent:
        parent[last] = value
        return True
    if isinstance(parent, list) and isinstance(last, int) and 0 <= last < len(parent):
        parent[last] = value
        return True
    return False


def path_is_locked(locked: Any, path: list) -> bool:
    """A lock is a path prefix *relative to the day*: `creative` protects every
    field below `creative`, including `creative.hook`. The UI stores the list on
    the day, so callers pass a day-relative path here."""
    if not isinstance(locked, list):
        return False
    dotted = ".".join(str(part) for part in path)
    for entry in locked:
        entry_text = str(entry or "").strip(".")
        if entry_text and (dotted == entry_text or dotted.startswith(entry_text + ".")):
            return True
    return False


def campaign_path_locked(campaign: dict, path: list) -> bool:
    """Is a campaign-rooted proposal path protected by its day's lock list?

    Proposal paths start with `days`, an index and a field (e.g.
    `["days", 7, "creative", "hook"]`); the lock list lives on the day and is
    relative, so the index is stripped before comparing. A path outside a day
    is never locked.
    """
    if len(path) < 3 or path[0] != "days" or not isinstance(path[1], int):
        return False
    days = campaign.get("days") or []
    if not 0 <= path[1] < len(days):
        return False
    day = days[path[1]]
    return path_is_locked(day.get("locked"), list(path[2:]))


def day_is_locked_path(campaign: dict, day_index: int, relative: list) -> bool:
    """Same check for a caller that already knows the day."""
    days = campaign.get("days") or []
    if not 0 <= day_index < len(days):
        return False
    return path_is_locked(days[day_index].get("locked"), relative)


# --------------------------------------------------------------------------- #
# day validation
# --------------------------------------------------------------------------- #

def _require_text(value: Any, field: str, limit: int = 600) -> str:
    text = clean_text(value, limit)
    if not text:
        raise CampaignError(f"{field} is empty")
    return text


def _validate_creative(day_id: str, fmt: str, creative: Any) -> dict:
    if not isinstance(creative, dict):
        raise CampaignError(f"{day_id}: creative must be an object")
    kind = creative.get("type") or fmt
    if kind not in FORMATS:
        raise CampaignError(f"{day_id}: unknown creative type {kind!r}")

    if kind == "reel":
        scenes = creative.get("scenes")
        if not isinstance(scenes, list) or not 1 <= len(scenes) <= 12:
            raise CampaignError(f"{day_id}: a reel needs 1-12 scenes")
        out_scenes = []
        for index, scene in enumerate(scenes):
            if not isinstance(scene, dict):
                raise CampaignError(f"{day_id}: scene {index + 1} is not an object")
            out_scenes.append({
                "id": clean_text(scene.get("id"), 40) or f"{day_id}-s{index + 1}",
                "at": clean_text(scene.get("at"), 24),
                "spoken": _require_text(scene.get("spoken"), f"{day_id} scene {index + 1} spoken", 900),
                "overlay": clean_text(scene.get("overlay"), 80),
                "shot": clean_text(scene.get("shot"), 200),
            })
        return {
            "type": "reel",
            "hook": _require_text(creative.get("hook"), f"{day_id} hook", 160),
            "cover": clean_text(creative.get("cover"), 120),
            "cta": _require_text(creative.get("cta"), f"{day_id} call to action", 200),
            "scenes": out_scenes,
            "alternativeVisual": clean_text(creative.get("alternativeVisual"), 400),
        }

    if kind == "carousel":
        slides = creative.get("slides")
        if not isinstance(slides, list) or not 2 <= len(slides) <= 10:
            raise CampaignError(f"{day_id}: a carousel needs 2-10 slides")
        out_slides = []
        for index, slide in enumerate(slides):
            if not isinstance(slide, dict):
                raise CampaignError(f"{day_id}: slide {index + 1} is not an object")
            out_slides.append({
                "id": clean_text(slide.get("id"), 40) or f"{day_id}-sl{index + 1}",
                "headline": _require_text(slide.get("headline"), f"{day_id} slide {index + 1} headline", 120),
                "body": clean_text(slide.get("body"), 240),
                "imageNote": clean_text(slide.get("imageNote"), 240),
            })
        return {
            "type": "carousel",
            "cover": _require_text(creative.get("cover"), f"{day_id} cover", 120),
            "slides": out_slides,
            "finalAction": _require_text(creative.get("finalAction"), f"{day_id} final slide", 200),
            "caption": clean_text(creative.get("caption"), 900),
        }

    if kind == "story":
        frames = creative.get("frames")
        if not isinstance(frames, list) or not 1 <= len(frames) <= 8:
            raise CampaignError(f"{day_id}: a story needs 1-8 frames")
        out_frames = []
        for index, frame in enumerate(frames):
            if not isinstance(frame, dict):
                raise CampaignError(f"{day_id}: frame {index + 1} is not an object")
            out_frames.append({
                "id": clean_text(frame.get("id"), 40) or f"{day_id}-f{index + 1}",
                "text": _require_text(frame.get("text"), f"{day_id} frame {index + 1} text", 240),
                "sticker": clean_text(frame.get("sticker"), 160),
                "fallback": clean_text(frame.get("fallback"), 240),
            })
        return {"type": "story", "frames": out_frames}

    if kind == "static":
        return {
            "type": "static",
            "headline": _require_text(creative.get("headline"), f"{day_id} headline", 160),
            "body": _require_text(creative.get("body"), f"{day_id} body", 1200),
            "imageDirection": clean_text(creative.get("imageDirection"), 400),
            "caption": clean_text(creative.get("caption"), 900),
        }

    steps = creative.get("steps")
    if not isinstance(steps, list) or not steps:
        raise CampaignError(f"{day_id}: a work day needs at least one step")
    out_steps = []
    for index, step in enumerate(steps):
        text = step.get("text") if isinstance(step, dict) else step
        out_steps.append({"id": f"{day_id}-st{index + 1}", "text": _require_text(text, f"{day_id} step {index + 1}", 300)})
    return {
        "type": "work",
        "steps": out_steps,
        "successSignal": _require_text(creative.get("successSignal"), f"{day_id} success signal", 240),
        "destination": clean_text(creative.get("destination"), 200),
    }


def _validate_placements(day_id: str, fmt: str, raw: Any, channels: list[str]) -> list[dict]:
    if not isinstance(raw, list):
        raw = []
    out: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise CampaignError(f"{day_id}: placement {index + 1} is not an object")
        channel = str(item.get("channel") or "").strip().lower()
        if channel not in CHANNELS:
            raise CampaignError(f"{day_id}: unknown placement channel {channel!r}")
        placement_id = clean_text(item.get("id"), 60) or f"{day_id}-{channel}"
        if placement_id in seen:
            raise CampaignError(f"{day_id}: duplicate placement id {placement_id}")
        seen.add(placement_id)
        out.append({
            "id": placement_id,
            "channel": channel,
            "time": normalize_time(item.get("time"), f"{day_id} posting time"),
            "caption": _require_text(item.get("caption"), f"{day_id} {channel} caption", 1500),
            "title": clean_text(item.get("title"), 200),
            "action": clean_text(item.get("action"), 300),
            "status": _choice(item.get("status"), PLACEMENT_STATES, f"{day_id} placement status", "suggested"),
        })
    if fmt != "work" and not out:
        raise CampaignError(f"{day_id}: a publishing day needs at least one channel placement")
    return out


def validate_day(raw: Any, index: int, *, channels: list[str]) -> dict:
    if not isinstance(raw, dict):
        raise CampaignError(f"Day {index + 1} is not an object")
    day_id = clean_text(raw.get("id"), 40) or f"day-{index + 1:02d}"
    try:
        day_number = int(raw.get("day"))
    except (TypeError, ValueError):
        raise CampaignError(f"{day_id}: day must be a number") from None
    if day_number != index + 1:
        raise CampaignError(f"{day_id}: day numbers must run 1-14 in order")

    fmt = _choice(raw.get("format"), FORMATS, f"{day_id} format")
    date_iso = normalize_iso_date(raw.get("date"), f"{day_id} date")
    try:
        minutes = int(raw.get("minutes"))
    except (TypeError, ValueError):
        raise CampaignError(f"{day_id}: minutes must be a number") from None
    if not 5 <= minutes <= 300:
        raise CampaignError(f"{day_id}: minutes must be between 5 and 300")

    prepare = raw.get("prepare") if isinstance(raw.get("prepare"), dict) else {}
    follow = raw.get("followUp") if isinstance(raw.get("followUp"), dict) else {}
    checklist_raw = raw.get("checklist")
    checklist: list[dict] = []
    if isinstance(checklist_raw, list):
        for position, item in enumerate(checklist_raw[:10]):
            text = item.get("text") if isinstance(item, dict) else item
            text = clean_text(text, 300)
            if text:
                checklist.append({
                    "id": clean_text(item.get("id"), 60) if isinstance(item, dict) else "",
                    "text": text,
                    "done": bool(item.get("done")) if isinstance(item, dict) else False,
                })
    for position, item in enumerate(checklist):
        if not item["id"]:
            item["id"] = f"{day_id}-c{position + 1}"

    rationale_kind = str(raw.get("rationaleKind") or "").strip()
    if rationale_kind not in ("evidence", "hypothesis"):
        rationale_kind = "hypothesis"

    evidence_raw = raw.get("evidence")
    evidence: list[dict] = []
    if isinstance(evidence_raw, list):
        for item in evidence_raw[:4]:
            if isinstance(item, dict):
                label = clean_text(item.get("label"), 240)
                if label:
                    evidence.append({"label": label, "ref": clean_text(item.get("ref"), 40)})
            else:
                label = clean_text(item, 240)
                if label:
                    evidence.append({"label": label, "ref": ""})

    preview_raw = raw.get("preview") if isinstance(raw.get("preview"), dict) else {}
    preview = {
        "previewId": clean_text(preview_raw.get("previewId"), 40) or None,
        "status": _choice(preview_raw.get("status"), PREVIEW_STATES, f"{day_id} preview status", "none"),
        "videoUrl": clean_text(preview_raw.get("videoUrl"), 300) or None,
        "posterUrl": clean_text(preview_raw.get("posterUrl"), 300) or None,
        "seconds": preview_raw.get("seconds") if isinstance(preview_raw.get("seconds"), (int, float)) else None,
        "width": preview_raw.get("width") if isinstance(preview_raw.get("width"), int) else None,
        "height": preview_raw.get("height") if isinstance(preview_raw.get("height"), int) else None,
        "fingerprint": clean_text(preview_raw.get("fingerprint"), 40) or None,
        "createdAt": preview_raw.get("createdAt") if isinstance(preview_raw.get("createdAt"), (int, float)) else None,
        "error": clean_text(preview_raw.get("error"), 400) or None,
    }

    reused = prepare.get("reusedFrom")
    return {
        "id": day_id,
        "day": day_number,
        "date": date_iso,
        "weekday": weekday_name(date_iso),
        "minutes": minutes,
        "kind": clean_text(raw.get("kind"), 40) or ("publish" if fmt != "work" else "work"),
        "format": fmt,
        "objective": _require_text(raw.get("objective"), f"{day_id} objective", 240),
        "rationale": _require_text(raw.get("rationale"), f"{day_id} rationale", 700),
        "rationaleKind": rationale_kind,
        "evidence": evidence,
        "prepare": {
            "location": clean_text(prepare.get("location"), 240),
            "props": normalize_text_list(prepare.get("props"), 120, 8),
            "shots": normalize_text_list(prepare.get("shots"), 200, 8),
            "permission": clean_text(prepare.get("permission"), 300),
            "noFootage": clean_text(prepare.get("noFootage"), 400),
            "reusedFrom": int(reused) if isinstance(reused, int) and 1 <= reused <= DAY_COUNT else None,
        },
        "creative": _validate_creative(day_id, fmt, raw.get("creative")),
        "placements": _validate_placements(day_id, fmt, raw.get("placements"), channels),
        "followUp": {
            "publicReply": clean_text(follow.get("publicReply"), 600),
            "privateReply": clean_text(follow.get("privateReply"), 600),
            "resource": clean_text(follow.get("resource"), 400),
            "question": clean_text(follow.get("question"), 240),
        },
        "checklist": checklist,
        "status": _choice(raw.get("status"), DAY_STATUS, f"{day_id} status", "planned"),
        "locked": normalize_text_list(raw.get("locked"), 80, 12),
        "preview": preview,
    }


# --------------------------------------------------------------------------- #
# campaign validation
# --------------------------------------------------------------------------- #

def _validate_audit(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    diagnosis = raw.get("diagnosis") if isinstance(raw.get("diagnosis"), dict) else {}
    channels_raw = raw.get("channels")
    channels: list[dict] = []
    if isinstance(channels_raw, list):
        for item in channels_raw[:10]:
            if not isinstance(item, dict):
                continue
            channel = str(item.get("channel") or "").strip().lower()
            if channel not in CHANNELS:
                channel = "website" if channel in ("site", "web") else None
            if not channel:
                continue
            sources: list[dict] = []
            for source in (item.get("sources") or [])[:6]:
                if isinstance(source, dict) and clean_text(source.get("url"), 500):
                    sources.append({
                        "title": clean_text(source.get("title"), 200) or clean_text(source.get("url"), 200),
                        "url": clean_text(source.get("url"), 500),
                    })
            channels.append({
                "channel": channel,
                "label": clean_text(item.get("label"), 60) or CHANNEL_LABELS.get(channel, channel.title()),
                "status": _choice(item.get("status"), CHANNEL_STATUS, f"{channel} status", "could-not-check"),
                "handle": clean_text(item.get("handle"), 120),
                "url": clean_text(item.get("url"), 500),
                "match": clean_text(item.get("match"), 200),
                "sampleSize": item.get("sampleSize") if isinstance(item.get("sampleSize"), int) else None,
                "lastChecked": clean_text(item.get("lastChecked"), 40),
                "observed": clean_text(item.get("observed"), 500),
                "strength": clean_text(item.get("strength"), 400),
                "gap": clean_text(item.get("gap"), 400),
                "confidence": _choice(item.get("confidence"), ("high", "medium", "low"), f"{channel} confidence", "low"),
                "nextAction": clean_text(item.get("nextAction"), 400),
                "sources": sources,
                "missing": normalize_text_list(item.get("missing"), 120, 6),
            })
    return {
        "summary": clean_text(diagnosis.get("summary"), 700),
        "bottleneck": _choice(diagnosis.get("bottleneck"), BOTTLENECKS, "bottleneck", "unknown"),
        "action": clean_text(diagnosis.get("action"), 400),
        "confidence": _choice(raw.get("confidence"), ("high", "medium", "low"), "audit confidence", "low"),
        "channels": channels,
        "unknowns": normalize_text_list(raw.get("unknowns"), 300, 8),
        "assumptions": normalize_text_list(raw.get("assumptions"), 300, 8),
        "evidence": [
            {"label": clean_text(item.get("label"), 300), "source": clean_text(item.get("source"), 120)}
            for item in (raw.get("evidence") or [])[:8]
            if isinstance(item, dict) and clean_text(item.get("label"), 300)
        ],
    }


def _validate_strategy(raw: Any, settings: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    offer = raw.get("offer") if isinstance(raw.get("offer"), dict) else {}
    metric = raw.get("successMetric") if isinstance(raw.get("successMetric"), dict) else {}
    return {
        "audience": _require_text(raw.get("audience"), "strategy audience", 200),
        "area": clean_text(raw.get("area"), 120) or settings["area"],
        "promise": _require_text(raw.get("promise"), "strategy promise", 300),
        "primaryChannel": _choice(raw.get("primaryChannel"), CHANNELS, "strategy primary channel", settings["primaryChannel"]),
        "secondaryChannel": (str(raw.get("secondaryChannel")).lower()
                             if raw.get("secondaryChannel") in CHANNELS else None),
        "offer": {
            "name": _require_text(offer.get("name"), "offer name", 120),
            "deliverable": _require_text(offer.get("deliverable"), "offer deliverable", 300),
            "keyword": clean_text(offer.get("keyword"), 40),
        },
        "successMetric": {
            "metric": _require_text(metric.get("metric"), "success metric", 160),
            "how": _require_text(metric.get("how"), "how to collect the metric", 300),
            "review": clean_text(metric.get("review"), 200) or "day 7",
        },
        "effort": clean_text(raw.get("effort"), 200),
        "deferred": normalize_text_list(raw.get("deferred"), 200, 6),
        "why": clean_text(raw.get("why"), 900),
    }


def validate_campaign(raw: Any, *, agent_id: str, agent_name: str, settings: dict,
                      revision: int = 1, generated_at: float | None = None,
                      updated_at: float | None = None,
                      checkpoints: list | None = None,
                      revisions: list | None = None,
                      proposal: dict | None = None) -> dict:
    """Validate a whole campaign and return the canonical payload.

    Days are re-dated from `settings.startDate` rather than trusted from the
    model: 14 consecutive local dates is a fact this function can enforce, and
    a model that drifts by a day should be corrected, not shipped.
    """
    if not isinstance(raw, dict):
        raise CampaignError("The plan is not an object")
    days_raw = raw.get("days")
    if not isinstance(days_raw, list) or len(days_raw) != DAY_COUNT:
        raise CampaignError(f"A campaign needs exactly {DAY_COUNT} days")
    channels = list(settings["channels"])
    expected_dates = dates_for(settings["startDate"])
    days: list[dict] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(days_raw):
        day = validate_day(item, index, channels=channels)
        day["date"] = expected_dates[index]
        day["weekday"] = weekday_name(day["date"])
        if day["id"] in seen_ids:
            raise CampaignError(f"duplicate day id {day['id']}")
        seen_ids.add(day["id"])
        days.append(day)

    audit = _validate_audit(raw.get("audit"))
    strategy = _validate_strategy(raw.get("strategy"), settings)
    if strategy["primaryChannel"] not in channels:
        strategy["primaryChannel"] = settings["primaryChannel"]
    if strategy["secondaryChannel"] and strategy["secondaryChannel"] not in channels:
        strategy["secondaryChannel"] = settings["secondaryChannel"]

    milestones = [
        {"day": day, "label": _milestone_label(day), "date": expected_dates[day - 1]}
        for day in REVIEW_DAYS
    ]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "campaignId": clean_text(raw.get("campaignId"), 40) or f"{agent_id}-{settings['startDate']}",
        "agentId": agent_id,
        "agentName": agent_name,
        "revision": int(revision),
        "generatedAt": generated_at,
        "updatedAt": updated_at,
        "settings": settings,
        "audit": audit,
        "strategy": strategy,
        "days": days,
        "milestones": milestones,
        "checkpoints": checkpoints or [],
        "revisions": revisions or [],
        "proposal": proposal,
    }


def _milestone_label(day: int) -> str:
    return {
        3: "First 24-hour check",
        7: "Week one review: revise days 8-14",
        10: "Sequel check and channel effort",
        14: "Campaign recap and next test",
    }[day]


# --------------------------------------------------------------------------- #
# checkpoint helpers
# --------------------------------------------------------------------------- #

def _metric_value(value: Any, field: str) -> int | float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise CampaignError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise CampaignError(f"{field} must be a number") from None
    if number < 0:
        raise CampaignError(f"{field} cannot be negative")
    if field in METRIC_COUNT_FIELDS:
        if number != int(number):
            raise CampaignError(f"{field} must be a whole number")
        return int(number)
    return round(number, 2)


def normalize_checkpoint(raw: Any, *, campaign: dict) -> dict:
    """Validate one checkpoint submission. Missing stays missing."""
    import time as _time

    raw = raw if isinstance(raw, dict) else {}
    try:
        day = int(raw.get("day"))
    except (TypeError, ValueError):
        raise CampaignError("checkpoint day must be a number") from None
    if day not in REVIEW_DAYS:
        raise CampaignError(f"results are collected on days {', '.join(str(d) for d in REVIEW_DAYS)}")
    if not campaign.get("days") or len(campaign["days"]) < day:
        raise CampaignError("that day is not part of this campaign")

    metrics_raw = raw.get("metrics")
    if metrics_raw is None:
        metrics_raw = []
    if not isinstance(metrics_raw, list):
        raise CampaignError("metrics must be a list")
    metrics: list[dict] = []
    for item in metrics_raw[:12]:
        if not isinstance(item, dict):
            raise CampaignError("each metric row must be an object")
        channel = str(item.get("channel") or "").strip().lower()
        if channel not in CHANNELS:
            raise CampaignError(f"unknown metric channel {channel!r}")
        row = {"channel": channel, "postId": clean_text(item.get("postId"), 60)}
        for field in METRIC_FIELDS:
            row[field] = _metric_value(item.get(field), field)
        row["notes"] = clean_text(item.get("notes"), 500)
        metrics.append(row)

    return {
        "day": day,
        "at": _time.time(),
        "observations": clean_text(raw.get("observations"), 1200),
        "metrics": metrics,
    }


def compare_windows(previous: dict | None, current: dict) -> list[dict]:
    """Like-for-like deltas: same channel, both numbers present.

    A percentage needs a positive baseline, so growth from zero is reported as
    "no rate" rather than infinity. Overlapping channels are never summed.
    """
    out: list[dict] = []
    before = {(row.get("channel"), row.get("postId") or ""): row
              for row in (previous or {}).get("metrics", []) if isinstance(row, dict)}
    for row in current.get("metrics", []):
        key = (row.get("channel"), row.get("postId") or "")
        prior = before.get(key)
        for field in METRIC_FIELDS:
            now = row.get(field)
            was = prior.get(field) if prior else None
            if now is None:
                continue
            if was is None:
                out.append({"channel": row["channel"], "postId": row.get("postId") or "",
                            "metric": field, "current": now, "baseline": None,
                            "delta": None, "rate": None,
                            "note": "no comparable earlier value"})
                continue
            delta = now - was
            rate = round(delta / was, 4) if was > 0 else None
            out.append({"channel": row["channel"], "postId": row.get("postId") or "",
                        "metric": field, "current": now, "baseline": was,
                        "delta": delta, "rate": rate,
                        "note": "" if rate is not None else "baseline was zero; no rate"})
    return out


# --------------------------------------------------------------------------- #
# progress
# --------------------------------------------------------------------------- #

def progress_of(campaign: dict) -> dict:
    days = campaign.get("days") or []
    done = sum(1 for d in days if d.get("status") == "done")
    skipped = sum(1 for d in days if d.get("status") == "skipped")
    tasks_total = sum(len(d.get("checklist") or []) for d in days)
    tasks_done = sum(1 for d in days for item in (d.get("checklist") or []) if item.get("done"))
    return {
        "daysDone": done,
        "daysSkipped": skipped,
        "daysTotal": len(days),
        "tasksDone": tasks_done,
        "tasksTotal": tasks_total,
    }


# --------------------------------------------------------------------------- #
# the trusted strategy guide
# --------------------------------------------------------------------------- #

_GUIDE_CACHE: dict[str, str] = {}
GUIDE_FILENAME = "strategy_guide.md"
_APPENDIX_MARKER = "\n## Appendix"


def guide_rules() -> str:
    """The decision rules from the canonical guide, without the example bank.

    The guide lives beside this module (`api/strategy_guide.md`), so it is
    present in the Docker image as well as a local checkout -- `api/Dockerfile`
    copies the whole `api` directory and the build context is the repo root.
    Only sections 1-5 are returned: the appendix examples are writing resources
    for the model's prompt, not decision rules, and copying them into every
    request would spend the output budget for nothing.
    """
    if "rules" in _GUIDE_CACHE:
        return _GUIDE_CACHE["rules"]
    from . import config

    path = config.API_DIR / GUIDE_FILENAME
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CampaignError(
            "The marketing strategy guide is missing from the API image "
            f"({path.name}): {exc}"
        ) from exc
    cut = text.find(_APPENDIX_MARKER)
    rules = (text[:cut] if cut > 0 else text).strip()
    if len(rules) > 14000:
        rules = rules[:14000].rsplit("\n", 1)[0]
    _GUIDE_CACHE["rules"] = rules
    return rules


def guide_examples(limit: int = 2, keyword: str = "") -> str:
    """A couple of appendix examples, chosen by keyword, as writing models.

    Never copied verbatim into a delivered script: the guide itself says these
    are resources, and a plan that repeats one is a plan that ignored the audit.
    """
    if limit <= 0:
        return ""
    from . import config

    path = config.API_DIR / GUIDE_FILENAME
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    cut = text.find(_APPENDIX_MARKER)
    if cut < 0:
        return ""
    appendix = text[cut:]
    chunks = re.split(r"\n#### ", appendix)
    picked = [chunk for chunk in chunks[1:] if keyword and keyword.lower() in chunk.lower()]
    if not picked:
        picked = chunks[1:]
    return "\n\n".join(f"#### {chunk.strip()}" for chunk in picked[:limit])[:6000]
