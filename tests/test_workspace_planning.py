"""Tests for the calendar/intelligence module: insights records and the ZIP export.

Run from the repo root:

    .venv/bin/python -m unittest tests.test_workspace_planning -v

Every test points `config.DB_PATH` and `config.DATA_DIR` at a temporary
directory, so the real workspace database is never read or written. The
router's own functions are exercised directly; no HTTP server is started.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi import HTTPException

from api import config
from api import workspace_planning as planning
from api import workspace_store as ws


class PlanningTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self._old_db = config.DB_PATH
        self._old_data = config.DATA_DIR
        config.DB_PATH = root / "app.db"
        config.DATA_DIR = root
        ws._initialized_paths.clear()
        planning._initialized_paths.clear()

    def tearDown(self) -> None:
        config.DB_PATH = self._old_db
        config.DATA_DIR = self._old_data
        ws._initialized_paths.clear()
        planning._initialized_paths.clear()
        self.tmp.cleanup()

    def test_competitor_requires_a_source_and_a_name(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            planning.put_insight("competitor", "c1", "demo", {
                "name": "", "channel": "instagram",
            })
        self.assertEqual(ctx.exception.status_code, 422)

        saved = planning.put_insight("competitor", "c1", "demo", {
            "name": "Fictional rival",
            "channel": "instagram",
            "followers": 1200,
            "note": "counted from the public grid",
            "sourceUrl": "https://example.invalid/profile",
            "observedAt": "2026-12-15",
        })
        record = saved["record"]
        self.assertEqual(record["followers"], 1200)
        self.assertTrue(record["confirmedByHand"])
        self.assertEqual(record["sourceUrl"], "https://example.invalid/profile")

    def test_unknown_observation_is_null_not_zero(self) -> None:
        saved = planning.put_insight("competitor", "c2", "demo", {
            "name": "Fictional rival", "channel": "facebook",
            "followers": None, "postsLast30d": None,
        })
        self.assertIsNone(saved["record"]["followers"])
        self.assertIsNone(saved["record"]["postsLast30d"])
        # A zero is a deliberate observation and must survive as a zero.
        zero = planning.put_insight("competitor", "c3", "demo", {
            "name": "Fictional rival", "channel": "tiktok", "postsLast30d": 0,
        })
        self.assertEqual(zero["record"]["postsLast30d"], 0)

    def test_rejects_a_non_http_citation(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            planning.put_insight("competitor", "c4", "demo", {
                "name": "Fictional rival", "channel": "x",
                "sourceUrl": "javascript:alert(1)",
            })
        self.assertEqual(ctx.exception.status_code, 422)

    def test_modes_are_separate(self) -> None:
        planning.put_insight("scenario", "s1", "demo", {"name": "Demo budget", "budget": 500})
        live = planning.insights("live")
        demo = planning.insights("demo")
        self.assertEqual([item["name"] for item in demo["scenarios"]], ["Demo budget"])
        self.assertEqual(live["scenarios"], [])

    def test_scenario_rates_are_bounded(self) -> None:
        with self.assertRaises(HTTPException):
            planning.put_insight("scenario", "s2", "demo", {"name": "Bad", "ctr": 1.5})
        with self.assertRaises(HTTPException):
            planning.put_insight("scenario", "s3", "demo", {"name": "Bad", "cpm": -1})
        saved = planning.put_insight("scenario", "s4", "demo", {
            "name": "Hypothetical", "budget": 1000, "cpm": 12, "ctr": 0.012,
            "conversionRate": 0.03, "showRate": 0.6,
        })
        self.assertEqual(saved["record"]["ctr"], 0.012)
        self.assertTrue(saved["record"]["hypothetical"])

    def test_delete_is_scoped_and_reports_missing(self) -> None:
        planning.put_insight("competitor", "c5", "demo", {"name": "A", "channel": "x"})
        planning.delete_insight("competitor", "c5", "demo")
        self.assertEqual(planning.insights("demo")["competitors"], [])
        with self.assertRaises(HTTPException) as ctx:
            planning.delete_insight("competitor", "c5", "demo")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_unknown_kind_is_refused(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            planning.put_insight("finding", "x1", "demo", {"name": "A"})
        self.assertEqual(ctx.exception.status_code, 422)

    def test_export_zips_local_files_and_skips_remote_urls(self) -> None:
        photo = config.DATA_DIR / "sample.svg"
        photo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/>')
        ws.save_record("demo", "assets", {
            "id": "a-local", "name": "Local picture", "kind": "image",
            "status": "ready", "url": "/media/sample.svg", "thumbnailUrl": None,
            "content": "", "metadata": {}, "favorite": True, "version": 2,
        })
        ws.save_record("demo", "assets", {
            "id": "a-remote", "name": "Remote picture", "kind": "image",
            "status": "ready", "url": "https://example.invalid/photo.png",
            "thumbnailUrl": None, "content": "", "metadata": {}, "favorite": False, "version": 1,
        })
        ws.save_record("demo", "assets", {
            "id": "a-copy", "name": "A caption", "kind": "copy",
            "status": "ready", "url": None, "thumbnailUrl": None,
            "content": "A fictional caption for a fictional home.",
            "metadata": {"disclosure": "Demo only"}, "favorite": False, "version": 1,
        })

        response = planning.export_library("demo")
        self.assertEqual(response.media_type, "application/zip")
        self.assertIn("attachment;", response.headers["content-disposition"])

        archive = zipfile.ZipFile(io.BytesIO(response.body))
        names = archive.namelist()
        self.assertIn("manifest.json", names)
        self.assertIn("README.txt", names)

        manifest = json.loads(archive.read("manifest.json"))
        by_id = {entry["id"]: entry for entry in manifest["assets"]}
        self.assertIn("file", by_id["a-local"])
        self.assertEqual(by_id["a-local"]["version"], 2)
        self.assertEqual(by_id["a-remote"]["skipped"], "remote URL is not fetched by this export")
        self.assertTrue(by_id["a-copy"]["file"].endswith(".txt"))
        self.assertIn("A fictional caption", archive.read(by_id["a-copy"]["file"]).decode())

    def test_export_refuses_a_path_outside_data_dir(self) -> None:
        outside = Path(self.tmp.name).parent / "outside-planning-test.png"
        self.assertIsNone(planning._local_media("/media/../outside-planning-test.png"))
        self.assertNotIn(str(outside), str(planning._local_media("/media/../../etc/passwd")))

    def test_export_with_no_assets_is_404(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            planning.export_library("live")
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
