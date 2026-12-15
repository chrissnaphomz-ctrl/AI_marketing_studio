"""Deterministic tests for the property/content/site tools.

Run from the repo root:

    .venv/bin/python -m unittest tests.test_workspace_content -v

No network call is made: the AI endpoint is exercised only through its refusal
paths, and the templates, fact audit, photo intake and renderer are pure
functions over a fixed record.
"""

from __future__ import annotations

import datetime as dt
import io
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# Point the store and the upload directory at a throwaway tree before anything
# imports api.config, which resolves DATA_DIR/DB_PATH once at import time.
_TMP = tempfile.mkdtemp(prefix="ams-content-test-")
os.environ.setdefault("AMS_DATA_DIR", _TMP)
os.environ.setdefault("AMS_DB_PATH", os.path.join(_TMP, "app.db"))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from api import config, store  # noqa: E402
from api.workspace_content import router  # noqa: E402
from api.workspace_content_copy import (  # noqa: E402
    analyze_facts,
    coerce_property,
    screen_text,
    template_body,
    validate_announcement,
)
from api.workspace_content_sites import render_site  # noqa: E402

TODAY = dt.date(2026, 12, 15)

PROPERTY = {
    "id": "demo-1",
    "listingId": None,
    "address": "742 Evergreen Terrace",
    "city": "Springfield",
    "state": "CA",
    "price": 749000,
    "beds": 3,
    "baths": 2,
    "sqft": 1850,
    "status": "active",
    "description": "A bright single-storey home with a covered patio. The kitchen was updated.",
    "features": ["Covered patio", "Updated kitchen"],
    "photos": [],
    "openHouse": "2026-12-20T13:00",
    "isDemo": True,
}

BRAND = {
    "name": "Demo brand",
    "primary": "#1f3d33",
    "secondary": "#c9b48f",
    "accent": "#316650",
    "headingFont": "Georgia, serif",
    "bodyFont": "system-ui",
    "tagline": "Homes in Springfield",
    "agentName": "Jane Doe",
    "brokerage": "Doe Realty",
    "email": "jane@example.com",
    "phone": "(512) 555-0142",
}


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    store.init()
    return TestClient(app)


class FactTests(unittest.TestCase):
    def test_computed_price_per_sqft_is_labelled_as_computed(self):
        facts = analyze_facts(coerce_property(PROPERTY), today=TODAY)
        computed = [item for item in facts["verified"] if item["label"] == "Price per square foot"]
        self.assertEqual(len(computed), 1)
        self.assertEqual(computed[0]["source"], "computed here")
        self.assertIn("Not an MLS figure", computed[0]["note"])

    def test_missing_fields_are_missing_not_zero(self):
        sparse = coerce_property({"id": "p", "address": "1 Main St"})
        self.assertIsNone(sparse["beds"])
        self.assertIsNone(sparse["price"])
        facts = analyze_facts(sparse, today=TODAY)
        fields = {item["field"] for item in facts["missing"]}
        self.assertIn("price", fields)
        self.assertIn("sqft", fields)
        self.assertIn("photos", fields)
        self.assertFalse(facts["hasCopyFacts"])

    def test_text_numbers_are_coerced_but_garbage_is_not(self):
        prop = coerce_property({"id": "p", "price": "$749,000", "sqft": "abc", "beds": 0})
        self.assertEqual(prop["price"], 749000)
        self.assertIsNone(prop["sqft"])
        self.assertEqual(prop["beds"], 0)

    def test_comparison_needs_three_saved_listings_and_says_so(self):
        portfolio = [
            {"id": "a", "city": "Springfield", "price": 600000, "sqft": 1500},
            {"id": "b", "city": "Springfield", "price": 700000, "sqft": 1800},
        ]
        facts = analyze_facts(coerce_property(PROPERTY), portfolio=portfolio, today=TODAY)
        self.assertEqual(facts["comparisons"][0]["kind"], "insufficient")
        portfolio.append({"id": "c", "city": "Springfield", "price": 650000, "sqft": 1700})
        facts = analyze_facts(coerce_property(PROPERTY), portfolio=portfolio, today=TODAY)
        comparison = facts["comparisons"][0]
        self.assertEqual(comparison["kind"], "price-per-sqft")
        self.assertEqual(comparison["sampleSize"], 3)
        self.assertIn("not a market statistic", comparison["message"])

    def test_non_local_photo_urls_are_dropped(self):
        prop = coerce_property({**PROPERTY, "photos": [
            {"id": "x", "url": "https://tracker.example/pixel.png", "originalUrl": "https://tracker.example/pixel.png"},
            {"id": "y", "url": "/media/listings/1/photos/01.jpg", "originalUrl": "/media/listings/1/photos/01.jpg"},
        ]})
        self.assertEqual([photo["id"] for photo in prop["photos"]], ["y"])


class AnnouncementTests(unittest.TestCase):
    def test_missing_date_blocks_announcement(self):
        info = validate_announcement("", today=TODAY)
        self.assertFalse(info["ok"])
        self.assertTrue(info["issues"])
        self.assertEqual(template_body("event", "en", _facts({**PROPERTY, "openHouse": None}),
                                       _contact()), "")

    def test_past_date_blocks_announcement(self):
        info = validate_announcement("2026-12-01T10:00", today=TODAY)
        self.assertFalse(info["ok"])
        self.assertIn("already passed", info["issues"][0]["message"])

    def test_date_without_time_warns_but_is_allowed(self):
        info = validate_announcement("2026-12-20", today=TODAY)
        self.assertTrue(info["ok"])
        self.assertFalse(info["hasTime"])
        facts = _facts({**PROPERTY, "openHouse": "2026-12-20"}, today=TODAY)
        body = template_body("event", "en", facts, _contact())
        self.assertIn("time to be confirmed", body)

    def test_unreadable_date_is_refused(self):
        self.assertFalse(validate_announcement("next Saturday", today=TODAY)["ok"])


def _facts(prop: dict | None = None, today: dt.date = TODAY) -> dict:
    from api.workspace_content_copy import fact_profile

    return fact_profile(coerce_property(prop or PROPERTY), today=today)


def _contact() -> dict:
    from api.workspace_content_copy import resolve_contact

    return resolve_contact(BRAND, None)


class TemplateTests(unittest.TestCase):
    def test_every_channel_renders_in_both_languages_without_invented_facts(self):
        prop = {**PROPERTY, "sqft": None, "price": None}
        facts = _facts(prop)
        for language in ("en", "es"):
            for channel in ("listing-remark", "instagram", "facebook", "email", "sms", "event", "website"):
                with self.subTest(channel=channel, language=language):
                    body = template_body(channel, language, facts, _contact())
                    self.assertTrue(body.strip())
                    self.assertNotIn("$", body)  # no price was saved
                    self.assertNotIn("None", body)
                    self.assertNotIn("null", body)

    def test_templates_are_deterministic(self):
        facts = _facts()
        first = template_body("email", "en", facts, _contact())
        second = template_body("email", "en", facts, _contact())
        self.assertEqual(first, second)

    def test_spanish_uses_spanish_numbers_and_words(self):
        body = template_body("listing-remark", "es", _facts(), _contact())
        self.assertIn("recámaras", body)
        self.assertIn("Disponible por $749,000", body)

    def test_no_contact_means_no_contact_line(self):
        from api.workspace_content_copy import resolve_contact

        contact = resolve_contact({}, {})
        self.assertFalse(contact["hasContact"])
        body = template_body("email", "en", _facts(), contact)
        self.assertNotIn("@", body)

    def test_screen_flags_coded_language_and_ignores_clean_copy(self):
        self.assertTrue(screen_text("A great home for young families."))
        self.assertTrue(screen_text("Perfecto para familias."))
        self.assertEqual(screen_text("A three-bedroom home with a covered patio."), [])


class SiteTests(unittest.TestCase):
    def test_three_themes_render_and_escape_user_text(self):
        prop = {**PROPERTY, "address": '<script>alert("x")</script>'}
        for theme in ("editorial", "gallery", "modern"):
            with self.subTest(theme=theme):
                rendered = render_site(kind="property", prop=coerce_property(prop),
                                       properties=[], brand=BRAND, agent=None,
                                       theme=theme, language="en")
                html = rendered["html"]
                self.assertNotIn("<script>alert", html)
                self.assertIn("&lt;script&gt;", html)
                self.assertIn("form-action 'none'", html)

    def test_bad_colour_and_offsite_logo_are_dropped(self):
        brand = {**BRAND, "primary": "javascript:alert(1)", "logoUrl": "https://evil.example/logo.png"}
        html = render_site(kind="property", prop=coerce_property(PROPERTY), properties=[],
                           brand=brand, agent=None, theme="modern", language="en")["html"]
        self.assertNotIn("javascript:", html)
        self.assertNotIn("evil.example", html)

    def test_agent_site_lists_other_properties(self):
        other = {**PROPERTY, "id": "demo-2", "address": "10 Oak Street"}
        rendered = render_site(kind="agent", prop=coerce_property(PROPERTY),
                               properties=[coerce_property(PROPERTY), coerce_property(other)],
                               brand=BRAND, agent=None, theme="editorial", language="en")
        self.assertIn("10 Oak Street", rendered["html"])

    def test_unknown_theme_is_refused(self):
        with self.assertRaises(ValueError):
            render_site(kind="property", prop=coerce_property(PROPERTY), properties=[],
                        brand=BRAND, agent=None, theme="neon", language="en")


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = _client()

    def test_catalog_lists_channels_themes_and_languages(self):
        payload = self.client.get("/api/workspace/content/catalog").json()
        self.assertEqual(len(payload["channels"]), 7)
        self.assertEqual([theme["id"] for theme in payload["themes"]],
                         ["editorial", "gallery", "modern"])
        self.assertEqual([language["id"] for language in payload["languages"]], ["en", "es"])

    def test_unknown_channel_is_rejected(self):
        response = self.client.post("/api/workspace/content/copy/templates?mode=demo",
                                    json={"property": PROPERTY, "channels": ["billboard"]})
        self.assertEqual(response.status_code, 422)

    def test_ai_is_refused_in_demo_mode(self):
        response = self.client.post("/api/workspace/content/copy/ai?mode=demo",
                                    json={"property": PROPERTY, "channel": "email",
                                          "language": "en", "useAI": True})
        self.assertEqual(response.status_code, 422)
        self.assertIn("Demo mode", response.json()["detail"])

    def test_ai_requires_an_explicit_opt_in(self):
        response = self.client.post("/api/workspace/content/copy/ai?mode=live",
                                    json={"property": PROPERTY, "channel": "email",
                                          "language": "en"})
        self.assertEqual(response.status_code, 422)

    def test_photo_upload_reencodes_and_strips_metadata(self):
        buffer = io.BytesIO()
        Image.new("RGB", (3000, 2000), (120, 140, 90)).save(buffer, format="JPEG")
        response = self.client.post(
            "/api/workspace/content/photos?mode=demo&propertyId=demo-1",
            files={"file": ("room.jpg", buffer.getvalue(), "image/jpeg")},
        )
        self.assertEqual(response.status_code, 200)
        photo = response.json()
        self.assertTrue(photo["url"].startswith("/media/workspace/demo/photos/demo-1/"))
        self.assertLessEqual(max(photo["width"], photo["height"]), 2400)
        with Image.open(config.DATA_DIR / photo["url"].removeprefix("/media/")) as image:
            self.assertFalse(image.getexif())

    def test_photo_upload_rejects_non_images_and_unsafe_ids(self):
        text = self.client.post(
            "/api/workspace/content/photos?mode=demo&propertyId=demo-1",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(text.status_code, 422)
        unsafe = self.client.post(
            "/api/workspace/content/photos?mode=demo&propertyId=../escape",
            files={"file": ("room.jpg", b"\xff\xd8", "image/jpeg")},
        )
        self.assertEqual(unsafe.status_code, 422)

    def test_export_is_a_downloadable_document(self):
        response = self.client.post(
            "/api/workspace/content/site/export?mode=demo",
            json={"property": PROPERTY, "brandKit": BRAND, "theme": "editrial"},
        )
        # An unknown theme must not silently render; the renderer refuses it.
        self.assertEqual(response.status_code, 422)
        response = self.client.post(
            "/api/workspace/content/site/export?mode=demo",
            json={"property": PROPERTY, "brandKit": BRAND, "theme": "editorial"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("<!doctype html>", response.text)
        self.assertNotIn("<form", response.text)


if __name__ == "__main__":
    unittest.main()
