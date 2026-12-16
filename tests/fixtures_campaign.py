"""FIXTURE = True.

Every agent, brokerage, address, price, metric and result in this module is
invented for tests. None of it describes a real person, a real listing or a real
result, and none of these records may be loaded into a demo database: the names,
the street ("100 Example Ave") and the handles ("@testagent.fixture") exist to be
recognisable as fiction.

Two agents:

* ``sparse_agent()``  — a confirmed MLS identity and nothing else: no social
  record, no dossier, no portfolio. Every unknown is absent or ``None``.
* ``rich_agent()``    — a filled-in record, including the awkward cases: an
  unconfirmed presence note, a ``None`` follower count beside a real one, a
  website that was never found, a dossier with pages it could not read and pages
  that were a namesake.

``example_campaign(agent, settings)`` is a complete 14-day campaign that passes
``campaign_model.validate_campaign`` and carries the cases the exporter's tests
need: every creative format, a work-only day, a locked path, a day with no
footage available, one evidence-backed day beside hypothesis-only days, one
placement measured at 0, one left unmeasured, and a pending proposal.
"""

from __future__ import annotations

from api import campaign_model

# --------------------------------------------------------------------------- #
# agents
# --------------------------------------------------------------------------- #

SPARSE_ID = "fixture0000000s"
RICH_ID = "fixture0000000r"


def sparse_agent() -> dict:
    """An agent whose record proves the identity and nothing else."""
    return {
        "id": SPARSE_ID,
        "name": "Test Agent (fixture)",
        "email": "test.agent@example.test",
        "phone": "512-555-0100",
        "mlsCode": "FIX0001",
        "mlsCodes": ["FIX0001"],
        "brokerage": "Example Realty (fixture)",
        "city": "Exampleville",
        "state": "TX",
        "zip": "78700",
        "boards": ["Example MLS"],
        "listingSideCount": 2,
        "buyerSideCount": 1,
        "portfolio": None,
        "social": None,
        "dossier": None,
        "mlsFetchedAt": None,
        "socialFetchedAt": None,
        "dossierFetchedAt": None,
        "mlsError": "not requested in this fixture",
        "socialError": None,
        "dossierError": None,
        "isCurrent": True,
    }


def rich_agent() -> dict:
    """A filled-in record, deliberately containing the unknown-vs-zero cases."""
    return {
        "id": RICH_ID,
        "name": "Jordan Placeholder (fixture)",
        "email": "jordan.placeholder@example.test",
        "phone": "512-555-0111",
        "mlsCode": "FIX0002",
        "mlsCodes": ["FIX0002", "FIX0003"],
        "brokerage": "Example Realty Group (fixture)",
        "city": "Exampleville",
        "state": "TX",
        "zip": "78701",
        "boards": ["Example MLS", "Exampleville Board"],
        "listingSideCount": 11,
        "buyerSideCount": 4,
        "portfolio": {
            "matchedKey": "email",
            "counts": {"seller": 9, "buyer": None},
            "floors": {"seller": False, "buyer": False},
            "stats": {
                "medianSoldPrice": 412000.0,
                "priceRange": [318000, 640000],
                "medianDom": 27.0,
                "sampleSize": 9,
            },
            "recentClosings": [
                {
                    "address": "100 Example Ave",
                    "city": "Exampleville",
                    "state": "TX",
                    "zip": "78701",
                    "soldPrice": 412000,
                    "soldDate": "2026-09-18",
                    "beds": 3,
                    "baths": 2,
                    "sqft": 1820,
                    "side": "seller",
                },
                {
                    "address": "240 Sample Street",
                    "city": "Exampleville",
                    "state": "TX",
                    "zip": "78702",
                    "soldPrice": 365500,
                    "soldDate": "2026-07-02",
                    "beds": 2,
                    "baths": 1,
                    "sqft": 1240,
                    "side": "buyer",
                },
            ],
            "agentNames": ["Jordan Placeholder (fixture)"],
            "boards": ["Example MLS"],
            "warnings": [
                "4 MLS call(s) failed during this fetch (fixture warning) — the counts may undercount.",
            ],
            "callsMade": 14,
        },
        "social": {
            "instagramHandle": "@testagent.fixture",
            "tiktokHandle": None,
            "facebookUrl": "https://facebook.example.test/jordan.placeholder",
            "website": None,
            "websiteKind": None,
            # Present but unmeasured: a scraper answered for Instagram, never for
            # Facebook. `None` here must never render as "0 followers".
            "instagramFollowers": 812,
            "instagramPosts30d": 3,
            "instagramPosts30dIsFloor": None,
            "instagramEngagementRate": None,
            "instagramLastPostAt": "2026-11-20T16:05:00Z",
            "facebookFollowers": None,
            "tiktokFollowers": None,
            "linkedinUrl": None,
            "references": ["https://instagram.example.test/testagent.fixture"],
            "failures": [{"source": "facebook", "reason": "scraper returned no page (fixture)"}],
            "notes": {
                "instagram": "Confirmed by a name-bearing handle and area context",
                "facebook": "Couldn't check",
                "website": "Not found",
            },
        },
        "dossier": {
            "answer": (
                "Jordan Placeholder (fixture) lists 100 Example Ave as a closed sale "
                "in the fixture MLS. [S1]\n\nNo other public record was attributed "
                "to this person in the fixture research."
            ),
            "sources": [
                {
                    "id": "S1",
                    "url": "https://example.test/agents/jordan-placeholder",
                    "title": "Fixture agent page",
                    "host": "example.test",
                    "publishedAt": None,
                },
            ],
            "queries": ["Jordan Placeholder fixture real estate"],
            "searched": 3,
            "read": 2,
            "fetched": 1,
            "failed": [{"url": "https://blocked.example.test/x", "reason": "403 (fixture)"}],
            "unattributed": [{"url": "https://namesake.example.test/y", "title": "A namesake (fixture)"}],
            "model": "fixture-model-name",
        },
        "mlsFetchedAt": 1766000000.0,
        "socialFetchedAt": 1766000100.0,
        "dossierFetchedAt": 1766000200.0,
        "mlsError": None,
        "socialError": None,
        "dossierError": None,
        "isCurrent": True,
    }


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #

def example_settings() -> dict:
    """A complete settings object for the fixture campaign."""
    return {
        "objective": "visibility",
        "audience": "Buyers comparing two-bedroom homes in Exampleville",
        "area": "Exampleville, TX",
        "channels": ["instagram", "facebook"],
        "primaryChannel": "instagram",
        "secondaryChannel": "facebook",
        "dailyMinutes": 25,
        "recordingBlockMinutes": 90,
        "production": "on-camera",
        "startDate": "2027-03-12",
        "timeZone": "America/Los_Angeles",
        "handles": {"instagram": "@testagent.fixture", "facebook": "facebook.example.test/jordan.placeholder"},
        "notes": "Fixture campaign; nothing here refers to a real person.",
    }


def example_settings_validated() -> dict:
    return campaign_model.normalize_settings(example_settings(), agents_area="Exampleville, TX")


# --------------------------------------------------------------------------- #
# the 14 days
# --------------------------------------------------------------------------- #

def _placement(day: int, channel: str, time: str, caption: str, *, title: str = "",
               action: str = "", status: str = "suggested") -> dict:
    return {
        "id": f"day-{day:02d}-{channel}",
        "channel": channel,
        "time": time,
        "caption": caption,
        "title": title,
        "action": action,
        "status": status,
    }


def _reel(day: int, hook: str, scenes: list[tuple[str, str, str, str]], cta: str,
          overlay_alt: str = "") -> dict:
    return {
        "type": "reel",
        "hook": hook,
        "cover": f"Cover card for day {day} (fixture)",
        "cta": cta,
        "scenes": [
            {"id": f"day-{day:02d}-s{i + 1}", "at": at, "spoken": spoken, "overlay": overlay, "shot": shot}
            for i, (at, spoken, overlay, shot) in enumerate(scenes)
        ],
        "alternativeVisual": overlay_alt,
    }


def _carousel(day: int, cover: str, slides: list[tuple[str, str]], final: str, caption: str) -> dict:
    return {
        "type": "carousel",
        "cover": cover,
        "slides": [
            {"id": f"day-{day:02d}-sl{i + 1}", "headline": headline, "body": body,
             "imageNote": f"Text card {i + 1} (fixture)"}
            for i, (headline, body) in enumerate(slides)
        ],
        "finalAction": final,
        "caption": caption,
    }


def _story(day: int, frames: list[tuple[str, str]]) -> dict:
    return {
        "type": "story",
        "frames": [
            {"id": f"day-{day:02d}-f{i + 1}", "text": text, "sticker": sticker,
             "fallback": "If the sticker will not load, type it into a text box."}
            for i, (text, sticker) in enumerate(frames)
        ],
    }


def _static(day: int, headline: str, body: str, direction: str, caption: str) -> dict:
    return {
        "type": "static",
        "headline": headline,
        "body": body,
        "imageDirection": direction,
        "caption": caption,
    }


def _work(day: int, steps: list[str], success: str, destination: str) -> dict:
    return {
        "type": "work",
        "steps": [{"id": f"day-{day:02d}-st{i + 1}", "text": text} for i, text in enumerate(steps)],
        "successSignal": success,
        "destination": destination,
    }


def _prepare(*, location: str = "", props: list[str] | None = None, shots: list[str] | None = None,
             permission: str = "", no_footage: str = "", reused_from: int | None = None) -> dict:
    return {
        "location": location,
        "props": props or [],
        "shots": shots or [],
        "permission": permission,
        "noFootage": no_footage,
        "reusedFrom": reused_from,
    }


def _follow_up(public: str = "", private: str = "", resource: str = "", question: str = "") -> dict:
    return {"publicReply": public, "privateReply": private, "resource": resource, "question": question}


def _checklist(day: int, items: list[tuple[str, bool]]) -> list[dict]:
    return [{"id": f"day-{day:02d}-c{i + 1}", "text": text, "done": done}
            for i, (text, done) in enumerate(items)]


def raw_days() -> list[dict]:
    """14 raw days. `date` is deliberately wrong where noted — the validator
    re-dates every day from `settings.startDate`, so a model that drifts is
    corrected rather than shipped."""
    return [
        {
            "id": "day-01", "day": 1, "date": "2027-03-12", "minutes": 30, "format": "work",
            "objective": "Fix the profile before publishing anything",
            "rationale": "We are testing whether a clearer bio turns views into follows.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _work(
                1,
                ["Rewrite the bio so it names Exampleville, TX and one useful promise",
                 "Save a screenshot of the profile as the day-1 baseline"],
                "A stranger can tell where you work and how to contact you from the bio alone",
                "Instagram bio and Facebook page introduction",
            ),
            "placements": [],
            "followUp": _follow_up(),
            "checklist": _checklist(1, [("Rewrite the display name", True),
                                        ("Save a baseline screenshot", False)]),
            "status": "done",
            "locked": [],
        },
        {
            "id": "day-02", "day": 2, "date": "2027-03-13", "minutes": 35, "format": "reel",
            "objective": "Walk one route from the car to the front door",
            "rationale": "Buyers in the fixture area ask about parking before they ask about the house.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(
                location="100 Example Ave, Exampleville, TX (fixture address)",
                props=["A grocery bag (fixture prop)", "Phone on a small tripod"],
                shots=["Walking in from the kerb", "The front door, opening"],
                permission="Written permission from the fixture homeowner before filming.",
                no_footage="Use the two text cards from day 4 instead of filming.",
            ),
            "creative": _reel(
                2,
                "Where would you park? Test it before the showing.",
                [("0:00", "Here is the walk from the car to the front door on 100 Example Ave.",
                  "Where would you park?", "Phone low, walking forward"),
                 ("0:04", "Two spots, and one that only works before the school run.",
                  "Two spots, one catch", "Doorway shot"),
                 ("0:09", "Save this for your next tour. Then send me the address you are unsure about.",
                  "Save this tour tip", "Agent on camera")],
                "Save this for your next tour.",
                "A simple diagram of the two parking spots, drawn on a branded card.",
            ),
            "placements": [
                _placement(2, "instagram", "12:15",
                           "A parking spot that stops working at 3pm. Walk it with me on 100 Example Ave.",
                           title="Car-to-door walk", action="Post as a Reel, then pin it."),
                _placement(2, "facebook", "12:45",
                           "A parking spot that stops working at 3pm. Here is the walk from the car to the door.",
                           title="Car-to-door walk (Facebook cut)",
                           action="Post with the same cover frame."),
            ],
            "followUp": _follow_up(
                public="Good question - I will check that street on Friday and reply here.",
                private="Thanks for watching. If you send the address, I will map the parking for you.",
                resource="The two-column parking comparison sheet (fixture resource).",
                question="Which address are you unsure about parking for?",
            ),
            "checklist": _checklist(2, [("Get written permission", True),
                                        ("Record all three shots", False),
                                        ("Post at 12:15 local time", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-03", "day": 3, "date": "2027-03-14", "minutes": 15, "format": "story",
            "objective": "Open the first review with a story frame",
            "rationale": "Day 3 is the first checkpoint; the story invites the question that feeds week two.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="Kitchen table (fixture)"),
            "creative": _story(3, [
                ("Day 3 of the fixture campaign. What should I test next?",
                 "Question sticker: parking or school run?"),
                ("Reply and I will walk that street before Friday.", "Link sticker: fixture resource"),
            ]),
            "placements": [
                _placement(3, "instagram", "17:30",
                           "Day 3. Parking or school run - which should I test next? Reply and I will walk it.",
                           action="Story with a question sticker."),
            ],
            "followUp": _follow_up(public="Answering every reply in the story today.",
                                   resource="The fixture parking sheet, by direct message."),
            "checklist": _checklist(3, [("Add the question sticker by hand", False),
                                        ("Enter day-3 results", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-04", "day": 4, "date": "2027-03-15", "minutes": 20, "format": "carousel",
            "objective": "Put the parking answer on cards for people who will not watch a video",
            "rationale": "Not every viewer watches video with sound; the same point as cards reaches them.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _carousel(
                4,
                "Two parking spots on 100 Example Ave - and one that expires",
                [("Spot one: the driveway", "Free before 3pm; the school run fills it after that."),
                 ("Spot two: the side street", "Two-hour limit, checked on weekday mornings."),
                 ("What to check yourself", "Signs, bins on collection day, and whether the garage is usable.")],
                "Save this and send the address you want checked.",
                "The parking answer, without the video. Three cards and one question.",
            ),
            "placements": [
                _placement(4, "instagram", "12:15",
                           "The parking answer in three cards, no video needed. Save it for your next tour.",
                           action="Carousel, swipe through all three."),
                _placement(4, "facebook", "13:00",
                           "The parking answer in three cards, no video needed. Save it for your next tour.",
                           action="Carousel; Facebook will crop the first card, so check the preview."),
            ],
            "followUp": _follow_up(),
            "checklist": _checklist(4, [("Check each card on a phone", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-05", "day": 5, "date": "2027-03-16", "minutes": 25, "format": "reel",
            "objective": "Name the series so people have a reason to return",
            "rationale": "Saves without follows suggests the topic is useful but the account is not yet memorable.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(
                location="Street corner near 240 Sample Street (fixture)",
                permission="Public street; no client property in frame.",
                no_footage="If the weather turns, record the same words over the day-4 cards.",
                reused_from=4,
            ),
            "creative": _reel(
                5,
                "The two-minute route check. Episode two.",
                [("0:00", "Every Friday I walk one route and time the school run.",
                  "The two-minute route check", "Wide shot of the street"),
                 ("0:06", "Today: 240 Sample Street, timed from the side street.",
                  "240 Sample Street", "Phone held at chest height"),
                 ("0:12", "Follow the series and send me the street you want timed next.",
                  "Send me a street", "Agent on camera")],
                "Send me the street you want timed next.",
                "Text cards narrated in a voice-over if you cannot film.",
            ),
            "placements": [
                _placement(5, "instagram", "12:15",
                           "Episode two of the route check: 240 Sample Street, timed from the side street.",
                           action="Post as a Reel; the series name stays in the cover."),
            ],
            "followUp": _follow_up(public="This one is on the list for next Friday.",
                                   question="Which street should be timed next?"),
            "checklist": _checklist(5, [("Confirm the school-run times", False),
                                        ("Post at 12:15 local time", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-06", "day": 6, "date": "2027-03-17", "minutes": 20, "format": "work",
            "objective": "Answer every comment and direct message in your own words",
            "rationale": "Replies are the cheapest useful work; the plan assumes questions arrived by day 6.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _work(
                6,
                ["Read every comment on days 2, 4 and 5",
                 "Reply in public where the answer helps someone else",
                 "Send the fixture resource by direct message where it was asked for",
                 "Write down every question you could not answer"],
                "No comment from days 2-5 is left unanswered",
                "Instagram and Facebook comments and direct messages",
            ),
            "placements": [],
            "followUp": _follow_up(public="Thanks - answering the parking question in Friday's episode.",
                                   private="Here is the sheet you asked for: the two-column comparison."),
            "checklist": _checklist(6, [("Reply to every public comment", False),
                                        ("Send the resource where asked", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-07", "day": 7, "date": "2027-03-18", "minutes": 25, "format": "static",
            "objective": "Publish the first result of the route check as a text post",
            "rationale": "Week one ends with a plain post, so the review has something countable to look at.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _static(
                7,
                "Week one: three routes walked, one question answered",
                "Here is what the first week of the fixture route check found: the parking answer was "
                "saved more often than it was watched, and the school-run question came up twice.",
                "A text card with the agent's name and Exampleville, TX; no photography needed.",
                "Week one of the route check, in short. Save this if you are touring in Exampleville, TX.",
            ),
            "placements": [
                _placement(7, "instagram", "12:15",
                           "Week one of the route check, in short. Save this if you are touring in Exampleville, TX.",
                           action="Post as a single image; the text must fit without shrinking."),
            ],
            "followUp": _follow_up(question="Did the parking answer help you?"),
            "checklist": _checklist(7, [("Enter day-7 results before changing any script", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-08", "day": 8, "date": "2027-03-19", "minutes": 30, "format": "carousel",
            "objective": "Compare two routes side by side",
            "rationale": "The day-7 review asked for one specific comparison; this is it.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="Two street corners (fixture)"),
            # The whole creative is approved copy: a revision must skip it.
            "creative": _carousel(
                8,
                "Two routes to the same front door, timed",
                [("Route A: the long way", "Six minutes at a walking pace, flat the whole way."),
                 ("Route B: the short way", "Four minutes, one steep section."),
                 ("Which one to walk", "Walk B with a pushchair only if the pavement is clear.")],
                "Save the comparison, then send the address you want timed.",
                "Two routes, timed side by side. Route B is faster; route A is easier.",
            ),
            "placements": [
                _placement(8, "instagram", "12:15",
                           "Two routes to the same front door, timed side by side.",
                           action="Carousel; the comparison is the promise from day 7, so it must stay in."),
            ],
            "followUp": _follow_up(),
            "checklist": _checklist(8, [("Time both routes twice", False)]),
            "status": "planned",
            "locked": ["creative"],
        },
        {
            "id": "day-09", "day": 9, "date": "2027-03-20", "minutes": 35, "format": "reel",
            "objective": "Show the closed sale at 100 Example Ave only as a route, not as a result",
            "rationale": "The fixture MLS record shows 100 Example Ave closed; that is the only proven fact "
                         "this script may lean on.",
            "rationaleKind": "evidence",
            "evidence": [{"label": "Fixture MLS record shows 100 Example Ave as a closed seller-side sale",
                          "ref": "MLS"}],
            "prepare": _prepare(
                location="100 Example Ave (fixture address)",
                permission="The fixture owner agreed to exterior footage only.",
            ),
            "creative": _reel(
                9,
                "One house, two ways in. Neither is the driveway.",
                [("0:00", "100 Example Ave has two ways in. Neither is the driveway at 3pm.",
                  "Two ways in", "Exterior only"),
                 ("0:05", "Route one: the side street. Route two: the back lane.",
                  "Side street or back lane", "Phone walking the lane"),
                 ("0:11", "Save this before your next showing on this street.",
                  "Save this", "Agent on camera")],
                "Save this before your next showing.",
                "The same two routes drawn on a card, no footage of the property.",
            ),
            "placements": [
                _placement(9, "instagram", "12:15",
                           "One house, two ways in, and neither is the driveway after 3pm.",
                           action="Post as a Reel. Exterior shots only."),
            ],
            "followUp": _follow_up(question="Which route would you use?"),
            "checklist": _checklist(9, [("Confirm the exterior-only permission in writing", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-10", "day": 10, "date": "2027-03-21", "minutes": 15, "format": "story",
            "objective": "Ask which channel the audience actually opens",
            "rationale": "Day 10 decides whether two channels earn their effort.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="Kitchen table (fixture)"),
            "creative": _story(10, [
                ("Where do you actually watch these - Instagram or Facebook?",
                 "Poll sticker: Instagram / Facebook"),
                ("Whichever wins gets the next four episodes first.", ""),
            ]),
            "placements": [
                _placement(10, "instagram", "18:00",
                           "Where do you watch these - Instagram or Facebook? Whichever wins gets the next four first.",
                           action="Story with a poll sticker."),
            ],
            "followUp": _follow_up(question="Which channel won, and why?"),
            "checklist": _checklist(10, [("Add the poll sticker", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-11", "day": 11, "date": "2027-03-22", "minutes": 30, "format": "work",
            "objective": "Film the next two episodes back to back",
            "rationale": "Two episodes in one session is the cheapest way to keep the series going.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(
                location="Two streets in Exampleville, TX (fixture streets)",
                props=["Phone", "Tripod"],
                shots=["Opening of episode three", "Opening of episode four"],
                permission="Public streets only; no client property in frame.",
            ),
            "creative": _work(
                11,
                ["Walk the two streets and record both openings",
                 "Record the closing line for each episode in one take",
                 "Name both files with the day they publish"],
                "Both episodes have an opening and a closing, recorded in one session",
                "Phone camera roll, ready for days 12 and 13",
            ),
            "placements": [],
            "followUp": _follow_up(),
            "checklist": _checklist(11, [("Both openings recorded", False), ("Both closings recorded", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-12", "day": 12, "date": "2027-03-23", "minutes": 20, "format": "static",
            "objective": "Publish the school-run times as a plain list",
            "rationale": "The school-run question came up twice in week one; a list answers it once.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _static(
                12,
                "School-run times on two Exampleville streets",
                "On 100 Example Ave the school run fills the driveway between 2:45pm and 3:30pm. "
                "On 240 Sample Street the side street is two-hour parking until 6pm.",
                "A plain text card; the times must be legible at thumbnail size.",
                "School-run times on two Exampleville streets. Save this before you tour.",
            ),
            "placements": [
                _placement(12, "instagram", "12:15",
                           "School-run times on two Exampleville streets. Save this before you tour.",
                           action="Post as a single image."),
            ],
            "followUp": _follow_up(),
            "checklist": _checklist(12, [("Confirm the times are still current", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-13", "day": 13, "date": "2027-03-24", "minutes": 30, "format": "reel",
            "objective": "Close the series with the streets the audience asked about",
            "rationale": "The questions from days 6-9 name the streets; the series ends where the audience sent it.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="The street named most often in replies (fixture)"),
            "creative": _reel(
                13,
                "You picked the street. Here is the route check.",
                [("0:00", "You asked for this street, so this episode is yours.",
                  "You picked this street", "Opening on the street name"),
                 ("0:06", "Two ways in, one that only works before 3pm.",
                  "Before 3pm only", "Phone walking the route"),
                 ("0:12", "The series ends here. Send me the next street and I will start again.",
                  "Send me a street", "Agent on camera")],
                "Send me the next street.",
                "Text cards only; no footage of any property.",
            ),
            "placements": [
                _placement(13, "instagram", "12:15",
                           "You picked the street. Here is the last route check of this series.",
                           action="Post as a Reel."),
                _placement(13, "facebook", "12:45",
                           "You picked the street. Here is the last route check of this series.",
                           action="Post with the same cover frame."),
            ],
            "followUp": _follow_up(public="Noted - that is the first street of the next series."),
            "checklist": _checklist(13, [("Post at 12:15 local time", False)]),
            "status": "planned",
            "locked": [],
        },
        {
            "id": "day-14", "day": 14, "date": "2027-03-25", "minutes": 25, "format": "work",
            "objective": "Close the campaign and choose the next test",
            "rationale": "Day 14 is the recap: one thing to continue, one to change, one to stop.",
            "rationaleKind": "hypothesis",
            "prepare": _prepare(location="At a desk (fixture)"),
            "creative": _work(
                14,
                ["Enter the day-14 results before reading anything else",
                 "Write one sentence on what to continue, change and stop",
                 "Choose the next test and its success metric"],
                "One sentence each for continue, change and stop, with the next test named",
                "A note for the next campaign",
            ),
            "placements": [],
            "followUp": _follow_up(),
            "checklist": _checklist(14, [("Enter day-14 results", False),
                                         ("Choose the next test", False)]),
            "status": "planned",
            "locked": [],
        },
    ]


def raw_strategy() -> dict:
    return {
        "audience": "Buyers comparing two-bedroom homes in Exampleville, TX (fixture)",
        "area": "Exampleville, TX",
        "promise": "One walkable route test every week, timed and answered.",
        "primaryChannel": "instagram",
        "secondaryChannel": "facebook",
        "offer": {
            "name": "The two-column route comparison (fixture)",
            "deliverable": "A one-page sheet comparing parking and walking time for two Exampleville streets.",
            "keyword": "ROUTE",
        },
        "successMetric": {
            "metric": "Non-follower reach",
            "how": "Instagram insights, 48 hours after each post",
            "review": "day 7",
        },
        "effort": "About three hours a week",
        "deferred": ["YouTube Shorts until the account is confirmed"],
        "why": "The audit found no confirmed posting rhythm and one useful local question. The plan answers "
               "that question every week on the channel the agent already uses, and measures it against "
               "non-follower reach rather than follower count.",
    }


def raw_audit() -> dict:
    """The shape the planner emits: prose nested under `diagnosis`, channels and
    the rest at the top level. `validate_campaign` flattens it, which is the
    shape the export reads."""
    return {
        "diagnosis": {
            "summary": "One channel is confirmed and posting occasionally; the other could not be "
                       "checked. Nothing here shows how far the posts travel beyond existing "
                       "followers. The test is whether a weekly local answer earns reach outside "
                       "that audience.",
            "bottleneck": "consistency",
            "action": "Answer one local parking question a week, in the same named series, and "
                      "check reach at day 7.",
        },
        "confidence": "low",
        "channels": [
            {
                "channel": "instagram",
                "label": "Instagram",
                "status": "confirmed",
                "handle": "@testagent.fixture",
                "url": "https://instagram.example.test/testagent.fixture",
                "match": "Handle names the agent and the fixture area",
                "sampleSize": 12,
                "lastChecked": "2027-03-11",
                "observed": "Three posts in 30 days, two of them about a closed sale.",
                "strength": "Real local questions in the comments",
                "gap": "No named series, so nothing invites a return visit",
                "confidence": "medium",
                "nextAction": "Name the series and keep the cover frame consistent",
                "sources": [{"title": "Fixture Instagram profile", "url": "https://instagram.example.test/testagent.fixture"}],
                "missing": ["Non-follower reach", "Watch time"],
            },
            {
                "channel": "facebook",
                "label": "Facebook",
                "status": "unverified",
                "handle": "facebook.example.test/jordan.placeholder",
                "url": "https://facebook.example.test/jordan.placeholder",
                "match": "Name matches; no cross-link found from any other page",
                "sampleSize": None,
                "lastChecked": "2027-03-11",
                "observed": "",
                "strength": "",
                "gap": "",
                "confidence": "low",
                "nextAction": "Confirm this page before posting the Facebook adaptation",
                "sources": [],
                "missing": ["Posting frequency", "Followers", "Reach"],
            },
        ],
        "unknowns": ["Whether the Facebook page belongs to this agent", "YouTube was not checked"],
        "assumptions": ["Phone-only production", "No listing footage beyond the fixture address"],
        "evidence": [{"label": "Fixture MLS record shows nine seller-side closed sales", "source": "MLS"}],
    }


def raw_campaign(agent: dict | None = None) -> dict:
    """A full raw payload ready for `validate_campaign`."""
    agent = agent or rich_agent()
    return {
        "campaignId": f"{agent['id']}-fixture",
        "audit": raw_audit(),
        "strategy": raw_strategy(),
        "days": raw_days(),
    }


# --------------------------------------------------------------------------- #
# the validated campaign, with results
# --------------------------------------------------------------------------- #

def example_campaign(agent: dict | None = None, settings: dict | None = None) -> dict:
    """A valid campaign carrying one of every case the tests need."""
    agent = agent or rich_agent()
    raw_settings = settings if isinstance(settings, dict) else example_settings()
    validated_settings = campaign_model.normalize_settings(
        raw_settings,
        agents_area=", ".join(part for part in (agent.get("city"), agent.get("state")) if part),
        handles=((agent.get("social") or {}) if isinstance(agent.get("social"), dict) else {}),
    )
    campaign = campaign_model.validate_campaign(
        raw_campaign(agent),
        agent_id=agent["id"],
        agent_name=agent["name"],
        settings=validated_settings,
        revision=2,
        generated_at=1_774_000_000.0,
        updated_at=1_774_000_500.0,
    )
    campaign["checkpoints"] = _checkpoints(campaign)
    campaign["revisions"] = [_revision_entry()]
    campaign["proposal"] = _proposal(campaign)
    return campaign


def _checkpoints(campaign: dict) -> list[dict]:
    """Day 3 with observations only, day 7 with a measured zero and a gap, and
    day 10 with a like-for-like comparison against day 7.

    `at` is pinned: `normalize_checkpoint` stamps `time.time()`, and a fixture
    that changes on every call cannot be compared byte for byte.
    """
    day3 = campaign_model.normalize_checkpoint(
        {"day": 3, "observations": "Two replies to the story, both about the school run.", "metrics": []},
        campaign=campaign,
    )
    day3["at"] = 1_774_000_100.0
    day7 = campaign_model.normalize_checkpoint(
        {
            "day": 7,
            "observations": "The parking post was saved more than it was watched.",
            "metrics": [
                {
                    "channel": "instagram",
                    "postId": "day-02",
                    "hoursLive": 120,
                    # Measured and genuinely zero: the account showed no saves at 48 h.
                    "reach": 0,
                    # Never opened the insights screen for this one.
                    "nonFollowerReach": None,
                    "saves": 12,
                    "profileVisits": 4,
                },
                {
                    "channel": "facebook",
                    "postId": "day-02",
                    "reach": None,
                    "notes": "Facebook insights were not opened this week.",
                },
            ],
        },
        campaign=campaign,
    )
    day7["at"] = 1_774_000_300.0
    day10 = campaign_model.normalize_checkpoint(
        {
            "day": 10,
            "observations": "Reach on the same post grew once the series name appeared in the cover.",
            "metrics": [
                {"channel": "instagram", "postId": "day-02", "hoursLive": 240,
                 "reach": 900, "saves": 18, "profileVisits": 11},
            ],
        },
        campaign=campaign,
    )
    day10["at"] = 1_774_000_500.0
    return [day3, day7, day10]


def _revision_entry() -> dict:
    return {
        "revision": 2,
        "at": 1_774_000_900.0,
        "note": "Day-7 review: the parking post was saved more than watched.",
        "hypothesis": "Naming the series in the cover gives viewers a reason to return.",
        "changes": [
            {
                "path": ["days", 4, "creative", "hook"],
                "label": "Hook",
                "current": "Where would you park? Test it before the showing.",
                "proposed": "The two-minute route check, episode two.",
                "reason": "Names the series, which the day-7 results supported.",
                "locked": False,
            },
        ],
    }


def _proposal(campaign: dict) -> dict:
    """A pending proposal that touches both a locked and an unlocked path."""
    return {
        "id": "fixture-proposal-1",
        "at": 1_774_001_000.0,
        "forDay": 11,
        "observation": "Viewers saved the walking checklist. No reliable follow data yet.",
        "hypothesis": "A named series promise gives people a reason to come back.",
        "evidence": [{"label": "12 saves, 1 follow reported at day 7", "source": "agent-entered"}],
        "changes": [
            {
                "path": ["days", 7, "creative", "cover"],
                "label": "Carousel cover",
                "current": "Two routes to the same front door, timed",
                "proposed": "Route check, episode three: two routes timed",
                "reason": "Carries the series name the results supported.",
                # Day 8 (index 7) locked the whole `creative` object.
                "locked": True,
            },
            {
                # Day 13 (index 12) is a reel, so `creative.hook` really exists.
                "path": ["days", 12, "creative", "hook"],
                "label": "Hook",
                "current": "You asked for this street, so this episode is yours.",
                "proposed": "You picked the street. Here is the last route check.",
                "reason": "Names the ending before the viewer reaches it.",
                "locked": False,
            },
        ],
        "affectedDays": [11, 12],
        "note": "Friday's post must include the comparison from episode three.",
    }


# --------------------------------------------------------------------------- #
# a small deliberately-broken campaign, for validation tests
# --------------------------------------------------------------------------- #

def campaign_with(**overrides) -> dict:
    """A valid campaign with one field changed at the top level."""
    campaign = example_campaign(settings=example_settings())
    campaign.update(overrides)
    return campaign


def days_with(mutator) -> list[dict]:
    """The raw day list, passed through `mutator` before validation."""
    days = raw_days()
    mutator(days)
    return days
