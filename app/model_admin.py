from __future__ import annotations

import logging

from app.api import is_authorized, send_group_msg
from app.model_settings import (
    TARGETS,
    capability,
    default_model,
    model_catalog,
    settings_store,
    validate_effort,
)
from app.scripts.LLM02.fastgpt import profile_catalog


HELP = (
    "Kimi 模型管理（仅管理员）\n"
    "llm当前：查看本群 fufu / lulu 配置\n"
    "llm模型列表：列出可用模型、思考强度与 lulu 档案\n"
    "llm模型 fufu 模型名：切换 fufu\n"
    "llm模型 lulu 档案名：切换 lulu 的 FastGPT 应用档案\n"
    "llm思考 fufu low/high/max：设置 fufu 思考强度\n"
    "llm思考 lulu low/high/max：选择同模型的对应 FastGPT 档案\n"
    "llm模型重置 fufu/lulu：恢复默认\n"
    "default 或“默认”表示由模型／应用使用默认思考配置。"
)


def _effort_text(value: str, default: str = "") -> str:
    if value:
        return value
    return f"默认({default})" if default else "默认"


def _current_text(group_id: str) -> str:
    fufu = settings_store.get(group_id, "fufu")
    lulu = settings_store.get(group_id, "lulu")
    lulu_profile = profile_catalog.get(lulu["model"])
    fufu_cap = capability(fufu["model"])
    return (
        "本群 LLM 配置\n"
        f"fufu：{fufu['model']}\n"
        f"  思考强度：{_effort_text(fufu['reasoning_effort'], fufu_cap.default_effort)}\n"
        f"lulu：{lulu_profile.model_label}\n"
        f"  FastGPT 档案：{lulu_profile.name}\n"
        f"  思考强度：{_effort_text(lulu_profile.reasoning_effort)}\n"
        "说明：lulu 的实际模型由所选 FastGPT 应用配置决定。"
    )


async def _list_text() -> str:
    result = await model_catalog.list_models()
    lines = ["fufu 可用 Kimi 模型"]
    for model in result.models:
        cap = capability(model)
        efforts = " / ".join(cap.efforts) if cap.efforts else "仅模型默认"
        lines.append(f"{model}｜{cap.title}｜思考：{efforts}")
    if result.error:
        lines.append(f"提示：{result.error}")
    lines.append("lulu 可用 FastGPT 配置档案")
    for profile in profile_catalog.all():
        lines.append(
            f"{profile.name}｜模型：{profile.model_label}｜"
            f"思考：{_effort_text(profile.reasoning_effort)}"
        )
    return "\n".join(lines)


async def _reply(websocket, group_id: str, message_id: str, text: str) -> None:
    await send_group_msg(websocket, group_id, f"[CQ:reply,id={message_id}]{text}")


async def handle_model_admin(websocket, msg) -> bool:
    raw = str(msg.get("raw_message", "")).strip()
    if not raw.startswith("llm"):
        return False

    group_id = str(msg.get("group_id"))
    user_id = str(msg.get("user_id"))
    message_id = str(msg.get("message_id"))
    role = str(msg.get("sender", {}).get("role"))
    if not is_authorized(role, user_id):
        await _reply(websocket, group_id, message_id, "❌ 仅群主、管理员或超级管理员可修改模型配置。")
        return True

    try:
        if raw in {"llm", "llm帮助", "llm模型帮助"}:
            await _reply(websocket, group_id, message_id, HELP)
            return True
        if raw == "llm当前":
            await _reply(websocket, group_id, message_id, _current_text(group_id))
            return True
        if raw == "llm模型列表":
            await _reply(websocket, group_id, message_id, await _list_text())
            return True
        if raw.startswith("llm模型重置"):
            target = raw.removeprefix("llm模型重置").strip()
            if target not in TARGETS:
                raise ValueError("请使用 llm模型重置 fufu 或 llm模型重置 lulu")
            settings_store.reset(group_id, target)
            model = default_model(target)
            if target == "lulu":
                model = f"{model}（{profile_catalog.get(model).model_label}）"
            await _reply(websocket, group_id, message_id, f"✅ 已恢复 {target} 默认配置：{model}")
            return True
        if raw.startswith("llm模型 "):
            parts = raw.split(maxsplit=2)
            if len(parts) != 3 or parts[1] not in TARGETS:
                raise ValueError("格式：llm模型 fufu 模型名，或 llm模型 lulu 档案名")
            target, model = parts[1], parts[2].strip()
            if target == "fufu":
                result = await model_catalog.list_models()
                if model not in result.models:
                    raise ValueError(f"当前目录没有 {model}，请先发送 llm模型列表")
            else:
                profile_catalog.get(model)
            settings_store.set(
                group_id,
                target,
                model=model,
                reasoning_effort="",
                user_id=user_id,
            )
            note = "；思考强度已恢复模型默认" if target == "fufu" else "；新会话将与原档案隔离"
            await _reply(websocket, group_id, message_id, f"✅ 已将本群 {target} 切换为 {model}{note}。")
            return True
        if raw.startswith("llm思考 "):
            parts = raw.split(maxsplit=2)
            if len(parts) != 3 or parts[1] not in TARGETS:
                raise ValueError("格式：llm思考 fufu low/high/max")
            target, effort = parts[1], parts[2].strip().lower()
            current = settings_store.get(group_id, target)
            if target == "fufu":
                effort = validate_effort(current["model"], effort)
                model = current["model"]
            else:
                profile = profile_catalog.find_by_effort(current["model"], effort)
                model, effort = profile.name, ""
            settings_store.set(
                group_id,
                target,
                model=model,
                reasoning_effort=effort,
                user_id=user_id,
            )
            await _reply(websocket, group_id, message_id, "✅ 本群思考配置已更新。\n\n" + _current_text(group_id))
            return True
        await _reply(websocket, group_id, message_id, HELP)
        return True
    except ValueError as exc:
        await _reply(websocket, group_id, message_id, f"❌ {exc}")
        return True
    except Exception as exc:
        logging.error("模型管理命令失败：%s", type(exc).__name__)
        await _reply(websocket, group_id, message_id, "❌ 模型配置暂时不可用，请查看后台日志。")
        return True
