"""Exercise the lifetime of private photo drafts using only temporary databases."""

import io
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import DRAFT_LIFETIME, clean_expired_drafts, create_app, database


class PhotoDraftTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"DASHSCOPE_API_KEY": ""}))
        self.app = create_app(data_dir=self.directory)

    def upload(self, client, name="draft"):
        photo = io.BytesIO()
        Image.new("RGB", (30, 20), "green").save(photo, "PNG")
        response = client.post("/api/identify", data={"request_id": name, "mode": "manual"},
                               files={"file": ("example.png", photo.getvalue(), "image/png")})
        self.assertEqual(response.status_code, 200)
        return response.json()["photo_id"]

    def path(self, photo_id):
        return self.directory / "photos" / f"{photo_id}.jpg"

    def expire(self, *ids):
        old = int(time.time()) - DRAFT_LIFETIME - 10
        with database(self.directory) as db:
            db.executemany("UPDATE photos SET touched_at=? WHERE id=?", [(old, pid) for pid in ids])

    def test_discard_only_own_unsaved_draft(self):
        with TestClient(self.app) as client:
            pid = self.upload(client)
            url = f"/api/photos/{pid}"
            with TestClient(create_app(data_dir=self.directory)) as guest:
                self.assertEqual(guest.delete(url).status_code, 404)
                guest.get("/api/me")
                self.assertEqual(guest.delete(url).status_code, 404)
            self.assertTrue(self.path(pid).is_file())
            self.assertEqual(client.delete(url).status_code, 204)
            self.assertFalse(self.path(pid).exists())
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.delete(url).status_code, 404)
            self.assertEqual(client.post("/api/observations", json={"photo_id": pid, "name": "待定"}).status_code, 404)
            self.assertNotEqual(self.upload(client), pid)

    def test_restart_sweeps_stale_drafts_but_keeps_saved_and_untracked_files(self):
        with TestClient(self.app) as client:
            abandoned = self.upload(client, "abandoned")
            fresh = self.upload(client, "fresh")
            retried = self.upload(client, "retried")
            saved = []
            for label in ("private", "shared"):
                pid = self.upload(client, label)
                obs = client.post("/api/observations", json={"photo_id": pid, "name": label}).json()
                if label == "shared":
                    self.assertTrue(client.patch(f"/api/observations/{obs['id']}", json={"shared": True}).json()["shared"])
                self.assertEqual(client.delete(obs["photo_url"]).status_code, 409)
                saved.append(pid)
            self.expire(abandoned, retried, *saved)
            self.assertEqual(self.upload(client, "retried"), retried)
            unrelated = self.path("a" * 32)
            unrelated.write_bytes(b"untracked")
        with TestClient(create_app(data_dir=self.directory)) as restarted:
            self.assertEqual(restarted.get(f"/api/photos/{saved[1]}").status_code, 200)
            self.assertFalse(self.path(abandoned).exists())
            for pid in (fresh, retried, *saved):
                self.assertTrue(self.path(pid).is_file())
            self.assertEqual(unrelated.read_bytes(), b"untracked")
            with database(self.directory) as db:
                self.assertEqual({r["id"] for r in db.execute("SELECT id FROM photos")}, {fresh, retried, *saved})

    def test_legacy_database_receives_grace_period_once(self):
        legacy = "b" * 32
        with database(self.directory) as db:
            db.execute("CREATE TABLE sessions (owner TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE photos (id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES sessions, "
                       "request_id TEXT, mode TEXT, digest TEXT, prediction TEXT, UNIQUE(owner, request_id))")
            db.execute("INSERT INTO sessions VALUES ('test')")
            db.execute("INSERT INTO photos VALUES (?, 'test', 'old', 'food', 'digest', NULL)", (legacy,))
        self.path(legacy).parent.mkdir()
        self.path(legacy).write_bytes(b"legacy")
        before = int(time.time())
        with TestClient(self.app):
            with database(self.directory) as db:
                self.assertGreaterEqual(db.execute("SELECT touched_at FROM photos").fetchone()[0], before)
            self.assertTrue(self.path(legacy).exists())
            self.expire(legacy)
        with TestClient(create_app(data_dir=self.directory)):
            self.assertFalse(self.path(legacy).exists())

    def test_periodic_sweep_and_retry_if_file_locked(self):
        with patch("backend.main.SWEEP_INTERVAL", 0.05), TestClient(self.app) as client:
            pid = self.upload(client)
            with patch.object(Path, "unlink", side_effect=PermissionError):
                self.assertEqual(client.delete(f"/api/photos/{pid}").status_code, 503)
            self.assertEqual(client.get(f"/api/photos/{pid}").status_code, 200)
            self.expire(pid)
            deadline = time.monotonic() + 3
            while self.path(pid).exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(self.path(pid).exists())
            self.assertEqual(client.get(f"/api/photos/{pid}").status_code, 404)

    def test_concurrent_discard_and_save_cannot_leave_broken_observations(self):
        with TestClient(self.app) as client, ThreadPoolExecutor(2) as pool:
            for i in range(5):
                pid = self.upload(client, str(i))
                save = pool.submit(client.post, "/api/observations", json={"photo_id": pid, "name": "待定"})
                discard = pool.submit(client.delete, f"/api/photos/{pid}")
                self.assertIn((save.result().status_code, discard.result().status_code), [(200, 409), (404, 204)])
                self.assertEqual(self.path(pid).exists(), save.result().status_code == 200)
            clean_expired_drafts(self.directory)
            for obs in client.get("/api/me").json()["observations"]:
                self.assertEqual(client.get(obs["photo_url"]).status_code, 200)
