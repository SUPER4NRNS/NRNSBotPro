import logging
import sys
import os
import asyncio
import re
import socket


sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.api import *
from app.scripts.Tools.api import *


def is_valid_address(address):
    # 检查是否为合法的IP地址
    try:
        socket.inet_aton(address)
        return True
    except socket.error:
        pass

    # 检查是否为合法的域名
    domain_regex = re.compile(
        r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.[A-Za-z]{2,6})+$"
    )
    if domain_regex.match(address):
        return True

    return False


async def process_delivery_info(websocket, msg, delivery_number, carrier=None):
    try:
        delivery_info_json = await fetch_delivery_info(delivery_number, carrier)
        if delivery_info_json.get("error"):
            await send_group_msg(
                websocket,
                msg.get("group_id"),
                f"快递查询失败: {delivery_info_json.get('error')}",
            )
            return
        result = delivery_info_json.get("result") or {}
        delivery_info = result.get("info") or []
        if not delivery_info:
            await send_group_msg(websocket, msg.get("group_id"), "未查询到物流轨迹。")
            return
        latest = delivery_info[0]
        await send_group_msg(
            websocket,
            msg.get("group_id"),
            f"快递状态: {result.get('status', '状态未知')}\n"
            f"最后更新时间: {latest.get('time', '未知')}\n"
            f"最后更新内容: {latest.get('context', '未知')}",
        )
    except Exception as e:
        logging.error(f"处理快递信息时发生错误: {e}")
        await send_group_msg(websocket, msg.get("group_id"), "快递查询暂时失败，请稍后重试。")


async def process_ip_info(websocket, msg, ip):
    try:
        ip_info_json = await fetch_ip_info(ip)
        disp = ip_info_json.get("result", {}).get("disp")
        if disp:
            await send_group_msg(websocket, msg.get("group_id"), f"IP地址信息:\n{disp}")
        else:
            await send_group_msg(
                websocket, msg.get("group_id"),
                f"IP地址查询失败：{ip_info_json.get('error', '未知错误')}",
            )
    except Exception as e:
        logging.error(f"处理IP信息时发生错误: {e}")
        await send_group_msg(websocket, msg.get("group_id"), "IP地址查询暂时失败，请稍后重试。")


async def handle_group_message(websocket, msg):
    try:
        if msg.get("raw_message").startswith("查快递 "):
            logging.info(f"收到查快递消息: {msg.get('raw_message')}")
            parts = msg.get("raw_message").split()
            if len(parts) == 2:
                await process_delivery_info(websocket, msg, parts[1])
            elif len(parts) == 3:
                await process_delivery_info(websocket, msg, parts[2], parts[1].lower())
            else:
                await send_group_msg(
                    websocket, msg.get("group_id"),
                    "格式：查快递 单号；或查快递 公司代码 单号。",
                )
        elif msg.get("raw_message").startswith("查IP "):
            logging.info(f"收到查IP消息: {msg.get('raw_message')}")
            ip = msg.get("raw_message").split(" ")[1]
            await process_ip_info(websocket, msg, ip)  # 改为await

        elif msg.get("raw_message").startswith("ping "):
            logging.info(f"收到ping消息: {msg.get('raw_message')}")
            match = re.match(
                r"ping\s+([a-zA-Z0-9.-]+)", msg.get("raw_message")
            )  # 只允许字母、数字、点和破折号
            if match:
                address = match.group(1)

                # 验证地址是否为合法的IP或域名
                if not is_valid_address(address):
                    await send_group_msg(
                        websocket,
                        msg.get("group_id"),
                        f"[CQ:reply,id={msg.get('message_id')}]无效的地址: {address}",
                    )
                    return

                progress = await send_group_msg(
                    websocket,
                    msg.get("group_id"),
                    f"[CQ:reply,id={msg.get('message_id')}]正在ping {address}...",
                )

                delmsg_id = progress.get("message_id") if isinstance(progress, dict) else None
                result = await ping_test(address)

                if result.get("error"):
                    await send_group_msg(
                        websocket,
                        msg.get("group_id"),
                        f"[CQ:reply,id={msg.get('message_id')}]ping {address} 失败:\n{result.get('error')}",
                    )
                    if delmsg_id is not None:
                        await delete_msg(websocket, delmsg_id)
                else:
                    await send_group_msg(
                        websocket,
                        msg.get("group_id"),
                        f"[CQ:reply,id={msg.get('message_id')}]ping {address} 结果:\n{result.get('result')}",
                    )
                    if delmsg_id is not None:
                        await delete_msg(websocket, delmsg_id)
            else:
                logging.error("未匹配到地址，请检查格式")

    except Exception as e:
        logging.error(f"处理API消息时发生错误: {e}")


async def handle_private_message(websocket, msg):
    pass



# 统一事件处理入口
async def handle_events(websocket, msg):
    """统一事件处理入口"""
    post_type = msg.get("post_type", "response")  # 添加默认值
    try:

        # 处理消息事件
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await handle_group_message(websocket, msg)
            elif message_type == "private":
                await handle_private_message(websocket, msg)



    except Exception as e:
        error_type = {
            "message": "消息",
            "notice": "通知",
            "request": "请求",
            "meta_event": "元事件",
        }.get(post_type, "未知")

        logging.error(f"处理Tools{error_type}事件失败: {e}")

        # 发送错误提示
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await send_group_msg(
                    websocket,
                    msg.get("group_id"),
                    f"处理Tools{error_type}事件失败，错误信息：{str(e)}",
                )
            elif message_type == "private":
                await send_private_msg(
                    websocket,
                    msg.get("user_id"),
                    f"处理Tools{error_type}事件失败，错误信息：{str(e)}",
                )
