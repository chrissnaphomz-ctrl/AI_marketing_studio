"""The QA gates: facts, variety, copy lint, schema. All deterministic, all offline."""

import unittest

from api import skill_qa as qa


def agent():
    return {
        "name": "Test Agent",
        "mls": {
            "matchedKey": "email",
            "stats": {"medianSoldPrice": 855000, "priceRange": [680000, 1988000]},
            "recentClosings": [
                {"address": "2120 Clark", "city": "Long Beach", "zip": "90815",
                 "soldPrice": 895000, "beds": 2, "baths": 2, "sqft": 954, "side": "seller"},
                {"address": "4703 N Bellflower Blvd", "city": "Long Beach", "zip": "90808",
                 "soldPrice": 905000, "beds": 3, "baths": 2, "sqft": 1092, "side": "buyer"},
            ],
        },
    }


def day(**overrides):
    base = {
        "day": 1,
        "concept": "the Clark sale",
        "format": "reel",
        "objective": "visibility",
        "topic": "954 square feet closed at $895,000",
        "rationale": "the strongest seller-side number",
        "evidence": ["2120 Clark"],
        "minutes": 30,
        "creative": {"reel": {"hook": "954 square feet, $895,000", "cta": "send your address",
                              "scenes": [{"at": "0-4s", "spoken": "2120 Clark closed at $895,000.",
                                          "overlay": "90815", "videoPrompt": "photoreal"}]}},
        "placements": [{"channel": "instagram", "time": "18:30",
                        "caption": "2120 Clark closed at $895,000.", "cta": "send your address"}],
        "followUp": {},
        "checklist": ["one"],
    }
    base.update(overrides)
    return base


class FactTests(unittest.TestCase):
    def test_a_price_in_the_record_passes(self):
        self.assertEqual(qa.check_facts(day(), agent(), "day-1"), [])

    def test_an_invented_price_fails(self):
        bad = day(creative={"reel": {"hook": "x", "scenes": [
            {"at": "0-4s", "spoken": "2120 Clark closed at $899,000.", "overlay": "", "videoPrompt": "p"}]}})
        issues = qa.check_facts(bad, agent(), "day-1")
        self.assertTrue(any("899,000" in issue.message for issue in issues))

    def test_a_price_paired_with_the_wrong_address_fails(self):
        bad = day(creative={"reel": {"hook": "x", "scenes": [
            {"at": "0-4s", "spoken": "2120 Clark closed at $905,000.",
             "overlay": "", "videoPrompt": "p"}]}})
        issues = qa.check_facts(bad, agent(), "day-1")
        self.assertTrue(any("paired" in issue.message for issue in issues))

    def test_an_invented_address_fails(self):
        bad = day(placements=[{"channel": "instagram", "time": "10:00",
                               "caption": "Just closed at 4488 Magnolia Ave.", "cta": "call"}])
        issues = qa.check_facts(bad, agent(), "day-1")
        self.assertTrue(any("4488" in issue.message for issue in issues))

    def test_an_invented_square_footage_fails(self):
        bad = day(placements=[{"channel": "instagram", "time": "10:00",
                               "caption": "1,300 square feet at $895,000.", "cta": "call"}])
        issues = qa.check_facts(bad, agent(), "day-1")
        self.assertTrue(any("1,300" in issue.message for issue in issues))

    def test_exact_differences_between_recorded_values_pass(self):
        comparison = day(placements=[{
            "channel": "instagram", "time": "10:00",
            "caption": "The two sales differ by $10,000 and 138 square feet.", "cta": "compare",
        }])
        self.assertEqual(qa.check_facts(comparison, agent(), "day-1"), [])

    def test_a_zip_code_is_not_paired_as_a_house_number(self):
        comparison = day(placements=[{
            "channel": "instagram", "time": "10:00",
            "caption": "In 90815 Clark closed at $895,000.", "cta": "compare",
        }])
        self.assertFalse(any("paired" in issue.message
                             for issue in qa.check_facts(comparison, agent(), "day-1")))

    def test_an_unpriced_figure_is_not_a_house_number(self):
        # A rebuild failed on "house number 000": the digits came out of 603,000
        # written without a dollar sign.
        copy = day(placements=[{"channel": "instagram", "time": "10:00",
                                "caption": "603,000 Ontario, 1,325,000 Anaheim Hills.", "cta": "ask"}])
        self.assertFalse(any("house number" in issue.message
                             for issue in qa.check_facts(copy, agent(), "day-1")))

    def test_a_year_before_a_name_is_not_a_house_number(self):
        copy = day(placements=[{"channel": "instagram", "time": "10:00",
                                "caption": "The June 2025 Ridgebriar closing sold last year.",
                                "cta": "ask"}])
        self.assertFalse(any("house number" in issue.message
                             for issue in qa.check_facts(copy, agent(), "day-1")))

    def test_a_real_invented_house_number_still_fails(self):
        copy = day(placements=[{"channel": "instagram", "time": "10:00",
                                "caption": "2874 Bottas closed in June 2025.", "cta": "ask"}])
        self.assertTrue(any("house number 2874" in issue.message
                            for issue in qa.check_facts(copy, agent(), "day-1")))


class DistinctnessTests(unittest.TestCase):
    def test_three_of_the_same_format_fails_on_the_third(self):
        days = [day(concept=f"idea {n}", day=n + 1,
                    placements=[{"channel": "instagram", "time": "10:00",
                                 "caption": "c", "cta": f"ask {n}"}]) for n in range(3)]
        issues = qa.check_distinctness(days)
        paths = [issue.path for issue in issues if "format" in issue.message]
        self.assertIn("day-3", paths)

    def test_a_repeated_cta_is_caught(self):
        days = [day(concept=f"idea {n}", day=n + 1,
                    placements=[{"channel": "instagram", "time": "10:00",
                                 "caption": "c", "cta": "send your address"}]) for n in range(2)]
        messages = [issue.message for issue in qa.check_distinctness(days)]
        self.assertTrue(any("call to action repeats" in message for message in messages))

    def test_the_same_address_on_three_days_is_caught(self):
        days = [day(concept=f"idea {n}", day=n + 1, format="reel",
                    placements=[{"channel": "instagram", "time": "10:00", "caption": "c",
                                 "cta": f"ask {n}"}]) for n in range(3)]
        messages = [issue.message for issue in qa.check_distinctness(days)]
        self.assertTrue(any("2120" in message for message in messages))

    def test_a_similar_concept_is_caught(self):
        days = [day(concept="the Clark Street sale", day=1),
                day(concept="the Clark Street sale again", day=2,
                    placements=[{"channel": "instagram", "time": "10:00", "caption": "c", "cta": "b"}])]
        messages = [issue.message for issue in qa.check_distinctness(days)]
        self.assertTrue(any("same as day 1" in message for message in messages))

    def test_the_outline_is_checked_before_any_copy_exists(self):
        slots = [{"concept": f"idea {n}", "format": "reel", "objective": "inquiries",
                  "cta": f"ask {n}", "properties": ["2120 Clark"]} for n in range(3)]
        messages = [issue.message for issue in qa.check_slot_distinctness(slots)]
        self.assertTrue(any("format" in message for message in messages))
        self.assertTrue(any("property" in message for message in messages))

    def test_offer_words_do_not_count_as_naming_the_offer(self):
        slots = [
            {"concept": "How the listing price changed"},
            {"concept": "Review the latest closing"},
            {"concept": "What listing photos reveal"},
        ]
        messages = [issue.message for issue in
                    qa.check_slot_distinctness(slots, "The Listing Price Review")]
        self.assertFalse(any("offer" in message for message in messages))

    def test_the_full_offer_name_is_still_limited_to_two_days(self):
        slots = [{"concept": f"The Listing Price Review, angle {index}"}
                 for index in range(3)]
        issues = qa.check_slot_distinctness(slots, "The Listing Price Review")
        self.assertTrue(any(issue.path == "day-3" and "offer" in issue.message
                            for issue in issues))

    def test_a_price_label_is_not_mistaken_for_an_address(self):
        days = [day(concept=f"idea {index}", day=index + 1,
                    placements=[{"channel": "instagram", "time": "10:00",
                                 "caption": "$355,000 Low", "cta": f"ask {index}"}])
                for index in range(3)]
        messages = [issue.message for issue in qa.check_distinctness(days)]
        self.assertFalse(any("address 000" in message for message in messages))


class LintTests(unittest.TestCase):
    def test_contrast_reveal_is_caught(self):
        issues = qa.lint_text("It's not a house, it's a home.")
        self.assertTrue(any("contrast reveal" in issue.message for issue in issues))

    def test_em_dash_is_caught(self):
        issues = qa.lint_text("Closed in July — a good week.")
        self.assertTrue(any("em dash" in issue.message for issue in issues))

    def test_banned_claims_are_caught(self):
        for text in ("Top agent in Long Beach", "Guaranteed to sell", "family-friendly block"):
            issues = qa.lint_text(text)
            self.assertTrue(issues, text)

    def test_plain_copy_passes(self):
        self.assertEqual(qa.lint_text("2120 Clark closed at $895,000 in July."), [])


class SchemaTests(unittest.TestCase):
    def test_a_day_without_a_concept_fails(self):
        broken = day()
        broken.pop("concept")
        paths = [issue.path for issue in qa.validate_day(broken, 1, ["instagram"])]
        self.assertTrue(any(path.startswith("day-1") for path in paths))

    def test_an_unchosen_channel_fails(self):
        broken = day(placements=[{"channel": "tiktok", "time": "10:00", "caption": "c", "cta": "x"}])
        messages = [issue.message for issue in qa.validate_day(broken, 1, ["instagram"])]
        self.assertTrue(any("was not chosen" in message for message in messages))

    def test_an_overlong_caption_fails(self):
        broken = day(placements=[{"channel": "instagram", "time": "10:00",
                                  "caption": "x" * 2300, "cta": "x"}])
        messages = [issue.message for issue in qa.validate_day(broken, 1, ["instagram"])]
        self.assertTrue(any("limit" in message for message in messages))

    def test_the_outline_needs_exactly_seven_slots(self):
        issues = qa.validate_outline({"slots": []}, 7)
        self.assertTrue(issues)

    def test_a_sequence_without_an_unsubscribe_fails(self):
        bad = {"name": "n", "goal": "g", "timing": "t", "exit": "e",
               "emails": [{"subject": "s", "preview": "p", "body": "no footer", "cta": "c"}] * 3}
        messages = [issue.message for issue in qa.validate_sequence(bad)]
        self.assertTrue(any("unsubscribe" in message for message in messages))


if __name__ == "__main__":
    unittest.main()
