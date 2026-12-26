"""Check removal of saved specimens in a disposable notebook."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app, database


class DeleteObservationTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"DASHSCOPE_API_KEY": ""}))
        self.owner = self.enterContext(TestClient(create_app(data_dir=self.directory)))
        self.guest = self.enterContext(TestClient(create_app(data_dir=self.directory)))

    def save(self, client, request_id):
        image = io.BytesIO()
        Image.new("RGB", (32, 24), "green").save(image, format="PNG")
        upload = client.post("/api/identify", data={"request_id": request_id, "mode": "manual"},
                             files={"file": ("plant.png", image.getvalue(), "image/png")})
        self.assertEqual(upload.json()["status"], "manual")
        response = client.post("/api/observations", json={
            "photo_id": upload.json()["photo_id"], "name": "薄荷", "slug": "mint", "note": "叶缘有锯齿",
        })
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_only_owner_can_delete_even_when_shared(self):
        obs = self.save(self.owner, "target")
        url = "/api/observations/" + obs["id"]
        link = "/api/shared/" + obs["id"]
        self.assertEqual(self.guest.delete(url).status_code, 404)
        self.guest.get("/api/me")
        self.assertEqual(self.guest.delete(url).status_code, 404)
        self.assertEqual(self.owner.delete("/api/observations/" + "0" * 32).status_code, 404)
        self.assertEqual(self.owner.patch(url, json={"shared": True}).status_code, 200)
        self.assertEqual(self.guest.delete(url).status_code, 404)
        self.assertEqual(self.guest.get(link).status_code, 200)
        self.assertEqual(self.guest.get(obs["photo_url"]).status_code, 200)
        self.assertEqual(self.guest.get("/api/gallery").json()[0]["id"], obs["id"])
        response = self.owner.delete(url)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(self.owner.delete(url).status_code, 404)
        self.assertEqual(self.owner.patch(url, json={"shared": True}).status_code, 404)
        for client in (self.owner, self.guest):
            self.assertEqual(client.get(link).status_code, 404)
            self.assertEqual(client.get(obs["photo_url"]).status_code, 404)
            self.assertEqual(client.get("/api/gallery").json(), [])

    def test_delete_private_specimen_removes_only_its_photo_and_history(self):
        target = self.save(self.owner, "first")
        other = self.save(self.owner, "second")
        theirs = self.save(self.guest, "first")
        self.assertEqual(self.owner.put("/api/favorites/mint").status_code, 200)
        url = "/api/observations/" + target["id"]
        self.assertEqual(self.owner.patch(url, json={"note": "对生的叶片"}).status_code, 200)
        self.assertEqual(len(self.owner.get(url + "/history").json()["revisions"]), 1)
        photo_id = target["photo_url"].rsplit("/", 1)[1]
        file = self.directory / "photos" / f"{photo_id}.jpg"
        self.assertTrue(file.is_file())
        self.assertEqual(self.owner.delete(url).status_code, 204)
        self.assertFalse(file.exists())
        self.assertEqual(self.owner.get(url + "/history").status_code, 404)
        self.assertEqual(self.owner.get(target["photo_url"]).status_code, 404)
        with database(self.directory) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM observations WHERE id=?", (target["id"],)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM revisions WHERE observation_id=?", (target["id"],)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM photos WHERE id=?", (photo_id,)).fetchone())
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.owner.get("/api/me").json(), {"favorites": ["mint"], "observations": [other]})
        self.assertEqual(self.guest.get("/api/me").json()["observations"], [theirs])
        self.assertEqual(self.owner.get(other["photo_url"]).status_code, 200)
        self.assertEqual(self.guest.get(theirs["photo_url"]).status_code, 200)

    def test_locked_photo_rolls_back_record_history_and_sharing(self):
        obs = self.save(self.owner, "locked")
        url = "/api/observations/" + obs["id"]
        link = "/api/shared/" + obs["id"]
        current = self.owner.patch(url, json={"note": "叶脉清晰", "shared": True}).json()
        history = self.owner.get(url + "/history").json()
        self.assertEqual(len(history["revisions"]), 1)
        with patch.object(Path, "unlink", side_effect=PermissionError):
            self.assertEqual(self.owner.delete(url).status_code, 503)
        self.assertEqual(self.owner.get("/api/me").json()["observations"], [current])
        self.assertEqual(self.owner.get(url + "/history").json(), history)
        self.assertEqual(self.guest.get(link).json(), current)
        self.assertEqual(self.guest.get(obs["photo_url"]).status_code, 200)
        self.assertEqual(self.owner.delete(url).status_code, 204)
        self.assertEqual(self.guest.get(link).status_code, 404)
