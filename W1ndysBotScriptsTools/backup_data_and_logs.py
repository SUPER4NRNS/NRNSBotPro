"""Backward-compatible entry point for persistent local backups."""

import asyncio

from backup_persistent import create_backup


async def backup_data_and_logs():
    try:
        archive = create_backup()
        print(f"数据和日志备份完成: {archive}")
        return True
    except Exception as exc:
        print(f"数据和日志备份失败: {exc}")
        return False


if __name__ == "__main__":
    asyncio.run(backup_data_and_logs())
