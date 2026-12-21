"""The roster is a rule over the record: deterministic, null-safe, and it says what it skipped."""

import unittest

from api import skill_roster as sr


def agent(**overrides):
    row = {
        "id": "abc123",
        "name": "Test Agent",
        "city": "Long Beach",
        "state": "CA",
        "board s": None,
        "mls": {"matchedKey": "email", "counts": {"seller": 1, "buyer": 2}},
        "social": {"instagramHandle": "x", "instagramPosts30d": 3, "websiteKind": "personal"},
        "dossier": {"answer": "a"},
    }
    row.update(overrides)
    return row


SETTINGS = {"channels": ["instagram", "facebook"], "optIns": []}


class RosterTests(unittest.TestCase):
    def test_core_ten_always_load(self):
        selected = sr.select(agent(), SETTINGS)["roster"]
        skills = {item["skill"] for item in selected}
        self.assertEqual(skills, set(sr.CORE))
        self.assertEqual(len(selected), len(sr.CORE))

    def test_a_null_field_never_triggers_a_rule(self):
        # instagramPosts30d is null = not checked, not zero, so no restart loop is implied.
        selected = sr.select(agent(social={"instagramPosts30d": None}), SETTINGS)
        skills = {item["skill"] for item in selected["skipped"]}
        self.assertNotIn("marketing-loops", skills)

    def test_an_empty_record_does_not_raise_and_names_the_missing_proof(self):
        selected = sr.select({"id": "x", "mls": {}, "social": {}, "dossier": {}}, SETTINGS)
        self.assertTrue(selected["roster"])
        reasons = {item["skill"]: item["reason"] for item in selected["skipped"]}
        self.assertIn("customer-research", reasons)
        self.assertIn("matchedKey", reasons["customer-research"])

    def test_zero_posts_in_thirty_days_asks_for_a_loop(self):
        selected = sr.select(agent(social={"instagramPosts30d": 0}), SETTINGS)
        skills = {item["skill"] for item in selected["skipped"]}
        self.assertIn("marketing-loops", skills)

    def test_a_profile_website_is_not_a_site_to_audit(self):
        selected = sr.select(agent(social={"websiteKind": "profile"}), SETTINGS)
        skills = {item["skill"] for item in selected["skipped"]}
        self.assertIn("seo-audit", skills)

    def test_linkedin_adds_its_reference_sections(self):
        selected = sr.select(agent(), {"channels": ["instagram", "linkedin"], "optIns": []})
        reasons = [item["reason"] for item in selected["roster"] if item["skill"] == "social"]
        self.assertTrue(any("LinkedIn" in reason for reason in reasons))

    def test_an_opt_in_that_is_not_vendored_is_reported_not_hidden(self):
        selected = sr.select(agent(), {"channels": ["instagram"], "optIns": ["referrals"]})
        skills = {item["skill"] for item in selected["skipped"]}
        self.assertIn("referrals", skills)


class BlockTests(unittest.TestCase):
    def test_sections_take_only_the_named_headings(self):
        body = sr.sections("copywriting", ["No AI Tells"], 4000)
        self.assertIn("No AI Tells", body)
        self.assertNotIn("## Output Format", body)

    def test_sections_respect_the_limit(self):
        body = sr.sections("social", ["Hook Formulas", "Carousel", "Short-Form Video"], 1200)
        self.assertLessEqual(len(body), 1200 + 60)

    def test_the_days_block_fits_the_stage_budget(self):
        body = sr.block("days")
        self.assertLessEqual(len(body), sr.DEFAULT_LIMIT + 200)
        self.assertIn("skill: social", body)
        self.assertIn("skill: copywriting", body)

    def test_playbooks_carry_the_platform_limits(self):
        body = sr.block("playbooks")
        self.assertIn("platform-limits.md", body)
        self.assertIn("2,200", body)

    def test_an_unknown_stage_is_empty_rather_than_an_error(self):
        self.assertEqual(sr.block("nope"), "")


if __name__ == "__main__":
    unittest.main()
