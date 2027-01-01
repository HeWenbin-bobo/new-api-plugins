#!/usr/bin/env python3
"""Submit and poll jihuarst video tasks with URL/model fallback."""

from __future__ import annotations

import base64
import argparse
import http.client
import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

BASE_URLS = [
    "http://222.211.75.198:3000",
    "https://gz-api.jihuarst.top:8443",
    "https://api.jihuarst.top",
    "https://sg-api.jihuarst.top",
]
MODELS = ["minimax-video-h3", "kling-video-v3"]
PANEL_MODELS = [
    "global:minimax-h3", "minimax-h3", "minimax-video-h3", "kling-video-v3",
    "global:wan-3.0", "wan-3.0", "global:custom-model-happywan",
    "custom-model-happywan", "global:custom-model-happywan-prime",
    "custom-model-happywan-prime", "global:seedance-2.5", "seedance-2.5",
    "global:pixverse-video-v7-f", "pixverse-video-v7-f",
]
MIORA_VIDEO_MODELS = [
    "minimax-h3",
    "wan-3.0",
    "custom-model-happywan",
    "custom-model-happywan-prime",
    "seedance-2.5",
    "pixverse-video-v7-f",
]
SUPPORTED_MODELS = list(dict.fromkeys(PANEL_MODELS + MODELS))
GATEWAYS = {"auto", "jihuarst", "panel"}
PANEL_MAX_JSON_BODY_BYTES = 4 * 1024 * 1024
PANEL_SAFE_JSON_BODY_BYTES = 3_800_000
IMAGE_MAX_BYTES = 30 * 1024 * 1024
REFERENCE_VIDEO_MAX_BYTES = 300 * 1024 * 1024
REFERENCE_AUDIO_MAX_BYTES = 50 * 1024 * 1024
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"
LOGGER = logging.getLogger("jihuarst-video")
SECRET_PATTERN = re.compile(r"(?i)\bsk-[A-Za-z0-9_-]+\b")
URL_PATTERN = re.compile(r"(?i)https?://\S+")
MAX_ERROR_SUMMARY_CHARS = 300
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 1024 * 1024 * 1024

_MEDIA_LIMITS = {
    "image": ("IMAGE_MAX_BYTES", "参考图"),
    "video": ("REFERENCE_VIDEO_MAX_BYTES", "参考视频"),
    "audio": ("REFERENCE_AUDIO_MAX_BYTES", "参考音频"),
}
_MIME_OVERRIDES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

PENDING = {"queued", "pending", "submitted", "processing", "in_progress", "running"}
SUCCESS = {"completed", "succeeded"}
FAILURE = {"failed", "rejected", "cancelled", "lost"}


@dataclass(frozen=True)
class GenerationResult:
    base_url: str
    model: str
    task_id: str
    path: Path


class VideoDownloadError(RuntimeError):
    """Retryable remote MP4 failure; never wrap local output or programming errors."""


class TaskTerminalError(RuntimeError):
    """The upstream explicitly rejected or ended the task; fallback is allowed."""


class PaidDeliveryError(RuntimeError):
    """A task ID exists, so automatic fallback could create another paid task."""


def redact_secrets(text: str, api_key: str) -> str:
    """Remove the configured key and common token-shaped strings from errors."""
    redacted = SECRET_PATTERN.sub("[REDACTED]", text)
    return redacted.replace(api_key, "[REDACTED]") if api_key else redacted


def load_api_key() -> str:
    """Read the key from the skill-local config without exposing it in logs."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取 {CONFIG_PATH}: {exc}") from exc
    if not isinstance(config, dict):
        raise ValueError(f"{CONFIG_PATH} 必须包含 JSON 对象")
    api_key = config.get("api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(f"{CONFIG_PATH} 中缺少有效的 api_key")
    return api_key.strip()


def _validate_model_id(model: str) -> str:
    if (
        not isinstance(model, str)
        or not model
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in model)
    ):
        raise ValueError("模型 ID 必须是非空字符串且不能包含空白或控制字符")
    return model


def resolve_gateway(base_url: str, gateway: str = "auto") -> str:
    """Resolve the gateway protocol mode for one base URL."""
    if gateway not in GATEWAYS:
        raise ValueError(f"未知 gateway 模式: {gateway}")
    if gateway != "auto":
        return gateway
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("网关 URL 不能为空")
    try:
        parts = urllib.parse.urlsplit(base_url.strip())
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"无效的网关 URL（端口或格式错误）: {exc}") from exc
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        raise ValueError("无效的网关 URL（仅支持带主机名的 HTTP(S) 地址）")
    if port == 7863 or "panel" in host or "wb2api" in host:
        return "panel"
    return "jihuarst"


def _media_data_url(path: Path, kind: str = "image") -> str:
    limit_name, label = _MEDIA_LIMITS[kind]
    max_bytes = globals()[limit_name]
    if not path.is_file():
        raise ValueError(f"{label}不存在: {path}")
    if path.stat().st_size > max_bytes:
        raise ValueError(f"{label}超过 {max_bytes // (1024 * 1024)} MiB 大小上限: {path}")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"{label}为空文件: {path}")
    if len(data) > max_bytes:
        raise ValueError(f"{label}超过 {max_bytes // (1024 * 1024)} MiB 大小上限: {path}")
    mime = (
        _MIME_OVERRIDES.get(path.suffix.lower())
        or mimetypes.guess_type(path.name)[0]
        or "application/octet-stream"
    )
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _validate_panel_media_budget(
    reference: Path | None,
    last_image: Path | None,
    reference_images: Sequence[Path],
    reference_videos: Sequence[Path],
    reference_audios: Sequence[Path],
) -> None:
    """Reject oversized local media before any file is read or base64-encoded."""
    total = 0
    for path in [p for p in [reference, last_image, *reference_images, *reference_videos, *reference_audios] if p is not None]:
        if not path.is_file():
            raise ValueError(f"参考素材不存在: {path}")
        size = path.stat().st_size
        if size == 0:
            raise ValueError(f"参考素材为空文件: {path}")
        total += size
    # Base64 inflates by a third; leave headroom for prompt/model/other JSON fields
    # under Panel's 4 MiB body cap so oversized media never reaches HTTP.
    estimated = (total * 4 // 3) + 4096
    if estimated > PANEL_SAFE_JSON_BODY_BYTES:
        raise ValueError(
            f"参考素材 base64 后预计 {estimated} 字节，超过 Panel 视频 JSON 请求体安全余量 "
            f"{PANEL_SAFE_JSON_BODY_BYTES} 字节（网关上限 {PANEL_MAX_JSON_BODY_BYTES} 字节 / 4 MiB）；"
            "请先压缩或缩小本地图片/素材后重试"
        )


def _reference_data_url(path: Path) -> str:
    return _media_data_url(path, "image")


def _build_submit_request(
    base_url: str,
    model: str,
    prompt: str,
    api_key: str,
    seconds: float,
    size: str | None,
    reference: str | None,
    *,
    mode: str = "jihuarst",
    last_image: str | None = None,
    reference_images: Sequence[str] = (),
    reference_videos: Sequence[str] = (),
    reference_audios: Sequence[str] = (),
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    audio: bool | None = None,
) -> urllib.request.Request:
    payload: dict[str, object]
    if mode == "panel":
        payload = {"model": model, "prompt": prompt, "seconds": int(seconds)}
        if reference is not None:
            payload["image"] = reference
        if last_image is not None:
            payload["last_image"] = last_image
        if reference_images:
            payload["reference_images"] = list(reference_images)
        if reference_videos:
            payload["reference_videos"] = list(reference_videos)
        if reference_audios:
            payload["reference_audios"] = list(reference_audios)
        if resolution:
            payload["resolution"] = resolution
        if aspect_ratio:
            payload["aspect_ratio"] = aspect_ratio
        if audio is not None:
            payload["audio"] = audio
    else:
        payload = {"model": model, "prompt": prompt, "seconds": str(seconds)}
        if reference is not None:
            payload["input_reference"] = reference
    if size is not None:
        payload["size"] = size
    body = json.dumps(payload).encode("utf-8")
    if mode == "panel" and len(body) > PANEL_SAFE_JSON_BODY_BYTES:
        raise ValueError(
            f"Panel 视频 JSON 请求体超过 {PANEL_SAFE_JSON_BODY_BYTES} 字节安全余量"
            f"（网关限制 {PANEL_MAX_JSON_BODY_BYTES} 字节 / 4 MiB）；"
            "请压缩或缩小参考图片/素材后重试"
        )
    return urllib.request.Request(
        base_url.rstrip("/") + "/v1/videos",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )


def _validate_timing(timeout: float, poll_interval: float, max_wait: float) -> None:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout 必须是有限正数")
    if not math.isfinite(poll_interval) or poll_interval < 0:
        raise ValueError("poll_interval 必须是有限非负数")
    if not math.isfinite(max_wait) or max_wait <= 0:
        raise ValueError("max_wait 必须是有限正数")


def _normalized_origin(url: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    default_port = {"http": 80, "https": 443}.get(scheme)
    port = parts.port if parts.port is not None else default_port
    return scheme, (parts.hostname or "").lower(), port


class _CredentialRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow HTTP(S) redirects without forwarding credentials across origins."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: http.client.HTTPResponse,
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        try:
            target = urllib.parse.urljoin(req.full_url, newurl)
            if urllib.parse.urlsplit(target).scheme.lower() not in {"http", "https"}:
                raise ValueError("重定向仅允许 HTTP(S) 目标")
            # An HTTPS source must never be downgraded to plaintext HTTP.
            if _normalized_origin(req.full_url)[0] == "https" and _normalized_origin(target)[0] == "http":
                raise ValueError("重定向不允许从 HTTPS 降级到 HTTP")
            if req.data is not None and code in {307, 308}:
                redirected = urllib.request.Request(
                    target, data=req.data, headers=dict(req.header_items()),
                    origin_req_host=req.origin_req_host,
                    unverifiable=True, method=req.get_method(),
                )
            else:
                redirected = super().redirect_request(req, fp, code, msg, headers, target)
            if redirected is not None and _normalized_origin(req.full_url) != _normalized_origin(target):
                redirected.remove_header("Authorization")
            return redirected
        finally:
            fp.close()


def _resolved_addresses(hostname: str, port: int, allow_private: bool = False) -> list[str]:
    """Resolve once and reject non-public results unless explicitly testing locally."""
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if address not in addresses:
            addresses.append(address)
    if not allow_private and any(
        not address.is_global or address.is_multicast or address.is_reserved
        for address in addresses
    ):
        raise ValueError("视频地址仅允许公网 HTTP(S)")
    return [str(address) for address in addresses]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connect to a validated numeric IP without a second DNS resolution."""

    allow_private_addresses = False

    def connect(self) -> None:
        addresses = _resolved_addresses(self.host, self.port, self.allow_private_addresses)
        last_error: OSError | None = None
        for address in addresses:
            try:
                self.sock = socket.create_connection(
                    (address, self.port), self.timeout, self.source_address,
                )
                if self._tunnel_host:
                    self._tunnel()
                return
            except OSError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        raise OSError("视频地址没有可用 IP")


class _PinnedHTTPSConnection(_PinnedHTTPConnection, http.client.HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        self.sock = self._context.wrap_socket(
            self.sock, server_hostname=self._tunnel_host or self.host,
        )


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(self.connection_class, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(self.connection_class, req, context=self._context)


class _SameOriginOnlyRedirectHandler(_CredentialRedirectHandler):
    """Private-base redirect policy: never follow a redirect to another origin.

    Used only when a caller explicitly trusts a private/loopback base URL. The
    default public handler still allows cross-origin redirects with credential
    stripping; this stricter handler keeps the private trust scoped to the exact
    base host and effective port so a Panel response cannot redirect a submit,
    poll or same-origin content download to a metadata/private/other host.
    """

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: http.client.HTTPResponse,
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        target = urllib.parse.urljoin(req.full_url, newurl)
        # Hostname and effective port must stay identical. The parent still
        # rejects HTTPS→HTTP downgrades and strips Authorization on any change
        # of origin, so an upgrade to HTTPS on the same host remains possible.
        if _normalized_origin(req.full_url)[1:] != _normalized_origin(target)[1:]:
            raise ValueError("私网网关请求不允许跨源重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener(
    allow_private: bool = False,
    redirect_handler: urllib.request.HTTPRedirectHandler | None = None,
) -> urllib.request.OpenerDirector:
    """Build an opener with validated-IP downloads and no global installation."""
    class HTTPConnection(_PinnedHTTPConnection):
        allow_private_addresses = allow_private

    class HTTPSConnection(_PinnedHTTPSConnection):
        allow_private_addresses = allow_private

    http_handler = _PinnedHTTPHandler()
    http_handler.connection_class = HTTPConnection
    https_handler = _PinnedHTTPSHandler()
    https_handler.connection_class = HTTPSConnection
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        redirect_handler if redirect_handler is not None else _CredentialRedirectHandler(),
        http_handler, https_handler,
    )


def _build_private_base_opener() -> urllib.request.OpenerDirector:
    """Opener for an explicitly trusted private base URL, restricted to its origin."""
    return _build_opener(allow_private=True, redirect_handler=_SameOriginOnlyRedirectHandler())


_JSON_OPENER = _build_opener()
_DOWNLOAD_OPENER = _build_opener()


def _read_json(
    request: urllib.request.Request,
    timeout: float,
    *,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict:
    active_opener = _JSON_OPENER if opener is None else opener
    with active_opener.open(request, timeout=timeout) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("API 响应过大")
    result = json.loads(body.decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("API 响应必须是 JSON 对象")
    return result


def _terminal_reason(result: dict, api_key: str) -> str:
    error = result.get("error")
    reason = error.get("message") if isinstance(error, dict) else None
    if not isinstance(reason, str):
        reason = result.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return ""
    # Upstream failure text is untrusted: never relay URLs, keys or huge bodies.
    cleaned = URL_PATTERN.sub("[URL]", redact_secrets(reason, api_key)).strip()
    return cleaned[:200]


def _poll_task(
    base_url: str,
    task_id: str,
    api_key: str,
    timeout: float,
    poll_interval: float,
    max_wait: float,
    *,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict:
    _validate_timing(timeout, poll_interval, max_wait)
    url = base_url.rstrip("/") + "/v1/videos/" + urllib.parse.quote(task_id, safe="")
    started = time.monotonic()
    while True:
        if time.monotonic() - started >= max_wait:
            raise RuntimeError(f"视频任务等待超过 max_wait={max_wait} 秒")
        request = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            method="GET",
        )
        result = (
            _read_json(request, timeout) if opener is None
            else _read_json(request, timeout, opener=opener)
        )
        status = result.get("status")
        if status in SUCCESS:
            return result
        if status in FAILURE:
            message = f"视频任务终止，状态: {redact_secrets(str(status), api_key)}"
            reason = _terminal_reason(result, api_key)
            if reason:
                message += " | " + reason
            raise TaskTerminalError(message)
        if status not in PENDING:
            raise RuntimeError(f"视频任务返回未知状态: {redact_secrets(str(status), api_key)}")
        time.sleep(poll_interval)


def _download_video(
    url: str,
    output_path: Path,
    api_key: str,
    base_url: str,
    timeout: float,
    *,
    opener: urllib.request.OpenerDirector | None = None,
) -> Path:
    """Stream a validated MP4 to a sibling temporary file, then replace atomically."""
    try:
        video_url = urllib.parse.urljoin(base_url.rstrip("/") + "/", url)
        if urllib.parse.urlsplit(video_url).scheme.lower() not in {"http", "https"}:
            raise VideoDownloadError("视频下载仅允许 HTTP(S) 地址")
        headers = {}
        if _normalized_origin(video_url) == _normalized_origin(base_url):
            headers["Authorization"] = f"Bearer {api_key}"
        request = urllib.request.Request(video_url, headers=headers, method="GET")
    except VideoDownloadError:
        raise
    except ValueError as exc:
        raise VideoDownloadError(
            f"远程视频地址无效: {type(exc).__name__}: {exc}"
        ) from exc
    active_opener = _DOWNLOAD_OPENER if opener is None else opener
    temp_name: str | None = None
    try:
        try:
            response = active_opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            try:
                raise VideoDownloadError(f"远程视频请求失败: HTTP {exc.code}") from exc
            finally:
                exc.close()
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise VideoDownloadError(f"远程视频请求失败: {type(exc).__name__}: {exc}") from exc
        download_error: BaseException | None = None
        try:
            try:
                first_chunk = response.read(65536)
            except (OSError, http.client.HTTPException, ValueError) as exc:
                raise VideoDownloadError(
                    f"远程视频读取失败: {type(exc).__name__}: {exc}"
                ) from exc
            if first_chunk[4:8] != b"ftyp":
                raise VideoDownloadError("远程响应不是有效的 MP4 文件")
            with tempfile.NamedTemporaryFile(dir=output_path.parent, delete=False) as temporary:
                temp_name = temporary.name
                written = 0
                temporary.write(first_chunk)
                written += len(first_chunk)
                if written > MAX_VIDEO_BYTES:
                    raise VideoDownloadError("远程视频超过大小上限")
                while True:
                    try:
                        chunk = response.read(65536)
                    except (OSError, http.client.HTTPException, ValueError) as exc:
                        raise VideoDownloadError(
                            f"远程视频读取失败: {type(exc).__name__}: {exc}"
                        ) from exc
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_VIDEO_BYTES:
                        raise VideoDownloadError("远程视频超过大小上限")
                    temporary.write(chunk)
                temporary.flush()
                os.fsync(temporary.fileno())
        except BaseException as exc:
            download_error = exc
            raise
        finally:
            try:
                response.close()
            except (OSError, http.client.HTTPException, ValueError) as exc:
                if download_error is None:
                    raise VideoDownloadError(
                        f"远程视频关闭失败: {type(exc).__name__}: {exc}"
                    ) from exc
        os.replace(temp_name, output_path)
        return output_path
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="生成并下载 jihuarst 视频")
    parser.add_argument("prompt")
    parser.add_argument("-o", "--output", type=Path, default=Path("jihuarst-video.mp4"))
    parser.add_argument("-r", "--ref", type=Path)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--size")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--poll-interval", type=float, default=5)
    parser.add_argument("--max-wait", type=float, default=1800)
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--gateway", choices=sorted(GATEWAYS), default="auto")
    parser.add_argument("--resolution")
    parser.add_argument("--aspect-ratio")
    parser.add_argument("--last-image", type=Path)
    parser.add_argument("--reference-image", type=Path, action="append", default=[])
    parser.add_argument("--reference-video", type=Path, action="append", default=[])
    parser.add_argument("--reference-audio", type=Path, action="append", default=[])
    audio_group = parser.add_mutually_exclusive_group()
    audio_group.add_argument("--audio", dest="audio", action="store_true")
    audio_group.add_argument("--no-audio", dest="audio", action="store_false")
    parser.set_defaults(audio=None)
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.model is not None:
        try:
            _validate_model_id(args.model)
        except ValueError as exc:
            parser.error(str(exc))
    api_key = ""
    try:
        api_key = load_api_key()
        result = generate_video(
            args.prompt, args.output, api_key,
            [args.base_url] if args.base_url else BASE_URLS,
            [args.model] if args.model else None,
            timeout=args.timeout, poll_interval=args.poll_interval,
            max_wait=args.max_wait, seconds=args.seconds, size=args.size,
            reference=args.ref, gateway=args.gateway,
            resolution=args.resolution, aspect_ratio=args.aspect_ratio,
            last_image=args.last_image,
            reference_images=args.reference_image,
            reference_videos=args.reference_video,
            reference_audios=args.reference_audio,
            audio=args.audio,
            allow_private_base=args.base_url is not None,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(redact_secrets(str(exc), api_key), file=sys.stderr)
        return 1
    if args.json_output:
        json.dump({
            "base_url": result.base_url, "model": result.model,
            "task_id": redact_secrets(result.task_id, api_key), "path": str(result.path),
        }, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        LOGGER.info("视频已保存: %s", result.path)
    return 0


def generate_video(
    prompt: str,
    output_path: Path,
    api_key: str,
    base_urls: Sequence[str] = BASE_URLS,
    models: Sequence[str] | None = None,
    timeout: float = 30.0,
    poll_interval: float = 5.0,
    max_wait: float = 1800.0,
    seconds: float = 5,
    size: str | None = None,
    reference: Path | None = None,
    gateway: str = "auto",
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    last_image: Path | None = None,
    reference_images: Sequence[Path] = (),
    reference_videos: Sequence[Path] = (),
    reference_audios: Sequence[Path] = (),
    audio: bool | None = None,
    allow_private_base: bool = False,
) -> GenerationResult:
    """Try every model within each URL and return the first completed download."""
    if not prompt.strip():
        raise ValueError("提示词不能为空")
    if not api_key.strip():
        raise ValueError("API key 不能为空")
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("seconds 必须是有限正数")
    _validate_timing(timeout, poll_interval, max_wait)
    selected_models = [_validate_model_id(model) for model in models] if models is not None else None
    modes = [resolve_gateway(base_url, gateway) for base_url in base_urls]
    if "panel" in modes and not float(seconds).is_integer():
        raise ValueError("Panel 视频的 seconds 必须是正整数")
    if "panel" in modes and last_image is not None and reference is None:
        raise ValueError("尾帧需要同时提供首帧 -r")
    if "panel" in modes and (reference is not None or last_image is not None) and (
        reference_images or reference_videos or reference_audios
    ):
        raise ValueError("首帧/尾帧与参考素材不能同时提供")
    if "jihuarst" in modes and (
        last_image is not None
        or reference_images
        or reference_videos
        or reference_audios
        or resolution is not None
        or aspect_ratio is not None
        or audio is not None
    ):
        raise ValueError("仅 Panel 网关模式支持尾帧/参考素材、resolution、aspect_ratio 与 audio 参数")
    if "panel" in modes:
        _validate_panel_media_budget(reference, last_image, reference_images, reference_videos, reference_audios)
    reference_url = _reference_data_url(reference) if reference is not None else None
    last_image_url = _reference_data_url(last_image) if last_image is not None else None
    reference_image_urls = [_media_data_url(path, "image") for path in reference_images]
    reference_video_urls = [_media_data_url(path, "video") for path in reference_videos]
    reference_audio_urls = [_media_data_url(path, "audio") for path in reference_audios]
    if "panel" in modes:
        # Validate the local Panel body once before any URL/model attempt, so
        # oversized base64 media cannot trigger another billable combination.
        _build_submit_request(
            base_urls[modes.index("panel")], selected_models[0] if selected_models else PANEL_MODELS[0],
            prompt, api_key, seconds, size, reference_url,
            mode="panel", last_image=last_image_url,
            reference_images=reference_image_urls,
            reference_videos=reference_video_urls,
            reference_audios=reference_audio_urls,
            resolution=resolution, aspect_ratio=aspect_ratio, audio=audio,
        )
    private_opener = _build_private_base_opener() if allow_private_base else None

    errors: list[str] = []
    targets = [
        (base_url, model, mode)
        for base_url, mode in zip(base_urls, modes)
        for model in (
            selected_models if selected_models is not None
            else (PANEL_MODELS if mode == "panel" else MODELS)
        )
    ]
    total = len(targets)
    for attempt, (base_url, model, mode) in enumerate(targets, 1):
        attempt_target = redact_secrets(f"{base_url} | {model}", api_key)
        LOGGER.info("尝试 %d/%d: %s", attempt, total, attempt_target)
        try:
            request = _build_submit_request(
                base_url, model, prompt, api_key, seconds, size, reference_url,
                mode=mode, last_image=last_image_url,
                reference_images=reference_image_urls,
                reference_videos=reference_video_urls,
                reference_audios=reference_audio_urls,
                resolution=resolution, aspect_ratio=aspect_ratio, audio=audio,
            )
            submitted = (
                _read_json(request, timeout) if private_opener is None
                else _read_json(request, timeout, opener=private_opener)
            )
            task_id = submitted.get("id")
            if not isinstance(task_id, str) or not task_id.strip():
                raise ValueError("API 未返回有效的任务 id")
            task_id = task_id.strip()
            LOGGER.info(
                "任务已提交: %s | %s", attempt_target,
                redact_secrets(task_id, api_key),
            )
            try:
                completed = (
                    _poll_task(
                        base_url, task_id, api_key, timeout, poll_interval, max_wait,
                    ) if private_opener is None else _poll_task(
                        base_url, task_id, api_key, timeout, poll_interval, max_wait,
                        opener=private_opener,
                    )
                )
            except TaskTerminalError:
                raise
            except urllib.error.HTTPError as exc:
                exc.close()
                raise PaidDeliveryError(
                    f"视频任务可能已计费，但轮询失败；未提交新的请求或任务。"
                    f"任务 ID: {redact_secrets(task_id, api_key)}"
                    f"（{attempt_target}），HTTP {exc.code}"
                ) from None
            except (OSError, http.client.HTTPException, ValueError, RuntimeError) as exc:
                raise PaidDeliveryError(
                    f"视频任务可能已计费，但轮询失败；未提交新的请求或任务。"
                    f"任务 ID: {redact_secrets(task_id, api_key)}"
                    f"（{attempt_target}）\n{type(exc).__name__}: "
                    f"{redact_secrets(str(exc), api_key)}"
                    f"\n请使用同一任务 ID 只读查询或恢复，不要直接重新生成。"
                ) from exc
        except urllib.error.HTTPError as exc:
            try:
                summary = f"{base_url} | {model} | HTTP {exc.code}"
            finally:
                exc.close()
        except PaidDeliveryError:
            raise
        except (OSError, http.client.HTTPException, ValueError, RuntimeError) as exc:
            summary = (
                f"{base_url} | {model} | {type(exc).__name__}: {exc}"
            )
        else:
            content_url = (
                base_url.rstrip("/") + "/v1/videos/"
                + urllib.parse.quote(task_id, safe="") + "/content"
            )
            video_urls = [content_url]
            for field in ("data", "videos", "url"):
                value = completed.get(field)
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    value = value[0].get("url")
                if isinstance(value, str) and value.strip() and value.strip() not in video_urls:
                    video_urls.insert(0, value.strip())
            delivery_errors: list[str] = []
            for index, video_url in enumerate(video_urls):
                try:
                    download_opener = private_opener
                    if download_opener is not None:
                        try:
                            download_url = urllib.parse.urljoin(base_url.rstrip("/") + "/", video_url)
                            download_origin = _normalized_origin(download_url)
                            base_origin = _normalized_origin(base_url)
                            if download_origin != base_origin:
                                # Only the explicitly trusted base origin may use
                                # private networking; COS/other origins stay public-only.
                                download_opener = None
                        except ValueError:
                            download_opener = None
                    path = (
                        _download_video(
                            video_url, output_path, api_key, base_url, timeout,
                        ) if download_opener is None else _download_video(
                            video_url, output_path, api_key, base_url, timeout,
                            opener=download_opener,
                        )
                    )
                except VideoDownloadError as exc:
                    delivery_errors.append(
                        f"{type(exc).__name__}: {redact_secrets(str(exc), api_key)}"
                    )
                    if index < len(video_urls) - 1:
                        LOGGER.warning(
                            "返回地址下载失败，尝试同任务下一候选地址: %s | %s | %s",
                            attempt_target, redact_secrets(task_id, api_key),
                            type(exc).__name__,
                        )
                        continue
                else:
                    return GenerationResult(base_url, model, task_id, path)
            # The paid task exists and finished; only its delivery failed.
            # Falling through to the next combination would submit a new task.
            raise PaidDeliveryError(
                f"视频任务已计费，但视频下载失败，未提交新的请求或任务。"
                f"任务 ID: {redact_secrets(task_id, api_key)}"
                f"（{attempt_target}）\n"
                + "\n".join(delivery_errors)
                + "\n请使用同一任务 ID 重试下载，或检查网关的 content/artifact 代理。"
            )
        summary = redact_secrets(summary, api_key)[:MAX_ERROR_SUMMARY_CHARS]
        errors.append(summary)
        LOGGER.warning("失败: %s", summary)

    details = "\n".join(errors)
    raise RuntimeError(
        f"{total} 次 URL/模型组合尝试均失败；jihuarst 视频 skill 当前无法使用。\n{details}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
