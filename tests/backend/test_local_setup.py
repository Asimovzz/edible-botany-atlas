import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import qrcode
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app
from backend.recognition import CHAT_URL, MODEL


LOCAL = "http://127.0.0.1:8000"
LAN = "http://192.168.1.2:8000"
FORM = {"key": "sample-key"}
ORIGIN = {"origin": LOCAL}


class LocalSetupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tempdir = Path(temp.name)
        environment = patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.app = create_app(data_dir=temp.name, setup_port=8000, phone_url=LAN)
        desktop = TestClient(self.app, base_url=LOCAL, client=("127.0.0.1", 40100))
        self.desktop = desktop.__enter__()
        self.addCleanup(desktop.__exit__, None, None, None)
        self.phone = TestClient(self.app, base_url=LAN, client=("192.168.1.4", 40200))
        self.addCleanup(self.phone.close)
        mock = patch.object(self.app.state.recognizer.client, "post")
        self.cloud = mock.start()
        self.addCleanup(mock.stop)

    def test_only_direct_local_browser_can_configure(self):
        settings = self.desktop.get("/setup")
        self.assertEqual(settings.status_code, 200)
        self.assertEqual(settings.text.count('type="password"'), 1)
        self.assertIn("验证并保存", settings.text)
        self.assertNotIn('name="secret"', settings.text)
        self.assertEqual(self.desktop.get("/setup/qr").status_code, 200)
        self.assertNotIn("/setup", self.desktop.get("/openapi.json").json()["paths"])
        for path in ("/setup", "/setup/qr", "/setup/instance", "/setup/clear"):
            headers = {"host": "127.0.0.1:8000", "x-forwarded-for": "127.0.0.1", **ORIGIN}
            self.assertEqual(self.phone.get(path, headers=headers).status_code, 404)
            self.assertEqual(self.phone.post(path, headers=headers, data=FORM).status_code, 404)
        for origin in ("", "null", LAN, "http://127.0.0.1:8060"):
            response = self.desktop.post("/setup", headers={"origin": origin}, data=FORM)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.desktop.get(LAN + "/setup").status_code, 404)
        self.assertEqual(self.phone.get("/api/plants").status_code, 403)
        self.cloud.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows local credentials")
    def test_failed_login_never_echoes_input_or_enables_access(self):
        invalid = self.desktop.post("/setup", headers=ORIGIN, data={**FORM, "key": " "})
        self.assertEqual(invalid.status_code, 400)
        self.cloud.assert_not_called()
        self.cloud.return_value = httpx.Response(
            401, request=httpx.Request("POST", CHAT_URL), json={"error_description": FORM["key"]})
        bad = self.desktop.post("/setup", headers=ORIGIN, data=FORM)
        self.assertEqual(bad.status_code, 400)
        self.assertNotIn(FORM["key"], bad.text)
        self.cloud.side_effect = httpx.ConnectError(FORM["key"])
        offline = self.desktop.post("/setup", headers=ORIGIN, data=FORM)
        self.assertEqual(offline.status_code, 502)
        self.assertNotIn(FORM["key"], offline.text)
        self.assertFalse(self.app.state.recognizer.key)
        self.assertEqual(self.desktop.get("/setup/qr").status_code, 200)

    @unittest.skipUnless(os.name == "nt", "Windows local credentials")
    def test_verify_pair_identify_and_revoke(self):
        def provider(url, *, headers, json, timeout):
            self.assertEqual(url, CHAT_URL)
            self.assertEqual(headers["Authorization"], "Bearer " + FORM["key"])
            self.assertEqual(json["model"], MODEL)
            content = json["messages"][-1]["content"]
            if isinstance(content, str):
                self.assertNotIn("image", str(json))
                answer = "OK"
            else:
                self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
                answer = '{"candidates": ["番茄"], "evidence": "可见浅绿色果萼"}'
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        self.cloud.side_effect = provider
        res = self.desktop.post("/setup", headers=ORIGIN, data=FORM)
        self.assertEqual(res.status_code, 200)
        self.assertIn('src="/setup/qr"', res.text)
        self.assertIn("no-store", res.headers["cache-control"])
        self.assertEqual(self.phone.get("/api/plants").status_code, 403)
        with patch("backend.local_setup.qrcode.make", wraps=qrcode.make) as qr:
            response = self.desktop.get("/setup/qr")
            self.assertEqual(response.headers["content-type"], "image/png")
            link = qr.call_args.args[0]
        self.assertTrue(link.startswith(LAN + "/join/"))
        self.assertEqual(self.phone.get(link, follow_redirects=False).headers["location"], "/#/capture")
        self.assertEqual(self.phone.get("/setup").status_code, 404)
        self.assertEqual(self.phone.get("/api/plants").status_code, 200)
        image = io.BytesIO()
        Image.new("RGB", (10, 10), "red").save(image, "PNG")
        for mode in ("auto", "plant", "food"):
            upload = self.phone.post("/api/identify", data={"mode": mode, "request_id": mode},
                                     files={"file": ("test.png", image.getvalue(), "image/png")})
            self.assertEqual(upload.json()["candidates"][0]["slug"], "tomato")
            for value in FORM.values():
                self.assertNotIn(value, link + res.text + upload.text)
        self.assertEqual(self.cloud.await_count, 4)
        self.assertEqual(self.desktop.post("/setup/clear", headers=ORIGIN).status_code, 200)
        self.assertFalse(self.app.state.recognizer.key)
        self.assertEqual(self.phone.get("/api/me").status_code, 403)
        self.assertEqual(self.phone.get(link).status_code, 403)
        self.assertEqual(self.desktop.get("/setup/qr").status_code, 200)
        self.assertFalse(self.app.state.credentials.path.exists())

    @unittest.skipUnless(os.name == "nt", "Windows local credentials")
    def test_saved_key_survives_restart_and_can_be_removed(self):
        self.cloud.return_value = httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        self.assertFalse(self.desktop.get("/setup/instance").json()["configured"])
        self.assertEqual(self.desktop.post("/setup", headers=ORIGIN, data=FORM).status_code, 200)
        credential_path = self.app.state.credentials.path
        self.assertNotIn(FORM["key"].encode(), credential_path.read_bytes())
        other = create_app(data_dir=self.tempdir, setup_port=8000)
        with TestClient(other, base_url=LOCAL, client=("127.0.0.1", 40109)) as client:
            self.assertTrue(client.get("/setup/instance").json()["configured"])
            self.assertEqual(other.state.recognizer.key, FORM["key"])
            for url in ("/setup", "/setup/instance", "/api/plants", "/openapi.json"):
                self.assertNotIn(FORM["key"], client.get(url).text)
            self.assertEqual(client.get("/data/recognition.dpapi").status_code, 404)
            self.assertEqual(client.post("/setup/clear", headers=ORIGIN).status_code, 200)
            self.assertFalse(client.get("/setup/instance").json()["configured"])
        self.assertFalse(credential_path.exists())

    @unittest.skipUnless(os.name == "nt", "Windows local credentials")
    def test_write_failure_does_not_activate_or_echo_key(self):
        self.cloud.return_value = httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        with patch.object(self.app.state.credentials, "save", side_effect=OSError()):
            response = self.desktop.post("/setup", headers=ORIGIN, data=FORM)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(FORM["key"], response.text)
        self.assertFalse(self.desktop.get("/setup/instance").json()["configured"])

    def test_env_credential_works_in_same_server(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": FORM["key"]}):
            app = create_app(data_dir=self.tempdir, setup_port=8000)
            with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 40109)) as client:
                self.assertTrue(client.get("/setup/instance").json()["configured"])
                self.assertNotIn(FORM["key"], client.get("/setup").text)
                self.assertEqual(client.post("/setup/clear", headers=ORIGIN).status_code, 409)
                self.assertFalse(app.state.credentials.path.exists())
