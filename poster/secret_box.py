"""Mã hóa token bằng Windows DPAPI (CryptProtectData).

Chỉ đúng tài khoản Windows đã mã hóa mới giải mã được -> copy file DB sang máy khác cũng không đọc được token.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from .errors import ConfigError

_ENTROPY = b"social-poster/token/v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _Blob:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _call(fn_name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise ConfigError("Mã hóa token hiện chỉ hỗ trợ Windows (DPAPI).")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    src, entropy, out = _blob(data), _blob(_ENTROPY), _Blob()
    fn = getattr(crypt32, fn_name)
    ok = fn(ctypes.byref(src), None, ctypes.byref(entropy), None, None, 0x01, ctypes.byref(out))  # UI_FORBIDDEN
    if not ok:
        raise ConfigError(f"{fn_name} thất bại (mã lỗi Windows {ctypes.GetLastError()}).")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def encrypt(text: str) -> bytes:
    return _call("CryptProtectData", text.encode("utf-8"))


def decrypt(blob: bytes) -> str:
    return _call("CryptUnprotectData", bytes(blob)).decode("utf-8")
