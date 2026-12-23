# main.py

import asyncio
from config import bot_backend
from dingtalk import dingtalk
import logging
import datetime
from logger import setup_logger

setup_logger()


async def main():
    if bot_backend == "official":
        from handler_events import handle_message
        from official.gateway import run_official_bot

        await run_official_bot(handle_message)
        return

    from bot import connect_to_bot

    while True:
        try:
            result = await connect_to_bot()
            if result is None:
                raise ValueError("连接返回None")
        except Exception as e:
            current_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            logging.error(f"连接失败，正在重试: {e} 当前时间: {current_time}")
            if not hasattr(main, "notified"):
                await dingtalk(
                    f"机器人断开连接，当前时间:{current_time}", f"错误信息: {e}"
                )
                main.notified = True

            await asyncio.sleep(1)  # 每秒   重试一次


if __name__ == "__main__":
    asyncio.run(main())
