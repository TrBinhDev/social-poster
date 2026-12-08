"""Threads API.

Đăng bài: tạo container -> chờ FINISHED -> threads_publish.
Tài liệu: https://developers.facebook.com/docs/threads/posts/
"""
from __future__ import annotations

from .base import PublishResult, TokenInfo, wait_until_ready
from .errors import ConfigError, MediaError
from .http import call

PLATFORM = "threads"
BASE = "https://graph.threads.net"
VERSION = "v1.0"
TEXT_MAX = 500
CAROUSEL_MAX = 20


def validate_text(text: str) -> None:
    if len(text) > TEXT_MAX:
        raise MediaError(f"Bài Threads dài {len(text)} ký tự, tối đa {TEXT_MAX}.")


class ThreadsClient:
    platform = PLATFORM

    def __init__(self, token: str, app_secret: str | None = None):
        if not token:
            raise ConfigError("Chưa có token Threads.")
        self.token = token
        self.app_secret = app_secret

    def _url(self, path: str) -> str:
        return f"{BASE}/{VERSION}/{path.lstrip('/')}"

    def _get(self, path: str, **params) -> dict:
        return call(PLATFORM, "GET", self._url(path), token=self.token, params=params)

    def _post(self, path: str, **data) -> dict:
        return call(PLATFORM, "POST", self._url(path), token=self.token, data=data)

    # ---- tài khoản / token ----
    def me(self) -> dict:
        return self._get("me", fields="id,username")

    @staticmethod
    def publish_user_id(me: dict) -> str:
        return str(me["id"])

    def exchange_long_lived(self) -> TokenInfo:
        if not self.app_secret:
            raise ConfigError("Thiếu THREADS_APP_SECRET trong .env.")
        body = call(PLATFORM, "GET", f"{BASE}/access_token",
                    params={"grant_type": "th_exchange_token", "client_secret": self.app_secret,
                            "access_token": self.token},
                    secrets=(self.app_secret, self.token))
        return TokenInfo(body["access_token"], body.get("expires_in"))

    def refresh(self) -> TokenInfo:
        body = call(PLATFORM, "GET", f"{BASE}/refresh_access_token",
                    params={"grant_type": "th_refresh_token", "access_token": self.token},
                    secrets=(self.token,))
        return TokenInfo(body["access_token"], body.get("expires_in"))

    def publishing_limit(self, user_id: str) -> dict:
        data = self._get(f"{user_id}/threads_publishing_limit", fields="quota_usage,config").get("data") or []
        return data[0] if data else {}

    # ---- đăng bài ----
    def _status(self, container_id: str):
        body = self._get(container_id, fields="status,error_message")
        return body.get("status"), body.get("error_message")

    def _wait(self, container_id: str, **kw) -> None:
        wait_until_ready(PLATFORM, self._status, container_id, **kw)

    def publish(self, user_id: str, text: str = "", image_urls: list[str] | None = None, **wait_kw) -> PublishResult:
        """Đăng bài chữ, 1 ảnh, hoặc nhiều ảnh (carousel). Ảnh phải ở link công khai."""
        image_urls = image_urls or []
        validate_text(text)
        if not text and not image_urls:
            raise MediaError("Bài Threads cần có chữ hoặc ảnh.")
        if len(image_urls) > CAROUSEL_MAX:
            raise MediaError(f"Bài nhiều ảnh Threads tối đa {CAROUSEL_MAX} ảnh, đang có {len(image_urls)}.")

        def with_text(**fields):
            if text:
                fields["text"] = text
            return fields

        if not image_urls:
            container = self._post(f"{user_id}/threads", **with_text(media_type="TEXT"))["id"]
        elif len(image_urls) == 1:
            container = self._post(f"{user_id}/threads", **with_text(media_type="IMAGE", image_url=image_urls[0]))["id"]
        else:
            children = []
            for url in image_urls:
                child = self._post(f"{user_id}/threads", media_type="IMAGE", image_url=url, is_carousel_item="true")["id"]
                self._wait(child, **wait_kw)
                children.append(child)
            container = self._post(f"{user_id}/threads",
                                   **with_text(media_type="CAROUSEL", children=",".join(children)))["id"]
        self._wait(container, **wait_kw)
        media_id = self._post(f"{user_id}/threads_publish", creation_id=container)["id"]
        permalink = self._get(media_id, fields="permalink").get("permalink")
        return PublishResult(str(media_id), permalink)
