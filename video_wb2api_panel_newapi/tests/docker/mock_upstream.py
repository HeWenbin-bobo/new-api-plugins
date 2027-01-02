"""Mock Tencent WorkBuddy upstream (miora + legacy /v2) for isolated Docker E2E.

Runs INSIDE a throwaway Docker container on an isolated network. All credentials,
documents and task IDs are synthetic test values. It never contacts the real
WorkBuddy/Tencent services and never charges real credits.

Endpoints implemented (subset used by wb2api-panel):
  GET  /miora/v1/capabilities
  POST /miora/v1/uploads                       -> file_key (+ optional presigned PUT target)
  POST /miora/v1/tasks                         (requires Idempotency-Key)
  POST /miora/v1/tasks/batch-get
  POST /miora/v1/tasks/{id}/cancel
  POST /v2/images/generations, /v2/images/edits
  POST /v2/videos/generations, /v2/videos/tasks
  POST /v3/config                              (legacy model catalog, best effort)
  GET  /__test/log, /__test/reset              (test-only inspection, not used by Panel)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COS_BASE_URL = os.environ.get("MOCK_COS_BASE_URL", "http://mockcos:8443")
COS_URL_STYLE = os.environ.get("MOCK_COS_URL_STYLE", "hk")  # hk|tj|evil|qq|lookalike
LEGACY_COS_URL = os.environ.get(
    "MOCK_LEGACY_COS_URL",
    "https://aigc-output-video-1326893053.cos.ap-guangzhou.myqcloud.com/legacy/output.mp4?q-signature=fake&q-sign-time=1",
)

_lock = threading.Lock()
requests_log: list[dict] = []
tasks: dict[str, dict] = {}
uploaded: dict[str, dict] = {}
submit_counts: dict[str, int] = {"miora_image": 0, "miora_video": 0, "legacy_image": 0, "legacy_video": 0}


def _b64url(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _artifact_url(kind: str, model: str, ext: str) -> str:
    if COS_URL_STYLE == "evil":
        return f"https://evil.example.com/{kind}/{model}.{ext}"
    if COS_URL_STYLE == "qq":
        return f"https://attacker.qq.com/{kind}/{model}.{ext}"
    if COS_URL_STYLE == "lookalike":
        return f"https://bucket.myqcloud.com.evil.example/{kind}/{model}.{ext}"
    if COS_URL_STYLE == "tj":
        return f"https://cos.tj-global.qq.com/{kind}/{model}.{ext}"
    return f"{COS_BASE_URL}/cos/{kind}/{model}.{ext}"


def _model_spec(mid: str, kind: str) -> dict:
    if kind == "image":
        if mid == "hy-image-3.5-official":
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": ["2K"],
                "defaultResolution": "2K",
                "sizeConstraint": {"minPixels": 3686400, "pixelMultiple": 16},
                "maxReferenceImages": 5,
                "supportsAsyncSubmit": False,
                "supportsBackground": False,
                "supportsWatermark": True,
                "watermarkFootnoteValues": {"enable": "1", "disable": "0"},
            }
        elif mid == "hy-image-3.5":
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": ["2K"],
                "defaultResolution": "2K",
                "sizeConstraint": {"minPixels": 3686400, "pixelMultiple": 16},
                "maxReferenceImages": 5,
                "supportsAsyncSubmit": False,
                "supportsWatermark": False,
            }
        elif mid == "nano-banana-3":
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": ["1K", "2K", "4K"],
                "defaultResolution": "1K",
                "maxReferenceImages": 14,
                "supportsAsyncSubmit": False,
                "supportsBackground": True,
                "supportsWatermark": True,
                "watermarkFootnoteValues": {"enable": "1", "disable": "0"},
            }
        elif mid == "midjourney-v8.2":
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": ["720P"],
                "defaultResolution": "720P",
                "maxReferenceImages": 4,
                "supportsAsyncSubmit": False,
                "supportsWatermark": True,
                "watermarkFootnoteValues": {"enable": "1", "disable": "0"},
            }
        elif mid in ("hy-image-3.5-preview", "kling-image-v4", "minimax-image-h3", "minimax-image-h3-highspeed"):
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": {
                    "hy-image-3.5-preview": ["1K", "1.5K", "2K"],
                    "kling-image-v4": ["2K", "4K", "8K"],
                    "minimax-image-h3": ["1K", "2K", "4K"],
                    "minimax-image-h3-highspeed": ["1K", "2K", "4K"],
                }[mid],
                "defaultResolution": "1.5K" if mid == "hy-image-3.5-preview" else "2K",
                "maxReferenceImages": 10,
                "supportsAsyncSubmit": False,
                "supportsWatermark": True,
                "watermarkFootnoteValues": {"enable": "1", "disable": "0"},
            }
        else:  # gpt-image-2.6-sunburst-f
            caps = {
                "supportedTools": ["text_to_image", "edit_image"],
                "allowedResolutions": ["1K", "2K", "4K"],
                "defaultResolution": "1K",
                "sizeConstraint": {"minPixels": 655360, "pixelMultiple": 16},
                "maxReferenceImages": 5,
                "supportsAsyncSubmit": False,
                "supportsWatermark": True,
                "watermarkFootnoteValues": {"enable": "1", "disable": "0"},
            }
    else:
        ranges = {
            "minimax-h3": {"res": ["768P", "2K"], "def_res": "768P", "sec": (4, 15)},
            "wan-3.0": {"res": ["480P", "720P", "1080P"], "def_res": "720P", "sec": (3, 15)},
            "custom-model-happywan": {"res": ["480P", "720P", "1080P"], "def_res": "720P", "sec": (2, 45)},
            "custom-model-happywan-prime": {"res": ["480P", "720P", "1080P"], "def_res": "720P", "sec": (2, 45)},
            "seedance-2.5": {"res": ["480P", "720P", "1080P"], "def_res": "720P", "sec": (4, 30)},
            "pixverse-video-v7-f": {"res": ["480P", "720P", "1080P", "2K"], "def_res": "720P", "sec": (3, 60)},
            "kling-video-v4": {"res": ["720P", "1080P"], "def_res": "720P", "sec": (3, 30)},
            "kling-video-v4-flash": {"res": ["720P"], "def_res": "720P", "sec": (3, 20)},
            "kling-video-v4.5-preview": {"res": ["480P", "1080P"], "def_res": "1080P", "sec": (3, 45)},
            "minimax-video-h3-highspeed": {"res": ["480P", "768P"], "def_res": "768P", "sec": (4, 15)},
            "minimax-video-h3-lite": {"res": ["480P", "768P"], "def_res": "768P", "sec": (4, 15)},
            "pixverse-video-v7": {"res": ["480P", "720P", "1080P", "2K"], "def_res": "720P", "sec": (3, 60)},
        }
        r = ranges[mid]
        caps = {
            "resolutions": r["res"],
            "defaultResolution": r["def_res"],
            "secondsRange": {"min": r["sec"][0], "max": r["sec"][1]},
            "defaultSeconds": 5,
            "aspectRatios": ["16:9", "9:16", "1:1"],
            "defaultAspectRatio": "16:9",
            "supportsTextToVideo": True,
            "supportsImageUrl": True,
            "supportsLastImageUrl": True,
            "supportsAudioControl": True,
            "supportsReferenceImages": True,
            "supportsReferenceVideos": True,
            "supportsReferenceAudios": True,
            "supportsAspectRatioParam": True,
            "supportsAspectRatioWithFrames": True,
            "supportsAsyncSubmit": True,
        }
    return {"model_id": mid, "label": mid, "capabilities": caps}


def _capabilities(realm: str) -> dict:
    if realm == "global":
        image_models = ["hy-image-3.5-official", "nano-banana-3", "midjourney-v8.2", "gpt-image-2.6-sunburst-f"]
        image_default = "hy-image-3.5-official"
        video_models = ["minimax-h3", "wan-3.0", "custom-model-happywan", "custom-model-happywan-prime", "seedance-2.5", "pixverse-video-v7-f"]
    else:
        image_models = [
            "hy-image-3.5", "hy-image-3.5-preview", "kling-image-v4",
            "minimax-image-h3", "minimax-image-h3-highspeed",
        ]
        image_default = "hy-image-3.5"
        video_models = [
            "minimax-h3", "custom-model-happywan", "custom-model-happywan-prime",
            "minimax-video-h3-lite", "minimax-video-h3-highspeed",
            "kling-video-v4", "kling-video-v4-flash", "kling-video-v4.5-preview", "pixverse-video-v7",
        ]
    return {
        "code": 0,
        "data": {
            "capabilities": [
                {
                    "key": "image.generate",
                    "default_model": image_default,
                    "models": [_model_spec(m, "image") for m in image_models],
                },
                {
                    "key": "video.generate",
                    "default_model": "minimax-h3",
                    "models": [_model_spec(m, "video") for m in video_models],
                },
            ]
        },
    }


def _legacy_image_response(model: str, prompt: str) -> dict:
    return {
        "created": 1793000000,
        "data": [{"url": LEGACY_COS_URL if model == "minimax-video-h3" else "https://aigc-output-image-1326893053.cos.ap-guangzhou.myqcloud.com/img/out.png?q-signature=fake&q-sign-time=1"}],
        "usage": {"credit": 5.71, "output_image_tokens": 15000},
    }


def _image_credit(model: str) -> float:
    return 0.0 if model.endswith("-f") else 4.06


def _video_credit(model: str, seconds: int) -> float:
    if model.endswith("-f"):
        return 0.0
    if model == "minimax-h3":
        return round(10.16 * seconds, 2)
    return round(5.0 * seconds, 2)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MockTencent/1.0"

    def log_message(self, fmt, *args):
        pass

    def _record(self, body: bytes):
        entry = {
            "method": self.command,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items() if k.lower() not in {"authorization", "x-api-key"}},
            "has_authorization": "authorization" in {k.lower() for k in self.headers},
            "realm": self._realm(),
            "body_len": len(body),
            "time": time.time(),
        }
        with _lock:
            requests_log.append(entry)
        return entry

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _json_body(self) -> dict:
        raw = self._body()
        try:
            v = json.loads(raw.decode("utf-8")) if raw else {}
            return v if isinstance(v, dict) else {"_value": v}
        except Exception:
            return {"_invalid": True}

    def _realm(self) -> str:
        auth = self.headers.get("Authorization") or ""
        if "global-token" in auth:
            return "global"
        return "cn"

    def do_GET(self):
        if self.path == "/healthz":
            return self._send_json({"status": "ok"})
        if self.path.startswith("/__test/log"):
            with _lock:
                return self._send_json({
                    "requests": requests_log,
                    "submit_counts": submit_counts,
                    "tasks": {tid: {"model": t.get("model"), "params": t.get("params"), "capability": t.get("capability"), "realm": t.get("realm"), "legacy": t.get("legacy", False), "request": t.get("request"), "billing": t.get("billing")} for tid, t in tasks.items()},
                })
        if self.path.startswith("/miora/v1/capabilities"):
            self._record(b"")
            return self._send_json(_capabilities(self._realm()))
        if self.path.startswith("/__test/reset"):
            with _lock:
                requests_log.clear()
                tasks.clear()
                uploaded.clear()
                for k in submit_counts:
                    submit_counts[k] = 0
            return self._send_json({"ok": True})
        return self._send_json({"error": {"message": "not found", "code": "not_found"}}, 404)

    def do_PUT(self):
        raw_body = self._body()
        self._record(raw_body)
        if self.path.startswith("/presigned-put/"):
            return self._send_json({"code": 0, "data": {"ok": True, "bytes": len(raw_body)}})
        return self._send_json({"code": 1, "msg": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/__test/reset":
            return self.do_GET()
        raw_body = self._body()
        entry = self._record(raw_body)
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            if not isinstance(body, dict):
                body = {}
        except Exception:
            return self._send_json({"code": 1, "msg": "invalid json"}, 400)
        if path == "/miora/v1/capabilities":
            return self._send_json(_capabilities(self._realm()))
        if path == "/miora/v1/uploads":
            return self._handle_upload(body)
        if path == "/miora/v1/tasks":
            return self._handle_miora_submit(body, entry)
        if path == "/miora/v1/tasks/batch-get":
            return self._handle_batch_get(body)
        if path.startswith("/miora/v1/tasks/") and path.endswith("/cancel"):
            tid = path.rsplit("/", 2)[-2]
            with _lock:
                if tid in tasks:
                    tasks[tid]["status"] = "failed"
            return self._send_json({"code": 0, "data": {"task_id": tid, "status": "cancelled"}})
        if path == "/v2/images/generations" or path == "/v2/images/edits":
            with _lock:
                submit_counts["legacy_image"] += 1
            model = body.get("model", "")
            prompt = body.get("prompt", "")
            images = body.get("image")
            legacy_request = {
                "path": path,
                "model": model,
                "image_count": len(images) if isinstance(images, list) else (1 if isinstance(images, str) and images else 0),
                "has_mask": bool(body.get("mask")),
                "size": body.get("size"),
                "quality": body.get("quality"),
                "n": body.get("n"),
            }
            with _lock:
                # Synchronous legacy images have no upstream task ID. Preserve a
                # synthetic log identity without prompt, image bytes or credentials.
                tid = "legacy-image-" + uuid.uuid4().hex[:16]
                tasks[tid] = {"model": model, "realm": self._realm(), "legacy": True}
                requests_log.append({"method": "legacy_image_request", "request": legacy_request, "time": time.time()})
            return self._send_json({"code": 0, "msg": "OK", "data": _legacy_image_response(model, prompt)})
        if path == "/v2/videos/generations":
            with _lock:
                submit_counts["legacy_video"] += 1
            tid = "1312831544-WandVideo-" + uuid.uuid4().hex[:16]
            seconds = body.get("seconds", 5)
            model = body.get("model", "minimax-video-h3")
            task = {
                "id": tid,
                "status": "completed",
                "created_at": int(time.time()),
                "completed_at": int(time.time()),
                "model": model,
                "realm": self._realm(),
                "legacy": True,
                "seconds": int(seconds) if str(seconds).isdigit() else 5,
                "data": [{"url": LEGACY_COS_URL}],
                "usage": {"credit": 57.14, "output_video_duration": int(seconds) if str(seconds).isdigit() else 5, "output_video_tokens": 200000},
                "size": "768P",
                "request": {
                    "model": model,
                    "seconds": body.get("seconds"),
                    "has_image_url": bool(body.get("image_url")),
                    "has_last_image_url": bool(body.get("last_image_url")),
                    "extra_parameters": body.get("extra_parameters"),
                },
            }
            with _lock:
                tasks[tid] = task
            return self._send_json({"code": 0, "msg": "OK", "data": {"id": tid, "status": "queued", "created_at": task["created_at"]}})
        if path == "/v2/videos/tasks":
            tid = body.get("task_id") or body.get("id")
            with _lock:
                task = tasks.get(tid)
            if not task:
                return self._send_json({"code": 10001, "msg": "task not found"}, 404)
            return self._send_json({"code": 0, "msg": "OK", "data": task})
        if path == "/v3/config":
            return self._send_json({"code": 0, "data": {"models": [], "modelPromotions": []}})
        return self._send_json({"code": 1, "msg": "not found", "data": None}, 404)

    def _handle_upload(self, body: dict):
        sha = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        file_key = "fk_" + sha
        with _lock:
            uploaded[file_key] = {"bytes": body.get("bytes", 0), "mime_type": body.get("mime_type", "image/png"), "sha256": body.get("sha256", "")}
        # Panel requires a presigned PUT target when reused=false; it must be
        # called WITHOUT the business Authorization header. The mock records
        # that header presence on /presigned-put for the E2E assertions.
        return self._send_json({
            "code": 0,
            "data": {
                "file_key": file_key,
                "reused": False,
                "upload": {
                    "url": f"http://{self.headers.get('Host')}/presigned-put/{file_key}",
                    "method": "PUT",
                    "headers": {"Content-Type": body.get("mime_type", "image/png"), "X-Mock-Presigned": "1"},
                },
            },
        })

    def _handle_miora_submit(self, body: dict, entry: dict):
        if not entry["headers"].get("idempotency-key"):
            return self._send_json({"code": 1, "msg": "Idempotency-Key is required"}, 400)
        capability = body.get("capability", "")
        model = body.get("model", "")
        params = body.get("params") or {}
        prompt = str(params.get("prompt", ""))
        if capability == "image.generate":
            kind = "image"
            with _lock:
                submit_counts["miora_image"] += 1
        elif capability == "video.generate":
            kind = "video"
            with _lock:
                submit_counts["miora_video"] += 1
        else:
            return self._send_json({"code": 1, "msg": "unknown capability"}, 400)
        tid = "mmt_" + uuid.uuid4().hex[:24]
        realm = self._realm()
        if "FORCE_FAIL" in prompt and kind == "video":
            task = {
                "task_id": tid,
                "status": "failed",
                "capability": capability,
                "model": model,
                "realm": realm,
                "params": params,
                "error": {"code": "content_blocked", "message": "synthetic content blocked for test"},
                "billing": {"actual_credit": "0"},
                "created_at": int(time.time()),
            }
            with _lock:
                tasks[tid] = task
            return self._send_json({"code": 0, "data": task})
        if kind == "image":
            ext = "png"
            output_format = params.get("output_format") or "png"
            if output_format in ("jpeg", "jpg"):
                ext = "jpg"
            elif output_format == "webp":
                ext = "webp"
            task = {
                "task_id": tid,
                "status": "succeeded",
                "capability": capability,
                "model": model,
                "realm": realm,
                "params": params,
                "created_at": int(time.time()),
                "effective_params": {"size": params.get("size") or params.get("resolution") or "2048x2048"},
                "artifacts": [
                    {"kind": "image", "mime_type": f"image/{'jpeg' if ext == 'jpg' else ext}", "url": _artifact_url("image", model, ext)}
                ],
                "billing": {"actual_credit": str(_image_credit(model))},
            }
            with _lock:
                tasks[tid] = task
            return self._send_json({"code": 0, "data": task})
        seconds = int(params.get("seconds") or 5)
        task = {
            "task_id": tid,
            "status": "succeeded",
            "capability": capability,
            "model": model,
            "realm": realm,
            "params": params,
            "created_at": int(time.time()),
            "effective_params": {"size": params.get("resolution") or "768P", "seconds": seconds},
            "seconds": seconds,
            "progress": 0,
            "artifacts": [
                {"kind": "video", "mime_type": "video/mp4", "url": _artifact_url("video", model, "mp4")}
            ],
            "billing": {"actual_credit": str(_video_credit(model, seconds))},
        }
        if os.environ.get("MOCK_VIDEO_ASYNC", "1") == "1":
            task["status"] = "queued"
            task["artifacts"] = []
            task["billing"] = {}
        with _lock:
            tasks[tid] = task
        return self._send_json({"code": 0, "data": {"task_id": tid, "status": task["status"], "next_poll_after_ms": 100}})

    def _handle_batch_get(self, body: dict):
        ids = body.get("task_ids") or []
        out = []
        with _lock:
            for tid in ids:
                t = tasks.get(tid)
                if not t:
                    continue
                if t.get("capability") == "video.generate" and t.get("status") == "queued":
                    t["status"] = "succeeded"
                    t["progress"] = 100
                    t["artifacts"] = [{"kind": "video", "mime_type": "video/mp4", "url": _artifact_url("video", t.get("model", ""), "mp4")}]
                    t["billing"] = {"actual_credit": str(_video_credit(t.get("model", ""), int(t.get("seconds") or 5)))}
                out.append(t)
        return self._send_json({"code": 0, "data": {"tasks": out}})


def main():
    port = int(os.environ.get("MOCK_PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"mock tencent upstream listening on :{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
