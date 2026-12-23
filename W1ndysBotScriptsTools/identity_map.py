from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.official.store import AdapterStore


def main() -> None:
    parser = argparse.ArgumentParser(description="查看或绑定 QQ 官方 OpenID 与旧项目标识")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.getenv("QQ_ADAPTER_DATA_DIR", str(ROOT / "app" / "data" / "OfficialAdapter"))),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list", help="列出已发现的 OpenID 映射")
    bind = subparsers.add_parser("bind", help="把 OpenID 绑定到旧 QQ 号／旧项目标识")
    bind.add_argument("kind", choices=["group", "user"])
    bind.add_argument("openid")
    bind.add_argument("legacy_id")
    args = parser.parse_args()

    store = AdapterStore(args.data_dir.resolve())
    if args.command == "bind":
        store.bind_alias(args.kind, args.openid, args.legacy_id)
        print(f"已绑定 {args.kind}: {args.openid} -> {args.legacy_id}")
        return
    for item in store.list_identities():
        created = datetime.fromtimestamp(item["created_at"]).isoformat(timespec="seconds")
        print(f"{item['kind']}\t{item['openid']}\t{item['compat_id']}\t{created}")


if __name__ == "__main__":
    main()
