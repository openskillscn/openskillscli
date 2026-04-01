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
