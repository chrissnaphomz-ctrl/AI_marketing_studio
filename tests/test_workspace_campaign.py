"""Tests for the campaign engine, its HTTP routes, exports and Snappy.

Standard-library `unittest` only, matching the foundation's test module. Runs
offline: the AI path is never enabled here (`useAI` is refused in demo mode and
the gateway is patched in the one test that exercises a live-mode attempt), and
no remote URL is fetched by the renderer or the exporter.

    .venv/bin/python -m unittest tests.test_workspace_campaign -v
"""

from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api import config, store  # noqa: E402
from api import workspace_campaign as routes  # noqa: E402
from api import workspace_campaign_build as build  # noqa: E402
from api import workspace_campaign_engine as engine  # noqa: E402
from api import workspace_campaign_render as render  # noqa: E402
from api import workspace_store as ws  # noqa: E402


class _TempDB(unittest.TestCase):
    """A fresh data dir, schema and demo seed for every test."""

    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="ws-camp-"))
        self._data = self._tmp / "data"
        self._data.mkdir(parents=True, exist_ok=True)
        self._saved = (config.DATA_DIR, config.DB_PATH, config.LISTINGS_DIR)
        config.DATA_DIR = self._data
        config.DB_PATH = self._data / "app.db"
        config.LISTINGS_DIR = self._data / "listings"
        ws.init_workspace(force=True)
        # `jobs` belongs to the legacy schema; the router starts real jobs, so the
        # table has to exist in the temporary database too.
        store.init()
        self.state = ws.seed_demo()

    def tearDown(self) -> None:
        config.DATA_DIR, config.DB_PATH, config.LISTINGS_DIR = self._saved
        shutil.rmtree(self._tmp, ignore_errors=True)

    # helpers -------------------------------------------------------------

    def campaign(self) -> dict:
        return dict(self.state["campaigns"][0])

    def property(self, campaign: dict | None = None) -> dict:
        campaign = campaign or self.campaign()
        return next(p for p in self.state["properties"]
                    if p["id"] == campaign["propertyId"])

    def brand(self) -> dict:
        return self.state["brandKits"][0]


# --------------------------------------------------------------------------- #
# engine
# --------------------------------------------------------------------------- #

class ChannelTests(_TempDB):
    def test_aliases(self) -> None:
        self.assertEqual(engine.canonical_channel("IG"), "instagram")
        self.assertEqual(engine.canonical_channel("Stories"), "story")
        self.assertEqual(engine.canonical_channel("flyer"), "print")
        self.assertIsNone(engine.canonical_channel("billboard"))

    def test_facts_absent_stays_absent(self) -> None:
        facts = engine.facts_from({"address": "1 A St", "price": None, "beds": 3})
        self.assertIsNone(facts.price)
        self.assertEqual(facts.beds, 3.0)
        self.assertEqual(engine.money(facts.price), "")
        self.assertEqual(engine.money(0), "$0")


class ValidateTests(_TempDB):
    def test_demo_campaign_is_valid(self) -> None:
        issues = engine.validate_campaign(self.campaign(), self.state)
        self.assertFalse(engine.has_errors(issues), issues)

    def test_missing_property_is_an_error(self) -> None:
        campaign = {**self.campaign(), "propertyId": None}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertTrue(engine.has_errors(issues))
        self.assertIn("propertyId", {i["field"] for i in issues if i["level"] == "error"})

    def test_unknown_property_is_an_error(self) -> None:
        campaign = {**self.campaign(), "propertyId": "nope"}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertTrue(any(i["level"] == "error" and i["field"] == "propertyId"
                            for i in issues))

    def test_duration_bounds(self) -> None:
        for bad in (0, 400, "14"):
            issues = engine.validate_campaign({**self.campaign(), "duration": bad}, self.state)
            self.assertTrue(any(i["level"] == "error" and i["field"] == "duration"
                                for i in issues), bad)

    def test_unsupported_channel_is_a_warning(self) -> None:
        campaign = {**self.campaign(), "channels": ["instagram", "billboard"]}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertFalse(engine.has_errors(issues))
        self.assertTrue(any(i["field"] == "channels" and "billboard" in i["message"]
                            for i in issues))

    def test_unproduceable_channels_are_an_error(self) -> None:
        campaign = {**self.campaign(), "channels": ["billboard"]}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertTrue(engine.has_errors(issues))

    def test_guarantee_language_is_flagged(self) -> None:
        campaign = {**self.campaign(), "objective": "Guarantee a sale this week."}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertTrue(any(i["field"] == "objective" for i in issues))

    def test_fair_housing_screen_flags_agent_words(self) -> None:
        campaign = {**self.campaign(),
                    "cta": "Perfect for young families"}
        issues = engine.validate_campaign(campaign, self.state)
        self.assertTrue(any(i["field"] == "cta" for i in issues))


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #

class RenderTests(_TempDB):
    def test_every_template_produces_a_document_and_svg(self) -> None:
        campaign = {**self.campaign(),
                    "channels": ["instagram", "facebook", "linkedin", "story",
                                 "carousel", "email", "print", "website",
                                 "presentation"]}
        prop, brand = self.property(campaign), self.brand()
        for channel in campaign["channels"]:
            asset = build.asset_for("demo", campaign, prop, brand, channel)
            self.assertEqual(asset["status"], "ready", channel)
            self.assertTrue(asset["url"].endswith(".html"), channel)
            self.assertTrue(asset["thumbnailUrl"].endswith(".svg"), channel)
            document = self._read(asset["url"])
            self.assertTrue(document.startswith("<!doctype html>"), channel)
            self.assertIn("Content-Security-Policy", document, channel)
            self.assertIn("default-src 'none'", document, channel)
            svg = self._read(asset["thumbnailUrl"])
            self.assertTrue(svg.startswith("<svg"), channel)

    def test_documents_reference_no_remote_assets(self) -> None:
        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        for channel in ("instagram", "email", "print", "website"):
            asset = build.asset_for("demo", campaign, prop, brand, channel)
            document = self._read(asset["url"])
            # The CSP meta tag is the only place "http" may appear.
            body = document.split("<body>", 1)[1]
            self.assertNotIn("http://", body, channel)
            self.assertNotIn("https://", body, channel)
            self.assertNotIn("<script", document, channel)

    def test_photos_are_embedded_when_present(self) -> None:
        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        self.assertTrue(prop["photos"])
        asset = build.asset_for("demo", campaign, prop, brand, "instagram")
        self.assertIn("data:image/", self._read(asset["url"]))

    def test_absent_facts_are_not_printed_as_zero(self) -> None:
        prop = {**self.property(), "price": None, "beds": None, "baths": None,
                "sqft": None, "photos": []}
        campaign = {**self.campaign(), "brief": {"message": "", "headline": "",
                                                 "sellingPoints": [], "concept": "",
                                                 "schedule": [], "requirements": []}}
        asset = build.asset_for("demo", campaign, prop, self.brand(), "instagram")
        document = self._read(asset["url"])
        self.assertNotIn("$0", document)
        self.assertNotIn("0 bed", document)
        self.assertIn("No photo saved", document)

    def test_spain_render_uses_spanish_labels(self) -> None:
        # An empty brief is what the demo would fill; the agent's own words are
        # never translated, so this checks the generated part only.
        campaign = {**self.campaign(), "language": "es", "cta": "",
                    "brief": {"message": "", "headline": "", "sellingPoints": [],
                              "concept": "", "schedule": [], "requirements": []}}
        asset = build.asset_for("demo", campaign, self.property(), self.brand(), "instagram")
        content = asset["content"]
        self.assertIn("recámaras", content)
        self.assertIn("Agenda", content)

    def test_svg_escapes_the_headline(self) -> None:
        copy = {"headline": "<script>alert(1)</script>", "specs": "", "price": "",
                "cta": "Go", "language": "en"}
        svg = render.svg_thumb("instagram", copy, engine.brand_from(self.brand()), "demo")
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)

    def _read(self, url: str) -> str:
        path = config.DATA_DIR / url[len("/media/"):]
        return path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# rebrand
# --------------------------------------------------------------------------- #

class RebrandTests(_TempDB):
    def test_rebrand_updates_untouched_template_assets(self) -> None:
        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        asset = build.asset_for("demo", campaign, prop, brand, "instagram")
        ws.save_record("demo", "assets", asset)

        other = {**self.brand(), "id": "kit-two", "name": "Second",
                 "primary": "#111111", "secondary": "#fafafa", "accent": "#ffaa00"}
        ws.save_record("demo", "brandKits", other)
        rebuilt = build.rebrand_plan(campaign, {prop["id"]: prop}, other, [asset], "demo")
        self.assertEqual([a["id"] for a in rebuilt["updated"]], [asset["id"]])
        self.assertIn(other["primary"],
                      json.dumps(rebuilt["updated"][0]["metadata"]["brandSnapshot"]).lower())

    def test_edited_asset_is_stale_not_overwritten(self) -> None:
        campaign = self.campaign()
        prop = self.property(campaign)
        asset = build.asset_for("demo", campaign, prop, self.brand(), "instagram")
        edited = {**asset, "content": "An agent's own words, edited by hand."}
        other = {**self.brand(), "id": "kit-two", "primary": "#000000"}
        rebuilt = build.rebrand_plan(campaign, {prop["id"]: prop}, other, [edited], "demo")
        self.assertEqual(rebuilt["updated"], [])
        self.assertEqual(rebuilt["stale"], [asset["id"]])

    def test_ai_asset_is_stale_not_overwritten(self) -> None:
        campaign = self.campaign()
        prop = self.property(campaign)
        asset = build.asset_for("demo", campaign, prop, self.brand(), "instagram",
                               ai_copy={"headline": "AI headline"})
        self.assertEqual(asset["metadata"]["generator"], "ai")
        other = {**self.brand(), "id": "kit-two", "primary": "#000000"}
        rebuilt = build.rebrand_plan(campaign, {prop["id"]: prop}, other, [asset], "demo")
        self.assertEqual(rebuilt["stale"], [asset["id"]])


# --------------------------------------------------------------------------- #
# export
# --------------------------------------------------------------------------- #

class ExportTests(_TempDB):
    def test_export_contains_documents_and_manifest(self) -> None:
        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        assets = [ws.save_record("demo", "assets",
                                 build.asset_for("demo", campaign, prop, brand, channel))
                  for channel in ("instagram", "email", "print")]
        blob, name = build.export_zip("demo", campaign, assets)
        self.assertTrue(name.endswith("-demo.zip"))
        archive = zipfile.ZipFile(io.BytesIO(blob))
        names = archive.namelist()
        self.assertIn("manifest.json", names)
        self.assertIn("README.txt", names)
        self.assertTrue(any(n.startswith("documents/") and n.endswith(".html") for n in names))
        self.assertTrue(any(n.startswith("artwork/") and n.endswith(".svg") for n in names))
        self.assertTrue(any(n.startswith("copy/") for n in names))
        manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["mode"], "demo")
        self.assertFalse(manifest["published"])
        readme = archive.read("README.txt").decode()
        self.assertIn("Nothing here has been published", readme)
        self.assertIn("Fictional demo content", readme)

    def test_export_embeds_images_as_data_uris(self) -> None:
        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        asset = ws.save_record("demo", "assets",
                               build.asset_for("demo", campaign, prop, brand, "instagram"))
        blob, _name = build.export_zip("demo", campaign, [asset])
        archive = zipfile.ZipFile(io.BytesIO(blob))
        document = next(archive.read(n).decode() for n in archive.namelist()
                        if n.endswith(".html"))
        self.assertIn("data:image/", document)
        self.assertNotIn('src="/media/', document)


# --------------------------------------------------------------------------- #
# HTTP routes
# --------------------------------------------------------------------------- #

class RouteTests(_TempDB):
    def setUp(self) -> None:
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(routes.router)
        # Jobs polling lives on the legacy app; mount the one route here so the
        # test exercises the real shape the UI reads.
        app.get("/api/jobs/{job_id}")(store_get_job)
        self.client = TestClient(app)

    def _generate(self, campaign: dict, **body) -> dict:
        response = self.client.post(
            f"/api/workspace/campaigns/generate?mode=demo",
            json={"campaignId": campaign["id"], **body})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _wait(self, job_id: str) -> dict:
        for _ in range(200):
            payload = self.client.get(f"/api/jobs/{job_id}").json()
            if payload["status"] in ("done", "failed"):
                return payload
            import time

            time.sleep(0.02)
        self.fail("the generation job never finished")

    def test_generate_then_preview(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self.assertFalse(start["aiEnabled"])
        job = self._wait(start["jobId"])
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["result"]["status"], "ready")

        preview = self.client.get(
            f"/api/workspace/campaigns/{campaign['id']}/preview?mode=demo").json()
        generated = [a for a in preview["assets"]
                     if (a.get("metadata") or {}).get("engine") == build.ENGINE]
        self.assertGreaterEqual(len(generated), 3)
        self.assertTrue(all(a["status"] == "ready" for a in generated))
        stored = ws.get_record("demo", "campaigns", campaign["id"])
        self.assertEqual(stored["status"], "ready")
        # The seed's own library assets stay attached; the generated ones are added.
        for asset in generated:
            self.assertIn(asset["id"], stored["assetIds"])
        self.assertIn("demo-asset-flyer-alder", stored["assetIds"])

    def test_generate_refuses_a_blocked_campaign(self) -> None:
        # The store accepts a campaign with no property; generation cannot.
        campaign = ws.save_record("demo", "campaigns",
                                  {**self.campaign(), "propertyId": None})
        response = self.client.post(
            "/api/workspace/campaigns/generate?mode=demo",
            json={"campaignId": campaign["id"]})
        self.assertEqual(response.status_code, 422)
        self.assertIn("property", response.json()["detail"].lower())

    def test_use_ai_is_refused_in_demo(self) -> None:
        campaign = self.campaign()
        with mock.patch("api.gateway.chat") as chat, \
                mock.patch("api.gateway.audit_copy") as audit:
            start = self._generate(campaign, useAI=True)
            self._wait(start["jobId"])
            chat.assert_not_called()
            audit.assert_not_called()
        self.assertFalse(start["aiEnabled"])
        self.assertIn("deterministic", start["aiNotice"])
        for asset in ws.list_records("demo", "assets"):
            if asset.get("campaignId") == campaign["id"] \
                    and (asset.get("metadata") or {}).get("engine") == build.ENGINE:
                self.assertEqual(asset["metadata"]["generator"], "template")

    def test_retry_rebuilds_only_one_asset(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self._wait(start["jobId"])
        assets = [a for a in ws.list_records("demo", "assets")
                  if a.get("campaignId") == campaign["id"]
                  and (a.get("metadata") or {}).get("engine") == build.ENGINE]
        target = assets[0]
        before = {a["id"]: a["version"] for a in assets}
        response = self.client.post(
            f"/api/workspace/campaigns/{campaign['id']}/assets/{target['id']}"
            "/retry?mode=demo")
        self.assertEqual(response.status_code, 200, response.text)
        self._wait(response.json()["jobId"])
        after = {a["id"]: a["version"] for a in ws.list_records("demo", "assets")
                 if a.get("campaignId") == campaign["id"]
                 and (a.get("metadata") or {}).get("engine") == build.ENGINE}
        self.assertEqual(after[target["id"]], before[target["id"]] + 1)
        for asset_id, version in before.items():
            if asset_id != target["id"]:
                self.assertEqual(after[asset_id], version, asset_id)

    def test_rebrand_endpoint_marks_edits_stale(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self._wait(start["jobId"])
        assets = [a for a in ws.list_records("demo", "assets")
                  if a.get("campaignId") == campaign["id"]
                  and (a.get("metadata") or {}).get("engine") == build.ENGINE]
        edited = assets[0]
        ws.patch_record("demo", "assets", edited["id"],
                        {"content": "Hand-written caption."})
        other = {**self.brand(), "id": "kit-two", "primary": "#101010"}
        ws.save_record("demo", "brandKits", other)
        response = self.client.post(
            f"/api/workspace/campaigns/{campaign['id']}/rebrand?mode=demo",
            json={"brandKitId": "kit-two"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn(edited["id"], body["stale"])
        self.assertTrue(body["updated"])
        kept = ws.get_record("demo", "assets", edited["id"])
        self.assertEqual(kept["content"], "Hand-written caption.")
        self.assertEqual(kept["status"], "stale")

    def test_export_route(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self._wait(start["jobId"])
        response = self.client.get(
            f"/api/workspace/campaigns/{campaign['id']}/export?mode=demo")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/zip")
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertIn("manifest.json", archive.namelist())

    def test_export_before_generation_is_a_clear_refusal(self) -> None:
        campaign = ws.save_record("demo", "campaigns",
                                  {**self.campaign(), "id": "empty-hand",
                                   "assetIds": []})
        response = self.client.get(
            f"/api/workspace/campaigns/{campaign['id']}/export?mode=demo")
        self.assertEqual(response.status_code, 409)
        self.assertIn("no finished assets", response.json()["detail"])

    def test_validate_route(self) -> None:
        response = self.client.post("/api/workspace/campaigns/validate?mode=demo",
                                    json={**self.campaign(), "duration": 0})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["ok"])

    def test_document_route_serves_html(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self._wait(start["jobId"])
        asset = next(a for a in ws.list_records("demo", "assets")
                     if a.get("campaignId") == campaign["id"]
                     and (a.get("metadata") or {}).get("engine") == build.ENGINE)
        response = self.client.get(
            f"/api/workspace/campaigns/{campaign['id']}/assets/{asset['id']}"
            "/document?mode=demo")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])

    def test_generation_never_touches_live(self) -> None:
        campaign = self.campaign()
        start = self._generate(campaign)
        self._wait(start["jobId"])
        self.assertEqual(ws.list_records("live", "assets"), [])
        self.assertEqual(ws.list_records("live", "campaigns"), [])


# --------------------------------------------------------------------------- #
# assistant
# --------------------------------------------------------------------------- #

class AssistantTests(_TempDB):
    def setUp(self) -> None:
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(routes.router)
        self.client = TestClient(app)

    def _ask(self, message: str, **body) -> dict:
        response = self.client.post("/api/workspace/assistant?mode=demo",
                                    json={"message": message, **body})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_grounded_fallback_names_real_counts(self) -> None:
        reply = self._ask("hello there")
        self.assertEqual(reply["engine"], "deterministic")
        self.assertIn(f"{len(self.state['properties'])} properties", reply["message"])
        for action in reply["actions"]:
            self.assertIn(action["type"], routes.ACTION_TYPES)

    def test_create_campaign_creates_a_real_record(self) -> None:
        before = len(ws.list_records("demo", "campaigns"))
        reply = self._ask("Create a new campaign for the Alder Grove house on instagram")
        self.assertEqual(len(ws.list_records("demo", "campaigns")), before + 1)
        created = reply["created"]["campaigns"][0]
        record = ws.get_record("demo", "campaigns", created)
        self.assertIsNotNone(record)
        self.assertEqual(record["status"], "draft")
        generate = next(a for a in reply["actions"] if a["type"] == "generate_campaign")
        self.assertTrue(generate["confirm"])

    def test_caption_draft_is_saved_and_screened(self) -> None:
        reply = self._ask("Draft a caption for the Juniper Row listing")
        self.assertTrue(reply["assets"])
        asset = ws.get_record("demo", "assets", reply["assets"][0]["id"])
        self.assertEqual(asset["kind"], "copy")
        self.assertEqual(asset["metadata"]["generator"], "template")
        self.assertIn("screening", asset["metadata"])

    def test_schedule_makes_a_draft_event_only(self) -> None:
        before = len(ws.list_records("demo", "events"))
        reply = self._ask("Put this on the calendar")
        self.assertEqual(len(ws.list_records("demo", "events")), before + 1)
        event = ws.get_record("demo", "events", reply["created"]["events"][0])
        self.assertEqual(event["status"], "draft")
        self.assertIn("Nothing is published", event["caption"])

    def test_facts_answer_omits_unknown_fields(self) -> None:
        prop = self.property()
        clean = {**prop, "price": None}
        ws.save_record("demo", "properties", clean)
        reply = self._ask("What facts are saved about Alder Grove Lane?")
        self.assertNotIn("$", reply["message"].split("Not recorded")[0])
        self.assertIn("list price", reply["message"])

    def test_demo_ignores_use_ai(self) -> None:
        with mock.patch("api.gateway.chat") as chat:
            reply = self._ask("Draft a caption", useAI=True)
            chat.assert_not_called()
        self.assertEqual(reply["engine"], "deterministic")
        self.assertIn("Demo mode", reply["aiNotice"])

    def test_actions_route_executes_cheap_actions_only(self) -> None:
        prop = self.property()
        response = self.client.post(
            "/api/workspace/assistant/actions?mode=demo",
            json={"type": "generate_campaign", "payload": {"campaignId": "x"}})
        self.assertEqual(response.status_code, 422)
        self.assertIn("confirmation", response.json()["detail"])

        response = self.client.post(
            "/api/workspace/assistant/actions?mode=demo",
            json={"type": "create_campaign", "payload": {"propertyId": prop["id"]}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["collection"], "campaigns")

    def test_actions_route_rejects_an_unknown_property(self) -> None:
        response = self.client.post(
            "/api/workspace/assistant/actions?mode=demo",
            json={"type": "draft_caption", "payload": {"propertyId": "nope"}})
        self.assertEqual(response.status_code, 422)

    def test_ai_path_is_filtered_by_the_allowlist(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(routes.router)
        client = TestClient(app)
        # The campaign the model may reference has to exist in `live`, which is
        # where an AI reply is allowed at all.
        live_campaign = ws.save_record("live", "campaigns", self.campaign())
        hostile = json.dumps({
            "message": "Here is a plan.",
            "actions": [
                {"type": "run_script", "label": "Run arbitrary code", "payload": {}},
                {"type": "open_tool", "label": "Open", "payload": {"tool": "/etc/passwd"}},
                {"type": "open_asset", "label": "Ghost",
                 "payload": {"assetId": "does-not-exist"}},
                {"type": "generate_campaign", "label": "Generate",
                 "payload": {"campaignId": live_campaign["id"]}},
                {"type": "open_tool", "label": "Campaigns",
                 "payload": {"tool": "campaign"}},
            ],
        })
        with mock.patch("api.gateway.chat", return_value=hostile):
            response = client.post("/api/workspace/assistant?mode=live",
                                   json={"message": "plan my launch", "useAI": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["engine"], "ai")
        types = [a["type"] for a in body["actions"]]
        self.assertNotIn("run_script", types)
        self.assertNotIn("open_asset", types)
        self.assertIn("open_tool", types)
        generate = next(a for a in body["actions"] if a["type"] == "generate_campaign")
        self.assertTrue(generate["confirm"])

    def test_ai_failure_falls_back_to_the_grounded_reply(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.include_router(routes.router)
        client = TestClient(app)
        with mock.patch("api.gateway.chat", side_effect=RuntimeError("gateway down")):
            response = client.post("/api/workspace/assistant?mode=live",
                                   json={"message": "hello", "useAI": True})
        body = response.json()
        self.assertEqual(body["engine"], "deterministic")
        self.assertIn("did not return a usable answer", body["aiNotice"])


# --------------------------------------------------------------------------- #
# AI path (network patched; no call leaves the machine)
# --------------------------------------------------------------------------- #

class AiCopyTests(_TempDB):
    def test_enhance_applies_only_audited_edits(self) -> None:
        from api import workspace_campaign_ai as ai

        campaign = self.campaign()
        prop, brand = self.property(campaign), self.brand()
        facts = engine.facts_from(prop)
        copy = engine.plan_copy(campaign, facts, engine.brand_from(brand))
        draft = json.dumps({
            "headline": "A family-friendly home",
            "message": "Room for everyone.",
            "sellingPoints": ["Screened porch"],
            "captions": {"instagram": "A family-friendly home with a screened porch."},
        })
        audit = json.dumps({"edits": [{
            "original": "family-friendly", "replacement": "welcoming",
            "category": "familial status", "reason": "Implies a household type."}]})

        calls = {"n": 0}

        def fake_chat(messages, **kwargs):
            calls["n"] += 1
            return draft if calls["n"] == 1 else audit

        with mock.patch("api.gateway.chat", side_effect=fake_chat):
            result = ai.enhance(campaign, copy, {
                "address": facts.address, "city": facts.city, "state": facts.state,
                "price": facts.price, "beds": facts.beds, "baths": facts.baths,
                "sqft": facts.sqft, "description": facts.description,
                "features": facts.features, "photos": facts.photo_urls,
                "openHouse": facts.open_house, "status": facts.status,
            }, ["instagram"])
        self.assertEqual(calls["n"], 2)
        self.assertNotIn("family-friendly", result["copy"]["headline"])
        self.assertIn("welcoming", result["copy"]["headline"])
        self.assertIn("welcoming", result["copy"]["captions"]["instagram"])
        self.assertEqual(result["auditApplied"], 1)

    def test_unusable_reply_raises(self) -> None:
        from api import workspace_campaign_ai as ai

        campaign = self.campaign()
        prop = self.property(campaign)
        facts = engine.facts_from(prop)
        copy = engine.plan_copy(campaign, facts, engine.brand_from(self.brand()))
        with mock.patch("api.gateway.chat", return_value="not json at all"):
            with self.assertRaises(ValueError):
                ai.draft(campaign, copy, {
                    "address": facts.address, "city": facts.city,
                    "price": facts.price, "beds": facts.beds, "baths": facts.baths,
                    "sqft": facts.sqft, "description": facts.description,
                    "features": facts.features, "photos": facts.photo_urls,
                    "openHouse": facts.open_house, "status": facts.status,
                }, ["instagram"])


# --------------------------------------------------------------------------- #
# helpers mounted on the test app
# --------------------------------------------------------------------------- #

def store_get_job(job_id: str) -> dict:
    record = store.get_job(job_id)
    if not record:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="job not found")
    return {
        "id": record["id"], "kind": record["kind"], "status": record["status"],
        "photoId": record.get("photo_id"), "error": record.get("error"),
        "result": record.get("result"), "createdAt": record["created_at"],
        "updatedAt": record["updated_at"],
    }


if __name__ == "__main__":
    unittest.main()
