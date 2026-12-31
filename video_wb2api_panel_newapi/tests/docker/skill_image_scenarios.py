"""Batch real-process Skill scenarios against the isolated real wb2api-panel.

Runs the production CLI through skill_panel_driver.run() inside one container so
all scenarios share the same opener injection boundary, then validates local
artifact signatures/sizes and prints a machine-readable summary.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import urllib.request
import zlib
from pathlib import Path

sys.path.insert(0, "/app")
import skill_panel_driver as driver  # noqa: E402

OUT = Path("/out")
PANEL_CONTAINER = os.environ.get("WBMI_PANEL_CONTAINER", "wbmi-panel")
PANEL = os.environ.get("WBMI_PANEL_INTERNAL_URL", f"http://{PANEL_CONTAINER}:7863")
MOCK_LOG_URL = "http://mockup:8080/__test/log"


def read_log() -> dict:
    with urllib.request.urlopen(MOCK_LOG_URL, timeout=10) as resp:
        return json.load(resp)


def submit_counts() -> dict:
    return read_log()["submit_counts"]


def latest_task(capability: str, model: str | None = None) -> dict | None:
    tasks = read_log()["tasks"]
    for tid, task in reversed(list(tasks.items())):
        if task.get("capability") != capability:
            continue
        if model is not None and task.get("model") != model:
            continue
        return task
    return None


def png_bytes(w: int = 64, h: int = 64) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes([120, 200, 90]) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def file_info(path: Path) -> dict:
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "signature": data[:8].hex()}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ref.png").write_bytes(png_bytes())
    (OUT / "ref2.png").write_bytes(png_bytes(48, 48))
    (OUT / "mask.png").write_bytes(png_bytes(32, 32))
    base = ["--base-url", PANEL, "--gateway", "panel"]
    scenarios = [
        ("miora-official", ["a small bird on a leaf", "--model", "hy-image-3.5-official", "-o", str(OUT / "miora-official.png"), "--json"], 0, "image"),
        ("miora-nano-2k", ["a small bird on a leaf", "--model", "nano-banana-3", "--resolution", "2K", "--aspect-ratio", "16:9", "--no-watermark", "-o", str(OUT / "nano-2k.png"), "--json"], 0, "image"),
        ("miora-size-ratio-mutex", ["a small bird on a leaf", "--model", "nano-banana-3", "--size", "2048x2048", "--aspect-ratio", "16:9", "-o", str(OUT / "mutex.png")], 1, "image"),
        ("miora-multi-edit", ["make a poster from these two images", "--model", "hy-image-3.5-official", "-r", str(OUT / "ref.png"), "-r", str(OUT / "ref2.png"), "-o", str(OUT / "multi-edit.png"), "--json"], 0, "image"),
        ("legacy-mask-edit", ["change the masked area to a cat, keep the rest unchanged", "--model", "hunyuan-image-alpha-edit", "-r", str(OUT / "ref.png"), "-m", str(OUT / "mask.png"), "-o", str(OUT / "legacy-mask.png"), "--json"], 0, "image"),
        ("miora-mask-rejected", ["edit with mask", "--model", "hy-image-3.5-official", "-r", str(OUT / "ref.png"), "-m", str(OUT / "mask.png"), "-o", str(OUT / "miora-mask.png")], 1, "image"),
        ("legacy-alpha-edit", ["make background blue", "--model", "hunyuan-image-alpha-edit", "-r", str(OUT / "ref.png"), "-o", str(OUT / "legacy-alpha-edit.png"), "--json"], 0, "image"),
        ("b64-json", ["a small bird on a leaf", "--model", "nano-banana-3", "--response-format", "b64_json", "-o", str(OUT / "b64.png"), "--json"], 0, "image"),
        ("midjourney-2k-rejected", ["a small bird on a leaf", "--model", "midjourney-v8.2", "--resolution", "2K", "-o", str(OUT / "mj-2k.png")], 1, "image"),
        ("n2-rejected", ["a small bird on a leaf", "--model", "nano-banana-3", "-n", "2", "-o", str(OUT / "n2.png")], 2, "image"),
        ("miora-output-webp", ["a small bird on a leaf", "--model", "nano-banana-3", "--output-format", "webp", "-o", str(OUT / "out.webp"), "--json"], 0, "image"),
        ("miora-output-svg-rejected", ["a small bird on a leaf", "--model", "nano-banana-3", "--output-format", "svg", "-o", str(OUT / "out.svg")], 2, "image"),
    ]
    results = []
    for name, argv, expected_rc, skill in scenarios:
        before = submit_counts()
        rc = driver.run(skill, argv + base)
        after = submit_counts()
        info = {"scenario": name, "exit_code": rc, "expected": expected_rc, "pass": rc == expected_rc}
        if expected_rc == 0 and rc == 0:
            out_path = Path(argv[argv.index("-o") + 1])
            info.update(file_info(out_path))
            assert out_path.stat().st_size > 0, f"{name}: empty output"
            sig = out_path.read_bytes()[:12]
            if out_path.suffix.lower() == ".webp":
                assert sig[:4] == b"RIFF" and sig[8:12] == b"WEBP", f"{name}: invalid WebP signature"
            else:
                assert sig.startswith(b"\x89PNG\r\n\x1a\n") or sig.startswith(b"\xff\xd8\xff"), \
                    f"{name}: invalid image signature {sig[:8].hex()}"
        elif expected_rc != 0:
            assert after == before, f"{name}: preflight rejection unexpectedly submitted tasks: {before} -> {after}"
        results.append(info)

        # Upstream request-shape assertions: success means a real, correctly
        # shaped submission, not merely a zero exit code.
        if name == "miora-official":
            t = latest_task("image.generate", "hy-image-3.5-official")
            assert t and t["params"].get("size"), f"{name}: missing planned size"
        elif name == "miora-nano-2k":
            t = latest_task("image.generate", "nano-banana-3")
            p = t["params"] if t else {}
            assert p.get("size") == "2048x1152", f"{name}: planned size not forwarded: {p}"
            assert p.get("footnote") == "0", f"{name}: watermark disable footnote not forwarded: {p}"
        elif name == "miora-multi-edit":
            t = latest_task("image.generate", "hy-image-3.5-official")
            assert t and len(t["params"].get("references", [])) == 2, \
                f"{name}: expected 2 uploaded references, got {t and t['params'].get('references')}"
        elif name == "legacy-mask-edit":
            entries = [r for r in read_log()["requests"] if r.get("method") == "legacy_image_request"]
            assert entries, f"{name}: no legacy edits request reached mock upstream"
            req = entries[-1]["request"]
            assert req["model"] == "hunyuan-image-alpha-edit", f"{name}: wrong model {req}"
            assert req["image_count"] == 1, f"{name}: expected one reference image {req}"
            assert req["has_mask"], f"{name}: mask missing from legacy edits request {req}"
        elif name == "legacy-alpha-edit":
            entries = [r for r in read_log()["requests"] if r.get("method") == "legacy_image_request"]
            assert entries and entries[-1]["request"]["image_count"] == 1, f"{name}: reference image missing"
        elif name == "b64-json":
            t = latest_task("image.generate", "nano-banana-3")
            assert t and t["params"].get("prompt"), f"{name}: prompt missing"
        elif name == "miora-output-webp":
            t = latest_task("image.generate", "nano-banana-3")
            assert t and t["params"].get("output_format") == "webp", \
                f"{name}: output_format webp not forwarded: {t and t['params']}"
    ok = all(r["pass"] for r in results)
    print(json.dumps({"all_pass": ok, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
