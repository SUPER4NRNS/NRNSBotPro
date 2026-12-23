# logger.py

import logging
import os

try:
    import colorlog
except ImportError:
    colorlog = None
from datetime import datetime, timezone, timedelta
from logging.handlers import RotatingFileHandler


def setup_logger():
    # 清除之前的处理器
    root_logger = logging.getLogger()
    root_logger.handlers = []

    if colorlog is not None:
        handler = colorlog.StreamHandler()
        handler.setFormatter(
            colorlog.ColoredFormatter(
                "%(log_color)s%(asctime)s %(levelname)s:%(name)s:%(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
                log_colors={
                    "DEBUG": "cyan",
                    "INFO": "light_green",
                    "WARNING": "yellow",
                    "ERROR": "red",
                    "CRITICAL": "red,bg_white",
                },
            )
        )
    else:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s:%(name)s:%(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

    # 获取当前脚本所在目录
    current_dir = os.path.dirname(os.path.abspath(__file__))
    logs_dir = os.path.join(current_dir, "logs")

    # 创建 logs 目录
    if not os.path.exists(logs_dir):
        os.makedirs(logs_dir)

    # 以当前启动时间为文件名，使用东八区时间
    tz = timezone(timedelta(hours=8))
    log_filename = os.path.join(
        logs_dir, datetime.now(tz).strftime("%Y-%m-%d_%H-%M-%S.log")
    )

    # 添加 RotatingFileHandler 将日志保存到本地文件，并在超过1MB时新建文件
    file_handler = RotatingFileHandler(
        log_filename, maxBytes=1024 * 1024, backupCount=0, encoding="utf-8"
    )
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s:%(name)s:%(message)s",  # 添加日期
            datefmt="%Y-%m-%d %H:%M:%S",  # 日期格式
        )
    )
    file_handler.namer = lambda name: name.replace(
        ".log", f"_{datetime.now(tz).strftime('%Y-%m-%d_%H-%M-%S')}.log"
    )
    file_handler.rotator = lambda source, dest: os.rename(source, dest)

    # 设置根日志记录器的级别和处理器
    root_logger.setLevel(logging.DEBUG)  # 显示DEBUG及以上级别的日志
    handler.setLevel(logging.DEBUG)  # 设置StreamHandler的级别
    file_handler.setLevel(logging.DEBUG)  # 设置FileHandler的级别
    root_logger.addHandler(handler)
    root_logger.addHandler(file_handler)

    # 确保日志及时刷新
    for handler in root_logger.handlers:
        handler.flush()

    logging.info("初始化日志器")
    logging.info(f"日志文件名: {log_filename}")
