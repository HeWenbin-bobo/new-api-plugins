"""Mock Tencent COS artifact server (HTTPS) for isolated Docker E2E.

Serves synthetic MP4 / PNG / JPEG / WebP bytes and records every incoming
header so the E2E suite can prove that no Panel/New API credential is ever
forwarded to an artifact host. TLS uses a self-signed certificate generated
locally for the test only (never a real certificate or real credentials).
"""
from __future__ import annotations

import os
import ssl
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_lock = threading.Lock()
requests_log: list[dict] = []


def _png(width: int = 64, height: int = 64, rgb: tuple[int, int, int] = (120, 200, 90)) -> bytes:
    import struct

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


JPEG_BYTES = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000"
    "ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432"
    "ffc0000b080001000101011100"
    "ffc400140001000000000000000000000000000000000000000000000000"
    "ffda0008010100003f00d2cf20"
    "ffd9"
)
WEBP_BYTES = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
PNG_BYTES = _png()
MP4_BYTES = (
    b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2mp41"
    + b"\x00\x00\x00\x08free"
    + b"\x00\x00\x01\x00mdat" + b"\x00" * 248
)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MockCOS/1.0"

    def log_message(self, fmt, *args):
        pass

    def _record(self):
        entry = {
            "method": self.command,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items() if k.lower() not in {"authorization", "cookie"}},
            "has_authorization": "authorization" in {k.lower() for k in self.headers},
            "has_cookie": "cookie" in {k.lower() for k in self.headers},
            "time": time.time(),
        }
        with _lock:
            requests_log.append(entry)
        return entry

    def _payload(self):
        path = self.path.split("?", 1)[0]
        if path.endswith(".mp4"):
            return MP4_BYTES, "video/mp4"
        if path.endswith(".jpg") or path.endswith(".jpeg"):
            return JPEG_BYTES, "image/jpeg"
        if path.endswith(".webp"):
            return WEBP_BYTES, "image/webp"
        return PNG_BYTES, "image/png"

    def do_GET(self):
        self._serve(head=False)

    def do_HEAD(self):
        self._serve(head=True)

    def _serve(self, head: bool):
        if self.path.startswith("/__test/log"):
            with _lock:
                raw = json_dumps({"requests": requests_log})
            self._respond_bytes(raw, "application/json", head, no_range=True)
            return
        if self.path.startswith("/__test/reset"):
            with _lock:
                requests_log.clear()
            self._respond_bytes(b'{"ok":true}', "application/json", head, no_range=True)
            return
        self._record()
        data, mime = self._payload()
        self._respond_bytes(data, mime, head)

    def _respond_bytes(self, data: bytes, mime: str, head: bool, no_range: bool = False):
        range_header = self.headers.get("Range") if not no_range else None
        status = 200
        start, end = 0, len(data) - 1
        extra = {}
        if range_header and range_header.startswith("bytes="):
            try:
                spec = range_header[6:].split("-")
                start = int(spec[0]) if spec[0] else 0
                end = int(spec[1]) if len(spec) > 1 and spec[1] else len(data) - 1
                end = min(end, len(data) - 1)
                if start > end or start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
                extra["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
                extra["Accept-Ranges"] = "bytes"
            except ValueError:
                start, end = 0, len(data) - 1
        body = data[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if not head:
            self.wfile.write(body)


def json_dumps(obj) -> bytes:
    import json

    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def main():
    port = int(os.environ.get("MOCK_COS_PORT", "443"))
    cert = os.environ.get("MOCK_COS_CERT", "/certs/cos.crt")
    key = os.environ.get("MOCK_COS_KEY", "/certs/cos.key")
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    if os.path.exists(cert) and os.path.exists(key):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        print(f"mock cos https listening on :{port}", flush=True)
    else:
        print(f"mock cos http listening on :{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
