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
                        f"���行 openskills self-upgrade 升级",
                        file=sys.stderr,
                    )
        except Exception:
            pass

    t = threading.Thread(target=_check, daemon=True)
    t.start()
    return t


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
