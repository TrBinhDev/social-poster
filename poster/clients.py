"""Tạo client đúng nền tảng cho một tài khoản."""
from __future__ import annotations

import os

from .instagram import InstagramClient
from .threads import ThreadsClient


def make_client(platform: str, token: str):
    if platform == "instagram":
        return InstagramClient(token, os.environ.get("IG_APP_SECRET") or None)
    if platform == "threads":
        return ThreadsClient(token, os.environ.get("THREADS_APP_SECRET") or None)
    raise ValueError(f"Nền tảng không hỗ trợ: {platform}")
