from __future__ import annotations

import asyncio
import logging
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from openai import AsyncOpenAI

from . import config


class FastGPTSessionStore:
    """Persist one FastGPT chatId for each group/user pair."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_key TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            yield connection
            connection.commit()
        finally:
            connection.close()

    def get_or_create(self, session_key: str) -> str:
        candidate = str(uuid.uuid4())
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO sessions(session_key, chat_id) VALUES (?, ?)",
                (session_key, candidate),
            )
            connection.execute(
                "UPDATE sessions SET updated_at=CURRENT_TIMESTAMP WHERE session_key=?",
                (session_key,),
            )
            row = connection.execute(
                "SELECT chat_id FROM sessions WHERE session_key=?", (session_key,)
            ).fetchone()
        if not row:
            raise RuntimeError("无法创建 FastGPT 会话映射")
        return str(row[0])

    def reset(self, session_key: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM sessions WHERE session_key=?", (session_key,))


class FastGPTService:
    def __init__(
        self,
        session_store: FastGPTSessionStore | None = None,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        app_id: str | None = None,
        timeout: float | None = None,
    ):
        default_db = Path(__file__).resolve().parents[2] / "data" / "LLM02" / "fastgpt_sessions.db"
        self.store = session_store or FastGPTSessionStore(default_db)
        self.api_key = config.FASTGPT_APP_KEY if api_key is None else api_key
        self.base_url = config.FASTGPT_BASE_URL if base_url is None else base_url
        self.model = config.FASTGPT_MODEL if model is None else model
        self.app_id = config.FASTGPT_APP_ID if app_id is None else app_id
        self.timeout = config.FASTGPT_TIMEOUT if timeout is None else timeout
        self._client: AsyncOpenAI | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_client(self) -> AsyncOpenAI:
        if not self.api_key or not self.base_url:
            raise RuntimeError("FastGPT 未配置 FASTGPT_BASE_URL 或 FASTGPT_APP_KEY")
        if self._client is None:
            base_url = self.base_url.rstrip("/")
            if not base_url.endswith("/v2"):
                base_url += "/v2"
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=base_url,
                timeout=self.timeout,
            )
        return self._client

    async def ask(self, group_id: str, user_id: str, query: str) -> str:
        query = query.strip()
        if not query:
            return "请在 lulu 后输入要咨询的问题；发送“lulu重置”可开始新会话。"
        session_key = f"{group_id}:{user_id}"
        lock = self._locks.setdefault(session_key, asyncio.Lock())
        try:
            # FastGPT requires the current turn to finish before reusing a chatId.
            async with lock:
                chat_id = self.store.get_or_create(session_key)
                extra_body = {"chatId": chat_id}
                if self.app_id:
                    extra_body["appId"] = self.app_id
                response = await self._get_client().chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": config.SYSTEM_PROMPT},
                        {"role": "user", "content": query},
                    ],
                    stream=False,
                    extra_body=extra_body,
                )
            answer = response.choices[0].message.content
            if not answer:
                raise RuntimeError("FastGPT 返回了空答案")
            return str(answer).strip()
        except Exception as exc:
            logging.error("FastGPT 知识库请求失败: %s", type(exc).__name__)
            return "FastGPT 知识库暂时不可用，请检查服务与配置后重试。"

    def reset(self, group_id: str, user_id: str) -> None:
        self.store.reset(f"{group_id}:{user_id}")


_default_service = FastGPTService()


async def call_fastgpt_api_async(group_id: str, user_id: str, input_text: str) -> str:
    return await _default_service.ask(str(group_id), str(user_id), input_text)


def reset_fastgpt_session(group_id: str, user_id: str) -> None:
    _default_service.reset(str(group_id), str(user_id))
