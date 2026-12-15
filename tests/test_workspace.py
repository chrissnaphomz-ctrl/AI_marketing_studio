"""Tests for the workspace foundation: storage, validation, demo seed, router.

Standard-library unittest only, as the repo has no test runner and no extra
dependency is allowed. Run from the repo root:

    .venv/bin/python -m unittest tests.test_workspace -v

Each test class gets its own temporary data dir and database. `api.config`
reads both from the environment at import time and `workspace_store` reads them
through `config` at call time, so patching the two attributes in `setUp` is
enough to send every write to the temporary file. The router is exercised with
`fastapi.testclient.TestClient`, which needs only `httpx` -- already a
dependency of the service, so no new dependency is introduced.

The tests never make a network call. `_live_properties` is patched where a test
needs live import without a populated legacy database.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api import config, store  # noqa: E402
from api import workspace_store as ws  # noqa: E402


class _TempDB(unittest.TestCase):
    """A fresh data dir and schema for every test."""

    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="ws-test-"))
        self._data = self._tmp / "data"
        self._data.mkdir(parents=True, exist_ok=True)
        self._saved = (config.DATA_DIR, config.DB_PATH, config.LISTINGS_DIR)
        config.DATA_DIR = self._data
        config.DB_PATH = self._data / "app.db"
        config.LISTINGS_DIR = self._data / "listings"
        ws.init_workspace(force=True)

    def tearDown(self) -> None:
        config.DATA_DIR, config.DB_PATH, config.LISTINGS_DIR = self._saved
        shutil.rmtree(self._tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #

class ValidationTests(_TempDB):
    def test_modes(self) -> None:
        self.assertEqual(ws.check_mode("live"), "live")
        self.assertEqual(ws.check_mode("demo"), "demo")
        for bad in ("", "LIVE", "prod", None, 1):
            with self.assertRaises(ws.WorkspaceValidationError):
                ws.check_mode(bad)

    def test_collections(self) -> None:
        for name in ws.COLLECTIONS:
            self.assertEqual(ws.check_collection(name), name)
        for bad in ("listings", "photos", "", None, ["brandKits"]):
            with self.assertRaises(ws.WorkspaceValidationError):
                ws.check_collection(bad)

    def test_ids(self) -> None:
        self.assertEqual(ws.check_id("demo-prop-alder"), "demo-prop-alder")
        self.assertEqual(ws.check_id("a.b_c:d-1"), "a.b_c:d-1")
        for bad in ("", "-leading", "has space", "x" * 200, "semi;colon", None, 42):
            with self.assertRaises(ws.WorkspaceValidationError):
                ws.check_id(bad)

    def test_brand_kit_defaults(self) -> None:
        saved = ws.save_record("live", "brandKits", {"id": "kit-1", "name": "Studio"})
        self.assertEqual(saved["primary"], "#316650")
        self.assertIn("system-ui", saved["bodyFont"])
        self.assertIsNone(saved["logoUrl"])
        self.assertIn("updatedAt", saved)

    def test_brand_kit_rejects_webfont(self) -> None:
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "brandKits", {
                "id": "kit-1", "name": "Studio",
                "headingFont": "https://fonts.example/x.woff2",
            })

    def test_number_rejects_bool_and_nan(self) -> None:
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "properties", {"id": "p1", "price": True})
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "properties", {"id": "p1", "price": float("nan")})

    def test_enum_rejects_unknown(self) -> None:
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "assets", {"id": "a1", "kind": "hologram"})
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "events", {"id": "e1", "status": "cancelled"})

    def test_unknown_keys_are_dropped(self) -> None:
        saved = ws.save_record("live", "properties", {
            "id": "p1", "address": "1 Test Way", "privateRemarks": "do not store",
        })
        self.assertNotIn("privateRemarks", saved)

    def test_oversize_content_rejected(self) -> None:
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "assets", {
                "id": "a1", "content": "x" * (ws.MAX_CONTENT_CHARS + 1),
            })

    def test_oversize_metadata_rejected(self) -> None:
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "assets", {
                "id": "a1", "metadata": {"blob": "x" * (ws.MAX_METADATA_BYTES + 10)},
            })

    def test_oversize_record_rejected(self) -> None:
        photos = [
            {"id": f"ph{i}", "url": "/media/x.png", "originalUrl": "/media/x.png",
             "disclosure": "d" * 3000}
            for i in range(60)
        ]
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.save_record("live", "properties", {
                "id": "p1", "photos": photos, "features": ["f" * 390] * 60,
                "description": "d" * 3900,
            })


# --------------------------------------------------------------------------- #
# CRUD and mode separation
# --------------------------------------------------------------------------- #

class CrudTests(_TempDB):
    def test_save_get_roundtrip(self) -> None:
        saved = ws.save_record("live", "events", {
            "id": "e1", "title": "Showcase", "date": "2026-12-20",
            "channel": "instagram", "status": "draft", "caption": "hello",
        })
        self.assertEqual(saved["isDemo"], False)
        self.assertEqual(ws.get_record("live", "events", "e1")["title"], "Showcase")
        self.assertIsNone(ws.get_record("live", "events", "nope"))

    def test_is_demo_follows_mode_not_payload(self) -> None:
        saved = ws.save_record("demo", "properties", {
            "id": "p1", "address": "x", "isDemo": False,
        })
        self.assertTrue(saved["isDemo"])
        live = ws.save_record("live", "properties", {
            "id": "p1", "address": "x", "isDemo": True,
        })
        self.assertFalse(live["isDemo"])

    def test_modes_are_separate_namespaces(self) -> None:
        ws.save_record("live", "assets", {"id": "a1", "name": "live one"})
        ws.save_record("demo", "assets", {"id": "a1", "name": "demo one"})
        self.assertEqual(ws.get_record("live", "assets", "a1")["name"], "live one")
        self.assertEqual(ws.get_record("demo", "assets", "a1")["name"], "demo one")
        self.assertEqual(len(ws.list_records("live", "assets")), 1)
        self.assertEqual(len(ws.list_records("demo", "assets")), 1)

    def test_patch_merges_nested_brief(self) -> None:
        ws.save_record("live", "campaigns", {
            "id": "c1", "name": "Launch", "brandKitId": "k1",
            "brief": {"headline": "Old", "concept": "Keep me"},
        })
        patched = ws.patch_record("live", "campaigns", "c1", {
            "brief": {"headline": "New"},
        })
        self.assertEqual(patched["brief"]["headline"], "New")
        self.assertEqual(patched["brief"]["concept"], "Keep me")

    def test_patch_missing_record_raises(self) -> None:
        with self.assertRaises(ws.WorkspaceNotFound):
            ws.patch_record("live", "events", "missing", {"title": "x"})

    def test_patch_cannot_change_id(self) -> None:
        ws.save_record("live", "events", {"id": "e1", "title": "a"})
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.patch_record("live", "events", "e1", {"id": "e2"})

    def test_timestamps(self) -> None:
        created = ws.save_record("live", "campaigns", {
            "id": "c1", "name": "n", "brandKitId": "k1",
        })
        self.assertEqual(created["createdAt"], created["updatedAt"])
        first = created["createdAt"]
        ws.save_record("live", "campaigns", {
            "id": "c1", "name": "n2", "brandKitId": "k1",
        })
        again = ws.get_record("live", "campaigns", "c1")
        self.assertEqual(again["createdAt"], first)
        self.assertEqual(again["updatedAt"], again["createdAt"])

    def test_delete_scoped_to_one_mode(self) -> None:
        ws.save_record("live", "events", {"id": "e1", "title": "live"})
        ws.save_record("demo", "events", {"id": "e1", "title": "demo"})
        ws.delete_record("live", "events", "e1")
        self.assertIsNone(ws.get_record("live", "events", "e1"))
        self.assertIsNotNone(ws.get_record("demo", "events", "e1"))
        with self.assertRaises(ws.WorkspaceNotFound):
            ws.delete_record("live", "events", "e1")

    def test_list_order_is_insertion_order(self) -> None:
        for index in range(4):
            ws.save_record("live", "events", {"id": f"e{index}", "title": str(index)})
        ids = [row["id"] for row in ws.list_records("live", "events")]
        self.assertEqual(ids, ["e0", "e1", "e2", "e3"])

    def test_parameters_are_not_string_interpolated(self) -> None:
        """An id containing SQL must be stored literally, not run."""
        with self.assertRaises(ws.WorkspaceValidationError):
            ws.check_id("x'); DROP TABLE workspace_records;--")
        # The tables are still there and usable.
        ws.save_record("live", "events", {"id": "safe-1", "title": "t"})
        self.assertEqual(ws.count_records("live", "events"), 1)


# --------------------------------------------------------------------------- #
# meta and state
# --------------------------------------------------------------------------- #

class StateTests(_TempDB):
    def test_active_brand_kit_falls_back_to_first(self) -> None:
        ws.save_record("live", "brandKits", {"id": "kit-a", "name": "A"})
        ws.save_record("live", "brandKits", {"id": "kit-b", "name": "B"})
        self.assertEqual(ws.get_state("live")["activeBrandKitId"], "kit-a")
        ws.set_active_brand_kit("live", "kit-b")
        self.assertEqual(ws.get_state("live")["activeBrandKitId"], "kit-b")

    def test_active_brand_kit_ignores_missing_id(self) -> None:
        ws.save_record("live", "brandKits", {"id": "kit-a", "name": "A"})
        ws.set_active_brand_kit("live", "gone")
        self.assertEqual(ws.get_state("live")["activeBrandKitId"], "kit-a")

    def test_empty_state_shape(self) -> None:
        state = ws.get_state("live")
        self.assertEqual(set(state), {
            "mode", "brandKits", "activeBrandKitId", "properties",
            "campaigns", "assets", "events", "agent",
        })
        self.assertEqual(state["mode"], "live")
        self.assertIsNone(state["activeBrandKitId"])
        for key in ("brandKits", "properties", "campaigns", "assets", "events"):
            self.assertEqual(state[key], [])

    def test_live_import_is_read_only_and_does_not_overwrite(self) -> None:
        imported = [{
            "id": "10679227811", "listingId": "10679227811",
            "address": "2303 East Side Dr", "city": "Austin", "state": "TX",
            "price": 500000, "beds": 2, "baths": 2, "sqft": 1000,
            "status": "Active", "description": "", "features": [], "photos": [],
            "openHouse": None, "isDemo": False,
        }]
        with mock.patch.object(ws, "_live_properties", return_value=imported):
            props = ws.get_state("live")["properties"]
            self.assertEqual([p["id"] for p in props], ["10679227811"])
            self.assertEqual(ws.count_records("live", "properties"), 0)

            edited = dict(imported[0], description="my own notes")
            ws.save_record("live", "properties", edited)
            props = ws.get_state("live")["properties"]
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["description"], "my own notes")

    def test_imported_property_can_be_patched_but_not_deleted(self) -> None:
        imported = [{
            "id": "10679227811", "listingId": "10679227811",
            "address": "2303 East Side Dr", "city": "Austin", "state": "TX",
            "price": 500000, "beds": 2, "baths": 2, "sqft": 1000,
            "status": "Active", "description": "", "features": [], "photos": [],
            "openHouse": None, "isDemo": False,
        }]
        with mock.patch.object(ws, "_live_properties", return_value=imported):
            # Before any edit it exists only in the import, so it cannot be deleted.
            with self.assertRaises(ws.WorkspaceValidationError):
                ws.delete_record("live", "properties", "10679227811")
            with self.assertRaises(ws.WorkspaceNotFound):
                ws.patch_record("live", "properties", "unknown", {"description": "x"})

            patched = ws.patch_record("live", "properties", "10679227811",
                                      {"description": "my notes"})
            self.assertEqual(patched["description"], "my notes")
            self.assertEqual(ws.count_records("live", "properties"), 1)
            # Once edited it is a workspace record and can be removed.
            ws.delete_record("live", "properties", "10679227811")
            self.assertEqual(ws.count_records("live", "properties"), 0)

    def test_media_url_maps_data_and_listings_dirs(self) -> None:
        inside = config.DATA_DIR / "workspace" / "demo" / "a.png"
        self.assertEqual(ws.media_url(str(inside)), "/media/workspace/demo/a.png")
        photo = config.LISTINGS_DIR / "123" / "photos" / "123_01.jpg"
        self.assertEqual(ws.media_url(str(photo)), "/media/listings/123/photos/123_01.jpg")
        outside = Path("/var/tmp/other.jpg")
        self.assertEqual(ws.media_url(str(outside)), "/media/other.jpg")

    def test_demo_never_imports_live_listings(self) -> None:
        with mock.patch.object(ws, "_live_properties", return_value=[{
            "id": "x", "isDemo": False,
        }]) as patched:
            ws.get_state("demo")
        patched.assert_not_called()

    def test_live_agent_comes_from_current_profile(self) -> None:
        with mock.patch.object(store, "current_agent", return_value={
            "id": "abc", "name": "Katie Reid", "brokerage": "KW",
            "email": "k@example.com", "phone": "555", "city": "Long Beach",
            "state": "CA",
        }):
            agent = ws.get_state("live")["agent"]
        self.assertEqual(agent["id"], "abc")
        self.assertEqual(agent["name"], "Katie Reid")

    def test_stored_agent_is_used_when_no_current_profile(self) -> None:
        with mock.patch.object(store, "current_agent", return_value=None):
            ws.set_agent("live", {"id": "saved", "name": "Fallback"})
            agent = ws.get_state("live")["agent"]
        self.assertEqual(agent["name"], "Fallback")


# --------------------------------------------------------------------------- #
# demo seed
# --------------------------------------------------------------------------- #

class DemoSeedTests(_TempDB):
    def test_seed_is_idempotent_and_writes_demo_only(self) -> None:
        first = ws.ensure_demo_seeded()
        second = ws.ensure_demo_seeded()
        self.assertEqual(
            [p["id"] for p in first["properties"]],
            [p["id"] for p in second["properties"]],
        )
        self.assertEqual(ws.count_records("live", "properties"), 0)
        self.assertEqual(ws.count_records("live", "brandKits"), 0)

    def test_seed_contents(self) -> None:
        state = ws.seed_demo()
        self.assertEqual(len(state["brandKits"]), 1)
        self.assertEqual(len(state["properties"]), 3)
        self.assertEqual(len(state["campaigns"]), 1)
        self.assertEqual(len(state["assets"]), 4)
        self.assertEqual(len(state["events"]), 3)
        self.assertIsNotNone(state["agent"])
        self.assertEqual(state["activeBrandKitId"], state["brandKits"][0]["id"])

    def test_every_demo_record_is_flagged(self) -> None:
        state = ws.seed_demo()
        for key in ("properties", "campaigns", "assets", "events"):
            for record in state[key]:
                self.assertTrue(record["isDemo"], f"{key}/{record['id']} isDemo")

    def test_media_files_exist_and_are_labelled(self) -> None:
        state = ws.seed_demo()
        media_root = config.DATA_DIR
        checked = 0
        for prop in state["properties"]:
            for photo in prop["photos"]:
                self.assertTrue(photo["url"].startswith("/media/"), photo["url"])
                path = media_root / photo["url"][len("/media/"):]
                self.assertTrue(path.is_file(), f"missing {path}")
                self.assertTrue(photo["disclosure"])
                checked += 1
        self.assertEqual(checked, 6)
        for asset in state["assets"]:
            if asset["url"]:
                path = media_root / asset["url"][len("/media/"):]
                self.assertTrue(path.is_file(), f"missing {path}")

    def test_reset_restores_edits_and_keeps_live(self) -> None:
        ws.save_record("live", "events", {"id": "live-1", "title": "keep me"})
        state = ws.seed_demo()
        first_id = state["properties"][0]["id"]

        ws.patch_record("demo", "properties", first_id, {"address": "edited"})
        ws.delete_record("demo", "events", state["events"][0]["id"])
        self.assertEqual(ws.get_record("demo", "properties", first_id)["address"], "edited")

        fresh = ws.reset_demo()
        self.assertNotEqual(fresh["properties"][0]["address"], "edited")
        self.assertEqual(len(fresh["events"]), 3)
        self.assertEqual(ws.get_record("live", "events", "live-1")["title"], "keep me")

    def test_reset_does_not_import_live_photos(self) -> None:
        """A reset must not read the legacy photo store at all."""
        with mock.patch.object(store, "photos_for") as patched:
            ws.reset_demo()
        patched.assert_not_called()

    def test_partial_demo_is_rebuilt(self) -> None:
        ws.seed_demo()
        ws.delete_record("demo", "properties", "demo-prop-alder-grove")
        ws.set_meta("demo", "demoSeeded", None)
        rebuilt = ws.ensure_demo_seeded()
        self.assertEqual(len(rebuilt["properties"]), 3)

    def test_demo_survives_without_real_agent(self) -> None:
        """The demo agent is fictional and never reads the live profile."""
        with mock.patch.object(store, "current_agent",
                               side_effect=AssertionError("must not read live agent")):
            state = ws.seed_demo()
        self.assertEqual(state["agent"]["id"], "demo-agent-avery")


# --------------------------------------------------------------------------- #
# router
# --------------------------------------------------------------------------- #

class RouterTests(_TempDB):
    def setUp(self) -> None:
        super().setUp()
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except ImportError as exc:  # pragma: no cover - httpx is a service dependency
            self.skipTest(f"TestClient unavailable: {exc}")
        from api import workspace

        app = FastAPI()
        app.include_router(workspace.router)
        self.client = TestClient(app)

    def test_state_live_and_demo(self) -> None:
        live = self.client.get("/api/workspace/state", params={"mode": "live"})
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json()["mode"], "live")

        demo = self.client.get("/api/workspace/state", params={"mode": "demo"})
        self.assertEqual(demo.status_code, 200)
        body = demo.json()
        self.assertEqual(body["mode"], "demo")
        self.assertEqual(len(body["properties"]), 3)

    def test_state_rejects_bad_mode(self) -> None:
        response = self.client.get("/api/workspace/state", params={"mode": "prod"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("detail", response.json())

    def test_put_get_patch_delete(self) -> None:
        record = {"title": "Open house", "date": "2026-12-24",
                  "channel": "email", "status": "draft"}
        put = self.client.put("/api/workspace/records/events/e1",
                              params={"mode": "live"}, json=record)
        self.assertEqual(put.status_code, 200, put.text)
        self.assertEqual(put.json()["title"], "Open house")
        self.assertEqual(put.json()["id"], "e1")

        got = self.client.get("/api/workspace/records/events/e1",
                              params={"mode": "live"})
        self.assertEqual(got.json()["record"]["status"], "draft")

        patch = self.client.patch("/api/workspace/records/events/e1",
                                  params={"mode": "live"}, json={"status": "approved"})
        self.assertEqual(patch.json()["status"], "approved")
        self.assertEqual(patch.json()["title"], "Open house")

        deleted = self.client.delete("/api/workspace/records/events/e1",
                                     params={"mode": "live"})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/workspace/records/events/e1",
                                        params={"mode": "live"}).status_code, 404)

    def test_path_id_wins_over_body_id(self) -> None:
        response = self.client.put(
            "/api/workspace/records/events/e1", params={"mode": "live"},
            json={"id": "e2", "title": "x"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], "e1")

    def test_errors(self) -> None:
        self.assertEqual(self.client.get(
            "/api/workspace/records/nope/x", params={"mode": "live"}).status_code, 422)
        self.assertEqual(self.client.get(
            "/api/workspace/records/events/x", params={"mode": "prod"}).status_code, 422)
        self.assertEqual(self.client.get(
            "/api/workspace/records/events/x", params={"mode": "live"}).status_code, 404)
        self.assertEqual(self.client.patch(
            "/api/workspace/records/events/x", params={"mode": "live"},
            json={"title": "y"}).status_code, 404)
        self.assertEqual(self.client.put(
            "/api/workspace/records/assets/a1", params={"mode": "live"},
            json={"kind": "hologram"}).status_code, 422)

    def test_demo_reset(self) -> None:
        seeded = self.client.get("/api/workspace/state", params={"mode": "demo"}).json()
        first = seeded["properties"][0]["id"]
        self.client.patch(f"/api/workspace/records/properties/{first}",
                          params={"mode": "demo"}, json={"address": "changed"})
        reset = self.client.post("/api/workspace/demo/reset?mode=demo")
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertNotEqual(reset.json()["properties"][0]["address"], "changed")

    def test_demo_reset_refuses_live(self) -> None:
        response = self.client.post("/api/workspace/demo/reset?mode=live")
        self.assertEqual(response.status_code, 422)

    def test_health_counts(self) -> None:
        self.client.get("/api/workspace/state", params={"mode": "demo"})
        body = self.client.get("/api/workspace/health").json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["counts"]["demo"]["properties"], 3)
        self.assertEqual(body["counts"]["live"]["properties"], 0)
        self.assertTrue(body["demoSeeded"])

    def test_brand_edit_persists_across_requests(self) -> None:
        state = self.client.get("/api/workspace/state", params={"mode": "demo"}).json()
        kit_id = state["brandKits"][0]["id"]
        response = self.client.patch(
            f"/api/workspace/records/brandKits/{kit_id}",
            params={"mode": "demo"}, json={"tagline": "A new line"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        again = self.client.get("/api/workspace/state", params={"mode": "demo"}).json()
        self.assertEqual(again["brandKits"][0]["tagline"], "A new line")


if __name__ == "__main__":
    unittest.main(verbosity=2)
