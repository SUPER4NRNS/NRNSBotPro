# config.py
import os

# 密钥只从容器环境读取，不再写入源码。
ACCESS_KEY_ID = os.getenv("ALIYUN_ACCESS_KEY_ID", "")
ACCESS_KEY_SECRET = os.getenv("ALIYUN_ACCESS_KEY_SECRET", "")
robot_list = [
    item.strip() for item in os.getenv(
        "CONTENT_MODERATION_BOT_IDS",
        "",
    ).split(",") if item.strip()
]
