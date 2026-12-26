"""Start a separate local instance. Never use the real gallery or the owner's key."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[2]


class LauncherTest(unittest.TestCase):
    def test_existing_server_is_reused_by_all_entry_points(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        cmd = [sys.executable, "-X", "utf8", "scripts/serve.py", "--port", str(port)]
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, BOTANY_DATA_DIR=temp, DASHSCOPE_API_KEY="")
            server = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    self.assertIsNone(server.poll())
                    try:
                        with urlopen(url + "/setup/instance", timeout=1) as resp:
                            self.assertEqual(json.load(resp), dict(app="edible-botany-atlas",
                                             version=2, classroom=False, configured=False))
                            break
                    except (URLError, TimeoutError):
                        time.sleep(0.15)
                else:
                    self.fail("Timed out waiting for the local instance.")
                for flags in ([], ["--setup"], ["--mobile-preview"]):
                    result = subprocess.run(cmd + flags, cwd=ROOT, env=env, capture_output=True,
                                            timeout=15, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("图鉴已在运行", result.stdout)
                    if "--mobile-preview" in flags:
                        self.assertIn(url + "/mobile-preview.html", result.stdout)
                    self.assertNotIn("10048", result.stderr)
                with urlopen(url + "/setup", timeout=2) as resp:
                    self.assertIn("验证并保存", resp.read().decode())
                with urlopen(url + "/api/plants", timeout=2) as resp:
                    self.assertEqual(len(json.load(resp)), 128)
            finally:
                server.terminate()
                server.wait(timeout=8)
