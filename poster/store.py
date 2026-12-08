"""Lưu trữ SQLite local (data/poster.db): tài khoản + token đã mã hóa + lịch sử đăng."""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import secret_box
from .errors import ConfigError

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "poster.db"
PLATFORMS = ("instagram", "threads")
NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,          -- tên tự đặt, vd shop-ig
  platform    TEXT NOT NULL CHECK (platform IN ('instagram','threads')),
  username    TEXT,                          -- lấy từ API
  user_id     TEXT,                          -- ID dùng để đăng bài
  token_enc   BLOB NOT NULL,                 -- token mã hóa DPAPI
  expires_at  TEXT,                          -- ISO UTC, NULL = chưa rõ
  enabled     INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS post_log (
  id          INTEGER PRIMARY KEY,
  account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  status      TEXT NOT NULL CHECK (status IN ('ok','error')),
  media_id    TEXT,
  permalink   TEXT,
  error       TEXT,
  text        TEXT,
  image_count INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Account:
    id: int
    name: str
    platform: str
    username: str | None
    user_id: str | None
    expires_at: str | None
    enabled: bool

    def days_left(self) -> int | None:
        if not self.expires_at:
            return None
        delta = datetime.fromisoformat(self.expires_at) - datetime.now(timezone.utc)
        return delta.days


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---- tài khoản ----
    @staticmethod
    def _account(row) -> Account:
        return Account(row["id"], row["name"], row["platform"], row["username"], row["user_id"],
                       row["expires_at"], bool(row["enabled"]))

    def add_account(self, name: str, platform: str, token: str) -> Account:
        name = name.strip().lower()
        if not NAME_RE.match(name):
            raise ConfigError("Tên tài khoản chỉ gồm chữ thường không dấu, số, '-' hoặc '_', tối đa 40 ký tự.")
        if platform not in PLATFORMS:
            raise ConfigError(f"Nền tảng phải là một trong {PLATFORMS}.")
        if not token.strip():
            raise ConfigError("Token trống.")
        if self.find(name):
            raise ConfigError(f"Đã có tài khoản tên '{name}'.")
        ts = now_iso()
        with self.db:
            self.db.execute(
                "INSERT INTO accounts (name, platform, token_enc, created_at, updated_at) VALUES (?,?,?,?,?)",
                (name, platform, secret_box.encrypt(token.strip()), ts, ts))
        return self.get(name)

    def find(self, name: str) -> Account | None:
        row = self.db.execute("SELECT * FROM accounts WHERE name = ?", (name.strip().lower(),)).fetchone()
        return self._account(row) if row else None

    def get(self, name: str) -> Account:
        acc = self.find(name)
        if not acc:
            raise ConfigError(f"Không có tài khoản '{name}'. Xem danh sách: python try_post.py accounts")
        return acc

    def list_accounts(self) -> list[Account]:
        rows = self.db.execute("SELECT * FROM accounts ORDER BY platform, name").fetchall()
        return [self._account(r) for r in rows]

    def token(self, account: Account) -> str:
        row = self.db.execute("SELECT token_enc FROM accounts WHERE id = ?", (account.id,)).fetchone()
        return secret_box.decrypt(row["token_enc"])

    def set_token(self, account: Account, token: str, expires_in: int | None) -> None:
        expires = None
        if expires_in:
            expires = (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))).replace(microsecond=0).isoformat()
        with self.db:
            self.db.execute("UPDATE accounts SET token_enc = ?, expires_at = ?, updated_at = ? WHERE id = ?",
                            (secret_box.encrypt(token), expires, now_iso(), account.id))

    def set_profile(self, account: Account, username: str | None, user_id: str | None) -> None:
        with self.db:
            self.db.execute("UPDATE accounts SET username = ?, user_id = ?, updated_at = ? WHERE id = ?",
                            (username, user_id, now_iso(), account.id))

    def remove_account(self, name: str) -> None:
        acc = self.get(name)
        with self.db:
            self.db.execute("DELETE FROM accounts WHERE id = ?", (acc.id,))

    # ---- lịch sử ----
    def log_post(self, account: Account, *, ok: bool, media_id=None, permalink=None, error=None,
                 text: str = "", image_count: int = 0) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO post_log (account_id, status, media_id, permalink, error, text, image_count, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (account.id, "ok" if ok else "error", media_id, permalink, error, text, image_count, now_iso()))

    def recent_posts(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT p.*, a.name AS account_name, a.platform FROM post_log p JOIN accounts a ON a.id = p.account_id"
            " ORDER BY p.id DESC LIMIT ?", (limit,)).fetchall()


def open_store(path: Path | str = DEFAULT_DB):
    return closing(Store(path))
