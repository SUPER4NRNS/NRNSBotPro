from __future__ import annotations

import asyncio
import base64
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

from .config import OfficialSettings


class OfficialAPIError(RuntimeError):
    def __init__(self, message: str, code: int | str | None = None):
        super().__init__(message)
        self.code = code


class AccessTokenProvider:
    def __init__(self, session: aiohttp.ClientSession, settings: OfficialSettings):
        self.session = session
        self.settings = settings
        self._token = ""
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def get(self, force_refresh: bool = False) -> str:
        async with self._lock:
            if not force_refresh and self._token and time.monotonic() < self._expires_at:
                return self._token
            try:
                async with self.session.post(
                    f"{self.settings.api_base}/app/getAppAccessToken",
                    json={"appId": self.settings.app_id, "clientSecret": self.settings.app_secret},
                ) as response:
                    payload = await response.json(content_type=None)
                    if response.status != 200:
                        raise OfficialAPIError(f"获取 AccessToken HTTP {response.status}", response.status)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                raise OfficialAPIError(f"获取 AccessToken 网络错误: {exc}") from exc
            token = payload.get("access_token")
            if not token:
                raise OfficialAPIError(
                    f"获取 AccessToken 失败: {payload.get('message', '未知错误')}",
                    payload.get("code"),
                )
            expires_in = int(payload.get("expires_in", 7200))
            self._token = str(token)
            self._expires_at = time.monotonic() + max(60, expires_in - 120)
            return self._token


class OfficialAPI:
    def __init__(self, session: aiohttp.ClientSession, settings: OfficialSettings):
        self.session = session
        self.settings = settings
        self.tokens = AccessTokenProvider(session, settings)

    async def request(self, method: str, path: str, *, json_body: dict[str, Any] | None = None,
                      retry_auth: bool = True) -> dict[str, Any]:
        token = await self.tokens.get()
        headers = {"Authorization": f"QQBot {token}"}
        try:
            async with self.session.request(
                method,
                f"{self.settings.api_base}{path}",
                json=json_body,
                headers=headers,
            ) as response:
                raw_body = await response.text()
                payload = json.loads(raw_body) if raw_body else {}
                if response.status == 401 and retry_auth:
                    await self.tokens.get(force_refresh=True)
                    return await self.request(method, path, json_body=json_body, retry_auth=False)
                if response.status >= 400:
                    raise OfficialAPIError(
                        f"QQ OpenAPI HTTP {response.status}: {payload.get('message', '')}".rstrip(),
                        payload.get("code", response.status),
                    )
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise OfficialAPIError(f"QQ OpenAPI 网络错误: {exc}") from exc
        if isinstance(payload, dict) and payload.get("code") not in (None, 0):
            raise OfficialAPIError(
                f"QQ OpenAPI 错误: {payload.get('message', payload['code'])}",
                payload.get("code"),
            )
        return payload if isinstance(payload, dict) else {}

    async def gateway(self) -> str:
        payload = await self.request("GET", "/gateway/bot")
        url = payload.get("url")
        if not url:
            raise OfficialAPIError("获取 WebSocket 网关地址失败")
        return str(url)

    async def send_text(self, chat_type: str, openid: str, content: str,
                        reply: dict[str, Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"msg_type": 0, "content": content}
        if reply:
            body.update(reply)
        return await self.request("POST", self._messages_path(chat_type, openid), json_body=body)

    async def upload_media(self, chat_type: str, openid: str, media: dict[str, Any]) -> str:
        kind = media["kind"]
        file_type = {"image": 1, "video": 2, "record": 3, "file": 4}[kind]
        source = str(media["source"])
        body: dict[str, Any] = {"file_type": file_type, "srv_send_msg": False}
        if source.startswith(("https://", "http://")):
            body["url"] = source
        else:
            path = Path(source[7:] if source.startswith("file://") else source).expanduser().resolve()
            if not path.is_file():
                raise OfficialAPIError(f"待发送文件不存在: {path}")
            if path.stat().st_size > 5 * 1024 * 1024:
                raise OfficialAPIError("本地文件超过 5 MB，需改用公网 URL 或实现分片上传")
            body["file_name"] = str(media.get("name") or path.name)
            body["file_data"] = base64.b64encode(path.read_bytes()).decode("ascii")
        path = f"/v2/{'groups' if chat_type == 'group' else 'users'}/{openid}/files"
        payload = await self.request("POST", path, json_body=body)
        file_info = payload.get("file_info")
        if not file_info:
            raise OfficialAPIError("富媒体上传成功响应中缺少 file_info")
        return str(file_info)

    async def send_media(self, chat_type: str, openid: str, file_info: str,
                         reply: dict[str, Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"msg_type": 7, "media": {"file_info": file_info}}
        if reply:
            body.update(reply)
        return await self.request("POST", self._messages_path(chat_type, openid), json_body=body)

    async def recall(self, chat_type: str, openid: str, official_message_id: str) -> None:
        await self.request(
            "DELETE", f"{self._messages_path(chat_type, openid)}/{official_message_id}"
        )

    async def set_member_mute(self, group_openid: str, member_openid: str,
                              duration: int) -> None:
        duration = int(duration)
        if not 0 <= duration <= 30 * 86400:
            raise ValueError("禁言时长必须在 0 到 2592000 秒之间")
        member: dict[str, str] = {"member_openid": member_openid}
        if duration == 0:
            member.update({"op": "del", "mute_expire_at": ""})
        else:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=duration)
            member.update({
                "op": "add",
                "mute_expire_at": expires_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
            })
        await self.request(
            "POST",
            f"/v2/groups/{group_openid}/restrict_chat_setting",
            json_body={"members": [member]},
        )

    async def remove_members(self, group_openid: str, member_openids: list[str]) -> None:
        if not 1 <= len(member_openids) <= 20:
            raise ValueError("单次移除成员数量必须在 1 到 20 之间")
        await self.request(
            "POST",
            f"/v2/groups/{group_openid}/batch_remove_members",
            json_body={"member_openids": member_openids},
        )

    async def group_info(self, group_openid: str) -> dict[str, Any]:
        return await self.request("GET", f"/v2/groups/{group_openid}/info")

    async def group_bot_state(self, group_openid: str) -> dict[str, Any]:
        return await self.request("GET", f"/v2/groups/{group_openid}/bot_state")

    async def mute_state(self, group_openid: str) -> dict[str, Any]:
        return await self.request(
            "GET", f"/v2/groups/{group_openid}/restrict_chat_setting"
        )

    async def list_members(self, group_openid: str, cursor: str = "") -> dict[str, Any]:
        query = urlencode({"cursor": cursor})
        return await self.request(
            "GET", f"/v2/groups/{group_openid}/members?{query}"
        )

    async def member_info(self, group_openid: str, member_openid: str) -> dict[str, Any]:
        return await self.request(
            "GET", f"/v2/groups/{group_openid}/members/{member_openid}"
        )

    async def user_info(self, user_openid: str) -> dict[str, Any]:
        return await self.request("GET", f"/v2/users/{user_openid}/info")

    async def list_join_requests(self, group_openid: str, cursor: str = "",
                                 limit: int = 50) -> dict[str, Any]:
        if not 1 <= limit <= 50:
            raise ValueError("入群申请单页数量必须在 1 到 50 之间")
        query = urlencode({"cursor": cursor, "limit": limit})
        return await self.request(
            "GET", f"/v2/groups/{group_openid}/join_request_list?{query}"
        )

    async def approve_join_request(self, group_openid: str, member_openid: str,
                                   join_request_id: str, approve: bool, reason: str = "",
                                   add_to_blacklist: bool = False) -> None:
        body: dict[str, Any] = {
            "op": "approve" if approve else "decline",
            "join_request_id": join_request_id,
        }
        if not approve:
            body["reject_reason"] = reason
            body["add_to_member_blacklist"] = add_to_blacklist
        await self.request(
            "POST",
            f"/v2/groups/{group_openid}/approval_join_request/{member_openid}",
            json_body=body,
        )

    @staticmethod
    def _messages_path(chat_type: str, openid: str) -> str:
        if chat_type == "group":
            return f"/v2/groups/{openid}/messages"
        if chat_type == "private":
            return f"/v2/users/{openid}/messages"
        raise ValueError(f"未知会话类型: {chat_type}")
