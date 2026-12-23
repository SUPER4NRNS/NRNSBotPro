from __future__ import annotations

import asyncio
import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from .client import OfficialAPI, OfficialAPIError
from .codec import iter_text_chunks, join_request_comment, parse_outgoing
from .store import AdapterStore


class OfficialOneBotSocket:
    """Accept legacy OneBot action JSON and emit OneBot-style API responses."""

    def __init__(self, api: OfficialAPI, store: AdapterStore, self_id: str):
        self.api = api
        self.store = store
        self.self_id = self_id
        self.responses: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._send_lock = asyncio.Lock()
        self._event_context: ContextVar[dict[str, Any] | None] = ContextVar(
            "official_event_context", default=None
        )

    @contextmanager
    def event_scope(self, event_id: str, message: dict[str, Any]):
        """绑定触发事件，确保并发处理时回复不会串到其他消息。"""
        chat_type = "group" if message.get("group_id") else "private"
        chat_key = "group_id" if chat_type == "group" else "user_id"
        context = {
            "event_id": event_id,
            "chat_type": chat_type,
            "chat_openid": self.store.openid(chat_type, str(message[chat_key])),
            "message_id": message.get("message_id"),
        }
        token = self._event_context.set(context)
        try:
            yield
        finally:
            self._event_context.reset(token)

    async def request(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        """供迁移后的 API 包装器直接等待真实结果。"""
        async with self._send_lock:
            return await self._execute(action, params)

    async def send(self, raw: str | bytes) -> None:
        request: dict[str, Any] = {}
        try:
            request = json.loads(raw)
            action = str(request["action"])
            params = request.get("params") or {}
            async with self._send_lock:
                data = await self._execute(action, params)
            response = {"status": "ok", "retcode": 0, "data": data, "echo": request.get("echo")}
        except Exception as exc:
            action = request.get("action", "unknown") if isinstance(request, dict) else "unknown"
            logging.warning("官方适配器不支持或执行失败 action=%s: %s", action, exc)
            response = {
                "status": "failed",
                "retcode": 1404 if not isinstance(exc, OfficialAPIError) else 1,
                "data": {},
                "message": str(exc),
                "echo": request.get("echo") if isinstance(request, dict) else None,
            }
        await self.responses.put(response)

    async def _execute(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "send_group_msg":
            return await self._send_message("group", str(params["group_id"]), params.get("message", ""))
        if action == "send_private_msg":
            return await self._send_message("private", str(params["user_id"]), params.get("message", ""))
        if action == "send_msg":
            message_type = params.get("message_type")
            if message_type == "group":
                return await self._send_message("group", str(params["group_id"]), params.get("message", ""))
            if message_type == "private":
                return await self._send_message("private", str(params["user_id"]), params.get("message", ""))
            raise ValueError(f"未知 message_type: {message_type}")
        if action == "delete_msg":
            return await self._recall(int(params["message_id"]))
        if action == "set_group_ban":
            group_openid = self.store.openid("group", str(params["group_id"]))
            member_openid = self.store.openid("user", str(params["user_id"]))
            await self.api.set_member_mute(
                group_openid, member_openid, int(params["duration"])
            )
            return {}
        if action == "set_group_kick":
            group_openid = self.store.openid("group", str(params["group_id"]))
            member_openid = self.store.openid("user", str(params["user_id"]))
            await self.api.remove_members(group_openid, [member_openid])
            return {}
        if action == "get_group_system_msg":
            return await self._get_group_system_msg(str(params["group_id"]))
        if action == "set_group_add_request":
            return await self._set_group_add_request(params)
        if action == "get_group_member_list":
            return await self._get_group_members(str(params["group_id"]))
        if action == "get_group_member_info":
            group_openid = self.store.openid("group", str(params["group_id"]))
            member_openid = self.store.openid("user", str(params["user_id"]))
            payload = await self.api.member_info(group_openid, member_openid)
            return {"data": self._member_compat(group_openid, payload)}
        if action == "get_group_info":
            group_openid = self.store.openid("group", str(params["group_id"]))
            payload = await self.api.group_info(group_openid)
            return {
                "group_id": self.store.compat_id("group", group_openid),
                "group_name": str(payload.get("group_name") or ""),
                "member_count": int(payload.get("group_member_num") or 0),
                "max_member_count": 0,
            }
        if action == "get_group_mute_status":
            group_openid = self.store.openid("group", str(params["group_id"]))
            return await self.api.mute_state(group_openid)
        if action == "get_stranger_info":
            user_openid = self.store.openid("user", str(params["user_id"]))
            payload = await self.api.user_info(user_openid)
            return {
                "user_id": self.store.compat_id("user", user_openid),
                "nickname": str(payload.get("username") or payload.get("nickname") or ""),
            }
        if action == "send_forward_msg":
            return await self._send_forward(str(params["group_id"]), params.get("message") or [])
        if action == "get_version_info":
            return {"app_name": "nrnsbot-official-adapter", "app_version": "2.0", "protocol_version": "v11"}
        if action == "get_login_info":
            return {"user_id": self.self_id, "nickname": "QQ 官方机器人"}
        if action == "get_status":
            return {"online": True, "good": True}
        if action == "can_send_image":
            return {"yes": True}
        if action == "can_send_record":
            return {"yes": True}
        raise NotImplementedError(f"官方机器人暂不支持 OneBot action: {action}")

    def _member_compat(self, group_openid: str, member: dict[str, Any]) -> dict[str, Any]:
        member_openid = str(member.get("member_openid") or "")
        joined_at = str(member.get("joined_at") or "")
        try:
            join_time = int(datetime.fromisoformat(joined_at.replace("Z", "+00:00")).timestamp())
        except ValueError:
            join_time = 0
        nickname = str(member.get("username") or "")
        return {
            "group_id": self.store.compat_id("group", group_openid),
            "user_id": self.store.compat_id("user", member_openid),
            "nickname": nickname,
            "card": str(member.get("member_nickname") or nickname),
            "role": str(member.get("member_role") or "member"),
            "join_time": join_time,
            "bot": bool(member.get("bot", False)),
        }

    async def _get_group_members(self, compat_group_id: str) -> dict[str, Any]:
        group_openid = self.store.openid("group", compat_group_id)
        members: list[dict[str, Any]] = []
        cursor = ""
        # 防止异常游标造成无限翻页；官方每页最多 30 人。
        for _ in range(100):
            payload = await self.api.list_members(group_openid, cursor)
            members.extend(
                self._member_compat(group_openid, member)
                for member in payload.get("members") or []
            )
            cursor = str(payload.get("next_cursor") or "")
            if not cursor:
                break
        else:
            raise OfficialAPIError("群成员分页超过 100 页，已中止读取")
        return {"data": members}

    async def _send_forward(self, compat_group_id: str, nodes: Any) -> dict[str, Any]:
        if not isinstance(nodes, list):
            raise ValueError("合并转发内容必须是节点数组")
        texts: list[str] = []
        for node in nodes:
            data = node.get("data", {}) if isinstance(node, dict) else {}
            content = data.get("content", node if isinstance(node, str) else "")
            if isinstance(content, list):
                parts = []
                for segment in content:
                    if not isinstance(segment, dict):
                        continue
                    kind = segment.get("type")
                    segment_data = segment.get("data") or {}
                    if kind == "text":
                        parts.append(str(segment_data.get("text") or ""))
                    elif kind in {"image", "record", "video", "file"}:
                        parts.append(f"[{kind} 附件请在原消息查看]")
                content = "".join(parts)
            text = str(content or "").strip()
            if text:
                texts.append(text)
        if not texts:
            raise ValueError("合并转发中没有可转换的文本")
        flattened = "[合并转发已转为纯文本]\n\n" + "\n\n——————\n\n".join(texts)
        return await self._send_message("group", compat_group_id, flattened)

    async def _get_group_system_msg(self, compat_group_id: str) -> dict[str, Any]:
        group_openid = self.store.openid("group", compat_group_id)
        payload = await self.api.list_join_requests(group_openid)
        compat_group_id = self.store.compat_id("group", group_openid)
        requests: list[dict[str, Any]] = []
        for item in payload.get("list") or []:
            join_request_id = str(item.get("join_request_id") or "")
            member_openid = str(item.get("member_openid") or "")
            if not join_request_id or not member_openid:
                continue
            self.store.register_join_request(join_request_id, group_openid, member_openid)
            inviter_openid = str(item.get("invited_by") or "")
            requests.append({
                "request_id": join_request_id,
                "requester_uin": self.store.compat_id("user", member_openid),
                "requester_nick": str(item.get("username") or ""),
                "group_id": compat_group_id,
                "group_name": "",
                "checked": False,
                "actor": self.store.compat_id("user", inviter_openid) if inviter_openid else "0",
                "comment": join_request_comment(item),
                "flag": join_request_id,
            })
        return {
            "InvitedRequest": [],
            "join_requests": requests,
            "next_cursor": str(payload.get("next_cursor") or ""),
        }

    async def _set_group_add_request(self, params: dict[str, Any]) -> dict[str, Any]:
        join_request_id = str(params["flag"])
        join_request = self.store.join_request(join_request_id)
        if not join_request:
            raise KeyError("未找到入群申请映射；请先接收申请事件或拉取申请列表")
        approve = params.get("approve")
        if not isinstance(approve, bool):
            raise ValueError("approve 必须是布尔值")
        add_to_blacklist = params.get("add_to_member_blacklist", False)
        if not isinstance(add_to_blacklist, bool):
            raise ValueError("add_to_member_blacklist 必须是布尔值")
        await self.api.approve_join_request(
            str(join_request["group_openid"]),
            str(join_request["member_openid"]),
            join_request_id,
            approve,
            str(params.get("reason") or ""),
            add_to_blacklist,
        )
        return {}

    async def _send_message(self, chat_type: str, compat_chat_id: str, message: Any) -> dict[str, Any]:
        kind = "group" if chat_type == "group" else "user"
        openid = self.store.openid(kind, compat_chat_id)
        parsed = parse_outgoing(message)
        reply_message = None
        if parsed.reply_compat_id is not None:
            reply_message = self.store.message(parsed.reply_compat_id)
            if not reply_message:
                raise ValueError(f"找不到引用消息映射: {parsed.reply_compat_id}")
        event = self._event_context.get()
        if (
            reply_message is None
            and event
            and event.get("chat_type") == chat_type
            and event.get("chat_openid") == openid
            and event.get("message_id") is not None
        ):
            reply_message = self.store.message(event["message_id"])
        # 定时任务等无触发事件的消息只能复用仍在有效期内的最近消息。
        if reply_message is None and event is None:
            reply_message = self.store.latest_incoming(chat_type, openid)

        sent_ids: list[int] = []
        operations: list[tuple[str, Any]] = [("text", chunk) for chunk in iter_text_chunks(parsed.text_parts)]
        operations.extend(("media", media) for media in parsed.media)
        if not operations:
            raise ValueError("消息经过转换后为空，未发送")
        for operation, value in operations:
            reply = self._reply_fields(reply_message)
            if (
                reply is None
                and event
                and event.get("chat_type") == chat_type
                and event.get("chat_openid") == openid
            ):
                reply = {"event_id": str(event["event_id"])}
            if operation == "text":
                result = await self.api.send_text(chat_type, openid, value, reply)
            else:
                file_info = await self.api.upload_media(chat_type, openid, value)
                result = await self.api.send_media(chat_type, openid, file_info, reply)
            official_id = result.get("id")
            if official_id:
                sent_ids.append(self.store.register_message(
                    str(official_id), chat_type, openid, outgoing=True
                ))
        return {"message_id": sent_ids[-1] if sent_ids else 0}

    def _reply_fields(self, message: dict[str, Any] | None) -> dict[str, Any] | None:
        if not message or message.get("outgoing"):
            return None
        official_id = str(message["official_id"])
        return {
            "msg_id": official_id,
            "msg_seq": self.store.next_reply_sequence(official_id),
        }

    async def _recall(self, compat_message_id: int) -> dict[str, Any]:
        message = self.store.message(compat_message_id)
        if not message:
            raise ValueError("找不到消息映射；只能撤回已接收或发送且仍有映射的消息")
        if not message.get("outgoing") and message.get("chat_type") != "group":
            raise ValueError("官方接口只能撤回群成员消息或机器人自己发送的单聊消息")
        await self.api.recall(
            str(message["chat_type"]), str(message["chat_openid"]), str(message["official_id"])
        )
        return {}
