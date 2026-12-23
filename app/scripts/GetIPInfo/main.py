# script/GetIPInfo/main.py

import logging
import os
import re
import sys

sys.path.append(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from app.api import send_group_msg
from app.scripts.Tools.api import fetch_ip_info
from app.switch import load_switch, save_switch

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "GetIPInfo",
)


def load_function_status(group_id):
    return load_switch(group_id, "GetIPInfo")


def save_function_status(group_id, status):
    save_switch(group_id, "GetIPInfo", status)


async def handle_GetIPInfo_group_message(websocket, msg):
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        raw_message = str(msg.get("raw_message", ""))
        message_id = str(msg.get("message_id", ""))
        match = re.fullmatch(r"(?i:ip)\s*([\w.-]+)", raw_message.strip())
        if not match:
            return
        result = await fetch_ip_info(match.group(1))
        if result.get("error"):
            content = f"IP 查询失败：{result['error']}"
        else:
            content = result["result"]["disp"]
        await send_group_msg(
            websocket,
            msg.get("group_id"),
            f"[CQ:reply,id={message_id}]{content}",
        )
    except Exception as exc:
        logging.error("处理GetIPInfo群消息失败: %s", exc)
        await send_group_msg(
            websocket,
            msg.get("group_id"),
            "IP 查询暂时失败，请稍后重试。",
        )


async def handle_events(websocket, msg):
    post_type = msg.get("post_type", "response")
    try:
        if msg.get("status") == "ok" or post_type != "message":
            return
        if msg.get("message_type") != "group":
            return
        raw_message = msg.get("raw_message", "")
        if raw_message.lower().startswith("ip"):
            await handle_GetIPInfo_group_message(websocket, msg)
    except Exception as exc:
        logging.error("处理GetIPInfo消息事件失败: %s", exc)
