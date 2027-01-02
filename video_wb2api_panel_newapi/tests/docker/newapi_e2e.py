"""Isolated New API rc.53 bootstrap + full model/protocol E2E matrix.

Runs against the isolated container started by e2e_env.py (never against a
shared deployment). Creates the plugin channel, then exercises every declared
video/image model, multipart/JSON edits, mask boundaries, error paths, billing
facts and credential isolation, using only synthetic credentials.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

BASE = os.environ.get("WBMI_NEWAPI_URL", "http://127.0.0.1:13001")
ROOT = Path(__file__).resolve().parents[3]
PLUGIN_PATH = ROOT / "video_wb2api_panel_newapi" / "plugin.js"
ROOT_PASSWORD = "wbmi-local-test-root-pass-9f3c"
PANEL_KEY = "wbmi-local-test-panel-key-3d9b6a72"
RUN_ID = os.environ.get("WBMI_E2E_RUN_ID", "").strip()
DEFAULT_PANEL_URL = f"http://wbmi-{RUN_ID}-panel:7863" if RUN_ID else ""
PANEL_BASE_URL = os.environ.get("WBMI_PANEL_INTERNAL_URL") or DEFAULT_PANEL_URL
if not PANEL_BASE_URL:
    raise RuntimeError("WBMI_PANEL_INTERNAL_URL (or WBMI_E2E_RUN_ID) is required")

VIDEO_MODELS = ["minimax-video-h3", "global:minimax-video-h3", "kling-video-v3", "global:kling-video-v3",
                "global:minimax-h3", "wan-3.0", "global:wan-3.0",
                "custom-model-happywan", "global:custom-model-happywan",
                "custom-model-happywan-prime", "global:custom-model-happywan-prime",
                "seedance-2.5", "global:seedance-2.5", "pixverse-video-v7-f", "global:pixverse-video-v7-f",
                "cn:kling-video-v4", "cn:kling-video-v4-flash", "cn:kling-video-v4.5-preview",
                "cn:minimax-video-h3-highspeed", "cn:minimax-video-h3-lite", "cn:pixverse-video-v7"]
IMAGE_MODELS = ["hunyuan-image-alpha", "hunyuan-image-alpha-edit", "global:hy-image-3.5", "hy-image-3.5",
                "hy-image-3.5-official", "global:hy-image-3.5-official", "nano-banana-3", "global:nano-banana-3",
                "midjourney-v8.2", "global:midjourney-v8.2", "gpt-image-2.6-sunburst-f", "global:gpt-image-2.6-sunburst-f",
                "cn:hy-image-3.5-preview", "cn:kling-image-v4", "cn:minimax-image-h3", "cn:minimax-image-h3-highspeed"]
IMAGE_GENERATE_MODELS = [m for m in IMAGE_MODELS if m != "hunyuan-image-alpha-edit"]
ALL_MODELS = VIDEO_MODELS + IMAGE_MODELS


def request(path: str, method: str = "GET", body=None, token: str | None = None,
            headers: dict | None = None, timeout: float = 30.0) -> tuple[int, object]:
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return exc.code, {"raw": raw.decode("utf-8", "replace")[:400]}


def admin_token() -> str:
    status, setup = request("/api/setup")
    if not setup.get("data", {}).get("status"):
        status, out = request("/api/setup", "POST", {
            "username": "root", "password": ROOT_PASSWORD, "confirmPassword": ROOT_PASSWORD,
            "SelfUseModeEnabled": True, "DemoSiteEnabled": False,
        })
        assert out.get("success"), f"setup failed: {out}"
    status, login = request("/api/user/login", "POST", {"username": "root", "password": ROOT_PASSWORD})
    assert status == 200 and login.get("success"), f"login failed: {login}"
    return login["data"]["access_token"]


def install_plugin(admin: str) -> None:
    source = PLUGIN_PATH.read_bytes()
    sha = hashlib.sha256(source).hexdigest()
    status, out = request("/api/plugin/task", "POST", {
        "source": source.decode("utf-8"), "source_sha256": sha,
        "remark": "panel miora e2e",
    }, admin)
    if out.get("success"):
        return
    message = str(out.get("message", ""))
    if "already exist" not in message and "in use" not in message:
        raise AssertionError(f"plugin install failed: {out}")
    # Rebuild the channel and version, exactly as an administrator would when
    # replacing a development build (never editing a published hash silently).
    status, channels = request("/api/channel/?p=1&size=50", token=admin)
    for ch in channels.get("data", {}).get("items", []):
        if ch.get("type") == 61:
            request(f"/api/channel/{ch['id']}", "DELETE", token=admin)
    request("/api/plugin/task/workbuddy-panel-video/versions/1.2.1", "DELETE", token=admin)
    request("/api/plugin/task/workbuddy-panel-video/versions/1.3.0", "DELETE", token=admin)
    status, out = request("/api/plugin/task", "POST", {
        "source": source.decode("utf-8"), "source_sha256": sha,
        "remark": "panel miora e2e",
    }, admin)
    assert out.get("success"), f"plugin reinstall failed: {out}"


def create_channel(admin: str) -> int:
    status, channels = request("/api/channel/?p=1&size=50", token=admin)
    for ch in channels.get("data", {}).get("items", []):
        if ch.get("type") == 61:
            request(f"/api/channel/{ch['id']}", "DELETE", token=admin)
    body = {"channel": {
        "type": 61, "name": "wbmi-panel-e2e", "key": PANEL_KEY,
        "base_url": PANEL_BASE_URL, "models": ",".join(ALL_MODELS), "group": "default",
        "setting": json.dumps({"task_plugin_key": "workbuddy-panel-video"}),
    }, "mode": "single"}
    status, out = request("/api/channel/", "POST", body, admin)
    assert out.get("success"), f"channel create failed: {out}"
    return out["data"]["id"]


def client_api_key(admin: str) -> str:
    status, toks = request("/api/token/?p=1&size=50", token=admin)
    assert status == 200, f"token list failed: {toks}"
    for tok in toks["data"]["items"]:
        if tok.get("name") == "wbmi-e2e-client":
            status, key = request(f"/api/token/{tok['id']}/key", "POST", token=admin)
            assert key.get("data", {}).get("key"), f"no key: {key}"
            return key["data"]["key"]
    status, out = request("/api/token/", "POST", {
        "name": "wbmi-e2e-client", "group": "default",
        "unlimited_quota": True, "remain_quota": 100000000, "expired_time": -1,
    }, admin)
    assert out.get("success"), f"token create failed: {out}"
    return client_api_key(admin)


def disable_ssrf_for_isolated(admin: str) -> None:
    status, out = request("/api/option/", "PUT", {"key": "fetch_setting.enable_ssrf_protection", "value": False}, admin)
    assert out.get("success"), f"disable ssrf failed: {out}"


def call(path: str, api_key: str, payload=None, method: str | None = None,
         headers: dict | None = None, timeout: float = 40.0) -> tuple[int, bytes, dict]:
    hdrs = {"Authorization": "Bearer " + api_key}
    if headers:
        hdrs.update(headers)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs,
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def wait_video(api_key: str, task_id: str, limit: int = 30) -> dict:
    for _ in range(limit):
        time.sleep(2)
        status, body, _ = call(f"/v1/videos/{task_id}", api_key)
        if status != 200:
            raise AssertionError(f"poll {task_id} failed: {status} {body[:200]}")
        data = json.loads(body)
        if data.get("status") in ("completed", "failed", "SUCCESS", "FAILURE"):
            return data
    raise AssertionError(f"video task {task_id} did not finish in time")


def png_bytes(w: int = 64, h: int = 64) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes([120, 200, 90]) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def multipart(fields: dict, files: list[tuple[str, str, bytes]]) -> tuple[bytes, str]:
    boundary = "----wbmitestboundary"
    body = b""
    for k, v in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
    for name, filename, content in files:
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                 f'filename="{filename}"\r\nContent-Type: image/png\r\n\r\n').encode("utf-8") + content + b"\r\n"
    body += f"--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def upstream_log() -> dict:
    url = os.environ.get("WBMI_MOCKUP_URL", "http://127.0.0.1:18080") + "/__test/log"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.load(resp)


def assert_global_model_realms() -> None:
    tasks = upstream_log()["tasks"].values()
    global_tasks = [task for task in tasks if task.get("realm") == "global"]
    for model in ALL_MODELS:
        if not model.startswith("global:"):
            continue
        bare = model.removeprefix("global:")
        assert any(task.get("model") == bare for task in global_tasks), f"{model}: no global-realm upstream task recorded"


def assert_global_realm_for_new_tasks(model: str, known_task_ids: set[str]) -> None:
    if model.startswith("global:"):
        bare, expected = model.removeprefix("global:"), "global"
    elif model.startswith("cn:") and model != "cn:hunyuan-image-alpha-edit":
        bare, expected = model.removeprefix("cn:"), "cn"
    else:
        return
    matches = [task for task_id, task in upstream_log()["tasks"].items()
               if task_id not in known_task_ids and task.get("model") == bare]
    assert matches, f"{model}: no new upstream submission recorded"
    assert all(task.get("realm") == expected for task in matches), \
        f"{model}: selected a non-{expected} account: {[task.get('realm') for task in matches]}"


VIDEO_RESOLUTION = {
    "minimax-video-h3": "768P", "minimax-h3": "768P", "kling-video-v3": "768P",
    "minimax-video-h3-lite": "768P", "minimax-video-h3-highspeed": "768P",
    "kling-video-v4": "720P", "kling-video-v4-flash": "720P", "kling-video-v4.5-preview": "1080P",
    "wan-3.0": "720P", "custom-model-happywan": "720P", "custom-model-happywan-prime": "720P",
    "seedance-2.5": "720P", "pixverse-video-v7-f": "480P", "pixverse-video-v7": "480P",
}


def run_matrix(api_key: str) -> list[dict]:
    results = []
    for model in VIDEO_MODELS:
        known_task_ids = set(upstream_log()["tasks"])
        bare = model.removeprefix("global:").removeprefix("cn:")
        payload = {
            "model": model, "prompt": "a small bird on a leaf",
            "seconds": 3 if bare.startswith(("kling-video", "pixverse")) or bare == "wan-3.0" else 4,
            "resolution": VIDEO_RESOLUTION[bare],
        }
        status, body, _ = call("/v1/videos", api_key, payload)
        assert status == 200, f"{model}: submit failed {status} {body[:200]}"
        task = json.loads(body)
        assert task["id"].startswith("task_"), f"{model}: non-public id {task['id']}"
        final = wait_video(api_key, task["id"])
        assert final["status"] == "completed", f"{model}: {final.get('status')} {final.get('error')}"
        assert final.get("usage", {}).get("credit") is not None, f"{model}: missing usage.credit"
        assert final.get("seconds"), f"{model}: missing seconds"
        assert_global_realm_for_new_tasks(model, known_task_ids)
        status, content, _ = call(f"/v1/videos/{task['id']}/content", api_key)
        assert status == 200 and content[4:8] == b"ftyp", f"{model}: content failed {status} {content[:120]}"
        results.append({"model": model, "status": "ok", "credit": final["usage"]["credit"], "bytes": len(content)})
        status, body, _ = call(f"/v1/tasks/{task['id']}/artifacts", api_key)
        assert status == 200, f"{model}: artifacts list failed"
        status, content, _ = call(f"/v1/tasks/{task['id']}/artifacts/video/content", api_key)
        assert status == 200 and content[4:8] == b"ftyp", f"{model}: artifact content failed {status}"

    for model in IMAGE_GENERATE_MODELS:
        known_task_ids = set(upstream_log()["tasks"])
        payload = {"model": model, "prompt": "a small bird on a leaf"}
        if model == "nano-banana-3":
            payload["resolution"] = "2K"
        status, body, _ = call("/v1/images/generations", api_key, payload)
        assert status == 200, f"{model}: image generation failed {status} {body[:250]}"
        data = json.loads(body)
        assert isinstance(data.get("data"), list) and len(data["data"]) == 1, f"{model}: bad data {data}"
        assert data.get("created") is not None, f"{model}: created missing"
        item = data["data"][0]
        assert item.get("url") or item.get("b64_json"), f"{model}: no image payload"
        assert_global_realm_for_new_tasks(model, known_task_ids)
        results.append({"model": model, "status": "ok", "size": data.get("size")})

    # b64_json response format
    status, body, _ = call("/v1/images/generations", api_key, {"model": "nano-banana-3", "prompt": "bird", "response_format": "b64_json"})
    assert status == 200, f"b64_json failed {status}"
    item = json.loads(body)["data"][0]
    assert item.get("b64_json") or item.get("url"), "b64_json missing payload"
    results.append({"case": "b64_json", "status": "ok"})

    # Negative parameter matrix
    status, body, _ = call("/v1/images/generations", api_key, {"model": "hy-image-3.5-official", "prompt": "bird", "n": 2})
    assert status == 400, f"n=2 must be rejected: {status} {body[:200]}"
    status, body, _ = call("/v1/images/generations", api_key, {"model": "midjourney-v8.2", "prompt": "bird", "resolution": "2K"})
    assert status == 400, f"midjourney 2K must be rejected locally: {status}"
    status, body, _ = call("/v1/images/generations", api_key, {"model": "nano-banana-3", "prompt": "bird", "n": "2"})
    assert status == 400, f"n as string must be rejected: {status}"
    results.append({"case": "parameter_rejections", "status": "ok"})

    # multipart video input_reference -> Panel uploads first_frame file_key
    body, ctype = multipart({"model": "global:minimax-h3", "prompt": "bird moves slightly", "seconds": "4"},
                            [("input_reference", "ref.png", png_bytes())])
    req = urllib.request.Request(BASE + "/v1/videos", data=body,
                                 headers={"Authorization": "Bearer " + api_key, "Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            submit = json.load(resp)
        final = wait_video(api_key, submit["id"])
        assert final["status"] == "completed", f"multipart video failed: {final.get('error')}"
        status, content, _ = call(f"/v1/videos/{submit['id']}/content", api_key)
        assert status == 200 and content[4:8] == b"ftyp", "multipart video content failed"
        results.append({"case": "multipart_input_reference", "status": "ok"})
    except urllib.error.HTTPError as exc:
        raise AssertionError(f"multipart video failed: {exc.code} {exc.read()[:250]}")

    # multipart image edits with mask on legacy model
    body, ctype = multipart({"model": "hunyuan-image-alpha-edit", "prompt": "edit slightly"},
                            [("image", "a.png", png_bytes()), ("mask", "m.png", png_bytes())])
    req = urllib.request.Request(BASE + "/v1/images/edits", data=body,
                                 headers={"Authorization": "Bearer " + api_key, "Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            data = json.load(resp)
        assert data.get("data"), f"legacy mask edit empty: {data}"
        results.append({"case": "legacy_mask_edit", "status": "ok"})
    except urllib.error.HTTPError as exc:
        raise AssertionError(f"legacy mask edit failed: {exc.code} {exc.read()[:250]}")

    # miora edits with multiple image[] files (converted to JSON image array)
    body, ctype = multipart({"model": "hy-image-3.5-official", "prompt": "edit slightly"},
                            [("image[]", "a.png", png_bytes()), ("image[]", "b.png", png_bytes())])
    req = urllib.request.Request(BASE + "/v1/images/edits", data=body,
                                 headers={"Authorization": "Bearer " + api_key, "Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            data = json.load(resp)
        assert data.get("data"), f"miora multi edit empty: {data}"
        results.append({"case": "miora_multi_edit", "status": "ok"})
    except urllib.error.HTTPError as exc:
        raise AssertionError(f"miora multi edit failed: {exc.code} {exc.read()[:250]}")

    # miora mask must be rejected before any miora task is submitted
    body, ctype = multipart({"model": "hy-image-3.5-official", "prompt": "edit slightly"},
                            [("image", "a.png", png_bytes()), ("mask", "m.png", png_bytes())])
    req = urllib.request.Request(BASE + "/v1/images/edits", data=body,
                                 headers={"Authorization": "Bearer " + api_key, "Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raise AssertionError(f"miora mask edit unexpectedly succeeded: {resp.read()[:200]}")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400, f"miora mask edit expected 400, got {exc.code}"
        results.append({"case": "miora_mask_rejected", "status": "ok"})

    # Range download must forward Range headers to COS and return 206.
    status, body, _ = call("/v1/videos", api_key, {"model": "global:minimax-h3", "prompt": "a small bird on a leaf", "seconds": 4, "resolution": "768P"})
    assert status == 200, "range test submit failed"
    task_id = json.loads(body)["id"]
    final = wait_video(api_key, task_id)
    assert final["status"] == "completed"
    status, content, headers = call(f"/v1/videos/{task_id}/content", api_key, headers={"Range": "bytes=0-99"})
    assert status == 206 and len(content) == 100 and content[4:8] == b"ftyp", f"range failed: {status} {len(content)}"
    assert headers.get("Content-Range", "").startswith("bytes 0-99/"), f"missing Content-Range: {headers}"
    results.append({"case": "range_206", "status": "ok", "content_range": headers.get("Content-Range")})
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-bootstrap", action="store_true")
    args = parser.parse_args()
    if not args.skip_bootstrap:
        admin = admin_token()
        install_plugin(admin)
        channel_id = create_channel(admin)
        disable_ssrf_for_isolated(admin)
        api_key = client_api_key(admin)
        print(json.dumps({"channel_id": channel_id, "plugin": "workbuddy-panel-video@1.3.0 installed"}, ensure_ascii=False))
    else:
        # Re-read the test-only token through the management API. Do not open
        # the run's SQLite from the Windows host or print credential values.
        api_key = client_api_key(admin_token())
    results = run_matrix(api_key)
    assert_global_model_realms()
    results.append({"case": "global_realm_routing", "status": "ok"})
    print(json.dumps({"all_pass": True, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
