"""Batch real-process jihuarst-video scenarios against real wb2api-panel."""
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


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "vref.png").write_bytes(png_bytes())
    (OUT / "vlast.png").write_bytes(png_bytes(48, 48))
    (OUT / "vbig.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * (3_000_000))
    base = ["--base-url", PANEL, "--gateway", "panel"]
    scenarios = [
        ("miora-text-video", ["a small bird on a leaf", "--model", "minimax-h3", "--seconds", "4", "--resolution", "768P", "--aspect-ratio", "16:9", "-o", str(OUT / "miora-text.mp4"), "--json"], 0),
        ("miora-first-frame", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "-r", str(OUT / "vref.png"), "-o", str(OUT / "miora-first-frame.mp4"), "--json"], 0),
        ("miora-first-last-frame", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "-r", str(OUT / "vref.png"), "--last-image", str(OUT / "vlast.png"), "-o", str(OUT / "miora-first-last.mp4"), "--json"], 0),
        ("miora-reference-images", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "--reference-image", str(OUT / "vref.png"), "-o", str(OUT / "miora-reference.mp4"), "--json"], 0),
        ("last-frame-without-first", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "--last-image", str(OUT / "vlast.png"), "-o", str(OUT / "bad-last.mp4")], 1),
        ("frames-and-refs-mutex", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "-r", str(OUT / "vref.png"), "--reference-image", str(OUT / "vref.png"), "-o", str(OUT / "bad-mutex.mp4")], 1),
        ("non-integer-seconds", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "5.5", "-o", str(OUT / "bad-seconds.mp4")], 1),
        ("legacy-video", ["a small bird on a leaf", "--model", "minimax-video-h3", "--seconds", "4", "-o", str(OUT / "legacy-video.mp4"), "--json"], 0),
        ("legacy-kling", ["a small bird on a leaf", "--model", "kling-video-v3", "--seconds", "4", "-o", str(OUT / "legacy-kling.mp4"), "--json"], 0),
        ("pixverse-free", ["a small bird on a leaf", "--model", "pixverse-video-v7-f", "--seconds", "3", "--resolution", "480P", "-o", str(OUT / "pixverse.mp4"), "--json"], 0),
        ("audio-off", ["a small bird on a leaf", "--model", "minimax-h3", "--seconds", "4", "--no-audio", "-o", str(OUT / "no-audio.mp4"), "--json"], 0),
        ("body-cap-rejected", ["bird moves slightly", "--model", "minimax-h3", "--seconds", "4", "-r", str(OUT / "vbig.png"), "-o", str(OUT / "too-big.mp4")], 1),
        ("invalid-model", ["a small bird on a leaf", "--model", "bad model", "--seconds", "4", "-o", str(OUT / "bad-model.mp4")], 2),
    ]
    results = []
    for name, argv, expected_rc in scenarios:
        before = submit_counts()
        rc = driver.run("video", argv + base)
        after = submit_counts()
        info = {"scenario": name, "exit_code": rc, "expected": expected_rc, "pass": rc == expected_rc}
        if expected_rc == 0 and rc == 0:
            out_path = Path(argv[argv.index("-o") + 1])
            data = out_path.read_bytes()
            assert len(data) > 0, f"{name}: empty output"
            assert data[4:8] == b"ftyp", f"{name}: invalid MP4 signature"
            info.update({"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "ftyp": data[4:8].decode("latin1")})
        elif expected_rc != 0:
            assert after == before, f"{name}: preflight rejection unexpectedly submitted tasks: {before} -> {after}"
        results.append(info)

        if name == "miora-text-video":
            t = latest_task("video.generate", "minimax-h3")
            p = t["params"] if t else {}
            assert p.get("type") == "text", f"{name}: expected text mode, got {p.get('type')}"
            assert p.get("seconds") == 4 and p.get("resolution") == "768P" and p.get("aspect_ratio") == "16:9", \
                f"{name}: parameters mismatch {p}"
        elif name == "miora-first-frame":
            t = latest_task("video.generate", "minimax-h3")
            p = t["params"] if t else {}
            assert p.get("type") == "frames" and isinstance(p.get("first_frame"), dict) and p["first_frame"].get("file_key"), \
                f"{name}: first_frame file_key missing {p}"
        elif name == "miora-first-last-frame":
            t = latest_task("video.generate", "minimax-h3")
            p = t["params"] if t else {}
            assert p.get("first_frame", {}).get("file_key") and p.get("last_frame", {}).get("file_key"), \
                f"{name}: first/last frame file_key missing {p}"
        elif name == "miora-reference-images":
            t = latest_task("video.generate", "minimax-h3")
            p = t["params"] if t else {}
            assert p.get("type") == "reference" and len(p.get("reference_images", [])) == 1, \
                f"{name}: reference_images missing {p}"
        elif name == "legacy-video":
            entries = [t for t in read_log()["tasks"].values() if t.get("legacy")]
            assert entries, f"{name}: no legacy video task recorded"
            req = entries[-1]["request"]
            assert req["model"] == "minimax-video-h3", f"{name}: wrong legacy model {req}"
        elif name == "legacy-kling":
            entries = [t for t in read_log()["tasks"].values() if t.get("legacy")]
            assert entries and entries[-1]["request"]["model"] == "kling-video-v3", f"{name}: wrong model"
        elif name == "pixverse-free":
            t = latest_task("video.generate", "pixverse-video-v7-f")
            assert t and float(t.get("billing", {}).get("actual_credit", "nan")) == 0.0, \
                f"{name}: expected actual_credit 0 for promo free model, got {t and t.get('billing')}"
        elif name == "audio-off":
            t = latest_task("video.generate", "minimax-h3")
            assert t and t["params"].get("audio") is False, f"{name}: audio false not forwarded {t and t['params']}"
    ok = all(r["pass"] for r in results)
    print(json.dumps({"all_pass": ok, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
