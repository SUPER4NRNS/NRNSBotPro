# script/Menu/main.py
# 示例脚本
# 本脚本写好了基本的函数，直接在函数中编写逻辑即可，必要的时候可以修改函数名
# 注意：Menu 是具体功能，请根据实际情况一键替换即可
# 注意：function 是函数名称，请根据实际情况一键替换即可

import logging
import os
import sys
import asyncio

# 添加项目根目录到sys.path
sys.path.append(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from config import owner_id, developer_contact
from api import *
from switch import *

# 数据存储路径，实际开发时，请将Menu替换为具体的数据存放路径
DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "Menu",
)


# 查看功能开关状态
def load_function_status(group_id):
    return load_switch(
        group_id, "function_status"
    )  # 注意：function_status 是开关名称，请根据实际情况修改


# 保存功能开关状态
def save_function_status(group_id, status):
    save_switch(
        group_id, "function_status", status
    )  # 注意：function_status 是开关名称，请根据实际情况修改


# 菜单
async def menu(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]"
        + """NRNSbot功能列表

groupswitch——查看群功能开关
groupmanager——群管理（踢人、单人禁言、回复撤回）
blacklist——本地黑名单
softban——软封禁
banwords——违禁词系统
qasystem——群问答库
keywordsreply——关键词回复
qfnu——曲阜师范大学公告监控
noaddone——打断复读
welcomefarewell——入群欢迎和退群通知
mw——禁言轮盘开关
LLM——Kimi 对话开关
LLM2——FastGPT 知识库对话开关
fufu帮助 / lulu帮助——对话与模型设置说明
llm帮助——模型管理命令（仅管理员）
kkai——夸夸 AI 开关
alybw——云端内容安全开关
alywadd@ / alywrm@——增删云端检测白名单（仅管理员）
alywlist——查看云端检测白名单（仅管理员）
qri——二维码检测开关
tg——时段问候开关
ip+地址、查IP+地址、ping+地址、查快递+单号
fufu+问题——Kimi 对话
lulu+问题——知识库对话

owner——联系开发者
邀请链、全员禁言、群名片和头衔因官方接口限制不可用


发送对应的命令即可，例如：groupswitch"""
    )

    await send_group_msg(websocket, group_id, message)


# 群管系统菜单
async def GroupManager(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
GroupManager 群管理系统

ban@ 时间 禁言x秒，默认60秒
unban@ 解除禁言
banme 随机禁言自己随机秒
banrandom 随机禁言一个群友随机秒
banall 全员禁言
unbanall 全员解禁
t@ 踢出指定用户
del 撤回消息(需要回复要撤回的消息)
vc-on 开启视频监控
vc-off 关闭视频监控
wf-on 开启欢迎欢送
wf-off 关闭欢迎欢送
wf-set 设置欢迎词
"""
    )
    await send_group_msg(websocket, group_id, message)


async def Blacklist(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
黑名单系统

bladd@或QQ号 添加黑名单
blrm@或QQ号 删除黑名单
bllist 查看黑名单
blcheck@或QQ号 检查黑名单

黑名单系统默认开启，无开关
"""
    )
    await send_group_msg(websocket, group_id, message)


async def BanWords(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
违禁词系统

bw-on 开启违禁词监控
bw-off 关闭违禁词监控
bw-list 查看违禁词列表
bw-add+违禁词 添加违禁词
bw-rm+违禁词 删除违禁词
"""
    )
    await send_group_msg(websocket, group_id, message)


async def InviteChain(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
邀请链系统

ic开启/关闭邀请链
iclist@查看邀请链
"""
    )
    await send_group_msg(websocket, group_id, message)


async def QASystem(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
问答系统

qa-on 开启问答系统
qa-off 关闭问答系统
qa-add 添加问答
qa-rm 删除问答
"""
    )
    await send_group_msg(websocket, group_id, message)


# QFNU定制服务
async def QFNU(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
QFNU定制服务

曲阜师范大学公告监控
qfnujwcon 开启教务处监控
qfnujwcoff 关闭教务处监控
qfnuzccon 开启资产处监控
qfnuzccoff 关闭资产处监控
更多内容更新中...（鸽）

技术支持：W1ndys
"""
    )
    await send_group_msg(websocket, group_id, message)


# 软封禁
async def SoftBan(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
软封禁系统
(指不封禁，但是会撤回每条消息)

sbadd@或QQ号 添加软封禁
sbrm@或QQ号 删除软封禁
sblist 查看本群软封禁
"""
    )
    await send_group_msg(websocket, group_id, message)


# 群名片锁
async def LockGroupCard(websocket, group_id, message_id):
    message = (
        f"[CQ:reply,id={message_id}]\n"
        + """
群名片锁

lgcon 开启群名片锁
lgcoff 关闭群名片锁
lgclock@+群名片 锁定群名片
lgcunlock@ 解锁群名片
lgcset@+群名片 修改群名片
"""
    )
    await send_group_msg(websocket, group_id, message)


# 群消息处理函数
async def handle_Menu_group_message(websocket, msg):
    try:
        group_id = str(msg.get("group_id"))
        raw_message = msg.get("raw_message")
        message_id = msg.get("message_id")
        self_id = msg.get("self_id")

        if raw_message == "menu":
            await menu(websocket, group_id, message_id)
        elif raw_message == "fufu帮助":
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]fufu Kimi 对话\n\n"
                "fufu+问题——与 Kimi 对话，可随消息附带图片\n"
                "@机器人+问题——与 Kimi 对话，可随消息附带图片\n"
                "llm当前——查看本群模型与思考强度（仅管理员）\n"
                "llm模型列表——查看可用模型（仅管理员）\n"
                "llm帮助——查看模型切换和思考强度命令（仅管理员）",
            )
        elif f"fufu" == raw_message or f"miku" == raw_message:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]你好啊，我是 fufu，现已迁移到腾讯官方 QQ 机器人。可以帮你管理群聊、查询校园知识库，也有娱乐功能；发送 menu 查看当前可用功能，发送 fufu帮助 查看对话用法；管理员可发送 llm帮助 管理模型。",
            )
        #elif raw_message == "groupmanager":
            #await GroupManager(websocket, group_id, message_id)
        elif raw_message == "blacklist":
            print('功能已迁移')
            #await Blacklist(websocket, group_id, message_id)
        elif raw_message == "banwords":
            await BanWords(websocket, group_id, message_id)
            print('功能已迁移')
        elif raw_message == "invitechain":
            await InviteChain(websocket, group_id, message_id)
        elif raw_message == "qasystem":
            #await QASystem(websocket, group_id, message_id)
            print('功能已迁移')
        elif raw_message == "qfnu":
            #await QFNU(websocket, group_id, message_id)
            pass
        elif raw_message == "softban":
            #await SoftBan(websocket, group_id, message_id)
            pass
        elif raw_message == "lockgroupcard":
            #await LockGroupCard(websocket, group_id, message_id)
            pass
        elif raw_message == "owner":
            contact = developer_contact or "未配置，请在环境变量 BOT_DEVELOPER_CONTACT 中设置"
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]呐~这是我的开发者：\n{contact}",
            )

    except Exception as e:
        logging.error(f"处理Menu群消息失败: {e}")
        return


# 统一事件处理入口
async def handle_events(websocket, msg):
    """统一事件处理入口"""
    post_type = msg.get("post_type", "response")  # 添加默认值
    try:

        # 处理消息事件
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await handle_Menu_group_message(websocket, msg)



    except Exception as e:
        error_type = {
            "message": "消息",
            "notice": "通知",
            "request": "请求",
            "meta_event": "元事件",
        }.get(post_type, "未知")

        logging.error(f"处理Example{error_type}事件失败: {e}")

        # 发送错误提示
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await send_group_msg(
                    websocket,
                    msg.get("group_id"),
                    f"处理Example{error_type}事件失败，错误信息：{str(e)}",
                )
            elif message_type == "private":
                await send_private_msg(
                    websocket,
                    msg.get("user_id"),
                    f"处理Example{error_type}事件失败，错误信息：{str(e)}",
                )
