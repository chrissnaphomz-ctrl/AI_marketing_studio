"""Which marketing skills apply to one agent, and the prompt slice each contributes.

Pure functions over the agent record: no network, no model, no I/O beyond reading the
vendored skill files. The roster is a rule over facts, so it is reproducible and can be
asserted in a test. Design and exclusions: docs/SKILLS-ORCHESTRATOR.md §2 and §3.1.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_SKILLS_DIR: Path | None = None


def skills_dir() -> Path:
    """Resolved on first use, not at import.

    Importing this module must not import `api.config`: the export tests set
    AMS_DATA_DIR before the API is imported, and a module-level import here would bind
    the real data directory first and fail their guard.
    """
    global _SKILLS_DIR
    if _SKILLS_DIR is None:
        from . import config
        _SKILLS_DIR = Path(config.API_DIR) / "skills"
    return _SKILLS_DIR


DEFAULT_LIMIT = 6000

# The ten core skills. Every campaign loads them; what changes per agent is the slice
# each stage reads, not whether the skill is present.
CORE = (
    "product-marketing",
    "content-strategy",
    "social",
    "copywriting",
    "copy-editing",
    "emails",
    "video",
    "image",
    "offers",
    "marketing-psychology",
)

# stage -> [(skill, [headings to keep], character limit)]
STAGE_SLICES: dict[str, list[tuple[str, list[str], int]]] = {
    "context": [
        ("product-marketing", ["Workflow", "Sections to Capture", "Product Overview",
                               "Target Audience", "Personas", "Problems", "Differentiation",
                               "Objections", "Customer Language", "Brand Voice",
                               "Proof Points", "Goals"], 4600),
        ("offers", ["Core Philosophy", "The Value Equation", "The Anatomy of a Complete Offer",
                    "Banned Vocabulary"], 2400),
    ],
    "days": [
        ("social", ["Hook Formulas", "Short-Form Video", "Carousel", "Content Pillars"], 3000),
        ("copywriting", ["No AI Tells", "Writing Style Rules", "CTA Copy Guidelines"], 2000),
        ("video", ["Choosing Your Approach"], 800),
        ("image", ["Marketing Image Workflows"], 800),
    ],
    "sequence": [
        ("emails", ["Sequence Types Overview", "Email Copy Guidelines", "Output Format"], 3800),
    ],
    "playbooks": [
        ("social", ["Platform Quick Reference", "Content Calendar Structure",
                    "Engagement Strategy"], 2800),
    ],
    "qa": [
        ("copy-editing", ["The Seven Sweeps Framework", "Copy Editing Checklist"], 2600),
    ],
}

REFERENCE_SLICES = {
    "playbooks": [("social", "platform-limits.md", 3400)],
}


def pack() -> dict:
    try:
        return json.loads((skills_dir() / "PACK.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def skill_text(skill: str) -> str:
    path = skills_dir() / skill / "SKILL.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def reference_text(skill: str, name: str) -> str:
    path = skills_dir() / skill / "references" / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def sections(skill: str, headings: list[str], limit: int = DEFAULT_LIMIT) -> str:
    """The named H2 blocks of one skill, joined and cut to `limit` characters.

    Whole files are 15-32 KB each, and a stage's prompt has ~6 KB for skills, so the
    heading list — not the file — is what a stage reads.
    """
    text = skill_text(skill)
    if not text:
        return ""
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current:
                blocks.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current))

    picked = []
    for block in blocks:
        heading = block.splitlines()[0][3:].strip().lower()
        if any(wanted.lower() in heading for wanted in headings):
            picked.append(block.strip())
    body = "\n\n".join(picked)
    if len(body) > limit:
        body = body[:limit].rsplit("\n", 1)[0] + "\n…[section trimmed to fit the prompt budget]"
    return body


def block(stage: str, limit: int = DEFAULT_LIMIT) -> str:
    """The assembled skill slice for one stage, one skill at a time."""
    parts: list[str] = []
    used = 0
    for skill, headings, cap in STAGE_SLICES.get(stage, []):
        body = sections(skill, headings, cap)
        if not body:
            continue
        head = f"### skill: {skill}\n"
        if used + len(head) + len(body) > limit:
            remaining = max(0, limit - used - len(head))
            if remaining < 400:
                continue
            body = body[:remaining] + "\n…[trimmed]"
        parts.append(head + body)
        used += len(head) + len(body)
    for skill, name, cap in REFERENCE_SLICES.get(stage, []):
        text = reference_text(skill, name)
        if not text:
            continue
        text = text[:cap]
        parts.append(f"### reference: {skill}/{name}\n{text}")
    return "\n\n".join(parts)


def select(agent_row: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    """The roster for one agent, plus the conditionals that fired but cannot be honoured.

    `skipped` is not a bug list: it names a real condition and the skill that would
    answer it, so the absence is visible instead of silent.
    """
    social = agent_row.get("social") or {}
    portfolio = agent_row.get("mls") or {}
    channels = [str(c).lower() for c in (settings.get("channels") or [])]
    opt_ins = [str(c).lower() for c in (settings.get("optIns") or [])]

    roster = [
        {"skill": skill, "stage": stage, "reason": reason}
        for skill, stage, reason in (
            ("product-marketing", "context", "every other skill reads it first"),
            ("content-strategy", "days", "pillars and the 60/30/10 split"),
            ("social", "days", "the chosen channels are social channels"),
            ("copywriting", "days", "every caption is copy"),
            ("copy-editing", "qa", "the QA pass"),
            ("emails", "sequence", "email is one of the four channels"),
            ("video", "days", "reels are the default format"),
            ("image", "days", "every non-reel day needs a visual"),
            ("offers", "context", "the plan carries an offer"),
            ("marketing-psychology", "context", "persuasion with its honest limits"),
        )
    ]

    skipped: list[dict[str, str]] = []
    if "linkedin" in channels:
        roster.append({"skill": "social", "stage": "days",
                       "reason": "LinkedIn reference sections apply: the channel is chosen"})
    if not portfolio.get("matchedKey"):
        skipped.append({"skill": "customer-research",
                        "reason": "matchedKey is null: no proven closings, so proof has to be collected"})
    if social.get("instagramPosts30d") == 0:
        skipped.append({"skill": "marketing-loops",
                        "reason": "instagramPosts30d is 0: a restart needs a weekly loop, not a one-off post"})
    if (social.get("websiteKind") or "") == "profile":
        skipped.append({"skill": "seo-audit",
                        "reason": "websiteKind is profile: the page belongs to somebody else, so profile consistency, not technical SEO"})
    for opt_in, skill in (("referrals", "referrals"), ("partners", "co-marketing"),
                          ("openHouse", "events"), ("paid", "ads")):
        if opt_in in opt_ins:
            skipped.append({"skill": skill, "reason": f"the agent opted into {opt_in}"})

    return {"roster": roster, "skipped": skipped, "vendored": sorted(STAGE_SLICES)}
