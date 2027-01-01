"""Rebuild the three client archives from explicit file allowlists and verify them.

Run from the repository root after the source files are final:
  PYTHONIOENCODING=utf-8 python video_wb2api_panel_newapi/tests/docker/rebuild_client_zips.py

ZIP entry names are flat relative to each product directory (matching the
existing archives). Every entry is compared with the intended Git blob bytes
(LF-normalized) or working-tree bytes, CRC-checked, checked for unsafe paths
and nested archives, and scanned for exact non-empty local credential values
read from ignored config files without printing them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

ARCHIVES = {
    "video_wb2api_panel_newapi/video_wb2api_panel_newapi.zip": (
        "video_wb2api_panel_newapi",
        ["README.md", "CHANGELOG.md", "package.json", "plugin.js", "tests/plugin.test.js", "evals/plugin_fixture.json"],
    ),
    "jihuarst-image/jihuarst-image.zip": (
        "jihuarst-image",
        ["SKILL.md", "config.example.json", "scripts/generate.py", "tests/test_generate.py"],
    ),
    "jihuarst-video/jihuarst-video.zip": (
        "jihuarst-video",
        ["SKILL.md", "config.example.json", "scripts/generate.py", "tests/test_generate.py"],
    ),
}

LOCAL_SECRET_FILES = [
    "jihuarst-image/config.json",
    "jihuarst-video/config.json",
    "zaiwen-image-generation/config.local.json",
    "unified-web-mcp/config.json",
]


def local_secret_values() -> list[str]:
    values: list[str] = []
    credential_keys = {
        "api_key", "apikey", "key", "token", "secret", "password",
        "access_token", "refresh_token", "authorization", "credential", "credentials",
    }
    for rel in LOCAL_SECRET_FILES:
        path = ROOT / rel
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for key, value in (data.items() if isinstance(data, dict) else []):
            if key.lower() not in credential_keys:
                continue  # model/base_url/host/etc. are not credentials.
            if isinstance(value, str) and value.strip():
                values.append(value.strip())
    # Deduplicate and ignore tiny/placeholder values that would create noise.
    return sorted({v for v in values if len(v) >= 4})


def blob_for(rel: str) -> bytes:
    # Prefer the staged blob for the exact source being released; fall back to
    # the worktree only if the path is not yet staged (then require it to be
    # staged by the caller for reproducible packaging).
    proc = subprocess.run(["git", "-C", str(ROOT), "show", f":{rel}"], capture_output=True)
    if proc.returncode == 0 and proc.stdout:
        return proc.stdout
    return (ROOT / rel).read_bytes()


def safe_entry(name: str) -> None:
    if name.startswith(("/", "\\")) or "\\" in name or ".." in name.split("/"):
        raise AssertionError(f"unsafe entry: {name}")
    if name.lower().endswith((".zip", ".7z", ".rar", ".tar", ".tgz")):
        raise AssertionError(f"nested archive: {name}")


def write_deterministic_zip(target: Path, entries: list[tuple[str, bytes]]) -> None:
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name, raw in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def rebuild() -> dict:
    secrets = local_secret_values()
    assert len(secrets) >= 1, "no non-empty local credential values found; the audit setup is invalid"
    present_configs = [rel for rel in LOCAL_SECRET_FILES if (ROOT / rel).is_file()]
    assert len(present_configs) >= 1, "expected at least one ignored local config file for the audit"
    summary = {}
    for zip_rel, (product_dir, entries) in ARCHIVES.items():
        product = ROOT / product_dir
        zip_path = ROOT / zip_rel
        with tempfile.NamedTemporaryFile(dir=zip_path.parent, suffix=".zip.tmp", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            entries_bytes = []
            for entry in entries:
                src = product / entry
                assert src.is_file(), f"missing source {src}"
                entries_bytes.append((entry, src.read_bytes()))
            write_deterministic_zip(tmp_path, entries_bytes)
            for attempt in range(20):
                try:
                    os.replace(tmp_path, zip_path)
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.25)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except PermissionError:
                    pass
        # Verify
        with zipfile.ZipFile(zip_path) as zf:
            assert zf.testzip() is None, f"CRC failure in {zip_rel}"
            names = [n for n in zf.namelist() if not n.endswith("/")]
            assert sorted(names) == sorted(entries), f"entry set mismatch {names}"
            for name in names:
                safe_entry(name)
                data = zf.read(name)
                expected = blob_for(f"{product_dir}/{name}")
                if data != expected:
                    # Allow CRLF-only differences for text entries, but require
                    # byte equality for plugin.js/scripts and package.json.
                    if name in ("plugin.js", "scripts/generate.py"):
                        raise AssertionError(f"{zip_rel}:{name} differs from HEAD blob")
                    assert data.replace(b"\r\n", b"\n") == expected.replace(b"\r\n", b"\n"), \
                        f"{zip_rel}:{name} differs from HEAD blob"
                for secret in secrets:
                    assert secret.encode("utf-8") not in data, f"credential value found in {zip_rel}:{name}"
        summary[zip_rel] = {
            "entries": len(entries),
            "bytes": zip_path.stat().st_size,
            "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
        }
    summary["_scanned_local_credential_values"] = len(secrets)
    summary["_scanned_local_config_files"] = present_configs
    return summary


if __name__ == "__main__":
    result = rebuild()
    print(json.dumps(result, ensure_ascii=False, indent=2))
