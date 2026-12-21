"""HTML export for the skill-planned campaign.

Same rules as `campaign_export`: one self-contained file, inline style only, no
scripts, no external fonts or images, every value escaped once, `null` printed as
"Not checked" rather than zero, and only http(s) URLs with a host becoming links.
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlsplit

_SAFE_URL = re.compile(r"^https?://[^\s/?#]+[^\s]*$", re.I)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _text(value: Any, missing: str = "Not checked") -> str:
    if value is None or value == "":
        return f'<span class="missing">{_esc(missing)}</span>'
    return _esc(value)


def _link(url: Any) -> str:
    if not isinstance(url, str) or not _SAFE_URL.match(url):
        return _text(url)
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password:
        return _text(url)
    return f'<a href="{_esc(url)}" rel="noreferrer noopener">{_esc(url)}</a>'


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell if isinstance(cell, str) and cell.startswith('<') else _esc(cell)}</td>"
                         for cell in row) + "</tr>"
        for row in rows)
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _creative(day: dict) -> str:
    creative = day.get("creative") or {}
    blocks: list[str] = []
    reel = creative.get("reel")
    if isinstance(reel, dict):
        scenes = "".join(
            f"<li><b>{_esc(scene.get('at'))}</b> — {_esc(scene.get('spoken'))}"
            f"<br><i>overlay:</i> {_esc(scene.get('overlay'))}"
            f"<br><i>shot:</i> {_esc(scene.get('visual'))}"
            f"<br><span class='prompt'>{_esc(scene.get('videoPrompt'))}</span></li>"
            for scene in reel.get("scenes") or [])
        voice = reel.get("voiceover") or {}
        blocks.append(f"<h4>Reel</h4><p><b>Hook:</b> {_esc(reel.get('hook'))}</p>"
                      f"<ol>{scenes}</ol>"
                      f"<p><b>Voiceover:</b> {_esc(voice.get('tone'))}. {_esc(voice.get('pace'))}</p>")
    carousel = creative.get("carousel")
    if isinstance(carousel, dict):
        slides = "".join(
            f"<li><b>{_esc(slide.get('headline'))}</b><br>{_esc(slide.get('body'))}"
            f"<br><span class='prompt'>{_esc(slide.get('imagePrompt'))}</span></li>"
            for slide in carousel.get("slides") or [])
        blocks.append(f"<h4>Carousel</h4><p><b>Cover:</b> {_esc(carousel.get('cover'))}</p>"
                      f"<ol>{slides}</ol><p><b>Final CTA:</b> {_esc(carousel.get('finalAction'))}</p>")
    story = creative.get("story")
    if isinstance(story, dict):
        frames = "".join(
            f"<li><b>{_esc(frame.get('text'))}</b> — {_esc(frame.get('sticker'))}"
            f"<br><span class='prompt'>{_esc(frame.get('videoPrompt'))}</span></li>"
            for frame in story.get("frames") or [])
        blocks.append(f"<h4>Story</h4><ol>{frames}</ol>")
    static = creative.get("static")
    if isinstance(static, dict):
        blocks.append(f"<h4>Static</h4><p><b>{_esc(static.get('headline'))}</b></p>"
                      f"<p>{_esc(static.get('body'))}</p>"
                      f"<p class='prompt'>{_esc(static.get('imagePrompt'))}</p>")
    return "".join(blocks)


def render(campaign: dict) -> str:
    meta = campaign.get("campaign") or {}
    days = campaign.get("days") or []
    parts: list[str] = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{_esc(meta.get('agentName') or 'Campaign')} — seven-day campaign</title>",
        "<style>",
        ":root{color-scheme:light dark}",
        "body{font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;padding:24px;"
        "max-width:980px;margin-inline:auto;background:#fff;color:#111}",
        "h1{font-size:1.6rem;margin:0 0 .25rem}h2{margin-top:2rem;border-top:1px solid #ddd;padding-top:1rem}",
        "h3{margin:1.5rem 0 .25rem}h4{margin:.75rem 0 .25rem;font-size:1rem}",
        "table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem;font-size:.92rem}",
        "th,td{border:1px solid #ccc;padding:.35rem .5rem;text-align:left;vertical-align:top}",
        "th{background:#f4f4f4}pre{white-space:pre-wrap;background:#f7f7f7;padding:.75rem;border-radius:6px}",
        ".missing{color:#777;font-style:italic}.prompt{color:#555;font-size:.9em}",
        ".qa li{font-family:ui-monospace,monospace;font-size:.85rem}",
        "@media (prefers-color-scheme:dark){body{background:#111;color:#eee}th{background:#222}"
        "th,td{border-color:#444}pre{background:#1b1b1b}.missing{color:#aaa}}",
        "@media print{body{padding:0}h2{page-break-after:avoid}}",
        "</style></head><body>",
    ]

    parts.append(f"<h1>{_esc(meta.get('agentName'))} — seven-day campaign</h1>")
    parts.append(
        f"<p>{_esc(meta.get('startDate'))} to {_esc(meta.get('endDate'))} · "
        f"{_esc(meta.get('postingDays'))} posting days · {_esc(meta.get('timeZone'))} · "
        f"objective: {_esc(meta.get('objective'))}</p>")
    parts.append(f"<p>{_esc(meta.get('brokerage'))} · {_esc(meta.get('area'))}</p>")
    parts.append("<p><em>Every asset is AI-generated from the agent's authorized reference "
                 "images and voice sample. A named closing is carried by a typographic card "
                 "with the record's own numbers, never by generated footage of a house.</em></p>")

    report = campaign.get("qa") or {}
    parts.append("<h2>Quality gates</h2><ul class='qa'>")
    parts.append(f"<li>passed: {_esc(report.get('passed'))}</li>")
    parts.append(f"<li>attempts: {_esc(len(report.get('attempts') or []))}</li>")
    if report.get("regenerated"):
        parts.append(f"<li>regenerated days: {_esc(sorted(set(report['regenerated'])))}</li>")
    if report.get("reviewedBy"):
        parts.append(f"<li>copy review: {_esc(report['reviewedBy'])}</li>")
    if report.get("reviewError"):
        parts.append(f"<li>copy review unavailable: {_esc(report['reviewError'])}</li>")
    parts.append("</ul>")

    roster = (campaign.get("roster") or {}).get("roster") or []
    if roster:
        parts.append("<h2>Skills used</h2>")
        parts.append(_table(["Skill", "Stage", "Why"],
                            [[item.get("skill"), item.get("stage"), item.get("reason")]
                             for item in roster]))
        skipped = (campaign.get("roster") or {}).get("skipped") or []
        if skipped:
            parts.append("<h3>Not loaded</h3>")
            parts.append(_table(["Skill", "Why not"],
                                [[item.get("skill"), item.get("reason")] for item in skipped]))

    if campaign.get("outline"):
        parts.append("<h2>The plan</h2>")
        parts.append(_table(["Day", "Concept", "Format", "Objective", "CTA", "Properties"],
                            [[slot.get("day"), slot.get("concept"), slot.get("format"),
                              slot.get("objective"), slot.get("cta"),
                              ", ".join(slot.get("properties") or []) or "–"]
                             for slot in campaign["outline"]]))

    context = campaign.get("context") or {}
    parts.append("<h2>Context</h2>")
    parts.append(f"<p><b>Audience.</b> {_text(context.get('audience'))}</p>")
    parts.append(f"<p><b>Positioning.</b> {_text(context.get('positioning'))}</p>")
    for key, label in (("voice", "Voice"), ("proofPoints", "Proof points"),
                       ("bannedClaims", "Do not claim")):
        items = context.get(key) or []
        if items:
            parts.append(f"<h3>{label}</h3><ul>" +
                         "".join(f"<li>{_esc(item)}</li>" for item in items) + "</ul>")

    for day in days:
        parts.append(f"<h2>Day {_esc(day.get('day'))} — {_esc(day.get('weekday'))} "
                     f"{_esc(day.get('date'))}</h2>")
        parts.append(f"<p><b>Concept.</b> {_text(day.get('concept') or day.get('topic'))}</p>")
        parts.append(f"<p><b>Objective.</b> {_text(day.get('objective'))} · "
                     f"<b>Format.</b> {_text(day.get('format'))} · "
                     f"<b>Minutes.</b> {_text(day.get('minutes'))}</p>")
        parts.append(f"<p><b>Why.</b> {_text(day.get('rationale'))}</p>")
        parts.append(_creative(day))
        placements = day.get("placements") or []
        if placements:
            parts.append("<h4>Placements</h4>")
            for placement in placements:
                parts.append(f"<p><b>{_esc(placement.get('channel'))}</b> at "
                             f"{_esc(placement.get('time'))} — CTA: {_esc(placement.get('cta'))}</p>")
                if placement.get("caption"):
                    parts.append(f"<pre>{_esc(placement['caption'])}</pre>")
        media = day.get("media") or []
        if media:
            parts.append("<h4>Media to generate</h4>")
            parts.append(_table(["ID", "Kind", "Prompt"],
                                [[item.get("id"), item.get("kind"),
                                  item.get("prompt") or item.get("note")] for item in media]))
        follow = day.get("followUp") or {}
        if follow:
            parts.append("<h4>Replies to have ready</h4>")
            for key, label in (("publicReply", "Public"), ("privateReply", "Private"),
                               ("question", "Question")):
                parts.append(f"<p><b>{label}:</b> {_text(follow.get(key))}</p>")
        checklist = day.get("checklist") or []
        if checklist:
            parts.append("<h4>Checklist</h4><ul>" +
                         "".join(f"<li>{_esc(item)}</li>" for item in checklist) + "</ul>")

    for sequence in campaign.get("sequences") or []:
        parts.append(f"<h2>Email sequence — {_esc(sequence.get('name'))}</h2>")
        parts.append(f"<p>{_text(sequence.get('trigger'))}</p>")
        for email in sequence.get("emails") or []:
            parts.append(f"<h3>Email {_esc(email.get('n'))} — {_esc(email.get('purpose'))}</h3>")
            parts.append(f"<p><b>Subject:</b> {_esc(email.get('subject'))}<br>"
                         f"<b>Preview:</b> {_esc(email.get('preview'))}</p>")
            parts.append(f"<pre>{_esc(email.get('body'))}</pre>")

    for book in (campaign.get("playbooks") or {}).get("playbooks") or []:
        parts.append(f"<h2>{_esc(str(book.get('channel') or '').title())} playbook</h2>")
        parts.append(f"<p>Account: {_text(book.get('account'))}<br>"
                     f"Cadence: {_text(book.get('cadence'))}</p>")
        for key, label in (("rules", "Rules"), ("firstWeek", "Week one"), ("avoid", "Avoid")):
            items = book.get(key) or []
            if items:
                parts.append(f"<h3>{label}</h3><ul>" +
                             "".join(f"<li>{_esc(item)}</li>" for item in items) + "</ul>")

    parts.append("<h2>Provenance</h2>")
    parts.append(f"<p>Generated {_esc(meta.get('generatedAt'))} by the skill pipeline "
                 f"(model {_esc(report.get('model') or 'not recorded')}). "
                 f"Sources: the confirmed agent record in this application, and the vendored "
                 f"marketing skills. No property media is generated or implied.</p>")
    parts.append("</body></html>")
    return "".join(parts)
