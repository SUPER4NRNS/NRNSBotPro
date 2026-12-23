import logging
import re
import os
import sys


sys.path.append(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)


from app.scripts.GroupManager.group_management import *


from app.api import *
from app.config import owner_id

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "GroupManager",
)


# 是否是群主
def is_group_owner(role):
    return role == "owner"


# 是否是管理员
def is_group_admin(role):
    return role == "admin"


# 是否是管理员或群主或root管理员
def is_authorized(role, user_id):
    is_admin = is_group_admin(role)
    is_owner = is_group_owner(role)
    return (is_admin or is_owner) or (user_id in owner_id)


# 群管系统菜单
async def GroupManager(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
GroupManager 群管理系统

ban@ 时间 禁言x秒，默认60秒
unban@ 解除禁言
banme 随机禁言自己随机秒
banmerank 查看当日禁言排行
banrandom 需要成员列表白名单，当前不可用
banall/unbanall 官方接口未开放，当前不可用
t@ 踢出指定用户
id@ / 查ID@ 查询成员内部 OpenID（仅管理员）
setdad@ / deldad@ 增删 banyou 爸爸保护对象（仅管理员）
dadlist 查看 banyou 爸爸保护名单（仅管理员）
del 撤回消息(需要回复要撤回的消息)
vc-on 开启视频监控
vc-off 关闭视频监控
wf-on 开启欢迎欢送
wf-off 关闭欢迎欢送
wf-set 设置欢迎词
"""
    )
    await send_group_msg(websocket, group_id, message)


async def handle_GroupManager_group_message(websocket, msg):
    try:
        user_id = str(msg["user_id"])
        group_id = str(msg["group_id"])
        raw_message = msg["raw_message"]
        # role = msg["sender"]["role"]
        role = str(msg.get("sender", {}).get("role", ""))
        message_id = str(msg["message_id"])
        # 官方群事件中优先使用 is_you 对应的 member_openid，兼容旧 NapCat self_id。
        self_id = str(msg.get("self_member_id") or msg.get("self_id", ""))

        is_admin = is_group_admin(role)  # 是否是群管理员
        is_owner = is_group_owner(role)  # 是否是群主
        is_authorized = (is_admin or is_owner) or (
            user_id in owner_id
        )  # 是否是群主或管理员或root管理员

        if raw_message == "groupmanager" or raw_message == "群管":
            await GroupManager(websocket, group_id, message_id)
        if is_authorized and (raw_message == "测试" or raw_message == "test"):
            logging.info("收到管理员的测试消息。")
            if raw_message == "测试":
                await send_group_msg(
                    websocket, group_id, f"[CQ:reply,id={message_id}]测试成功"
                )
            elif raw_message == "test":
                await send_group_msg(
                    websocket, group_id, f"[CQ:reply,id={message_id}]Test successful"
                )

        if re.match(r"^(?:id|查id)(?:\s|$|\[CQ:at,)", raw_message, re.IGNORECASE):
            if not is_authorized:
                await send_group_msg(
                    websocket, group_id,
                    f"[CQ:reply,id={message_id}]仅群主或管理员可以查询成员内部 ID。",
                )
                return
            target_openid = next(
                (item["data"]["qq"] for item in msg["message"] if item["type"] == "at"),
                None,
            )
            if not target_openid:
                await send_group_msg(
                    websocket, group_id,
                    f"[CQ:reply,id={message_id}]请使用 id@成员 或 查ID@成员。",
                )
                return
            await send_group_msg(
                websocket, group_id,
                f"[CQ:reply,id={message_id}]目标成员内部 ID（member_openid）：{target_openid}",
            )
            return

        if raw_message.lower() == "dadlist" or raw_message == "爸爸列表":
            if not is_authorized:
                await send_group_msg(
                    websocket, group_id,
                    f"[CQ:reply,id={message_id}]仅群主或管理员可以查看 banyou 爸爸保护名单。",
                )
                return
            dads = load_banyou_dads(group_id)
            content = "\n".join(dads) if dads else "本群尚未设置保护对象。"
            await send_group_msg(
                websocket, group_id,
                f"[CQ:reply,id={message_id}]本群 banyou 爸爸保护名单：\n{content}",
            )
            return

        dad_action = None
        if re.match(r"^(?:setdad|设置爸爸)(?:\s|$|\[CQ:at,)", raw_message, re.IGNORECASE):
            dad_action = "add"
        elif re.match(r"^(?:deldad|删除爸爸)(?:\s|$|\[CQ:at,)", raw_message, re.IGNORECASE):
            dad_action = "remove"
        if dad_action:
            if not is_authorized:
                await send_group_msg(
                    websocket, group_id,
                    f"[CQ:reply,id={message_id}]仅群主或管理员可以更改 banyou 爸爸保护名单。",
                )
                return
            target_openid = next(
                (item["data"]["qq"] for item in msg["message"] if item["type"] == "at"),
                None,
            )
            if not target_openid:
                await send_group_msg(
                    websocket, group_id,
                    f"[CQ:reply,id={message_id}]请通过 @成员 指定要更改的保护对象。",
                )
                return
            dads = load_banyou_dads(group_id)
            if dad_action == "add":
                if target_openid not in dads:
                    dads.append(target_openid)
                    save_banyou_dads(group_id, dads)
                result_text = "已将目标成员加入本群 banyou 爸爸保护名单。"
            else:
                if target_openid in dads:
                    dads.remove(target_openid)
                    save_banyou_dads(group_id, dads)
                    result_text = "已将目标成员移出本群 banyou 爸爸保护名单。"
                else:
                    result_text = "目标成员不在本群 banyou 爸爸保护名单中。"
            await send_group_msg(
                websocket, group_id, f"[CQ:reply,id={message_id}]{result_text}"
            )
            return

        if raw_message in {"banall", "unbanall"} and is_authorized:
            await send_group_msg(
                websocket, group_id,
                f"[CQ:reply,id={message_id}]QQ 官方机器人暂未开放全员禁言写接口，无法执行该命令。",
            )
            return

        if is_authorized and re.match(r"^t(?:\s|\[CQ:at,)", raw_message, re.IGNORECASE):
            kick_qq = None
            kick_qq = next(
                (item["data"]["qq"] for item in msg["message"] if item["type"] == "at"),
                None,
            )

            if kick_qq == self_id:
                await send_group_msg(
                    websocket, group_id, f"[CQ:reply,id={message_id}]踢我干什么！"
                )
                return

            if kick_qq:
                result = await set_group_kick(websocket, group_id, kick_qq)
                result_text = "已踢出" if result is not None else "踢出失败，请检查机器人权限"
                await send_group_msg(
                    websocket, group_id, f"[CQ:reply,id={message_id}]{result_text} {kick_qq}"
                )
        if re.match(r"(?:ban|禁言).*", raw_message):

            # 指定禁言一个人
            if re.match(r"banyou.*", raw_message):

                await ban_somebody(
                    websocket, user_id, group_id, msg["message"], self_id
                )
                return

            # 禁言自己
            if raw_message == "banme" or raw_message == "禁言我":
                await banme_random_time(websocket, group_id, user_id, message_id)
                return

            # 查看禁言排行
            if raw_message == "banmerank":
                await banme_rank(websocket, group_id, message_id)
                return

            # 随机禁言
            if (
                raw_message == "banrandom" or raw_message == "随机禁言"
            ) and is_authorized:
                await ban_random_user(websocket, group_id, msg["message"])
                return

            # 禁言指定用户
            if (
                re.match(r"ban.*", raw_message) or re.match(r"禁言.*", raw_message)
            ) and is_authorized:

                await ban_user(websocket, group_id, msg["message"], self_id, user_id)

        # 解禁
        if (
            re.match(r"unban.*", raw_message) or re.match(r"解禁.*", raw_message)
        ) and is_authorized:
            await unban_user(websocket, group_id, msg["message"])

        # 撤回消息
        if re.fullmatch(r"(?:\[CQ:reply,id=\d+\])?del", raw_message) and is_authorized:
            reply = next((item for item in msg["message"] if item.get("type") == "reply"), None)
            if not reply:
                await send_group_msg(websocket, group_id, "请回复要撤回的消息后再发送 del。")
                return
            result = await delete_msg(websocket, int(reply["data"]["id"]))
            if result is None:
                await send_group_msg(websocket, group_id, "撤回失败，请检查权限或消息是否仍可撤回。")

    except Exception as e:
        logging.error(f"处理群管理群消息时出错: {e}")


# 统一事件处理入口
async def handle_events(websocket, msg):
    """统一事件处理入口"""
    post_type = msg.get("post_type", "response")  # 添加默认值
    try:
        # 处理回调事件
        if msg.get("status") == "ok":
            ...

        post_type = msg.get("post_type")

        # 处理元事件
        if post_type == "meta_event":
            ...

        # 处理消息事件
        elif post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await handle_GroupManager_group_message(websocket, msg)
            elif message_type == "private":
                ...

        # 处理通知事件
        elif post_type == "notice":
            if msg.get("notice_type") == "group":
                ...

    except Exception as e:
        error_type = {
            "message": "消息",
            "notice": "通知",
            "request": "请求",
            "meta_event": "元事件",
        }.get(post_type, "未知")

        logging.error(f"处理GroupManager{error_type}事件失败: {e}")

        # 发送错误提示
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await send_group_msg(
                    websocket,
                    msg.get("group_id"),
                    f"处理GroupManager{error_type}事件失败，错误信息：{str(e)}",
                )
            elif message_type == "private":
                await send_private_msg(
                    websocket,
                    msg.get("user_id"),
                    f"处理GroupManager{error_type}事件失败，错误信息：{str(e)}",
                )
