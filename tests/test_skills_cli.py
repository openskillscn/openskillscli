import sys
import os
import json
import tempfile
import zipfile
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'cli'))

import unittest


class TestSlugValidation(unittest.TestCase):
    def test_valid_slug(self):
        from skills_cli import is_valid_slug
        self.assertTrue(is_valid_slug("my-skill"))
        self.assertTrue(is_valid_slug("my_skill_123"))
        self.assertTrue(is_valid_slug("abc"))

    def test_invalid_slug_empty(self):
        from skills_cli import is_valid_slug
        self.assertFalse(is_valid_slug(""))

    def test_invalid_slug_spaces(self):
        from skills_cli import is_valid_slug
        self.assertFalse(is_valid_slug("my skill"))

    def test_invalid_slug_slash(self):
        from skills_cli import is_valid_slug
        self.assertFalse(is_valid_slug("my/skill"))

    def test_invalid_slug_special_chars(self):
        from skills_cli import is_valid_slug
        self.assertFalse(is_valid_slug("my!skill"))


class TestUrlTemplate(unittest.TestCase):
    def test_fill_slug_in_template(self):
        from skills_cli import fill_url_template
        result = fill_url_template("https://example.com/skills/{slug}.zip", "my-skill")
        self.assertEqual(result, "https://example.com/skills/my-skill.zip")

    def test_slug_url_encoded(self):
        from skills_cli import fill_url_template
        result = fill_url_template("https://example.com/skills/{slug}.zip", "my skill")
        self.assertIn("my%20skill", result)

    def test_no_template_placeholder_returns_template(self):
        from skills_cli import fill_url_template
        result = fill_url_template("https://example.com/download", "my-skill")
        self.assertEqual(result, "https://example.com/download")


class TestLockfile(unittest.TestCase):
    def test_write_and_read(self):
        from skills_cli import write_lockfile, read_lockfile
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / ".skills_lock.json"
            write_lockfile(lock_path, "my-skill", "1.0.0", "https://example.com/my-skill.zip")
            data = read_lockfile(lock_path)
            self.assertIn("my-skill", data)
            self.assertEqual(data["my-skill"]["version"], "1.0.0")
            self.assertEqual(data["my-skill"]["source_url"], "https://example.com/my-skill.zip")

    def test_overwrite_updates_entry(self):
        from skills_cli import write_lockfile, read_lockfile
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / ".skills_lock.json"
            write_lockfile(lock_path, "my-skill", "1.0.0", "https://example.com/a.zip")
            write_lockfile(lock_path, "my-skill", "2.0.0", "https://example.com/b.zip")
            data = read_lockfile(lock_path)
            self.assertEqual(data["my-skill"]["version"], "2.0.0")

    def test_read_missing_lockfile_returns_empty(self):
        from skills_cli import read_lockfile
        result = read_lockfile(Path("/nonexistent/.skills_lock.json"))
        self.assertEqual(result, {})

    def test_multiple_entries(self):
        from skills_cli import write_lockfile, read_lockfile
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / ".skills_lock.json"
            write_lockfile(lock_path, "skill-a", "1.0.0", "https://example.com/a.zip")
            write_lockfile(lock_path, "skill-b", "2.0.0", "https://example.com/b.zip")
            data = read_lockfile(lock_path)
            self.assertEqual(len(data), 2)
            self.assertIn("skill-a", data)
            self.assertIn("skill-b", data)


class TestSkillZipExtract(unittest.TestCase):
    def test_extract_flat_layout(self):
        """Flat layout: SKILL.md at zip root."""
        from skills_cli import extract_skill_zip
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "test-skill.zip"
            dest_path = tmp_path / "skills" / "test-skill"
            with zipfile.ZipFile(zip_path, 'w') as zf:
                zf.writestr("SKILL.md", "---\nname: test\n---\n# Test")
                zf.writestr("config.json", '{"name": "test", "version": "1.0.0"}')
            result = extract_skill_zip(zip_path, dest_path)
            self.assertTrue(result)
            self.assertTrue((dest_path / "SKILL.md").exists())

    def test_extract_nested_layout(self):
        """Nested layout: <slug>/SKILL.md inside zip."""
        from skills_cli import extract_skill_zip
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "test-skill.zip"
            dest_path = tmp_path / "skills" / "test-skill"
            with zipfile.ZipFile(zip_path, 'w') as zf:
                zf.writestr("test-skill/SKILL.md", "---\nname: test\n---\n# Test")
            result = extract_skill_zip(zip_path, dest_path)
            self.assertTrue(result)
            self.assertTrue((dest_path / "SKILL.md").exists())

    def test_extract_missing_skill_md_fails(self):
        from skills_cli import extract_skill_zip
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "bad.zip"
            dest_path = tmp_path / "skills" / "bad"
            with zipfile.ZipFile(zip_path, 'w') as zf:
                zf.writestr("README.txt", "no SKILL.md here")
            result = extract_skill_zip(zip_path, dest_path)
            self.assertFalse(result)
            self.assertFalse(dest_path.exists())

    def test_extract_rollback_on_corrupt_zip(self):
        from skills_cli import extract_skill_zip
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "corrupt.zip"
            dest_path = tmp_path / "skills" / "corrupt"
            zip_path.write_bytes(b"not a zip file")
            result = extract_skill_zip(zip_path, dest_path)
            self.assertFalse(result)
            self.assertFalse(dest_path.exists())


class TestLoadMetadata(unittest.TestCase):
    def test_load_valid_metadata(self):
        from skills_cli import load_metadata
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            meta = {
                "skills_search_url": "https://custom.example.com/search",
                "skills_download_url_template": "https://custom.example.com/skills/{slug}.zip",
                "skills_index_url": "https://custom.example.com/skills.json",
                "self_update_manifest_url": "https://custom.example.com/version.json",
            }
            (tmp_path / "metadata.json").write_text(
                __import__('json').dumps(meta), encoding="utf-8"
            )
            result = load_metadata(tmp_path)
            self.assertEqual(result["skills_search_url"], "https://custom.example.com/search")

    def test_load_missing_metadata_returns_defaults(self):
        from skills_cli import load_metadata
        with tempfile.TemporaryDirectory() as tmp:
            result = load_metadata(Path(tmp))
            self.assertIn("skills_search_url", result)
            self.assertTrue(result["skills_search_url"].startswith("https://"))


class TestParseSearchResults(unittest.TestCase):
    def test_parse_valid_response(self):
        from skills_cli import parse_search_results
        raw = {"results": [
            {"slug": "git-helper", "name": "Git Helper", "description": "Git tools", "version": "1.0.0"},
            {"slug": "react-guide", "name": "React Guide", "description": "React", "version": "2.0.0"},
        ]}
        results = parse_search_results(raw)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["slug"], "git-helper")

    def test_parse_empty_results(self):
        from skills_cli import parse_search_results
        self.assertEqual(parse_search_results({"results": []}), [])

    def test_parse_none_returns_empty(self):
        from skills_cli import parse_search_results
        self.assertEqual(parse_search_results(None), [])

    def test_parse_malformed_returns_empty(self):
        from skills_cli import parse_search_results
        self.assertEqual(parse_search_results({"wrong_key": []}), [])

    def test_filters_entries_without_slug(self):
        from skills_cli import parse_search_results
        raw = {"results": [
            {"slug": "good-skill", "name": "Good"},
            {"name": "No Slug Here"},
        ]}
        results = parse_search_results(raw)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["slug"], "good-skill")


if __name__ == '__main__':
    unittest.main()
