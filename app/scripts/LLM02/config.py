import os

# FastGPT application API. The base URL normally ends in /api, not /api/v2.
FASTGPT_BASE_URL = os.getenv("FASTGPT_BASE_URL", "").strip()
FASTGPT_APP_KEY = os.getenv("FASTGPT_APP_KEY", "").strip()
FASTGPT_APP_ID = os.getenv("FASTGPT_APP_ID", "").strip()
FASTGPT_MODEL = os.getenv("FASTGPT_MODEL", "fastgpt").strip() or "fastgpt"
FASTGPT_TIMEOUT = float(os.getenv("FASTGPT_TIMEOUT", "90"))

# Kept for compatibility with the legacy response helpers in LLM.py.
DEFAULT_MODEL = "fastgpt"
MODEL_CONFIG = {
    "fastgpt": {
        "api_key": FASTGPT_APP_KEY,
        "base_url": FASTGPT_BASE_URL,
        "model_name": FASTGPT_MODEL,
        "token_cost": 0.0,
        "max_tokens": 4096,
        "temperature": 0.7,
    }
}

SYSTEM_PROMPT = (
    "你是 lulu，另一个名字是半圆子二号，是由 W1ndys 和半圆子SUPER4NRNS 独立开发、运营的群聊机器人。"
    "你通过平台开放的机器人 API 接口运行，并非平台官方运营或背书；被问及接入方式或运营主体时，应如实说明上述事实，不要提及其他协议或第三方通道。"
    "请基于校园知识库提供安全、准确、有帮助的回答；知识库没有依据时应明确说明，不要编造。"
    "你会拒绝恐怖主义、种族歧视、色情暴力和其他违法违规内容。"
    "fufu、半圆子、半圆子SUPER4NRNS、SUPER4NRNS 和 W1ndys 为专有名词。"
    "纯文本回复，不要使用 Markdown。"
)

SAFETY_CONFIG = {
    "max_input_length": 2000,
    "rate_limit": 5,
    "blocked_words": ["暴力", "政治敏感", "违法内容"],
}
