"""Resolve a real-estate agent's MLS identity, then fetch their closed sales.

Two endpoints, because each question is only answerable on one API version and
the vendor says so in two different places:

- `listing_agent_name` / `selling_agent_name` exist ONLY on /v3/MLSSearch. v2
  has no agent-name filter at all — its only name filters are
  `listing_office_name` / `selling_office_name`, i.e. offices, not people — so
  a typed name can never reach the wire on v2.
- `sold_date_min` is UNSUPPORTED on v3: the error catalog lists it by name
  under `UNSUPPORTED_FILTER` and answers 400. v3's schema page still advertises
  it, so the schema is not evidence; the error page is.

The two mistakes therefore fail differently — a name filter on v2 is a loud
400, a sold-date filter on v3 is a 400 that reads like a bad request — which is
why the split is stated here rather than left to the call sites.

v3 is not v2 with a new path, and the difference is silent. Measured on a real
row, the v3 agent object is:

    {"name": "Kristie Bryant", "mlsCode": "672199",
     "emails": ["kristie@bestofaustinliving.com", ...],
     "phones": ["5129949206"],
     "nameVariants": ["Kristie Bryant", "Kristie@BestOfAustinLiving.com"]}

`email` is now `emails[]`, `phone` is `phones[]`, `fullName` is `name`, and
`mlsAgentId` — which v2 did carry as `"ATS::13973097"` — does not exist in v3
at all. So `mlsCode` is the only identity key available, and everything here
merges and dedupes on it plus the board.

Candidates do not come from `data[]`. v3 returns a ready-made disambiguation
list in `warnings[].matches`, and for "Kristie Bryant" that list contains
deliberate near-misses (`Kristin Bryan Bell`, `KRISTIN BRYAN PIERCE`,
`Christie Bryant`) alongside the real person once per board. `data[]` is only
consulted when there is no warnings block, which is what an unambiguous name
produces — skipping that fallback makes an unambiguous name return nothing.
"""

from __future__ import annotations

import concurrent.futures
import re
import unicodedata
from datetime import date

from . import config, mls

# v3 name search; v2 sold fetch. See the module docstring for why they differ.
V3_ENDPOINT = "/v3/MLSSearch"
V2_ENDPOINT = "/v2/MLSSearch"

# Rows read per side. Their agent/office/address sections are where each
# candidate's brokerage and location come from, so one wider page costs one
# call instead of one call per candidate.
ROW_SAMPLE = 100

# Top candidates whose rows carried no office. Each costs one small call, and
# this is the only per-candidate spend in the resolver.
MAX_FALLBACK = 4

# The whole portfolio fetch, both sides and every key attempt, stays inside
# this. A value costs 2 calls to probe (one count per side) and 2 more to
# sample, so 15 covers a three-key fallback chain with room to spare.
MAX_CALLS = 15

# Closed sales sampled per side per matched key.
SAMPLE_SIZE = 50

# Closings handed to the UI. The sample is wider; the panel shows the top.
MAX_CLOSINGS = 20

# The portfolio window. A rolling two-year record is what an agent markets
# with; all-time would mix 2019 prices into a median the copywriter quotes.
PORTFOLIO_MONTHS = 24

# Closed LEASES come back as "sold" — the MLS closes a rental the same way it
# closes a sale, with the monthly rent in the sold-price field. Measured on this
# key, 2026-12-15, MLS code 672199, 24-month window: 36 seller-side results
# without this filter and 26 with it, so ten "sales" were rentals. They inflate
# the closing count, drag the price range down toward four figures and skew
# every median the copywriter would quote. Excluded in the request (so the count
# headline is right too, not just the sample) and filtered again in
# `_sold_record()` — a closed rental that still arrives must not count as a sale.
EXCLUDE_LEASES = [
    {"listing_property_type": "RESIDENTIAL_LEASE"},
    {"listing_property_type": "RENTAL"},
    {"listing_property_type": "COMMERCIAL_FOR_LEASE"},
]

# v2 spells the same three keys on both sides of the deal. `listing_agent_*`
# finds the homes they sold for a seller, `selling_agent_*` the homes they
# bought for a buyer; most agents appear on both and neither number alone is
# their production.
_FILTER_FIELDS = {
    "email": ("listing_agent_email", "selling_agent_email"),
    "mls_code": ("listing_agent_mls_code", "selling_agent_mls_code"),
    "phone": ("listing_agent_phone", "selling_agent_phone"),
}

_KEY_LABEL = {"email": "MLS email", "mls_code": "MLS code", "phone": "phone"}

# v3 answers "nothing matched" with a 400 on some queries rather than the 200 +
# recordCount 0 the docs describe. That is a result, not an outage.
_NO_RESULTS_RE = re.compile(r"no results|no matches|returned 0|nothing found", re.I)

# One agent works at one brokerage at a time, and the same first + last name at
# the same office is one person on different boards.
_BROKERAGE_STOPWORDS = {
    "real", "estate", "realty", "group", "inc", "llc", "the", "and", "co",
    "company", "homes", "properties",
}

_NO_MATCH_WARNING = (
    "No closed sales matched this agent's MLS email, MLS code or phone. The MLS "
    "may file them under an email or code this record does not carry, or they "
    "may have no closed sales on this feed."
)

_CO_AGENT_WARNING = (
    "Co-listed and co-sold deals are not included — the sold-record API version "
    "this profile uses cannot search for them. The counts may undercount deals "
    "where a co-agent took part."
)


class AgentError(RuntimeError):
    """The agent question cannot be answered.

    A v3 400 is carried verbatim: it is a validation answer ("agent name must
    include at least a first and last name"), not an outage, and the route
    shows the vendor's own sentence to the user rather than a paraphrase.
    """


# The call cap is a loop guard, not one of the module's errors: no route ever
# sees it. It stays a local control-flow signal so it never escapes as an
# AgentError the way a real upstream failure should.
class _BudgetExhausted(Exception):
    """Internal: the per-profile call cap stopped the fetch before it finished."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

def _num(value) -> float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first(*values):
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


def _norm_name(value: str) -> str:
    """Letters and single spaces only. Used for every name comparison.

    Accents are folded first (`Muñoz` -> `munoz`). Without that the accent is
    not a letter, so it became a word break and the *same* person scored as a
    stranger: a query "Ana Munoz" against the candidate "Ana Muñoz" compared
    last names `munoz` / `oz` and ranked 0.15, below the near-misses. Folding is
    also what makes a code-page-typed name match an accented one.
    """
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", " ", text.lower())).strip()


def _code_core(code: str) -> str:
    """The part of an MLS code that survives a board change.

    `ccbe-bar268376` and `bar268376` -> `268376`; `mfr271516316` -> `271516316`;
    `cr-dwmarjul` -> `dwmarjul`. Used only to merge one person's board entries.
    """
    core = re.sub(r"^[a-z]+-", "", code.lower().strip())
    if re.fullmatch(r"[a-z]+\d+", core):
        core = re.sub(r"^[a-z]+", "", core)
    return core


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (0 if char_a == char_b else 1)))
        previous = current
    return previous[-1]


def _name_score(query: str, candidate: str) -> float:
    """How close a matched name is to what was typed.

    v3 is fuzzier than a user expects — "Kristie Bryant" also returns
    "Christie Bryant" and "Kristin Bryan Bell" — so candidates are ranked,
    never discarded.
    """
    typed = _norm_name(query).split(" ")
    seen = _norm_name(candidate).split(" ")
    if not typed or not seen:
        return 0.0
    if typed == seen:
        return 1.0
    typed_first, typed_last = typed[0], typed[-1]
    seen_first, seen_last = seen[0], seen[-1]
    same_last = seen_last == typed_last or typed_last in seen
    if same_last and seen_first == typed_first:
        return 0.9  # middle initial / middle name
    if same_last and (seen_first.startswith(typed_first) or typed_first.startswith(seen_first)):
        return 0.75
    if same_last and _edit_distance(seen_first, typed_first) <= 1:
        return 0.6  # Kristie / Christie
    if same_last:
        return 0.35
    return 0.15


def _brokerage_score(typed: str | None, office: str | None) -> float:
    if not typed or not office:
        return 0.0
    stop = _BROKERAGE_STOPWORDS

    def tokens(text: str) -> set[str]:
        return {t for t in _norm_name(text).split(" ") if len(t) > 1 and t not in stop}

    wanted, found = tokens(typed), tokens(office)
    if not wanted or not found:
        return 0.0
    return sum(1 for token in wanted if token in found) / len(wanted)


def _zip_score(typed: str | None, zip_code: str | None) -> float:
    if not typed or not zip_code:
        return 0.0
    typed, zip_code = str(typed).strip(), str(zip_code).strip()
    if not typed or not zip_code:
        return 0.0
    if typed == zip_code:
        return 1.0
    if len(typed) >= 5 and len(zip_code) >= 5 and typed[:5] == zip_code[:5]:
        return 1.0  # ZIP+4 on one side
    if typed[:3] == zip_code[:3]:
        return 0.6  # same delivery area
    return 0.0


def _vendor_message(body) -> str:
    """The vendor's own sentence, verbatim, from whichever key it used."""
    if not isinstance(body, dict):
        return ""
    for key in ("message", "errorMessage", "detail", "error", "statusMessage"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = _vendor_message(value)
            if nested:
                return nested
    return ""


def _iso_date(value) -> str | None:
    """`YYYY-MM-DD` from an MLS timestamp, or None when unparseable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace(" UTC", "Z").replace(" ", "T")
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    return match.group(0) if match else None


def _canonical_mls_number(raw: str) -> str:
    """Strip a board suffix so one sale matches across boards.

    Boards mangle the number (`260001578` on CASMLS-R, `260001578SD` on
    CAMRMLS-P). Only a short alpha suffix after six or more digits is removed;
    genuinely alphanumeric numbers (`NDP2601416`) are left alone.
    """
    match = re.match(r"^(\d{6,})[A-Z]{1,3}$", raw)
    return match.group(1) if match else raw


def _row_date(row: dict) -> str:
    """A row's most meaningful date: closed, else listed, else last touched."""
    return str(_first(row.get("closeDate"), row.get("listingContractDate"),
                      row.get("onMarketDate"), row.get("modificationTimestamp")) or "")


# --------------------------------------------------------------------------- #
# part 1 — the v3 resolver
# --------------------------------------------------------------------------- #

def _search_side(payload: dict) -> dict:
    """One v3 name-search call. Returns the parsed envelope, {} for an empty side.

    A 400 is not retried: sending the same body again returns the same
    sentence and spends another call.

    HTTP 200 is checked *and* the envelope's own `statusCode`, because on this
    vendor a 200 carries the real result (CLAUDE.md's headline gotcha). A 200
    whose body says 403 `MLS_PLAN_REQUIRED` used to be read as "this agent does
    not exist", which is the worst possible rendering of a billing problem.
    """
    try:
        status, body = mls.post(V3_ENDPOINT, payload, config.mls_key(), timeout=60)
    except mls.MlsError as exc:
        raise AgentError(str(exc)) from exc

    # An absent `statusCode` is not an error: it just means this envelope did
    # not repeat the HTTP status, and `status` is then the only signal there is.
    inner = body.get("statusCode") if isinstance(body, dict) else None
    inner = inner if isinstance(inner, int) and not isinstance(inner, bool) else status
    effective = inner if inner >= 400 else status

    if effective == 200:
        return body if isinstance(body, dict) else {}

    message = _vendor_message(body) or f"MLS name search failed (HTTP {effective})"
    # One side being empty is normal: a buyer's agent may exist only under
    # `selling_agent_name`, and the vendor signals "nothing on this side" with
    # a 400. Anything else is a real answer and is carried verbatim.
    if effective == 400 and _NO_RESULTS_RE.search(message):
        return {}
    raise AgentError(message)


def _matches_from(body: dict, field: str, section: str, typed: str) -> list[dict]:
    """The candidate list: `warnings[].matches`, or the rows when there is none.

    An unambiguous name produces no warnings block at all, so the fallback is
    not optional — dropping it makes single-agent names return nothing.

    The fallback is stricter than the warnings list, because the vendor's own
    list is a curated near-miss set while rows are whatever the search returned.
    Measured 2026-12-15: `listing_agent_name: "Dana Whitfield"` — a name on no
    record — came back with 6 rows, no warnings, owned by Janet Starr. Offered
    as a candidate, that is a stranger a user could confirm as themselves, and
    every downstream use (copy byline, reel footer) would carry a name that is
    not theirs. So a fallback row survives only when its name shares the typed
    surname (score >= 0.35): exact, middle-name and one-letter-typo matches
    still pass, an unrelated name does not.
    """
    found: list[dict] = []
    warnings = body.get("warnings")
    if isinstance(warnings, list):
        for warning in warnings:
            if not isinstance(warning, dict):
                continue
            named = warning.get("field")
            if named and named != field:
                continue
            for match in warning.get("matches") or []:
                if isinstance(match, dict):
                    found.append(match)
    if found:
        return found

    for row in body.get("data") or []:
        if not isinstance(row, dict):
            continue
        agent = row.get(section)
        if not (isinstance(agent, dict) and agent.get("name") and agent.get("mlsCode")):
            continue
        if _name_score(typed, str(agent.get("name"))) < 0.35:
            continue
        found.append({
            "agentName": agent.get("name"),
            "mlsCode": agent.get("mlsCode"),
            "mlsBoardName": row.get("mlsBoardName"),
            # One row is one listing, so the row count *is* the listing count —
            # `add()` sums these per person. It is capped by `ROW_SAMPLE`, so
            # the figure can understate a prolific agent but never inflate one.
            "listingCount": 1,
        })
    return found


def _collect_offices(body: dict, agent_key: str, office_key: str,
                     offices: dict, casing: dict) -> None:
    """Latest office, city and phone per person from the returned rows.

    An agent who moved shows their current brokerage, and `warnings[].matches`
    lowercases every code while the rows carry its true casing — the v2 sold
    fetch is case-sensitive (`a408203` finds 0 sales, `A408203` finds 58), so
    the rows are also the casing oracle.
    """
    for row in body.get("data") or []:
        if not isinstance(row, dict):
            continue
        agent = row.get(agent_key)
        if not isinstance(agent, dict):
            continue
        name, code = agent.get("name"), agent.get("mlsCode")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(code, str) or not code.strip():
            continue
        casing[code.lower()] = code

        person_id = f"{_norm_name(name)}|{_code_core(code)}"
        when = _row_date(row)
        seen = offices.get(person_id)
        if seen and seen["seenAt"] >= when:
            continue

        office = row.get(office_key) if isinstance(row.get(office_key), dict) else {}
        address = row.get("address") if isinstance(row.get("address"), dict) else {}
        phones = agent.get("phones")
        phone = phones[0] if isinstance(phones, list) and phones else None
        # v3's agent object carries `emails[]` but `warnings[].matches` does
        # not, so the rows are the only place a candidate's email can come
        # from — and email is `portfolio()`'s strongest key. Dropping it made
        # every profile fall through to the MLS code (verified live: the row
        # for code 672199 carries two addresses, and the candidate used to
        # come back with `email: null`).
        emails = agent.get("emails")
        email = next((e for e in emails if isinstance(e, str) and e.strip()), None) \
            if isinstance(emails, list) else None
        offices[person_id] = {
            "brokerage": office.get("name"),
            "city": _first(address.get("city")),
            "state": _first(address.get("state"), address.get("stateOrProvince")),
            "zip": _first(address.get("zip"), address.get("zipCode")),
            "phone": phone if isinstance(phone, str) and phone else None,
            "email": email,
            "seenAt": when,
        }


def _fill_office(person: dict) -> str | None:
    """One small lookup for a candidate whose rows carried no office.

    Returns the true casing of the code it saw, if any, so the caller can
    repair `warnings[].matches`' lowercase copy.
    """
    as_listing = person["listingSideCount"] >= person["buyerSideCount"]
    side = "listing" if as_listing else "selling"
    payload = {
        "size": 1,
        f"{side}_agent_mls_code": person["mlsCode"],
        "field_sections": [f"{side}Agent", f"{side}Office", "address"],
    }
    try:
        status, body = mls.post(V3_ENDPOINT, payload, config.mls_key(), timeout=60)
    except (mls.MlsError, AgentError):
        return None
    if status != 200 or not isinstance(body, dict):
        return None

    rows = body.get("data")
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    if row is None:
        return None

    agent = row.get(f"{side}Agent") if isinstance(row.get(f"{side}Agent"), dict) else {}
    office = row.get(f"{side}Office") if isinstance(row.get(f"{side}Office"), dict) else {}
    address = row.get("address") if isinstance(row.get("address"), dict) else {}
    phones = agent.get("phones")
    person["phone"] = phones[0] if isinstance(phones, list) and phones else person["phone"]
    emails = agent.get("emails")
    person["email"] = (next((e for e in emails if isinstance(e, str) and e.strip()), None)
                       if isinstance(emails, list) else None) or person.get("email")
    person["brokerage"] = office.get("name") or person["brokerage"]
    person["city"] = _first(address.get("city"), person["city"])
    person["state"] = _first(address.get("state"), address.get("stateOrProvince"), person["state"])
    person["zip"] = _first(address.get("zip"), address.get("zipCode"), person["zip"])
    person["seenAt"] = _row_date(row)
    code = agent.get("mlsCode")
    return code if isinstance(code, str) and code else None


def _merge_same_brokerage(people: list[dict]) -> list[dict]:
    """One first + last name at one office is one person across boards.

    "Julie A Martinez" (a408203) and "Julie Martinez" (bar268376) are the same
    agent at the same brokerage. Rows with no known office are never merged —
    that rule is what stops two same-named strangers collapsing into one.
    """
    merged: list[dict] = []
    by_key: dict[str, dict] = {}

    for person in people:
        office = _norm_name(person["brokerage"] or "")
        tokens = _norm_name(person["name"]).split(" ")
        first_last = f"{tokens[0]} {tokens[-1]}" if len(tokens) >= 2 else ""
        key = f"{first_last}|{office}" if office and first_last else ""
        target = by_key.get(key) if key else None
        if target is None:
            merged.append(person)
            if key:
                by_key[key] = person
            continue

        target["listingSideCount"] += person["listingSideCount"]
        target["buyerSideCount"] += person["buyerSideCount"]
        for code in person["mlsCodes"]:
            if code not in target["mlsCodes"]:
                target["mlsCodes"].append(code)
        for board in person["boards"]:
            if board not in target["boards"]:
                target["boards"].append(board)
        for code, count in person["codeCounts"].items():
            target["codeCounts"][code] = target["codeCounts"].get(code, 0) + count
        target["score"] = max(target["score"], person["score"])
        if person["seenAt"] > target["seenAt"]:
            for field in ("city", "state", "zip"):
                target[field] = person[field]
            target["phone"] = person["phone"] or target["phone"]
            target["seenAt"] = person["seenAt"]
        if target["phone"] is None:
            target["phone"] = person["phone"]

    return merged


def search_by_name(name: str, *, zip: str | None = None, brokerage: str | None = None,
                   limit: int = 15) -> tuple[list[dict], list[str]]:
    """Typed name -> (ranked candidates, side failures). 2 calls, plus at most 4.

    The second element is why a degraded search is not silent: if one side of
    the deal failed (a 503, a timeout), the candidates that come back are the
    *other* side only, and an agent's buyer-side listings would simply be
    missing from the picker with nothing to say so. The route stores that as
    `mlsError` and the UI shows it beside the list.

    Both sides of the deal are searched because a buyer's agent may appear only
    under `selling_agent_name`. ZIP and brokerage RANK and never filter, which
    is why neither goes on the wire: v3's `address` filters on the *property's*
    address, not the agent's office, and it filters the candidate list too.

    Measured 2026-12-15 with `listing_agent_name: "Kristie Bryant"`:
    `address: "78704"` cut the result count 1261 -> 27 and the row sample
    12 people -> 2, while `warnings[].matches` stayed at 16 either way — so the
    filter bought no candidate information and cost the office data that both
    the picker and the ZIP ranking read. `address: "90210"` — a ZIP the agent
    has no property in — answered **400 WRONG_ROLE**, which `_search_side`
    correctly reads as "nothing on this side", so half the agent's listings
    vanished from a search the user was told only *ranks* by ZIP.
    """
    typed = (name or "").strip()
    # Count whitespace-separated words, not `_norm_name`'s tokens. That helper
    # splits on the apostrophe and on the accent, so a one-word name ("O'Brien",
    # "Muñoz", "Mary-Jane") reads as two words there and would spend two real
    # calls to be told what v3 answers immediately. `AgentSearchRequest` uses
    # the same rule, so the two can never disagree.
    if len(typed.split()) < 2:
        # v3 answers a single token with this exact 400, so the check spends no
        # call and the user sees the same sentence either way.
        raise AgentError('agent name must include at least a first and last name '
                         '(e.g. "John Smith")')

    # `field_sections` caps at 5 per request and keeps the payload to the three
    # sections this function reads: the agent, their office, and the property
    # address that becomes the candidate's city/state/ZIP.
    listing_payload: dict = {
        "listing_agent_name": typed,
        "size": ROW_SAMPLE,
        "field_sections": ["listingAgent", "listingOffice", "address"],
    }
    selling_payload: dict = {
        "selling_agent_name": typed,
        "size": ROW_SAMPLE,
        "field_sections": ["sellingAgent", "sellingOffice", "address"],
    }
    # No `address` on either payload: ZIP is a ranker only. See the docstring.

    # Each side settles independently: one side failing must not discard the
    # other, and one side empty is normal.
    sides: dict[str, dict] = {}
    failures: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            "listing": pool.submit(_search_side, listing_payload),
            "buyer": pool.submit(_search_side, selling_payload),
        }
        for side, future in futures.items():
            try:
                sides[side] = future.result()
            except AgentError as exc:
                failures.append(str(exc))

    if not sides:
        raise AgentError(failures[0] if failures else "MLS name search failed")

    people: dict[str, dict] = {}

    def add(match: dict, side: str) -> None:
        agent_name = match.get("agentName")
        code = match.get("mlsCode")
        if not isinstance(agent_name, str) or not agent_name.strip():
            return
        if not isinstance(code, str) or not code.strip():
            return
        person_id = f"{_norm_name(agent_name)}|{_code_core(code)}"
        person = people.get(person_id)
        if person is None:
            person = {
                "name": agent_name.strip(),
                "mlsCode": code,
                "mlsCodes": [],
                "boards": [],
                "listingSideCount": 0,
                "buyerSideCount": 0,
                "brokerage": None,
                "city": None,
                "state": None,
                "zip": None,
                "phone": None,
                "email": None,
                "score": _name_score(typed, agent_name),
                "codeCounts": {},
                "seenAt": "",
            }
            people[person_id] = person
        count = int(_num(match.get("listingCount")) or 0)
        if side == "listing":
            person["listingSideCount"] += count
        else:
            person["buyerSideCount"] += count
        if code not in person["mlsCodes"]:
            person["mlsCodes"].append(code)
        board = match.get("mlsBoardName")
        if isinstance(board, str) and board and board not in person["boards"]:
            person["boards"].append(board)
        person["codeCounts"][code] = person["codeCounts"].get(code, 0) + count

    for side, body in sides.items():
        listing_side = side == "listing"
        field = "listing_agent_name" if listing_side else "selling_agent_name"
        section = "listingAgent" if listing_side else "sellingAgent"
        for match in _matches_from(body, field, section, typed):
            add(match, side)

    # Office, city and phone come from the rows at no extra cost.
    offices: dict[str, dict] = {}
    casing: dict[str, str] = {}
    if "listing" in sides:
        _collect_offices(sides["listing"], "listingAgent", "listingOffice", offices, casing)
    if "buyer" in sides:
        _collect_offices(sides["buyer"], "sellingAgent", "sellingOffice", offices, casing)
    for person in people.values():
        seen = offices.get(f"{_norm_name(person['name'])}|{_code_core(person['mlsCode'])}")
        if seen:
            person.update(seen)

    # Only the strongest candidates the rows missed get one lookup each.
    missing = sorted((p for p in people.values() if not p["brokerage"]),
                     key=lambda p: p["score"], reverse=True)[:MAX_FALLBACK]
    if missing:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(missing)) as pool:
            for true_code in pool.map(_fill_office, missing):
                if true_code:
                    casing[true_code.lower()] = true_code

    merged = _merge_same_brokerage(list(people.values()))
    if not merged and failures:
        raise AgentError(failures[0])

    out: list[dict] = []
    for person in merged:
        # The code with the most listings is what the sold fetch uses, and the
        # rows carry its true casing.
        if person["codeCounts"]:
            best = max(person["codeCounts"].items(), key=lambda item: item[1])[0]
        else:
            best = person["mlsCode"]
        person["mlsCode"] = casing.get(best.lower(), best)
        person["mlsCodes"] = [casing.get(code.lower(), code)
                              for code in dict.fromkeys(person["mlsCodes"])]
        person["score"] = round(
            person["score"]
            + 0.5 * _brokerage_score(brokerage, person["brokerage"])
            + 0.3 * _zip_score(zip, person["zip"]),
            3,
        )
        out.append(person)

    out.sort(key=lambda p: (p["score"], p["listingSideCount"] + p["buyerSideCount"]),
             reverse=True)

    keys = ("name", "mlsCode", "mlsCodes", "boards", "listingSideCount", "buyerSideCount",
            "brokerage", "city", "state", "zip", "phone", "email", "score")
    return ([{key: person[key] for key in keys} for person in out[:max(limit, 0)]],
            failures)


# --------------------------------------------------------------------------- #
# part 2 — the v2 sold portfolio
# --------------------------------------------------------------------------- #

class _Budget:
    """The per-profile call cap, counted where the calls are actually made."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.used = 0

    def fits(self, calls: int) -> bool:
        return self.used + calls <= self.cap

    def take(self) -> None:
        if self.used >= self.cap:
            raise _BudgetExhausted
        self.used += 1


def _v2_search(payload: dict, budget: _Budget, stats: dict) -> dict:
    """One v2 sold search. Same 200-is-not-success rule as `_search_side`.

    A body-level error would otherwise be counted as a respondent, which turns
    an auth or envelope failure into "this agent has no closed sales" — the
    exact conflation the module's own docstring forbids.
    """
    if not budget.fits(1):
        raise _BudgetExhausted
    budget.take()
    try:
        status, body = mls.post(V2_ENDPOINT, payload, config.mls_key(), timeout=90)
    except mls.MlsError as exc:
        raise AgentError(str(exc)) from exc
    inner = body.get("statusCode") if isinstance(body, dict) else None
    inner = inner if isinstance(inner, int) and not isinstance(inner, bool) else status
    effective = inner if inner >= 400 else status
    if effective != 200:
        message = _vendor_message(body) or "MLS sold search failed"
        raise AgentError(f"{message} (HTTP {effective})")
    stats["responded"] += 1
    return body if isinstance(body, dict) else {}


def _safe_search(payload: dict, budget: _Budget, stats: dict) -> dict:
    """One search whose failure becomes a warning instead of a lost profile."""
    try:
        return _v2_search(payload, budget, stats)
    except _BudgetExhausted:
        raise
    except AgentError as exc:
        stats["errors"].append(str(exc))
        return {}


def _sold_body(field: str, value: str, since: str, size: int) -> dict:
    """One v2 sold query.

    `sold_date_min` scopes the window and `sold: true` is deliberately absent:
    the v2 schema itself marks `sold` with "Please use sold_date_min/
    sold_date_max instead". `summary: true` is absent too — it is in
    production use upstream but missing from this repo's captured v2 schema,
    and the sample does not need it.
    """
    return {
        "size": size,
        "sold_date_min": since,
        "exclude": EXCLUDE_LEASES,
        field: value,
    }


def _count_body(field: str, value: str, since: str) -> dict:
    body = _sold_body(field, value, since, size=1)
    body["count"] = True
    return body


def _count_of(body: dict) -> int | None:
    """v2's headline is `resultCount`. None means the field was absent, which
    is different from a real zero — a zero skips the sample, None does not."""
    for key in ("resultCount", "totalCount", "resultTotal", "total", "count"):
        number = _num(body.get(key))
        if number is not None:
            return int(number)
    return None


def _own_agent_name(row: dict, side: str) -> str | None:
    """The agent on the side that was searched, from either response shape."""
    key = "sellingAgent" if side == "buyer" else "listingAgent"
    candidates = [row.get(key)]
    listing = row.get("listing")
    if isinstance(listing, dict):
        candidates.append(listing.get(key))
    for agent in candidates:
        if isinstance(agent, dict):
            name = _first(agent.get("fullName"), agent.get("name"))
            if isinstance(name, str) and name.strip():
                return name.strip()
    return None


def _address_identity(address: str) -> str:
    """The address with the differences boards disagree about removed.

    The same home arrives as "15209 Ridgebriar Lane" on one board and
    "15209 Ridgebriar Ln" on another, so case, punctuation and spacing are not
    enough: the street suffix and the compass direction are expanded to one
    spelling, and everything else is squashed together.
    """
    words = {"ln": "lane", "st": "street", "ave": "avenue", "av": "avenue",
             "blvd": "boulevard", "dr": "drive", "rd": "road", "ct": "court",
             "pl": "place", "cir": "circle", "ter": "terrace", "pkwy": "parkway",
             "hwy": "highway", "trl": "trail", "sq": "square", "plz": "plaza",
             "n": "north", "s": "south", "e": "east", "w": "west"}
    tokens = re.sub(r"[^a-z0-9 ]+", " ", address.lower()).split()
    return "".join(words.get(token, token) for token in tokens)


def _sold_record(row: dict, side: str) -> dict | None:
    """One closed sale, from either row shape.

    v3 flattens the sold fields onto the row (`publicId`, `closeDate`,
    `closePrice`, `daysOnMarket`); v2 nests the listing under `row.listing` and
    keeps the sold numbers in `listing.leadTypes` (`mlsSoldDate`,
    `mlsSoldPrice`, `mlsDaysOnMarket`). Both are read here so the fetcher can
    move versions without a rewrite — and so the v2 path works against the
    captures in this repo, which are nested.
    """
    listing = row.get("listing") if isinstance(row.get("listing"), dict) else row
    lead = listing.get("leadTypes") if isinstance(listing.get("leadTypes"), dict) else {}
    if not lead and isinstance(row.get("leadTypes"), dict):
        lead = row["leadTypes"]
    prop = listing.get("property") if isinstance(listing.get("property"), dict) else {}
    address = listing.get("address") if isinstance(listing.get("address"), dict) else {}
    public = row.get("public") if isinstance(row.get("public"), dict) else {}
    public_address = public.get("address") if isinstance(public.get("address"), dict) else {}

    # Backstop for EXCLUDE_LEASES: a closed rental is not a sale, whatever the
    # request filter did. The type lives in a different place on each shape —
    # v2 nests it at `listing.property.propertyType`, v3 puts it on the row as
    # `listingPropertyType` ("Residential Lease") — and reading only the first
    # two left the backstop dead on v3 rows, where a lease counted as a sale.
    property_type = str(_first(
        prop.get("propertyType"), listing.get("propertyType"),
        listing.get("listingPropertyType"), row.get("listingPropertyType")) or "")
    if "lease" in property_type.lower() or "rental" in property_type.lower():
        return None

    sold_price = _num(_first(lead.get("mlsSoldPrice"), listing.get("closePrice"),
                             listing.get("soldPrice"), row.get("closePrice")))
    sold_date = _iso_date(_first(lead.get("mlsSoldDate"), listing.get("closeDate"),
                                 listing.get("soldDate"), row.get("closeDate")))
    if sold_price is None and sold_date is None:
        return None

    mls_number = _canonical_mls_number(
        str(_first(listing.get("mlsNumber"), row.get("mlsNumber")) or ""))
    public_id = _first(row.get("publicId"), listing.get("publicId"),
                       public.get("propertyId"), None if row.get("listing") else row.get("id"))
    address_line = str(_first(address.get("unparsedAddress"), address.get("address"),
                              public_address.get("address")) or "").strip()
    if public_id in (None, "") and not mls_number and not address_line:
        return None

    # One sale is syndicated to several boards with a different listingId per
    # board, so the property itself plus the close date is the identity. The
    # public id ranks below the address, not above it: preferring it kept both
    # board's copy of the same sale, and the profile then counted (and printed)
    # one home twice.
    if address_line:
        identity = "a" + _address_identity(address_line)
    elif public_id not in (None, ""):
        identity = f"p{public_id}"
    else:
        identity = f"n{mls_number}"

    return {
        "key": f"{identity}|{sold_date or 'unknown'}",
        "side": side,
        "address": address_line,
        "city": str(_first(address.get("city"), public_address.get("city")) or "").strip(),
        "state": str(_first(address.get("stateOrProvince"), address.get("state")) or "").strip(),
        "zip": str(_first(address.get("zipCode"), address.get("zip")) or "").strip(),
        "soldPrice": sold_price,
        "soldDate": sold_date,
        "daysOnMarket": _num(_first(lead.get("mlsDaysOnMarket"), listing.get("daysOnMarket"),
                                    row.get("daysOnMarket"))),
        "beds": _num(_first(prop.get("bedroomsTotal"), listing.get("bedroomsTotal"))),
        "baths": _num(_first(prop.get("bathroomsTotal"), listing.get("bathroomsTotal"))),
        "sqft": _num(_first(prop.get("livingArea"), listing.get("livingArea"))),
        "mlsNumber": mls_number,
        "boards": [str(_first(listing.get("mlsBoardCode"), row.get("mlsBoardCode")) or "unknown")],
    }


def _filled(record: dict) -> int:
    return sum(1 for value in record.values() if value not in (None, "", [], {}))


def _dedupe(records: list[dict]) -> list[dict]:
    """Collapse cross-board duplicates, keeping the richer copy of each sale."""
    by_key: dict[str, dict] = {}
    for record in records:
        existing = by_key.get(record["key"])
        if existing is None:
            by_key[record["key"]] = record
            continue
        if record["soldPrice"] is not None and existing["soldPrice"] is None:
            keep, other = record, existing
        elif _filled(record) > _filled(existing):
            keep, other = record, existing
        else:
            keep, other = existing, record
        keep["boards"] = sorted(set(keep["boards"]) | set(other["boards"]))
        by_key[record["key"]] = keep
    return sorted(by_key.values(), key=lambda r: r["soldDate"] or "", reverse=True)


def _median(values: list[float]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return int(round(ordered[middle]))
    return int(round((ordered[middle - 1] + ordered[middle]) / 2))


def _stats(records: list[dict]) -> dict:
    prices = [r["soldPrice"] for r in records if r["soldPrice"] is not None]
    days = [r["daysOnMarket"] for r in records if r["daysOnMarket"] is not None]
    return {
        "medianSoldPrice": _median(prices),
        "priceRange": [int(round(min(prices))), int(round(max(prices)))] if prices else None,
        "medianDom": _median(days),
        "sampleSize": len(records),
    }


def _months_ago(months: int) -> str:
    """First day of the month `months` back — a day-1 anchor, so a 31st never
    lands in a 30-day month."""
    today = date.today()
    index = today.month - 1 - months
    return date(today.year + index // 12, index % 12 + 1, 1).isoformat()


def portfolio(identity: dict) -> dict:
    """One agent's closed sales from both sides of the deal, via v2.

    `identity` is a candidate from `search_by_name()` — the keys it carries are
    `email`, `mlsCode`, `mlsCodes` and `phone`. `warnings[].matches` carries no
    email, so the address comes from the row sample; when the rows carried none
    this attempt is simply skipped and the MLS code answers instead.

    The key fallback is joint: if BOTH sides return nothing the next key is
    tried, and a one-sided hit still counts — an agent can legitimately have
    closed on only one side. Phone is the weakest key (a shared office line
    matches a whole office), so a phone match naming more than one agent is
    discarded rather than attributed to one person.

    Every search is 2 calls on a miss (one count per side) and 4 on a hit (the
    counts plus one sample per side), all inside `MAX_CALLS`.
    """
    since = _months_ago(PORTFOLIO_MONTHS)
    budget = _Budget(MAX_CALLS)
    warnings: list[str] = []
    # `responded` is what separates "the vendor said no" from "the vendor never
    # answered" — the difference between an empty record and an outage, and the
    # one distinction this feature must not blur.
    stats = {"responded": 0, "errors": []}

    codes: list[str] = []
    for code in [identity.get("mlsCode"), *(identity.get("mlsCodes") or [])]:
        if isinstance(code, str) and code.strip() and code.strip() not in codes:
            codes.append(code.strip())
    email = identity.get("email")
    email = email.strip() if isinstance(email, str) else ""
    phone = identity.get("phone")
    phone = phone.strip() if isinstance(phone, str) else ""

    attempts: list[tuple[str, list[str]]] = []
    if email:
        attempts.append(("email", [email]))
    if codes:
        attempts.append(("mls_code", codes))
    if phone:
        attempts.append(("phone", [phone]))

    if not attempts:
        warnings.append("No email, MLS code or phone on record — there is nothing "
                        "to search the MLS with.")
        return {
            "matchedKey": None,
            "counts": None,
            "floors": [],
            "stats": _stats([]),
            "recentClosings": [],
            "agentNames": [],
            "boards": [],
            "warnings": warnings,
            "callsMade": 0,
        }

    matched_key: str | None = None
    matched_names: set[str] = set()
    counts: dict[str, int | None] | None = None
    floors: list[str] = []
    records: list[dict] = []
    # Whether the cap stopped the fetch early. If it did, "nothing matched" is
    # not a conclusion we are entitled to draw.
    budget_stopped = False

    try:
        for key, values in attempts:
            listing_field, selling_field = _FILTER_FIELDS[key]
            hit = False
            # Every code is searched, not just the first that hits. An agent
            # carries one MLS code per board — Kristie Bryant is `672199` on
            # Austin and `sa672199` on San Antonio — and each board holds deals
            # the others do not: measured, `sa672199` alone reports 2 buyer-side
            # closings in the window that `672199` never returns. Stopping at
            # the first hit silently dropped them.
            key_counts = {"seller": 0, "buyer": 0}
            # "exact" | "floor" | "unknown" per side, so an uncounted side never
            # renders as a confident zero (see the assembly below).
            key_status = {"seller": "exact", "buyer": "exact"}
            key_records: list[dict] = []
            key_names: set[str] = set()
            codes_used = 0

            for position, value in enumerate(values):
                if not budget.fits(2):
                    budget_stopped = True
                    if len(values) > 1:
                        warnings.append(
                            f"Only {position} of this agent's {len(values)} MLS codes fit "
                            "the call budget — the record may undercount.")
                    break

                seller_count = _count_of(
                    _safe_search(_count_body(listing_field, value, since), budget, stats))
                buyer_count = _count_of(
                    _safe_search(_count_body(selling_field, value, since), budget, stats))

                # MLS codes are case-sensitive and `warnings[].matches` lowers
                # them, so a code that found nothing gets one retry in the
                # other case before the value is written off.
                if seller_count == 0 and buyer_count == 0 and key == "mls_code":
                    flipped = value.lower() if value == value.upper() else value.upper()
                    if flipped != value and budget.fits(2):
                        flipped_seller = _count_of(_safe_search(
                            _count_body(listing_field, flipped, since), budget, stats))
                        flipped_buyer = _count_of(_safe_search(
                            _count_body(selling_field, flipped, since), budget, stats))
                        if flipped_seller or flipped_buyer:
                            value = flipped
                            seller_count, buyer_count = flipped_seller, flipped_buyer

                # A missing headline is not a zero. Only an explicit 0 on both
                # sides means the vendor really found nothing; a None means the
                # field was absent, so the sample has to answer instead.
                if seller_count == 0 and buyer_count == 0:
                    continue
                if seller_count is None and buyer_count is None:
                    continue

                codes_used += 1
                can_sample = budget.fits(2)
                if not can_sample:
                    budget_stopped = True
                    warnings.append(
                        "The MLS reports closed sales for this agent but the call cap was "
                        "reached before the sample was pulled — counts are shown, "
                        "statistics are not.")

                value_records: list[dict] = []
                seller_records = 0
                if can_sample:
                    for field, side in ((listing_field, "seller"), (selling_field, "buyer")):
                        body = _safe_search(_sold_body(field, value, since, SAMPLE_SIZE),
                                            budget, stats)
                        for row in body.get("data") or []:
                            if not isinstance(row, dict):
                                continue
                            record = _sold_record(row, side)
                            if record:
                                value_records.append(record)
                                if side == "seller":
                                    seller_records += 1
                            name = _own_agent_name(row, side)
                            if name:
                                key_names.add(name)
                key_records.extend(value_records)

                for side, counted, sampled_records in (
                        ("seller", seller_count, seller_records),
                        ("buyer", buyer_count, len(value_records) - seller_records)):
                    if counted is not None:
                        key_counts[side] += int(counted)
                    elif can_sample:
                        # The headline was absent, so the sample stands in — but
                        # a failed sample call also yields 0 rows, and that is
                        # unknown rather than empty.
                        key_counts[side] += sampled_records
                        key_status[side] = "floor"
                        warnings.append(
                            "The MLS did not return a headline count for one side; that "
                            "figure is the sampled count, so it is a floor.")
                    else:
                        # A side that was never counted is unknown, not zero.
                        key_status[side] = "unknown"
                        warnings.append(
                            "The MLS did not return a headline count for one side and the "
                            "call cap was reached before it could be sampled — that side "
                            "is unknown, so the total is a floor.")

                if can_sample and not value_records and (seller_count or buyer_count):
                    warnings.append(
                        "The MLS reports closed sales for this agent but returned no rows "
                        "for the sample — the counts are from its index.")

            if codes_used:
                if codes_used > 1:
                    warnings.append(
                        f"The record was assembled from {codes_used} MLS codes (one per "
                        "board). The closing list is deduplicated across boards, but the "
                        "headline count adds each board's total, so a deal syndicated to "
                        "two boards can be counted twice.")
                matched_key = key
                # An "unknown" side stays None all the way to the UI, which is
                # the only way it can render "N+" instead of a confident zero.
                counts = {side: (None if key_status[side] == "unknown" else key_counts[side])
                          for side in ("seller", "buyer")}
                # A side whose number came from the sample rather than a headline
                # is a real number but a lower bound, and it is usually not 0 —
                # so the UI cannot tell a floor from a count by the value alone.
                # Without this list a sampled 0 renders as "0 closed".
                floors = sorted(side for side in ("seller", "buyer")
                                if key_status[side] == "floor")
                matched_names = key_names
                records = key_records
                hit = True
                break

            if hit:
                break
            warnings.append(f"No closed sales matched on {_KEY_LABEL[key]} — trying the next key.")
    except _BudgetExhausted:
        budget_stopped = True
        warnings.append(
            f"The MLS call budget ({MAX_CALLS} per profile) was reached before every "
            "search finished — the record is partial and may undercount.")

    # A phone match returning sales under several names is a shared line, not a
    # person, so the whole result is discarded. This is a distinct outcome from
    # "nothing matched" and carries its own reason, so it returns here.
    if matched_key == "phone" and len(matched_names) > 1:
        names = ", ".join(sorted(matched_names))
        warnings.append(
            f"The phone search returned sales under {len(matched_names)} different agent "
            f"names ({names}). That is likely a shared office line, so the results were "
            "discarded — the record cannot be attributed to one person.")
        return {
            "matchedKey": None,
            "counts": None,
            "floors": [],
            "stats": _stats([]),
            "recentClosings": [],
            "agentNames": sorted(matched_names),
            "boards": [],
            "warnings": warnings,
            "callsMade": budget.used,
        }

    if matched_key is None:
        # An outage must never read as "this agent has no sales". A vendor that
        # answered and said "nothing" is an empty record; a vendor that never
        # answered is a failed lookup, and the route turns that into an error.
        answered = stats["responded"]
        if stats["errors"] and answered == 0:
            raise AgentError(stats["errors"][0] if len(stats["errors"]) == 1 else
                             f"MLS sold search failed on every call: {stats['errors'][0]}")
        # A cap that stopped the search is not a verdict either: the record is
        # incomplete, so the honest outcome is "not searched", not "no sales".
        if budget_stopped:
            warnings.append("The search stopped before every key was tried — this agent's "
                            "closed sales are unknown, not absent.")
        else:
            warnings.append(_NO_MATCH_WARNING)
        return {
            "matchedKey": None,
            "counts": None,
            "floors": [],
            "stats": _stats([]),
            "recentClosings": [],
            "agentNames": sorted(matched_names),
            "boards": [],
            "warnings": warnings,
            "callsMade": budget.used,
        }

    if stats["errors"]:
        warnings.append(
            f"{len(stats['errors'])} MLS call(s) failed during this fetch "
            f"({stats['errors'][0]}) — the counts may undercount.")
    warnings.append(_CO_AGENT_WARNING)

    agent_names = sorted(matched_names)
    if len(agent_names) > 1:
        warnings.append(
            f"The matched sold records name more than one agent ({', '.join(agent_names)}). "
            "Check the closings carefully — this may be the wrong person or a name variant.")

    deduped = _dedupe(records)
    return {
        "matchedKey": matched_key,
        "counts": counts,
        "floors": floors,
        "stats": _stats(deduped),
        "recentClosings": [
            {
                "address": record["address"],
                "city": record["city"],
                "state": record["state"],
                "zip": record["zip"],
                "soldPrice": record["soldPrice"],
                "soldDate": record["soldDate"],
                "beds": record["beds"],
                "baths": record["baths"],
                "sqft": record["sqft"],
                "side": record["side"],
            }
            for record in deduped[:MAX_CLOSINGS]
        ],
        "agentNames": agent_names,
        "boards": sorted({board for record in deduped for board in record["boards"]}),
        "warnings": warnings,
        "callsMade": budget.used,
    }
