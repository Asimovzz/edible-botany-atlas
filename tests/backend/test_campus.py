"""Exercise internal-only settings without contacting the identification provider."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app


class CampusTest(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, BOTANY_CAMPUS_NETWORK="10.129.0.0/16",
                                     BOTANY_CAMPUS_HOST="10.129.80.229", DASHSCOPE_API_KEY=""))
        self.app = create_app(data_dir=self.folder)

    def client(self, ip):
        return TestClient(self.app, base_url="http://10.129.80.229:8000", client=(ip, 3333))

    def test_restrict_service(self):
        with self.client("10.2.47.132") as client:
            self.assertEqual(client.get("/api/plants").status_code, 403)
        with self.client("192.0.2.1") as client:
            self.assertEqual(client.get("/", headers={"X-Forwarded-For": "10.129.1.2"}).status_code, 403)
        with self.client("10.129.22.33") as client:
            self.assertEqual(len(client.get("/api/plants").json()), 128)
            self.assertTrue(client.get("/api/me").json()["manual_only"])
            self.assertEqual(client.get("/", headers={"Host": "other.invalid"}).status_code, 400)
            for path in ("/setup", "/setup/instance", "/openapi.json", "/docs", "/redoc"):
                self.assertEqual(client.get(path).status_code, 404)
            self.app.state.recognizer.key = "offline-test-only"
            self.assertNotIn("manual_only", client.get("/api/me").json())

    def test_campus_wifi(self):
        os.environ["BOTANY_CAMPUS_NETWORK"] = "10.129.0.0/16, 10.2.0.0/16"
        dist = Path(self.enterContext(TemporaryDirectory()))
        (dist / "index.html").write_text("<title>食植图鉴</title>", encoding="utf-8")
        self.app = create_app(data_dir=self.folder, dist_dir=dist)
        for ip in ("10.2.47.132", "10.2.45.134", "10.129.22.33"):
            with self.subTest(ip=ip), self.client(ip) as client:
                self.assertEqual(client.get("/").status_code, 200)
                plants = client.get("/api/plants")
                self.assertEqual(plants.status_code, 200)
                self.assertEqual(len(plants.json()), 128)

        for ip, prefix in (("10.1.255.254", "10.1.*.*"), ("10.3.0.1", "10.3.*.*")):
            with self.subTest(ip=ip), self.client(ip) as client:
                client.headers["X-Forwarded-For"] = "10.2.47.132"
                page = client.get("/")
                self.assertEqual(page.status_code, 403)
                self.assertEqual(page.headers["content-type"].lower(), "text/html; charset=utf-8")
                self.assertIn("no-store", page.headers["cache-control"])
                html = page.content.decode("utf-8")
                self.assertIn("食植图鉴", html)
                self.assertIn("PKU Secure", html)
                self.assertIn(prefix, html)
                self.assertNotIn(ip, html)
                self.assertNotIn(client.headers["X-Forwarded-For"], html)
                api = client.get("/api/plants")
                self.assertEqual(api.status_code, 403)
                self.assertEqual(api.json()["detail"], "仅限指定校园网段访问。")

    def test_invalid_campus_networks(self):
        for networks in ("10.129.0.0/16,invalid", "10.129.0.0/16,8.8.8.0/24",
                         "10.2.0.0/16,10.3.0.0/16"):
            with self.subTest(networks=networks), self.assertRaises(ValueError):
                os.environ["BOTANY_CAMPUS_NETWORK"] = networks
                create_app(data_dir=self.folder)

    def test_upload_quota(self):
        with self.client("10.129.2.3") as client:
            for _ in range(8):
                self.assertEqual(client.post("/api/identify", content=b"empty").status_code, 422)
            self.assertEqual(client.post("/api/identify", content=b"empty").status_code, 429)
            self.assertEqual(client.get("/api/me").status_code, 200)
