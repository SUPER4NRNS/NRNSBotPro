#!/usr/bin/env python3
"""Query moderation JSONL directly from the live or realtime-backup data directory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))

from app.moderation_audit import audit_path, query_audit_events

ACTION_NAMES = {
    "mute": "禁言",
    "unmute": "解除禁言",
    "recall": "撤回消息",
    "kick": "踢出成员",
    "kick_and_reject": "踢出并拒绝再加入",
    "aliyun_check_exempt": "阿里云检测豁免",
}
STATUS_NAMES = {
    "succeeded": "成功",
    "failed": "失败",
    "submitted": "已提交（旧协议无回执）",
    "exempted": "已豁免",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="查询 NRNSBot 处置审计日志")
    parser.add_argument(
        "--root", default=str(SOURCE / "app" / "data"),
        help="数据目录，可填写实时备份中的 ONEBOT/data",
    )
    parser.add_argument("--group", help="按群 ID 筛选")
    parser.add_argument("--user", help="按操作者或目标成员 ID 筛选")
    parser.add_argument("--action", help="如 mute、unmute、recall、kick")
    parser.add_argument("--status", help="如 succeeded、failed、exempted")
    parser.add_argument("--limit", type=int, default=20, help="最多返回多少条，默认 20")
    parser.add_argument("--json", action="store_true", help="输出原始 JSON")
    args = parser.parse_args()

    events = query_audit_events(
        args.root, group_id=args.group, user_id=args.user,
        action=args.action, status=args.status, limit=args.limit,
    )
    if args.json:
        print(json.dumps(events, ensure_ascii=False, indent=2))
        return 0
    if not events:
        print(f"没有匹配的处置记录。查询文件：{audit_path(args.root)}")
        return 0

    print(f"查询文件：{audit_path(args.root)}；匹配结果：{len(events)} 条（新的在前）")
    for event in events:
        action = ACTION_NAMES.get(event.get("action"), event.get("action", ""))
        status = STATUS_NAMES.get(event.get("status"), event.get("status", ""))
        duration = (
            f"；时长={event['duration_seconds']} 秒"
            if "duration_seconds" in event else ""
        )
        error = f"；失败原因={event['error']}" if event.get("error") else ""
        print(
            f"\n[{event.get('timestamp', '')}] {action}｜{status}{duration}\n"
            f"群={event.get('group_id') or '-'}；操作者={event.get('operator_id') or '-'}；"
            f"目标={event.get('target_user_id') or '-'}；消息={event.get('message_id') or '-'}\n"
            f"来源={event.get('source') or '-'}；规则={event.get('reason_code') or '-'}；"
            f"关联编号={event.get('incident_id') or '-'}{error}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
