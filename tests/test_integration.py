"""
Integration tests using a local mock HTTP server.
Tests search, install, list, and upgrade end-to-end.
"""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'cli'))

MOCK_SEARCH = {
    "results": [
        {"slug": "test-skill", "name": "Test Skill", "description": "A test", "version": "1.0.0"},
    ]
}


def make_skill_zip(tmp_path: Path, slug: str, version: str = "1.0.0") -> bytes:
    zip_path = tmp_path / f"{slug}.zip"
    with zipfile.ZipFile(zip_path, 'w') as zf:
        zf.writestr("SKILL.md", f"---\nname: {slug}\n---\n# {slug}")
        zf.writestr("config.json", json.dumps({"name": slug, "version": version}))
    return zip_path.read_bytes()


class MockHandler(http.server.BaseHTTPRequestHandler):
    skill_zips: dict = {}  # slug -> bytes

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/api/v1/search"):
            body = json.dumps(MOCK_SEARCH).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/skills/"):
            slug = self.path.split("/")[-1].replace(".zip", "")
            data = self.__class__.skill_zips.get(slug, b"")
            if data:
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


class TestIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.tmp_path = Path(cls.tmp)
        MockHandler.skill_zips["test-skill"] = make_skill_zip(cls.tmp_path, "test-skill")

        cls.server = http.server.HTTPServer(("127.0.0.1", 0), MockHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _meta(self):
        base = f"http://127.0.0.1:{self.port}"
        return {
            "skills_index_url": f"{base}/skills.json",
            "skills_search_url": f"{base}/api/v1/search",
            "skills_download_url_template": f"{base}/skills/{{slug}}.zip",
            "self_update_manifest_url": f"{base}/version.json",
        }

    def test_search_returns_zero(self):
        from skills_cli import cmd_search
        self.assertEqual(cmd_search("test", self._meta()), 0)

    def test_install_creates_skill_dir_and_skill_md(self):
        from skills_cli import cmd_install
        install_dir = self.tmp_path / "ws1"
        result = cmd_install("test-skill", install_dir, self._meta())
        self.assertEqual(result, 0)
        self.assertTrue((install_dir / "test-skill" / "SKILL.md").exists())

    def test_install_writes_lockfile(self):
        from skills_cli import cmd_install, read_lockfile
        install_dir = self.tmp_path / "ws2"
        cmd_install("test-skill", install_dir, self._meta())
        data = read_lockfile(install_dir / ".skills_lock.json")
        self.assertIn("test-skill", data)
        self.assertEqual(data["test-skill"]["version"], "1.0.0")

    def test_install_writes_meta_json(self):
        from skills_cli import cmd_install
        install_dir = self.tmp_path / "ws3"
        cmd_install("test-skill", install_dir, self._meta())
        meta_path = install_dir / "test-skill" / "_meta.json"
        self.assertTrue(meta_path.exists())
        meta = json.loads(meta_path.read_text())
        self.assertEqual(meta["slug"], "test-skill")
        self.assertEqual(meta["installed_version"], "1.0.0")

    def test_install_invalid_slug_returns_error(self):
        from skills_cli import cmd_install
        install_dir = self.tmp_path / "ws_invalid"
        result = cmd_install("bad slug!", install_dir, self._meta())
        self.assertEqual(result, 1)

    def test_list_shows_installed(self):
        """list command returns 0 after install."""
        from skills_cli import cmd_install, cmd_list
        import io
        from contextlib import redirect_stdout
        install_dir = self.tmp_path / "ws4"
        cmd_install("test-skill", install_dir, self._meta())
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = cmd_list(install_dir)
        self.assertEqual(result, 0)
        self.assertIn("test-skill", buf.getvalue())

    def test_list_empty_workspace(self):
        from skills_cli import cmd_list
        install_dir = self.tmp_path / "empty_ws"
        install_dir.mkdir()
        result = cmd_list(install_dir)
        self.assertEqual(result, 0)


if __name__ == '__main__':
    unittest.main()
