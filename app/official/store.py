from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class AdapterStore:
    """Persistent OpenID aliases, message IDs, dedup and gateway resume state."""

    def __init__(self, data_dir: Path, group_aliases: dict[str, str] | None = None,
                 user_aliases: dict[str, str] | None = None):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "official_adapter.db"
        self.aliases = {"group": group_aliases or {}, "user": user_aliases or {}}
        self._lock = threading.RLock()
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS identities (
                    kind TEXT NOT NULL,
                    openid TEXT NOT NULL,
                    compat_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY (kind, openid),
                    UNIQUE (kind, compat_id)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    compat_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    official_id TEXT NOT NULL UNIQUE,
                    msg_idx TEXT,
                    chat_type TEXT NOT NULL,
                    chat_openid TEXT NOT NULL,
                    author_openid TEXT,
                    outgoing INTEGER NOT NULL DEFAULT 0,
                    reply_count INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_latest
                    ON messages(chat_type, chat_openid, outgoing, created_at);
                CREATE TABLE IF NOT EXISTS processed_events (
                    event_id TEXT PRIMARY KEY,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS join_requests (
                    join_request_id TEXT PRIMARY KEY,
                    group_openid TEXT NOT NULL,
                    member_openid TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_join_requests_group
                    ON join_requests(group_openid, created_at);
                CREATE TABLE IF NOT EXISTS gateway_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    session_id TEXT,
                    seq INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO gateway_state(id, session_id, seq) VALUES (1, NULL, 0);
                """
            )
            # 2026 年新版群事件使用 message_scene.ext 中的 msg_idx 关联引用消息。
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(messages)")
            }
            if "msg_idx" not in columns:
                connection.execute("ALTER TABLE messages ADD COLUMN msg_idx TEXT")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_msg_idx ON messages(msg_idx)"
            )

    @staticmethod
    def _validate_kind(kind: str) -> None:
        if kind not in {"group", "user"}:
            raise ValueError(f"未知身份类型: {kind}")

    def compat_id(self, kind: str, openid: str) -> str:
        self._validate_kind(kind)
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT compat_id FROM identities WHERE kind=? AND openid=?",
                (kind, openid),
            ).fetchone()
            if row:
                return str(row["compat_id"])
            compat_id = self.aliases[kind].get(openid, openid)
            connection.execute(
                "INSERT INTO identities(kind, openid, compat_id, created_at) VALUES (?,?,?,?)",
                (kind, openid, compat_id, int(time.time())),
            )
            return compat_id

    def openid(self, kind: str, compat_id: str) -> str:
        self._validate_kind(kind)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT openid FROM identities WHERE kind=? AND compat_id=?",
                (kind, str(compat_id)),
            ).fetchone()
        if not row:
            raise KeyError(f"未找到 {kind} 标识映射: {compat_id}；请先接收一次消息或配置别名")
        return str(row["openid"])

    def list_identities(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT kind, openid, compat_id, created_at FROM identities "
                "ORDER BY kind, created_at, openid"
            ).fetchall()
        return [dict(row) for row in rows]

    def bind_alias(self, kind: str, openid: str, compat_id: str) -> None:
        self._validate_kind(kind)
        if not openid or not compat_id:
            raise ValueError("OpenID 和兼容标识都不能为空")
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO identities(kind, openid, compat_id, created_at) VALUES (?,?,?,?) "
                "ON CONFLICT(kind, openid) DO UPDATE SET compat_id=excluded.compat_id",
                (kind, openid, compat_id, int(time.time())),
            )

    def register_message(self, official_id: str, chat_type: str, chat_openid: str,
                         author_openid: str | None = None, outgoing: bool = False,
                         created_at: int | None = None, msg_idx: str | None = None) -> int:
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO messages"
                "(official_id, msg_idx, chat_type, chat_openid, author_openid, outgoing, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (official_id, msg_idx, chat_type, chat_openid, author_openid, int(outgoing),
                 created_at or int(time.time())),
            )
            if msg_idx:
                connection.execute(
                    "UPDATE messages SET msg_idx=? WHERE official_id=?",
                    (msg_idx, official_id),
                )
            row = connection.execute(
                "SELECT compat_id FROM messages WHERE official_id=?", (official_id,)
            ).fetchone()
            if not row:
                raise RuntimeError("消息 ID 映射创建失败")
            return int(row["compat_id"])

    def message(self, compat_id: int | str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM messages WHERE compat_id=?", (int(compat_id),)
            ).fetchone()
        return dict(row) if row else None

    def message_by_official_id(self, official_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM messages WHERE official_id=?", (official_id,)
            ).fetchone()
        return dict(row) if row else None

    def message_by_msg_idx(self, msg_idx: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM messages WHERE msg_idx=? ORDER BY created_at DESC, compat_id DESC LIMIT 1",
                (msg_idx,),
            ).fetchone()
        return dict(row) if row else None

    def latest_incoming(self, chat_type: str, chat_openid: str, max_age: int = 3300) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM messages WHERE chat_type=? AND chat_openid=? AND outgoing=0 "
                "AND created_at>=? ORDER BY created_at DESC, compat_id DESC LIMIT 1",
                (chat_type, chat_openid, int(time.time()) - max_age),
            ).fetchone()
        return dict(row) if row else None

    def next_reply_sequence(self, official_id: str) -> int:
        with self._lock, self._connect() as connection:
            connection.execute(
                "UPDATE messages SET reply_count=reply_count+1 WHERE official_id=?",
                (official_id,),
            )
            row = connection.execute(
                "SELECT reply_count FROM messages WHERE official_id=?", (official_id,)
            ).fetchone()
            if not row:
                raise KeyError(f"无法分配回复序号，未知消息: {official_id}")
            return int(row["reply_count"])

    def register_join_request(self, join_request_id: str, group_openid: str,
                              member_openid: str, created_at: int | None = None) -> None:
        if not join_request_id or not group_openid or not member_openid:
            raise ValueError("入群申请 ID、群 OpenID 和申请人 OpenID 都不能为空")
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO join_requests"
                "(join_request_id, group_openid, member_openid, created_at) VALUES (?,?,?,?) "
                "ON CONFLICT(join_request_id) DO UPDATE SET "
                "group_openid=excluded.group_openid, member_openid=excluded.member_openid",
                (join_request_id, group_openid, member_openid,
                 created_at or int(time.time())),
            )

    def join_request(self, join_request_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM join_requests WHERE join_request_id=?", (join_request_id,)
            ).fetchone()
        return dict(row) if row else None

    def is_processed(self, event_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM processed_events WHERE event_id=?", (event_id,)
            ).fetchone()
        return row is not None

    def mark_processed(self, event_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO processed_events(event_id, created_at) VALUES (?,?)",
                (event_id, int(time.time())),
            )
            connection.execute(
                "DELETE FROM processed_events WHERE created_at<?",
                (int(time.time()) - 7 * 86400,),
            )

    def gateway_state(self) -> tuple[str | None, int]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT session_id, seq FROM gateway_state WHERE id=1"
            ).fetchone()
        return (row["session_id"], int(row["seq"])) if row else (None, 0)

    def save_gateway_state(self, session_id: str | None, seq: int) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gateway_state SET session_id=?, seq=? WHERE id=1", (session_id, seq)
            )

    def clear_session(self) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE gateway_state SET session_id=NULL, seq=0 WHERE id=1")
