import json
import logging
import os


DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "AliyunBanwords",
)


def _whitelist_path(group_id):
    return os.path.join(DATA_DIR, f"user_whitelist_{group_id}.json")


def load_user_whitelist(group_id):
    try:
        with open(_whitelist_path(group_id), "r", encoding="utf-8") as file:
            records = json.load(file)
        if not isinstance(records, list):
            raise ValueError("用户白名单必须是数组")
        return list(dict.fromkeys(str(item).strip() for item in records if str(item).strip()))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logging.error("读取阿里云内容安全用户白名单失败: %s", exc)
        return []


def save_user_whitelist(group_id, records):
    os.makedirs(DATA_DIR, exist_ok=True)
    normalized = list(dict.fromkeys(str(item).strip() for item in records if str(item).strip()))
    file_path = _whitelist_path(group_id)
    temporary_path = f"{file_path}.{os.getpid()}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as file:
        json.dump(normalized, file, ensure_ascii=False, indent=4)
    os.replace(temporary_path, file_path)


def is_user_whitelisted(group_id, user_id):
    return str(user_id) in load_user_whitelist(group_id)


def add_whitelist_user(group_id, user_id):
    records = load_user_whitelist(group_id)
    user_id = str(user_id).strip()
    if not user_id or user_id in records:
        return False
    records.append(user_id)
    save_user_whitelist(group_id, records)
    return True


def remove_whitelist_user(group_id, user_id):
    records = load_user_whitelist(group_id)
    user_id = str(user_id).strip()
    if user_id not in records:
        return False
    records.remove(user_id)
    save_user_whitelist(group_id, records)
    return True
