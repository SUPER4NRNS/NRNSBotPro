from __future__ import annotations

import html
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from .store import AdapterStore

CQ_PATTERN = re.compile(r"\[CQ:([A-Za-z0-9_-]+)((?:,[^\]]*)*)\]")
LEADING_MENTION_PATTERN = re.compile(r"^(?:<@[^<>\s]+>|@[^\s<]+)\s*")
INLINE_MENTION_PATTERN = re.compile(r"<@([^<>\s]+)>")
SUPPORTED_MESSAGE_EVENTS = {"GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE", "C2C_MESSAGE_CREATE"}


class UnsupportedMessage(ValueError):
    pass


@dataclass
class OutgoingMessage:
    text_parts: list[str] = field(default_factory=list)
    media: list[dict[str, Any]] = field(default_factory=list)
    reply_compat_id: int | None = None


def _timestamp(value: str | None) -> int:
    if not value:
        return int(time.time())
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return int(time.time())


def _message_scene_value(data: dict[str, Any], name: str) -> str:
    scene = data.get("message_scene") or {}
    for item in scene.get("ext") or []:
        prefix = f"{name}="
        if isinstance(item, str) and item.startswith(prefix):
            return item[len(prefix):].strip()
    return ""


def _attachment_segment(attachment: dict[str, Any]) -> dict[str, Any]:
    content_type = str(attachment.get("content_type", ""))
    url = str(attachment.get("url", ""))
    if content_type.startswith("image/"):
        kind = "image"
    elif content_type.startswith("audio/"):
        kind = "record"
    elif content_type.startswith("video/"):
        kind = "video"
    else:
        kind = "file"
    return {"type": kind, "data": {**attachment, "file": url, "url": url}}


def join_request_comment(data: dict[str, Any]) -> str:
    verify_info = data.get("verify_info") or {}
    parts: list[str] = []
    message = str(verify_info.get("verify_message") or "").strip()
    if message:
        parts.append(message)
    for item in verify_info.get("review_qa_list") or []:
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        if question or answer:
            parts.append(f"问：{question}\n答：{answer}")
    return "\n".join(parts)


def _join_request_to_onebot(data: dict[str, Any], store: AdapterStore,
                            self_id: str) -> dict[str, Any] | None:
    if data.get("auto_approved"):
        return None
    join_request_id = str(data.get("join_request_id") or "")
    group_openid = str(data.get("group_openid") or "")
    member_openid = str(data.get("member_openid") or "")
    if not join_request_id or not group_openid or not member_openid:
        return None
    created_at = _timestamp(data.get("apply_at"))
    store.register_join_request(join_request_id, group_openid, member_openid, created_at)
    return {
        "time": created_at,
        "self_id": self_id,
        "post_type": "request",
        "request_type": "group",
        "sub_type": "invite" if data.get("apply_source") == "invited" else "add",
        "group_id": store.compat_id("group", group_openid),
        "user_id": store.compat_id("user", member_openid),
        "comment": join_request_comment(data),
        "flag": join_request_id,
    }


def _message_content_segments(content: str, mentions: list[dict[str, Any]],
                              store: AdapterStore) -> tuple[list[dict[str, Any]], str]:
    # Current QQ group events embed <@member_openid>. Some clients may instead
    # leave a display mention, so normalize that form only when no OpenID marker exists.
    if not INLINE_MENTION_PATTERN.search(content):
        for mention in mentions:
            member_openid = str(mention.get("member_openid") or "")
            if not member_openid or mention.get("scope") == "all":
                continue
            for display in {str(mention.get("member_nickname") or ""),
                            str(mention.get("username") or "")} - {""}:
                content = content.replace(f"@{display}", f"<@{member_openid}>")

    segments: list[dict[str, Any]] = []
    raw_parts: list[str] = []
    cursor = 0
    for match in INLINE_MENTION_PATTERN.finditer(content):
        member_openid = match.group(1)
        compat_user_id = store.compat_id("user", member_openid)
        before = content[cursor:match.start()]
        if before:
            segments.append({"type": "text", "data": {"text": before}})
        segments.append({"type": "at", "data": {"qq": compat_user_id}})
        raw_parts.extend((before, f"[CQ:at,qq={compat_user_id}]"))
        cursor = match.end()
    remaining = content[cursor:]
    if remaining:
        segments.append({"type": "text", "data": {"text": remaining}})
    raw_parts.append(remaining)
    return segments, "".join(raw_parts)


def _group_member_to_onebot(event_type: str, data: dict[str, Any],
                            store: AdapterStore, self_id: str) -> dict[str, Any] | None:
    group_openid = str(data.get("group_openid") or "")
    member_openid = str(data.get("member_openid") or "")
    if not group_openid or not member_openid:
        return None
    timestamp = data.get("timestamp")
    try:
        created_at = int(timestamp)
    except (TypeError, ValueError):
        created_at = int(time.time())
    is_increase = event_type == "GROUP_MEMBER_ADD"
    return {
        "time": created_at,
        "self_id": self_id,
        "post_type": "notice",
        "notice_type": "group_increase" if is_increase else "group_decrease",
        # 官方成员事件不提供邀请人，也不区分主动退群和被移出。
        "sub_type": "approve" if is_increase else "leave",
        "group_id": store.compat_id("group", group_openid),
        "user_id": store.compat_id("user", member_openid),
        "operator_id": "",
    }


def official_to_onebot(payload: dict[str, Any], store: AdapterStore, self_id: str) -> dict[str, Any] | None:
    event_type = payload.get("t")
    data = payload.get("d") or {}
    if event_type == "GROUP_JOIN_REQUEST":
        return _join_request_to_onebot(data, store, self_id)
    if event_type in {"GROUP_MEMBER_ADD", "GROUP_MEMBER_REMOVE"}:
        return _group_member_to_onebot(event_type, data, store, self_id)
    if event_type not in SUPPORTED_MESSAGE_EVENTS:
        return None
    official_message_id = str(data.get("id", ""))
    if not official_message_id:
        return None
    is_group = event_type.startswith("GROUP_")
    chat_openid = str(data.get("group_openid", "")) if is_group else ""
    author = data.get("author") or {}
    author_openid = str(author.get("member_openid" if is_group else "user_openid", ""))
    if not is_group:
        chat_openid = author_openid
    if not chat_openid or not author_openid:
        return None

    self_member_id = None
    self_member_openid = None
    if is_group:
        bot_mention = next(
            (
                mention for mention in data.get("mentions") or []
                if mention.get("is_you") and mention.get("member_openid")
            ),
            None,
        )
        if bot_mention:
            self_member_openid = str(bot_mention["member_openid"])
            self_member_id = store.compat_id("user", self_member_openid)

    created_at = _timestamp(data.get("timestamp"))
    compat_message_id = store.register_message(
        official_message_id,
        "group" if is_group else "private",
        chat_openid,
        author_openid,
        created_at=created_at,
        msg_idx=_message_scene_value(data, "msg_idx") or None,
    )
    compat_user_id = store.compat_id("user", author_openid)
    content = str(data.get("content") or "")
    if is_group:
        # Depending on receive scope, QQ includes either a display mention or an OpenID mention.
        while mention := LEADING_MENTION_PATTERN.match(content):
            content = content[mention.end():]
        content = content.strip()
    segments, raw_content = _message_content_segments(
        content, data.get("mentions") or [], store
    )
    reference = data.get("message_reference") or {}
    referenced_official_id = str(reference.get("message_id") or "")
    reply_compat_id = None
    if referenced_official_id:
        reply_compat_id = store.register_message(
            referenced_official_id, "group" if is_group else "private", chat_openid
        )
    else:
        # 新版 QQ 群事件通过 ref_msg_idx 指向原消息，不再保证提供 message_reference。
        referenced_msg_idx = _message_scene_value(data, "ref_msg_idx")
        if not referenced_msg_idx and data.get("message_type") == 103:
            referenced_msg_idx = str(
                (data.get("msg_elements") or [{}])[0].get("msg_idx") or ""
            )
        if referenced_msg_idx:
            referenced = store.message_by_msg_idx(referenced_msg_idx)
            if referenced:
                reply_compat_id = int(referenced["compat_id"])
            else:
                logging.warning("引用消息索引尚未接收，无法建立撤回映射: %s", referenced_msg_idx)
    if reply_compat_id is not None:
        segments.insert(0, {"type": "reply", "data": {"id": reply_compat_id}})
    for attachment in data.get("attachments") or []:
        segments.append(_attachment_segment(attachment))
    # QQ group commands commonly arrive with platform-added leading whitespace.
    raw_message = (
        f"[CQ:reply,id={reply_compat_id}]" if reply_compat_id is not None else ""
    ) + raw_content.strip() + "".join(
        f"[CQ:{segment['type']},file={segment['data'].get('url', '')}]"
        for segment in segments if segment["type"] not in {"text", "at", "reply"}
    )
    logging.info("收到官方消息 event=%s raw=%r", event_type, raw_message[:300])
    sender = {
        "user_id": compat_user_id,
        "nickname": str(author.get("username") or ""),
        "card": str(author.get("member_nickname") or author.get("username") or ""),
        "role": str(author.get("member_role") or "member"),
        "bot": bool(author.get("bot", False)),
    }
    message = {
        "time": created_at,
        "self_id": self_id,
        "post_type": "message",
        "message_type": "group" if is_group else "private",
        "sub_type": "normal",
        "message_id": compat_message_id,
        "user_id": compat_user_id,
        "message": segments,
        "raw_message": raw_message,
        "font": 0,
        "sender": sender,
    }
    if is_group:
        message["group_id"] = store.compat_id("group", chat_openid)
    if self_member_id:
        # READY 的 user.id 与群内 member_openid 不同；is_you 才是当前机器人的群成员身份。
        message["self_member_id"] = self_member_id
        message["self_member_openid"] = self_member_openid
    return message


def _cq_arguments(raw: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in raw.lstrip(",").split(","):
        if "=" in item:
            key, value = item.split("=", 1)
            result[key] = html.unescape(value)
    return result


def _consume_segment(segment: dict[str, Any], output: OutgoingMessage) -> None:
    kind = segment.get("type")
    data = segment.get("data") or {}
    if kind == "text":
        output.text_parts.append(str(data.get("text", "")))
    elif kind in {"image", "record", "video", "file"}:
        source = str(data.get("file") or data.get("url") or "")
        if not source:
            raise UnsupportedMessage(f"{kind} 消息缺少文件地址")
        output.media.append({"kind": kind, "source": source, "name": data.get("filename")})
    elif kind == "reply":
        output.reply_compat_id = int(data.get("id"))
    elif kind in {"at", "face"}:
        # Official OpenID messages cannot reproduce OneBot QQ-number mentions/faces.
        return
    else:
        raise UnsupportedMessage(f"暂不支持转换 OneBot 消息段: {kind}")


def parse_outgoing(message: Any) -> OutgoingMessage:
    output = OutgoingMessage()
    if isinstance(message, dict):
        _consume_segment(message, output)
    elif isinstance(message, (list, tuple)):
        for segment in message:
            if not isinstance(segment, dict):
                raise UnsupportedMessage("消息段数组中包含非对象元素")
            _consume_segment(segment, output)
    else:
        text = str(message)
        cursor = 0
        for match in CQ_PATTERN.finditer(text):
            output.text_parts.append(text[cursor:match.start()])
            kind = match.group(1)
            _consume_segment({"type": kind, "data": _cq_arguments(match.group(2))}, output)
            cursor = match.end()
        output.text_parts.append(text[cursor:])
    output.text_parts = [html.unescape(part) for part in output.text_parts if part]
    return output


def iter_text_chunks(parts: Iterable[str], max_chars: int = 1500) -> Iterable[str]:
    """按官方消息长度安全分段，优先在换行处断开。"""
    text = "".join(parts)
    while text:
        if len(text) <= max_chars:
            yield text
            return
        split_at = text.rfind("\n", 0, max_chars + 1)
        if split_at < max_chars // 2:
            split_at = max_chars
        else:
            split_at += 1  # 保留换行，确保分段前后正文完全不变。
        yield text[:split_at]
        text = text[split_at:]
