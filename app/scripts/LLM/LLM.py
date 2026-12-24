# script/LLM/LLM.py

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Union, Tuple

import aiohttp
from openai import AsyncOpenAI  # 更改为异步客户端
from app.model_settings import validate_model_name
from .config import (
    MODEL_CONFIG,
    SYSTEM_PROMPT,
    DEFAULT_MODEL,
    SAFETY_CONFIG
)

logger = logging.getLogger(__name__)

WEB_SEARCH_PROMPT = (
    "\n你可以使用 web_search 官方工具获取实时网页信息。涉及最新、近期、今天、新闻、价格、"
    "天气、版本、官网变化，或你不确定的实时事实时，应主动搜索；普通闲聊和稳定知识不要搜索。"
    "查询回家、出行或购票时，搜索词要包含已经换算好的乘车日期，以及用户提供的出发站和到达站；"
    "缺少出发地或目的地时先简短追问，不要猜测。固定列车时刻表不等于指定日期的实时余票，"
    "不得编造班次或余票，票务信息应提示以 12306 查询为准。严格按乘车日期理解车次类型："
    "2026 年 12 月 28 日起实施新运行图和动车组车次编码，此后 T 字头可指最高时速 300 公里动车组，"
    "不能沿用此前 T 字头均为普速特快的旧规则。跨调图日期的车次号、时刻和停靠站必须重新搜索，"
    "优先采用 12306 或铁路官方公告，不得把调图前的信息外推到调图后。"
    "使用搜索结果后，在回答末尾用“来源：”列出 2 到 4 个实际参考网页的标题和完整 URL，"
    "不得虚构来源；没有搜索时不要添加来源栏。保持纯文本回复。"
)
CHINA_TZ = timezone(timedelta(hours=8))
_WEB_TOOLS_CACHE = None
_WEB_TOOLS_CACHE_AT = 0.0
_WEB_TOOLS_CACHE_TTL = 3600


def _temporal_context(now: datetime | None = None) -> str:
    """为相对日期和节假日查询提供明确、可测试的时间基准。"""
    now = now or datetime.now(CHINA_TZ)
    upcoming_new_year = now.year if (now.month, now.day) == (1, 1) else now.year + 1
    return (
        f"当前中国标准时间：{now:%Y-%m-%d %H:%M}。涉及今天、明天等相对日期时先换算为明确年月日；"
        f"用户未指定年份时，元旦指即将到来的 {upcoming_new_year} 年 1 月 1 日。"
    )


class LLMService:
    """智能模型服务核心类（异步版）"""

    def __init__(
        self,
        model_type: str = DEFAULT_MODEL,
        *,
        model_name: str | None = None,
        reasoning_effort: str | None = None,
    ):
        """
        初始化模型服务

        :param model_type: 模型类型，从config.MODEL_CONFIG读取
        """
        self.model_type = model_type
        self.model_config = dict(self._validate_config())
        if model_name:
            if model_type == "kimi":
                model_name = validate_model_name("fufu", model_name)
            self.model_config["model_name"] = model_name
        self.reasoning_effort = (
            self.model_config.get("reasoning_effort", "")
            if reasoning_effort is None else reasoning_effort
        )
        self.client = AsyncOpenAI(  # 使用异步客户端
            api_key=self.model_config["api_key"],
            base_url=self.model_config["base_url"]
        )

    def _validate_config(self) -> dict:
        """配置验证增强版"""
        if self.model_type not in MODEL_CONFIG:
            available = ", ".join(MODEL_CONFIG.keys())
            raise ValueError(f"无效模型类型 '{self.model_type}'，可用模型：{available}")

        config = MODEL_CONFIG[self.model_type]
        required_keys = {"api_key", "base_url", "model_name"}
        missing = [k for k in required_keys if k not in config]
        if missing:
            raise KeyError(f"模型 '{self.model_type}' 缺失配置项：{missing}")

        return config

    @property
    def web_search_enabled(self) -> bool:
        return self.model_type == "kimi" and self.model_config.get("web_search", False)

    async def _formula_request(self, method: str, path: str, body: dict | None = None) -> dict:
        """调用 Kimi Formula API，不在日志中记录密钥或搜索内容。"""
        base_url = self.model_config["base_url"].rstrip("/")
        timeout = aiohttp.ClientTimeout(total=self.model_config.get("web_search_timeout", 120))
        headers = {"Authorization": f"Bearer {self.model_config['api_key']}"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.request(method, base_url + path, json=body) as response:
                data = await response.json(content_type=None)
                if response.status >= 400:
                    detail = data.get("error") or data.get("message") or data
                    raise RuntimeError(f"Kimi 搜索接口 HTTP {response.status}: {str(detail)[:300]}")
                return data

    async def _get_web_search_tools(self) -> list:
        global _WEB_TOOLS_CACHE, _WEB_TOOLS_CACHE_AT
        now = time.monotonic()
        if _WEB_TOOLS_CACHE is not None and now - _WEB_TOOLS_CACHE_AT < _WEB_TOOLS_CACHE_TTL:
            return _WEB_TOOLS_CACHE
        formula = self.model_config.get("web_search_formula", "moonshot/web-search:latest")
        data = await self._formula_request("GET", f"/formulas/{formula}/tools")
        tools = data.get("tools") or []
        if not tools:
            raise RuntimeError("Kimi 未返回网页搜索工具声明")
        _WEB_TOOLS_CACHE = tools
        _WEB_TOOLS_CACHE_AT = now
        return tools

    async def _chat(self, messages: list, user_id: str, tools=None, tool_choice=None):
        kwargs = {
            "model": self.model_config["model_name"],
            "messages": messages,
            "temperature": self.model_config["temperature"],
            "max_tokens": self.model_config["max_tokens"],
            "user": user_id,
        }
        if getattr(self, "reasoning_effort", ""):
            kwargs["reasoning_effort"] = self.reasoning_effort
        if tools is not None:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice or "auto"
        return await self.client.chat.completions.create(**kwargs)

    @staticmethod
    def _tokens(response) -> int:
        return int(getattr(getattr(response, "usage", None), "total_tokens", 0) or 0)

    async def _ordinary_answer(self, messages: list, user_id: str) -> tuple[str, int]:
        response = await self._chat(messages, user_id)
        answer = response.choices[0].message.content or "未获取到有效回复"
        return answer, self._tokens(response)

    @staticmethod
    def _assistant_message(message) -> dict:
        if hasattr(message, "model_dump"):
            data = message.model_dump(exclude_none=True)
        else:
            calls = []
            for call in getattr(message, "tool_calls", None) or []:
                function = call.function
                calls.append({
                    "id": call.id,
                    "type": "function",
                    "function": {"name": function.name, "arguments": function.arguments},
                })
            data = {
                "role": getattr(message, "role", "assistant"),
                "content": getattr(message, "content", None),
                "tool_calls": calls,
                "reasoning_content": getattr(message, "reasoning_content", None),
            }
        return {key: value for key, value in data.items()
                if key in {"role", "content", "tool_calls", "reasoning_content"} and value is not None}

    async def _web_answer(self, messages: list, user_id: str) -> tuple[str, int, int]:
        tools = await self._get_web_search_tools()
        formula = self.model_config.get("web_search_formula", "moonshot/web-search:latest")
        max_rounds = self.model_config.get("web_search_max_rounds", 3)
        messages = list(messages)
        messages[0] = {
            "role": "system",
            "content": messages[0]["content"] + WEB_SEARCH_PROMPT,
        }
        total_tokens = 0
        search_count = 0

        for round_index in range(max_rounds + 1):
            tool_choice = "none" if round_index == max_rounds else "auto"
            response = await self._chat(messages, user_id, tools, tool_choice)
            total_tokens += self._tokens(response)
            message = response.choices[0].message
            tool_calls = getattr(message, "tool_calls", None) or []
            if not tool_calls:
                return message.content or "未获取到有效回复", total_tokens, search_count
            if round_index == max_rounds:
                raise RuntimeError("网页搜索轮次超过限制")

            messages.append(self._assistant_message(message))
            for call in tool_calls:
                function = call.function
                fiber = await self._formula_request(
                    "POST",
                    f"/formulas/{formula}/fibers",
                    {"name": function.name, "arguments": function.arguments},
                )
                if fiber.get("status") not in {None, "succeeded"}:
                    raise RuntimeError(f"网页搜索执行失败：{fiber.get('status')}")
                context = fiber.get("context") or {}
                result = context.get("output") or context.get("encrypted_output") or ""
                if not isinstance(result, str):
                    result = json.dumps(result, ensure_ascii=False)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": result,
                })
                search_count += 1

        raise RuntimeError("网页搜索未能生成回答")

    async def ask(
        self,
        query: str,
        user_id: str,
        *,
        image_parts: list | None = None,
    ) -> tuple[str, int, int]:
        messages = self._build_messages(query, image_parts=image_parts)
        if not self.web_search_enabled:
            answer, tokens = await self._ordinary_answer(messages, user_id)
            return answer, tokens, 0
        try:
            return await self._web_answer(messages, user_id)
        except Exception as exc:
            logger.warning("fufu 网页搜索不可用，回退到未联网回答：%s", exc)
            answer, tokens = await self._ordinary_answer(messages, user_id)
            return answer + "\n\n联网搜索暂时不可用，以上为未联网回答。", tokens, 0

    def _build_messages(self, query: str, *, image_parts: list | None = None) -> list:
        """构建安全的文本或多模态消息结构。"""
        text = self._sanitize_input(query)
        if image_parts:
            if not text:
                text = "请描述图片内容，并识别其中有用的信息。"
            content = [*image_parts, {"type": "text", "text": text}]
        else:
            content = text
        return [
            {"role": "system", "content": SYSTEM_PROMPT + "\n" + _temporal_context()},
            {"role": "user", "content": content}
        ]

    @staticmethod
    def _sanitize_input(text: str) -> str:
        """输入内容安全处理"""
        text = text.strip()
        # 长度限制
        if len(text) > SAFETY_CONFIG["max_input_length"]:
            text = text[:SAFETY_CONFIG["max_input_length"]] + "..."
        # 违禁词过滤
        for word in SAFETY_CONFIG["blocked_words"]:
            if word in text:
                raise ValueError("输入包含违禁内容")
        return text

async def send_dify_request(
    user_id: str,
    query: str,
    model_type: str = DEFAULT_MODEL,
    *,
    model_name: str | None = None,
    reasoning_effort: str | None = None,
    image_parts: list | None = None,
) -> str:
    """
    发送标准化LLM请求（异步版）

    :param user_id: 用户唯一标识
    :param query: 用户输入内容
    :param model_type: 模型类型（默认从config读取）
    :return: JSON标准化响应字符串
    """
    try:
        service = LLMService(
            model_type,
            model_name=model_name,
            reasoning_effort=reasoning_effort,
        )
        if image_parts:
            answer, total_tokens, search_count = await service.ask(
                query, user_id, image_parts=image_parts
            )
        else:
            answer, total_tokens, search_count = await service.ask(query, user_id)

        service_config = getattr(service, "model_config", {})
        fallback_config = MODEL_CONFIG.get(model_type, MODEL_CONFIG[DEFAULT_MODEL])
        resolved_model_name = (
            service_config.get("model_name")
            or model_name
            or fallback_config["model_name"]
        )
        resolved_effort = getattr(service, "reasoning_effort", "")

        return json.dumps({
            "success": True,
            "answer": answer,
            "usage": {
                "total_tokens": total_tokens,
                "model_type": model_type,
                "model_name": resolved_model_name,
                "reasoning_effort": resolved_effort,
                "web_search_count": search_count,
                "image_count": len(image_parts or []),
            }
        })

    except Exception as e:
        logger.error(f"请求处理失败 | User: {user_id} | Error: {str(e)}", exc_info=True)
        return json.dumps({
            "success": False,
            "error": f"服务暂时不可用：{str(e)}",
            "usage": {}
        })

def handle_dify_response(
    response_data: Union[str, bytes, dict]
) -> Tuple[str, int, float, str]:
    """
    标准化响应处理器

    :param response_data: 支持str/bytes/dict三种输入格式
    :return: (回答内容, token消耗量, 估算成本, 货币单位)
    """
    try:
        # 统一输入处理
        if isinstance(response_data, dict):
            response = response_data
        elif isinstance(response_data, (bytes, bytearray)):
            response = json.loads(response_data.decode())
        else:
            response = json.loads(str(response_data))

        # 错误响应处理
        if not response.get("success", False):
            error_msg = response.get("error", "未知服务错误")
            logger.warning(f"请求失败 | Error: {error_msg}")
            return (error_msg, 0, 0.0, "CNY")

        # 获取模型配置
        model_type = response["usage"].get("model_type", DEFAULT_MODEL)
        config = MODEL_CONFIG.get(model_type, MODEL_CONFIG[DEFAULT_MODEL])

        # 计算成本
        total_tokens = response["usage"].get("total_tokens", 0)
        total_price = total_tokens * config["token_cost"]

        return (
            response.get("answer", "未获取到有效回复"),
            total_tokens,
            round(total_price, 4),
            "CNY"
        )

    except json.JSONDecodeError:
        logger.error("响应数据解析失败")
        return ("响应格式错误", 0, 0.0, "CNY")
    except KeyError as e:
        logger.error(f"响应字段缺失: {str(e)}")
        return ("响应数据不完整", 0, 0.0, "CNY")
    except Exception as e:
        logger.error(f"响应处理异常: {str(e)}", exc_info=True)
        return ("系统处理异常", 0, 0.0, "CNY")

# 单元测试
if __name__ == "__main__":
    import asyncio

    async def main_test():
        # 测试正常请求
        normal_res = await send_dify_request("test_user", str(input("")))
        print("[正常测试]", handle_dify_response(normal_res))

        # 测试错误请求
        try:
            error_res = await send_dify_request("test_user", "违禁内容测试")
            print("[违禁词测试]", handle_dify_response(error_res))
        except Exception as e:
            print("[违禁词测试异常]", str(e))

        # 测试错误模型类型
        try:
            await send_dify_request("test_user", "测试", "invalid_model")
        except Exception as e:
            print("[错误模型测试]", str(e))

    asyncio.run(main_test())
