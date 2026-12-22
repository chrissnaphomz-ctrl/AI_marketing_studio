"""Build a ready-to-publish ZIP from a stored seven-day campaign."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from . import skill_campaign_export


def _slug(value: Any, fallback: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-.")
    return (clean or fallback)[:80]


def _lines(items: list[Any], prefix: str = "- ") -> str:
    return "\n".join(f"{prefix}{item}" for item in items if item not in (None, ""))


def _creative(day: dict) -> str:
    creative = day.get("creative") or {}
    out = [f"# Day {day.get('day')} creative", ""]
    reel = creative.get("reel")
    if isinstance(reel, dict):
        out.extend(["## Reel", "", f"Hook: {reel.get('hook') or ''}", ""])
        for index, scene in enumerate(reel.get("scenes") or [], 1):
            out.extend([
                f"### Scene {index} · {scene.get('at') or ''}", "",
                f"Voiceover: {scene.get('spoken') or ''}", "",
                f"Overlay: {scene.get('overlay') or ''}", "",
                f"Visual: {scene.get('visual') or ''}", "",
                f"Video prompt: {scene.get('videoPrompt') or ''}", "",
            ])
            if scene.get("negative"):
                out.extend([f"Avoid: {scene['negative']}", ""])
        voice = reel.get("voiceover") or {}
        if voice:
            out.extend([
                "## Voice direction", "",
                f"Tone: {voice.get('tone') or ''}",
                f"Pace: {voice.get('pace') or ''}",
                _lines(voice.get("notes") or []), "",
            ])
        if reel.get("assembly"):
            out.extend(["## Assembly", "", str(reel["assembly"]), ""])

    carousel = creative.get("carousel")
    if isinstance(carousel, dict):
        out.extend(["## Carousel", "", f"Cover: {carousel.get('cover') or ''}", ""])
        for index, slide in enumerate(carousel.get("slides") or [], 1):
            out.extend([
                f"### Slide {slide.get('n') or index}", "",
                f"Headline: {slide.get('headline') or ''}", "",
                str(slide.get("body") or ""), "",
                f"Image prompt: {slide.get('imagePrompt') or ''}", "",
            ])
        out.extend([f"Final action: {carousel.get('finalAction') or ''}", ""])

    story = creative.get("story")
    if isinstance(story, dict):
        out.extend(["## Story", ""])
        for index, frame in enumerate(story.get("frames") or [], 1):
            out.extend([
                f"### Frame {frame.get('n') or index}", "",
                str(frame.get("text") or ""), "",
                f"Sticker: {frame.get('sticker') or ''}",
                f"Visual: {frame.get('visual') or ''}",
                f"Media prompt: {frame.get('videoPrompt') or ''}", "",
            ])

    static = creative.get("static")
    if isinstance(static, dict):
        out.extend([
            "## Static post", "", f"Headline: {static.get('headline') or ''}", "",
            str(static.get("body") or ""), "",
            f"Image prompt: {static.get('imagePrompt') or ''}", "",
        ])
        if static.get("negative"):
            out.extend([f"Avoid: {static['negative']}", ""])
    if len(out) == 2:
        out.extend(["This day uses its platform caption as the creative.", ""])
    return "\n".join(out).strip() + "\n"


def _brief(day: dict) -> str:
    placements = day.get("placements") or []
    schedule = "\n".join(
        f"- {item.get('channel') or 'channel'} at {item.get('time') or 'time not set'}"
        f" — CTA: {item.get('cta') or 'none'}"
        for item in placements
    ) or "- No placements supplied"
    evidence = _lines(day.get("evidence") or []) or "- None supplied"
    follow = day.get("followUp") or {}
    replies = "\n".join(
        f"- {label}: {follow.get(key)}"
        for key, label in (("publicReply", "Public reply"),
                           ("privateReply", "Private reply"), ("question", "Question"))
        if follow.get(key)
    ) or "- None supplied"
    return (
        f"# Day {day.get('day')} · {day.get('weekday') or ''} {day.get('date') or ''}\n\n"
        f"## What to publish\n\n{day.get('concept') or day.get('topic') or ''}\n\n"
        f"- Format: {day.get('format') or ''}\n"
        f"- Objective: {day.get('objective') or ''}\n"
        f"- Preparation: {day.get('minutes') or 0} minutes\n\n"
        f"## Publishing schedule\n\n{schedule}\n\n"
        f"## Why this works\n\n{day.get('rationale') or ''}\n\n"
        f"## Evidence\n\n{evidence}\n\n"
        f"## Replies to have ready\n\n{replies}\n"
    )


def _calendar(campaign: dict) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Day", "Date", "Weekday", "Format", "Concept", "Objective",
                     "Preparation minutes", "Platforms", "Recommended times"])
    for day in campaign.get("days") or []:
        placements = day.get("placements") or []
        writer.writerow([
            day.get("day"), day.get("date"), day.get("weekday"), day.get("format"),
            day.get("concept"), day.get("objective"), day.get("minutes"),
            ", ".join(str(item.get("channel") or "") for item in placements),
            ", ".join(f"{item.get('channel')}: {item.get('time')}" for item in placements),
        ])
    return output.getvalue()


def _asset_path(asset: dict, data_dir: Path) -> Path | None:
    url = str(asset.get("imageUrl") or "")
    if not url.startswith("/media/"):
        return None
    root = data_dir.resolve()
    candidate = (root / url.removeprefix("/media/")).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def _readme(campaign: dict) -> str:
    meta = campaign.get("campaign") or {}
    return f"""# {meta.get('agentName') or 'Agent'} · Seven-day campaign kit

Campaign dates: {meta.get('startDate') or ''} to {meta.get('endDate') or ''}
Objective: {meta.get('objective') or ''}
Area: {meta.get('area') or ''}

## Start here

1. Open `calendar.csv` for the complete publishing schedule.
2. Open each `day-XX` folder on that date.
3. Read `publish-brief.md`, then use the matching file in `captions/`.
4. Use generated files in `assets/` where present. A missing asset means it has not been generated yet.
5. Review facts, brokerage disclosures, contact details, permissions, and platform requirements before publishing.

`campaign.html` is the printable full plan. `campaign.json` preserves the complete generated data.
Reel folders contain scripts and prompts, not generated video. GPT Image outputs are included only when they exist.
The `ai-prompt-pack/` folder contains model-agnostic, paste-ready files for image and video tools.
"""


def _prompt_text(asset: dict) -> str:
    kind = str(asset.get("kind") or "image").lower()
    aspect = str(asset.get("aspect") or "use the campaign layout")
    duration = asset.get("seconds")
    prompt = str(asset.get("prompt") or "").strip()
    negative = str(asset.get("negative") or "").strip()
    intro = (
        f"Create a {kind} asset in {aspect} aspect ratio"
        + (f" with a duration of approximately {duration} seconds" if duration else "")
        + "."
    )
    if kind == "video":
        constraints = (
            "Do not render captions, exact numbers, addresses, logos, watermarks, UI, or other "
            "legible text inside the generated footage; the reel typesets its overlays separately. "
            "Do not invent a recognizable person or imply that a generated property is a real sold "
            "address. Use an authorized reference image if the prompt requires a specific person's "
            "likeness; otherwise use no identifiable person."
        )
    else:
        constraints = (
            "Design the complete, publish-ready creative: imagery, typography, layout, graphic "
            "elements and colour together. Typeset the copy supplied separately, exactly as "
            "written, and never invent, round or alter a figure, address or date. Do not add a "
            "watermark, a third-party logo or app UI, and do not depict a specific real person's "
            "likeness unless an authorized reference image is supplied."
        )
    pieces = [intro, "", prompt, "", constraints]
    if negative:
        pieces.extend(["", f"Avoid: {negative}"])
    return "\n".join(pieces).strip() + "\n"


def _scene_seconds(value: Any) -> int | float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", str(value or ""))
    if not match:
        return None
    start, end = float(match.group(1)), float(match.group(2))
    duration = end - start
    if duration <= 0:
        return None
    return int(duration) if duration.is_integer() else duration


def _prompt_assets(campaign: dict) -> list[dict]:
    """Flatten every visual into one portable prompt plus separate production copy."""
    assets: list[dict] = []
    for day in campaign.get("days") or []:
        number = int(day.get("day") or len(assets) + 1)
        fmt = str(day.get("format") or "post").lower()
        creative = day.get("creative") or {}
        media = [item for item in day.get("media") or [] if isinstance(item, dict)]

        reel = creative.get("reel")
        if isinstance(reel, dict):
            for index, scene in enumerate(reel.get("scenes") or [], 1):
                source = media[index - 1] if index <= len(media) else {}
                assets.append({
                    "assetId": f"day-{number:02d}-scene-{index:02d}", "day": number,
                    "format": "reel", "kind": "video", "aspect": source.get("aspect") or "9:16",
                    "seconds": _scene_seconds(scene.get("at")), "prompt": scene.get("videoPrompt") or scene.get("visual"),
                    "negative": scene.get("negative") or "", "overlay": scene.get("overlay") or "",
                    "voiceover": scene.get("spoken") or "", "timing": scene.get("at") or "",
                    "label": f"Reel scene {index}",
                })

        carousel = creative.get("carousel")
        if isinstance(carousel, dict):
            for index, slide in enumerate(carousel.get("slides") or [], 1):
                assets.append({
                    "assetId": f"day-{number:02d}-slide-{index:02d}", "day": number,
                    "format": "carousel", "kind": "image", "aspect": "4:5", "seconds": None,
                    "prompt": slide.get("imagePrompt") or "", "negative": "",
                    "overlay": "\n".join(filter(None, [slide.get("headline"), slide.get("body")])),
                    "voiceover": "", "timing": "", "label": f"Carousel slide {slide.get('n') or index}",
                })

        story = creative.get("story")
        if isinstance(story, dict):
            for index, frame in enumerate(story.get("frames") or [], 1):
                source = media[index - 1] if index <= len(media) else {}
                assets.append({
                    "assetId": f"day-{number:02d}-story-{index:02d}", "day": number,
                    "format": "story", "kind": source.get("kind") or "image/video keyframe",
                    "aspect": source.get("aspect") or "9:16", "seconds": source.get("seconds"),
                    "prompt": frame.get("videoPrompt") or frame.get("visual") or "",
                    "negative": "", "overlay": frame.get("text") or "", "voiceover": "",
                    "timing": "", "label": f"Story frame {frame.get('n') or index}",
                })

        static = creative.get("static")
        if isinstance(static, dict):
            assets.append({
                "assetId": f"day-{number:02d}-static", "day": number, "format": "static",
                "kind": "image", "aspect": "1:1", "seconds": None,
                "prompt": static.get("imagePrompt") or "", "negative": static.get("negative") or "",
                "overlay": "\n".join(filter(None, [static.get("headline"), static.get("body")])),
                "voiceover": "", "timing": "", "label": "Static post",
            })

        known_prompts = {str(item.get("prompt") or "").strip() for item in assets if item.get("day") == number}
        for index, item in enumerate(media, 1):
            prompt = str(item.get("prompt") or item.get("note") or "").strip()
            if not prompt or prompt in known_prompts:
                continue
            assets.append({
                "assetId": _slug(item.get("id"), f"day-{number:02d}-media-{index:02d}"),
                "day": number, "format": fmt, "kind": item.get("kind") or "image",
                "aspect": item.get("aspect") or "auto", "seconds": item.get("seconds"),
                "prompt": prompt, "negative": "", "overlay": "", "voiceover": "",
                "timing": "", "label": item.get("id") or f"Media {index}",
            })

        if not any(item.get("day") == number for item in assets) and fmt != "reel":
            assets.append({
                "assetId": f"day-{number:02d}-post", "day": number, "format": fmt,
                "kind": "image", "aspect": "1:1", "seconds": None,
                "prompt": day.get("topic") or day.get("concept") or "",
                "negative": "", "overlay": "", "voiceover": "", "timing": "",
                "label": "Post visual",
            })
    return assets


def _prompt_pack_files(campaign: dict) -> dict[str, str]:
    assets = _prompt_assets(campaign)
    files: dict[str, str] = {}
    manifest_rows = []
    for asset in assets:
        folder = f"day-{int(asset['day']):02d}-{_slug(asset.get('format'), 'post')}"
        filename = f"{folder}/{_slug(asset.get('assetId'), 'asset')}-prompt.txt"
        asset["promptFile"] = filename
        files[filename] = _prompt_text(asset)
        manifest_rows.append([
            asset.get("assetId"), asset.get("day"), asset.get("format"), asset.get("kind"),
            asset.get("aspect"), asset.get("seconds") or "", asset.get("timing") or "",
            asset.get("overlay") or "", asset.get("voiceover") or "", filename,
        ])

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Asset ID", "Day", "Format", "Type", "Aspect ratio", "Seconds",
                     "Timing", "Overlay copy", "Voiceover", "Prompt file"])
    writer.writerows(manifest_rows)
    files["manifest.csv"] = output.getvalue()
    files["manifest.json"] = json.dumps(assets, indent=2, ensure_ascii=False)

    for day in campaign.get("days") or []:
        reel = (day.get("creative") or {}).get("reel")
        if not isinstance(reel, dict):
            continue
        number = int(day.get("day") or 0)
        folder = f"day-{number:02d}-reel"
        scenes = reel.get("scenes") or []
        files[f"{folder}/voiceover-script.txt"] = "\n\n".join(
            f"[{scene.get('at') or ''}]\n{scene.get('spoken') or ''}" for scene in scenes
        ).strip() + "\n"
        overlay_output = io.StringIO(newline="")
        overlay_writer = csv.writer(overlay_output)
        overlay_writer.writerow(["Scene", "Timing", "Overlay"])
        overlay_writer.writerows([
            [index, scene.get("at") or "", scene.get("overlay") or ""]
            for index, scene in enumerate(scenes, 1)
        ])
        files[f"{folder}/overlays.csv"] = overlay_output.getvalue()
        files[f"{folder}/assembly.txt"] = str(reel.get("assembly") or "").strip() + "\n"

    files["README.md"] = """# Model-agnostic AI prompt pack

Every `*-prompt.txt` file is ready to paste into an image or video model.

- Use `manifest.csv` to see the aspect ratio, duration, timing, overlay, voiceover, and prompt filename in one sheet.
- Add the text from the `Overlay copy` column in a design or video editor after generation. Do not rely on an image model to spell exact campaign copy.
- Reel folders include a clean voiceover script, overlays CSV, assembly notes, and one prompt per scene.
- Image formats include one prompt per carousel slide, story frame, static creative, or supporting visual.
- If a prompt calls for a specific person's likeness, provide only an authorized reference image. Without one, generate no identifiable person.
- Review facts and required brokerage or platform disclosures before publishing.
"""
    return files


def build_prompt_pack(campaign: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in _prompt_pack_files(campaign).items():
            archive.writestr(name, content)
    return buffer.getvalue()


def build(campaign: dict, data_dir: Path) -> bytes:
    """Return a self-contained ZIP containing the whole usable campaign."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.md", _readme(campaign))
        archive.writestr("calendar.csv", _calendar(campaign))
        archive.writestr("campaign.html", skill_campaign_export.render(campaign))
        archive.writestr("campaign.json", json.dumps(campaign, indent=2, ensure_ascii=False))
        for name, content in _prompt_pack_files(campaign).items():
            archive.writestr(f"ai-prompt-pack/{name}", content)

        for index, day in enumerate(campaign.get("days") or [], 1):
            number = int(day.get("day") or index)
            folder = f"day-{number:02d}-{_slug(day.get('date'), 'date')}"
            archive.writestr(f"{folder}/publish-brief.md", _brief(day))
            archive.writestr(f"{folder}/creative.md", _creative(day))
            checklist = _lines(day.get("checklist") or [], "- [ ] ") or "- [ ] Review and publish"
            archive.writestr(f"{folder}/checklist.md", f"# Checklist\n\n{checklist}\n")

            used: dict[str, int] = {}
            for placement in day.get("placements") or []:
                channel = _slug(placement.get("channel"), "channel")
                used[channel] = used.get(channel, 0) + 1
                suffix = f"-{used[channel]}" if used[channel] > 1 else ""
                archive.writestr(
                    f"{folder}/captions/{channel}{suffix}.txt",
                    str(placement.get("caption") or "").strip() + "\n",
                )

            prompts = []
            for media in day.get("media") or []:
                prompts.append(
                    f"## {media.get('id') or 'media'} · {media.get('kind') or ''} · "
                    f"{media.get('aspect') or ''}\n\n{media.get('prompt') or media.get('note') or ''}"
                )
            if prompts:
                archive.writestr(f"{folder}/media-prompts.md", "\n\n".join(prompts) + "\n")

            for asset in day.get("generatedMedia") or []:
                if not isinstance(asset, dict):
                    continue
                source = _asset_path(asset, data_dir)
                if source:
                    name = _slug(asset.get("pieceId"), "creative") + source.suffix.lower()
                    archive.write(source, f"{folder}/assets/{name}")

        for sequence_index, sequence in enumerate(campaign.get("sequences") or [], 1):
            folder = f"email-sequences/{sequence_index:02d}-{_slug(sequence.get('name'), 'sequence')}"
            archive.writestr(
                f"{folder}/README.md",
                f"# {sequence.get('name') or 'Email sequence'}\n\n"
                f"Trigger: {sequence.get('trigger') or ''}\n\n"
                f"Goal: {sequence.get('goal') or ''}\n\n"
                f"Timing: {sequence.get('timing') or ''}\n\n"
                f"Exit: {sequence.get('exit') or ''}\n",
            )
            for email_index, email in enumerate(sequence.get("emails") or [], 1):
                archive.writestr(
                    f"{folder}/email-{email_index:02d}.txt",
                    f"SEND: {email.get('send') or ''}\n"
                    f"SUBJECT: {email.get('subject') or ''}\n"
                    f"PREVIEW: {email.get('preview') or ''}\n\n"
                    f"{email.get('body') or ''}\n\nCTA: {email.get('cta') or ''}\n",
                )
    return buffer.getvalue()
