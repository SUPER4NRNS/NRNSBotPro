from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from openai import AsyncOpenAI

from . import config


_PROFILE_NAME = re.compile(r"^(?:default|kimi-[A-Za-z0-9._-]+)$")


@dataclass(frozen=True)
class FastGPTProfile:
    name: str
    model_label: str
    api_key: str
    base_url: str
    app_id: str
    timeout: float
    reasoning_effort: str = ""


class FastGPTProfileCatalog:
    """FastGPT applications are profiles; the API model field remains a placeholder."""

    def __init__(self):
        self.default_name = os.getenv("FASTGPT_DEFAULT_PROFILE", "default").strip() or "default"
        self._profiles = {
            self.default_name: FastGPTProfile(
                name=self.default_name,
                model_label=os.getenv("FASTGPT_MODEL_LABEL", "FastGPT 应用默认").strip(),
                api_key=config.FASTGPT_APP_KEY,
                base_url=config.FASTGPT_BASE_URL,
                app_id=config.FASTGPT_APP_ID,
                timeout=config.FASTGPT_TIMEOUT,
                reasoning_effort=os.getenv("FASTGPT_REASONING_EFFORT_LABEL", "").strip().lower(),
            )
        }
        self._load_extra_profiles()

    def _load_extra_profiles(self) -> None:
        raw = os.getenv("FASTGPT_PROFILES_JSON", "").strip()
        if not raw:
            return
        try:
            entries = json.loads(raw)
            if not isinstance(entries, dict):
                raise ValueError("必须是 JSON 对象")
            for name, item in entries.items():
                if name == self.default_name or not _PROFILE_NAME.fullmatch(name):
                    raise ValueError(f"档案名无效或与默认档案重复：{name}")
                if not isinstance(item, dict):
                    raise ValueError(f"档案 {name} 必须是对象")
                model_label = str(item.get("model", "")).strip()
                if not model_label.startswith("kimi-"):
                    raise ValueError(f"档案 {name} 只允许 Kimi 模型")
                key_env = str(item.get("api_key_env", "")).strip()
                api_key = os.getenv(key_env, "").strip() if key_env else config.FASTGPT_APP_KEY
                app_id = str(item.get("app_id", "" if key_env else config.FASTGPT_APP_ID)).strip()
                self._profiles[name] = FastGPTProfile(
                    name=name,
                    model_label=model_label,
                    api_key=api_key,
                    base_url=str(item.get("base_url", config.FASTGPT_BASE_URL)).strip(),
                    app_id=app_id,
                    timeout=float(item.get("timeout", config.FASTGPT_TIMEOUT)),
                    reasoning_effort=str(item.get("reasoning_effort", "")).strip().lower(),
                )
        except Exception as exc:
            logging.error("FastGPT 模型档案配置无效：%s", type(exc).__name__)
            raise ValueError(f"FASTGPT_PROFILES_JSON 配置无效：{exc}") from exc

    def all(self) -> tuple[FastGPTProfile, ...]:
        return tuple(self._profiles.values())

    def get(self, name: str | None = None) -> FastGPTProfile:
        profile_name = name or self.default_name
        try:
            return self._profiles[profile_name]
        except KeyError as exc:
            available = "、".join(self._profiles)
            raise ValueError(f"未配置 lulu 档案 {profile_name}；可用：{available}") from exc

    def find_by_effort(self, current_name: str, effort: str) -> FastGPTProfile:
        current = self.get(current_name)
        effort = effort.strip().lower()
        candidates = [
            profile for profile in self._profiles.values()
            if profile.model_label == current.model_label and profile.reasoning_effort == effort
        ]
        if len(candidates) != 1:
            choices = "、".join(
                profile.name for profile in self._profiles.values()
                if profile.model_label == current.model_label
            )
            raise ValueError(
                f"模型 {current.model_label} 没有唯一的 {effort or '默认'} 档案；"
                f"请改用 llm模型 lulu 档案名。可选：{choices}"
            )
        return candidates[0]


class FastGPTSessionStore:
    """Persist one FastGPT chatId for each profile/group/user tuple."""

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
        profile_name: str | None = None,
    ):
        default_db = Path(__file__).resolve().parents[2] / "data" / "LLM02" / "fastgpt_sessions.db"
        self.store = session_store or FastGPTSessionStore(default_db)
        self.catalog = FastGPTProfileCatalog()
        self.profile = self.catalog.get(profile_name)
        self.profile_name = self.profile.name
        self.model_label = self.profile.model_label
        self.reasoning_effort = self.profile.reasoning_effort
        self.api_key = self.profile.api_key if api_key is None else api_key
        self.base_url = self.profile.base_url if base_url is None else base_url
        self.model = config.FASTGPT_MODEL if model is None else model
        self.app_id = self.profile.app_id if app_id is None else app_id
        self.timeout = self.profile.timeout if timeout is None else timeout
        self._client: AsyncOpenAI | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    def _session_key(self, group_id: str, user_id: str) -> str:
        # Preserve all legacy sessions for the original default application.
        if self.profile_name == self.catalog.default_name:
            return f"{group_id}:{user_id}"
        return f"{self.profile_name}:{group_id}:{user_id}"

    def _get_client(self) -> AsyncOpenAI:
        if not self.api_key or not self.base_url:
            raise RuntimeError("FastGPT 未配置档案地址或 API Key")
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

    async def ask(
        self,
        group_id: str,
        user_id: str,
        query: str,
        *,
        image_parts: list | None = None,
    ) -> str:
        query = query.strip()
        if not query and not image_parts:
            return "请在 lulu 后输入要咨询的问题；发送“lulu重置”可开始新会话。"
        if not query:
            query = "请结合校园知识库描述图片内容，并识别其中有用的信息。"
        user_content = (
            [*image_parts, {"type": "text", "text": query}]
            if image_parts else query
        )
        session_key = self._session_key(group_id, user_id)
        lock = self._locks.setdefault(session_key, asyncio.Lock())
        try:
            async with lock:
                chat_id = self.store.get_or_create(session_key)
                extra_body = {"chatId": chat_id}
                if self.app_id:
                    extra_body["appId"] = self.app_id
                response = await self._get_client().chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": config.SYSTEM_PROMPT},
                        {"role": "user", "content": user_content},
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
            if image_parts:
                return "FastGPT 图片理解暂时不可用，请确认当前应用已启用图片理解且所用模型支持视觉。"
            return "FastGPT 知识库暂时不可用，请检查服务与配置后重试。"

    def reset(self, group_id: str, user_id: str) -> None:
        self.store.reset(self._session_key(group_id, user_id))


profile_catalog = FastGPTProfileCatalog()
_default_service = FastGPTService()
_services = {profile_catalog.default_name: _default_service}


def get_fastgpt_service(profile_name: str | None = None) -> FastGPTService:
    name = profile_name or profile_catalog.default_name
    if name not in _services:
        _services[name] = FastGPTService(profile_name=name)
    return _services[name]


async def call_fastgpt_api_async(
    group_id: str,
    user_id: str,
    input_text: str,
    profile_name: str | None = None,
    image_parts: list | None = None,
) -> str:
    service = get_fastgpt_service(profile_name)
    if image_parts:
        return await service.ask(
            str(group_id), str(user_id), input_text, image_parts=image_parts
        )
    return await service.ask(str(group_id), str(user_id), input_text)


def reset_fastgpt_session(
    group_id: str,
    user_id: str,
    profile_name: str | None = None,
) -> None:
    get_fastgpt_service(profile_name).reset(str(group_id), str(user_id))
