"""The skill campaign in the application: storage, routes, export headers, escaping.

Model calls are never made here. The worker thread is not started: the tests write the
stored campaign directly, which is exactly the state a finished job leaves behind.
"""

import json
import os
import base64
import io
import sqlite3
import sys
import tempfile
import unittest
import zipfile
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
        cls.app_module = app_module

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
        connection.execute(
            "DELETE FROM jobs WHERE kind IN "
            "('skill_campaign', 'skill_campaign_image', 'skill_campaign_images')"
        )
        connection.commit()
        connection.close()

    def test_get_returns_the_stored_plan(self):
        response = self.client.get(f"/api/agents/{self.agent_id}/skill-campaign")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["campaign"]["campaign"]["agentName"], "Fixture Agent")
        self.assertIsNone(body["jobId"])

    def test_a_panel_reads_its_agent_even_after_another_agent_becomes_current(self):
        default = self.client.get("/api/agents/current").json()["agent"]
        self.assertEqual(default["id"], "fixture-no-plan")
        response = self.client.get(f"/api/agents/{self.agent_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent"]["id"], self.agent_id)
        self.assertFalse(response.json()["agent"]["isCurrent"])
        self.assertEqual(self.client.get("/api/agents/unknown").status_code, 404)

    def test_an_unknown_agent_is_a_404(self):
        response = self.client.get("/api/agents/does-not-exist/skill-campaign")
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())

    def test_posting_without_refresh_returns_the_cached_plan_and_starts_no_job(self):
        response = self.client.post(f"/api/agents/{self.agent_id}/skill-campaign", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["cached"])

    def test_default_build_generates_one_lead_visual_per_day_in_its_own_job(self):
        from unittest.mock import patch

        campaign = fixture_campaign(self.agent_id)
        base = campaign["days"][0]
        campaign["days"].extend([
            {**base, "day": 2, "format": "reel",
             "creative": {"reel": {"hook": "h", "scenes": [{
                 "at": "0-4", "spoken": "s", "overlay": "o",
                 "visual": "v", "videoPrompt": "vp"}]}}},
            {**base, "day": 3, "format": "carousel",
             "creative": {"carousel": {"cover": "c", "finalAction": "a",
                 "slides": [{"n": 1, "headline": "h1", "body": "b1", "imagePrompt": "p1"},
                            {"n": 2, "headline": "h2", "body": "b2", "imagePrompt": "p2"}]}}},
            {**base, "day": 4, "format": "story",
             "creative": {"story": {"frames": [
                 {"n": 1, "text": "t1", "sticker": "none", "visual": "v1", "videoPrompt": "p1"},
                 {"n": 2, "text": "t2", "sticker": "none", "visual": "v2", "videoPrompt": "p2"}]}}},
            {**base, "day": 5, "format": "text", "creative": None, "media": []},
        ])
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        job_id = self.store.new_job(
            "skill_campaign", None, None,
            {"agentId": self.agent_id, "refresh": True, "settings": {}},
        )
        try:
            with patch.object(self.app_module.skill_campaign, "build", return_value=campaign), \
                    patch.object(self.app_module.gateway, "generate_image", return_value=png) as generate, \
                    patch.object(self.app_module, "_spawn") as spawn:
                self.app_module._run_skill_campaign(job_id, self.agent_id, {})
                # The plan job ends when the copy is saved, and hands the artwork to a
                # job of its own. That split is what lets `done` mean "the week is
                # usable" instead of holding the plan in "building" for the whole image
                # phase. The artwork job is run here the way the worker would run it.
                plan = self.store.get_job(job_id)
                self.assertEqual(plan["status"], "done")
                self.assertEqual(plan["result"]["imageJobId"], spawn.call_args.args[0])
                spawn.call_args.args[1](*spawn.call_args.args[2:])
            # One visual per day -- day 2 is a reel and has none -- and the extra slides
            # and frames are left for the per-piece route, so a week costs five images
            # here instead of nine. The gateway serialises image work, so this is the
            # only lever on how long artwork takes.
            self.assertEqual(generate.call_count, 4)
            saved = self.store.get_agent(self.agent_id)["skill_campaign"]
            self.assertEqual(saved["mediaGeneration"]["status"], "ready")
            self.assertEqual(saved["mediaGeneration"]["attempted"], 4)
            self.assertEqual(saved["mediaGeneration"]["required"], 6)
            self.assertEqual(saved["mediaGeneration"]["generated"], 4)
            self.assertTrue(saved["mediaGeneration"]["leadOnly"])
            self.assertEqual(len(saved["days"][0]["generatedMedia"]), 1)
            self.assertNotIn("generatedMedia", saved["days"][1])
            self.assertEqual(len(saved["days"][2]["generatedMedia"]), 1)
            self.assertEqual(len(saved["days"][3]["generatedMedia"]), 1)
            self.assertEqual(len(saved["days"][4]["generatedMedia"]), 1)
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )
            self._drop_jobs()

    def test_day_one_artwork_is_readable_before_the_week_is_saved_and_is_reused(self):
        from threading import Event
        from unittest.mock import patch

        campaign = fixture_campaign(self.agent_id)
        first = campaign["days"][0]
        artwork_published = Event()
        original_update_job = self.store.update_job
        job_id = self.store.new_job("skill_campaign", None, None, {"agentId": self.agent_id})
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        early_path = None

        def update_job(id, status, **changes):
            original_update_job(id, status, **changes)
            draft = (changes.get("result") or {}).get("draftDays") or []
            if id == job_id and draft and draft[0].get("generatedMedia"):
                artwork_published.set()

        def build(_row, _settings, *, progress, on_event):
            nonlocal early_path
            on_event({"type": "context", "context": campaign["context"]})
            on_event({"type": "outline", "slots": campaign["outline"]})
            on_event({"type": "day", "day": first})
            if not artwork_published.wait(5):
                raise RuntimeError("Day 1 artwork never reached the draft before the build finished")
            result = self.store.get_job(job_id)["result"]
            self.assertFalse(result.get("saved"))
            day = result["draftDays"][0]
            self.assertEqual(day["placements"], first["placements"])
            early_path = day["generatedMedia"][0]["imageUrl"]
            self.assertNotIn("generatedMedia", self.store.get_agent(self.agent_id)["skill_campaign"]["days"][0])
            return campaign

        try:
            with patch.object(self.app_module.skill_campaign, "build", side_effect=build), \
                    patch.object(self.app_module.skill_campaign, "day_issues", return_value=[]), \
                    patch.object(self.app_module.gateway, "generate_image", return_value=png) as generate, \
                    patch.object(self.store, "update_job", side_effect=update_job), \
                    patch.object(self.app_module, "_spawn") as spawn:
                self.app_module._run_skill_campaign(job_id, self.agent_id, {})
                self.assertEqual(self.store.get_job(job_id)["status"], "done")
                spawn.call_args.args[1](*spawn.call_args.args[2:])
                generate.assert_called_once()
            self.assertIsNotNone(early_path)
            saved = self.store.get_agent(self.agent_id)["skill_campaign"]
            self.assertEqual(saved["days"][0]["generatedMedia"][0]["imageUrl"], early_path)
            self.assertEqual(saved["mediaGeneration"]["status"], "ready")
        finally:
            self.store.set_agent_skill_campaign(self.agent_id, fixture_campaign(self.agent_id))
            self._drop_jobs()

    def test_a_non_reel_piece_generates_and_is_attached_to_the_day(self):
        from unittest.mock import patch

        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        try:
            with patch.object(self.app_module, "_spawn") as spawn:
                response = self.client.post(
                    f"/api/agents/{self.agent_id}/skill-campaign/days/1/image",
                    json={"pieceId": "static", "quality": "low"},
                )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["jobId"]
            spawn.assert_called_once()

            attached = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign"
            ).json()
            self.assertEqual(attached["imageJobId"], job_id)
            self.assertEqual(attached["imagePieceId"], "static")

            request = self.store.get_job(job_id)["request"]
            with patch.object(self.app_module.gateway, "generate_image", return_value=png):
                self.app_module._run_skill_campaign_image(
                    job_id, self.agent_id, request
                )
            job = self.store.get_job(job_id)
            self.assertEqual(job["status"], "done")
            campaign = self.store.get_agent(self.agent_id)["skill_campaign"]
            asset = campaign["days"][0]["generatedMedia"][0]
            self.assertEqual(asset["pieceId"], "static")
            self.assertEqual(asset["model"], self.config.IMAGE_MODEL)
            self.assertTrue(asset["imageUrl"].endswith("/day-1/static.png"))
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )
            self._drop_jobs()

    def test_missing_visuals_are_generated_as_one_automatic_batch(self):
        from unittest.mock import patch

        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        try:
            with patch.object(self.app_module, "_spawn") as spawn:
                response = self.client.post(
                    f"/api/agents/{self.agent_id}/skill-campaign/images",
                    json={"quality": "low"},
                )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["jobId"]
            spawn.assert_called_once()

            attached = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign"
            ).json()
            self.assertEqual(attached["imageJobId"], job_id)
            self.assertIsNone(attached["imageDay"])

            request = self.store.get_job(job_id)["request"]
            with patch.object(self.app_module.gateway, "generate_image", return_value=png) as generate:
                self.app_module._run_skill_campaign_images(
                    job_id, self.agent_id, request
                )
            self.assertEqual(generate.call_count, 1)
            job = self.store.get_job(job_id)
            self.assertEqual(job["status"], "done")
            campaign = self.store.get_agent(self.agent_id)["skill_campaign"]
            self.assertEqual(campaign["mediaGeneration"]["status"], "ready")
            self.assertEqual(campaign["mediaGeneration"]["generated"], 1)

            cached = self.client.post(
                f"/api/agents/{self.agent_id}/skill-campaign/images", json={}
            )
            self.assertEqual(cached.status_code, 200)
            self.assertTrue(cached.json()["cached"])
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )
            self._drop_jobs()

    def test_reel_image_generation_is_rejected(self):
        campaign = fixture_campaign(self.agent_id)
        campaign["days"][0]["format"] = "reel"
        campaign["days"][0]["creative"] = {
            "reel": {"hook": "Hook", "scenes": []}
        }
        self.store.set_agent_skill_campaign(self.agent_id, campaign)
        try:
            response = self.client.post(
                f"/api/agents/{self.agent_id}/skill-campaign/days/1/image",
                json={"pieceId": "static"},
            )
            self.assertEqual(response.status_code, 422)
            self.assertIn("reels", response.json()["detail"])
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )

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

    def _stream_frames(self, job_id: str, rows=None) -> list[tuple[str, dict]]:
        """Read the stream. `rows` scripts a job row per poll, so a run can be watched
        mid-flight without starting a worker; the final row repeats once exhausted."""
        real_get_job = self.store.get_job
        queue = list(rows or [])

        def scripted_get_job(_job_id):
            if not queue:
                return real_get_job(_job_id)
            return queue.pop(0) if len(queue) > 1 else queue[0]

        if rows:
            self.store.get_job = scripted_get_job
        try:
            response = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign/stream?jobId={job_id}")
        finally:
            self.store.get_job = real_get_job
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        # Without `no-transform` the Next dev server gzips this response and the browser
        # buffers every frame, so the page shows nothing while the week is being written.
        self.assertIn("no-transform", response.headers["cache-control"])
        frames, event = [], None
        for line in response.text.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event:
                frames.append((event, json.loads(line[6:])))
                event = None
        return frames

    def test_the_stream_replays_each_finished_piece_then_the_saved_plan(self):
        day = {"day": 1, "format": "static", "concept": "the Clark sale"}
        job_id = self.store.new_job("skill_campaign", None, None,
                                    {"agentId": self.agent_id, "refresh": True})
        rows = [
            # The route reads the row once to validate the request before streaming.
            {"kind": "skill_campaign", "status": "running",
             "request": {"agentId": self.agent_id},
             "result": {"stage": "outline", "progress": 0.2}},
            {"kind": "skill_campaign", "status": "running",
             "request": {"agentId": self.agent_id},
             "result": {"stage": "outline", "progress": 0.2}},
            {"kind": "skill_campaign", "status": "running",
             "request": {"agentId": self.agent_id},
             "result": {"stage": "days 1 of 7", "progress": 0.3,
                        "context": {"positioning": "two closings a mile apart"},
                        "outline": [{"day": 1, "format": "static"}],
                        "draftDays": [day]}},
            {"kind": "skill_campaign", "status": "running",
             "request": {"agentId": self.agent_id},
             "result": {"stage": "days 1 of 7", "progress": 0.3,
                        "draftDays": [{**day, "generatedMedia": [{"imageUrl": "/media/lead.png"}]}]}},
            {"kind": "skill_campaign", "status": "done",
             "request": {"agentId": self.agent_id},
             "result": {"stage": "Done", "progress": 0.95, "days": 7, "passed": True,
                        "saved": True, "media": {"status": "ready"}}},
        ]
        try:
            frames = self._stream_frames(job_id, rows)
        finally:
            self._drop_jobs()

        kinds = [kind for kind, _ in frames]
        self.assertEqual(kinds, ["stage", "stage", "context", "outline", "day", "day",
                                 "stage", "saved", "done"])
        by_kind = {kind: data for kind, data in frames}
        self.assertEqual(by_kind["context"]["context"]["positioning"],
                         "two closings a mile apart")
        self.assertEqual(by_kind["day"]["day"]["day"], 1)
        self.assertEqual(by_kind["day"]["day"]["generatedMedia"][0]["imageUrl"], "/media/lead.png")
        # `saved` reports the stored plan's size, not the draft's.
        self.assertEqual(by_kind["saved"]["days"], len(
            (self.store.get_agent(self.agent_id).get("skill_campaign") or {}).get("days") or []))
        self.assertTrue(by_kind["done"]["passed"])

    def test_a_failed_run_streams_its_report_and_then_stops(self):
        report = {"passed": False, "attempts": [{"attempt": 1, "failingDays": [2]}]}
        job_id = self.store.new_job("skill_campaign", None, None,
                                    {"agentId": self.agent_id, "refresh": True})
        try:
            self.store.update_job(job_id, "failed",
                                  result={"stage": "Quality gates", "report": report},
                                  error="campaign failed QA after 3 attempt(s)")
            frames = self._stream_frames(job_id)
        finally:
            self._drop_jobs()

        kinds = [kind for kind, _ in frames]
        self.assertEqual(kinds[-1], "failed")
        self.assertNotIn("saved", kinds)
        self.assertEqual(dict(frames)["failed"]["report"]["attempts"][0]["failingDays"], [2])

    def test_the_stream_rejects_a_job_from_another_agent(self):
        job_id = self.store.new_job("skill_campaign", None, None,
                                    {"agentId": "fixture-no-plan", "refresh": True})
        try:
            response = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign/stream?jobId={job_id}")
            self.assertEqual(response.status_code, 404)
            self.assertIn("detail", response.json())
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

    def test_zip_export_is_a_ready_to_use_campaign_kit(self):
        campaign = fixture_campaign(self.agent_id)
        asset = self.config.DATA_DIR / "skill-campaigns" / "fixture" / "static.png"
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(b"fixture-png")
        campaign["days"][0]["generatedMedia"] = [{
            "pieceId": "static", "imageUrl": "/media/skill-campaigns/fixture/static.png"
        }]
        self.store.set_agent_skill_campaign(self.agent_id, campaign)
        try:
            response = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign/export?format=zip"
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "application/zip")
            self.assertIn("seven-day-campaign", response.headers["content-disposition"])
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                names = set(archive.namelist())
                folder = "day-01-2026-12-22"
                self.assertIn("README.md", names)
                self.assertIn("calendar.csv", names)
                self.assertIn("campaign.html", names)
                self.assertIn("campaign.json", names)
                self.assertIn("ai-prompt-pack/manifest.csv", names)
                self.assertIn("ai-prompt-pack/day-01-static/day-01-static-prompt.txt", names)
                self.assertIn(f"{folder}/publish-brief.md", names)
                self.assertIn(f"{folder}/creative.md", names)
                self.assertIn(f"{folder}/captions/instagram.txt", names)
                self.assertIn(f"{folder}/assets/static.png", names)
                self.assertIn("email-sequences/01-past-clients/email-01.txt", names)
                caption = archive.read(f"{folder}/captions/instagram.txt").decode()
                self.assertEqual(
                    caption.strip(),
                    "2120 Clark closed at $895,000. <script>alert(1)</script>",
                )
                self.assertEqual(
                    archive.read(f"{folder}/assets/static.png"), b"fixture-png"
                )
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )

    def test_prompt_pack_separates_reel_prompts_voiceover_and_overlays(self):
        campaign = fixture_campaign(self.agent_id)
        day = campaign["days"][0]
        day["format"] = "reel"
        day["creative"] = {"reel": {
            "hook": "One market fact",
            "runtimeSeconds": 12,
            "assembly": "Cut on the beat.",
            "scenes": [{"at": "0-4", "spoken": "The voiceover line.",
                        "overlay": "Exact overlay", "visual": "Abstract skyline",
                        "videoPrompt": "Slow push toward an abstract desert skyline.",
                        "negative": "words, logos"}],
        }}
        day["media"] = [{"id": "d1-scene-1", "kind": "video", "aspect": "9:16",
                         "seconds": 12,
                         "prompt": "Slow push toward an abstract desert skyline."}]
        self.store.set_agent_skill_campaign(self.agent_id, campaign)
        try:
            response = self.client.get(
                f"/api/agents/{self.agent_id}/skill-campaign/export?format=prompts"
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn("ai-prompt-pack", response.headers["content-disposition"])
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                names = set(archive.namelist())
                prompt = "day-01-reel/day-01-scene-01-prompt.txt"
                self.assertIn("README.md", names)
                self.assertIn("manifest.csv", names)
                self.assertIn("manifest.json", names)
                self.assertIn(prompt, names)
                self.assertIn("day-01-reel/voiceover-script.txt", names)
                self.assertIn("day-01-reel/overlays.csv", names)
                self.assertIn("day-01-reel/assembly.txt", names)
                self.assertIn(
                    "Slow push toward an abstract desert skyline",
                    archive.read(prompt).decode(),
                )
                self.assertIn(
                    "approximately 4 seconds", archive.read(prompt).decode()
                )
                self.assertNotIn(
                    "approximately 12 seconds", archive.read(prompt).decode()
                )
                self.assertNotIn(
                    "Exact overlay", archive.read(prompt).decode()
                )
                self.assertIn(
                    "The voiceover line",
                    archive.read("day-01-reel/voiceover-script.txt").decode(),
                )
                self.assertIn(
                    "Exact overlay",
                    archive.read("day-01-reel/overlays.csv").decode(),
                )
        finally:
            self.store.set_agent_skill_campaign(
                self.agent_id, fixture_campaign(self.agent_id)
            )

    def test_export_rejects_an_unknown_format(self):
        response = self.client.get(
            f"/api/agents/{self.agent_id}/skill-campaign/export?format=pdf"
        )
        self.assertEqual(response.status_code, 422)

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
