"""The regeneration loop, proved without the gateway.

`skill_campaign._ask` is replaced by a fake that answers like the model, so the test can
assert what the loop does: which day gets regenerated, how many attempts it takes, and that
nothing is saved when a day never passes.
"""

import io
import json
import re
import unittest
from urllib.error import URLError
from unittest.mock import patch

sc = None  # imported in setUpModule: importing api.config at discovery time would bind
           # the real DATA_DIR before the export tests set their temporary one.

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf"]
FORMATS = ["reel", "carousel", "static", "story", "reel", "carousel", "static"]
OBJECTIVES = ["visibility", "recognition", "inquiries", "visibility", "recognition", "inquiries", "inquiries"]


def agent_row():
    return {
        "id": "abc123",
        "name": "Test Agent",
        "brokerage": "Test Realty",
        "city": "Long Beach",
        "state": "CA",
        "zip": "90815",
        "boards": ["CRMLS"],
        "listing_side_count": 60,
        "buyer_side_count": 44,
        "mls": {"matchedKey": "email", "counts": {"seller": 24, "buyer": 25},
                "stats": {"medianSoldPrice": 855000, "priceRange": [680000, 1988000]},
                "recentClosings": [
                    {"address": "2120 Clark", "zip": "90815", "soldPrice": 895000,
                     "beds": 2, "baths": 2, "sqft": 954},
                    {"address": "4703 N Bellflower Blvd", "zip": "90808", "soldPrice": 905000,
                     "beds": 3, "baths": 2, "sqft": 1092},
                ]},
        "social": {"instagramHandle": "test", "instagramPosts30d": 3},
        "dossier": {"answer": ""},
    }


def context_payload():
    return {
        "audience": "sellers in 90815",
        "positioning": "the agent with two Long Beach closings a mile apart",
        "voice": ["lead with the number", "one idea per post", "name the limit"],
        "proofPoints": ["24 seller sides", "25 buyer sides", "median $855,000"],
        "bannedClaims": ["no ranking", "no testimonial", "no guarantee"],
        "pillars": [{"name": "ZIP by ZIP", "why": "closings cluster"},
                    {"name": "seller file", "why": "24 seller sides"},
                    {"name": "buyer entry", "why": "25 buyer sides"}],
        "offer": {"name": "The comp sheet", "deliverable": "one page, three sales", "why": "no cost"},
    }


def outline_payload():
    return {"slots": [
        {"day": n + 1, "concept": f"concept {WORDS[n]}", "format": FORMATS[n],
         "objective": OBJECTIVES[n], "cta": f"ask {WORDS[n]}", "properties": [], "why": "different"}
        for n in range(7)
    ]}


def day_payload(number, iso, weekday, concept, fmt, objective, cta):
    creative = {}
    if fmt == "reel":
        creative["reel"] = {
            "hook": f"hook {WORDS[number - 1]}", "runtimeSeconds": 20,
            "scenes": [{"at": f"0-{4 + index}s", "spoken": f"line {WORDS[number - 1]} {index}",
                        "overlay": "x", "visual": "v", "videoPrompt": "p", "negative": "n"}
                       for index in range(2)],
            "voiceover": {"tone": "t", "pace": "p", "notes": ["n"]},
            "assembly": "a",
        }
    elif fmt == "carousel":
        creative["carousel"] = {
            "cover": f"cover {WORDS[number - 1]}",
            "slides": [{"n": 1, "headline": "h", "body": "b", "imagePrompt": "i"},
                       {"n": 2, "headline": "h2", "body": "b2", "imagePrompt": "i2"}],
            "finalAction": "f",
        }
    elif fmt == "static":
        creative["static"] = {"headline": f"headline {WORDS[number - 1]}", "body": "b",
                              "imagePrompt": "i", "negative": "n"}
    elif fmt == "story":
        creative["story"] = {"frames": [{"n": 1, "text": f"text {WORDS[number - 1]}",
                                         "sticker": "s", "visual": "v", "videoPrompt": "p"}]}
    return {
        "day": number, "date": iso, "weekday": weekday, "concept": concept,
        "format": fmt, "objective": objective, "topic": f"{concept} topic",
        "rationale": "grounded in the record", "evidence": ["2120 Clark"],
        "minutes": 25, "creative": creative,
        "media": [{"id": f"d{number}-m1", "kind": "image", "aspect": "9:16", "prompt": "p"}],
        "placements": [{"channel": "instagram", "time": "10:00",
                        "caption": f"caption {WORDS[number - 1]}", "cta": cta}],
        "followUp": {"publicReply": "r", "privateReply": "p", "question": "q"},
        "checklist": ["one", "two"],
    }


BRIEF = re.compile(
    r"day (\d+): (\d{4}-\d{2}-\d{2}) \((\w+)\)\n\s+concept: (.*)\n\s+format: (\w+)\n"
    r"\s+objective: (\w+)\n\s+call to action: (.*)\n")


def setUpModule():
    global sc
    from api import skill_campaign
    sc = skill_campaign


def _is_day_stage(stage):
    return stage == "days" or stage.startswith("days ") or stage.startswith("day ")


class FakeModel:
    """Answers each stage; `bad_days` lists the days that come back wrong, by attempt."""

    def __init__(self, bad_first_attempt=(2,), always_bad=False, fail_once=()):
        self.bad_first_attempt = set(bad_first_attempt)
        self.always_bad = always_bad
        self.fail_once = set(fail_once)
        self.calls = []
        self.users = []

    def __call__(self, stage, system, user, max_tokens=None):
        self.calls.append(stage)
        self.users.append((stage, user))
        if stage in self.fail_once and self.calls.count(stage) == 1:
            raise ValueError(f"{stage}: the model returned invalid JSON")
        if stage == "context":
            return context_payload()
        if stage == "outline":
            return outline_payload()
        if stage == "days" or stage.startswith("days ") or stage.startswith("day "):
            days = []
            for number, iso, weekday, concept, fmt, objective, cta in BRIEF.findall(user):
                number = int(number)
                broken = self.always_bad or (number in self.bad_first_attempt
                                             and not user.count("MUST FIX"))
                if broken:
                    days.append(day_payload(number, iso, weekday, concept, "reel", objective, cta))
                else:
                    days.append(day_payload(number, iso, weekday, concept, fmt, objective, cta))
            return {"days": days}
        if stage == "sequence":
            return {"name": "n", "goal": "g", "timing": "t", "exit": "e", "length": 3,
                    "emails": [{"n": i + 1, "subject": f"s{i}", "preview": "p", "cta": "c",
                                "body": "b unsubscribe"} for i in range(3)],
                    "metrics": ["m"]}
        if stage == "playbooks":
            return {"playbooks": [
                {"channel": channel, "account": "a", "cadence": "c", "formats": ["reel"],
                 "rules": ["r"], "limits": {"captionChars": 2200, "hashtags": 4,
                                            "hookVisibleChars": 125},
                 "firstWeek": ["w"], "avoid": ["a"]}
                for channel in ("instagram", "facebook", "linkedin", "email")],
                "weeklyRoutine": ["r"]}
        if stage == "copy-review":
            return {"days": []}
        raise AssertionError(f"unexpected stage {stage}")


class LoopTests(unittest.TestCase):
    def setUp(self):
        self._real_ask = sc._ask
        self._real_dir = sc.OUT_DIR

    def tearDown(self):
        sc._ask = self._real_ask
        sc.OUT_DIR = self._real_dir

    def test_a_clean_run_passes_on_the_first_attempt(self):
        model = FakeModel(bad_first_attempt=())
        sc._ask = model
        campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
        self.assertTrue(campaign["qa"]["passed"])
        self.assertEqual(len(campaign["qa"]["attempts"]), 1)
        self.assertEqual(len(campaign["days"]), 7)
        self.assertEqual([d["format"] for d in campaign["days"]],
                         ["reel", "carousel", "static", "story", "reel", "carousel", "static"])

    def test_one_bad_day_is_regenerated_alone_and_the_rest_are_kept(self):
        model = FakeModel()
        sc._ask = model
        campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
        attempts = campaign["qa"]["attempts"]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["failingDays"], [2])
        self.assertEqual(campaign["qa"]["regenerated"], [2])
        self.assertEqual(campaign["days"][1]["format"], "carousel")
        # The gates are deterministic only. The model copy-editing pass ran once per
        # build, cost ~48 s, and usually bought a second repair round; it is not called.
        self.assertEqual(model.calls.count("copy-review"), 0)
        # One call per day for the seven initial days, plus one repair call for day 2.
        self.assertEqual(sum(1 for stage in model.calls if _is_day_stage(stage)), 8)

    def test_a_whole_round_of_bad_days_is_repaired_together(self):
        # Five failing days cost one repair round, not five sequential ones: the repairs
        # are independent, and a round was the largest block left in a measured run
        # (180 s of 327 s) when they ran one at a time. Day 5 is left out because its
        # outline slot is a reel, so the fake's wrong answer is right for it.
        model = FakeModel(bad_first_attempt=(1, 2, 4, 5, 6, 7))
        sc._ask = model
        campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
        self.assertTrue(campaign["qa"]["passed"])
        self.assertEqual(len(campaign["qa"]["attempts"]), 2)
        self.assertEqual(sorted(campaign["qa"]["regenerated"]), [1, 2, 4, 6, 7])
        self.assertEqual([day["format"] for day in campaign["days"]],
                         ["reel", "carousel", "static", "story", "reel", "carousel", "static"])

    def test_channel_case_is_normalized_before_qa(self):
        rows = [day_payload(1, "2026-12-22", "Tuesday", "concept alpha",
                            "reel", "visibility", "ask alpha")]
        rows[0]["placements"][0]["channel"] = "Instagram"
        sc._normalize_day_channels(rows, ["instagram"])
        self.assertEqual(rows[0]["placements"][0]["channel"], "instagram")

    def test_invalid_json_is_retried_at_each_non_day_stage(self):
        for stage in ("context", "outline", "sequence", "playbooks"):
            with self.subTest(stage=stage):
                model = FakeModel(bad_first_attempt=(), fail_once=(stage,))
                sc._ask = model
                campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
                self.assertTrue(campaign["qa"]["passed"])
                self.assertEqual(model.calls.count(stage), 2)

    def test_invalid_json_on_one_day_is_retried_before_splitting(self):
        model = FakeModel(bad_first_attempt=(), fail_once=("day 1",))
        sc._ask = model
        campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
        self.assertTrue(campaign["qa"]["passed"])
        self.assertEqual(model.calls.count("day 1"), 2)
        self.assertEqual(sum(1 for stage in model.calls if _is_day_stage(stage)), 8)

    def test_a_timed_out_day_retries_with_the_campaign_timeout(self):
        slot = outline_payload()["slots"][4]
        day = day_payload(5, "2026-12-27", "Sunday", slot["concept"],
                          slot["format"], slot["objective"], slot["cta"])
        body = json.dumps({"choices": [{"message": {"content": json.dumps({"days": [day]})},
                                        "finish_reason": "stop"}]}).encode()
        settings = {"channels": ["instagram"], "area": "Long Beach", "objective": "inquiries"}
        timeout = TimeoutError("The read operation timed out")
        for failure in (timeout, URLError(timeout)):
            with self.subTest(error=type(failure).__name__), \
                    patch.object(sc.config, "gateway_key", return_value="test"), \
                    patch.object(sc.config, "CAMPAIGN_TEXT_TIMEOUT_S", 300), \
                    patch.object(sc.gateway.urllib.request, "urlopen",
                                 side_effect=[failure, io.BytesIO(body)]) as urlopen:
                result = sc.days_batches(sc.record_for_prompt(agent_row()), context_payload(),
                                         settings, [(5, "2026-12-27", "Sunday", slot)])
                self.assertEqual(result, [day])
                self.assertEqual([call.kwargs["timeout"] for call in urlopen.call_args_list], [300, 300])

    def test_a_day_that_never_passes_stops_after_three_attempts_and_writes_nothing(self):
        model = FakeModel(bad_first_attempt=set(), always_bad=True)
        sc._ask = model
        with self.assertRaises(sc.QAError) as caught:
            sc.build(agent_row(), {"startDate": "2026-12-22"})
        report = caught.exception.report
        self.assertFalse(report["passed"])
        self.assertEqual(len(report["attempts"]), sc.MAX_RETRIES)
        # Seven initial days, then six repairs per attempt: day 5 is the one day whose
        # fake output (a reel) happens to match its outline slot, so it is never regenerated.
        self.assertEqual(sum(1 for stage in model.calls if _is_day_stage(stage)),
                         7 + 3 * 6)

    def test_the_campaign_is_only_saved_after_the_gates_pass(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            sc.OUT_DIR = Path(tmp)
            sc._ask = FakeModel()
            campaign = sc.build(agent_row(), {"startDate": "2026-12-22"})
            self.assertEqual(list(Path(tmp).iterdir()), [])   # build never writes
            paths = sc.save(campaign)
            self.assertTrue(Path(paths["campaign"]).exists())
            self.assertTrue(Path(paths["roadmap"]).exists())
            saved = json.loads(Path(paths["campaign"]).read_text())
            self.assertTrue(saved["qa"]["passed"])

    def test_each_finished_piece_is_emitted_while_the_rest_keep_writing(self):
        sc._ask = FakeModel()
        events = []
        stages = []
        sc.build(agent_row(), {"startDate": "2026-12-22"},
                 progress=stages.append, on_event=events.append)
        kinds = [event["type"] for event in events]
        # Day 1 opens the reader before the remaining days are written concurrently.
        self.assertEqual(kinds[:2], ["context", "outline"])
        days = [event["day"] for event in events if event["type"] == "day"]
        self.assertEqual(days[0]["day"], 1)
        # Day 2 is emitted twice: once as written, once again after the QA repair.
        self.assertEqual(sorted({day["day"] for day in days}), list(range(1, 8)))
        self.assertEqual(len(days), 8)
        self.assertEqual([event["day"]["day"] for event in events
                          if event["type"] == "day" and event.get("repaired")], [2])
        self.assertIn("days 0 of 7", stages)
        self.assertIn("days 7 of 7", stages)

    def test_a_repaired_day_is_emitted_again_marked_repaired(self):
        sc._ask = FakeModel()
        events = []
        sc.build(agent_row(), {"startDate": "2026-12-22"}, on_event=events.append)
        repaired = [event for event in events
                    if event["type"] == "day" and event.get("repaired")]
        self.assertEqual([event["day"]["day"] for event in repaired], [2])
        self.assertEqual(repaired[0]["day"]["format"], "carousel")


class ReplyParsingTests(unittest.TestCase):
    def test_common_model_json_defects_are_repaired_locally(self):
        reply = """```json
        {"summary": "Katie\\'s plan\nready", "items": [1, 2,],}
        ```"""
        self.assertEqual(
            sc._parse_reply(reply, "plan"),
            {"summary": "Katie's plan\nready", "items": [1, 2]},
        )


class SoldLinePromptTests(unittest.TestCase):
    """The closed sales reach the copy prompt as fact lines, not as nested JSON.

    Nested JSON invited the model to carry one row's price onto another row's address: an
    agent with eight closings quoted a $1,090,000 sale on the address of a $680,000 one,
    and the mistake survived two repairs (2026-12-23).
    """

    def setUp(self):
        self._real_ask = sc._ask

    def tearDown(self):
        sc._ask = self._real_ask

    def record(self):
        return {"portfolio": {
            "counts": {"seller": 24, "buyer": None},
            "stats": {"medianSoldPrice": 919000, "priceRange": [680000, 1090000],
                      "medianDom": 104, "sampleSize": 8},
            "recentClosings": [
                {"address": "9411 Catawba Ave", "city": "Fontana", "state": "CA",
                 "side": "seller", "soldDate": "2026-11-02", "soldPrice": 680000},
                {"address": "13247 10th Street", "city": "Chino", "state": "CA",
                 "side": "seller", "soldDate": "2026-09-19", "soldPrice": 1090000},
                {"address": "9411 Catawba Ave", "city": "Fontana", "state": "CA",
                 "side": "seller", "soldDate": "2026-09-28", "soldPrice": None},
            ]}}

    def test_each_closing_is_one_line_with_its_own_figures(self):
        lines = [line for line in sc._sold_lines(self.record()["portfolio"]).splitlines()
                 if line.startswith("- ")]
        self.assertEqual(len(lines), 3)
        self.assertIn("9411 Catawba Ave, Fontana, CA", lines[0])
        self.assertIn("$680,000", lines[0])
        self.assertIn("$1,090,000", lines[1])
        self.assertNotIn("$1,090,000", lines[0])

    def test_an_unpublished_price_is_stated_as_one(self):
        lines = sc._sold_lines(self.record()["portfolio"])
        self.assertIn("sold price not published — write no price for this sale", lines)
        # A null count is "not checked", not zero.
        self.assertIn("24 seller-side", lines)
        self.assertNotIn("buyer-side", lines)

    def test_the_json_carries_no_sold_rows(self):
        prompt = sc._prompt_record(self.record())
        self.assertIn('"medianSoldPrice": 919000', prompt)
        self.assertNotIn("recentClosings", prompt)
        self.assertIn("- 13247 10th Street, Chino, CA", prompt)

    def test_the_day_prompt_gets_the_lines(self):
        sc._ask = FakeModel(bad_first_attempt=())
        sc.build(agent_row(), {"startDate": "2026-12-22"})
        day_prompt = next(user for stage, user in sc._ask.users if _is_day_stage(stage))
        self.assertNotIn('"recentClosings"', day_prompt)
        self.assertIn("- 2120 Clark: seller side", day_prompt)
        self.assertIn("sold for $905,000", day_prompt)


if __name__ == "__main__":
    unittest.main()
