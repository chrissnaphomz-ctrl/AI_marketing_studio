"""Quality gates for the sandbox campaign: schema, facts, distinctness, copy.

Four deterministic checks that need no model, plus one that does — the vendored
copy-editing skill, run over every generated script.

Everything returns `Issue` values instead of raising, so the caller can regenerate one
day and re-validate without losing the others. Only `hard` issues block a save.
"""
from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

from . import skill_roster

MAX_PROPERTY_DAYS = 2      # an address may carry at most two days
MAX_OFFER_DAYS = 2         # the same offer may be named on at most two days
MAX_FORMAT_REPEAT = 2      # three reels is a format rut, not a campaign
MAX_OBJECTIVE_DAYS = 4     # not every day can be the inquiry day
SIMILARITY_LIMIT = 0.6     # Jaccard overlap above this counts as the same idea
OFFER_STOP_WORDS = {"a", "an", "and", "for", "my", "of", "the", "to", "your"}

WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}

AI_TELLS = (
    (r"\bnot just\b", "contrast reveal: 'not just X'"),
    (r"\bit'?s not [^.]{1,60}, it'?s\b", "contrast reveal: 'it's not X, it's Y'"),
    (r"\bno [a-z]+, no [a-z]+", "negation list"),
    (r"—", "em dash in short copy"),
    (r"\b(unlock|seamless|elevate|supercharge|leverage|revolutionize)\b", "stock marketing verb"),
    (r"\bgame[- ]chang", "stock phrase"),
    (r"\bin today'?s\b", "stock opener"),
    (r"\bhere'?s the thing\b", "stock opener"),
    (r"\bsay goodbye to\b", "stock phrase"),
    (r"\breimagined\b", "stock phrase"),
    (r"\b(?:one|two|three|four|five|six)\s*,\s*(?:one|two|three|four|five|six)\s+"
     r"(?:bath|bed|bedroom|bathroom)", "garbled bed/bath sequence"),
)

BANNED_CLAIMS = (
    (r"\btop agent\b", "ranking claim"),
    (r"#1\s", "ranking claim"),
    (r"\b5[- ]star\b", "review claim"),
    (r"\bguaranteed\b", "guarantee"),
    (r"\b\d+\+? years\b", "year-count claim"),
    (r"\bfamily[- ]friendly\b", "fair housing"),
    (r"\bbest schools?\b", "fair housing"),
)


class Issue(NamedTuple):
    path: str
    message: str
    hard: bool = True

    def as_dict(self) -> dict:
        return {"path": self.path, "message": self.message, "hard": self.hard}


# --------------------------------------------------------------------------- #
# deterministic text checks
# --------------------------------------------------------------------------- #

def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _words(value: Any) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9$]+", _norm(value)) if len(word) > 2}


def _similar(a: Any, b: Any) -> float:
    left, right = _words(a), _words(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _names_offer(value: Any, offer_name: str) -> bool:
    """Whether text names the offer, rather than sharing two generic words with it."""
    offer_words = _words(offer_name) - OFFER_STOP_WORDS
    return bool(offer_words) and offer_words <= _words(value)


def _day_text(day: dict) -> str:
    """Everything that would be spoken, written on screen, or pasted as a caption."""
    parts: list[str] = [str(day.get("topic") or ""), str(day.get("rationale") or "")]
    creative = day.get("creative") or {}
    for key, value in creative.items():
        if not isinstance(value, dict):
            continue
        parts += [str(value.get("hook") or ""), str(value.get("body") or ""),
                  str(value.get("cover") or ""), str(value.get("finalAction") or ""),
                  str(value.get("headline") or "")]
        for scene in value.get("scenes") or []:
            parts += [str(scene.get("spoken") or ""), str(scene.get("overlay") or "")]
        for slide in value.get("slides") or []:
            parts += [str(slide.get("headline") or ""), str(slide.get("body") or "")]
        for frame in value.get("frames") or []:
            parts.append(str(frame.get("text") or ""))
    for placement in day.get("placements") or []:
        parts += [str(placement.get("title") or ""), str(placement.get("caption") or ""),
                  str(placement.get("cta") or "")]
    for key in ("publicReply", "privateReply"):
        parts.append(str((day.get("followUp") or {}).get(key) or ""))
    return "\n".join(part for part in parts if part)


def lint_text(text: str, path: str = "") -> list[Issue]:
    issues: list[Issue] = []
    for pattern, label in AI_TELLS:
        match = re.search(pattern, text, re.I)
        if match:
            issues.append(Issue(path, f"AI tell - {label}: {match.group(0)[:40]!r}"))
    for pattern, label in BANNED_CLAIMS:
        match = re.search(pattern, text, re.I)
        if match:
            issues.append(Issue(path, f"banned claim - {label}: {match.group(0)[:40]!r}"))
    return issues


# --------------------------------------------------------------------------- #
# facts against the agent record
# --------------------------------------------------------------------------- #

def _closings(agent_row: dict) -> list[dict]:
    return list((agent_row.get("mls") or {}).get("recentClosings") or [])


def _fact_sets(agent_row: dict) -> dict[str, Any]:
    rows = _closings(agent_row)
    prices = set()
    sqft = set()
    beds = set()
    baths = set()
    house_numbers: dict[str, list[dict]] = {}
    streets: dict[str, list[dict]] = {}
    for row in rows:
        price = row.get("soldPrice")
        if isinstance(price, (int, float)):
            prices.add(int(price))
        if isinstance(row.get("sqft"), (int, float)):
            sqft.add(int(row["sqft"]))
        if isinstance(row.get("beds"), (int, float)):
            beds.add(int(row["beds"]))
        if isinstance(row.get("baths"), (int, float)):
            baths.add(int(row["baths"]))
        match = re.match(r"(\d{2,6})\s+(.+)", str(row.get("address") or ""))
        if match:
            house_numbers.setdefault(match.group(1), []).append(row)
            for word in re.findall(r"[A-Za-z]{4,}", match.group(2)):
                if word.lower() not in {"avenue", "street", "drive", "lane", "road", "boulevard"}:
                    streets.setdefault(word.lower(), []).append(row)
                    break
    stats = (agent_row.get("mls") or {}).get("stats") or {}
    for key in ("medianSoldPrice",):
        if isinstance(stats.get(key), (int, float)):
            prices.add(int(stats[key]))
    span = stats.get("priceRange") or []
    for value in span:
        if isinstance(value, (int, float)):
            prices.add(int(value))
    price_differences = {abs(left - right) for left in prices for right in prices if left != right}
    sqft_differences = {abs(left - right) for left in sqft for right in sqft if left != right}
    zips = {str(row.get("zip")) for row in rows if row.get("zip")}
    zips.add(str(agent_row.get("zip") or ""))
    return {"prices": prices, "price_differences": price_differences,
            "sqft": sqft, "sqft_differences": sqft_differences, "beds": beds, "baths": baths,
            "house_numbers": house_numbers, "streets": streets, "zips": zips, "rows": rows}


def check_facts(day: dict, agent_row: dict, path: str) -> list[Issue]:
    """Every price, square footage and address in the copy must exist in the record."""
    facts = _fact_sets(agent_row)
    text = _day_text(day)
    issues: list[Issue] = []

    for match in re.finditer(r"\$([\d,]{4,})", text):
        value = int(match.group(1).replace(",", ""))
        if value not in facts["prices"] and value not in facts["price_differences"]:
            issues.append(Issue(path, f"price ${value:,} is not in the agent record"))

    for match in re.finditer(r"([\d,]{3,6})\s*(?:sq\.?\s*ft|square feet|sqft|sq\b)", text, re.I):
        value = int(match.group(1).replace(",", ""))
        if value not in facts["sqft"] and value not in facts["sqft_differences"]:
            issues.append(Issue(path, f"square footage {value:,} is not in the agent record"))

    # Mask money, square footage, times, dates and ZIPs before looking for house numbers:
    # the digits inside "$905,000" are not an address, and neither is a ZIP. Three shapes
    # slipped through and failed a whole build on a false positive: a comma-grouped price
    # written without a "$" ("603,000 Ontario" gave the house number 000), a year followed
    # by a name ("in 2025 Ridgebriar …" gave 2025), and an ISO close date.
    masked = re.sub(r"\$[\d,]+", " MONEY ", text)
    masked = re.sub(r"\b\d{1,3}(?:,\d{3})+\b", " MONEY ", masked)
    masked = re.sub(r"[\d,]+\s*(?:sq\.?\s*ft|square feet|sqft)", " SQFT ", masked, flags=re.I)
    masked = re.sub(r"\b\d{1,2}:\d{2}\b", " TIME ", masked)
    masked = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " DATE ", masked)
    masked = re.sub(r"\b(?:19|20)\d{2}\b", " YEAR ", masked)
    for zipcode in facts["zips"]:
        if zipcode and zipcode != "None":
            masked = re.sub(rf"\b{zipcode}\b", " ZIP ", masked)
    for match in re.finditer(r"\b(\d{3,4})\b", masked):
        number = match.group(1)
        if number in facts["house_numbers"]:
            continue
        after = masked[match.end():match.end() + 40].strip()
        if re.match(r"[A-Z][A-Za-z]{2,}", after):
            issues.append(Issue(path, f"house number {number} is not in the agent record"))

    segments = re.split(r"(?<=[.!?])\s+|\n+", text)
    for sentence in segments:
        addresses = [(number, street) for number, street in
                     re.findall(r"\b(\d{2,6})\s+([A-Z][A-Za-z]+)", sentence)
                     if number not in facts["zips"]]
        prices = [int(match.group(1).replace(",", "")) for match in re.finditer(r"\$([\d,]{4,})", sentence)]
        if not addresses or not prices:
            continue
        allowed: set[int] = set()
        # Every address in the sentence, by house number or by street name, so a caption
        # that lists three closings does not fail because of the order it lists them in.
        for number, street in addresses:
            for row in facts["house_numbers"].get(number) or []:
                if isinstance(row.get("soldPrice"), (int, float)):
                    allowed.add(int(row["soldPrice"]))
            for row in facts["streets"].get(street.lower()) or []:
                if isinstance(row.get("soldPrice"), (int, float)):
                    allowed.add(int(row["soldPrice"]))
        for word in re.findall(r"[A-Za-z]{4,}", sentence):
            for row in facts["streets"].get(word.lower()) or []:
                if isinstance(row.get("soldPrice"), (int, float)):
                    allowed.add(int(row["soldPrice"]))
        for value in prices:
            if allowed and value not in allowed:
                issues.append(Issue(path, f"{addresses[0][0]} is paired with ${value:,}, "
                                          f"but the record shows {sorted(allowed)}"))

    for sentence in segments:
        if not re.search(r"\b\d{2,6}\s+[A-Z][A-Za-z]+", sentence):
            continue
        for match in re.finditer(r"\b([A-Za-z]+|\d+)[- ]bed", sentence):
            beds = _number(match.group(1))
            if beds is not None and facts["beds"] and beds not in facts["beds"]:
                issues.append(Issue(path, f"{beds} beds does not appear in the record"))
        for match in re.finditer(r"\b([A-Za-z]+|\d+)[- ]bath", sentence):
            baths = _number(match.group(1))
            if baths is not None and facts["baths"] and baths not in facts["baths"]:
                issues.append(Issue(path, f"{baths} baths does not appear in the record"))
    return issues


def _number(token: str) -> int | None:
    token = token.lower().strip()
    if token.isdigit():
        return int(token)
    return WORD_NUMBERS.get(token)


# --------------------------------------------------------------------------- #
# distinctness
# --------------------------------------------------------------------------- #

def _addresses_in(day: dict) -> set[str]:
    text = _day_text(day)
    # A price followed by a title-cased label ("$355,000 Low") otherwise looks like
    # the street address "000 Low" to the deliberately simple address matcher.
    text = re.sub(r"\$[\d,]+", " MONEY ", text)
    text = re.sub(r"[\d,]+\s*(?:sq\.?\s*ft|square feet|sqft)", " SQFT ", text, flags=re.I)
    found = set()
    for match in re.finditer(r"\b(\d{3,4})\s+[A-Z][A-Za-z]+", text):
        found.add(match.group(1))
    return found


def check_distinctness(days: list[dict], offer_name: str = "") -> list[Issue]:
    """Every issue is attributed to one day, so the caller can regenerate just that day."""
    issues: list[Issue] = []
    formats = [str(day.get("format") or "") for day in days]
    objectives = [str(day.get("objective") or "") for day in days]
    ctas = [_norm((day.get("placements") or [{}])[0].get("cta") or
                  ((day.get("creative") or {}).get("reel") or {}).get("cta") or "") for day in days]
    hooks = [((day.get("creative") or {}).get("reel") or {}).get("hook")
             or ((day.get("creative") or {}).get("static") or {}).get("headline")
             or ((day.get("creative") or {}).get("carousel") or {}).get("cover") or ""
             for day in days]

    if len(set(formats)) < 3:
        issues.append(Issue("days", f"only {len(set(formats))} distinct formats across seven days"))
    seen: dict[str, int] = {}
    for index, fmt in enumerate(formats):
        seen[fmt] = seen.get(fmt, 0) + 1
        if seen[fmt] > MAX_FORMAT_REPEAT:
            issues.append(Issue(f"day-{index + 1}", f"format {fmt!r} used {seen[fmt]} times "
                                                     f"(max {MAX_FORMAT_REPEAT})"))

    if len(set(objectives)) < 2:
        issues.append(Issue("days", "every day carries the same objective"))
    seen = {}
    for index, objective in enumerate(objectives):
        seen[objective] = seen.get(objective, 0) + 1
        if seen[objective] > MAX_OBJECTIVE_DAYS:
            issues.append(Issue(f"day-{index + 1}", f"objective {objective!r} on {seen[objective]} days "
                                                     f"(max {MAX_OBJECTIVE_DAYS})"))

    for index, cta in enumerate(ctas):
        if not cta:
            issues.append(Issue(f"day-{index + 1}", "no call to action"))
        elif ctas.count(cta) > 1:
            issues.append(Issue(f"day-{index + 1}", f"call to action repeats: {cta[:50]!r}"))

    for i in range(len(days)):
        for j in range(i + 1, len(days)):
            score = _similar(days[i].get("concept") or days[i].get("topic"),
                             days[j].get("concept") or days[j].get("topic"))
            if score > SIMILARITY_LIMIT:
                issues.append(Issue(f"day-{j + 1}", f"concept is {score:.0%} the same as day {i + 1}"))
            hook_score = _similar(hooks[i], hooks[j])
            if hook_score > SIMILARITY_LIMIT:
                issues.append(Issue(f"day-{j + 1}", f"hook is {hook_score:.0%} the same as day {i + 1}"))

    property_days: dict[str, list[int]] = {}
    for index, day in enumerate(days):
        for address in _addresses_in(day):
            property_days.setdefault(address, []).append(index + 1)
    for address, where in property_days.items():
        for overflow in where[MAX_PROPERTY_DAYS:]:
            issues.append(Issue(f"day-{overflow}", f"address {address} carries {len(where)} days {where} "
                                                   f"(max {MAX_PROPERTY_DAYS})"))

    if offer_name:
        offer_days = [index + 1 for index, day in enumerate(days)
                      if _names_offer(day.get("concept") or day.get("topic"), offer_name)]
        for overflow in offer_days[MAX_OFFER_DAYS:]:
            issues.append(Issue(f"day-{overflow}", f"the offer {offer_name!r} is repeated on days "
                                                   f"{offer_days} (max {MAX_OFFER_DAYS})"))
    return issues


def check_slot_distinctness(slots: list[dict], offer_name: str = "") -> list[Issue]:
    """The same variety rules, applied to the outline before any copy is written."""
    issues: list[Issue] = []
    formats = [str(slot.get("format") or "") for slot in slots]
    objectives = [str(slot.get("objective") or "") for slot in slots]
    ctas = [_norm(slot.get("cta")) for slot in slots]

    if len(set(formats)) < 3:
        issues.append(Issue("outline", f"only {len(set(formats))} distinct formats across seven days"))
    seen: dict[str, int] = {}
    for index, fmt in enumerate(formats):
        seen[fmt] = seen.get(fmt, 0) + 1
        if seen[fmt] > MAX_FORMAT_REPEAT:
            issues.append(Issue(f"day-{index + 1}", f"format {fmt!r} used {seen[fmt]} times"))
    seen = {}
    for index, objective in enumerate(objectives):
        seen[objective] = seen.get(objective, 0) + 1
        if seen[objective] > MAX_OBJECTIVE_DAYS:
            issues.append(Issue(f"day-{index + 1}", f"objective {objective!r} on {seen[objective]} days"))
    for index, cta in enumerate(ctas):
        if not cta:
            issues.append(Issue(f"day-{index + 1}", "no call to action"))
        elif ctas.count(cta) > 1:
            issues.append(Issue(f"day-{index + 1}", f"call to action repeats: {cta[:50]!r}"))

    for i in range(len(slots)):
        for j in range(i + 1, len(slots)):
            score = _similar(slots[i].get("concept"), slots[j].get("concept"))
            if score > SIMILARITY_LIMIT:
                issues.append(Issue(f"day-{j + 1}", f"concept is {score:.0%} the same as day {i + 1}"))

    property_days: dict[str, list[int]] = {}
    for index, slot in enumerate(slots):
        for prop in slot.get("properties") or []:
            property_days.setdefault(_norm(prop), []).append(index + 1)
    for prop, where in property_days.items():
        for overflow in where[MAX_PROPERTY_DAYS:]:
            issues.append(Issue(f"day-{overflow}", f"property {prop!r} on days {where}"))

    if offer_name:
        offer_days = [index + 1 for index, slot in enumerate(slots)
                      if _names_offer(slot.get("concept"), offer_name)]
        for overflow in offer_days[MAX_OFFER_DAYS:]:
            issues.append(Issue(f"day-{overflow}", f"the offer {offer_name!r} is repeated on days {offer_days}"))
    return issues


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #

def _req(obj: Any, key: str, kind: type, path: str, issues: list[Issue], *, nonempty: bool = False):
    if not isinstance(obj, dict):
        issues.append(Issue(path, "not an object"))
        return None
    value = obj.get(key)
    if value is None:
        issues.append(Issue(path, f"missing {key}"))
        return None
    if kind is int and isinstance(value, bool):
        issues.append(Issue(path, f"{key} must be a number"))
        return None
    if not isinstance(value, kind):
        issues.append(Issue(path, f"{key} must be {kind.__name__}, not {type(value).__name__}"))
        return None
    if nonempty and isinstance(value, str) and not value.strip():
        issues.append(Issue(path, f"{key} is empty"))
        return None
    return value


def validate_context(data: Any) -> list[Issue]:
    issues: list[Issue] = []
    path = "context"
    if not isinstance(data, dict):
        return [Issue(path, "not an object")]
    for key in ("audience", "positioning"):
        _req(data, key, str, f"{path}.{key}", issues, nonempty=True)
    for key in ("voice", "proofPoints", "bannedClaims"):
        value = _req(data, key, list, f"{path}.{key}", issues)
        if isinstance(value, list) and len(value) < 2:
            issues.append(Issue(f"{path}.{key}", "needs at least two entries"))
    pillars = _req(data, "pillars", list, f"{path}.pillars", issues)
    if isinstance(pillars, list) and len(pillars) < 3:
        issues.append(Issue(f"{path}.pillars", "needs at least three pillars"))
    offer = _req(data, "offer", dict, f"{path}.offer", issues)
    if isinstance(offer, dict):
        _req(offer, "name", str, f"{path}.offer.name", issues, nonempty=True)
        _req(offer, "deliverable", str, f"{path}.offer.deliverable", issues, nonempty=True)
    return issues


FORMATS = ("reel", "carousel", "story", "static", "text")
OBJECTIVES = ("visibility", "recognition", "inquiries")


def validate_outline(data: Any, expected: int) -> list[Issue]:
    issues: list[Issue] = []
    slots = data.get("slots") if isinstance(data, dict) else None
    if not isinstance(slots, list) or len(slots) != expected:
        return [Issue("outline", f"needs exactly {expected} slots")]
    for index, slot in enumerate(slots):
        path = f"outline.slots[{index}]"
        if not isinstance(slot, dict):
            issues.append(Issue(path, "not an object"))
            continue
        _req(slot, "concept", str, path, issues, nonempty=True)
        fmt = _req(slot, "format", str, path, issues)
        if fmt and fmt not in FORMATS:
            issues.append(Issue(path, f"unknown format {fmt!r}"))
        objective = _req(slot, "objective", str, path, issues)
        if objective and objective not in OBJECTIVES:
            issues.append(Issue(path, f"unknown objective {objective!r}"))
        _req(slot, "cta", str, path, issues, nonempty=True)
        props = _req(slot, "properties", list, path, issues)
        if isinstance(props, list) and len(props) > 2:
            issues.append(Issue(path, "more than two properties on one day"))
    return issues


def validate_day(day: Any, index: int, channels: list[str]) -> list[Issue]:
    issues: list[Issue] = []
    path = f"day-{index}"
    if not isinstance(day, dict):
        return [Issue(path, "not an object")]
    for key in ("topic", "rationale", "concept"):
        _req(day, key, str, path, issues, nonempty=True)
    fmt = _req(day, "format", str, path, issues)
    if fmt and fmt not in FORMATS:
        issues.append(Issue(path, f"unknown format {fmt!r}"))
    objective = _req(day, "objective", str, path, issues)
    if objective and objective not in OBJECTIVES:
        issues.append(Issue(path, f"unknown objective {objective!r}"))
    minutes = _req(day, "minutes", int, path, issues)
    if isinstance(minutes, int) and not 5 <= minutes <= 300:
        issues.append(Issue(path, f"minutes {minutes} outside 5-300"))
    if not isinstance(day.get("evidence"), list) or not day["evidence"]:
        issues.append(Issue(path, "evidence is empty"))

    creative = _req(day, "creative", dict, path, issues)
    if isinstance(creative, dict) and fmt in ("reel", "carousel", "story", "static"):
        if not isinstance(creative.get(fmt), dict):
            issues.append(Issue(f"{path}.creative", f"missing the {fmt} object"))
    if fmt == "reel" and isinstance(creative, dict) and isinstance(creative.get("reel"), dict):
        reel = creative["reel"]
        if not reel.get("hook"):
            issues.append(Issue(f"{path}.reel.hook", "missing hook"))
        scenes = reel.get("scenes")
        if not isinstance(scenes, list) or not 2 <= len(scenes) <= 6:
            issues.append(Issue(f"{path}.reel.scenes", "needs 2-6 scenes"))
        else:
            for scene_index, scene in enumerate(scenes):
                for key in ("at", "spoken", "overlay", "videoPrompt"):
                    if not isinstance(scene, dict) or not str(scene.get(key) or "").strip():
                        issues.append(Issue(f"{path}.reel.scenes[{scene_index}]", f"missing {key}"))

    placements = _req(day, "placements", list, path, issues)
    if isinstance(placements, list):
        seen: set[str] = set()
        for placement_index, placement in enumerate(placements):
            ppath = f"{path}.placements[{placement_index}]"
            if not isinstance(placement, dict):
                issues.append(Issue(ppath, "not an object"))
                continue
            channel = placement.get("channel")
            if channel not in channels:
                issues.append(Issue(ppath, f"channel {channel!r} was not chosen"))
                continue
            if channel in seen:
                issues.append(Issue(ppath, f"duplicate placement for {channel}"))
            seen.add(channel)
            if not re.match(r"^\d{2}:\d{2}$", str(placement.get("time") or "")):
                issues.append(Issue(ppath, "time must be HH:MM"))
            if not str(placement.get("caption") or "").strip():
                issues.append(Issue(ppath, "empty caption"))
            limit = {"instagram": 2200, "linkedin": 3000, "facebook": 63206}.get(channel or "")
            if limit and len(str(placement.get("caption") or "")) > limit:
                issues.append(Issue(ppath, f"caption over the {channel} limit"))
        if fmt != "text" and not placements:
            issues.append(Issue(path, "a publishing day needs at least one placement"))
    return issues


def validate_sequence(data: Any) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(data, dict):
        return [Issue("sequence", "not an object")]
    for key in ("name", "goal", "timing", "exit"):
        _req(data, key, str, f"sequence.{key}", issues, nonempty=True)
    emails = _req(data, "emails", list, "sequence.emails", issues)
    if isinstance(emails, list):
        if not 3 <= len(emails) <= 6:
            issues.append(Issue("sequence.emails", "needs 3-6 emails"))
        for index, email in enumerate(emails):
            path = f"sequence.emails[{index}]"
            if not isinstance(email, dict):
                issues.append(Issue(path, "not an object"))
                continue
            for key in ("subject", "preview", "body", "cta"):
                if not str(email.get(key) or "").strip():
                    issues.append(Issue(path, f"missing {key}"))
            if len(str(email.get("subject") or "")) > 60:
                issues.append(Issue(path, "subject over 60 characters"))
            body = str(email.get("body") or "")
            if "unsubscribe" not in body.lower():
                issues.append(Issue(path, "no unsubscribe line"))
    return issues


def validate_playbooks(data: Any, channels: list[str]) -> list[Issue]:
    issues: list[Issue] = []
    books = data.get("playbooks") if isinstance(data, dict) else None
    if not isinstance(books, list):
        return [Issue("playbooks", "missing playbooks list")]
    named = [str(book.get("channel")) for book in books if isinstance(book, dict)]
    for channel in channels:
        if channel not in named:
            issues.append(Issue("playbooks", f"no playbook for {channel}"))
    for index, book in enumerate(books):
        path = f"playbooks[{index}]"
        if not isinstance(book, dict):
            issues.append(Issue(path, "not an object"))
            continue
        for key in ("channel", "account", "cadence"):
            if not str(book.get(key) or "").strip():
                issues.append(Issue(path, f"missing {key}"))
        if not isinstance(book.get("limits"), dict):
            issues.append(Issue(path, "missing limits"))
    return issues


# --------------------------------------------------------------------------- #
# the copy-editing skill, over every script
# --------------------------------------------------------------------------- #

REVIEW_SYSTEM = """You are the copy editor for one real-estate agent's campaign. You are
running the copy-editing skill supplied below. For each day you receive the text that would
be spoken, printed or pasted as a caption.

Report an issue only when it would embarrass the agent or misstate a fact: garbled or
ungrammatical sentences, a number that does not make sense, a claim the record cannot support,
an AI tell, or copy that reads as written for nobody in particular. Do not report taste,
style preferences or opportunities. Return one JSON object and nothing else."""


def review_copy(days: list[dict], ask) -> dict[int, list[str]]:
    """One model pass over all seven days. `ask(system, user) -> dict` is injected.

    Kept as a capability of this module, not a caller: the build stopped running it
    (2026-12-23) because the pass cost ~48 s on every plan and usually bought a second
    repair round. `lint_text` and `check_facts` are what the gates use now.
    """
    payload = []
    for day in days:
        payload.append({
            "day": day.get("day"),
            "concept": day.get("concept") or day.get("topic"),
            "text": _day_text(day)[:2400],
        })
    user = ("Review each day. Return {\"days\": [{\"day\": n, \"issues\": [\"one sentence each\"]}]}. "
            "An empty list means the day can ship.\n\n" + json.dumps(payload, indent=1))
    data = ask(REVIEW_SYSTEM + "\n\n" + skill_roster.block("qa"), user)
    out: dict[int, list[str]] = {}
    for row in data.get("days") or []:
        try:
            number = int(row.get("day"))
        except (TypeError, ValueError):
            continue
        issues = [str(item).strip() for item in (row.get("issues") or []) if str(item).strip()]
        if issues:
            out[number] = issues
    return out


def check_campaign(campaign: dict, agent_row: dict, channels: list[str],
                   offer_name: str = "") -> list[Issue]:
    """Every deterministic check, in one pass. Schema first, then facts, then variety."""
    issues: list[Issue] = []
    issues += validate_context(campaign.get("context"))
    issues += validate_sequence((campaign.get("sequences") or [{}])[0])
    issues += validate_playbooks(campaign.get("playbooks"), channels)
    days = campaign.get("days") or []
    for index, day in enumerate(days, 1):
        issues += validate_day(day, index, channels)
    if len(days) != 7:
        issues.append(Issue("days", f"expected 7 days, found {len(days)}"))
    issues += check_distinctness(days, offer_name)
    for index, day in enumerate(days, 1):
        path = f"day-{index}"
        issues += check_facts(day, agent_row, path)
        issues += lint_text(_day_text(day), path)
    return issues
