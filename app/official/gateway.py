from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Awaitable, Callable

import aiohttp
import websockets

from .client import OfficialAPI
from .codec import official_to_onebot
from .config import OfficialSettings
from .socket import OfficialOneBotSocket
from .store import AdapterStore

Handler = Callable[[OfficialOneBotSocket, dict[str, Any]], Awaitable[None]]


class GatewayReconnect(RuntimeError):
    pass


class GatewayFatal(RuntimeError):
    pass


async def _dispatch_event(handler: Handler, socket: OfficialOneBotSocket, store: AdapterStore,
                          payload: dict[str, Any], event_id: str, inflight: set[str]) -> None:
    try:
        if store.is_processed(event_id):
            return
        message = official_to_onebot(payload, store, socket.self_id)
        if message is not None:
            with socket.event_scope(event_id, message):
                await handler(socket, message)
        store.mark_processed(event_id)
    except Exception:
        logging.exception("处理官方 QQ 事件失败 event_id=%s", event_id)
    finally:
        inflight.discard(event_id)


async def _response_loop(handler: Handler, socket: OfficialOneBotSocket) -> None:
    while True:
        response = await socket.responses.get()
        try:
            await handler(socket, response)
        except Exception:
            logging.exception("分发 OneBot 兼容响应失败")


async def _heartbeat(websocket: Any, interval: float, store: AdapterStore) -> None:
    while True:
        await asyncio.sleep(interval)
        _, seq = store.gateway_state()
        await websocket.send(json.dumps({"op": 1, "d": seq or None}))


async def _gateway_session(api: OfficialAPI, socket: OfficialOneBotSocket, store: AdapterStore,
                           handler: Handler) -> None:
    gateway_url = await api.gateway()
    session_id, seq = store.gateway_state()
    token = await api.tokens.get()
    timeout = api.settings.request_timeout
    async with websockets.connect(
        gateway_url,
        ping_interval=None,
        open_timeout=timeout,
        close_timeout=10,
        max_size=16 * 1024 * 1024,
    ) as websocket:
        if session_id:
            await websocket.send(json.dumps({
                "op": 6,
                "d": {"token": f"QQBot {token}", "session_id": session_id, "seq": seq},
            }))
            logging.info("正在恢复 QQ 官方机器人会话 seq=%s", seq)
        else:
            await websocket.send(json.dumps({
                "op": 2,
                "d": {
                    "token": f"QQBot {token}",
                    "intents": api.settings.intents,
                    "shard": [0, 1],
                    "properties": {"$os": "linux", "$browser": "nrnsbot", "$device": "nrnsbot"},
                },
            }))
            logging.info("正在登录 QQ 官方机器人网关")

        heartbeat_task: asyncio.Task[None] | None = None
        pending: set[asyncio.Task[None]] = set()
        inflight: set[str] = set()
        semaphore = asyncio.Semaphore(10)

        async def schedule(payload: dict[str, Any], event_id: str) -> None:
            if event_id in inflight or store.is_processed(event_id):
                return
            inflight.add(event_id)

            async def run() -> None:
                async with semaphore:
                    await _dispatch_event(handler, socket, store, payload, event_id, inflight)

            task = asyncio.create_task(run())
            pending.add(task)
            task.add_done_callback(pending.discard)

        try:
            async for raw in websocket:
                payload = json.loads(raw)
                op = payload.get("op")
                if op == 10:
                    interval = float((payload.get("d") or {}).get("heartbeat_interval", 45000)) / 1000
                    if heartbeat_task:
                        heartbeat_task.cancel()
                    heartbeat_task = asyncio.create_task(_heartbeat(websocket, interval, store))
                elif op == 0:
                    event_type = payload.get("t", "")
                    seq = int(payload.get("s") or seq)
                    store.save_gateway_state(session_id, seq)
                    if event_type == "READY":
                        data = payload.get("d") or {}
                        session_id = str(data.get("session_id") or "")
                        user = data.get("user") or {}
                        socket.self_id = str(user.get("id") or socket.self_id)
                        store.save_gateway_state(session_id, seq)
                        logging.info("QQ 官方机器人已连接 session=%s", bool(session_id))
                        continue
                    if event_type == "RESUMED":
                        logging.info("QQ 官方机器人会话恢复完成")
                        continue
                    event_id = str(payload.get("id") or f"{event_type}:{(payload.get('d') or {}).get('id', seq)}")
                    await schedule(payload, event_id)
                elif op == 7:
                    raise GatewayReconnect("服务端要求重新连接")
                elif op == 9:
                    store.clear_session()
                    raise GatewayReconnect("会话无效，已清除恢复状态")
                elif op == 11:
                    continue
        except websockets.ConnectionClosedError as exc:
            if exc.code in {4006, 4007}:
                store.clear_session()
            if exc.code in {4013, 4014, 4914, 4915}:
                raise GatewayFatal(f"QQ 网关闭合 code={exc.code}，请检查权限或机器人状态") from exc
            raise
        finally:
            if heartbeat_task:
                heartbeat_task.cancel()
            for task in pending:
                task.cancel()


async def _plugin_scheduler(socket: OfficialOneBotSocket) -> None:
    """官方网关没有 OneBot 心跳，独立维持原有每分钟公告监控。"""
    from app.scripts.QFNUTracker.main import start_qfnu_tracker

    while True:
        try:
            await start_qfnu_tracker(socket)
        except Exception:
            logging.exception("QFNU 公告监控本轮执行失败")
        await asyncio.sleep(60)


async def run_official_bot(handler: Handler) -> None:
    settings = OfficialSettings.from_env()
    store = AdapterStore(settings.data_dir, settings.group_aliases, settings.user_aliases)
    timeout = aiohttp.ClientTimeout(total=settings.request_timeout)
    backoff = 1
    async with aiohttp.ClientSession(timeout=timeout) as session:
        api = OfficialAPI(session, settings)
        socket = OfficialOneBotSocket(api, store, settings.app_id)
        response_task = asyncio.create_task(_response_loop(handler, socket))
        enabled = {item.strip() for item in os.getenv("BOT_ENABLED_MODULES", "").split(",")}
        scheduler_task = (
            asyncio.create_task(_plugin_scheduler(socket)) if "QFNUTracker" in enabled else None
        )
        try:
            while True:
                try:
                    await _gateway_session(api, socket, store, handler)
                    backoff = 1
                except GatewayFatal:
                    raise
                except (GatewayReconnect, websockets.ConnectionClosed, aiohttp.ClientError,
                        asyncio.TimeoutError, OSError, json.JSONDecodeError) as exc:
                    logging.error("QQ 官方网关连接中断: %s；%s 秒后重试", exc, backoff)
                except Exception:
                    logging.exception("QQ 官方网关发生未预期错误；%s 秒后重试", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
        finally:
            response_task.cancel()
            if scheduler_task:
                scheduler_task.cancel()
