"""Tests for the seller presentation deck: shape, grounding, render, export.

Run from the repo root:

    .venv/bin/python -m unittest discover -s tests -p "test_workspace_presentations.py" -v

The storage lives in a temporary directory, so a run never touches `data/` and
never needs a credential: this module has no provider call at all.
"""

from __future__ import annotations

import os
import tempfile
import unittest

# Point storage at a throwaway directory BEFORE `api.config` is imported: the
# module resolves `DATA_DIR` and `DB_PATH` once, at import time.
_TMP = tempfile.mkdtemp(prefix="ams-presentations-")
os.environ["AMS_DATA_DIR"] = _TMP
os.environ["AMS_DB_PATH"] = os.path.join(_TMP, "app.db")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import workspace_demo  # noqa: E402
from api import workspace_presentations as wp  # noqa: E402
from api import workspace_store as ws  # noqa: E402


def _app() -> TestClient:
    app = FastAPI()
    app.include_router(wp.router)
    return TestClient(app)


class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ws.init_workspace()
        workspace_demo.seed_demo(force=True)
        cls.client = _app()

    # ------------------------------------------------------------- draft

    def test_draft_reads_facts_from_the_record(self) -> None:
        state = ws.get_state("demo")
        prop = state["properties"][0]
        res = self.client.post(f"/api/workspace/presentations/draft?mode=demo",
                               json={"propertyId": prop["id"]})
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        labels = dict(body["facts"])
        self.assertEqual(labels.get("Price"), f"${prop['price']:,}")
        self.assertEqual(labels.get("Bedrooms"), str(prop["beds"]))
        kinds = [s["kind"] for s in body["deck"]["slides"]]
        self.assertEqual(kinds[0], "cover")
        self.assertIn("facts", kinds)
        self.assertEqual(body["deck"]["propertyId"], prop["id"])

    def test_draft_without_a_property_is_a_422(self) -> None:
        res = self.client.post("/api/workspace/presentations/draft?mode=demo", json={})
        self.assertEqual(res.status_code, 422)
        self.assertIn("property", res.json()["detail"])

    def test_bad_mode_is_rejected(self) -> None:
        res = self.client.post("/api/workspace/presentations/draft?mode=nope", json={})
        self.assertEqual(res.status_code, 422)

    # ----------------------------------------------------------- preview

    def _deck(self, **overrides) -> dict:
        deck = {
            "title": "Test deck",
            "propertyId": "demo-prop-alder-grove",
            "slides": [
                {"id": "a", "kind": "cover", "headline": "Hello <script>x</script>", "body": "Body"},
                {"id": "b", "kind": "facts", "headline": "Numbers"},
            ],
        }
        deck.update(overrides)
        return deck

    def test_preview_escapes_user_text(self) -> None:
        res = self.client.post("/api/workspace/presentations/preview?mode=demo",
                               json={"deck": self._deck()})
        self.assertEqual(res.status_code, 200, res.text)
        html_text = res.json()["html"]
        self.assertNotIn("<script>", html_text)
        self.assertIn("&lt;script&gt;", html_text)
        self.assertIn("Content-Security-Policy", html_text)
        self.assertEqual(res.json()["slides"], 2)

    def test_hidden_slides_are_dropped(self) -> None:
        deck = self._deck()
        deck["slides"][1]["include"] = False
        res = self.client.post("/api/workspace/presentations/preview?mode=demo",
                               json={"deck": deck})
        self.assertEqual(res.json()["slides"], 1)

    def test_every_slide_hidden_is_refused(self) -> None:
        deck = self._deck()
        for slide in deck["slides"]:
            slide["include"] = False
        res = self.client.post("/api/workspace/presentations/preview?mode=demo",
                               json={"deck": deck})
        self.assertEqual(res.status_code, 422)

    def test_unknown_slide_kind_is_refused(self) -> None:
        deck = self._deck()
        deck["slides"][0]["kind"] = "script"
        res = self.client.post("/api/workspace/presentations/preview?mode=demo",
                               json={"deck": deck})
        self.assertEqual(res.status_code, 422)

    def test_missing_facts_are_omitted_not_zeroed(self) -> None:
        prop = ws.get_record("demo", "properties", "demo-prop-hillcrest")
        stripped = {**prop, "price": None, "beds": None, "baths": None, "sqft": None}
        ws.save_record("demo", "properties", stripped)
        try:
            res = self.client.post("/api/workspace/presentations/draft?mode=demo",
                                   json={"propertyId": "demo-prop-hillcrest"})
            labels = [label for label, _ in res.json()["facts"]]
            self.assertNotIn("Price", labels)
            self.assertNotIn("Bedrooms", labels)
            self.assertIn("Status", labels)
            deck = res.json()["deck"]
            html_text = self.client.post(
                "/api/workspace/presentations/preview?mode=demo", json={"deck": deck}
            ).json()["html"]
            self.assertNotIn("$0", html_text)
        finally:
            ws.save_record("demo", "properties", prop)

    # ------------------------------------------------------------- claims

    def test_performance_claims_are_flagged(self) -> None:
        deck = wp.normalize_deck({
            "title": "x",
            "slides": [{"id": "a", "kind": "text",
                        "headline": "Guaranteed 12% more, sold fast"}],
        })
        issues = wp.scan_deck(deck)
        terms = " ".join(item["term"] for item in issues)
        self.assertIn("Guaranteed", terms)
        self.assertIn("12%", terms)
        self.assertIn("sold fast", terms.lower())

    def test_fair_housing_language_is_flagged(self) -> None:
        deck = wp.normalize_deck({
            "slides": [{"id": "a", "kind": "text", "body": "A safe, desirable family home."}],
        })
        issues = wp.scan_deck(deck)
        self.assertTrue(any("fair-housing" in item["message"] for item in issues))

    def test_factual_copy_is_not_flagged(self) -> None:
        # Juniper Row has no campaign, so the draft holds only record facts.
        deck = self.client.post("/api/workspace/presentations/draft?mode=demo",
                                json={"propertyId": "demo-prop-juniper-row"}).json()["deck"]
        self.assertEqual(wp.scan_deck(wp.normalize_deck(deck)), [])

    def test_seed_campaign_copy_has_no_flagged_claims(self) -> None:
        # Integration corrected the seed's audience-coded and unsupported copy.
        # Keep the actual demo brief covered alongside the explicit scan fixtures.
        deck = self.client.post("/api/workspace/presentations/draft?mode=demo",
                                json={"propertyId": "demo-prop-alder-grove"}).json()["deck"]
        self.assertEqual(wp.scan_deck(wp.normalize_deck(deck)), [])

    # ------------------------------------------------------------ export

    def _save_asset(self, deck: dict) -> str:
        asset = {
            "id": "demo-asset-presentation-test",
            "name": "Seller deck",
            "kind": "presentation",
            "status": "draft",
            "metadata": {"deck": deck, "template": "win-the-listing"},
            "content": "",
        }
        saved = ws.save_record("demo", "assets", asset)
        return saved["id"]

    def test_download_embeds_local_media_and_sets_headers(self) -> None:
        draft = self.client.post("/api/workspace/presentations/draft?mode=demo",
                                 json={"propertyId": "demo-prop-alder-grove"}).json()["deck"]
        asset_id = self._save_asset(draft)
        res = self.client.get(
            f"/api/workspace/presentations/{asset_id}?mode=demo&download=true")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("attachment;", res.headers["content-disposition"])
        self.assertIn("data:image/png;base64,", res.text)
        self.assertIn("@media print", res.text)
        # A downloaded deck carries no script and embeds no remote stylesheet.
        self.assertNotIn("<script", res.text)
        self.assertNotIn("<link rel=\"stylesheet\"", res.text)

    def test_missing_asset_is_a_404(self) -> None:
        res = self.client.get("/api/workspace/presentations/nope?mode=demo")
        self.assertEqual(res.status_code, 404)

    def test_non_presentation_asset_is_a_404(self) -> None:
        res = self.client.get("/api/workspace/presentations/demo-asset-flyer-alder?mode=demo")
        self.assertEqual(res.status_code, 404)

    def test_saved_asset_is_what_is_rendered(self) -> None:
        deck = self._deck(title="Edited title")
        asset_id = self._save_asset(deck)
        ws.patch_record("demo", "assets", asset_id,
                        {"metadata": {"deck": {**deck, "title": "Renamed after editing"}}})
        res = self.client.get(f"/api/workspace/presentations/{asset_id}?mode=demo")
        self.assertIn("Renamed after editing", res.text)

    def test_demo_deck_labels_illustrative_content(self) -> None:
        draft = self.client.post("/api/workspace/presentations/draft?mode=demo",
                                 json={"propertyId": "demo-prop-alder-grove"}).json()["deck"]
        html_text = self.client.post("/api/workspace/presentations/preview?mode=demo",
                                     json={"deck": draft}).json()["html"]
        self.assertIn("Illustrative demo content", html_text)
        self.assertIn("not a photograph of a real home", html_text)


if __name__ == "__main__":
    unittest.main()
