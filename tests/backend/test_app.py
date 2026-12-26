"""Run with python -m unittest discover -s tests/backend."""

import base64
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app
from backend.recognition import CHAT_URL, MODEL, QwenError, QwenRecognition, parse_candidates


def photo_bytes(color="green"):
    raw = io.BytesIO()
    Image.new("RGB", (32, 28), color).save(raw, format="PNG")
    return raw.getvalue()


class ApiTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        credentials = patch.dict("os.environ", {"DASHSCOPE_API_KEY": ""})
        credentials.start()
        self.addCleanup(credentials.stop)
        self.app = create_app(data_dir=Path(temporary.name))
        manager = TestClient(self.app)
        self.client = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)

    def upload(self, request_id="photo-1", mode="auto", photo=None):
        data = {"request_id": request_id}
        if mode is not None:
            data["mode"] = mode
        return self.client.post("/api/identify", data=data,
                                files={"file": ("photo.png", photo or photo_bytes(), "image/png")})

    def test_collection(self):
        plants = self.client.get("/api/plants").json()
        self.assertEqual(len(plants), 128)
        self.assertEqual(len({p["id"] for p in plants}), len(plants))
        self.assertEqual(self.client.get("/api/me").json(), {"favorites": [], "observations": []})
        self.client.put("/api/favorites/broccoli")
        self.client.put("/api/favorites/broccoli")
        self.assertEqual(self.client.get("/api/me").json()["favorites"], ["broccoli"])
        self.client.delete("/api/favorites/broccoli")
        self.assertEqual(self.client.get("/api/me").json()["favorites"], [])

    def test_webp_content_type(self):
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
            source = Path(__file__).resolve().parents[2] / "frontend/public/images/holiday-watercolor/cabbage.webp"
            (dist / "cabbage.webp").write_bytes(source.read_bytes())
            with TestClient(create_app(data_dir=folder, dist_dir=dist)) as client:
                response = client.get("/cabbage.webp")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["content-type"], "image/webp")
                self.assertEqual(response.content, source.read_bytes())

    def test_card_integrity(self):
        cards = self.client.get("/api/plants").json()
        ids = {p["id"] for p in cards}
        names, pictures, sources = set(), set(), set()
        for p in cards:
            with self.subTest(card=p["id"]):
                for field in ("name", "latin", "family", "organ", "part", "topics", "discovery", "story", "tip"):
                    self.assertTrue(p[field], field)
                self.assertEqual(p["image"], f"/images/holiday-watercolor/{p['id']}.webp")
                path = Path(__file__).resolve().parents[2] / "frontend" / "public" / p["image"][1:]
                with Image.open(path) as photo:
                    self.assertEqual(photo.format, "WEBP")
                    self.assertEqual(photo.size, (1024, 1024))
                    photo.load()
                pictures.add(path.read_bytes())
                for name in [p["name"], *p["aliases"]]:
                    self.assertNotIn(name, names)
                    names.add(name)
                self.assertGreaterEqual(len(set(p["related"])), 2)
                self.assertTrue(set(p["related"]) <= ids - {p["id"]})
                for source in [p["source"], *p.get("additionalSources", [])]:
                    self.assertTrue(source["file"].endswith(".pdf"))
                    self.assertTrue(re.fullmatch(r"[0-9]+(?:[、–][0-9]+)*", source["pages"]))
                    sources.add(source["file"])
        self.assertEqual(len(pictures), len(cards))
        self.assertEqual(len(sources), 16)

    def test_new_and_ambiguous_plant_names(self):
        cards = self.app.state.cards
        for name, slug in (("奇异果", "kiwi"), ("毛豆", "soybean"), ("黄豆", "soybean"),
                           ("辣椒", "chili"), ("甜椒", "pepper"), ("小米", "millet"),
                           ("西柚", "grapefruit"), ("大料", "star-anise"), ("小麦", "wheat"),
                           ("糯米", "rice"), ("韭黄", "chive"), ("生姜", "ginger")):
            choice = parse_candidates([name], cards)
            self.assertEqual(choice["status"], "matched", name)
            self.assertEqual(choice["candidates"][0]["slug"], slug)
        for name in ("甘蓝", "柑橘", "芥末", "青椒", "莴苣", "豆角", "陈皮", "地瓜"):
            choice = parse_candidates([name], cards)
            self.assertEqual(choice["status"], "candidates")
            self.assertIsNone(choice["candidates"][0]["slug"])
            self.assertTrue(choice["candidates"][0]["related"])
        self.assertIsNone(parse_candidates(["豆浆"], cards)["candidates"][0]["slug"])
        self.assertEqual(self.client.put("/api/favorites/soybean").status_code, 200)
        obs = self.upload(mode="manual").json()
        saved = self.client.post("/api/observations", json={
            "photo_id": obs["photo_id"], "name": "毛豆", "slug": "soybean", "note": "豆荚"})
        self.assertEqual(saved.json()["slug"], "soybean")

    def test_private_publish_and_withdraw(self):
        self.client.get("/api/me")
        result = self.upload().json()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["candidates"], [])
        photo_id = result["photo_id"]
        payload = {"photo_id": photo_id, "name": "待定", "note": "在菜场观察", "slug": None}
        obs = self.client.post("/api/observations", json=payload).json()
        self.assertEqual(obs["id"], self.client.post("/api/observations", json=payload).json()["id"])
        photo = self.client.get(obs["photo_url"])
        self.assertEqual(photo.headers["content-type"], "image/jpeg")
        self.assertEqual(len(Image.open(io.BytesIO(photo.content)).getexif()), 0)
        url = "/api/observations/" + obs["id"]
        public_url = "/api/shared/" + obs["id"]
        owner_cookie = self.client.cookies.get("botany_session")
        self.client.cookies.clear()
        self.assertEqual(self.client.get(public_url).status_code, 404)
        self.assertEqual(self.client.get(obs["photo_url"]).status_code, 404)
        self.assertEqual(self.client.post("/api/observations", json=payload).status_code, 404)
        self.assertEqual(self.client.patch(url, json={"shared": True}).status_code, 404)
        self.client.cookies.clear()
        self.client.cookies.set("botany_session", owner_cookie)
        edit = self.client.patch(url, json={"slug": "broccoli", "name": "西兰花", "shared": True})
        self.assertEqual(edit.json()["name"], "西兰花")
        history = self.client.get(url + "/history").json()
        self.assertEqual(history["revisions"][0]["previous_name"], "待定")
        self.assertEqual(history["prediction"]["status"], "unavailable")
        self.client.cookies.clear()
        self.assertEqual(self.client.get(url + "/history").status_code, 404)
        self.assertEqual(self.client.get("/api/gallery").json()[0]["id"], obs["id"])
        self.assertEqual(self.client.get(public_url).json()["slug"], "broccoli")
        self.assertEqual(self.client.get(obs["photo_url"]).status_code, 200)
        self.client.cookies.set("botany_session", owner_cookie)
        self.client.patch(url, json={"shared": False})
        self.client.cookies.clear()
        self.assertEqual(self.client.get(public_url).status_code, 404)
        self.assertEqual(self.client.get(obs["photo_url"]).status_code, 404)
        self.assertEqual(self.client.get("/api/gallery").json(), [])

    def test_recognition_retry(self):
        self.client.get("/api/me")
        provider = self.app.state.recognizer
        success = {"status": "matched", "message": "已识别", "candidates": [
            {"name": "土豆", "slug": "potato"}]}
        error = {"status": "error", "message": "超时", "candidates": []}
        with patch.object(provider, "identify", AsyncMock(side_effect=[error, success])) as call:
            first, second, third = (self.upload().json() for _ in range(3))
            self.assertEqual(first["status"], "error")
            self.assertEqual(first["photo_id"], second["photo_id"])
            self.assertEqual(second, third)
            self.assertEqual(call.await_count, 2)
        self.assertEqual(self.upload(mode="manual").status_code, 409)
        self.assertEqual(self.upload(photo=photo_bytes("red")).status_code, 409)
        self.assertEqual(self.upload("invalid", photo=b"wrong format").status_code, 415)

    def test_auto_default_and_old_photo_modes_share_one_prompt(self):
        provider = self.app.state.recognizer
        prediction = {"status": "unknown", "message": "未能识别", "candidates": []}
        with patch.object(provider, "identify", AsyncMock(return_value=prediction)) as cloud:
            for mode in (None, "auto", "plant", "food"):
                with self.subTest(mode=mode):
                    response = self.upload(request_id=f"test-{mode}", mode=mode)
                    self.assertEqual(response.json()["status"], "unknown")
                    self.assertEqual(cloud.await_args.args[1], "auto")
            self.assertEqual(cloud.await_count, 4)

    def test_manual_record_uses_no_provider(self):
        provider = self.app.state.recognizer
        with patch.object(provider, "identify", new_callable=AsyncMock) as cloud:
            data = self.upload(mode="manual").json()
            self.assertEqual(data["status"], "manual")
            self.assertEqual(data["candidates"], [])
            response = self.client.post("/api/observations", json={
                "photo_id": data["photo_id"], "name": "马铃薯", "slug": "potato",
            })
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["shared"])
            cloud.assert_not_awaited()

    def test_provider_mapping(self):
        cards = self.app.state.cards
        self.assertEqual(parse_candidates(["土豆"], cards)["candidates"][0]["slug"], "potato")
        self.assertEqual(parse_candidates(["土豆", "马铃薯"], cards)["status"], "matched")
        self.assertEqual(parse_candidates(["土豆", "甘薯"], cards)["status"], "candidates")
        broad = parse_candidates(["甘蓝"], cards)
        self.assertEqual(broad["status"], "candidates")
        self.assertIsNone(broad["candidates"][0]["slug"])
        self.assertEqual(set(broad["candidates"][0]["related"]), {"broccoli", "cauliflower", "cabbage", "brussels", "kale", "kohlrabi"})
        self.assertEqual(parse_candidates([], cards)["status"], "unknown")
        self.assertEqual(parse_candidates(["银杏"], cards)["candidates"][0]["slug"], "ginkgo")
        self.assertIsNone(parse_candidates(["水杉"], cards)["candidates"][0]["slug"])


class ProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_text_check_and_one_automatic_photo_prompt(self):
        calls = []

        def handler(request):
            self.assertEqual(str(request.url), CHAT_URL)
            self.assertEqual(request.headers["authorization"], "Bearer demo-key")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "qwen3.8-max")
            self.assertIs(body["enable_thinking"], False)
            content = body["messages"][-1]["content"]
            calls.append(content)
            if isinstance(content, str):
                self.assertLessEqual(body["max_tokens"], 8)
                answer = "OK"
            else:
                self.assertEqual(body["response_format"], {"type": "json_object"})
                self.assertIn("JSON", body["messages"][0]["content"])
                self.assertEqual(content[0]["type"], "image_url")
                data = content[0]["image_url"]["url"]
                self.assertTrue(data.startswith("data:image/jpeg;base64,"))
                self.assertEqual(base64.b64decode(data.split(",")[1]), b"test-image")
                answer = json.dumps({"candidates": ["西红柿"], "evidence": "果顶有绿色星状萼片。"})
            return httpx.Response(200, json={"id": "chatcmpl-test", "choices": [
                {"message": {"content": answer, "reasoning_content": "private-data"}, "finish_reason": "stop"}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "demo-key"}):
                provider = QwenRecognition(http)
            await provider.verify()
            cards = [{"id": "tomato", "name": "番茄", "aliases": ["西红柿"]}]
            output = await provider.identify(b"test-image", "auto", cards)
            self.assertEqual(output["status"], "matched")
            self.assertEqual(output["candidates"][0]["slug"], "tomato")
            self.assertEqual(output["provider_request_id"], "chatcmpl-test")
            self.assertEqual(output["model"], MODEL)
            self.assertIn("星状萼片", output["evidence"])
            self.assertNotIn("private-data", str(output))
            self.assertNotIn("score", output["candidates"][0])
            self.assertIsInstance(calls[0], str)
            self.assertEqual(len(calls), 2)
            self.assertIn("叶序", calls[1][1]["text"])
            self.assertIn("切面", calls[1][1]["text"])

    async def test_missing_key_and_manual_mode_never_send_a_photo(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected request"))) as http:
            result = await QwenRecognition(http, api_key="").identify(b"photo", "auto", [])
            self.assertEqual(result["status"], "unavailable")
            self.assertIn("手动填写", result["message"])
            self.assertNotRegex(result["message"], "密钥|配置|千问|百炼|API")
            with self.assertRaises(ValueError):
                await QwenRecognition(http, api_key="demo-key").identify(b"photo", "manual", [])

    async def test_setup_diagnostics_and_photo_timeout(self):
        def timeout(request):
            raise httpx.ReadTimeout("do-not-return")

        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as http:
            provider = QwenRecognition(http, api_key="demo-key")
            with self.assertRaisesRegex(QwenError, "千问响应超时"):
                await provider.verify()
            output = await provider.identify(b"photo", "auto", [])
            self.assertEqual(output["status"], "error")
            self.assertIn("超时", output["message"])
            self.assertNotRegex(str(output), "千问|do-not-return|demo-key")

    async def test_unknown_malformed_and_cloud_errors(self):
        def reply(text):
            return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})

        responses = [
            reply('{"candidates": [], "evidence": "照片模糊"}'),
            reply("not-json"),
            reply('{"candidates": "番茄"}'),
            reply('{"candidates": [null]}'),
            httpx.Response(401, text="do-not-return"),
            httpx.Response(403),
            httpx.Response(429),
            httpx.Response(503),
        ]
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: responses.pop(0))) as http:
            provider = QwenRecognition(http, api_key="demo-key")
            first = await provider.identify(b"photo", "auto", [])
            self.assertEqual(first["status"], "unknown")
            for _ in range(len(responses)):
                output = await provider.identify(b"photo", "auto", [])
                self.assertEqual(output["status"], "error")
                self.assertIn("手动填写", output["message"])
                self.assertNotRegex(str(output), "千问|百炼|配置|密钥|API|模型|配额|do-not-return|demo-key")
