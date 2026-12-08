import threading
from http.server import ThreadingHTTPServer

import pytest
import requests
from PIL import Image

from poster import base, http, instagram, threads
from poster.errors import ApiError, ConfigError, MediaError
from poster.media import prepare_image
from poster.store import Store
from poster.tunnel import _make_handler


# ---------- http ----------
class FakeResp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


def test_redact():
    assert http.redact("a TOKEN b SECRET", "TOKEN", None, "SECRET") == "a *** b ***"


def test_call_puts_token_in_body_for_post(monkeypatch):
    seen = {}

    def fake(method, url, params=None, data=None, timeout=None):
        seen.update(method=method, url=url, params=params, data=data)
        return FakeResp(200, {"id": "1"})

    monkeypatch.setattr(http.requests, "request", fake)
    http.call("x", "POST", "https://e/x", token="TKN", data={"a": 1})
    assert "TKN" not in seen["url"] and "access_token" not in seen["params"]
    assert seen["data"]["access_token"] == "TKN"


def test_call_error_is_redacted(monkeypatch):
    monkeypatch.setattr(http.requests, "request",
                        lambda *a, **k: FakeResp(400, {"error": {"message": "bad token TKN", "code": 190}}))
    with pytest.raises(ApiError) as e:
        http.call("threads", "GET", "https://e/x", token="TKN")
    assert "TKN" not in str(e.value) and "190" in str(e.value)


def test_call_network_error_is_redacted(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("failed url https://e/x?access_token=TKN")

    monkeypatch.setattr(http.requests, "request", boom)
    with pytest.raises(ApiError) as e:
        http.call("x", "GET", "https://e/x", token="TKN")
    assert "TKN" not in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__


# ---------- wait ----------
def test_wait_finished_and_error():
    states = iter([("IN_PROGRESS", None), ("FINISHED", None)])
    base.wait_until_ready("x", lambda _id: next(states), "c", sleep=lambda s: None)
    with pytest.raises(ApiError, match="ERROR"):
        base.wait_until_ready("x", lambda _id: ("ERROR", "bad"), "c", sleep=lambda s: None)


def test_wait_timeout():
    t = iter([0, 0, 10, 20])
    with pytest.raises(ApiError, match="chưa xử lý xong"):
        base.wait_until_ready("x", lambda _id: ("IN_PROGRESS", None), "c", timeout=5,
                              sleep=lambda s: None, clock=lambda: next(t))


# ---------- publish flows ----------
class Recorder:
    def __init__(self, status_field):
        self.calls, self.n, self.status_field = [], 0, status_field

    def __call__(self, platform, method, url, token=None, params=None, data=None, secrets=()):
        self.calls.append((method, url.split("/", 4)[-1], dict(params or {}), dict(data or {})))
        if method == "GET" and (params or {}).get("fields", "").startswith(self.status_field):
            return {self.status_field: "FINISHED"}
        if method == "GET" and (params or {}).get("fields") == "permalink":
            return {"permalink": "https://link/p"}
        self.n += 1
        return {"id": f"id{self.n}"}


def test_instagram_carousel(monkeypatch):
    rec = Recorder("status_code")
    monkeypatch.setattr(instagram, "call", rec)
    res = instagram.InstagramClient("T").publish_images("42", ["u1", "u2"], "Áo mới #ao", interval=0)
    posts = [c for c in rec.calls if c[0] == "POST"]
    assert posts[0][3] == {"image_url": "u1", "is_carousel_item": "true"}
    assert posts[2][3]["media_type"] == "CAROUSEL" and posts[2][3]["children"] == "id1,id2"
    assert posts[3][1].endswith("42/media_publish") and posts[3][3]["creation_id"] == "id3"
    assert res.permalink == "https://link/p"


def test_instagram_caption_limits():
    with pytest.raises(MediaError):
        instagram.validate_caption("x" * 2201)
    with pytest.raises(MediaError):
        instagram.validate_caption(" ".join(f"#tag{i}" for i in range(31)))
    instagram.validate_caption("#áo #quần_jean")


def test_threads_text_and_image(monkeypatch):
    rec = Recorder("status")
    monkeypatch.setattr(threads, "call", rec)
    c = threads.ThreadsClient("T")
    c.publish("me", "chỉ chữ", interval=0)
    assert rec.calls[0][3] == {"media_type": "TEXT", "text": "chỉ chữ"}
    rec.calls.clear()
    c.publish("me", "", ["u1"], interval=0)
    assert rec.calls[0][3] == {"media_type": "IMAGE", "image_url": "u1"}
    with pytest.raises(MediaError):
        threads.validate_text("x" * 501)
    with pytest.raises(MediaError):
        c.publish("me", "", [])


# ---------- media ----------
def _img(path, size, mode="RGB"):
    Image.new(mode, size, (200, 50, 50, 0) if mode == "RGBA" else (200, 50, 50)).save(path)
    return path


def test_prepare_image_converts_and_resizes(tmp_path):
    src = _img(tmp_path / "a.png", (2000, 2000), "RGBA")
    out = prepare_image(src, tmp_path / "out", for_instagram=True)
    with Image.open(out) as im:
        assert im.format == "JPEG" and im.size == (1440, 1440) and im.mode == "RGB"


def test_prepare_image_ratio(tmp_path):
    tall = _img(tmp_path / "tall.jpg", (900, 1600))  # 9:16
    with pytest.raises(MediaError, match="4:5"):
        prepare_image(tall, tmp_path / "o", for_instagram=True)
    assert prepare_image(tall, tmp_path / "o", for_instagram=False).exists()  # Threads ok
    prepare_image(_img(tmp_path / "45.jpg", (1080, 1350)), tmp_path / "o", for_instagram=True)


def test_prepare_image_missing(tmp_path):
    with pytest.raises(MediaError):
        prepare_image(tmp_path / "none.jpg", tmp_path, for_instagram=False)


# ---------- store (SQLite + DPAPI) ----------
def test_store_roundtrip(tmp_path):
    s = Store(tmp_path / "t.db")
    try:
        acc = s.add_account("Shop-IG", "instagram", "  secret-token  ")
        assert acc.name == "shop-ig"
        raw = s.db.execute("SELECT token_enc FROM accounts").fetchone()[0]
        assert b"secret-token" not in bytes(raw)
        assert s.token(acc) == "secret-token"
        s.set_token(acc, "new", 60 * 86400)
        assert s.token(acc) == "new" and s.get("shop-ig").days_left() in (59, 60)
        s.log_post(acc, ok=True, media_id="m1", permalink="p", text="x", image_count=1)
        assert s.recent_posts()[0]["account_name"] == "shop-ig"
        with pytest.raises(ConfigError):
            s.add_account("shop-ig", "instagram", "t")
        with pytest.raises(ConfigError):
            s.add_account("tên có dấu", "threads", "t")
        s.remove_account("shop-ig")
        assert s.list_accounts() == [] and s.recent_posts() == []
    finally:
        s.close()


# ---------- tunnel handler (không cần cloudflared) ----------
def test_handler_serves_only_prefixed_files(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"jpg")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(tmp_path, "PFX"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base_url = f"http://127.0.0.1:{srv.server_address[1]}"
        r = requests.get(f"{base_url}/PFX/a.jpg", timeout=5)
        assert r.status_code == 200 and r.content == b"jpg" and r.headers["Content-Type"] == "image/jpeg"
        assert requests.get(f"{base_url}/a.jpg", timeout=5).status_code == 404
        assert requests.get(f"{base_url}/WRONG/a.jpg", timeout=5).status_code == 404
        assert requests.get(f"{base_url}/PFX/..%5Ca.jpg", timeout=5).status_code == 404
    finally:
        srv.shutdown()
        srv.server_close()
