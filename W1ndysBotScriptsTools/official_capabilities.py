from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

import aiohttp

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.official.client import OfficialAPI, OfficialAPIError
from app.official.config import OfficialSettings


async def probe(group_openid: str) -> None:
    settings = OfficialSettings.from_env()
    timeout = aiohttp.ClientTimeout(total=settings.request_timeout)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        api = OfficialAPI(session, settings)
        checks = {
            "group_info": f"/v2/groups/{group_openid}/info",
            "bot_state": f"/v2/groups/{group_openid}/bot_state",
            "mute_state": f"/v2/groups/{group_openid}/restrict_chat_setting",
            "member_list": f"/v2/groups/{group_openid}/members?cursor=",
            "member_blacklist": f"/v2/groups/{group_openid}/member_blacklist?cursor=",
        }
        for name, path in checks.items():
            try:
                payload = await api.request("GET", path)
                if name == "member_list":
                    detail = f"members={len(payload.get('members') or [])}, has_more={bool(payload.get('next_cursor'))}"
                elif name == "member_blacklist":
                    detail = f"entries={len(payload.get('members') or payload.get('list') or [])}"
                elif name == "mute_state":
                    detail = f"muted_members={len(payload.get('members') or [])}, global_mode={(payload.get('global_rule') or {}).get('mode', '')}"
                elif name == "group_info":
                    detail = f"member_count={payload.get('group_member_num', '')}"
                else:
                    detail = f"role={payload.get('role', '')}"
                print(f"{name}=OK {detail}")
            except OfficialAPIError as exc:
                print(f"{name}=UNAVAILABLE code={exc.code} message={exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="只读探测 QQ 官方群接口权限，不修改群状态")
    parser.add_argument("group_openid")
    args = parser.parse_args()
    asyncio.run(probe(args.group_openid))


if __name__ == "__main__":
    main()
