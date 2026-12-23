import logging

from app.api import delete_msg, send_group_msg, set_group_ban
from app.moderation_audit import moderation_rule, record_audit_event
from app.scripts.AliyunBanwords.ALYBW import TextAutoRoute
from app.scripts.AliyunBanwords.config import robot_list
from app.scripts.AliyunBanwords.whitelist import is_user_whitelisted


def check_user_in_list(user_id, robots):
    return str(user_id) in {str(item) for item in robots}


async def is_ban_words(
    websocket, group_id, user_id, raw_message, message_id, sender_is_bot=False
):
    """使用云端内容安全结果执行撤回和禁言，并如实报告处置结果。"""
    try:
        exemption_reason = None
        if sender_is_bot:
            exemption_reason = "official_sender_is_bot"
        elif check_user_in_list(user_id, robot_list):
            exemption_reason = "configured_robot_list"
        elif is_user_whitelisted(group_id, user_id):
            exemption_reason = "aliyun_user_whitelist"
        if exemption_reason:
            record_audit_event(
                "aliyun_check_exempt", status="exempted", group_id=group_id,
                operator_id="nrnsbot", target_user_id=user_id, message_id=message_id,
                source="AliyunBanwords.is_ban_words", reason_code=exemption_reason,
            )
            return False
        if not TextAutoRoute.bwalyplus(raw_message):
            return False

        with moderation_rule("AliyunBanwords.is_ban_words", "aliyun_comment_professional"):
            recalled = await delete_msg(websocket, message_id)
            muted = await set_group_ban(websocket, group_id, user_id, 60 * 20)
            warning_message = (
                f"成员 {user_id} 的消息命中内容安全规则。\n"
                f"撤回：{'成功' if recalled is not None else '失败'}；"
                f"禁言 20 分钟：{'成功' if muted is not None else '失败'}。\n"
                "你干嘛~哈哈~哎呦\n"
                "违禁内容不在消息中复述，请前往后台查询日志。\n"
                "误封请联系管理员；可使用 t@成员 踢出或 Bladd@成员 加入本地黑名单。"
            )
            await send_group_msg(websocket, group_id, warning_message)
        return recalled is not None or muted is not None
    except Exception as exc:
        logging.error("检查云端违禁词失败: %s", exc)
        return False
