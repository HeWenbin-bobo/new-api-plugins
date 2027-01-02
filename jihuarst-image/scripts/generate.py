#!/usr/bin/env python3
"""Generate or edit images through configured Jihuarst or WorkBuddy Panel gateways.

Supports two server modes:

* ``/v1/images/generations`` -- text-to-image (JSON body).
* ``/v1/images/edits``       -- image-to-image / reference guided editing
  (Jihuarst: multipart body with ``image``/``image[]`` and optional ``mask``;
  Panel: JSON body with ``image`` array of data URLs and optional ``mask``).

Every URL is tried in turn; within a URL every model is tried; the first
combination that returns a usable image wins.  Only the Python standard
library is required at runtime and for the offline tests.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import http.client
import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
import socket
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

BASE_URLS = [
    "http://222.211.75.198:3000",
    "https://gz-api.jihuarst.top:8443",
    "https://api.jihuarst.top",
    "https://sg-api.jihuarst.top",
]
GPT26_MODELS = ["gpt-image-2.6-sunburst", "gpt-image-2.6-exact", "gpt-image-2.6-flare"]
GPT_MODELS = [*GPT26_MODELS, "gpt-image-2.5", "gpt-image-2.5-flare", "gpt-image-2"]
MODELS = [*GPT_MODELS, "hunyuan-image-alpha"]
EDIT_MODELS = [*GPT_MODELS, "hunyuan-image-alpha-edit"]
PANEL_LEGACY_IMAGE_MODELS = ["hunyuan-image-alpha", "hunyuan-image-alpha-edit"]
MIORA_IMAGE_MODELS = [
    "hy-image-3.5-official", "hy-image-3.5", "nano-banana-3",
    "midjourney-v8.2", "gpt-image-2.6-sunburst-f",
]
PANEL_MODELS = [
    "global:hy-image-3.5-official", "hy-image-3.5-official", "hy-image-3.5",
    "global:nano-banana-3", "nano-banana-3", "global:midjourney-v8.2",
    "midjourney-v8.2", "global:gpt-image-2.6-sunburst-f",
    "gpt-image-2.6-sunburst-f", "hunyuan-image-alpha",
]
PANEL_EDIT_MODELS = [
    "global:hy-image-3.5-official", "hy-image-3.5-official", "hy-image-3.5",
    "global:nano-banana-3", "nano-banana-3", "global:gpt-image-2.6-sunburst-f",
    "gpt-image-2.6-sunburst-f", "hunyuan-image-alpha-edit",
]
PANEL_MASK_MODELS = ["hunyuan-image-alpha-edit"]
GATEWAY_MODES = {"auto", "jihuarst", "panel"}
LEGACY_IMAGE_MODEL_IDS = frozenset({
    "hunyuan-image-alpha", "hunyuan-image-alpha-edit",
    "cn:hunyuan-image-alpha", "cn:hunyuan-image-alpha-edit",
    "global:hy-image-3.5",
})
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"
LOGGER = logging.getLogger("jihuarst-image")
SECRET_PATTERN = re.compile(r"(?i)\bsk-[A-Za-z0-9_-]+\b")
BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{4,}={0,2}")
# Upstream errors can echo credentials embedded in URLs or request payloads.
ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|authorization|credential)"
    r"(\s*[=:]\s*|\s*\"\s*:\s*\")([^\s&,\"'}]{4,})"
)

# The upstream silently raises any request below this pixel budget to a
# 1254x1254 default.  Verified against the live gateway: 1024x1024 and
# 512x512 both came back as 1254x1254, while 1024x1536 / 1536x1024 were kept.
MIN_HONOURED_PIXELS = 1254 * 1254
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_IMAGE_COUNT = 10
MAX_TOTAL_IMAGE_BYTES = 256 * 1024 * 1024
# The decoded ceiling is 64 MB, so the base64 text can never exceed ~86 MB.
MAX_ENCODED_IMAGE_CHARS = 4 * (MAX_IMAGE_BYTES // 3 + 2)
MAX_RESPONSE_BYTES = 256 * 1024 * 1024
MAX_ERROR_BODY_BYTES = 64 * 1024
MAX_REFERENCE_BYTES = 64 * 1024 * 1024
# Miora uploads cap each reference at 30 MiB; Panel caps JSON bodies at 64 MiB.
MAX_PANEL_REFERENCE_BYTES = 30 * 1024 * 1024
MAX_PANEL_BODY_BYTES = 60 * 1024 * 1024

ENDPOINT_GENERATIONS = "/v1/images/generations"
ENDPOINT_EDITS = "/v1/images/edits"


class _ImageDownloadError(RuntimeError):
    """Image retrieval failed for one entry of an already-paid response."""


class _PaidDeliveryError(RuntimeError):
    """A paid response could not be delivered by this URL/model combination."""


class _HTTPOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def _validate_redirect(self, req: urllib.request.Request, newurl: str) -> None:
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        if new.scheme.lower() not in {"http", "https"}:
            raise _ImageDownloadError("图片重定向仅支持 HTTP(S)")
        if old.scheme.lower() == "https" and new.scheme.lower() == "http":
            raise _ImageDownloadError("图片重定向不允许从 HTTPS 降级到 HTTP")

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str,
        headers: Any, newurl: str,
    ) -> urllib.request.Request | None:
        try:
            self._validate_redirect(req, newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        finally:
            # Do not let urllib drain an untrusted, potentially endless redirect body.
            fp.close()


class _SameOriginRedirectHandler(_HTTPOnlyRedirectHandler):
    def _validate_redirect(self, req: urllib.request.Request, newurl: str) -> None:
        super()._validate_redirect(req, newurl)
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        old_origin = (
            old.scheme.lower(), old.hostname,
            old.port or (443 if old.scheme.lower() == "https" else 80),
        )
        new_origin = (
            new.scheme.lower(), new.hostname,
            new.port or (443 if new.scheme.lower() == "https" else 80),
        )
        if old_origin != new_origin:
            raise _ImageDownloadError("生成接口重定向仅允许同源 HTTP(S)")


def _resolved_addresses(hostname: str, port: int,
                        allow_private: bool = False) -> list[str]:
    """Resolve once, rejecting non-public results unless explicitly testing locally."""
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if address not in addresses:
            addresses.append(address)
    if not allow_private and any(
        not address.is_global or address.is_multicast or address.is_reserved
        for address in addresses
    ):
        raise _ImageDownloadError("图片地址仅允许公网 HTTP(S)")
    return [str(address) for address in addresses]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connect to a validated numeric address, not a second DNS resolution."""

    allow_private_addresses = False

    def connect(self) -> None:
        addresses = _resolved_addresses(
            self.host, self.port, self.allow_private_addresses,
        )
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
        raise OSError("图片地址没有可用 IP")


class _PinnedHTTPSConnection(_PinnedHTTPConnection, http.client.HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        self.sock = self._context.wrap_socket(
            self.sock, server_hostname=self._tunnel_host or self.host,
        )


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    connection_class = _PinnedHTTPConnection

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(self.connection_class, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    connection_class = _PinnedHTTPSConnection

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(self.connection_class, req, context=self._context)


def _build_image_opener(allow_private: bool = False) -> urllib.request.OpenerDirector:
    class HTTPConnection(_PinnedHTTPConnection):
        allow_private_addresses = allow_private

    class HTTPSConnection(_PinnedHTTPSConnection):
        allow_private_addresses = allow_private

    http_handler = _PinnedHTTPHandler()
    http_handler.connection_class = HTTPConnection
    https_handler = _PinnedHTTPSHandler()
    https_handler.connection_class = HTTPSConnection
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _HTTPOnlyRedirectHandler,
        http_handler, https_handler,
    )
    # Python's default UA is denied by some public image CDNs. Keep the
    # validated direct connection and credential isolation unchanged.
    opener.addheaders = [("User-Agent", "Mozilla/5.0")]
    return opener


_IMAGE_OPENER = _build_image_opener()
# Never route gateway API keys through environment HTTP_PROXY variables.
_GENERATION_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _SameOriginRedirectHandler,
)


def resolve_gateway(base_url: str, gateway: str = "auto") -> str:
    """Resolve one base URL's gateway mode (``jihuarst`` or ``panel``).

    ``auto`` detects Panel by port 7863 or a hostname containing ``panel`` /
    ``wb2api``; explicit modes override detection for every base URL.
    """
    if gateway not in GATEWAY_MODES:
        raise ValueError(f"不支持的网关模式: {gateway}")
    if gateway != "auto":
        return gateway
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Base URL 不能为空")
    try:
        parts = urllib.parse.urlsplit(base_url.strip())
        hostname = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"无效的 Base URL: {base_url}") from exc
    if parts.scheme.lower() not in {"http", "https"} or not hostname:
        raise ValueError("Base URL 必须是带主机名的 HTTP(S) 地址")
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Base URL 端口必须在 1–65535 之间")
    if port == 7863 or "panel" in hostname or "wb2api" in hostname:
        return "panel"
    return "jihuarst"


def is_known_legacy_image_model(model: str) -> bool:
    """Return whether a Panel model ID selects a legacy (non-miora) channel."""
    if model.startswith("miora:"):
        return False
    return model in LEGACY_IMAGE_MODEL_IDS


def _is_panel_mask_model(model: str) -> bool:
    return not model.startswith("miora:") and (
        model.removeprefix("cn:") == "hunyuan-image-alpha-edit"
    )


def _is_miora_raster_image(raw: bytes) -> bool:
    """Miora sniffs magic bytes and rejects GIF/BMP/SVG reference uploads."""
    return raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or (
        len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    )


def _reference_data_url(path: Path) -> str:
    _, data, mime = _read_reference(path)
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def _validate_footnote(footnote: str | None) -> None:
    if footnote is None:
        return
    if not isinstance(footnote, str) or len(footnote) > 32:
        raise ValueError("footnote 必须是最长 32 字符的字符串")
    if any(unicodedata.category(char) == "Cc" for char in footnote):
        raise ValueError("footnote 不能包含控制字符")


def _validate_panel_request(
    mode: str,
    count: int,
    models: Sequence[str] | None,
    references: Sequence[Path],
    reference_data: Sequence[tuple[str, bytes, str]],
    mask_data: tuple[str, bytes, str] | None,
    size: str | None,
    input_fidelity: str | None,
    new_fields: dict[str, object],
    markup: Path | None,
    resolution: str | None,
    aspect_ratio: str | None,
    background: str | None,
    watermark: bool | None,
    footnote: str | None,
    response_format: str,
) -> None:
    """Fail fast on Panel-incompatible input before any paid request."""
    if mode != "panel":
        return
    if count != 1:
        raise ValueError("Panel 网关单次只支持生成 1 张图片（n=1），请分次调用")
    if response_format not in {"url", "b64_json"}:
        raise ValueError("Panel 网关 response_format 仅支持 url 或 b64_json")
    if new_fields.get("output_format") is not None and new_fields[
            "output_format"] not in {"png", "jpeg", "webp"}:
        raise ValueError("Panel 网关 output_format 仅支持 png / jpeg / webp")
    unsupported = [
        name for name in ("complexity", "svg", "frame_count", "frame_duration_ms", "markup")
        if name in new_fields
    ]
    if input_fidelity is not None:
        unsupported.append("input_fidelity")
    if markup is not None:
        unsupported.append("markup 文件")
    if unsupported:
        raise ValueError(
            "Panel 网关不支持 Jihuarst 扩展参数: " + ", ".join(unsupported)
        )
    explicit_models = list(models) if models is not None else (
        PANEL_MASK_MODELS if mask_data is not None else
        (PANEL_EDIT_MODELS if references else PANEL_MODELS)
    )
    if mask_data is not None and not all(
        _is_panel_mask_model(model) for model in explicit_models
    ):
        raise ValueError(
            "mask 仅支持旧模型 hunyuan-image-alpha-edit；miora 模型不支持蒙版"
        )
    if size and size != "auto" and (resolution or aspect_ratio) and not all(
        is_known_legacy_image_model(model) for model in explicit_models
    ):
        raise ValueError(
            "miora 模型的 size 与 resolution/aspect_ratio 互斥；请只保留一种尺寸参数"
        )
    for model in explicit_models:
        _validate_panel_params(
            model, references, reference_data, size, resolution,
            aspect_ratio, watermark, footnote,
        )
    if references:
        total = sum((len(data) * 4 // 3) + 128 for _, data, _ in reference_data)
        if mask_data is not None:
            total += (len(mask_data[1]) * 4 // 3) + 128
        if total > MAX_PANEL_BODY_BYTES:
            raise ValueError("Panel 改图请求体预计超过 60 MiB，请先压缩参考图")


def _validate_panel_params(
    model: str,
    references: Sequence[Path],
    reference_data: Sequence[tuple[str, bytes, str]],
    size: str | None,
    resolution: str | None,
    aspect_ratio: str | None,
    watermark: bool | None,
    footnote: str | None,
) -> None:
    """Validate per-model Panel constraints (also called per default-chain model)."""
    if watermark is not None and not isinstance(watermark, bool):
        raise ValueError("watermark 必须是布尔值")
    _validate_footnote(footnote)
    if is_known_legacy_image_model(model):
        return
    if size and size != "auto" and (resolution or aspect_ratio):
        raise ValueError("miora 模型的 size 与 resolution/aspect_ratio 互斥")
    for reference, (_, data, _) in zip(references, reference_data):
        if not _is_miora_raster_image(data):
            raise ValueError(
                f"miora 参考图仅支持 PNG/JPEG/WebP（按文件签名识别）: {reference}"
            )


def _build_panel_request(
    base_url: str,
    model: str,
    prompt: str,
    api_key: str,
    references: Sequence[Path],
    mask: Path | None,
    size: str | None,
    quality: str | None,
    new_fields: dict[str, object],
    resolution: str | None,
    aspect_ratio: str | None,
    background: str | None,
    watermark: bool | None,
    footnote: str | None,
    response_format: str,
) -> tuple[urllib.request.Request, str]:
    """Build a Panel JSON request for generations or edits (never multipart)."""
    payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "n": 1,
        "response_format": response_format,
    }
    if references:
        payload["image"] = [_reference_data_url(reference) for reference in references]
        if mask is not None:
            payload["mask"] = _reference_data_url(mask)
    if size and size != "auto":
        payload["size"] = size
    if quality:
        payload["quality"] = quality
    if new_fields.get("output_format") is not None:
        payload["output_format"] = new_fields["output_format"]
    if not is_known_legacy_image_model(model):
        if resolution:
            payload["resolution"] = resolution
        if aspect_ratio:
            payload["aspect_ratio"] = aspect_ratio
        if background:
            payload["background"] = background
        if watermark is not None:
            payload["watermark"] = watermark
        if footnote is not None:
            payload["footnote"] = footnote
    endpoint = ENDPOINT_EDITS if references else ENDPOINT_GENERATIONS
    request = urllib.request.Request(
        base_url.rstrip("/") + endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    return request, "edits" if references else "generations"


URL_PATTERN = re.compile(r"(?i)https?://[^\s<>\"']+")


def _safe_upstream_text(value: str, api_key: str) -> str:
    """Strip signed artifact URLs and token-shaped strings from upstream errors."""
    without_urls = URL_PATTERN.sub("[URL]", value)
    return redact_secrets(without_urls, api_key)[:300]


def _http_error_detail(error_body: bytes, api_key: str) -> str:
    """Extract bounded, redacted error detail, preferring JSON error.message/code."""
    if len(error_body) > MAX_ERROR_BODY_BYTES:
        return "错误响应过大"
    raw = error_body.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return _safe_upstream_text(raw[:300], api_key)
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            code = error.get("code")
            parts = []
            if isinstance(message, str) and message:
                parts.append(message)
            if code is not None and isinstance(code, (str, int, float)) and not isinstance(code, bool):
                parts.append(f"code={code}")
            if parts:
                return _safe_upstream_text("; ".join(parts)[:300], api_key)
        if isinstance(parsed.get("message"), str) and parsed["message"]:
            return _safe_upstream_text(parsed["message"][:300], api_key)
    return _safe_upstream_text(raw[:300], api_key)


@dataclass(frozen=True)
class GenerationResult:
    """Outcome of a successful generation attempt."""

    base_url: str
    model: str
    endpoint: str
    paths: tuple[Path, ...]
    revised_prompt: str | None = None


def redact_secrets(text: str, api_key: str) -> str:
    """Remove the configured key and common token-shaped strings from errors."""
    redacted = SECRET_PATTERN.sub("[REDACTED]", text)
    redacted = BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
    redacted = ASSIGNMENT_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", redacted)
    if api_key:
        redacted = redacted.replace(api_key, "[REDACTED]")
    return redacted


def load_api_key() -> str:
    """Read the key from the skill-local config without exposing it in logs."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取 {CONFIG_PATH}: {exc}") from exc
    api_key = config.get("api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(f"{CONFIG_PATH} 中缺少有效的 api_key")
    return api_key.strip()


def _detect_mime(path: Path) -> str:
    """Best-effort MIME type for a reference image."""
    guess, _ = mimetypes.guess_type(path.name)
    if guess and guess.startswith("image/"):
        return guess
    suffix = path.suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(suffix, "application/octet-stream")


def _read_reference(path: Path) -> tuple[str, bytes, str]:
    """Return (field_name_source, bytes, mime) for one reference image."""
    if not path.is_file():
        raise ValueError(f"参考图不存在: {path}")
    if path.stat().st_size > MAX_REFERENCE_BYTES:
        raise ValueError(f"参考图超过大小上限: {path}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"无法读取参考图 {path}: {type(exc).__name__}") from exc
    if not data:
        raise ValueError(f"参考图为空文件: {path}")
    if len(data) > MAX_REFERENCE_BYTES:
        raise ValueError(f"参考图超过大小上限: {path}")
    return path.name, data, _detect_mime(path)


def _multipart_body(
    fields: dict[str, str],
    files: Sequence[tuple[str, str, bytes, str]],
) -> tuple[bytes, str]:
    """Build a multipart/form-data body from text fields and file parts."""
    boundary = "----jihuarst" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    for field, filename, payload, mime in files:
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
            f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode("utf-8")
        )
        chunks.append(payload)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _build_request(
    base_url: str,
    model: str,
    prompt: str,
    api_key: str,
    count: int,
    references: Sequence[Path],
    mask: Path | None,
    size: str | None,
    quality: str | None,
    input_fidelity: str | None,
    new_fields: dict[str, object],
    markup: Path | None,
) -> tuple[urllib.request.Request, str]:
    """Construct the HTTP request for either the edits or generations mode."""
    # multipart parts are strings, but the JSON body must keep native types:
    # the Go gateway rejects a string "n" with `cannot unmarshal string into uint`.
    common: dict[str, str] = {"model": model, "prompt": prompt, "n": str(count),
                              "response_format": "url"}
    if size:
        common["size"] = size
    if quality:
        common["quality"] = quality
    for name, value in new_fields.items():
        common[name] = (
            str(value) if name in {
                "complexity", "output_format", "frame_count", "frame_duration_ms",
            } else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )

    if references:
        if input_fidelity:
            common["input_fidelity"] = input_fidelity
        files: list[tuple[str, str, bytes, str]] = []
        if len(references) == 1:
            filename, payload, mime = _read_reference(references[0])
            files.append(("image", filename, payload, mime))
        else:
            for reference in references:
                filename, payload, mime = _read_reference(reference)
                files.append(("image[]", filename, payload, mime))
        if mask is not None:
            if len(references) != 1:
                raise ValueError("mask 只能与单张参考图一起使用")
            filename, payload, mime = _read_reference(mask)
            files.append(("mask", filename, payload, mime))
        if markup is not None:
            filename, payload, mime = _read_reference(markup)
            files.append(("markup", filename, payload, mime))
        body, content_type = _multipart_body(common, files)
        request = urllib.request.Request(
            base_url.rstrip("/") + ENDPOINT_EDITS,
            data=body,
            headers={"Content-Type": content_type, "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        return request, "edits"

    payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "n": count,
        "response_format": "url",
        **new_fields,
    }
    if size:
        payload["size"] = size
    if quality:
        payload["quality"] = quality
    request = urllib.request.Request(
        base_url.rstrip("/") + ENDPOINT_GENERATIONS,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    return request, "generations"


def _doctype_end(text: str) -> int:
    """Find a bounded DOCTYPE end without interpreting its declarations."""
    quote: str | None = None
    in_subset = False
    index = len("<!DOCTYPE")
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == quote:
                quote = None
        elif text.startswith("<!--", index):
            comment_end = text.find("-->", index + 4)
            if comment_end < 0:
                return -1
            index = comment_end + 3
            continue
        elif char in "\"'":
            quote = char
        elif char == "[":
            in_subset = True
        elif char == "]":
            in_subset = False
        elif char == ">" and not in_subset:
            return index + 1
        index += 1
    return -1


def _validate_image_bytes(raw: bytes) -> None:
    if len(raw) > MAX_IMAGE_BYTES:
        raise _ImageDownloadError("图片响应过大")
    has_signature = raw.startswith((
        b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a",
    )) or (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")
    if not has_signature:
        try:
            prefix = raw[:4096].decode("utf-8-sig").lstrip()
        except UnicodeDecodeError:
            prefix = ""
        # SVG is saved as inert bytes; never parse, render, or resolve its links.
        declaration = re.match(r"<\?xml[^>]*\?>\s*", prefix, re.IGNORECASE)
        if declaration:
            prefix = prefix[declaration.end():]
        while True:
            comment = re.match(r"<!--(?:[^-]|-(?!->))*-->\s*", prefix)
            if comment:
                prefix = prefix[comment.end():]
                continue
            if re.match(r"<!DOCTYPE(?=\s)", prefix, re.IGNORECASE):
                end = _doctype_end(prefix)
                if end >= 0:
                    prefix = prefix[end:].lstrip()
                    continue
            break
        if not re.match(r"<svg(?:\s[^>]*)?/?>", prefix, re.IGNORECASE):
            raise _ImageDownloadError("图片响应不是支持的图片")


def _decode_base64_image(encoded: str) -> bytes:
    """Decode one base64 entry, bounding its size before allocating."""
    if encoded.startswith("data:"):
        if "," not in encoded:
            raise _ImageDownloadError("图片 data URL 缺少分隔符")
        encoded = encoded.split(",", 1)[1]
    compact = "".join(encoded.split())
    if len(compact) > MAX_ENCODED_IMAGE_CHARS:
        # Checked before decoding so an oversized payload cannot expand in memory.
        raise _ImageDownloadError("图片响应过大")
    try:
        return base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise _ImageDownloadError("图片 base64 内容无效") from exc


def _decode_images(
    result: dict,
    timeout: float,
    max_images: int,
    max_total_bytes: int = MAX_TOTAL_IMAGE_BYTES,
) -> tuple[list[bytes], list[str]]:
    """Return ``(images, failures)`` for at most ``max_images`` response entries.

    Failures are collected rather than raised: the caller decides whether the
    paid response is still usable.  Unusable entries are never silently dropped
    -- an entry with no image payload is reported too.
    """
    if not isinstance(result, dict):
        raise ValueError("API 响应必须是 JSON 对象")
    entries = result.get("data")
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        raise ValueError("API 响应的 data 必须是数组")
    images: list[bytes] = []
    failures: list[str] = []
    total_bytes = 0
    for index, item in enumerate(entries[:max_images]):
        try:
            if not isinstance(item, dict):
                raise _ImageDownloadError("图片条目格式无效")
            url = item.get("url", "")
            try:
                scheme = urllib.parse.urlsplit(url).scheme.lower() if isinstance(url, str) else ""
            except ValueError as exc:
                raise _ImageDownloadError("图片 URL 无效") from exc
            encoded = item.get("b64_json") or (url if isinstance(url, str) and url.startswith("data:") else "")
            if encoded:
                if not isinstance(encoded, str):
                    raise _ImageDownloadError("图片 base64 字段必须是字符串")
                raw = _decode_base64_image(encoded)
            elif scheme in {"http", "https"}:
                # Signed image URLs need no gateway credentials; never forward the API key.
                try:
                    with _IMAGE_OPENER.open(url, timeout=timeout) as response:
                        raw = response.read(MAX_IMAGE_BYTES + 1)
                except _ImageDownloadError:
                    raise
                except urllib.error.HTTPError as exc:
                    exc.close()
                    raise _ImageDownloadError(f"图片下载失败 (HTTP {exc.code})") from None
                except Exception as exc:
                    detail = type(exc).__name__
                    cause = getattr(exc, "reason", None)
                    if cause is not None:
                        detail += f": {type(cause).__name__}"
                    raise _ImageDownloadError(f"图片下载失败 ({detail})") from None
            else:
                raise _ImageDownloadError("图片条目缺少可用的 url 或 b64_json")
            _validate_image_bytes(raw)
            if not raw:
                raise _ImageDownloadError("图片内容为空")
            if total_bytes + len(raw) > max_total_bytes:
                raise _ImageDownloadError("图片总大小超过上限")
            total_bytes += len(raw)
            images.append(raw)
        except _ImageDownloadError as exc:
            failures.append(f"第 {index + 1} 张图片: {exc}")
    return images, failures


def _output_targets(output_path: Path, count: int) -> list[Path]:
    """Return one path per requested image, adding a numeric suffix when needed."""
    if count <= 1:
        return [output_path]
    stem, suffix = output_path.stem, output_path.suffix
    return [output_path.parent / f"{stem}-{index}{suffix}" for index in range(1, count + 1)]


def _write_images_atomically(targets: Sequence[Path], images: Sequence[bytes]) -> list[Path]:
    """Stage all images and preserve old targets until every replacement succeeds.

    If a later replacement fails, earlier existing targets are restored from
    their backups.  A failed restoration preserves its backup and reports its
    path for manual recovery.
    """
    backups: dict[Path, Path | None] = {}
    replaced: list[Path] = []
    temporary_paths: list[Path] = []
    preserved_backups: set[Path] = set()
    try:
        for image_bytes, target in zip(images, targets):
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=target.name + ".", suffix=".tmp", delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary_paths.append(temporary_path)
                temporary.write(image_bytes)
                temporary.flush()
                os.fsync(temporary.fileno())
            backups[target] = None
            if target.exists():
                backup = target.with_name(target.name + f".backup-{uuid.uuid4().hex}.tmp")
                os.replace(target, backup)
                backups[target] = backup
                temporary_paths.append(backup)
            replaced.append(target)
            os.replace(temporary_path, target)
            temporary_paths.remove(temporary_path)
    except BaseException:
        rollback_errors: list[str] = []
        for target in reversed(replaced):
            backup = backups[target]
            try:
                if backup is None:
                    target.unlink()
                else:
                    os.replace(backup, target)
                    temporary_paths.remove(backup)
            except OSError as exc:
                if backup is not None:
                    preserved_backups.add(backup)
                preserved = f"；原文件备份保留在 {backup}" if backup is not None else ""
                rollback_errors.append(
                    f"{target}: {type(exc).__name__}{preserved}"
                )
        if rollback_errors:
            raise OSError(
                "图片替换失败，且部分旧输出无法自动恢复: " + "; ".join(rollback_errors)
            ) from None
        raise
    finally:
        for temporary_path in temporary_paths:
            if temporary_path in preserved_backups:
                continue
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass
    return list(targets)


def generate_image(
    prompt: str,
    output_path: Path,
    api_key: str,
    base_urls: Sequence[str] = BASE_URLS,
    models: Sequence[str] | None = None,
    timeout: float = 180.0,
    count: int = 1,
    references: Sequence[Path] = (),
    mask: Path | None = None,
    size: str | None = None,
    quality: str | None = None,
    input_fidelity: str | None = None,
    new_fields: dict[str, object] | None = None,
    markup: Path | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    background: str | None = None,
    watermark: bool | None = None,
    footnote: str | None = None,
    response_format: str = "url",
    gateway: str = "auto",
) -> GenerationResult:
    """Try models within each URL, returning after the first saved image.

    Each base URL resolves its own gateway mode (``jihuarst`` or ``panel``), so
    mixed URL lists select per-URL model chains and request rules correctly.
    """
    if not prompt.strip():
        raise ValueError("提示词不能为空")
    if not api_key.strip():
        raise ValueError("API key 不能为空")
    if not 1 <= count <= MAX_IMAGE_COUNT:
        raise ValueError(f"生成数量必须在 1..{MAX_IMAGE_COUNT} 之间")
    # Local input problems must fail fast, before any paid request: retrying
    # them across every URL/model would only repeat the same error and cost money.
    mask_data: tuple[str, bytes, str] | None = None
    if mask is not None:
        if len(references) != 1:
            raise ValueError("mask 只能与单张参考图一起使用")
        mask_data = _read_reference(mask)
    reference_data = [_read_reference(reference) for reference in references]
    gateway_modes = [resolve_gateway(url, gateway) for url in base_urls]
    if any(mode == "panel" for mode in gateway_modes):
        for reference, (_, data, _) in zip(references, reference_data):
            if len(data) > MAX_PANEL_REFERENCE_BYTES:
                raise ValueError(f"Panel 参考图超过 30 MiB 上限: {reference}")

    new_fields = new_fields or {}
    for base_url, mode in zip(base_urls, gateway_modes):
        _validate_panel_request(
            mode, count, models, references, reference_data, mask_data,
            size, input_fidelity, new_fields, markup, resolution,
            aspect_ratio, background, watermark, footnote, response_format,
        )
    _validate_footnote(footnote)
    if watermark is not None and not isinstance(watermark, bool):
        raise ValueError("watermark 必须是布尔值")
    has_gpt26_options = (
        any(name != "output_format" for name in new_fields)
        or new_fields.get("output_format") in {"svg", "gif"}
        or markup is not None
    )
    if has_gpt26_options and models is not None and any(
        not model.startswith("gpt-image-2.6-") for model in models
    ):
        raise ValueError("gpt-image-2.6 新参数只能用于 gpt-image-2.6-* 模型")
    if markup is not None and "markup" in new_fields:
        raise ValueError("markup 文件与 markup JSON 互斥")
    if mask is not None and (markup is not None or "markup" in new_fields):
        raise ValueError("mask 与 markup 互斥")
    if markup is not None and not references:
        raise ValueError("markup 需要参考图，只能用于 edits 模式")
    if markup is not None:
        _read_reference(markup)

    errors: list[str] = []
    total = 0
    for mode in gateway_modes:
        if models is not None:
            total += len(models)
        elif mode == "panel":
            total += len(
                PANEL_MASK_MODELS if mask is not None else
                (PANEL_EDIT_MODELS if references else PANEL_MODELS)
            )
        else:
            total += len(
                GPT26_MODELS if has_gpt26_options else
                (EDIT_MODELS if references else MODELS)
            )
    attempt = 0
    for base_url, mode in zip(base_urls, gateway_modes):
        if mode == "panel":
            selected_models = list(models) if models is not None else (
                PANEL_MASK_MODELS if mask is not None else
                (PANEL_EDIT_MODELS if references else PANEL_MODELS)
            )
        else:
            selected_models = models if models is not None else (
                GPT26_MODELS if has_gpt26_options else (EDIT_MODELS if references else MODELS)
            )
        for model in selected_models:
            attempt += 1
            LOGGER.info("尝试 %d/%d: %s | %s", attempt, total, base_url, model)
            try:
                if mode == "panel":
                    _validate_panel_params(
                        model, references, reference_data, size, resolution,
                        aspect_ratio, watermark, footnote,
                    )
                    request, endpoint = _build_panel_request(
                        base_url, model, prompt, api_key, list(references), mask,
                        size, quality, new_fields, resolution, aspect_ratio,
                        background, watermark, footnote, response_format,
                    )
                else:
                    request, endpoint = _build_request(
                        base_url, model, prompt, api_key, count,
                        list(references), mask, size, quality, input_fidelity,
                        new_fields, markup,
                    )
                with _GENERATION_OPENER.open(request, timeout=timeout) as response:
                    response_body = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_body) > MAX_RESPONSE_BYTES:
                    raise ValueError("生成接口响应过大")
                result = json.loads(response_body.decode("utf-8"))
                entries = result.get("data") if isinstance(result, dict) else []
                if entries is None:
                    entries = []
                if not isinstance(entries, list):
                    raise _PaidDeliveryError(
                        "本次生图已计费，但图片响应的 data 不是数组；将尝试下一组合。"
                    )
                if not entries:
                    # No artifact was produced: nothing was billed for a result,
                    # so another URL/model combination is still worth trying.
                    raise ValueError("API 未返回任何图片")
                if len(entries) != count:
                    raise _PaidDeliveryError(
                        f"本次生图已计费，但图片条目数量不匹配（请求 {count} 张，"
                        f"返回 {len(entries)} 个）；将尝试下一组合。"
                    )
                images, failures = _decode_images(result, timeout, count)
                if len(images) != count:
                    if not failures:
                        failures.append(
                            f"仅返回 {len(entries)} 个图片条目，少于请求的 {count} 张"
                        )
                    raise _PaidDeliveryError(
                        f"本次生图已计费，但图片获取不完整（请求 {count} 张，"
                        f"成功 {len(images)} 张）；将尝试下一组合。\n"
                        + "\n".join(redact_secrets(item, api_key) for item in failures)
                    )
                first_item = entries[0] if entries and isinstance(entries[0], dict) else {}
                revised = first_item.get("revised_prompt")
                if not isinstance(revised, str):
                    revised = None
                targets = _output_targets(output_path, count)
                saved = _write_images_atomically(targets, images)
            except urllib.error.HTTPError as exc:
                try:
                    try:
                        error_body = exc.read(MAX_ERROR_BODY_BYTES + 1)
                        detail = _http_error_detail(error_body, api_key)
                    except Exception:
                        detail = "错误响应读取失败"
                finally:
                    exc.close()
                errors.append(
                    f"{base_url} | {model} | {endpoint}: HTTP {exc.code} {detail}"
                )
                LOGGER.warning("失败: %s", errors[-1])
                continue
            except Exception as exc:  # network / response / image / local output
                errors.append(
                    f"{base_url} | {model}: {type(exc).__name__}: "
                    f"{redact_secrets(str(exc), api_key)}"
                )
                LOGGER.warning("失败: %s", errors[-1])
                continue

            return GenerationResult(
                base_url=base_url,
                model=model,
                endpoint=endpoint,
                paths=tuple(saved),
                revised_prompt=revised,
            )

    details = "\n".join(errors)
    raise RuntimeError(
        f"{total} 次 URL/模型组合尝试均失败；未能完整保存所请求的图片。\n"
        "部分尝试可能已生成并计费；重试其他组合可能产生重复费用，请核对上游用量。\n"
        f"{details}"
    )


def _json_value(text: str) -> object:
    """Parse an arbitrary non-null API extension value before any paid request."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 参数无效: {exc.msg}") from exc
    try:
        json.dumps(value, allow_nan=False)
    except ValueError as exc:
        raise ValueError("JSON 参数包含非有限数值") from exc
    if value is None:
        raise ValueError("JSON 参数不能为 null")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="使用 jihuarst 或 WorkBuddy Panel 生成或编辑图片（支持参考图 / mask / 多图参考）"
    )
    parser.add_argument("prompt", help="图片描述或编辑指令")
    parser.add_argument("-o", "--output", type=Path, default=Path("jihuarst-image.png"),
                        help="输出文件路径")
    parser.add_argument("-r", "--ref", type=Path, action="append", default=[],
                        metavar="IMAGE",
                        help="参考图路径，可重复传入以进行多图参考（触发 edits 模式）")
    parser.add_argument("-m", "--mask", type=Path, default=None,
                        help="局部重绘遮罩（透明区域为待编辑区域，仅限单张参考图）")
    parser.add_argument("--size", default=None,
                        help="请求尺寸，如 1536x1024 或 auto")
    parser.add_argument("--quality", default=None,
                        choices=["low", "medium", "high", "auto"], help="生成质量")
    parser.add_argument("--input-fidelity", default=None, choices=["low", "high"],
                        help="参考图保真度（仅 edits 模式）")
    parser.add_argument("--output-format", default=None,
                        choices=["png", "jpeg", "webp", "svg", "gif"],
                        help="请求输出格式；svg/gif 仅 gpt-image-2.6")
    parser.add_argument("--complexity", default=None,
                        choices=["low", "medium", "high"], help="gpt-image-2.6 复杂度")
    parser.add_argument("--svg", default=None, metavar="JSON",
                        help='gpt-image-2.6 SVG 配置，如 true 或 {"model":"..."}')
    parser.add_argument("--frame-count", type=int, default=None,
                        help="GIF 帧数（2..16，仅 gpt-image-2.6）")
    parser.add_argument("--frame-duration-ms", type=int, default=None,
                        help="GIF 帧时长（>= 20 毫秒，仅 gpt-image-2.6）")
    parser.add_argument("--markup", type=Path, default=None, metavar="IMAGE",
                        help="改图标注图层（本地图片，仅 gpt-image-2.6 edits）")
    parser.add_argument("--markup-json", default=None, metavar="JSON",
                        help="改图标注图层 JSON（与 --markup 互斥）")
    parser.add_argument("-n", "--count", type=int, default=1, help="生成数量")
    parser.add_argument("--timeout", type=float, default=None,
                        help="单次请求超时秒数（默认 Jihuarst 180 / Panel 240）")
    parser.add_argument("--model", default=None, help="仅使用指定模型，跳过其余模型")
    parser.add_argument("--base-url", default=None, help="仅使用指定 Base URL，跳过其余地址")
    parser.add_argument("--gateway", choices=["auto", "jihuarst", "panel"], default="auto",
                        help="网关模式；auto 按 Base URL 端口 7863 或 panel/wb2api 主机名检测")
    parser.add_argument("--resolution", default=None,
                        help="Panel miora 分辨率，如 1K/2K/4K（与 --size 互斥）")
    parser.add_argument("--aspect-ratio", default=None,
                        help="Panel miora 宽高比，如 16:9（与 --size 互斥）")
    parser.add_argument("--background", default=None,
                        help="Panel miora 背景，如 transparent（需模型支持）")
    parser.add_argument("--response-format", choices=["url", "b64_json"], default="url",
                        help="图片响应格式，默认 url")
    watermark_group = parser.add_mutually_exclusive_group()
    watermark_group.add_argument("--watermark", dest="watermark", action="store_true",
                                 default=None, help="Panel miora 显式开启水印")
    watermark_group.add_argument("--no-watermark", dest="watermark", action="store_false",
                                 help="Panel miora 关闭水印（默认保持上游开启）")
    parser.add_argument("--footnote", default=None,
                        help="Panel miora 水印脚注（最长 32 字符，0 表示关闭）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果摘要")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.size and "x" in args.size and args.size != "auto":
        try:
            width, height = (int(part) for part in args.size.lower().split("x"))
        except ValueError:
            LOGGER.warning("无法解析 --size=%s，将原样透传", args.size)
        else:
            if width * height < MIN_HONOURED_PIXELS:
                LOGGER.warning(
                    "尺寸 %s 总像素低于阈值，上游可能抬升为 1254x1254", args.size
                )

    if args.markup is not None and args.markup_json is not None:
        parser.error("--markup 与 --markup-json 互斥")
    if args.mask is not None and (args.markup is not None or args.markup_json is not None):
        parser.error("mask 与 markup 互斥")
    if args.markup is not None and not args.ref:
        parser.error("markup 需要参考图，只能用于 edits 模式")
    if args.timeout is not None and (
        not math.isfinite(args.timeout) or args.timeout <= 0
    ):
        parser.error("--timeout 必须是正有限秒数")
    try:
        _validate_footnote(args.footnote)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        new_fields = {
            name: value for name, value in {
                "complexity": args.complexity,
                "output_format": args.output_format,
                "svg": _json_value(args.svg) if args.svg is not None else None,
                "frame_count": args.frame_count,
                "frame_duration_ms": args.frame_duration_ms,
                "markup": (
                    _json_value(args.markup_json) if args.markup_json is not None else None
                ),
            }.items() if value is not None
        }
        if "frame_count" in new_fields and not 2 <= new_fields["frame_count"] <= 16:
            raise ValueError("frame_count 必须在 2..16 之间")
        if "frame_duration_ms" in new_fields and new_fields["frame_duration_ms"] < 20:
            raise ValueError("frame_duration_ms 必须 >= 20")
        if "complexity" in new_fields and not new_fields["complexity"].strip():
            raise ValueError("complexity 不能为空")
        if (
            (any(name != "output_format" for name in new_fields)
             or args.output_format in {"svg", "gif"} or args.markup is not None)
            and args.model is not None and not args.model.startswith("gpt-image-2.6-")
        ):
            raise ValueError("gpt-image-2.6 新参数只能用于 gpt-image-2.6-* 模型")
    except ValueError as exc:
        parser.error(str(exc))

    models = [args.model] if args.model else None
    base_urls = [args.base_url] if args.base_url else BASE_URLS
    if args.timeout is not None:
        timeout = args.timeout
    else:
        modes = {resolve_gateway(url, args.gateway) for url in base_urls}
        timeout = 240.0 if modes == {"panel"} else 180.0
    if args.gateway == "panel":
        if args.count != 1:
            parser.error("Panel 网关单次只支持生成 1 张图片（n=1），请分次调用")
        jihuarst_only = [
            flag for flag, value in (
                ("--complexity", args.complexity), ("--svg", args.svg),
                ("--frame-count", args.frame_count),
                ("--frame-duration-ms", args.frame_duration_ms),
                ("--markup", args.markup), ("--markup-json", args.markup_json),
                ("--input-fidelity", args.input_fidelity),
            ) if value is not None
        ]
        if jihuarst_only:
            parser.error("Panel 网关不支持 Jihuarst 扩展参数: " + ", ".join(jihuarst_only))
        if args.output_format in {"svg", "gif"}:
            parser.error("Panel 网关 output_format 仅支持 png / jpeg / webp")

    try:
        result = generate_image(
            args.prompt,
            args.output,
            load_api_key(),
            base_urls=base_urls,
            models=models,
            timeout=timeout,
            count=args.count,
            references=args.ref,
            mask=args.mask,
            size=args.size,
            quality=args.quality,
            input_fidelity=args.input_fidelity,
            new_fields=new_fields,
            markup=args.markup,
            resolution=args.resolution,
            aspect_ratio=args.aspect_ratio,
            background=args.background,
            watermark=args.watermark,
            footnote=args.footnote,
            response_format=args.response_format,
            gateway=args.gateway,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        LOGGER.error("%s", exc)
        return 1

    if args.json:
        print(json.dumps({
            "base_url": result.base_url,
            "model": result.model,
            "endpoint": result.endpoint,
            "paths": [str(path) for path in result.paths],
            "revised_prompt": result.revised_prompt,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"图片已保存到 {', '.join(str(p) for p in result.paths)}"
              f"（{result.base_url} | {result.model} | {result.endpoint}）")
        if result.revised_prompt:
            print(f"重写后的提示词: {result.revised_prompt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
