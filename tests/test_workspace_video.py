"""Tests for the workspace video tool and the storyboard renderer.

Run from the repo root:  .venv/bin/python -m unittest tests.test_workspace_video -v

These cover geometry, validation and the document->asset shape without calling
ffmpeg (those are "fast" tests), plus one real render that is skipped unless
ffmpeg is on PATH. No test makes a network or model call.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# The module reads config.DATA_DIR at import for its output folders, so the
# data directory must point at a scratch tree before api.config is imported.
_TMP = tempfile.mkdtemp(prefix="ams-video-test-")
os.environ["AMS_DATA_DIR"] = _TMP
os.environ["AMS_DB_PATH"] = str(Path(_TMP) / "app.db")

from api import config, store, video, workspace_video as wv  # noqa: E402

from PIL import Image  # noqa: E402


def _photo(name: str = "photo.jpg", size: tuple[int, int] = (400, 300)) -> Path:
    path = config.DATA_DIR / "listings" / "test" / "photos" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        Image.new("RGB", size, (180, 170, 150)).save(path)
    return path


class GeometryTest(unittest.TestCase):
    def test_scene_seconds_subtracts_one_fade_per_join(self):
        scenes = [{"seconds": 4.0}] * 5
        self.assertAlmostEqual(video.scene_seconds(scenes), 20.0 - 4 * video.XFADE_S, 2)

    def test_single_scene_has_no_joins(self):
        self.assertEqual(video.scene_seconds([{"seconds": 3.0}]), 3.0)

    def test_no_scenes_is_zero_not_an_error(self):
        self.assertEqual(video.scene_seconds([]), 0.0)

    def test_allocation_lands_near_the_target(self):
        # Five or more scenes reach every preset inside the per-scene clamp.
        # Fewer scenes than that cannot fill 60 s at a 12 s ceiling, which the
        # saturation test below pins down instead of hiding.
        for target in video.STORYBOARD_DURATIONS:
            for count in (5, 8):
                durations = wv.allocation(count, target, cards=2)
                scenes = [{"seconds": value} for value in durations]
                total = video.scene_seconds(scenes) + 2 * (
                    video.BRAND_CARD_SECONDS - video.XFADE_S)
                self.assertLess(abs(total - target), 0.05,
                                f"{count} scenes at {target}s")
                self.assertEqual(len(durations), count)

    def test_allocation_saturates_at_the_scene_ceiling(self):
        durations = wv.allocation(3, 60, cards=2)
        self.assertEqual(durations, [video.MAX_SCENE_S] * 3)

    def test_allocation_respects_the_scene_clamp(self):
        # A 60 s cut across eight scenes wants 7.7 s each; still inside limits.
        self.assertTrue(all(1.0 <= value <= 12.0 for value in wv.allocation(8, 60)))
        # A 1-scene 60 s cut cannot exceed MAX_SCENE_S.
        self.assertLessEqual(wv.allocation(1, 60)[0], video.MAX_SCENE_S)

    def test_every_format_has_a_ratio(self):
        for fmt, spec in video.STORYBOARD_FORMATS.items():
            self.assertIn(spec["ratio"], ("9:16", "16:9", "1:1"), fmt)
            self.assertEqual(len(spec["size"]), 2)


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.photo = _photo()
        self.url = store.media_url(str(self.photo))

    def doc(self, **overrides) -> dict:
        doc = {
            "name": "Test",
            "format": "vertical",
            "music": "warm",
            "scenes": [{"photoUrl": self.url, "seconds": 4, "headline": "Hello",
                        "sub": "", "motion": "in"}],
            "opening": {"enabled": True, "headline": "Open", "sub": ""},
            "closing": {"enabled": True, "headline": "Close", "sub": ""},
            "brand": {"name": "Agent", "primary": "#123456", "accent": "not-a-colour"},
        }
        doc.update(overrides)
        return doc

    def test_resolve_accepts_a_minimal_document(self):
        resolved = wv._resolve_document(self.doc())
        self.assertEqual(resolved["format"], "vertical")
        self.assertEqual(resolved["scenes"][0]["photo"], self.photo.resolve())
        # A bad colour falls back, it does not raise.
        self.assertEqual(resolved["brand"]["accent"], "#dcf763")
        self.assertEqual(resolved["brand"]["primary"], "#123456")

    def test_unknown_format_is_rejected(self):
        with self.assertRaises(wv.StoryboardError):
            wv._resolve_document(self.doc(format="portrait"))

    def test_unknown_music_is_rejected(self):
        with self.assertRaises(wv.StoryboardError):
            wv._resolve_document(self.doc(music="jazz"))

    def test_empty_scenes_are_rejected(self):
        with self.assertRaises(wv.StoryboardError):
            wv._resolve_document(self.doc(scenes=[]))

    def test_too_many_scenes_are_rejected(self):
        scenes = [{"photoUrl": self.url, "seconds": 2}] * (wv.MAX_SCENES + 1)
        with self.assertRaises(wv.StoryboardError):
            wv._resolve_document(self.doc(scenes=scenes))

    def test_a_path_outside_the_media_folder_is_refused(self):
        with self.assertRaises(wv.StoryboardError):
            wv.media_path("../../../../etc/passwd")

    def test_a_missing_photo_file_is_named_by_scene(self):
        missing = store.media_url(str(config.DATA_DIR / "nope" / "gone.jpg"))
        with self.assertRaises(wv.StoryboardError) as caught:
            wv._resolve_document(self.doc(scenes=[{"photoUrl": missing, "seconds": 3}]))
        self.assertIn("scene 1", str(caught.exception))

    def test_durations_clamp_instead_of_raising(self):
        resolved = wv._resolve_document(
            self.doc(scenes=[{"photoUrl": self.url, "seconds": 999}]))
        self.assertEqual(resolved["scenes"][0]["seconds"], video.MAX_SCENE_S)

    def test_an_unknown_motion_falls_back_to_in(self):
        resolved = wv._resolve_document(
            self.doc(scenes=[{"photoUrl": self.url, "seconds": 3, "motion": "spin"}]))
        self.assertEqual(resolved["scenes"][0]["motion"], "in")

    def test_opening_can_be_disabled(self):
        resolved = wv._resolve_document(
            self.doc(opening={"enabled": False, "headline": "x"}))
        self.assertIsNone(resolved["opening"])

    def test_headlines_are_word_limited(self):
        resolved = wv._resolve_document(self.doc(scenes=[{
            "photoUrl": self.url, "seconds": 3,
            "headline": "one two three four five six seven eight nine ten eleven twelve thirteen",
        }]))
        self.assertLessEqual(len(resolved["scenes"][0]["headline"].split()), 12)


class DraftTest(unittest.TestCase):
    def property(self, **overrides) -> dict:
        record = {
            "id": "prop_1",
            "address": "Maple Street",
            "city": "Demo",
            "state": "TX",
            "price": 425000,
            "beds": 3,
            "baths": 2,
            "sqft": 1840,
            "status": "Active",
            "features": [],
            "photos": [
                {"id": f"p{i}", "url": store.media_url(str(_photo(f"p{i}.jpg")))}
                for i in range(1, 7)
            ],
        }
        record.update(overrides)
        return record

    def test_draft_fills_facts_from_the_record(self):
        doc = wv.draft_storyboard(self.property(), {"agentName": "A"}, "vertical", 30, "warm")
        badges = " ".join(scene["sub"] for scene in doc["scenes"])
        self.assertIn("$425,000", badges)
        self.assertIn("3 bed", badges)
        self.assertNotIn(" 0 ", badges)  # never a fabricated zero
        self.assertNotIn("0 bed", badges)
        self.assertNotIn(",0 sq", badges)

    def test_null_facts_produce_no_badge(self):
        record = self.property(price=None, beds=None, baths=None, sqft=None, city=None,
                               state=None, status=None, features=[])
        doc = wv.draft_storyboard(record, {}, "vertical", 30, "warm")
        for scene in doc["scenes"]:
            self.assertEqual(scene["sub"], "", scene)
        self.assertEqual(doc["targetSeconds"], 30)

    def test_draft_needs_photos(self):
        with self.assertRaises(wv.StoryboardError):
            wv.draft_storyboard(self.property(photos=[]), {}, "vertical", 30, "warm")

    def test_draft_totals_land_near_the_target(self):
        doc = wv.draft_storyboard(self.property(), {}, "square", 15, "warm")
        self.assertEqual(doc["format"], "square")
        total = video.scene_seconds(doc["scenes"]) + (
            video.BRAND_CARD_SECONDS - video.XFADE_S if doc["opening"]["enabled"] else 0) + (
            video.BRAND_CARD_SECONDS - video.XFADE_S if doc["closing"]["enabled"] else 0)
        self.assertLess(abs(total - 15), 0.05)


class DemoSeedTest(unittest.TestCase):
    def test_demo_document_is_valid_and_fictional(self):
        doc = wv.demo_document()
        self.assertTrue(doc["demo"])
        resolved = wv._resolve_document(doc)
        self.assertEqual(resolved["format"], "vertical")
        self.assertEqual(len(resolved["scenes"]), 5)
        self.assertIn("fictional", doc["footer"].lower())

    def test_demo_frames_are_drawn_locally_and_labelled(self):
        path = wv._illustrative_frame(0, (1080, 1920))
        self.assertTrue(path.exists())
        with Image.open(path) as image:
            self.assertEqual(image.size, (1080, 1920))

    def test_demo_is_not_reported_before_it_exists(self):
        # A sidecar is only written after a render, so a fresh tree has none.
        with tempfile.TemporaryDirectory() as empty:
            with mock.patch.object(wv, "RENDER_DIR", Path(empty)):
                self.assertIsNone(wv.demo_render())


class CampaignEntryTest(unittest.TestCase):
    def setUp(self):
        self.prop = DraftTest().property()
        self.campaign = {
            "id": "camp_1",
            "name": "Autumn launch",
            "brandKitId": "brand_1",
            "duration": 30,
            "channels": ["Instagram Reels"],
            "cta": "Book a tour",
            "brief": {"headline": "New on the market", "message": "Come see it",
                      "sellingPoints": ["Walkable"], "concept": "", "schedule": [],
                      "requirements": []},
            "isDemo": False,
        }

    def test_missing_photos_raise_one_clear_error(self):
        prop = dict(self.prop, photos=[])
        with self.assertRaises(wv.StoryboardError) as caught:
            wv.render_campaign_video("demo", self.campaign, prop, {})
        self.assertIn("photos", str(caught.exception).lower())

    def test_campaign_fields_land_in_the_document(self):
        captured: dict = {}

        def fake_render(doc, **kwargs):
            captured["doc"] = doc
            captured["kwargs"] = kwargs
            return {"id": "vid_x", "metadata": {"seconds": 30}}

        with mock.patch.object(wv, "render_document", side_effect=fake_render):
            asset = wv.render_campaign_video("live", self.campaign, self.prop,
                                             {"id": "brand_1", "name": "A"})
        self.assertEqual(asset["id"], "vid_x")
        doc = captured["doc"]
        self.assertEqual(doc["scenes"][0]["headline"], "New on the market")
        self.assertEqual(doc["scenes"][-1]["headline"], "Book a tour")
        self.assertEqual(captured["kwargs"]["campaign_id"], "camp_1")
        self.assertEqual(captured["kwargs"]["brand_kit_id"], "brand_1")

    def test_an_unknown_duration_falls_back_to_30(self):
        captured: dict = {}
        with mock.patch.object(wv, "render_document",
                               side_effect=lambda doc, **k: captured.setdefault("doc", doc)):
            wv.render_campaign_video("live", dict(self.campaign, duration=17),
                                     self.prop, {})
        self.assertEqual(captured["doc"]["targetSeconds"], 30)

    def test_square_channel_picks_square(self):
        self.assertEqual(wv._campaign_format({"channels": ["1:1 Feed"]}), "square")
        self.assertEqual(wv._campaign_format({"channels": ["YouTube"]}), "landscape")
        self.assertEqual(wv._campaign_format({}), "vertical")


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
class RenderTest(unittest.TestCase):
    def test_a_short_vertical_storyboard_renders_a_playable_mp4(self):
        photo = _photo("render.jpg", (640, 480))
        doc = {
            "name": "Render test",
            "format": "vertical",
            "music": "upbeat",
            "scenes": [
                {"photoUrl": store.media_url(str(photo)), "seconds": 1.5,
                 "headline": "One", "sub": "$1", "motion": "in"},
                {"photoUrl": store.media_url(str(photo)), "seconds": 1.5,
                 "headline": "Two", "sub": "", "motion": "out"},
            ],
            "opening": {"enabled": True, "headline": "Open", "sub": ""},
            "closing": {"enabled": False},
            "brand": {"name": "Agent", "agentName": "Agent", "phone": "555"},
        }
        asset = wv.render_document(doc, render_id="unit-render", property_id="prop_1")
        self.assertEqual(asset["kind"], "video")
        self.assertEqual(asset["status"], "ready")
        self.assertTrue(asset["url"].endswith("/unit-render.mp4"))
        # 2.6 opening card + 1.5 + 1.5, minus two cross-fades.
        self.assertAlmostEqual(asset["metadata"]["seconds"], 4.8, 1)
        out = wv.RENDER_DIR / "unit-render.mp4"
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
