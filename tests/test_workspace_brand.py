"""Tests for `/api/workspace/brand`: presence vocabulary, template copy, routes.

Standard-library unittest only, matching the rest of the repo. Run from the
repo root:

    .venv/bin/python -m unittest tests.test_workspace_brand -v

No test crosses the network. The one route that calls a text model is
exercised through `mock.patch` on `gateway.chat`, so nothing is billed and no
key is needed.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api import config, workspace_brand  # noqa: E402
from tests.test_workspace import _TempDB  # noqa: E402


class PresenceTests(unittest.TestCase):
    def test_three_states_are_distinct(self) -> None:
        # A handle with a note is the profile page's third shape: the account
        # was established but its count could not be read. Presence state is
        # about the source's answer, so `found` is correct there; the note rides
        # along untouched instead of being folded into an absence claim.
        rows = workspace_brand.presence_rows({
            "website": "https://example.test",
            "instagramHandle": None,
            "instagramFollowers": None,
            "tiktokHandle": "someone",
            "facebookUrl": None,
            "linkedinUrl": None,
            "activeAdCount": None,
            "failures": [{"source": "facebook", "reason": "timeout"}],
            "notes": {
                "instagram": "Not found",
                "tiktok": "Couldn't check",
                "linkedin": "Not confirmed — same-named accounts exist",
            },
        })
        by_key = {row["key"]: row for row in rows}
        self.assertEqual(by_key["website"]["status"], "found")
        self.assertEqual(by_key["instagram"]["status"], "absent")
        self.assertEqual(by_key["tiktok"]["status"], "found")
        self.assertEqual(by_key["tiktok"]["value"], "@someone")
        self.assertEqual(by_key["tiktok"]["note"], "Couldn't check")
        self.assertEqual(by_key["linkedin"]["status"], "ambiguous")
        self.assertEqual(by_key["facebook"]["status"], "unknown")
        self.assertEqual(by_key["facebook"]["note"], "Couldn't check")
        self.assertEqual(by_key["ads"]["status"], "unknown")

    def test_unchecked_is_not_absent(self) -> None:
        rows = workspace_brand.presence_rows(None)
        self.assertTrue(all(row["status"] == "unknown" for row in rows))
        self.assertTrue(all(row["value"] is None for row in rows))

    def test_zero_ads_is_checked(self) -> None:
        rows = workspace_brand.presence_rows({"activeAdCount": 0, "failures": [], "notes": {}})
        ads = next(row for row in rows if row["key"] == "ads")
        self.assertEqual(ads["status"], "found")
        self.assertEqual(ads["value"], "0 active ads")


class TemplateTests(unittest.TestCase):
    def _facts(self, **overrides) -> dict:
        facts = {
            "identity": {"name": "Jamie Example", "brokerage": "Example Realty",
                         "city": "Austin", "state": "TX"},
            "serviceArea": "Austin, Round Rock",
            "portfolio": {"matched": True, "counts": {"seller": None, "buyer": 12},
                          "recent_closure_count": 4, "cities": "Austin",
                          "sampleSize": 20},
            "presence": None,
            "brand": {"tagline": "Plain answers.", "tone": "warm", "direction": "",
                      "agentName": "", "brokerage": "", "name": "Kit"},
        }
        facts.update(overrides)
        return facts

    def test_template_never_reads_null_as_zero(self) -> None:
        copy = workspace_brand.template_copy(self._facts(), "live")
        self.assertIn("12 buyer-side", copy["bio"])
        self.assertNotIn("0 seller", copy["bio"])
        self.assertNotIn("seller-side", copy["bio"])

    def test_template_is_deterministic(self) -> None:
        first = workspace_brand.template_copy(self._facts(), "live")
        second = workspace_brand.template_copy(self._facts(), "live")
        self.assertEqual(first, second)

    def test_demo_template_is_labelled(self) -> None:
        copy = workspace_brand.template_copy(self._facts(), "demo")
        self.assertTrue(copy["bio"].startswith("Fictional demo agent."))
        self.assertEqual(copy["shortBio"], "Fictional demo profile.")

    def test_missing_facts_do_not_invent_a_market(self) -> None:
        copy = workspace_brand.template_copy(
            {"identity": None, "serviceArea": None, "portfolio": None,
             "presence": None, "brand": None}, "live")
        self.assertIn("this agent", copy["bio"])
        self.assertNotIn(" in and around ", copy["bio"])
        self.assertEqual(len(copy["posts"]), 3)


class RouterTests(_TempDB):
    def setUp(self) -> None:
        super().setUp()
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except ImportError as exc:  # pragma: no cover - httpx is a service dependency
            self.skipTest(f"TestClient unavailable: {exc}")
        app = FastAPI()
        app.include_router(workspace_brand.router)
        self.client = TestClient(app)

    def test_demo_generate_is_template_and_never_calls_gateway(self) -> None:
        with mock.patch.object(workspace_brand.gateway, "chat") as chat:
            response = self.client.post("/api/workspace/brand/generate",
                                        params={"mode": "demo"},
                                        json={"useAI": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["source"], "demo-template")
        self.assertIsNone(body["model"])
        chat.assert_not_called()

    def test_live_without_useAI_skips_the_model(self) -> None:
        with mock.patch.object(workspace_brand.gateway, "chat") as chat:
            response = self.client.post("/api/workspace/brand/generate",
                                        params={"mode": "live"}, json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["source"], "template")
        chat.assert_not_called()

    def test_useAI_parses_a_model_reply(self) -> None:
        reply = (
            '{"bio": "A grounded bio about the saved facts.", '
            '"shortBio": "Short line.", '
            '"posts": [{"channel": "instagram", "text": "Post one."}, '
            '{"channel": "linkedin", "text": "Post two."}, '
            '{"channel": "email", "text": "Falls back to instagram."}]}'
        )
        with mock.patch.object(workspace_brand.gateway, "chat", return_value=reply) as chat:
            response = self.client.post("/api/workspace/brand/generate",
                                        params={"mode": "live"}, json={"useAI": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["source"], "gateway")
        self.assertEqual(len(body["posts"]), 3)
        self.assertEqual(body["posts"][2]["channel"], "instagram")
        chat.assert_called_once()

    def test_gateway_failure_is_a_reported_502(self) -> None:
        with mock.patch.object(workspace_brand.gateway, "chat",
                               side_effect=workspace_brand.gateway.GatewayError("network down")):
            response = self.client.post("/api/workspace/brand/generate",
                                        params={"mode": "live"}, json={"useAI": True})
        self.assertEqual(response.status_code, 502)
        self.assertIn("network down", response.json()["detail"])

    def test_unknown_brand_kit_is_404(self) -> None:
        response = self.client.post("/api/workspace/brand/generate",
                                    params={"mode": "live"},
                                    json={"brandKitId": "missing-kit"})
        self.assertEqual(response.status_code, 404)

    def test_active_requires_a_saved_kit(self) -> None:
        from api import workspace_store as ws
        ws.save_record("live", "brandKits", {"id": "kit-a", "name": "A"})
        ws.save_record("live", "brandKits", {"id": "kit-b", "name": "B"})
        response = self.client.put("/api/workspace/brand/active",
                                   params={"mode": "live"}, json={"brandKitId": "kit-b"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(ws.get_state("live")["activeBrandKitId"], "kit-b")
        missing = self.client.put("/api/workspace/brand/active",
                                  params={"mode": "live"}, json={"brandKitId": "gone"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(ws.get_state("live")["activeBrandKitId"], "kit-b")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
