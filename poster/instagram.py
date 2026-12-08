"""Instagram API with Instagram Login (tài khoản nhà sáng tạo / doanh nghiệp).

Đăng bài: tạo container -> chờ FINISHED -> media_publish.
Tài liệu: https://developers.facebook.com/docs/instagram-platform/content-publishing/
"""
from __future__ import annotations

import os
import re

from .base import PublishResult, TokenInfo, wait_until_ready
from .errors import ConfigError, MediaError
from .http import call

PLATFORM = "instagram"
BASE = "https://graph.instagram.com"
CAPTION_MAX = 2200
HASHTAG_MAX = 30
CAROUSEL_MAX = 10
HASHTAG_RE = re.compile(r"#\w+", re.UNICODE)


def api_version() -> str:
    return os.environ.get("IG_API_VERSION", "v23.0")


def validate_caption(caption: str) -> None:
    if len(caption) > CAPTION_MAX:
        raise MediaError(f"Caption Instagram dài {len(caption)} ký tự, tối đa {CAPTION_MAX}.")
    tags = HASHTAG_RE.findall(caption)
    if len(tags) > HASHTAG_MAX:
        raise MediaError(f"Caption Instagram có {len(tags)} hashtag, tối đa {HASHTAG_MAX}.")


class InstagramClient:
    platform = PLATFORM

    def __init__(self, token: str, app_secret: str | None = None):
        if not token:
            raise ConfigError("Chưa có token Instagram.")
        self.token = token
        self.app_secret = app_secret

    # ---- gọi API ----
    def _url(self, path: str) -> str:
        return f"{BASE}/{api_version()}/{path.lstrip('/')}"

    def _get(self, path: str, **params) -> dict:
        return call(PLATFORM, "GET", self._url(path), token=self.token, params=params)

    def _post(self, path: str, **data) -> dict:
        return call(PLATFORM, "POST", self._url(path), token=self.token, data=data)

    # ---- tài khoản / token ----
    def me(self) -> dict:
        """{'user_id', 'username', 'account_type', 'id'}; user_id là ID dùng để đăng bài."""
        return self._get("me", fields="user_id,username,account_type")

    @staticmethod
    def publish_user_id(me: dict) -> str:
        return str(me.get("user_id") or me["id"])

    def exchange_long_lived(self) -> TokenInfo:
        """Đổi token ngắn hạn (1 giờ) sang dài hạn (60 ngày)."""
        if not self.app_secret:
            raise ConfigError("Thiếu IG_APP_SECRET trong .env.")
        body = call(PLATFORM, "GET", f"{BASE}/access_token",
                    params={"grant_type": "ig_exchange_token", "client_secret": self.app_secret,
                            "access_token": self.token},
                    secrets=(self.app_secret, self.token))
        return TokenInfo(body["access_token"], body.get("expires_in"))

    def refresh(self) -> TokenInfo:
        """Gia hạn token dài hạn thêm 60 ngày (token phải còn hạn và đã tạo ít nhất 24 giờ)."""
        body = call(PLATFORM, "GET", f"{BASE}/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": self.token},
                    secrets=(self.token,))
        return TokenInfo(body["access_token"], body.get("expires_in"))

    def publishing_limit(self, user_id: str) -> dict:
        """{'quota_usage': số bài 24h qua, 'config': {'quota_total', 'quota_duration'}}"""
        data = self._get(f"{user_id}/content_publishing_limit", fields="quota_usage,config").get("data") or []
        return data[0] if data else {}

    # ---- đăng bài ----
    def _status(self, container_id: str):
        body = self._get(container_id, fields="status_code,status")
        return body.get("status_code"), body.get("status")

    def _wait(self, container_id: str, **kw) -> None:
        wait_until_ready(PLATFORM, self._status, container_id, **kw)

    def publish_images(self, user_id: str, image_urls: list[str], caption: str = "", **wait_kw) -> PublishResult:
        """Đăng 1 ảnh, hoặc bài nhiều ảnh (carousel) nếu có từ 2 ảnh. Ảnh phải là JPEG ở link công khai."""
        validate_caption(caption)
        if not image_urls:
            raise MediaError("Instagram cần ít nhất 1 ảnh.")
        if len(image_urls) > CAROUSEL_MAX:
            raise MediaError(f"Bài nhiều ảnh Instagram tối đa {CAROUSEL_MAX} ảnh, đang có {len(image_urls)}.")

        if len(image_urls) == 1:
            container = self._post(f"{user_id}/media", image_url=image_urls[0], caption=caption)["id"]
        else:
            children = []
            for url in image_urls:
                child = self._post(f"{user_id}/media", image_url=url, is_carousel_item="true")["id"]
                self._wait(child, **wait_kw)
                children.append(child)
            container = self._post(f"{user_id}/media", media_type="CAROUSEL",
                                   children=",".join(children), caption=caption)["id"]
        self._wait(container, **wait_kw)
        media_id = self._post(f"{user_id}/media_publish", creation_id=container)["id"]
        permalink = self._get(media_id, fields="permalink").get("permalink")
        return PublishResult(str(media_id), permalink)
