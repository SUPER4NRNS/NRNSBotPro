from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _aliases(name: str) -> dict[str, str]:
    raw = os.getenv(name, "{}").strip()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} 必须是 JSON 对象") from exc
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(item, str) for key, item in value.items()
    ):
        raise ValueError(f"{name} 的键和值都必须是字符串")
    return value


@dataclass(frozen=True)
class OfficialSettings:
    app_id: str
    app_secret: str
    data_dir: Path
    api_base: str = "https://api.bot.qq.com"
    intents: int = (1 << 25) | (1 << 24)
    request_timeout: float = 30.0
    group_aliases: dict[str, str] = field(default_factory=dict)
    user_aliases: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "OfficialSettings":
        app_id = os.getenv("QQ_APP_ID", "").strip()
        app_secret = os.getenv("QQ_APP_SECRET", "").strip()
        if not app_id or not app_secret:
            raise ValueError("官方机器人模式需要设置 QQ_APP_ID 和 QQ_APP_SECRET")
        default_data = Path(__file__).resolve().parents[1] / "data" / "OfficialAdapter"
        return cls(
            app_id=app_id,
            app_secret=app_secret,
            data_dir=Path(os.getenv("QQ_ADAPTER_DATA_DIR", str(default_data))).resolve(),
            api_base=os.getenv("QQ_API_BASE", "https://api.bot.qq.com").rstrip("/"),
            intents=int(os.getenv("QQ_INTENTS", str(1 << 25))),
            request_timeout=float(os.getenv("QQ_REQUEST_TIMEOUT", "30")),
            group_aliases=_aliases("QQ_GROUP_ALIASES"),
            user_aliases=_aliases("QQ_USER_ALIASES"),
        )
