from __future__ import annotations

import importlib
import json
import logging
import os
import sys
from typing import Any, Awaitable, Callable

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.append(PROJECT_ROOT)

from app.moderation_audit import message_audit_context

Handler = Callable[[Any, dict[str, Any]], Awaitable[None]]

MODULE_PATHS = {
    "Switch": "app.switch",
    "System": "app.system",
    "Menu": "app.menu",
    "AliyunBanwords": "app.scripts.AliyunBanwords.main",
    "BanWords": "app.scripts.BanWords.main",
    "BanWords2": "app.scripts.BanWords2.main",
    "BlacklistSystem": "app.scripts.BlacklistSystem.main",
    "CollectTheSun": "app.scripts.CollectTheSun.clsun",
    "Custom": "app.scripts.Custom.main",
    "GetIPInfo": "app.scripts.GetIPInfo.main",
    "GithubCard": "app.scripts.GithubCard.main",
    "GroupManager": "app.scripts.GroupManager.main",
    "ImageGenerate": "app.scripts.ImageGenerate.main",
    "InviteChain": "app.scripts.InviteChain.main",
    "KeywordsReply": "app.scripts.KeywordsReply.main",
    "KuaKuaAI": "app.scripts.KuaKuaAI.main",
    "LLM": "app.scripts.LLM.main",
    "LLM02": "app.scripts.LLM02.main",
    "LockGroupCard": "app.scripts.LockGroupCard.main",
    "MuteWheel": "app.scripts.MuteWheel.main",
    "NoAddOne": "app.scripts.NoAddOne.main",
    "QASystem": "app.scripts.QASystem.main",
    "QFNUTracker": "app.scripts.QFNUTracker.main",
    "QRCodeInspector": "app.scripts.QRCodeInspector.main",
    "SoftBan": "app.scripts.SoftBan.main",
    "TimeAwareGreetings": "app.scripts.TimeAwareGreetings.main",
    "TitleSelfService": "app.scripts.TitleSelfService.main",
    "Tools": "app.scripts.Tools.main",
    "WelcomeFarewell": "app.scripts.WelcomeFarewell.main",
}

# Safe revival baseline: no shell administration or unsupported moderation actions.
DEFAULT_MODULES = (
    "Switch,QASystem,KeywordsReply,Custom,LLM,LLM02,ImageGenerate,"
    "GithubCard,GetIPInfo,QRCodeInspector,CollectTheSun,Menu"
)


def _enabled_names() -> list[str]:
    raw = os.getenv("BOT_ENABLED_MODULES", DEFAULT_MODULES)
    return [name.strip() for name in raw.split(",") if name.strip()]


def _load_handlers() -> list[tuple[str, Handler]]:
    handlers: list[tuple[str, Handler]] = []
    for name in _enabled_names():
        path = MODULE_PATHS.get(name)
        if not path:
            logging.warning("忽略未知功能模块: %s", name)
            continue
        try:
            module = importlib.import_module(path)
            handlers.append((name, getattr(module, "handle_events")))
        except Exception:
            logging.exception("功能模块加载失败: %s", name)
    logging.info("已加载功能模块: %s", ", ".join(name for name, _ in handlers))
    return handlers


HANDLERS = _load_handlers()


async def handle_message(websocket: Any, message: str | bytes | dict[str, Any]) -> None:
    try:
        msg = json.loads(message) if isinstance(message, (str, bytes)) else message
        if not isinstance(msg, dict):
            raise ValueError("事件必须是 JSON 对象")
    except Exception as exc:
        logging.error("解析机器人事件失败: %s", exc)
        return

    with message_audit_context(msg):
        for name, handler in HANDLERS:
            try:
                await handler(websocket, msg)
            except Exception:
                logging.exception("功能模块处理事件失败: %s", name)
