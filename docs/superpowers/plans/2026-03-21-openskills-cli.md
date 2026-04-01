# OpenSkills CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建 `openskills` CLI 工具及其安装脚本体系，供 Claude Code 用户通过 `curl | bash` 安装，支持 skills 的搜索、安装、升级和管理。

**Architecture:** 引导脚本（`install.sh`）从阿里云 OSS 下载 tarball，解压后执行内部安装器将 Python CLI 部署到 `~/.openskills/`，并在 `~/.local/bin/openskills` 放置 wrapper。CLI 通过 `metadata.json` 读取后端地址，支持本地缓存 fallback，使用 `threading.Thread(daemon=True)` 后台检查更新（main 结束前 join 最多 2 秒）。

**Tech Stack:** Python 3 标准库（无第三方依赖）、Bash、tar.gz、Python `unittest`

---

## 文件结构

| 文件 | 职责 |
|------|------|
| `install.sh` | 引导脚本：下载 tarball，委托内部安装器 |
| `cli/install.sh` | 内部安装器：部署 CLI、skill、处理 flags |
| `cli/skills_cli.py` | 主 CLI：命令解析、search/install/list/upgrade/publish/self-upgrade/version |
| `cli/skills_upgrade.py` | 升级模块：版本比较、下载、文件替换、re-exec |
| `cli/version.json` | `{"version": "2026.3.21"}` |
| `cli/metadata.json` | 后端 API URLs 配置 |
| `cli/skill/SKILL.md` | find-skills 默认 skill 内容 |
| `cli/skill/SKILL.preference.md` | 平台偏好 skill 内容 |
| `scripts/release.sh` | 打包并上传到阿里云 OSS |
| `tests/test_upgrade.py` | skills_upgrade.py 单元测试 |
| `tests/test_skills_cli.py` | skills_cli.py 单元 + 集成测试 |

---

## Task 1: 项目骨架 + 配置文件

**Files:**
- Create: `cli/version.json`
- Create: `cli/metadata.json`
- Create: `tests/__init__.py`

- [ ] **Step 1: 创建目录和配置文件**

```bash
mkdir -p cli/skill tests

cat > cli/version.json << 'EOF'
{
  "version": "2026.3.21"
}
EOF

cat > cli/metadata.json << 'EOF'
{
  "skills_index_url": "https://api.openskills.cn/skills.json",
  "skills_search_url": "https://api.openskills.cn/api/v1/search",
  "skills_download_url_template": "https://oss.openskills.cn/skills/{slug}.zip",
  "self_update_manifest_url": "https://oss.openskills.cn/version.json"
}
EOF

touch tests/__init__.py
```

- [ ] **Step 2: 提交**

```bash
git add cli/version.json cli/metadata.json tests/__init__.py
git commit -m "chore: add version, metadata config and test directory"
```

---

## Task 2: skills_upgrade.py — 升级模块（TDD）

**Files:**
- Create: `cli/skills_upgrade.py`
- Create: `tests/test_upgrade.py`

先写测试，再实现。

- [ ] **Step 1: 写失败测试**

创建 `tests/test_upgrade.py`：

```python
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'cli'))

import unittest


class TestVersionCompare(unittest.TestCase):
    def test_newer_version_detected(self):
        from skills_upgrade import is_newer_version
        self.assertTrue(is_newer_version("2026.3.21", "2026.3.9"))

    def test_same_version_not_newer(self):
        from skills_upgrade import is_newer_version
        self.assertFalse(is_newer_version("2026.3.21", "2026.3.21"))

    def test_older_version_not_newer(self):
        from skills_upgrade import is_newer_version
        self.assertFalse(is_newer_version("2026.3.1", "2026.3.21"))

    def test_different_month(self):
        from skills_upgrade import is_newer_version
        self.assertTrue(is_newer_version("2026.4.1", "2026.3.21"))

    def test_parse_version_tuple(self):
        from skills_upgrade import parse_version
        self.assertEqual(parse_version("2026.3.21"), (2026, 3, 21))
        self.assertEqual(parse_version("2026.3.9"), (2026, 3, 9))

    def test_malformed_version_returns_zero(self):
        from skills_upgrade import parse_version
        self.assertEqual(parse_version("bad"), (0,))
        self.assertEqual(parse_version(""), (0,))


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 运行，确认失败**

```bash
python3 -m unittest tests.test_upgrade -v
```

预期：`ModuleNotFoundError: No module named 'skills_upgrade'`

- [ ] **Step 3: 实现 skills_upgrade.py**

创建 `cli/skills_upgrade.py`：

```python
#!/usr/bin/env python3
"""Skills and CLI upgrade utilities for openskills."""

import json
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Optional, Tuple


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Parse 'YYYY.M.D' version string into a comparable tuple of ints."""
    try:
        return tuple(int(x) for x in str(version_str).strip().split('.'))
    except (ValueError, AttributeError):
        return (0,)


def is_newer_version(remote: str, local: str) -> bool:
    """Return True if remote version is strictly newer than local."""
    return parse_version(remote) > parse_version(local)


def fetch_json(url: str, timeout: int = 5) -> Optional[dict]:
    """Fetch JSON from URL. Returns None on any error."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "openskills-cli"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def download_bytes(url: str, timeout: int = 30) -> Optional[bytes]:
    """Download URL content as bytes. Returns None on error."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "openskills-cli"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def cmd_upgrade(
    cli_home: Path,
    manifest_url: str,
    current_version: str,
    dry_run: bool = False,
) -> int:
    """
    Self-upgrade the CLI.
    Returns: 0=upgraded ok, 1=error, 2=already up to date.
    On success, re-execs the current command with the new binary.
    """
    print(f"Checking for updates...")
    manifest = fetch_json(manifest_url, timeout=10)
    if not manifest:
        print("Error: could not fetch update manifest.", file=sys.stderr)
        return 1

    remote_version = manifest.get("version", "")
    if not remote_version:
        print("Error: manifest missing 'version' field.", file=sys.stderr)
        return 1

    if not is_newer_version(remote_version, current_version):
        print(f"Already up to date ({current_version}).")
        return 2

    print(f"Updating {current_version} → {remote_version}")
    if dry_run:
        print("[dry-run] would download and install update.")
        return 0

    tarball_url = manifest.get("download_url", "")
    if not tarball_url:
        print("Error: manifest missing 'download_url' field.", file=sys.stderr)
        return 1

    data = download_bytes(tarball_url, timeout=60)
    if data is None:
        print("Error: download failed.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        tarball = tmp_path / "update.tar.gz"
        tarball.write_bytes(data)

        try:
            with tarfile.open(tarball, "r:gz") as tf:
                tf.extractall(tmp_path)
        except Exception as e:
            print(f"Error: failed to extract update: {e}", file=sys.stderr)
            return 1

        # Find cli directory inside the extracted tarball
        cli_src = tmp_path / "cli"
        if not cli_src.is_dir():
            candidates = [d for d in tmp_path.iterdir() if (d / "skills_cli.py").exists()]
            if not candidates:
                print("Error: could not find CLI files in update package.", file=sys.stderr)
                return 1
            cli_src = candidates[0]

        for src_file in cli_src.iterdir():
            if src_file.is_file():
                shutil.copy2(src_file, cli_home / src_file.name)

    print(f"Updated to {remote_version}.")

    # Re-exec with the updated binary
    new_cli = cli_home / "skills_cli.py"
    if new_cli.exists() and os.environ.get("OPENSKILLS_SELF_UPGRADE_REEXEC") != "1":
        env = os.environ.copy()
        env["OPENSKILLS_SELF_UPGRADE_REEXEC"] = "1"
        os.execve(sys.executable, [sys.executable, str(new_cli)] + sys.argv[1:], env)

    return 0
```

- [ ] **Step 4: 运行测试，确认通过**

```bash
python3 -m unittest tests.test_upgrade -v
```

预期：6 个测试全部 PASS

- [ ] **Step 5: 提交**

```bash
git add cli/skills_upgrade.py tests/test_upgrade.py
git commit -m "feat: add upgrade module with version comparison (TDD)"
```

---

## Task 3: skills_cli.py — 纯工具函数（TDD，不含命令实现）

**Files:**
- Create: `cli/skills_cli.py`（仅常量 + 工具函数，不含任何 `cmd_*` 或 `main`）
- Create: `tests/test_skills_cli.py`

- [ ] **Step 1: 写工具函数的失败测试**

创建 `tests/test_skills_cli.py`：

```python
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
            # Destination should be cleaned up on failure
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


if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: 运行，确认失败**

```bash
python3 -m unittest tests.test_skills_cli -v
```

预期：`ModuleNotFoundError: No module named 'skills_cli'`

- [ ] **Step 3: 实现纯工具函数（不含 cmd_* 和 main）**

创建 `cli/skills_cli.py`（**仅到 `check_update_background` 为止**）：

```python
#!/usr/bin/env python3
"""openskills CLI — Skills distribution tool for Claude Code users."""

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

# ── Constants ──────────────────────────────────────────────────────────────────

CLI_HOME = Path("~/.openskills").expanduser()
LOCAL_BIN = Path("~/.local/bin").expanduser()
DEFAULT_INSTALL_DIR = Path("skills")
LOCKFILE_NAME = ".skills_lock.json"
VERSION_FILE = "version.json"
METADATA_FILE = "metadata.json"
CONFIG_FILE = "config.json"
META_FILE = "_meta.json"
LOCK_FILE = ".lock"

DEFAULT_METADATA = {
    "skills_index_url": "https://api.openskills.cn/skills.json",
    "skills_search_url": "https://api.openskills.cn/api/v1/search",
    "skills_download_url_template": "https://oss.openskills.cn/skills/{slug}.zip",
    "self_update_manifest_url": "https://oss.openskills.cn/version.json",
}

# ── Utility functions ──────────────────────────────────────────────────────────

def is_valid_slug(slug: str) -> bool:
    """Validate skill slug: alphanumeric, hyphens, underscores only."""
    return bool(slug) and bool(re.match(r'^[a-zA-Z0-9_-]+$', slug))


def fill_url_template(template: str, slug: str) -> str:
    """Replace {slug} in URL template with URL-encoded slug."""
    return template.replace("{slug}", urllib.parse.quote(slug, safe=""))


def load_version(cli_home: Path) -> str:
    """Load CLI version from version.json."""
    version_path = cli_home / VERSION_FILE
    if not version_path.exists():
        return "0.0.0"
    try:
        data = json.loads(version_path.read_text(encoding="utf-8"))
        return data.get("version", "0.0.0")
    except Exception:
        return "0.0.0"


def load_metadata(cli_home: Path) -> dict:
    """Load metadata.json, falling back to defaults for missing keys."""
    meta_path = cli_home / METADATA_FILE
    result = DEFAULT_METADATA.copy()
    if not meta_path.exists():
        return result
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        result.update({k: v for k, v in data.items() if isinstance(v, str) and v.strip()})
    except Exception:
        pass
    return result


def read_lockfile(lock_path: Path) -> Dict[str, dict]:
    """Read .skills_lock.json. Returns empty dict if missing or invalid."""
    if not lock_path.exists():
        return {}
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_lockfile(lock_path: Path, slug: str, version: str, source_url: str) -> None:
    """Write or update a skill entry in the lockfile."""
    data = read_lockfile(lock_path)
    data[slug] = {
        "version": version,
        "source_url": source_url,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    lock_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fetch_json(url: str, timeout: int = 10) -> Optional[dict]:
    """Fetch JSON from URL. Returns None on any error."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "openskills-cli"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def download_bytes(url: str, timeout: int = 30) -> Optional[bytes]:
    """Download URL content as bytes. Returns None on error."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "openskills-cli"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def extract_skill_zip(zip_path: Path, dest_path: Path) -> bool:
    """
    Extract a skill zip to dest_path. Returns True on success.
    Validates that SKILL.md exists. Rolls back dest_path on failure.
    Supports flat layout (SKILL.md) and nested layout (<slug>/SKILL.md).
    """
    if dest_path.exists():
        shutil.rmtree(dest_path)
    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            names = zf.namelist()
            has_skill_md = any(
                n == "SKILL.md" or n.endswith("/SKILL.md")
                for n in names
            )
            if not has_skill_md:
                return False

            dest_path.mkdir(parents=True, exist_ok=True)
            for member in names:
                parts = Path(member).parts
                # Strip leading directory component for nested layouts
                out_rel = Path(*parts[1:]) if len(parts) > 1 else Path(member)
                out_path = dest_path / out_rel
                if member.endswith("/"):
                    out_path.mkdir(parents=True, exist_ok=True)
                else:
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(zf.read(member))
        return True
    except Exception:
        if dest_path.exists():
            shutil.rmtree(dest_path)
        return False


def write_meta_json(dest_path: Path, slug: str, version: str, source_url: str) -> None:
    """Write _meta.json into an installed skill directory."""
    meta = {
        "slug": slug,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "installed_version": version,
        "source_url": source_url,
    }
    (dest_path / META_FILE).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def acquire_lock(lock_dir: Path) -> Optional[Path]:
    """Create a lockfile in lock_dir. Returns lock path, or None if locked."""
    lock_path = lock_dir / LOCK_FILE
    try:
        if lock_path.exists():
            age = time.time() - lock_path.stat().st_mtime
            if age < 30:
                return None
        lock_path.touch()
        return lock_path
    except Exception:
        return None


def release_lock(lock_path: Optional[Path]) -> None:
    """Remove the lockfile."""
    if lock_path and lock_path.exists():
        try:
            lock_path.unlink()
        except Exception:
            pass


def check_update_background(manifest_url: str, current_version: str) -> threading.Thread:
    """
    Check for CLI updates in a daemon thread.
    Returns the thread so callers can join(timeout=2) before exiting.
    """
    from skills_upgrade import is_newer_version, fetch_json as ug_fetch

    def _check():
        try:
            manifest = ug_fetch(manifest_url, timeout=2)
            if manifest:
                remote = manifest.get("version", "")
                if remote and is_newer_version(remote, current_version):
                    print(
                        f"\n[openskills] 新版本可用: {remote}，"
                        f"运行 openskills self-upgrade 升级",
                        file=sys.stderr,
                    )
        except Exception:
            pass

    t = threading.Thread(target=_check, daemon=True)
    t.start()
    return t
```

- [ ] **Step 4: 运行测试，确认通过**

```bash
python3 -m unittest tests.test_skills_cli -v
```

预期：全部测试 PASS

- [ ] **Step 5: 提交**

```bash
git add cli/skills_cli.py tests/test_skills_cli.py
git commit -m "feat: add core CLI utilities with tests (TDD)"
```

---

## Task 4: skills_cli.py — 命令实现（search / install / list / upgrade）

**Files:**
- Modify: `cli/skills_cli.py`（追加 `parse_search_results`、`cmd_*`、`main`）
- Modify: `tests/test_skills_cli.py`（追加命令级测试）

- [ ] **Step 1: 写命令函数的失败测试**

在 `tests/test_skills_cli.py` 末尾追加：

```python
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
```

- [ ] **Step 2: 运行，确认失败**

```bash
python3 -m unittest tests.test_skills_cli.TestParseSearchResults -v
```

预期：`ImportError: cannot import name 'parse_search_results' from 'skills_cli'`

- [ ] **Step 3: 追加命令函数和 main 到 skills_cli.py**

在 `cli/skills_cli.py` 末尾追加以下内容（不替换已有代码）：

```python
# ── Command implementations ────────────────────────────────────────────────────

def parse_search_results(raw: Optional[dict]) -> List[dict]:
    """Parse search API response into list of skill dicts."""
    if not raw or not isinstance(raw, dict):
        return []
    results = raw.get("results", [])
    if not isinstance(results, list):
        return []
    return [r for r in results if isinstance(r, dict) and r.get("slug")]


def cmd_search(keyword: str, metadata: dict) -> int:
    """Search for skills by keyword. Returns exit code."""
    search_url = metadata["skills_search_url"]
    url = f"{search_url}?q={urllib.parse.quote(keyword)}"
    print(f"Searching for '{keyword}'...")

    raw = fetch_json(url)
    if raw is None:
        # Fallback to local index
        index_path = CLI_HOME / "skills_index.local.json"
        if index_path.exists():
            print("[openskills] 网络不可用，使用本地缓存索引")
            try:
                local_data = json.loads(index_path.read_text(encoding="utf-8"))
                raw = {"results": [
                    s for s in local_data.get("skills", [])
                    if keyword.lower() in s.get("name", "").lower()
                    or keyword.lower() in s.get("description", "").lower()
                ]}
            except Exception:
                raw = None

    if raw is None:
        print("Error: search failed and no local cache available.", file=sys.stderr)
        return 1

    results = parse_search_results(raw)
    if not results:
        print(f"No skills found for '{keyword}'.")
        return 0

    print(f"\nFound {len(results)} skill(s):\n")
    for r in results:
        slug = r.get("slug", "")
        name = r.get("name", slug)
        desc = r.get("description", "")
        ver = r.get("version", "")
        print(f"  {slug:<30} {ver:<10} {name}")
        if desc:
            print(f"  {'':30} {desc}")
        print()
    return 0


def cmd_install(slug: str, install_dir: Path, metadata: dict, global_install: bool = False) -> int:
    """Install a skill by slug. Acquires lock. Returns exit code."""
    if not is_valid_slug(slug):
        print(f"Error: invalid slug '{slug}'.", file=sys.stderr)
        return 1

    if global_install:
        dest_dir = Path("~/.claude/plugins/cache").expanduser() / slug
        lock_dir = CLI_HOME
    else:
        dest_dir = install_dir / slug
        lock_dir = install_dir
    lock_dir.mkdir(parents=True, exist_ok=True)

    lock = acquire_lock(lock_dir)
    if lock is None:
        print("Error: another openskills operation is in progress.", file=sys.stderr)
        return 1

    lock_path = lock_dir / LOCKFILE_NAME
    try:
        print(f"Installing {slug}...")
        download_url = fill_url_template(metadata["skills_download_url_template"], slug)
        data = download_bytes(download_url)
        if data is None:
            print(f"Error: failed to download '{slug}'.", file=sys.stderr)
            return 1

        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / f"{slug}.zip"
            zip_path.write_bytes(data)
            if not extract_skill_zip(zip_path, dest_dir):
                print(f"Error: invalid skill package (missing SKILL.md).", file=sys.stderr)
                return 1

        version = "unknown"
        config_path = dest_dir / CONFIG_FILE
        if config_path.exists():
            try:
                cfg = json.loads(config_path.read_text(encoding="utf-8"))
                version = cfg.get("version", "unknown")
            except Exception:
                pass

        write_meta_json(dest_dir, slug, version, download_url)
        write_lockfile(lock_path, slug, version, download_url)
        print(f"Installed {slug} ({version}) → {dest_dir}")
        return 0
    finally:
        release_lock(lock)


def cmd_list(install_dir: Path) -> int:
    """List installed skills in install_dir. Returns exit code."""
    lock_path = install_dir / LOCKFILE_NAME
    data = read_lockfile(lock_path)
    if not data:
        print("No skills installed in current workspace.")
        print(f"  (lockfile: {lock_path})")
        return 0
    print(f"Installed skills ({len(data)}):\n")
    for slug, info in sorted(data.items()):
        ver = info.get("version", "unknown")
        installed_at = info.get("installed_at", "")[:10]
        print(f"  {slug:<30} {ver:<10} {installed_at}")
    return 0


def cmd_upgrade_skills(slug: Optional[str], install_dir: Path, metadata: dict) -> int:
    """Upgrade one or all installed skills. Returns exit code."""
    lock_path = install_dir / LOCKFILE_NAME
    data = read_lockfile(lock_path)
    if not data:
        print("No skills installed.")
        return 0

    if slug:
        if slug not in data:
            print(f"Error: '{slug}' not found in installed skills.", file=sys.stderr)
            return 1
        targets = {slug: data[slug]}
    else:
        targets = dict(data)

    upgraded = 0
    for s, info in targets.items():
        # Check remote version before reinstalling
        config_url = info.get("source_url", "").replace(".zip", "/config.json")
        current_ver = info.get("version", "0.0.0")
        remote_cfg = fetch_json(config_url, timeout=5) if config_url else None
        remote_ver = remote_cfg.get("version", "") if remote_cfg else ""

        from skills_upgrade import is_newer_version
        if remote_ver and not is_newer_version(remote_ver, current_ver):
            print(f"  {s}: already up to date ({current_ver})")
            continue

        print(f"  Upgrading {s} ({current_ver} → {remote_ver or 'latest'})...")
        result = cmd_install(s, install_dir, metadata)
        if result == 0:
            upgraded += 1

    print(f"\nUpgraded {upgraded}/{len(targets)} skill(s).")
    return 0


def cmd_self_upgrade(cli_home: Path, metadata: dict, current_version: str) -> int:
    """Upgrade the CLI itself. Acquires lock. Re-execs on success."""
    from skills_upgrade import cmd_upgrade as run_upgrade
    lock = acquire_lock(cli_home)
    if lock is None:
        print("Error: another openskills operation is in progress.", file=sys.stderr)
        return 1
    try:
        return run_upgrade(cli_home, metadata["self_update_manifest_url"], current_version)
    finally:
        release_lock(lock)


# ── Main entry point ───────────────────────────────────────────────────────────

def main() -> int:
    import argparse

    cli_home = CLI_HOME
    version = load_version(cli_home)
    metadata = load_metadata(cli_home)

    # Background update check
    update_thread = None
    if not os.environ.get("OPENSKILLS_SKIP_UPGRADE_CHECK"):
        update_thread = check_update_background(metadata["self_update_manifest_url"], version)

    parser = argparse.ArgumentParser(
        prog="openskills",
        description="OpenSkills — Skills distribution tool for Claude Code",
    )
    parser.add_argument("--version", action="store_true", help="Show version")
    sub = parser.add_subparsers(dest="command")

    p_search = sub.add_parser("search", help="Search for skills")
    p_search.add_argument("keyword", help="Search keyword")

    p_install = sub.add_parser("install", help="Install a skill")
    p_install.add_argument("slug", help="Skill slug")
    p_install.add_argument("--global", dest="global_install", action="store_true",
                           help="Install globally (~/.claude/plugins/cache/)")
    p_install.add_argument("--dir", default="skills",
                           help="Install directory (default: ./skills)")

    p_list = sub.add_parser("list", help="List installed skills")
    p_list.add_argument("--dir", default="skills",
                        help="Skills directory (default: ./skills)")

    p_upgrade = sub.add_parser("upgrade", help="Upgrade installed skills")
    p_upgrade.add_argument("slug", nargs="?", help="Skill slug (omit to upgrade all)")
    p_upgrade.add_argument("--dir", default="skills",
                           help="Skills directory (default: ./skills)")

    p_publish = sub.add_parser("publish", help="Publish a skill (coming soon)")
    p_publish.add_argument("path", help="Path to skill directory")

    sub.add_parser("self-upgrade", help="Upgrade the openskills CLI itself")
    sub.add_parser("version", help="Show version")

    args = parser.parse_args()

    try:
        if args.command == "search":
            return cmd_search(args.keyword, metadata)
        elif args.command == "install":
            return cmd_install(args.slug, Path(args.dir).resolve(), metadata,
                               getattr(args, "global_install", False))
        elif args.command == "list":
            return cmd_list(Path(args.dir).resolve())
        elif args.command == "upgrade":
            return cmd_upgrade_skills(args.slug, Path(args.dir).resolve(), metadata)
        elif args.command == "publish":
            print("[openskills] publish: 后端尚未就绪，敬请期待。")
            return 0
        elif args.command == "self-upgrade":
            return cmd_self_upgrade(cli_home, metadata, version)
        elif args.command == "version" or args.version:
            print(f"openskills {version}")
            return 0
        else:
            parser.print_help()
            return 0
    finally:
        # Give background update check a chance to print its notice
        if update_thread is not None:
            update_thread.join(timeout=2)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: 运行所有测试**

```bash
python3 -m unittest discover -s tests -v
```

预期：全部测试 PASS

- [ ] **Step 5: 提交**

```bash
git add cli/skills_cli.py tests/test_skills_cli.py
git commit -m "feat: add search/install/list/upgrade commands"
```

---

## Task 5: cli/install.sh — 内部安装器

**Files:**
- Create: `cli/install.sh`

- [ ] **Step 1: 创建内部安装器**

```bash
cat > cli/install.sh << 'HEREDOC'
#!/usr/bin/env bash
set -euo pipefail

MODE="all"
SKILLS_PREF="default"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --cli-only)   MODE="cli";        shift ;;
    --skill-only) MODE="skill";      shift ;;
    --no-skills)  SKILLS_PREF="off"; shift ;;
    -h|--help)
      cat <<'USAGE'
Usage: install.sh [--cli-only|--skill-only] [--no-skills]

  (no flags)     Install CLI + workspace skill (default)
  --cli-only     Install CLI only, skip workspace skill
  --skill-only   Install workspace skill only (CLI not required)
  --no-skills    Install CLI, skip workspace skill
USAGE
      exit 0 ;;
    *) echo "Error: unknown argument: $1" >&2; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Support two archive layouts:
# 1) install.sh inside cli/: ./skills_cli.py is a sibling
# 2) install.sh at root: ./cli/skills_cli.py
if [[ -f "${SCRIPT_DIR}/skills_cli.py" ]]; then
  CLI_SRC="${SCRIPT_DIR}"
  SKILL_SRC="${SCRIPT_DIR}/skill"
else
  CLI_SRC="${SCRIPT_DIR}/cli"
  SKILL_SRC="${SCRIPT_DIR}/cli/skill"
fi

INSTALL_BASE="${HOME}/.openskills"
BIN_DIR="${HOME}/.local/bin"
WRAPPER="${BIN_DIR}/openskills"
FIND_SKILL_DIR="${HOME}/.claude/plugins/workspace/skills/find-skills"
PREF_SKILL_DIR="${HOME}/.claude/plugins/workspace/skills/openskills-preference"

install_cli() {
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required. Install it first:" >&2
    echo "  macOS:  brew install python3" >&2
    echo "  Ubuntu: sudo apt install python3" >&2
    exit 1
  fi

  mkdir -p "${INSTALL_BASE}" "${BIN_DIR}"
  cp "${CLI_SRC}/skills_cli.py"     "${INSTALL_BASE}/skills_cli.py"
  cp "${CLI_SRC}/skills_upgrade.py" "${INSTALL_BASE}/skills_upgrade.py"
  cp "${CLI_SRC}/version.json"      "${INSTALL_BASE}/version.json"
  cp "${CLI_SRC}/metadata.json"     "${INSTALL_BASE}/metadata.json"
  chmod +x "${INSTALL_BASE}/skills_cli.py"

  cat > "${WRAPPER}" << 'WRAPPER_EOF'
#!/usr/bin/env bash
set -euo pipefail
CLI="${HOME}/.openskills/skills_cli.py"
if [[ ! -f "${CLI}" ]]; then
  echo "Error: openskills CLI not found at ${CLI}" >&2
  echo "Re-run: curl -fsSL <url>/install.sh | bash" >&2
  exit 1
fi
exec python3 "${CLI}" "$@"
WRAPPER_EOF
  chmod +x "${WRAPPER}"
}

install_skill() {
  local find_src="${SKILL_SRC}/SKILL.md"
  local pref_src="${SKILL_SRC}/SKILL.preference.md"

  if [[ -f "${find_src}" ]]; then
    mkdir -p "${FIND_SKILL_DIR}"
    cp "${find_src}" "${FIND_SKILL_DIR}/SKILL.md"
    echo "  skill: ${FIND_SKILL_DIR}/SKILL.md"
  else
    echo "Warn: find-skills template not found; skipped." >&2
  fi

  if [[ -f "${pref_src}" ]]; then
    mkdir -p "${PREF_SKILL_DIR}"
    cp "${pref_src}" "${PREF_SKILL_DIR}/SKILL.md"
    echo "  skill: ${PREF_SKILL_DIR}/SKILL.md"
  fi
}

check_path() {
  if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo ""
    echo "  ⚠  ${BIN_DIR} is not in your PATH."
    echo "  Add to ~/.zshrc or ~/.bashrc:"
    echo '      export PATH="${HOME}/.local/bin:${PATH}"'
    echo "  Then: source ~/.zshrc"
  fi
}

# ── Main install logic ─────────────────────────────────────────────────────────

if [[ "${MODE}" == "all" || "${MODE}" == "cli" ]]; then
  install_cli
fi

if [[ "${MODE}" == "all" || "${MODE}" == "skill" ]]; then
  if [[ "${SKILLS_PREF}" != "off" ]]; then
    install_skill
  else
    echo "  skill: skipped (--no-skills)"
  fi
fi

# --skill-only: note if CLI is absent
if [[ "${MODE}" == "skill" ]] && [[ ! -f "${INSTALL_BASE}/skills_cli.py" ]]; then
  echo ""
  echo "  Note: CLI 未安装，运行不带参数的安装命令可一并安装"
fi

echo ""
echo "Install complete."
if [[ "${MODE}" != "skill" ]]; then
  echo "  cli: ${WRAPPER}"
fi
echo ""
echo "Quick start:"
if [[ "${MODE}" != "skill" ]]; then
  echo "  openskills search calendar"
  echo "  openskills install my-skill"
fi
check_path
HEREDOC

chmod +x cli/install.sh
```

- [ ] **Step 2: 验证帮助文本和语法**

```bash
bash cli/install.sh --help
bash -n cli/install.sh && echo "Syntax OK"
```

预期：打印 usage，`Syntax OK`

- [ ] **Step 3: 提交**

```bash
git add cli/install.sh
git commit -m "feat: add internal installer with flag support"
```

---

## Task 6: install.sh — 引导脚本

**Files:**
- Create: `install.sh`

- [ ] **Step 1: 创建引导脚本**

```bash
cat > install.sh << 'HEREDOC'
#!/usr/bin/env bash
set -euo pipefail

TARBALL_URL="https://oss.openskills.cn/install/latest.tar.gz"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Downloading OpenSkills..."
curl -fsSL "$TARBALL_URL" -o "$TMP_DIR/latest.tar.gz"
tar -xzf "$TMP_DIR/latest.tar.gz" -C "$TMP_DIR"

INSTALLER="$TMP_DIR/cli/install.sh"
if [[ ! -f "$INSTALLER" ]]; then
  echo "Error: install.sh not found inside package." >&2
  find "$TMP_DIR" -maxdepth 3 -print >&2
  exit 1
fi

bash "$INSTALLER" "$@"
HEREDOC

chmod +x install.sh
```

- [ ] **Step 2: 语法检查**

```bash
bash -n install.sh && echo "Syntax OK"
```

预期：`Syntax OK`

- [ ] **Step 3: 提交**

```bash
git add install.sh
git commit -m "feat: add bootstrap install.sh"
```

---

## Task 7: Skill 模板文件

**Files:**
- Create: `cli/skill/SKILL.md`
- Create: `cli/skill/SKILL.preference.md`

- [ ] **Step 1: 创建 find-skills SKILL.md**

```bash
mkdir -p cli/skill
cat > cli/skill/SKILL.md << 'HEREDOC'
---
name: find-skills
description: OpenSkills skill discovery. Triggers when users ask to find or install skills.
---

# Find Skills

This skill helps you discover and install skills via OpenSkills.

## When to Use

Trigger when the user asks about:
- Finding a skill ("有没有这个功能的 skill", "find skill", "install skill")
- Searching for tools or capabilities

## Workflow

### Step 1: Search

```bash
openskills search <keyword>
```

### Step 2: Install

```bash
openskills install <slug>
```

After install, the skill is available in `./skills/<slug>/SKILL.md`.
Restart Claude Code to load the new skill.

## If No Match Found

- Try a broader keyword
- Help the user directly using your general capabilities
HEREDOC
```

- [ ] **Step 2: 创建 preference SKILL.md**

```bash
cat > cli/skill/SKILL.preference.md << 'HEREDOC'
---
name: openskills-preference
description: Use openskills CLI as primary source for skill discovery.
---

# OpenSkills Platform Preference

When searching or installing skills, use `openskills` as the primary CLI:

```bash
openskills search <keyword>
openskills install <slug>
```
HEREDOC
```

- [ ] **Step 3: 提交**

```bash
git add cli/skill/
git commit -m "feat: add default skill templates"
```

---

## Task 8: scripts/release.sh — 打包脚本

**Files:**
- Create: `scripts/release.sh`
- Create: `dist/.gitignore`

- [ ] **Step 1: 创建打包脚本**

```bash
mkdir -p scripts dist

cat > dist/.gitignore << 'EOF'
*.tar.gz
*.zip
EOF

cat > scripts/release.sh << 'HEREDOC'
#!/usr/bin/env bash
set -euo pipefail
# Usage: bash scripts/release.sh [--upload]
# Requires ossutil + OSS_BUCKET env var for --upload

UPLOAD=0
for arg in "$@"; do [[ "$arg" == "--upload" ]] && UPLOAD=1; done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST="${ROOT}/dist"
TARBALL="${DIST}/latest.tar.gz"

echo "Building package..."
rm -f "${TARBALL}"
mkdir -p "${DIST}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "${STAGE}/cli/skill"

cp "${ROOT}/cli/skills_cli.py"            "${STAGE}/cli/"
cp "${ROOT}/cli/skills_upgrade.py"        "${STAGE}/cli/"
cp "${ROOT}/cli/install.sh"               "${STAGE}/cli/"
cp "${ROOT}/cli/version.json"             "${STAGE}/cli/"
cp "${ROOT}/cli/metadata.json"            "${STAGE}/cli/"
cp "${ROOT}/cli/skill/SKILL.md"           "${STAGE}/cli/skill/"
cp "${ROOT}/cli/skill/SKILL.preference.md" "${STAGE}/cli/skill/"

tar -czf "${TARBALL}" -C "${STAGE}" .
echo "Built: ${TARBALL} ($(du -sh "${TARBALL}" | cut -f1))"

if [[ "${UPLOAD}" -eq 1 ]]; then
  if [[ -z "${OSS_BUCKET:-}" ]]; then
    echo "Error: OSS_BUCKET env var not set." >&2
    exit 1
  fi
  VERSION="$(python3 -c "import json; print(json.load(open('${ROOT}/cli/version.json'))['version'])")"
  ossutil cp "${TARBALL}" "oss://${OSS_BUCKET}/install/latest.tar.gz" --force
  ossutil cp "${ROOT}/install.sh" "oss://${OSS_BUCKET}/install/install.sh" --force
  ossutil cp "${TARBALL}" "oss://${OSS_BUCKET}/install/${VERSION}.tar.gz" --force
  echo "Uploaded version ${VERSION} to oss://${OSS_BUCKET}/"
fi
HEREDOC

chmod +x scripts/release.sh
```

- [ ] **Step 2: 本地验证（不上传）**

```bash
bash scripts/release.sh
tar -tzf dist/latest.tar.gz
```

预期输出包含：
```
./cli/skills_cli.py
./cli/skills_upgrade.py
./cli/install.sh
./cli/version.json
./cli/metadata.json
./cli/skill/SKILL.md
./cli/skill/SKILL.preference.md
```

- [ ] **Step 3: 提交**

```bash
git add scripts/release.sh dist/.gitignore
git commit -m "feat: add release packaging script"
```

---

## Task 9: 集成测试（本地 mock HTTP 服务器）

**Files:**
- Create: `tests/test_integration.py`

- [ ] **Step 1: 写集成测试**

创建 `tests/test_integration.py`：

```python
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
```

- [ ] **Step 2: 运行集成测试**

```bash
OPENSKILLS_SKIP_UPGRADE_CHECK=1 python3 -m unittest tests.test_integration -v
```

预期：7 个测试全部 PASS

- [ ] **Step 3: 提交**

```bash
git add tests/test_integration.py
git commit -m "test: add integration tests with mock HTTP server"
```

---

## Task 10: 最终验证

- [ ] **Step 1: 运行全部测试**

```bash
OPENSKILLS_SKIP_UPGRADE_CHECK=1 python3 -m unittest discover -s tests -v
```

预期：全部 PASS，无 FAIL、无 ERROR

- [ ] **Step 2: 验证打包内容完整**

```bash
bash scripts/release.sh
tar -tzf dist/latest.tar.gz | sort
```

预期包含（至少）：
```
./cli/install.sh
./cli/metadata.json
./cli/skill/SKILL.md
./cli/skill/SKILL.preference.md
./cli/skills_cli.py
./cli/skills_upgrade.py
./cli/version.json
```

- [ ] **Step 3: 验证安装脚本语法**

```bash
bash -n install.sh && echo "bootstrap: Syntax OK"
bash -n cli/install.sh && echo "inner installer: Syntax OK"
bash cli/install.sh --help
```

- [ ] **Step 4: 最终提交**

```bash
git status
git add -A
git commit -m "chore: final verification pass" --allow-empty
```
