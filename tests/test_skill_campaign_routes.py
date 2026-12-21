"""The skill campaign in the application: storage, routes, export headers, escaping.

Model calls are never made here. The worker thread is not started: the tests write the
stored campaign directly, which is exactly the state a finished job leaves behind.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path


def fixture_campaign(agent_id: str) -> dict:
    return {
        "schemaVersion": "sandbox/2",
        "campaign": {
            "id": f"{agent_id}-2026-12-22-seven-day", "agentId": agent_id,
            "agentName": "Fixture Agent", "brokerage": "Fixture Realty",
            "generatedAt": "2026-12-21", "objective": "inquiries", "area": "Long Beach, CA",
            "startDate": "2026-12-22", "endDate": "2026-12-28",
            "timeZone": "America/Los_Angeles", "postingDays": 1, "restDays": [],
            "channels": ["instagram"], "totalMinutes": 30,
        },
        "assumptions": {"allMediaAiGenerated": True},
        "compliance": {"proof": "record only"},
        "roster": {"roster": [{"skill": "social", "stage": "days", "reason": "the channel is social"}],
                   "skipped": [{"skill": "seo-audit", "reason": "websiteKind is profile"}]},
        "context": {"audience": "sellers in 90815", "positioning": "two closings a mile apart",
                    "voice": ["lead with the number"], "proofPoints": ["$895,000"],
                    "bannedClaims": ["no ranking"],
                    "offer": {"name": "the comp sheet", "deliverable": "one page"}},
        "outline": [{"day": 1, "concept": "the Clark sale", "format": "static",
                     "objective": "inquiries", "cta": "send your address",
                     "properties": ["2120 Clark"]}],
        "sequences": [{"name": "past clients", "trigger": "sent by hand", "goal": "a reply",
                       "timing": "day 0, 4, 10", "exit": "on reply", "length": 1,
                       "emails": [{"n": 1, "purpose": "open", "send": "day 0",
                                   "subject": "The Clark sale", "preview": "954 sqft",
                                   "body": "Hello.\nUnsubscribe: reply STOP.", "cta": "reply"}],
                       "metrics": ["replies"]}],
        "days": [{
            "day": 1, "date": "2026-12-22", "weekday": "Tuesday", "concept": "the Clark sale",
            "format": "static", "objective": "inquiries", "topic": "the Clark sale",
            "rationale": "grounded in the record", "evidence": ["2120 Clark"], "minutes": 30,
            "creative": {"static": {"headline": "<script>alert(1)</script>",
                                    "body": "954 square feet", "imagePrompt": "photoreal",
                                    "negative": "text"}},
            "media": [{"id": "d1-m1", "kind": "image", "aspect": "4:5", "prompt": "photoreal"}],
            "placements": [{"channel": "instagram", "time": "10:00",
                            "caption": "2120 Clark closed at $895,000. <script>alert(1)</script>",
                            "cta": "send your address"}],
            "followUp": {"publicReply": None}, "checklist": ["one"],
        }],
        "playbooks": {"playbooks": [{"channel": "instagram", "account": "@x", "cadence": "2 a week",
                                     "formats": ["static"], "rules": ["r"], "firstWeek": ["w"],
                                     "avoid": ["a"], "limits": {"captionChars": 2200,
                                                                "hashtags": 5,
                                                                "hookVisibleChars": 125}}],
                      "weeklyRoutine": ["r"]},
        "qa": {"passed": True, "attempts": [{"attempt": 1, "failingDays": [], "issues": {}}],
               "regenerated": [], "reviewedBy": "copy-editing", "model": "anthropic/claude-sonnet-5.5"},
    }


class RendererTests(unittest.TestCase):
    def setUp(self):
        from api import skill_campaign_export as export
        self.export = export

    def test_script_in_the_copy_never_becomes_a_tag(self):
        body = self.export.render(fixture_campaign("abc"))
        self.assertEqual(body.lower().count("<script"), 0)
        self.assertIn("&lt;script&gt;", body)

    def test_null_prints_as_not_checked_not_zero(self):
        body = self.export.render(fixture_campaign("abc"))
        self.assertIn("Not checked", body)

    def test_javascript_urls_are_not_links(self):
        campaign = fixture_campaign("abc")
        campaign["days"][0]["placements"][0]["caption"] = "javascript:alert(1)"
        body = self.export.render(campaign)
        self.assertNotIn('href="javascript:', body)

    def test_a_relative_url_is_not_a_link(self):
        campaign = fixture_campaign("abc")
        campaign["context"]["positioning"] = "//evil.example/x"
        body = self.export.render(campaign)
        self.assertNotIn('href="//evil.example', body)


class RouteTests(unittest.TestCase):
    API_MODULES = ("api.app", "api.store", "api.config", "api.marketing",
                   "api.skill_campaign", "api.skill_campaign_export")

    @classmethod
    def _forget(cls):
        # Every `api.*` module, not a hand-picked list: a module left in the cache still
        # holds the old `config` object, so a partial purge rebinds some code to the
        # previous test's data directory.
        for name in [n for n in list(sys.modules) if n == "api" or n.startswith("api.")]:
            sys.modules.pop(name, None)

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls._data_dir = Path(cls._tmp.name) / "data"
        cls._saved = {key: os.environ.get(key) for key in ("AMS_DATA_DIR", "AMS_DB_PATH")}
        os.environ["AMS_DATA_DIR"] = str(cls._data_dir)
        os.environ["AMS_DB_PATH"] = str(cls._data_dir / "app.db")
        cls._forget()

        from fastapi.testclient import TestClient
        from api import config, store
        import api.app as app_module

        if cls._data_dir.resolve() not in config.DATA_DIR.parents and \
                config.DATA_DIR != cls._data_dir.resolve():
            raise AssertionError(f"the API was imported with DATA_DIR={config.DATA_DIR}")

        cls.client = TestClient(app_module.app)
        cls.client.__enter__()
        cls.store = store
        cls.config = config

        with_plan = "fixture-skill-plan"
        store.upsert_agent(with_plan, {"id": with_plan, "name": "Fixture Agent",
                                       "brokerage": "Fixture Realty", "city": "Long Beach"})
        store.set_agent_skill_campaign(with_plan, fixture_campaign(with_plan))
        store.upsert_agent("fixture-no-plan", {"id": "fixture-no-plan", "name": "No Plan"})
        cls.agent_id = with_plan

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls._tmp.cleanup()
        for key, value in cls._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls._forget()

    def _drop_jobs(self):
        connection = sqlite3.connect(self.config.DB_PATH)
        connection.execute("DELETE FROM jobs WHERE kind = 'skill_campaign'")
        connection.commit()
        connection.close()

    def test_get_returns_the_stored_plan(self):
        response = self.client.get(f"/api/agents/{self.agent_id}/skill-campaign")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["campaign"]["campaign"]["agentName"], "Fixture Agent")
        self.assertIsNone(body["jobId"])

    def test_an_unknown_agent_is_a_404(self):
        response = self.client.get("/api/agents/does-not-exist/skill-campaign")
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())

    def test_posting_without_refresh_returns_the_cached_plan_and_starts_no_job(self):
        response = self.client.post(f"/api/agents/{self.agent_id}/skill-campaign", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["cached"])

    def test_an_identical_running_job_is_joined_and_a_different_one_is_refused(self):
        settings = {"channels": ["instagram", "facebook", "linkedin", "email"],
                    "objective": "inquiries", "optIns": []}
        job_id = self.store.new_job("skill_campaign", None, None,
                                    {"agentId": self.agent_id, "refresh": True,
                                     "settings": settings})
        try:
            joined = self.client.post(f"/api/agents/{self.agent_id}/skill-campaign",
                                      json={"refresh": True}).json()
            self.assertTrue(joined.get("reused"))
            self.assertEqual(joined["jobId"], job_id)
            conflict = self.client.post(f"/api/agents/{self.agent_id}/skill-campaign",
                                        json={"refresh": True, "objective": "visibility"})
            self.assertEqual(conflict.status_code, 409)
        finally:
            self._drop_jobs()

    def test_export_serves_one_self_contained_page(self):
        response = self.client.get(f"/api/agents/{self.agent_id}/skill-campaign/export")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        body = response.text
        self.assertEqual(body.lower().count("<script"), 0)
        self.assertIn("2120 Clark closed at $895,000", body)
        self.assertIn("Quality gates", body)

    def test_export_sets_the_download_headers(self):
        response = self.client.get(
            f"/api/agents/{self.agent_id}/skill-campaign/export?download=true")
        headers = response.headers
        self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("attachment;", headers["content-disposition"])
        self.assertIn("seven-day-campaign", headers["content-disposition"])

    def test_export_without_a_plan_is_a_404_json_detail(self):
        response = self.client.get("/api/agents/fixture-no-plan/skill-campaign/export")
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())


class StoreTests(unittest.TestCase):
    def test_the_column_round_trips_as_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "app.db"
            saved = {key: os.environ.get(key) for key in ("AMS_DATA_DIR", "AMS_DB_PATH")}
            os.environ["AMS_DATA_DIR"] = tmp
            os.environ["AMS_DB_PATH"] = str(db)
            for name in ("api.store", "api.config"):
                sys.modules.pop(name, None)
            try:
                from api import store
                store.init()
                store.upsert_agent("row-1", {"id": "row-1", "name": "Row One"})
                store.set_agent_skill_campaign("row-1", fixture_campaign("row-1"))
                row = store.get_agent("row-1")
                self.assertEqual(row["skill_campaign"]["campaign"]["agentName"], "Fixture Agent")
                self.assertTrue(row["skill_campaign"]["qa"]["passed"])
            finally:
                for name in ("api.store", "api.config"):
                    sys.modules.pop(name, None)
                for key, value in saved.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
