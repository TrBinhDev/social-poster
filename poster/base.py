"""Phần chung của client Instagram và Threads."""
from __future__ import annotations

import time
from dataclasses import dataclass

from .errors import ApiError


@dataclass
class PublishResult:
    media_id: str
    permalink: str | None


@dataclass
class TokenInfo:
    token: str
    expires_in: int | None  # giây


def wait_until_ready(platform: str, fetch_status, container_id: str, *,
                     timeout: float = 300, interval: float = 3, sleep=time.sleep,
                     clock=time.monotonic) -> None:
    """Chờ container xử lý xong. fetch_status(container_id) -> (status, error_message)."""
    deadline = clock() + timeout
    while True:
        status, message = fetch_status(container_id)
        status = (status or "").upper()
        if status in ("FINISHED", "PUBLISHED"):
            return
        if status in ("ERROR", "EXPIRED"):
            detail = f": {message}" if message else ""
            raise ApiError(platform, f"Meta không xử lý được media (trạng thái {status}){detail}")
        if clock() >= deadline:
            raise ApiError(platform, f"Quá {int(timeout)} giây mà media vẫn chưa xử lý xong (trạng thái {status or '?'})")
        sleep(interval)
