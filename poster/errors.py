"""Các loại lỗi dùng chung."""


class PosterError(Exception):
    """Lỗi chung của social-poster."""


class ConfigError(PosterError):
    """Thiếu hoặc sai cấu hình (.env, tên tài khoản, cloudflared...)."""


class MediaError(PosterError):
    """Ảnh/video không hợp lệ cho nền tảng."""


class ApiError(PosterError):
    """Meta API trả lỗi. Thông điệp đã được che token/secret."""

    def __init__(self, platform: str, message: str, *, code=None, subcode=None, status=None):
        self.platform = platform
        self.code = code
        self.subcode = subcode
        self.status = status
        extra = ""
        if code is not None:
            extra = f" (mã {code}" + (f"/{subcode}" if subcode else "") + ")"
        super().__init__(f"[{platform}] {message}{extra}")
