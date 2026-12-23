# script/CollectTheSun/main.py

import logging
import os
import sys
import re
import math
from datetime import datetime
import random
import sqlite3

# 添加项目根目录到sys.path
sys.path.append(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from config import owner_id, collect_the_sun_disabled_groups
from api import *
from switch import load_switch, save_switch

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "clsun",
)

DB_PATH = os.path.join(DATA_DIR, "collect_the_sunn.db")


# 查看功能开关状态
def load_function_status(group_id):
    return load_switch(group_id, "function_status")


# 保存功能开关状态
def save_function_status(group_id, status):
    save_switch(group_id, "function_status", status)


# 初始化数据库
def init_database():
    if not os.path.exists(DB_PATH):
        try:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            with sqlite3.connect(DB_PATH) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS collect_the_sun (
                        group_id TEXT NOT NULL,
                        user_id TEXT NOT NULL,
                        sun_count INTEGER NOT NULL DEFAULT 0,
                        rain_count INTEGER NOT NULL DEFAULT 0,
                        time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        is_join BOOLEAN NOT NULL DEFAULT FALSE,
                        UNIQUE(user_id, group_id)
                    )
                """
                )
                conn.commit()
            logging.info("初始化CollectTheSun数据库成功")
        except Exception as e:
            logging.error(f"初始化数据库失败: {e}")


# 读取用户在某群收集的阳光
def load_user_sun(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sun_count FROM collect_the_sun WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            result = cursor.fetchone()
            return result[0] if result else 0
    except Exception as e:
        logging.error(f"加载用户阳光失败: {e}")
        return 0


# 读取用户在某群收集的雨水
def load_user_rain(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT rain_count FROM collect_the_sun WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            result = cursor.fetchone()
            return result[0] if result else 0
    except Exception as e:
        logging.error(f"加载用户雨水失败: {e}")
        return 0


# 读取上次操作时间
def load_user_last_operation_time(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT time FROM collect_the_sun WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            result = cursor.fetchone()
            if result:
                return datetime.strptime(result[0], "%Y-%m-%d %H:%M:%S")
            return datetime(1970, 1, 1, 0, 0, 0)
    except Exception as e:
        logging.error(f"加载用户上次操作时间失败: {e}")
        return datetime(1970, 1, 1, 0, 0, 0)


# 读取奇遇状态
def load_user_join_event(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT is_join FROM collect_the_sun WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            result = cursor.fetchone()
            return result[0] if result else False
    except Exception as e:
        logging.error(f"加载用户奇遇状态失败: {e}")
        return False


# 读取用户所有群的阳光,求和
def load_user_all_sun(user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sun_count FROM collect_the_sun WHERE user_id = ?",
                (user_id,),
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载用户所有群阳光失败: {e}")
        return 0


# 判断是否在冷却
def is_in_cd(group_id, user_id):
    try:
        current_time = datetime.now().replace(microsecond=0)
        last_time = load_user_last_operation_time(group_id, user_id)
        if last_time is None or (current_time - last_time).seconds > 60:
            return False
        return True
    except Exception as e:
        logging.error(f"检查冷却状态失败: {e}")
        return False


# 读取用户所有群的雨水,求和
def load_user_all_rain(user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT rain_count FROM collect_the_sun WHERE user_id = ?",
                (user_id,),
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载用户所有群雨水失败: {e}")
        return 0


# 读取本群所有阳光,求和
def load_group_all_sun(group_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sun_count FROM collect_the_sun WHERE group_id = ?",
                (group_id,),
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载本群所有阳光失败: {e}")
        return 0


# 读取本群所有雨水,求和
def load_group_all_rain(group_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT rain_count FROM collect_the_sun WHERE group_id = ?",
                (group_id,),
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载本群所有雨水失败: {e}")
        return 0


# 读取全服所有阳光,求和
def load_all_sun():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT sun_count FROM collect_the_sun",
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载全服所有阳光失败: {e}")
        return 0


# 读取全服所有雨水,求和
def load_all_rain():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT rain_count FROM collect_the_sun",
            )
            result = cursor.fetchall()
            return sum(rc[0] for rc in result)
    except Exception as e:
        logging.error(f"加载全服所有雨水失败: {e}")
        return 0


# 更新CD（操作时间）
def update_cd(group_id, user_id):
    try:
        current_time = datetime.now().replace(microsecond=0)
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO collect_the_sun (group_id, user_id, time)
                VALUES (?, ?, ?)
                ON CONFLICT(group_id, user_id)
                DO UPDATE SET time = excluded.time;
                """,
                (group_id, user_id, current_time),
            )
            conn.commit()
        return True
    except Exception as e:
        logging.error(f"更新CD失败: {e}")
        return False


# 更新用户在某群的阳光
def update_sun(group_id, user_id, sun_count):
    try:
        current_sun_count = load_user_sun(group_id, user_id)  # 获取当前阳光数量
        total_sun_count = max(0, current_sun_count + sun_count)  # 确保阳光数量不为负数

        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            # 使用 UPSERT 来插入或更新数据
            cursor.execute(
                """
                INSERT INTO collect_the_sun (group_id, user_id, sun_count)
                VALUES (?, ?, ?)
                ON CONFLICT(group_id, user_id)
                DO UPDATE SET sun_count = excluded.sun_count;
                """,
                (group_id, user_id, total_sun_count),
            )
            conn.commit()
        return True
    except Exception as e:
        logging.error(f"更新用户阳光失败: {e}")
        return False


# 更新用户在某群的雨水
def update_rain(group_id, user_id, rain_count):
    try:
        current_rain_count = load_user_rain(group_id, user_id)  # 获取当前雨水数量
        total_rain_count = max(0, current_rain_count + rain_count)  # 确保雨水数量不为负数

        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            # 使用 UPSERT 来插入或更新数据
            cursor.execute(
                """
                INSERT INTO collect_the_sun (group_id, user_id, rain_count)
                VALUES (?, ?, ?)
                ON CONFLICT(group_id, user_id)
                DO UPDATE SET rain_count = excluded.rain_count;
                """,
                (group_id, user_id, total_rain_count),
            )
            conn.commit()
        return True
    except Exception as e:
        logging.error(f"更新用户雨水失败: {e}")
        return False


# 加入奇遇
def join_event(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO collect_the_sun (group_id, user_id, is_join)
                VALUES (?, ?, ?)
                ON CONFLICT(group_id, user_id)
                DO UPDATE SET is_join = excluded.is_join;
                """,
                (group_id, user_id, True),
            )
            conn.commit()
        return True
    except Exception as e:
        logging.error(f"加入奇遇失败: {e}")
        return False


# 退出奇遇
def quit_event(group_id, user_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO collect_the_sun (group_id, user_id, is_join)
                VALUES (?, ?, ?)
                ON CONFLICT(group_id, user_id)
                DO UPDATE SET is_join = excluded.is_join;
                """,
                (group_id, user_id, False),
            )
            conn.commit()
        return True
    except Exception as e:
        logging.error(f"退出奇遇失败: {e}")
        return False


# 菜单
async def sun_menu(websocket, group_id, message_id):
    content = f"""[CQ:reply,id={message_id}]

收集阳光指令列表:
收集阳光:收集阳光 或 sun
收集雨水:收集雨水 或 rain
查看信息:查看信息 或 suninfo
查看别人信息:查看信息@ 或 suninfo@
加入奇遇:加入奇遇 或 sunjoin
退出奇遇:退出奇遇 或 sunquit
阳光榜:阳光榜 或 sunrank
雨水榜:雨水榜 或 rainrank
偷阳光:偷阳光 或 stealsun@
偷雨水:偷雨水 或 stealrain@
送阳光:送阳光 或 givesun@赠送量
送雨水:送雨水 或 giverain@赠送量
"""
    await send_group_msg(websocket, group_id, content)


# 随机收集阳光
async def collect_sun(websocket, group_id, user_id, message_id):
    try:
        # 检测日期
        if datetime.now() > datetime(2026, 9, 14):
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]军训已结束,不用再收集阳光了",
            )
            return

        current_sun_count = load_user_sun(group_id, user_id)
        chance = random.random()

        # 根据当前阳光数量使用不同的计算函数
        if chance < 0.15:  # 15% 概率大量收集
            sun_count = int(
                500 / (1 + math.log1p(current_sun_count)) * random.uniform(0.3, 0.5)
            ) + random.randint(1000, 5000)
            message = f"运气爆棚！大量收集了{sun_count}颗阳光"
        else:  # 85% 概率正常收集
            sun_count = int(
                200 / (1 + math.log1p(current_sun_count)) * random.uniform(0.1, 0.2)
            ) + random.randint(500, 2000)
            message = f"收集了{sun_count}颗阳光"

        if update_sun(group_id, user_id, sun_count):
            update_cd(group_id, user_id)
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]{message},祝25级新生军训愉快(冷却60秒)！\n"
                f"——————————\n"
                f'发送"suninfo"查看信息,发送"sunrank"查看阳光排行榜,发送"sunmenu"查看所有命令',
            )
    except Exception as e:
        logging.error(f"收集阳光失败: {e}")


# 随机收集雨水
async def collect_rain(websocket, group_id, user_id, message_id):
    try:
        # 检测日期
        if datetime.now() > datetime(2026, 9, 14):
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]军训已结束,不用再呼风唤雨了",
            )
            return

        current_rain_count = load_user_rain(group_id, user_id)
        chance = random.random()

        # 根据当前雨水数量使用不同的计算函数
        if chance < 0.15:  # 15% 概率大量收集
            rain_count = int(
                500 / (1 + math.log1p(current_rain_count)) * random.uniform(0.3, 0.5)
            ) + random.randint(1000, 5000)
            message = f"运气爆棚！大量收集了{rain_count}滴雨水"
        else:  # 85% 概率正常收集
            rain_count = int(
                200 / (1 + math.log1p(current_rain_count)) * random.uniform(0.1, 0.2)
            ) + random.randint(500, 2000)
            message = f"收集了{rain_count}滴雨水"

        if update_rain(group_id, user_id, rain_count):
            update_cd(group_id, user_id)
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]{message},祝25级新生军训愉快(冷却60秒)！\n"
                f"——————————\n"
                f'发送"suninfo"查看信息,发送"sunrank"查看阳光排行榜,发送"sunmenu"查看所有命令',
            )
    except Exception as e:
        logging.error(f"收集雨水失败: {e}")


# 获取本群有效阳光前三的用户
def get_top_three_sun(group_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT user_id, (sun_count - rain_count) as effective_sun
                FROM collect_the_sun
                WHERE group_id = ?
                ORDER BY effective_sun DESC
                LIMIT 3
                """,
                (group_id,),
            )
            result = cursor.fetchall()
            return result
    except Exception as e:
        logging.error(f"获取本群有效阳光前三用户失败: {e}")
        return []


# 获取全服有效阳光前三的用户
def get_top_three_sun_all():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT user_id, (sun_count - rain_count) as effective_sun
                FROM collect_the_sun
                ORDER BY effective_sun DESC
                LIMIT 3
                """
            )
            result = cursor.fetchall()
            logging.info(f"全服有效阳光前三的用户: {result}")
            return result
    except Exception as e:
        logging.error(f"获取全服有效阳光前三用户失败: {e}")
        return []


# 获取总阳光最多的前三个群
def get_top_three_group_sun():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT group_id, SUM(sun_count - rain_count) as effective_sun
                FROM collect_the_sun
                GROUP BY group_id
                ORDER BY effective_sun DESC
                LIMIT 3
                """
            )
            result = cursor.fetchall()
            return result
    except Exception as e:
        logging.error(f"获取总阳光最多的前三个群失败: {e}")
        return []


# 获取本群雨水最多的前三个用户
def get_top_three_rain(group_id):
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT user_id, rain_count FROM collect_the_sun WHERE group_id = ? ORDER BY rain_count DESC LIMIT 3",
                (group_id,),
            )
            result = cursor.fetchall()
            return result
    except Exception as e:
        logging.error(f"获取本群雨水最多的前三用户失败: {e}")
        return []


# 获取全服雨水最多的前三个用户
def get_top_three_rain_all():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT user_id, rain_count FROM collect_the_sun ORDER BY rain_count DESC LIMIT 3",
            )
            result = cursor.fetchall()
            return result
    except Exception as e:
        logging.error(f"获取全服雨水最多的前三用户失败: {e}")
        return []


# 获取总雨水最多的前三个群
def get_top_three_group_rain():
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT group_id, SUM(rain_count) as total_rain FROM collect_the_sun GROUP BY group_id ORDER BY total_rain DESC LIMIT 3",
            )
            result = cursor.fetchall()
            return result
    except Exception as e:
        logging.error(f"获取总雨水最多的前三个群失败: {e}")
        return []


# 查看信息
async def check_info(websocket, group_id, user_id, message_id):
    try:
        user_sun = load_user_sun(group_id, user_id)
        user_rain = load_user_rain(group_id, user_id)
        user_all_sun = load_user_all_sun(user_id)
        user_all_rain = load_user_all_rain(user_id)
        all_sun = load_all_sun()
        all_rain = load_all_rain()
        is_join_event = load_user_join_event(group_id, user_id)
        last_operation_time = load_user_last_operation_time(group_id, user_id)

        content = (
            f"[CQ:reply,id={message_id}]"
            f"[你在本群]\n"
            f"阳光: {user_sun}, 雨水: {user_rain}, 有效阳光: {user_sun - user_rain}\n"
            f"[你在全服]\n"
            f"阳光: {user_all_sun}, 雨水: {user_all_rain}, 有效阳光: {user_all_sun - user_all_rain}\n"
            f"[全服数据]\n"
            f"阳光: {all_sun}, 雨水: {all_rain}, 有效阳光: {all_sun - all_rain}\n"
            f"[上次操作时间]\n"
            f"{last_operation_time}\n"
            f"[是否在奇遇]\n"
            f"{is_join_event}"
        )
        await send_group_msg(websocket, group_id, content)
    except Exception as e:
        logging.error(f"查看信息失败: {e}")


# 查看某用户信息
async def check_user_info(
    websocket,
    group_id,
    target_user_id,
    message_id,
):
    try:
        user_sun = load_user_sun(group_id, target_user_id)
        user_rain = load_user_rain(group_id, target_user_id)
        user_all_sun = load_user_all_sun(target_user_id)
        user_all_rain = load_user_all_rain(target_user_id)
        is_join_event = load_user_join_event(group_id, target_user_id)
        last_operation_time = load_user_last_operation_time(group_id, target_user_id)

        content = (
            f"[CQ:reply,id={message_id}]"
            f"[{target_user_id}在本群]\n"
            f"阳光: {user_sun}, 雨水: {user_rain}, 有效阳光: {user_sun - user_rain}\n"
            f"[{target_user_id}在全服]\n"
            f"阳光: {user_all_sun}, 雨水: {user_all_rain}, 有效阳光: {user_all_sun - user_all_rain}\n"
            f"[上次操作时间]\n"
            f"{last_operation_time}\n"
            f"[是否在奇遇]\n"
            f"{is_join_event}"
        )
        await send_group_msg(websocket, group_id, content)
    except Exception as e:
        logging.error(f"查看某用户信息失败: {e}")


# 阳光排行榜
async def sun_rank(websocket, group_id, message_id):
    try:
        top_three_sun = get_top_three_sun(group_id)
        top_three_sun_all = get_top_three_sun_all()
        top_three_group_sun = get_top_three_group_sun()

        content = f"[CQ:reply,id={message_id}]"
        content += f"本群有效阳光前三的用户:\n"
        for rank, (user_id, sun_count) in enumerate(top_three_sun, 1):
            content += f"{rank}. <{user_id}>: {sun_count}阳光\n"

        content += f"\n全服有效阳光前三的用户:\n"
        for rank, (user_id, sun_count) in enumerate(top_three_sun_all, 1):
            content += f"{rank}. <{user_id}>: {sun_count}阳光\n"

        content += f"\n全服有效阳光前三的群:\n"
        for rank, (group_id_in_db, sun_count) in enumerate(top_three_group_sun, 1):
            content += f"{rank}. <{group_id_in_db}>: {sun_count}阳光\n"

        await send_group_msg(websocket, group_id, content)
    except Exception as e:
        logging.error(f"阳光排行榜失败: {e}")


# 雨水排行榜
async def rain_rank(websocket, group_id, message_id):
    try:
        top_three_rain = get_top_three_rain(group_id)
        top_three_rain_all = get_top_three_rain_all()
        top_three_group_rain = get_top_three_group_rain()

        content = f"[CQ:reply,id={message_id}]"
        content += f"本群雨水前三的用户:\n"
        for rank, (user_id, rain_count) in enumerate(top_three_rain, 1):
            content += f"{rank}. <{user_id}>: {rain_count}雨水\n"

        content += f"\n全服雨水前三的用户:\n"
        for rank, (user_id, rain_count) in enumerate(top_three_rain_all, 1):
            content += f"{rank}. <{user_id}>: {rain_count}雨水\n"

        content += f"\n全服雨水最多的群:\n"
        for rank, (group_id_in_db, rain_count) in enumerate(top_three_group_rain, 1):
            content += f"{rank}. <{group_id_in_db}>: {rain_count}雨水\n"

        await send_group_msg(websocket, group_id, content)
    except Exception as e:
        logging.error(f"雨水排行榜失败: {e}")


# 每句话随机添加阳光
async def random_add(websocket, group_id, user_id, message_id):
    events = [
        "你在格物楼捡到了",
        "你在吱吱楼找到了",
        "你在文渊楼发现了",
        "你在操场上遇到了",
        "你在军训操场找到了",
        "你在综合楼里发现了",
        "你在宿舍楼捡到了",
        "你在图书馆里找到了",
        "你在体育馆里发现了",
        "你在食堂里找到了",
        "你在符文大陆找到了",
        "你在王者峡谷找到了",
        "你在蛋仔岛找到了",
        "你在平安京找到了",
        "你在提瓦特大陆找到了",
        "你在黑神话悟空找到了",
        "你在做俯卧撑时找到了",
        "你在罚站时找到了",
        "你在整理床铺时找到了",
        "你在瓦罗兰特找到了",
        "你在木叶村找到了",
        "你在西联找到了",
        "你在文史楼找到了",
        "你在绘素楼找到了",
        "你在背论语的时候找到了",
        "你在背单词的时候找到了",
        "你在背公式的时候找到了",
        "你在写代码找到了",
        "你在暴打W1ndys的时候找到了",
    ]

    try:
        # 检测是否在奇遇事件中
        if load_user_join_event(group_id, user_id):
            if random.random() < 0.05:
                sun_count = random.randint(500, 1000)
                event = random.choice(events)
                if random.random() < 0.5:  # 百分之五十的概率收集阳光
                    if update_sun(group_id, user_id, sun_count):
                        await send_group_msg(
                            websocket,
                            group_id,
                            f"[CQ:reply,id={message_id}]{event}{sun_count}颗阳光,祝24级新生军训愉快(冷却60秒)！",
                        )
                        logging.info(
                            f"触发奇遇事件,{user_id}在{group_id}添加{sun_count}颗阳光"
                        )
                else:  # 百分之五十的概率收集雨水
                    if update_rain(group_id, user_id, sun_count):
                        await send_group_msg(
                            websocket,
                            group_id,
                            f"[CQ:reply,id={message_id}]{event}{sun_count}滴雨水,祝24级新生军训愉快(冷却60秒)！",
                        )
                        logging.info(
                            f"触发奇遇事件,{user_id}在{group_id}添加{sun_count}滴雨水"
                        )
    except Exception as e:
        logging.error(f"随机添加阳光/雨水失败: {e}")


# 抢夺阳光
async def steal_sun(websocket, group_id, user_id, target_user_id, message_id):
    try:
        target_resource = load_user_sun(group_id, target_user_id)
        if not target_resource:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]目标用户不存在或没有资源",
            )
            return

        # 抢夺的阳光数量
        steal_amount = int(target_resource * random.uniform(0.1, 0.3))
        # 损失的阳光数量
        steal_sun_user = load_user_sun(group_id, user_id)
        lose_amount = int(steal_sun_user * random.uniform(0.1, 0.3))

        if random.random() < 0.5:  # 50% 成功率
            if update_sun(group_id, user_id, steal_amount) and update_sun(
                group_id, target_user_id, -steal_amount
            ):
                update_cd(group_id, user_id)
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]成功抢夺了{steal_amount}颗阳光(冷却60秒)",
                )
        else:
            if update_sun(group_id, user_id, -lose_amount):
                update_cd(group_id, user_id)
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]抢夺失败,损失了{lose_amount}颗阳光(冷却60秒)",
                )
    except Exception as e:
        logging.error(f"抢夺阳光失败: {e}")


# 抢夺雨水
async def steal_rain(websocket, group_id, user_id, target_user_id, message_id):
    try:
        target_resource = load_user_rain(group_id, target_user_id)
        if not target_resource:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]目标用户不存在或没有资源",
            )
            return

        # 抢夺的雨水数量
        steal_amount = int(target_resource * random.uniform(0.1, 0.3))
        # 损失的雨水数量
        steal_rain_user = load_user_rain(group_id, user_id)
        lose_amount = int(steal_rain_user * random.uniform(0.1, 0.3))

        if random.random() < 0.5:  # 50% 成功率
            if update_rain(group_id, user_id, steal_amount) and update_rain(
                group_id, target_user_id, -steal_amount
            ):
                update_cd(group_id, user_id)
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]成功抢夺了{steal_amount}滴雨水(冷却60秒)",
                )
        else:
            if update_rain(group_id, user_id, -lose_amount):
                update_cd(group_id, user_id)
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]抢夺失败,损失了{lose_amount}滴雨水(冷却60秒)",
                )
    except Exception as e:
        logging.error(f"抢夺雨水失败: {e}")


# 赠送阳光
async def give_sun(websocket, group_id, user_id, target_user_id, amount, message_id):
    try:
        user_sun = load_user_sun(group_id, user_id)
        if user_sun < amount:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]你没有足够的阳光,无法赠送",
            )
            return

        if update_sun(group_id, target_user_id, amount) and update_sun(
            group_id, user_id, -amount
        ):
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]成功赠送给[CQ:at,qq={target_user_id}] {amount}颗阳光",
            )
        else:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]赠送失败,目标用户不存在或你的阳光不足",
            )
    except Exception as e:
        logging.error(f"赠送阳光失败: {e}")


# 赠送雨水
async def give_rain(websocket, group_id, user_id, target_user_id, amount, message_id):
    try:
        user_rain = load_user_rain(group_id, user_id)
        if user_rain < amount:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]你没有足够的雨水,无法赠送",
            )
            return

        if update_rain(group_id, target_user_id, amount) and update_rain(
            group_id, user_id, -amount
        ):
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]成功赠送给[CQ:at,qq={target_user_id}] {amount}滴雨水",
            )
        else:
            await send_group_msg(
                websocket,
                group_id,
                f"[CQ:reply,id={message_id}]赠送失败,目标用户不存在或你的雨水不足",
            )
    except Exception as e:
        logging.error(f"赠送雨水失败: {e}")


# root 管理员命令，可以实现增减某用户的阳光、雨水，重置某用户CD，修改某用户的奇遇情况
async def root_command(websocket, group_id, user_id, raw_message, message_id):
    try:
        # 增减阳光
        if raw_message.startswith("sunadd"):
            if user_id not in owner_id:
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你没有权限执行此命令",
                )
                return
            raw_message = raw_message.replace(" ", "")
            match = re.search(r"\[CQ:at,qq=([^\],]+)\](\d+)", raw_message)
            if match:
                target_user_id = match.group(1)
                sun_count = int(match.group(2))
                if update_sun(group_id, target_user_id, sun_count):
                    await send_group_msg(
                        websocket,
                        group_id,
                        f"[CQ:reply,id={message_id}]成功给用户{target_user_id}添加{sun_count}颗阳光",
                    )
            return

        # 增减雨水
        if raw_message.startswith("rainadd"):
            if user_id not in owner_id:
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你没有权限执行此命令",
                )
                return
            raw_message = raw_message.replace(" ", "")
            match = re.search(r"\[CQ:at,qq=([^\],]+)\](\d+)", raw_message)
            if match:
                target_user_id = match.group(1)
                rain_count = int(match.group(2))
                if update_rain(group_id, target_user_id, rain_count):
                    await send_group_msg(
                        websocket,
                        group_id,
                        f"[CQ:reply,id={message_id}]成功给用户{target_user_id}添加{rain_count}滴雨水",
                    )
            return
    except Exception as e:
        logging.error(f"执行root命令失败: {e}")


# 群消息处理函数
async def handle_CollectTheSun_group_message(websocket, msg):
    # 确保数据目录存在
    os.makedirs(DATA_DIR, exist_ok=True)

    try:
        user_id = str(msg.get("user_id"))
        group_id = str(msg.get("group_id"))
        raw_message = str(msg.get("raw_message"))
        message_id = str(msg.get("message_id"))

        # 初始化数据库
        init_database()

        # 检测日期,军训已结束,不用再收集阳光了
        if datetime.now() > datetime(2026, 9, 14):
            return

        # 关闭的群
        if group_id in collect_the_sun_disabled_groups:
            return

        # 菜单
        if raw_message == "sunmenu":
            await sun_menu(websocket, group_id, message_id)
            return

        if (
            raw_message in ["收集阳光", "sun", "啦啦啦种太阳", "种太阳"]
        ):
            if not is_in_cd(group_id, user_id):
                await collect_sun(websocket, group_id, user_id, message_id)
                return
            else:
                remaining_cd = 60 - (datetime.now() - load_user_last_operation_time(group_id, user_id)).seconds
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你当前处于冷却状态,冷却时间: {remaining_cd} 秒",
                )
                return

        # 收集雨水
        if raw_message in ["收集雨水", "rain"]:
            if not is_in_cd(group_id, user_id):
                await collect_rain(websocket, group_id, user_id, message_id)
                return
            else:
                remaining_cd = 60 - (datetime.now() - load_user_last_operation_time(group_id, user_id)).seconds
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你当前处于冷却状态,冷却时间: {remaining_cd} 秒",
                )
                return

        # 查看信息
        if raw_message.startswith("查看信息") or raw_message.startswith("suninfo"):
            match = re.search(r"\[CQ:at,qq=([^\],]+)\]", raw_message)
            if match:
                target_user_id = match.group(1)
                await check_user_info(
                    websocket,
                    group_id,
                    target_user_id,
                    message_id,
                )
            else:
                await check_info(websocket, group_id, user_id, message_id)
            return

        # 加入奇遇
        if raw_message in ["加入奇遇", "sunjoin"]:
            if join_event(group_id, user_id):
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你已成功加入奇遇,你在本群的每句话都有 5% 的概率触发奇遇事件！",
                )
            return

        # 退出奇遇
        if raw_message in ["退出奇遇", "sunquit"]:
            if quit_event(group_id, user_id):
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你已成功退出奇遇",
                )
            return

        # 阳光排行榜
        if raw_message in ["阳光榜", "sunrank"]:
            await sun_rank(websocket, group_id, message_id)
            return

        # 雨水排行榜
        if raw_message in ["雨水榜", "rainrank"]:
            await rain_rank(websocket, group_id, message_id)
            return

        # 抢夺阳光
        if raw_message.startswith("偷阳光") or raw_message.startswith("stealsun"):
            if not is_in_cd(group_id, user_id):
                steal_sun_match = re.search(r"\[CQ:at,qq=([^\],]+)\]", raw_message)
                if steal_sun_match:
                    target_user_id = steal_sun_match.group(1)
                    if target_user_id == user_id:
                        await send_group_msg(
                            websocket,
                            group_id,
                            f"[CQ:reply,id={message_id}]你偷自己的阳光干嘛？",
                        )
                        return
                    await steal_sun(
                        websocket, group_id, user_id, target_user_id, message_id
                    )
                    return
            else:
                remaining_cd = 60 - (datetime.now() - load_user_last_operation_time(group_id, user_id)).seconds
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你当前处于冷却状态,冷却时间: {remaining_cd} 秒",
                )
                return

        # 抢夺雨水
        if raw_message.startswith("偷雨水") or raw_message.startswith("stealrain"):
            if not is_in_cd(group_id, user_id):
                steal_rain_match = re.search(r"\[CQ:at,qq=([^\],]+)\]", raw_message)
                if steal_rain_match:
                    target_user_id = steal_rain_match.group(1)
                    if target_user_id == user_id:
                        await send_group_msg(
                            websocket,
                            group_id,
                            f"[CQ:reply,id={message_id}]你偷自己的雨水干嘛？",
                        )
                        return
                    await steal_rain(
                        websocket, group_id, user_id, target_user_id, message_id
                    )
                    return
            else:
                remaining_cd = 60 - (datetime.now() - load_user_last_operation_time(group_id, user_id)).seconds
                await send_group_msg(
                    websocket,
                    group_id,
                    f"[CQ:reply,id={message_id}]你当前处于冷却状态,冷却时间: {remaining_cd} 秒",
                )
                return

        # 赠送阳光
        if raw_message.startswith("送阳光") or raw_message.startswith("givesun"):
            raw_message = raw_message.replace(" ", "")
            give_sun_match = re.search(r"\[CQ:at,qq=([^\],]+)\](\d+)", raw_message)
            if give_sun_match:
                target_user_id = give_sun_match.group(1)
                amount = int(give_sun_match.group(2))
                if target_user_id == user_id:
                    await send_group_msg(
                        websocket,
                        group_id,
                        f"[CQ:reply,id={message_id}]你送自己的阳光干嘛？",
                    )
                    return
                await give_sun(
                    websocket, group_id, user_id, target_user_id, amount, message_id
                )
                return

        # 赠送雨水
        if raw_message.startswith("送雨水") or raw_message.startswith("giverain"):
            raw_message = raw_message.replace(" ", "")
            give_rain_match = re.search(r"\[CQ:at,qq=([^\],]+)\](\d+)", raw_message)
            if give_rain_match:
                target_user_id = give_rain_match.group(1)
                amount = int(give_rain_match.group(2))
                if target_user_id == user_id:
                    await send_group_msg(
                        websocket,
                        group_id,
                        f"[CQ:reply,id={message_id}]你送自己的雨水干嘛？",
                    )
                    return
                await give_rain(
                    websocket, group_id, user_id, target_user_id, amount, message_id
                )
                return

        # root 管理员命令，可以实现增减某用户的阳光、雨水
        await root_command(websocket, group_id, user_id, raw_message, message_id)

        # 如果不是上述命令,进入奇遇事件
        await random_add(websocket, group_id, user_id, message_id)
        return

    except Exception as e:
        logging.error(f"处理CollectTheSun群消息失败: {e}")
        await send_group_msg(
            websocket,
            group_id,
            f"[CQ:reply,id={message_id}]处理消息时发生错误: {str(e)}",
        )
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
                await handle_CollectTheSun_group_message(websocket, msg)

    except Exception as e:
        error_type = {
            "message": "消息",
            "notice": "通知",
            "request": "请求",
            "meta_event": "元事件",
        }.get(post_type, "未知")

        logging.error(f"处理CollectTheSun{error_type}事件失败: {e}")

        # 发送错误提示
        if post_type == "message":
            message_type = msg.get("message_type")
            if message_type == "group":
                await send_group_msg(
                    websocket,
                    msg.get("group_id"),
                    f"处理CollectTheSun{error_type}事件失败，错误信息：{str(e)}",
                )
            elif message_type == "private":
                await send_private_msg(
                    websocket,
                    msg.get("user_id"),
                    f"处理CollectTheSun{error_type}事件失败，错误信息：{str(e)}",
                )


# 程序入口
if __name__ == "__main__":
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler("collect_the_sun.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    # 示例 WebSocket 连接初始化
    # 这里需要根据你的实际应用框架和 WebSocket 客户端库进行调整
    import asyncio
    import websockets
    import json

    async def main():
        uri = "wss://your.websocket.server"  # 替换为实际的WebSocket服务器地址

        async with websockets.connect(uri) as websocket:
            logging.info("WebSocket 连接成功")

            while True:
                try:
                    message = await websocket.recv()
                    msg = json.loads(message)
                    asyncio.create_task(handle_events(websocket, msg))
                except websockets.ConnectionClosed:
                    logging.warning("WebSocket 连接关闭")
                    break
                except Exception as e:
                    logging.error(f"接收消息失败: {e}")

    # 运行主函数
    asyncio.get_event_loop().run_until_complete(main())
