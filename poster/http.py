"""Gọi Meta Graph API: gắn token, đọc lỗi, che token trong mọi thông điệp."""
from __future__ import annotations

import requests

from .errors import ApiError

TIMEOUT = (10, 60)


def redact(text: str, *secrets: str | None) -> str:
    """Thay token/secret trong chuỗi bằng *** để không lộ ra log hay màn hình."""
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def call(platform: str, method: str, url: str, *, token: str | None = None,
         params: dict | None = None, data: dict | None = None,
         secrets: tuple = (), timeout=TIMEOUT) -> dict:
    """Gọi API và trả JSON. GET gửi token qua query, POST gửi trong body (không nằm trên URL)."""
    params = dict(params or {})
    body_data = dict(data) if data is not None else None
    if token:
        if method.upper() == "GET":
            params["access_token"] = token
        else:
            body_data = body_data or {}
            body_data["access_token"] = token
    hidden = (token, *secrets)
    try:
        resp = requests.request(method, url, params=params, data=body_data, timeout=timeout)
    except requests.RequestException as exc:
        # Thông điệp lỗi của requests có thể chứa cả URL (kèm token) -> che rồi bỏ chuỗi exception gốc.
        raise ApiError(platform, redact(f"Lỗi mạng: {exc}", *hidden)) from None

    try:
        body = resp.json()
    except ValueError:
        body = None

    err = body.get("error") if isinstance(body, dict) else None
    if resp.status_code >= 400 or err:
        if isinstance(err, dict):
            msg = err.get("error_user_msg") or err.get("message") or "Lỗi không rõ"
            raise ApiError(platform, redact(str(msg), *hidden), code=err.get("code"),
                           subcode=err.get("error_subcode"), status=resp.status_code)
        raise ApiError(platform, redact(f"HTTP {resp.status_code}: {resp.text[:300]}", *hidden),
                       status=resp.status_code)
    if not isinstance(body, dict):
        raise ApiError(platform, f"Phản hồi không phải JSON (HTTP {resp.status_code})", status=resp.status_code)
    return body
