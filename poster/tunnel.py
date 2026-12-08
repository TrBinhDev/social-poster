"""Mở link công khai tạm thời cho ảnh trên máy để Meta tải về.

Chạy một HTTP server nhỏ chỉ phục vụ các file trong 1 thư mục, dưới đường dẫn có mã ngẫu nhiên,
rồi mở Cloudflare Quick Tunnel (https://xxx.trycloudflare.com, miễn phí, không cần tài khoản).
Đăng xong thì đóng cả hai.
"""
from __future__ import annotations

import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from .errors import ConfigError

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
CANDIDATES = [
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
]
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4"}


def find_cloudflared() -> str:
    path = os.environ.get("CLOUDFLARED_PATH") or shutil.which("cloudflared")
    if path and Path(path).is_file():
        return path
    for cand in CANDIDATES:
        if Path(cand).is_file():
            return cand
    raise ConfigError(
        "Chưa cài cloudflared. Cài bằng lệnh: winget install --id Cloudflare.cloudflared "
        "(hoặc đặt CLOUDFLARED_PATH trong .env).")


def _make_handler(directory: Path, prefix: str):
    class Handler(BaseHTTPRequestHandler):
        def _resolve(self):
            parts = self.path.split("?", 1)[0].strip("/").split("/")
            if len(parts) != 2 or parts[0] != prefix or "/" in parts[1] or "\\" in parts[1] or parts[1].startswith("."):
                return None
            f = directory / parts[1]
            return f if f.is_file() else None

        def _send(self, with_body: bool):
            f = self._resolve()
            if not f:
                self.send_error(404)
                return
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES.get(f.suffix.lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if with_body:
                self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            self._send(True)

        def do_HEAD(self):  # noqa: N802
            self._send(False)

        def log_message(self, *args):  # tắt log mặc định
            pass

    return Handler


class PublicMediaHost:
    """Dùng dạng `with PublicMediaHost(thu_muc) as host: host.url_for(file)`."""

    def __init__(self, directory: Path | str, *, start_timeout: float = 45, probe_timeout: float = 60, log=print):
        self.directory = Path(directory)
        self.prefix = secrets.token_urlsafe(18)
        self.start_timeout = start_timeout
        self.probe_timeout = probe_timeout
        self.log = log
        self.base_url: str | None = None
        self._server: ThreadingHTTPServer | None = None
        self._proc: subprocess.Popen | None = None

    def url_for(self, file: Path | str) -> str:
        if not self.base_url:
            raise RuntimeError("Tunnel chưa mở.")
        return f"{self.base_url}/{self.prefix}/{Path(file).name}"

    def __enter__(self):
        exe = find_cloudflared()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.directory, self.prefix))
        port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

        self.log("Đang mở link công khai tạm thời (Cloudflare Tunnel)...")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", creationflags=flags)
        lines: queue.Queue[str] = queue.Queue()

        def pump():  # đọc liên tục để pipe không bị đầy
            for line in self._proc.stderr:
                lines.put(line)

        threading.Thread(target=pump, daemon=True).start()
        deadline = time.monotonic() + self.start_timeout
        while not self.base_url:
            if self._proc.poll() is not None:
                self.__exit__(None, None, None)
                raise ConfigError("cloudflared dừng đột ngột, không mở được tunnel.")
            if time.monotonic() > deadline:
                self.__exit__(None, None, None)
                raise ConfigError("Quá thời gian chờ cloudflared cấp link (kiểm tra mạng).")
            try:
                m = URL_RE.search(lines.get(timeout=0.5))
            except queue.Empty:
                continue
            if m:
                self.base_url = m.group(0)
        self._probe()
        return self

    def _probe(self) -> None:
        """Chờ link mới hoạt động (DNS của trycloudflare cần vài giây)."""
        files = [p for p in self.directory.iterdir() if p.is_file()]
        if not files:
            return
        url = self.url_for(files[0])
        deadline = time.monotonic() + self.probe_timeout
        while time.monotonic() < deadline:
            try:
                if requests.head(url, timeout=8).status_code == 200:
                    self.log("Link công khai đã sẵn sàng.")
                    return
            except requests.RequestException:
                pass
            time.sleep(2)
        self.log("Cảnh báo: máy này chưa truy cập được link tunnel (có thể do DNS máy). Vẫn thử đăng tiếp.")

    def __exit__(self, *exc):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        return False
