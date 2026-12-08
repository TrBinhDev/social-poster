"""Giai đoạn 0: quản lý tài khoản và thử đăng bài Instagram / Threads từ dòng lệnh.

Ví dụ:
  python try_post.py add shop-ig --platform instagram
  python try_post.py check --all
  python try_post.py post shop-ig shop-th --image ao1.jpg --image ao2.jpg --text-file caption.txt
"""
from __future__ import annotations

import argparse
import getpass
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from poster import instagram, threads  # noqa: E402
from poster.clients import make_client  # noqa: E402
from poster.errors import ApiError, PosterError  # noqa: E402
from poster.media import prepare_image  # noqa: E402
from poster.store import Store  # noqa: E402
from poster.tunnel import PublicMediaHost  # noqa: E402

PLATFORM_ALIAS = {"ig": "instagram", "instagram": "instagram", "th": "threads", "threads": "threads"}


def out(msg: str = "") -> None:
    print(msg, flush=True)


def describe_expiry(acc) -> str:
    days = acc.days_left()
    if days is None:
        return "chưa rõ hạn token"
    if days < 0:
        return "TOKEN ĐÃ HẾT HẠN"
    return f"token còn {days} ngày" + (" (nên gia hạn)" if days < 10 else "")


def sync_profile(store: Store, acc, client) -> dict:
    me = client.me()
    store.set_profile(acc, me.get("username"), client.publish_user_id(me))
    return me


# ---------------- lệnh ----------------
def cmd_accounts(store: Store, args) -> int:
    accs = store.list_accounts()
    if not accs:
        out("Chưa có tài khoản nào. Thêm bằng: python try_post.py add <tên> --platform instagram|threads")
        return 0
    for a in accs:
        user = f"@{a.username}" if a.username else "(chưa kiểm)"
        state = "" if a.enabled else " [tắt]"
        out(f"- {a.name:<20} {a.platform:<10} {user:<24} {describe_expiry(a)}{state}")
    return 0


def cmd_add(store: Store, args) -> int:
    platform = PLATFORM_ALIAS[args.platform]
    token = sys.stdin.readline().strip() if args.token_stdin else getpass.getpass("Dán token (không hiện ra màn hình): ").strip()
    client = make_client(platform, token)
    me = client.me()  # kiểm token trước khi lưu
    acc = store.add_account(args.name, platform, token)
    store.set_profile(acc, me.get("username"), client.publish_user_id(me))
    out(f"Đã thêm '{acc.name}' ({platform}) = @{me.get('username')}.")
    try:
        info = client.exchange_long_lived()
        store.set_token(acc, info.token, info.expires_in)
        out("Đã đổi sang token dài hạn (khoảng 60 ngày).")
    except ApiError as exc:
        out(f"Không đổi được sang token dài hạn: {exc}")
        out("Nếu token tạo từ trang ứng dụng Meta vốn đã là dài hạn thì bỏ qua thông báo này.")
    except PosterError as exc:
        out(f"Bỏ qua bước đổi token dài hạn: {exc}")
    return 0


def _targets(store: Store, names, use_all: bool):
    if use_all:
        return [a for a in store.list_accounts() if a.enabled]
    if not names:
        raise PosterError("Cần ghi tên tài khoản hoặc dùng --all.")
    return [store.get(n) for n in names]


def cmd_check(store: Store, args) -> int:
    failed = 0
    for acc in _targets(store, args.names, args.all):
        client = make_client(acc.platform, store.token(acc))
        try:
            me = sync_profile(store, acc, client)
            limit = client.publishing_limit(client.publish_user_id(me))
            used = limit.get("quota_usage", "?")
            total = (limit.get("config") or {}).get("quota_total", "?")
            out(f"[OK]  {acc.name} ({acc.platform}) @{me.get('username')}: đã đăng {used}/{total} bài trong 24 giờ, "
                f"{describe_expiry(store.get(acc.name))}")
        except PosterError as exc:
            failed += 1
            out(f"[LỖI] {acc.name} ({acc.platform}): {exc}")
    return 1 if failed else 0


def cmd_refresh(store: Store, args) -> int:
    failed = 0
    for acc in _targets(store, args.names, args.all):
        client = make_client(acc.platform, store.token(acc))
        try:
            info = client.refresh()
            store.set_token(acc, info.token, info.expires_in)
            out(f"[OK]  {acc.name}: đã gia hạn, {describe_expiry(store.get(acc.name))}")
        except PosterError as exc:
            failed += 1
            out(f"[LỖI] {acc.name}: {exc}")
    return 1 if failed else 0


def cmd_remove(store: Store, args) -> int:
    acc = store.get(args.name)
    if not args.yes:
        out(f"Sẽ xóa tài khoản '{acc.name}' và lịch sử đăng của nó. Chạy lại kèm --yes để xác nhận.")
        return 1
    store.remove_account(acc.name)
    out(f"Đã xóa '{acc.name}'.")
    return 0


def cmd_history(store: Store, args) -> int:
    rows = store.recent_posts(args.limit)
    if not rows:
        out("Chưa có bài nào.")
    for r in rows:
        detail = (r["permalink"] or r["media_id"] or "") if r["status"] == "ok" else (r["error"] or "")
        out(f"{r['created_at']}  {r['account_name']:<16} {r['status'].upper():<5} {r['image_count']} ảnh  {detail}")
    return 0


def cmd_post(store: Store, args) -> int:
    text = args.text or ""
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8").strip()
    accounts = _targets(store, args.names, args.all)
    if not accounts:
        raise PosterError("Không có tài khoản nào để đăng.")

    # Kiểm nội dung cho từng nền tảng trước khi làm gì khác.
    platforms = {a.platform for a in accounts}
    if "instagram" in platforms:
        instagram.validate_caption(text)
        if not args.image:
            raise PosterError("Instagram cần ít nhất 1 ảnh (--image).")
        if len(args.image) > instagram.CAROUSEL_MAX:
            raise PosterError(f"Instagram tối đa {instagram.CAROUSEL_MAX} ảnh mỗi bài.")
    if "threads" in platforms:
        threads.validate_text(text)
        if len(args.image) > threads.CAROUSEL_MAX:
            raise PosterError(f"Threads tối đa {threads.CAROUSEL_MAX} ảnh mỗi bài.")

    with tempfile.TemporaryDirectory(prefix="social-poster-") as tmp:
        files = [prepare_image(p, tmp, for_instagram="instagram" in platforms) for p in args.image]
        out(f"Đã chuẩn bị {len(files)} ảnh JPEG. Nội dung {len(text)} ký tự. "
            f"Đăng lên: {', '.join(a.name for a in accounts)}")
        if args.dry_run:
            out("--dry-run: dừng ở đây, chưa đăng gì.")
            return 0

        def run_all(urls):
            failed = 0
            for acc in accounts:
                client = make_client(acc.platform, store.token(acc))
                try:
                    me = sync_profile(store, acc, client)
                    uid = client.publish_user_id(me)
                    out(f"→ {acc.name} ({acc.platform}) @{me.get('username')}: đang đăng...")
                    if acc.platform == "instagram":
                        res = client.publish_images(uid, urls, text)
                    else:
                        res = client.publish(uid, text, urls)
                    store.log_post(acc, ok=True, media_id=res.media_id, permalink=res.permalink,
                                   text=text, image_count=len(urls))
                    out(f"  [OK] {res.permalink or res.media_id}")
                except PosterError as exc:
                    failed += 1
                    store.log_post(acc, ok=False, error=str(exc), text=text, image_count=len(urls))
                    out(f"  [LỖI] {exc}")
            return failed

        if files:
            with PublicMediaHost(tmp, log=out) as host:
                failed = run_all([host.url_for(f) for f in files])
        else:
            failed = run_all([])
    out(f"Xong: {len(accounts) - failed} thành công, {failed} lỗi.")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Thử đăng bài Instagram / Threads (giai đoạn 0)")
    p.add_argument("--db", help="đường dẫn file SQLite (mặc định data/poster.db)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("accounts", help="liệt kê tài khoản").set_defaults(fn=cmd_accounts)

    a = sub.add_parser("add", help="thêm tài khoản (dán token khi được hỏi)")
    a.add_argument("name", help="tên tự đặt: chữ thường không dấu, số, - hoặc _")
    a.add_argument("--platform", required=True, choices=sorted(PLATFORM_ALIAS))
    a.add_argument("--token-stdin", action="store_true", help="đọc token từ stdin thay vì hỏi")
    a.set_defaults(fn=cmd_add)

    for name, fn, help_ in (("check", cmd_check, "kiểm token + số bài đã đăng 24h"),
                            ("refresh", cmd_refresh, "gia hạn token thêm 60 ngày")):
        c = sub.add_parser(name, help=help_)
        c.add_argument("names", nargs="*")
        c.add_argument("--all", action="store_true")
        c.set_defaults(fn=fn)

    r = sub.add_parser("remove", help="xóa tài khoản")
    r.add_argument("name")
    r.add_argument("--yes", action="store_true")
    r.set_defaults(fn=cmd_remove)

    h = sub.add_parser("history", help="lịch sử đăng gần đây")
    h.add_argument("--limit", type=int, default=20)
    h.set_defaults(fn=cmd_history)

    s = sub.add_parser("post", help="đăng bài lên một hoặc nhiều tài khoản")
    s.add_argument("names", nargs="*")
    s.add_argument("--all", action="store_true", help="đăng lên mọi tài khoản đang bật")
    s.add_argument("--image", action="append", default=[], help="đường dẫn ảnh, lặp lại để đăng nhiều ảnh")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--text", help="nội dung / caption")
    g.add_argument("--text-file", help="đọc nội dung từ file UTF-8")
    s.add_argument("--dry-run", action="store_true", help="chỉ kiểm ảnh và nội dung, không đăng")
    s.set_defaults(fn=cmd_post)
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
    args = build_parser().parse_args(argv)
    store = Store(args.db) if args.db else Store()
    try:
        return args.fn(store, args)
    except PosterError as exc:
        out(f"Lỗi: {exc}")
        return 1
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
