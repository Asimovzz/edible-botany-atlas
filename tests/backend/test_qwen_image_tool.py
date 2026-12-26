"""Credential safety and image-response checks for the Qwen candidate helper."""

import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "qwen_image_api.py"
SPEC = importlib.util.spec_from_file_location("qwen_image_api_test_target", SCRIPT)
image_api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(image_api)

ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nm7sAAAAASUVORK5CYII="
)


class QwenImageToolTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows DPAPI is required")
    def test_protect_imports_backend_when_started_outside_project(self):
        probe = (
            "import runpy, sys; "
            f"ns = runpy.run_path({str(SCRIPT)!r}, run_name='qwen_path_probe'); "
            "payload = b'qwen-import-probe'; "
            "encrypted = ns['protect'](payload); "
            "assert ns['protect'](encrypted, decrypt=True) == payload; "
            "print('DPAPI import passed')"
        )
        with tempfile.TemporaryDirectory() as folder:
            environment = os.environ.copy()
            environment["PYTHONPATH"] = ""
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", probe],
                cwd=folder,
                env=environment,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DPAPI import passed", result.stdout)

    def test_config_is_encrypted_before_write_and_never_plaintext(self):
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch.object(image_api, "SECRET_PATH", Path(folder) / "credentials.dpapi"),
                patch.object(image_api, "protect", side_effect=lambda raw, decrypt=False: b"wrapped:" + base64.b64encode(raw)),
            ):
                image_api.save_config("ws-test-01", "test-key-long-enough-for-local-check")
                saved = image_api.SECRET_PATH.read_bytes()
            self.assertNotIn(b"test-key-long-enough", saved)
            self.assertTrue(saved.startswith(b"wrapped:"))

    def test_config_rejects_bad_workspace_and_key(self):
        for workspace, key in (
            ("ws.test", "test-key-long-enough-for-local-check"),
            ("ws-test-01", "short"),
            ("ws-test-01", "test-key-with spaces and more chars"),
        ):
            with self.subTest(workspace=workspace, key="redacted"), self.assertRaises(ValueError):
                image_api.save_config(workspace, key)

    def test_image_request_uses_beijing_workspace_and_saves_png(self):
        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return json.dumps({"data": [{"b64_json": base64.b64encode(ONE_PIXEL_PNG).decode()}]}).encode()

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.png"
            with patch.object(image_api.urllib.request, "urlopen", return_value=Reply()) as send:
                image_api.request_image("test-key-long-enough", "ws-test-01", "one plant", path)
            request = send.call_args.args[0]
            body = json.loads(request.data)
            self.assertEqual(request.full_url, "https://ws-test-01.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/images/generations")
            self.assertEqual(body["model"], "qwen-image-3.0")
            self.assertEqual(body["response_format"], "b64_json")
            self.assertEqual(body["size"], "1024x1024")
            self.assertEqual(path.read_bytes(), ONE_PIXEL_PNG)

    def test_existing_candidate_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.png"
            path.write_bytes(b"keep original")
            with patch.object(image_api.urllib.request, "urlopen") as send, self.assertRaises(FileExistsError):
                image_api.request_image("test-key-long-enough", "ws-test-01", "one plant", path)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
