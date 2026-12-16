"""The printable 14-day campaign document.

`render_campaign_html(campaign, agent)` turns a stored campaign payload into one
self-contained HTML file: inline style only, no scripts, no remote fonts, no
images, no trackers. It is meant to be printed, read offline and attached to an
email, so everything it needs is inside the file and every supplied string is
escaped exactly once.

The document obeys the same rule as the payload it renders: `None` is "not
checked" and `0` is a measured zero. Nothing here recomputes a metric, sums two
channels together or turns a missing value into a zero; the delta column comes
from `campaign_model.compare_windows`, which is the one place the like-for-like
comparison is defined.
"""

from __future__ import annotations

import html
from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .campaign_model import (
    CHANNEL_LABELS,
    FORMAT_LABELS,
    METRIC_FIELDS,
    REVIEW_DAYS,
    compare_windows,
    progress_of,
)

# --------------------------------------------------------------------------- #
# vocabulary
# --------------------------------------------------------------------------- #

# `campaign_model` keeps these as tokens; the document prints them as words.
BOTTLENECK_LABELS = {
    "unknown": "Not established",
    "launch": "No consistent presence yet",
    "restart": "Restarting after a gap",
    "consistency": "Inconsistent publishing",
    "reach": "Reaching too few new people",
    "usefulness": "Not yet useful enough to save",
    "recognition": "Not yet recognisable in the area",
    "invitation": "No clear next step for a viewer",
    "extend": "Building on what already works",
}
STATUS_LABELS = {
    "confirmed": "Confirmed",
    "unverified": "Unverified match",
    "could-not-check": "Couldn't check",
    "no-account": "No account confirmed",
    "no-posts": "No posts observed",
    "team-account": "No team/individual attribution",
}
CONFIDENCE_LABELS = {"high": "High", "medium": "Medium", "low": "Low"}
DAY_STATUS_LABELS = {"planned": "Planned", "done": "Done", "skipped": "Skipped"}
PLACEMENT_STATUS_LABELS = {
    "suggested": "Suggested",
    "ready": "Ready to post",
    "copied": "Caption copied",
    "posted": "Marked posted by the agent",
}
METRIC_LABELS = {
    "hoursLive": "Hours live",
    "reach": "Reach",
    "nonFollowerReach": "Non-follower reach",
    "watchTimeSeconds": "Watch time (seconds)",
    "saves": "Saves",
    "shares": "Shares",
    "profileVisits": "Profile visits",
    "follows": "Follows",
    "inquiries": "Inquiries",
}

# What each review day is for. These are instructions about the plan, not
# claims about results: nothing here is filled in from data.
REVIEW_GUIDE = {
    3: {
        "inspect": [
            "Both placements went out at the planned local time.",
            "Watch the first three seconds: does the opening line hold attention?",
            "Note whether anyone replied or asked a question.",
        ],
        "decide": "Keep the format, or shorten the opening for the rest of week one.",
    },
    7: {
        "inspect": [
            "Reach and non-follower reach per channel, if the account shows them.",
            "Saves and shares: did the piece prove useful without a purchase?",
            "Whether profile visits led to follows or to inquiries.",
        ],
        "decide": "Revise days 8-14 on what the numbers, not the plan, showed.",
    },
    10: {
        "inspect": [
            "Which of the two channels earned the effort it took.",
            "Whether the promised follow-up (the resource or the next episode) landed.",
            "Whether inquiries came from people outside the existing audience.",
        ],
        "decide": "Drop the weaker channel or narrow the series to what worked.",
    },
    14: {
        "inspect": [
            "The full window: effort spent against the success metric you chose.",
            "Which topic, format and posting time earned the most useful response.",
            "Any placement whose comparison window is still open.",
        ],
        "decide": "Continue one thing, change one thing, stop one thing. Then pick the next test.",
    },
}

_READY_CHECKLIST = [
    ("Verify the facts", [
        "Prices, square footage and dates match the current record.",
        "Licence, brokerage name and any required team attribution are correct.",
        "Every listing or client reference was checked against what the file allows you to say.",
    ]),
    ("Confirm the media", [
        "You hold permission for every photo, clip and logo used.",
        "No client identifier, document or interior appears that should not be public.",
    ]),
    ("Label the hypothetical", [
        "Any example number, scenario or walk-through is presented as an example, not a past result.",
        "No testimonial or client story is invented for a script.",
    ]),
    ("Review the messaging", [
        "The copy is fair-housing compliant: no language about protected classes, neighbourhood composition or who 'belongs'.",
        "Your brokerage has approved the wording and any claim about your own record.",
    ]),
    ("Check the mechanics", [
        "Captions are readable on a phone and every phone number and link is correct.",
        "The promised resource is ready before you ask anyone to request it.",
        "Previews are FFmpeg assemblies of existing media; they are not the Reel you will film.",
    ]),
]

_STYLE = """
:root{--bg:#f5f7fa;--paper:#fff;--ink:#182b3a;--muted:#526575;--line:#d6e0e7;--accent:#076c75;--soft:#e7f2f2;--display:Georgia,'Times New Roman',serif;--body:Arial,Helvetica,sans-serif;color-scheme:light}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#101c24;--paper:#172731;--ink:#ecf2f5;--muted:#b0c2cd;--line:#344b59;--accent:#80d9db;--soft:#203c44;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#101c24;--paper:#172731;--ink:#ecf2f5;--muted:#b0c2cd;--line:#344b59;--accent:#80d9db;--soft:#203c44;color-scheme:dark}
*{box-sizing:border-box}html{scroll-padding-top:20px}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 var(--body)}
.wrap{max-width:1060px;margin:0 auto;padding-left:max(20px,env(safe-area-inset-left,0px));padding-right:max(20px,env(safe-area-inset-right,0px))}
a{color:var(--accent);text-underline-offset:3px;overflow-wrap:anywhere}a:hover{text-decoration-thickness:2px}a:focus-visible,summary:focus-visible{outline:3px solid var(--accent);outline-offset:4px}
p{margin:0;max-width:74ch;color:var(--muted)}h1,h2,h3,h4{margin:0;text-wrap:balance}h1{font:400 clamp(30px,4.4vw,46px)/1.12 var(--display);letter-spacing:-.03em}h2{font:400 clamp(22px,2.4vw,30px)/1.2 var(--display);letter-spacing:-.02em}h3{font:600 18px/1.35 var(--body)}h4{font:600 14px/1.4 var(--body);letter-spacing:.01em}
.eyebrow{font:700 11px/1.4 var(--body);letter-spacing:.15em;text-transform:uppercase;color:var(--accent)}
.fine{font-size:12px;line-height:1.5;color:var(--muted)}main,article,section,div,td,dd,li{min-width:0;overflow-wrap:anywhere}
.topbar{background:var(--soft);font-size:12px;color:var(--muted);padding-block:10px}
.hero{padding-block:36px 26px;display:grid;gap:16px;border-bottom:1px solid var(--line)}
.hero .who{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 16px}.hero .who strong{font-size:18px;color:var(--ink)}.hero .who span{font-size:14px;color:var(--muted)}
.contents{border-top:1px solid var(--line);padding-block:18px;display:flex;flex-wrap:wrap;gap:8px 20px;font-size:13px}.contents a{text-decoration:none}.contents .eyebrow{flex-basis:100%}
section.doc{padding-block:34px;border-top:1px solid var(--line);display:grid;gap:18px}
section.doc:first-of-type{border-top:0}
.lead{background:var(--soft);padding:20px;display:grid;gap:10px;max-width:none}
.rows{margin:0;display:grid;gap:12px}.rows>div{display:grid;grid-template-columns:190px minmax(0,1fr);gap:16px}.rows dt{font-size:11px;letter-spacing:.09em;text-transform:uppercase;font-weight:700;color:var(--accent);padding-top:3px}.rows dd{margin:0;color:var(--ink);font-size:15px}
.rows dd ul{margin:0}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chip{display:inline-block;border:1px solid var(--line);background:var(--paper);padding:2px 8px;font-size:11px;color:var(--muted);line-height:1.6}.chip.ok{border-color:var(--accent);color:var(--accent)}.chip.warn{border-style:dashed;color:var(--ink)}
table{width:100%;border-collapse:collapse;font-size:13px}caption{text-align:left;caption-side:top;color:var(--muted);font-size:12px;padding-bottom:8px}
th,td{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid var(--line)}th{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--accent);border-bottom-width:2px}
td .fine{display:block}
.table-wrap{overflow-x:auto}
.audit td:first-child strong{display:block;font-size:14px}
.day{background:var(--paper);border:1px solid var(--line);padding:22px;display:grid;gap:16px}
.day-head{display:grid;gap:8px}.day-head .line{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 14px}.day-head .num{font:700 12px/1 var(--body);letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}.day-head h3{font-size:20px}
.block{display:grid;gap:8px;border-top:1px solid var(--line);padding-top:14px}.block:first-of-type{border-top:0;padding-top:0}
.block>h4{font-size:11px;letter-spacing:.11em;text-transform:uppercase;color:var(--accent)}
.say{font:400 17px/1.6 var(--display);color:var(--ink);max-width:70ch;white-space:pre-wrap}
.copy{white-space:pre-wrap;background:var(--soft);padding:14px;color:var(--ink);font-size:14px;max-width:none}
.scene,.slide,.frame{display:grid;gap:6px;padding:12px 0;border-bottom:1px dashed var(--line)}.scene:last-child,.slide:last-child,.frame:last-child{border-bottom:0;padding-bottom:0}
.meta{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
.placement{border:1px solid var(--line);padding:14px;display:grid;gap:8px;background:var(--bg)}
.placement-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}.placement-head strong{font-size:15px}
.tasks{margin:0;padding:0;list-style:none;display:grid;gap:7px}.tasks li{display:grid;grid-template-columns:20px minmax(0,1fr);gap:8px;font-size:14px;color:var(--ink)}
.tasks .mark{color:var(--accent);font-size:13px;line-height:1.5}.tasks li.done{color:var(--muted)}
.note{border-left:3px solid var(--accent);padding:10px 14px;background:var(--soft);font-size:13px;color:var(--ink);max-width:none}
ul.plain{margin:0;padding-left:20px;display:grid;gap:8px;font-size:14px;color:var(--ink)}
.change{border:1px solid var(--line);padding:14px;display:grid;gap:8px}
.change .diff{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.change .diff div{background:var(--bg);padding:10px;display:grid;gap:4px}
footer{border-top:1px solid var(--line);padding-block:26px;display:grid;gap:10px;color:var(--muted);font-size:12px}
.skip{position:absolute;left:16px;top:-100px;background:var(--paper);padding:12px;z-index:3}.skip:focus{top:12px}
@media(max-width:760px){.rows>div{grid-template-columns:1fr;gap:4px}.rows dt{padding-top:0}.change .diff{grid-template-columns:1fr}
.table-wrap{overflow:visible}table.audit thead{display:none}table.audit,table.audit tbody,table.audit tr,table.audit td{display:block;width:100%}table.audit tr{border-bottom:1px solid var(--line);padding-block:10px}table.audit td{border:0;padding:3px 0;display:grid;grid-template-columns:118px minmax(0,1fr);gap:10px}table.audit td::before{content:attr(data-label);font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--accent);font-weight:700;padding-top:1px}
.day{padding:16px}}
@media print{@page{margin:14mm}:root{--bg:#fff;--paper:#fff;--ink:#182b3a;--muted:#465966;--line:#c3ccd6;--accent:#07545b;--soft:#eff4f4;color-scheme:light}
body{font-size:10.5pt}.wrap{max-width:none;padding:0}.skip,.contents{display:none}.topbar{background:none;border-bottom:1px solid var(--line)}
a{color:inherit;text-decoration:none}h1{font-size:26pt}h2{font-size:18pt}.hero{padding-block:16px}section.doc{padding-block:18px}
.day,.placement,.change,.lead,.note{break-inside:avoid}h2,h3,h4{break-after:avoid}.scene,.slide,.frame{break-inside:avoid}table{font-size:9.5pt}thead{display:table-header-group}}
"""

_VOID = ("meta", "br", "hr", "link", "img", "input")


# --------------------------------------------------------------------------- #
# primitives
# --------------------------------------------------------------------------- #

def _esc(value) -> str:
    """The only way user-supplied text enters the document."""
    return html.escape("" if value is None else str(value), quote=True)


# Values a producer may have stringified by mistake. They are treated as absent
# so a row with no content is omitted rather than printed as "None".
_SENTINELS = {"none": "", "null": "", "undefined": "", "n/a": ""}


def _s(value) -> str:
    text = "" if value is None else str(value).strip()
    return _SENTINELS.get(text.lower(), text)


def _url(value):
    """An `https?://` URL with a host and no credentials, else `None`."""
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password:
        return value.strip()
    return None


def _link(url, label) -> str:
    safe = _url(url)
    text = _esc(label if _s(label) else (_s(url) or "Source"))
    if not safe:
        return text
    return (f'<a href="{_esc(safe)}" target="_blank" rel="noopener noreferrer">'
            f'{text} <span aria-hidden="true">&#8599;</span></a>')


def _handle_text(value) -> str:
    """A handle is printed as text, never as a link — and a handle that is
    really a stray URL (or a `javascript:` payload) is dropped, not shown."""
    text = _s(value)
    if not text:
        return ""
    if "://" in text or text.lower().startswith(("javascript:", "data:", "vbscript:", "file:")):
        return ""
    return _esc(text)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _num(value, *, missing: str = "Not checked") -> str:
    """A metric: absent prints the missing word, a real zero prints `0`."""
    if not _is_number(value):
        return missing
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def _clock(value) -> str:
    """`12:15` -> `12:15 PM`, the way the agent's phone shows it.

    Returns plain text: the caller escapes it exactly once.
    """
    text = _s(value)
    parts = text.split(":")
    if len(parts) != 2:
        return text
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return text
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return text
    suffix = "AM" if hour < 12 else "PM"
    return f"{hour % 12 or 12}:{minute:02d} {suffix}"


def _long_date(iso) -> str:
    try:
        day = date.fromisoformat(_s(iso))
    except ValueError:
        return _esc(_s(iso))
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"


def _zone(time_zone) -> ZoneInfo | None:
    try:
        return ZoneInfo(_s(time_zone)) if _s(time_zone) else None
    except Exception:  # noqa: BLE001 - a bad zone is a rendering detail, not an error
        return None


def _abbreviation(time_zone, iso) -> str:
    zone = _zone(time_zone)
    if zone is None:
        return ""
    try:
        anchor = datetime.combine(date.fromisoformat(_s(iso)), datetime.min.time(), tzinfo=zone)
        anchor = anchor.replace(hour=12)
        return anchor.tzname() or ""
    except Exception:  # noqa: BLE001
        return ""


def _today_in(time_zone) -> str:
    zone = _zone(time_zone)
    if zone is None:
        return date.today().isoformat()
    return datetime.now(zone).date().isoformat()


def _stamp(epoch, time_zone) -> str:
    if not _is_number(epoch):
        return ""
    zone = _zone(time_zone)
    try:
        moment = datetime.fromtimestamp(float(epoch), zone) if zone else datetime.fromtimestamp(float(epoch))
    except (OverflowError, OSError, ValueError):
        return ""
    return f"{moment.day} {moment.strftime('%B %Y')}, {moment:%H:%M}"


def _row(label, value_html) -> str:
    if not _s(value_html):
        return ""
    return f'<div><dt>{_esc(label)}</dt><dd>{value_html}</dd></div>'


def _rows(inner: str) -> str:
    return f'<dl class="rows">{inner}</dl>' if inner else ""


def _section(anchor: str, eyebrow: str, title: str, inner: str, lead: str = "") -> str:
    head = f'<div class="eyebrow">{_esc(eyebrow)}</div>' if eyebrow else ""
    lead_html = f'<div class="lead">{lead}</div>' if lead else ""
    return (f'<section class="doc" id="{_esc(anchor)}">{head}<h2>{_esc(title)}</h2>'
            f'{lead_html}{inner}</section>')


def _block(title: str, inner: str) -> str:
    return f'<div class="block"><h4>{_esc(title)}</h4>{inner}</div>' if _s(inner) else ""


def _chip(text: str, kind: str = "") -> str:
    if not _s(text):
        return ""
    css = f"chip {kind}".strip()
    return f'<span class="{css}">{_esc(text)}</span>'


def _joined(parts, sep: str = " &middot; ") -> str:
    """Escape each part, join with a literal entity separator."""
    clean = [_esc(part) for part in parts if _s(part)]
    return sep.join(clean)


def _channel_label(channel) -> str:
    token = _s(channel).lower()
    return CHANNEL_LABELS.get(token) or (token.replace("-", " ").title() if token else "Channel")


def _status_label(status) -> str:
    token = _s(status).lower()
    return STATUS_LABELS.get(token, token.replace("-", " ").title() if token else "Status")


def _status_kind(status) -> str:
    return {"confirmed": "ok", "unverified": "warn"}.get(_s(status).lower(), "")


def _confidence(value) -> str:
    token = _s(value).lower()
    return CONFIDENCE_LABELS.get(token, "Low")


# --------------------------------------------------------------------------- #
# header
# --------------------------------------------------------------------------- #

def _header(campaign: dict, agent: dict, days: list[dict], settings: dict) -> str:
    name = (_s(campaign.get("agentName")) or _s(agent.get("name"))
            or _s(agent.get("fullName")) or "Real estate professional")
    brokerage = _s(agent.get("brokerage")) or _s(campaign.get("brokerage"))
    area = (_s(settings.get("area"))
            or ", ".join(part for part in (_s(agent.get("city")), _s(agent.get("state"))) if part))
    time_zone = _s(settings.get("timeZone"))
    revision = campaign.get("revision")

    rows = ""
    if days:
        first, last = days[0].get("date"), days[-1].get("date")
        span = f"{_long_date(first)} &rarr; {_long_date(last)}"
        rows += _row("Dates", span)
        zones = []
        for iso in (first, last):
            mark = _abbreviation(time_zone, iso)
            if mark and mark not in zones:
                zones.append(mark)
        if _s(time_zone):
            label = _esc(time_zone)
            if zones:
                label = f"{label} ({_joined(zones, ' &rarr; ')})"
            rows += _row("Time zone", label)
    if revision is not None:
        rows += _row("Revision", _esc(revision))
    generated = _stamp(campaign.get("generatedAt"), time_zone)
    rows += _row("Generated", _esc(generated or _today_in(time_zone)))

    progress = progress_of(campaign)
    if progress["daysTotal"]:
        parts = []
        if progress["daysDone"]:
            parts.append(f"{progress['daysDone']} of {progress['daysTotal']} days done")
        if progress["daysSkipped"]:
            parts.append(f"{progress['daysSkipped']} skipped")
        if progress["tasksTotal"]:
            parts.append(f"{progress['tasksDone']} of {progress['tasksTotal']} tasks done")
        rows += _row("Progress", _joined(parts) if parts else
                     _esc(f"Nothing marked done yet across {progress['daysTotal']} days"))

    who = [f'<strong>{_esc(name)}</strong>']
    if brokerage:
        who.append(f"<span>{_esc(brokerage)}</span>")
    if area:
        who.append(f"<span>{_esc(area)}</span>")

    return (f'<header class="hero"><div class="eyebrow">14-day campaign</div>'
            f'<h1>{_esc(name)}</h1><div class="who">{"".join(who)}</div>'
            f'{_rows(rows)}</header>')


def _contents(campaign: dict, days: list[dict]) -> str:
    links = [
        ("#diagnosis", "Diagnosis"), ("#audit", "Channel audit"),
        ("#decision", "Campaign decision"), ("#days", "The 14 days"),
        ("#checkpoints", "Checkpoints"),
    ]
    has_revisions = any(r for r in (campaign.get("revisions") or []))
    has_proposal = isinstance(campaign.get("proposal"), dict)
    if has_revisions:
        links.append(("#revisions", "Revision log"))
    if has_proposal:
        links.append(("#proposal", "Pending proposal"))
    if days:
        links.append(("#day-01", "First day"))
    links += [("#before", "Before publishing"), ("#provenance", "Provenance")]
    anchors = "".join(f'<a href="{href}">{_esc(label)}</a>' for href, label in links)
    return f'<nav class="contents" aria-label="Document sections"><span class="eyebrow">In this document</span>{anchors}</nav>'


# --------------------------------------------------------------------------- #
# diagnosis and audit
# --------------------------------------------------------------------------- #

def _diagnosis(audit: dict, strategy: dict) -> str:
    summary = _s(audit.get("summary"))
    bottleneck = BOTTLENECK_LABELS.get(_s(audit.get("bottleneck")).lower(), "Not established")
    action = _s(audit.get("action"))
    confidence = _confidence(audit.get("confidence"))

    lead = ""
    if summary:
        lead += f'<div><div class="eyebrow">In short</div><p>{_esc(summary)}</p></div>'
    inner = ""
    inner += _row("Likely constraint", _esc(bottleneck))
    inner += _row("The one action", _esc(action))
    inner += _row("Confidence", _esc(confidence))
    if _s(strategy.get("promise")):
        inner += _row("The promise", _esc(strategy.get("promise")))
    if _s(strategy.get("why")):
        inner += _row("Why this plan", _esc(strategy.get("why")))

    extra = ""
    assumptions = [a for a in (audit.get("assumptions") or []) if _s(a)]
    unknowns = [u for u in (audit.get("unknowns") or []) if _s(u)]
    if assumptions:
        extra += ('<div class="block"><h4>What this plan assumes</h4><ul class="plain">'
                  + "".join(f"<li>{_esc(item)}</li>" for item in assumptions) + "</ul></div>")
    if unknowns:
        extra += ('<div class="block"><h4>What is still unknown</h4><ul class="plain">'
                  + "".join(f"<li>{_esc(item)}</li>" for item in unknowns) + "</ul></div>")
    if extra:
        extra += ('<p class="fine">An unknown is not a zero. A field marked not checked was '
                  'never measured; it does not mean the account, the audience or the result is empty.</p>')
    return _section("diagnosis", "Presence audit", "Diagnosis", _rows(inner) + extra, lead)


def _audit_table(audit: dict) -> str:
    channels = [c for c in (audit.get("channels") or []) if isinstance(c, dict)]
    if not channels:
        return _section(
            "audit", "Presence audit", "Channel audit",
            '<p>No channel was checked for this campaign. Every channel is therefore '
            'unknown rather than absent, and the plan below is a provisional test.</p>')

    head = ("<thead><tr><th>Channel</th><th>Identity</th><th>Observed activity</th>"
            "<th>Strongest signal</th><th>Gap</th><th>Confidence</th><th>Next action</th></tr></thead>")
    rows = []
    for channel in channels:
        label = _s(channel.get("label")) or _channel_label(channel.get("channel"))
        status = _status_label(channel.get("status"))
        identity = []
        handle = _handle_text(channel.get("handle"))
        if handle:
            identity.append(f"<span>{handle}</span>")
        if _url(channel.get("url")):
            identity.append(f'<div class="fine">{_link(channel.get("url"), _s(channel.get("url")))}</div>')
        match = _s(channel.get("match"))
        if match:
            identity.append(f'<div class="fine">{_esc(match)}</div>')

        observed = []
        if _s(channel.get("observed")):
            observed.append(f"<span>{_esc(channel.get('observed'))}</span>")
        checked = _s(channel.get("lastChecked"))
        if checked:
            observed.append(f'<div class="fine">Last checked {_esc(checked)}</div>')
        sample = channel.get("sampleSize")
        if sample is not None:
            observed.append(f'<div class="fine">Sample: {_num(sample)} posts or listings</div>')
        else:
            observed.append('<div class="fine">Sample: Not checked</div>')
        missing = [m for m in (channel.get("missing") or []) if _s(m)]
        if missing:
            observed.append(f'<div class="fine">Not visible: {_esc(", ".join(missing))}</div>')

        sources = [s for s in (channel.get("sources") or []) if isinstance(s, dict)]
        source_html = ""
        if sources:
            items = []
            for source in sources[:4]:
                title = _s(source.get("title")) or _s(source.get("url"))
                items.append(f"<li>{_link(source.get('url'), title)}</li>")
            source_html = f'<div class="fine"><ul class="plain" style="padding-left:16px;gap:4px">{"".join(items)}</ul></div>'

        rows.append(
            "<tr>"
            f'<td data-label="Channel"><strong>{_esc(label)}</strong><div class="chips" style="margin-top:6px">{_chip(status, _status_kind(channel.get("status")))}</div></td>'
            f'<td data-label="Identity">{"".join(identity) or "<span>Not stated</span>"}</td>'
            f'<td data-label="Observed">{"".join(observed) or "<span>Not stated</span>"}{source_html}</td>'
            f'<td data-label="Strongest signal">{_esc(_s(channel.get("strength")) or "Not stated")}</td>'
            f'<td data-label="Gap">{_esc(_s(channel.get("gap")) or "Not stated")}</td>'
            f'<td data-label="Confidence">{_esc(_confidence(channel.get("confidence")))}</td>'
            f'<td data-label="Next action">{_esc(_s(channel.get("nextAction")) or "Confirm this channel")}</td>'
            "</tr>")

    table = f'<div class="table-wrap"><table class="audit"><caption>One row per channel, in the order the audit checked them.</caption>{head}<tbody>{"".join(rows)}</tbody></table></div>'
    legend = ('<p class="fine">Confirmed means a page was read and matched to the agent. Unverified match '
              'means a plausible account that nothing cross-linked. Couldn&rsquo;t check means the source did '
              'not answer. A sample size of &ldquo;Not checked&rdquo; is a gap in the research, not a zero.</p>')
    return _section("audit", "Presence audit", "Channel audit", table + legend)


# --------------------------------------------------------------------------- #
# campaign decision
# --------------------------------------------------------------------------- #

def _decision(campaign: dict, settings: dict) -> str:
    strategy = campaign.get("strategy") if isinstance(campaign.get("strategy"), dict) else {}
    offer = strategy.get("offer") if isinstance(strategy.get("offer"), dict) else {}
    metric = strategy.get("successMetric") if isinstance(strategy.get("successMetric"), dict) else {}
    handles = settings.get("handles") if isinstance(settings.get("handles"), dict) else {}

    def channel(channel_token):
        token = _s(channel_token).lower()
        if not token:
            return ""
        label = _esc(_channel_label(token))
        handle = _handle_text(handles.get(token))
        return f"{label} &middot; {handle}" if handle else label

    offer_bits = []
    if _s(offer.get("name")):
        offer_bits.append(f"<strong>{_esc(offer.get('name'))}</strong>")
    if _s(offer.get("deliverable")):
        offer_bits.append(f"<span>{_esc(offer.get('deliverable'))}</span>")
    if _s(offer.get("keyword")):
        offer_bits.append(f'<span class="fine">Keyword: {_esc(offer.get("keyword"))}</span>')

    metric_bits = []
    if _s(metric.get("metric")):
        metric_bits.append(f"<strong>{_esc(metric.get('metric'))}</strong>")
    if _s(metric.get("how")):
        metric_bits.append(f"<span>{_esc(metric.get('how'))}</span>")
    if _s(metric.get("review")):
        metric_bits.append(f'<span class="fine">First review: {_esc(metric.get("review"))}</span>')

    deferred = [item for item in (strategy.get("deferred") or []) if _s(item)]
    deferred_html = "".join(f"<li>{_esc(item)}</li>" for item in deferred)

    inner = ""
    inner += _row("Audience", _esc(strategy.get("audience")))
    inner += _row("Area", _esc(strategy.get("area") or settings.get("area")))
    inner += _row("Promise", _esc(strategy.get("promise")))
    inner += _row("Primary channel", channel(strategy.get("primaryChannel") or settings.get("primaryChannel")))
    inner += _row("Secondary channel", channel(strategy.get("secondaryChannel") or settings.get("secondaryChannel")))
    inner += _row("Chosen channels", _esc(", ".join(
        _channel_label(item) for item in (settings.get("channels") or []))))
    time_budget = []
    if _is_number(settings.get("dailyMinutes")):
        time_budget.append(f"{_num(settings.get('dailyMinutes'))} minutes a day")
    block = settings.get("recordingBlockMinutes")
    if _is_number(block) and block > 0:
        time_budget.append(f"one {_num(block)}-minute recording block a week")
    if _s(settings.get("production")):
        time_budget.append({"on-camera": "on camera", "voiceover": "voice over",
                            "text-only": "text only"}.get(settings["production"],
                                                           _s(settings.get("production"))))
    inner += _row("Time budget", _joined(time_budget))
    inner += _row("Effort", _esc(strategy.get("effort")))
    inner += _row("Offer", " &middot; ".join(offer_bits))
    inner += _row("Success metric", "<br>".join(metric_bits))
    inner += _row("Why this campaign", _esc(strategy.get("why")))
    if deferred_html:
        inner += _row("Deliberately deferred", f'<ul class="plain">{deferred_html}</ul>')

    note = ""
    if deferred_html:
        note = '<p class="fine">A deferred item was considered and left out. It is not a promise for a later phase.</p>'
    return _section("decision", "The plan", "Campaign decision", _rows(inner) + note)


# --------------------------------------------------------------------------- #
# one day
# --------------------------------------------------------------------------- #

def _creative_html(day: dict) -> str:
    creative = day.get("creative") if isinstance(day.get("creative"), dict) else {}
    kind = _s(creative.get("type")) or _s(day.get("format"))
    parts: list[str] = []

    if kind == "reel":
        head = []
        if _s(creative.get("hook")):
            head.append(f'<p class="say">{_esc(creative.get("hook"))}</p>')
        meta = []
        if _s(creative.get("cover")):
            meta.append(f'<span class="meta">Cover: {_esc(creative.get("cover"))}</span>')
        if _s(creative.get("cta")):
            meta.append(f'<span class="meta">Ends with: {_esc(creative.get("cta"))}</span>')
        if meta:
            head.append(f'<div class="chips">{"".join(meta)}</div>')
        parts.append(_block("Hook and close", "".join(head)))

        scenes = []
        for scene in (creative.get("scenes") or []):
            if not isinstance(scene, dict):
                continue
            chips = []
            if _s(scene.get("at")):
                chips.append(_chip(_s(scene.get("at"))))
            if _s(scene.get("shot")):
                chips.append(_chip(f"Shot: {_s(scene.get('shot'))}"))
            spoken = f'<p class="say">{_esc(scene.get("spoken"))}</p>' if _s(scene.get("spoken")) else ""
            overlay = (f'<p class="meta">On-screen text: {_esc(scene.get("overlay"))}</p>'
                       if _s(scene.get("overlay")) else "")
            scenes.append(f'<div class="scene"><div class="chips">{"".join(chips)}</div>{spoken}{overlay}</div>')
        if scenes:
            parts.append(_block("Timed script", "".join(scenes)))
        if _s(creative.get("alternativeVisual")):
            parts.append(_block("If you cannot film it",
                                f'<p>{_esc(creative.get("alternativeVisual"))}</p>'))

    elif kind == "carousel":
        head = []
        if _s(creative.get("cover")):
            head.append(f'<p class="say">{_esc(creative.get("cover"))}</p>')
        if head:
            parts.append(_block("Cover", "".join(head)))
        slides = []
        for index, slide in enumerate(creative.get("slides") or []):
            if not isinstance(slide, dict):
                continue
            bits = [f'<div class="chips">{_chip(f"Slide {index + 1}")}</div>']
            bits.append(f'<h4>{_esc(slide.get("headline"))}</h4>')
            if _s(slide.get("body")):
                bits.append(f'<p>{_esc(slide.get("body"))}</p>')
            if _s(slide.get("imageNote")):
                bits.append(f'<p class="fine">Image: {_esc(slide.get("imageNote"))}</p>')
            slides.append(f'<div class="slide">{"".join(bits)}</div>')
        if slides:
            parts.append(_block(f"Every slide ({len(slides)})", "".join(slides)))
        if _s(creative.get("finalAction")):
            parts.append(_block("Final slide", f'<p>{_esc(creative.get("finalAction"))}</p>'))
        if _s(creative.get("caption")):
            parts.append(_block("Caption", f'<p class="copy">{_esc(creative.get("caption"))}</p>'))

    elif kind == "story":
        frames = []
        for index, frame in enumerate(creative.get("frames") or []):
            if not isinstance(frame, dict):
                continue
            bits = [f'<div class="chips">{_chip(f"Frame {index + 1}")}</div>']
            bits.append(f'<p class="say">{_esc(frame.get("text"))}</p>')
            if _s(frame.get("sticker")):
                bits.append(f'<p class="fine">Add by hand: {_esc(frame.get("sticker"))}</p>')
            if _s(frame.get("fallback")):
                bits.append(f'<p class="fine">If the sticker fails: {_esc(frame.get("fallback"))}</p>')
            frames.append(f'<div class="frame">{"".join(bits)}</div>')
        if frames:
            parts.append(_block(f"Every frame ({len(frames)})", "".join(frames)))

    elif kind == "static":
        if _s(creative.get("headline")):
            parts.append(_block("Headline", f'<p class="say">{_esc(creative.get("headline"))}</p>'))
        if _s(creative.get("body")):
            parts.append(_block("Body", f'<p class="copy">{_esc(creative.get("body"))}</p>'))
        if _s(creative.get("imageDirection")):
            parts.append(_block("Image direction", f'<p>{_esc(creative.get("imageDirection"))}</p>'))
        if _s(creative.get("caption")):
            parts.append(_block("Caption", f'<p class="copy">{_esc(creative.get("caption"))}</p>'))

    else:
        steps = [step for step in (creative.get("steps") or []) if isinstance(step, dict) and _s(step.get("text"))]
        if steps:
            items = "".join(f"<li>{_esc(step.get('text'))}</li>" for step in steps)
            parts.append(_block("Do this, in order", f'<ol class="plain">{items}</ol>'))
        if _s(creative.get("successSignal")):
            parts.append(_block("Done when", f'<p>{_esc(creative.get("successSignal"))}</p>'))
        if _s(creative.get("destination")):
            parts.append(_block("Where it goes", f'<p>{_esc(creative.get("destination"))}</p>'))

    return "".join(parts)


def _prepare_html(day: dict) -> str:
    prepare = day.get("prepare") if isinstance(day.get("prepare"), dict) else {}
    inner = ""
    if _s(prepare.get("location")):
        inner += _row("Where", _esc(prepare.get("location")))
    props = [item for item in (prepare.get("props") or []) if _s(item)]
    if props:
        inner += _row("Props", _esc(", ".join(props)))
    shots = [item for item in (prepare.get("shots") or []) if _s(item)]
    if shots:
        inner += _row("Shots to get", f'<ul class="plain">{"".join(f"<li>{_esc(s)}</li>" for s in shots)}</ul>')
    if _s(prepare.get("permission")):
        inner += _row("Permission", _esc(prepare.get("permission")))
    if _s(prepare.get("noFootage")):
        inner += _row("Without footage", _esc(prepare.get("noFootage")))
    reused = prepare.get("reusedFrom")
    if _is_number(reused):
        inner += _row("Reuses", _esc(f"Material filmed for day {int(reused)}"))
    return _block("Prepare", _rows(inner))


def _placements_html(day: dict) -> str:
    placements = [p for p in (day.get("placements") or []) if isinstance(p, dict)]
    if not placements:
        return ""
    blocks = []
    for placement in placements:
        head = [f"<strong>{_esc(_channel_label(placement.get('channel')))}</strong>"]
        if _s(placement.get("time")):
            head.append(_chip(_clock(placement.get("time"))))
        head.append(_chip(PLACEMENT_STATUS_LABELS.get(_s(placement.get("status")).lower(),
                                                      _s(placement.get("status")) or "Suggested")))
        body = [f'<div class="placement-head">{"".join(head)}</div>']
        if _s(placement.get("title")):
            body.append(f'<h4>{_esc(placement.get("title"))}</h4>')
        body.append(f'<p class="copy">{_esc(placement.get("caption"))}</p>')
        if _s(placement.get("action")):
            body.append(f'<p class="fine">{_esc(placement.get("action"))}</p>')
        blocks.append(f'<div class="placement">{"".join(body)}</div>')
    return _block("Post it here, in this copy", "".join(blocks))


def _follow_up_html(day: dict) -> str:
    follow = day.get("followUp") if isinstance(day.get("followUp"), dict) else {}
    inner = ""
    inner += _row("Public reply", _esc(follow.get("publicReply")))
    inner += _row("Private reply", _esc(follow.get("privateReply")))
    inner += _row("Resource to send", _esc(follow.get("resource")))
    inner += _row("Question to ask", _esc(follow.get("question")))
    return _block("Follow up", _rows(inner))


def _checklist_html(day: dict) -> str:
    items = [item for item in (day.get("checklist") or []) if isinstance(item, dict) and _s(item.get("text"))]
    if not items:
        return ""
    rows = []
    for item in items:
        done = bool(item.get("done"))
        rows.append(f'<li class="{"done" if done else ""}">'
                    f'<span class="mark" aria-hidden="true">{"&#10003;" if done else "&#9744;"}</span>'
                    f'<span>{_esc(item.get("text"))}</span></li>')
    total = len(rows)
    done = sum(1 for item in items if item.get("done"))
    return _block(f"Checklist ({done} of {total} done)", f'<ul class="tasks">{"".join(rows)}</ul>')


def _day_html(day: dict, index: int, review_days: set[int]) -> str:
    number = day.get("day") if _is_number(day.get("day")) else index + 1
    anchor = f"day-{int(number):02d}"

    head = [f'<span class="num">Day {int(number)} of 14</span>']
    if _s(day.get("date")):
        head.append(f'<h3><time datetime="{_esc(day.get("date"))}">{_long_date(day.get("date"))}</time></h3>')
    chips = []
    if _is_number(day.get("minutes")):
        chips.append(_chip(f"{int(day.get('minutes'))} min"))
    fmt = _s(day.get("format"))
    chips.append(_chip(FORMAT_LABELS.get(fmt, fmt.replace("-", " ").title() if fmt else "Day")))
    for placement in (day.get("placements") or []):
        if isinstance(placement, dict) and _s(placement.get("time")):
            chips.append(_chip(f"{_channel_label(placement.get('channel'))} {_clock(placement.get('time'))}"))
    status = _s(day.get("status")).lower()
    if status and status != "planned":
        chips.append(_chip(DAY_STATUS_LABELS.get(status, status.title())))
    if int(number) in review_days:
        chips.append(_chip("Review due", "warn"))
    for entry in (day.get("locked") or []):
        if _s(entry):
            chips.append(_chip(f"Locked: {_s(entry)}"))

    inner = ""
    if _s(day.get("objective")):
        inner += _block("Objective", f'<p class="say">{_esc(day.get("objective"))}</p>')

    if _s(day.get("rationale")):
        kind = _s(day.get("rationaleKind")) or "hypothesis"
        label = "Why, from evidence" if kind == "evidence" else "Why, as a hypothesis"
        why = f'<p>{_esc(day.get("rationale"))}</p>'
        evidence = [item for item in (day.get("evidence") or []) if isinstance(item, dict) and _s(item.get("label"))]
        if evidence:
            items = []
            for item in evidence:
                ref = _s(item.get("ref"))
                items.append(f"<li>{_esc(f'{ref}: ' if ref else '')}{_esc(item.get('label'))}</li>")
            why += f'<ul class="plain">{"".join(items)}</ul>'
        if kind != "evidence":
            why += '<p class="fine">A hypothesis is being tested, not a claim about past results.</p>'
        inner += _block(label, why)

    inner += _prepare_html(day)
    creative = _creative_html(day)
    if creative:
        inner += _block("Create", creative)
    if _s(day.get("format")) == "work" or not (day.get("placements") or []):
        inner += _block("Publish", '<p class="fine">Nothing is published from this day.</p>')
    inner += _placements_html(day)
    inner += _follow_up_html(day)
    inner += _checklist_html(day)

    return (f'<article class="day" id="{_esc(anchor)}"><div class="day-head">'
            f'<div class="line">{"".join(head[:1])}</div>'
            f'<div class="line">{"".join(head[1:])}</div>'
            f'<div class="chips">{"".join(chips)}</div></div>{inner}</article>')


def _days_section(campaign: dict) -> str:
    days = [d for d in (campaign.get("days") or []) if isinstance(d, dict)]
    if not days:
        return _section("days", "Execution", "The 14 days",
                        "<p>This campaign has no days yet.</p>")
    review_days = set(REVIEW_DAYS)
    cards = "".join(_day_html(day, index, review_days) for index, day in enumerate(days))
    lead = ('<p>The days run in order. Days marked review due are where results are entered and '
            'the plan is allowed to change; the other days stay as written.</p>')
    return _section("days", "Execution", "The 14 days", cards, lead)


# --------------------------------------------------------------------------- #
# checkpoints
# --------------------------------------------------------------------------- #

def _checkpoint_by_day(campaign: dict) -> dict[int, dict]:
    """The latest entry per review day: a corrected submission replaces the first."""
    out: dict[int, dict] = {}
    for checkpoint in (campaign.get("checkpoints") or []):
        if not isinstance(checkpoint, dict):
            continue
        day = checkpoint.get("day")
        if _is_number(day):
            out[int(day)] = checkpoint
    return out


def _delta_map(previous, current) -> dict:
    """(channel, post, metric) -> the row `compare_windows` produced."""
    if not isinstance(current, dict):
        return {}
    return {(row["channel"], row.get("postId") or "", row["metric"]): row
            for row in compare_windows(previous, current)}


def _delta_text(value) -> str:
    if not _is_number(value):
        return ""
    if float(value).is_integer():
        return f"{int(value):+,}"
    return f"{value:+,.2f}"


def _change_cell(delta, current) -> str:
    """The delta column. Missing on either side is said in words, never as 0."""
    if not _is_number(current):
        return "Not checked"
    if delta is None or delta.get("baseline") is None:
        return "No comparable earlier value"
    value = delta.get("delta")
    if not _is_number(value):
        return "No comparable earlier value"
    text = "No change" if value == 0 else _delta_text(value)
    rate = delta.get("rate")
    if rate is None:
        note = _s(delta.get("note")) or "no rate"
        return f'{_esc(text)} <span class="fine">{_esc(note)}</span>'
    return f"{_esc(text)} ({rate * 100:+.0f}%)"


def _metrics_table(checkpoint: dict, previous, previous_day) -> str:
    metrics = [row for row in (checkpoint.get("metrics") or []) if isinstance(row, dict)]
    if not metrics:
        return '<p class="fine">No numbers were entered. Nothing here is a zero.</p>'
    deltas = _delta_map(previous, checkpoint)
    previous_label = f"day {int(previous_day)}" if _is_number(previous_day) else "earlier"
    out = []
    for row in metrics:
        channel = _channel_label(row.get("channel"))
        post = _s(row.get("postId"))
        title = f"{_esc(channel)}" + (f' <span class="fine">post {_esc(post)}</span>' if post else "")
        body = []
        for field in METRIC_FIELDS:
            current = row.get(field)
            delta = deltas.get((row.get("channel"), post, field))
            base = "Not checked" if delta is None else _num(delta.get("baseline"))
            body.append(
                "<tr>"
                f'<td data-label="Metric">{_esc(METRIC_LABELS.get(field, field))}</td>'
                f'<td data-label="This checkpoint">{_num(current)}</td>'
                f'<td data-label="Previous ({previous_label})">{base}</td>'
                f'<td data-label="Change">{_change_cell(delta, current)}</td>'
                "</tr>")
        note = _s(row.get("notes"))
        note_html = f'<p class="fine">{_esc(note)}</p>' if note else ""
        out.append(
            f'<div class="change"><h4>{title}</h4>{note_html}'
            '<div class="table-wrap"><table><thead><tr><th>Metric</th><th>This checkpoint</th>'
            f'<th>Previous ({previous_label})</th><th>Change</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div></div>')
    legend = ('<p class="fine">Channels are reported separately and never added together: two '
              'platforms counting the same person are not two people. A change with a zero baseline '
              'is shown as a count, never as a growth percentage.</p>')
    return "".join(out) + legend


def _checkpoints_section(campaign: dict) -> str:
    days = [d for d in (campaign.get("days") or []) if isinstance(d, dict)]
    by_number = {int(d["day"]): d for d in days if _is_number(d.get("day"))}
    milestones = {int(m["day"]): m for m in (campaign.get("milestones") or [])
                  if isinstance(m, dict) and _is_number(m.get("day"))}
    entered = _checkpoint_by_day(campaign)
    entered_days = sorted(entered)

    blocks = []
    for day_number in REVIEW_DAYS:
        milestone = milestones.get(day_number) or {}
        day = by_number.get(day_number) or {}
        iso = _s(day.get("date")) or _s(milestone.get("date"))
        guide = REVIEW_GUIDE.get(day_number) or {"inspect": [], "decide": ""}

        head = [f'<h3>Day {day_number}']
        if iso:
            head.append(f' &middot; <time datetime="{_esc(iso)}">{_long_date(iso)}</time>')
        head.append("</h3>")
        label = _s(milestone.get("label"))
        bits = [f'<div class="line">{"".join(head)}</div>']
        if label:
            bits.append(f'<p class="fine">{_esc(label)}</p>')
        if guide["inspect"]:
            bits.append('<div><h4>What to inspect</h4><ul class="plain">'
                        + "".join(f"<li>{_esc(item)}</li>" for item in guide["inspect"]) + "</ul></div>")
        if guide["decide"]:
            bits.append(f'<div><h4>What to decide</h4><p>{_esc(guide["decide"])}</p></div>')

        checkpoint = entered.get(day_number)
        if not checkpoint:
            bits.append('<p class="note">No results entered for this checkpoint yet. '
                        'Entering them is optional and never blocks the rest of the plan.</p>')
        else:
            stamp = _stamp(checkpoint.get("at"), _s((campaign.get("settings") or {}).get("timeZone")))
            if stamp:
                bits.append(f'<p class="fine">Entered {_esc(stamp)}</p>')
            earlier = [d for d in entered_days if d < day_number]
            previous = entered[earlier[-1]] if earlier else None
            previous_day = earlier[-1] if earlier else None
            observations = _s(checkpoint.get("observations"))
            if observations:
                bits.append(f'<div><h4>What the agent observed</h4><p>{_esc(observations)}</p></div>')
            basis = (f"Compared with day {previous_day}." if previous_day
                     else "Nothing entered earlier, so there is no earlier window to compare.")
            bits.append(f'<p class="fine">{_esc(basis)}</p>')
            bits.append(_metrics_table(checkpoint, previous, previous_day))
        blocks.append(f'<div class="block">{"".join(bits)}</div>')

    return _section("checkpoints", "Measurement", "Checkpoints",
                    "".join(blocks),
                    '<p>Four review points, no more. Results are whatever the agent entered by hand; '
                    'nothing is read from an account, and an empty field is a gap rather than a zero.</p>')


# --------------------------------------------------------------------------- #
# revisions and proposal
# --------------------------------------------------------------------------- #

def _revision_log(campaign: dict) -> str:
    revisions = [r for r in (campaign.get("revisions") or []) if r]
    if not revisions:
        return ""
    time_zone = _s((campaign.get("settings") or {}).get("timeZone"))
    items = []
    for entry in revisions:
        if isinstance(entry, str):
            items.append(f"<li>{_esc(entry)}</li>")
            continue
        if not isinstance(entry, dict):
            continue
        bits = []
        number = entry.get("revision") or entry.get("to") or entry.get("version")
        title = f"Revision {_esc(number)}" if _is_number(number) else "Revision"
        stamp = _stamp(entry.get("at"), time_zone)
        if stamp:
            title += f" &middot; {_esc(stamp)}"
        note = _s(entry.get("note")) or _s(entry.get("summary")) or _s(entry.get("observation"))
        observation = _s(entry.get("hypothesis"))
        changes = entry.get("changes") if isinstance(entry.get("changes"), list) else []
        change_items = []
        for change in changes[:20]:
            if isinstance(change, str):
                change_items.append(f"<li>{_esc(change)}</li>")
            elif isinstance(change, dict):
                label = _s(change.get("label")) or ".".join(str(p) for p in (change.get("path") or []))
                proposed = _s(change.get("proposed"))
                reason = _s(change.get("reason"))
                line = f"<strong>{_esc(label)}</strong>"
                if proposed:
                    line += f": {_esc(proposed)}"
                if reason:
                    line += f' <span class="fine">{_esc(reason)}</span>'
                change_items.append(f"<li>{line}</li>")
        header = f'<div class="eyebrow">{title}</div>'
        body = ""
        if note:
            body += f"<p>{_esc(note)}</p>"
        if observation:
            body += f'<p class="fine">Test: {_esc(observation)}</p>'
        if change_items:
            body += f'<ul class="plain">{"".join(change_items)}</ul>'
        if body:
            items.append(f'<li class="change">{header}{body}</li>')
    if not items:
        return ""
    return _section("revisions", "What changed", "Revision log",
                    f'<ul class="plain" style="list-style:none;padding-left:0">{"".join(items)}</ul>',
                    '<p>Each entry is a change the agent accepted. Earlier days are left as they were.</p>')


def _proposal_section(campaign: dict) -> str:
    proposal = campaign.get("proposal")
    if not isinstance(proposal, dict):
        return ""
    bits = []
    for key, label in (("observation", "Observation"), ("hypothesis", "Proposed test"),
                       ("note", "Also note")):
        if _s(proposal.get(key)):
            bits.append(f'<div><h4>{_esc(label)}</h4><p>{_esc(proposal.get(key))}</p></div>')
    evidence = [item for item in (proposal.get("evidence") or [])
                if isinstance(item, dict) and _s(item.get("label"))]
    if evidence:
        bits.append('<div><h4>Evidence</h4><ul class="plain">'
                    + "".join(f"<li>{_esc(item.get('label'))}"
                              + (f' <span class="fine">{_esc(item.get("source"))}</span>'
                                 if _s(item.get("source")) else "") + "</li>"
                              for item in evidence) + "</ul></div>")

    changes = [c for c in (proposal.get("changes") or []) if isinstance(c, dict)]
    if changes:
        rows = []
        for change in changes:
            label = _s(change.get("label")) or ".".join(str(part) for part in (change.get("path") or [])) or "Change"
            current = _esc(_s(change.get("current")) or "Not set")
            proposed = _esc(_s(change.get("proposed")) or "Not set")
            reason = _s(change.get("reason"))
            lock = "Locked — will not be applied" if change.get("locked") else "Eligible"
            rows.append(
                '<div class="change">'
                f'<h4>{_esc(label)} <span class="chip">{_esc(lock)}</span></h4>'
                f'<div class="diff"><div><div class="eyebrow">Current</div><p>{current}</p></div>'
                f'<div><div class="eyebrow">Proposed</div><p>{proposed}</p></div></div>'
                + (f'<p class="fine">{_esc(reason)}</p>' if reason else "")
                + "</div>")
        bits.append('<div><h4>Proposed changes</h4>' + "".join(rows) + "</div>")

    affected = [d for d in (proposal.get("affectedDays") or []) if _is_number(d)]
    if affected:
        days_text = ", ".join(f"day {int(d)}" for d in affected)
        bits.append(f'<div><h4>Affected</h4><p>{_esc(days_text)}</p></div>')

    for_day = proposal.get("forDay")
    note = ('<p class="note"><strong>Not applied.</strong> This is a proposal waiting for the agent. '
            'Nothing below has changed the campaign, and locked text will be skipped if any of it '
            'is accepted.</p>')
    if _is_number(for_day):
        note += f'<p class="fine">Prepared for day {int(for_day)}.</p>'
    return _section("proposal", "What changes", f"Proposal for day {int(for_day) if _is_number(for_day) else 'next'}",
                    note + "".join(bits))


# --------------------------------------------------------------------------- #
# before publishing and provenance
# --------------------------------------------------------------------------- #

def _before_section() -> str:
    blocks = []
    for title, items in _READY_CHECKLIST:
        blocks.append(f'<div class="block"><h4>{_esc(title)}</h4><ul class="plain">'
                      + "".join(f"<li>{_esc(item)}</li>" for item in items) + "</ul></div>")
    return _section("before", "Review", "Before publishing", "".join(blocks),
                    '<p>Nothing in this document has been published. It is a plan and a set of drafts.</p>')


def _provenance(campaign: dict) -> str:
    days = [d for d in (campaign.get("days") or []) if isinstance(d, dict)]
    has_preview = any(isinstance(d.get("preview"), dict) and d["preview"].get("status") == "ready"
                      for d in days)
    lines = [
        "The scripts, captions and follow-up messages here are drafts written by a language model "
        "from the agent record, the public research shown in the audit and the settings the agent chose.",
        "Presence fields that were not checked are marked as not checked. An unknown account, an "
        "unreadable page and a measured zero are three different things, and none of them has been "
        "turned into another here.",
        "No account was connected and nothing was posted to any network. Marking a placement posted "
        "is the agent's own record of having posted it.",
        "The preview is an FFmpeg assembly of existing or generated text cards, not a rendered "
        "narrative video: no voice, motion or footage is generated for it.",
        "Results appear only where the agent entered them at a checkpoint. No analytics were read "
        "from a platform, no channel totals are added together, and no growth rate is calculated "
        "against a zero baseline.",
    ]
    if has_preview:
        lines.append("Preview files are listed in the workspace, not embedded here: this document "
                     "carries no media and no scripts.")
    body = "".join(f"<p>{_esc(line)}</p>" for line in lines)
    return (f'<footer id="provenance"><div class="eyebrow">Provenance and limitations</div>'
            f'{body}</footer>')


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def render_campaign_html(campaign: dict, agent: dict) -> str:
    """One printable file for one campaign revision.

    `campaign` is a payload that has been through
    `campaign_model.validate_campaign`; `agent` is the agent row or the
    `agent_payload()` shape. Missing pieces are omitted rather than rendered as
    `None`, and nothing here can raise on absent data.
    """
    campaign = campaign if isinstance(campaign, dict) else {}
    agent = agent if isinstance(agent, dict) else {}
    settings = campaign.get("settings") if isinstance(campaign.get("settings"), dict) else {}
    days = [d for d in (campaign.get("days") or []) if isinstance(d, dict)]
    audit = campaign.get("audit") if isinstance(campaign.get("audit"), dict) else {}
    strategy = campaign.get("strategy") if isinstance(campaign.get("strategy"), dict) else {}

    name = (_s(campaign.get("agentName")) or _s(agent.get("name"))
            or _s(agent.get("fullName")) or "Real estate professional")

    content = (
        '<div class="topbar"><div class="wrap">Working document · generated from the saved campaign. '
        'Review every fact, permission and claim before publishing.</div></div>'
        f'<a class="skip" href="#main">Skip to the campaign</a>'
        f'<div class="wrap">{_header(campaign, agent, days, settings)}'
        f'<main id="main">{_contents(campaign, days)}'
        f'{_diagnosis(audit, strategy)}'
        f'{_audit_table(audit)}'
        f'{_decision(campaign, settings)}'
        f'{_days_section(campaign)}'
        f'{_checkpoints_section(campaign)}'
        f'{_revision_log(campaign)}'
        f'{_proposal_section(campaign)}'
        f'{_before_section()}'
        f'</main>{_provenance(campaign)}</div>')

    title = f"14-day campaign | {name}"
    description = ("A printable 14-day social campaign: presence audit, the campaign decision, "
                   "all fourteen days with full copy, checkpoints and revision history.")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            f'style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            f'<title>{_esc(title)}</title>'
            f'<meta name="description" content="{_esc(description)}">'
            f'<style>{_STYLE}</style></head><body>{content}</body></html>')
