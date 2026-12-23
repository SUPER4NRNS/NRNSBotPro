import os


def _csv(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# official uses the Tencent QQ Open Platform; napcat retains the legacy transport.
bot_backend = os.getenv("QQ_BACKEND", "official").strip().lower()
if bot_backend not in {"official", "napcat"}:
    raise ValueError("QQ_BACKEND 只支持 official 或 napcat")

# In official mode, use OpenIDs or configured compatibility aliases, not assumed QQ numbers.
owner_id = _csv("QQ_OWNER_IDS", "")
report_group_id = os.getenv("QQ_REPORT_GROUP_ID", "")
developer_contact = os.getenv("BOT_DEVELOPER_CONTACT", "").strip()
bot_promotion_text = os.getenv("BOT_PROMOTION_TEXT", "").strip()
banyou_special_user_ids = _csv("BANYOU_SPECIAL_USER_IDS", "")
collect_the_sun_disabled_groups = _csv("COLLECT_THE_SUN_DISABLED_GROUPS", "")
eat_reminder_group_ids = _csv("EAT_REMINDER_GROUP_IDS", "")
legacy_forward_uin = os.getenv("LEGACY_FORWARD_UIN", "0").strip() or "0"

# Legacy NapCat settings are used only when QQ_BACKEND=napcat.
ws_url = os.getenv("NAPCAT_WS_URL", "ws://127.0.0.1:3001")
token = os.getenv("NAPCAT_TOKEN") or None

DD_BOT_TOKEN = os.getenv("DD_BOT_TOKEN", "")
DD_BOT_SECRET = os.getenv("DD_BOT_SECRET", "")
