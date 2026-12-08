"""Chuẩn bị ảnh trước khi đăng: xoay đúng chiều, đổi sang JPEG, kiểm khung, giảm kích thước."""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .errors import MediaError

try:  # ảnh HEIC chụp từ iPhone
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

IG_MIN_RATIO = 4 / 5     # dọc nhất: 4:5
IG_MAX_RATIO = 1.91      # ngang nhất: 1,91:1
RATIO_TOLERANCE = 0.005
MAX_WIDTH = 1440
MAX_BYTES = 8 * 1024 * 1024


def _ratio_ok_for_instagram(w: int, h: int) -> bool:
    r = w / h
    return IG_MIN_RATIO - RATIO_TOLERANCE <= r <= IG_MAX_RATIO + RATIO_TOLERANCE


def prepare_image(src: Path | str, out_dir: Path | str, *, for_instagram: bool) -> Path:
    """Trả về đường dẫn file JPEG mới trong out_dir (tên ngẫu nhiên)."""
    src = Path(src)
    if not src.is_file():
        raise MediaError(f"Không tìm thấy ảnh: {src}")
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
    except MediaError:
        raise
    except Exception as exc:  # file hỏng / không phải ảnh
        raise MediaError(f"Không đọc được ảnh {src.name}: {exc}") from None

    w, h = im.size
    if for_instagram and not _ratio_ok_for_instagram(w, h):
        raise MediaError(
            f"Ảnh {src.name} ({w}x{h}, tỷ lệ {w / h:.2f}) nằm ngoài khung Instagram cho phép "
            f"(từ 0,80 = 4:5 dọc đến 1,91 ngang). Hãy cắt về 4:5, 1:1 hoặc ảnh ngang.")
    if w > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, round(h * MAX_WIDTH / w)), Image.LANCZOS)

    data = b""
    for quality in (92, 85, 78, 70):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        data = buf.getvalue()
        if len(data) <= MAX_BYTES:
            break
    else:
        raise MediaError(f"Ảnh {src.name} vẫn lớn hơn 8 MB sau khi nén.")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{uuid.uuid4().hex}.jpg"
    out.write_bytes(data)
    return out
