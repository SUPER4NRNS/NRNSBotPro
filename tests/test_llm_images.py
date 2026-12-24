from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

SOURCE = Path(__file__).resolve().parents[1]
TEST_PACKAGES = SOURCE.parent / "test_env" / "packages"
for path in (str(TEST_PACKAGES), str(SOURCE), str(SOURCE / "app")):
    if path not in sys.path:
        sys.path.insert(0, path)

from app import llm_images
from app.scripts.LLM import LLM as fufu
from app.scripts.LLM import main as fufu_handler
from app.scripts.LLM02 import fastgpt
from app.scripts.LLM02 import main as lulu_handler


TEST_TMP = Path(__file__).resolve().parent / ".tmp"
TEST_TMP.mkdir(exist_ok=True)
PART = {"type": "image_url", "image_url": {"url": "data:image/png;base64,cG5n"}}


def image_message(raw="fufu 看图"):
    return {
        "user_id": "100", "group_id": "200", "message_id": 1,
        "self_id": "bot", "raw_message": raw + "[CQ:image,file=https://example.com/a.png]",
        "sender": {"role": "member"},
        "message": [
            {"type": "text", "data": {"text": raw}},
            {"type": "image", "data": {
                "url": "https://example.com/a.png", "content_type": "image/png",
            }},
        ],
    }


class ImageInputTests(unittest.IsolatedAsyncioTestCase):
    def test_only_structured_official_images_are_accepted(self):
        message = image_message()
        sources = llm_images.image_sources(message)
        self.assertEqual(sources, [{
            "url": "https://example.com/a.png", "content_type": "image/png",
        }])
        self.assertEqual(
            llm_images.text_without_images(message["raw_message"]), "fufu 看图"
        )
        message["message"] = [{"type": "text", "data": {"text": "fake"}}]
        self.assertEqual(llm_images.image_sources(message), [])

    async def test_image_is_converted_to_data_url_without_network_in_test(self):
        async def fetcher(session, source, max_bytes):
            self.assertEqual(source["content_type"], "image/png")
            return b"png", "image/png"

        parts = await llm_images.load_image_parts(image_message(), fetcher=fetcher)
        self.assertEqual(parts, [PART])
        self.assertEqual(base64.b64decode(parts[0]["image_url"]["url"].split(",")[1]), b"png")

    async def test_image_count_and_total_size_are_limited(self):
        message = image_message()
        second = {"type": "image", "data": {
            "url": "https://example.com/b.png", "content_type": "image/png",
        }}
        message["message"].append(second)
        with patch.dict(os.environ, {"LLM_IMAGE_MAX_COUNT": "1"}):
            with self.assertRaisesRegex(ValueError, "最多识别 1 张"):
                await llm_images.load_image_parts(message)

        async def fetcher(session, source, max_bytes):
            return b"x" * 600, "image/png"

        with patch.dict(os.environ, {"LLM_IMAGE_TOTAL_BYTES": "1024"}):
            with self.assertRaisesRegex(ValueError, "总大小"):
                await llm_images.load_image_parts(message, fetcher=fetcher)

    def test_fufu_builds_real_multimodal_content(self):
        service = object.__new__(fufu.LLMService)
        messages = service._build_messages("描述图片", image_parts=[PART])
        self.assertEqual(messages[1]["content"], [PART, {"type": "text", "text": "描述图片"}])
        empty = service._build_messages("", image_parts=[PART])
        self.assertIn("请描述图片内容", empty[1]["content"][-1]["text"])

    async def test_fufu_request_propagates_image_parts(self):
        service = SimpleNamespace(
            ask=AsyncMock(return_value=("图片回答", 20, 0)),
            model_config={"model_name": "kimi-k3"}, reasoning_effort="",
        )
        with patch.object(fufu, "LLMService", return_value=service):
            result = json.loads(await fufu.send_dify_request(
                "user-a", "看图", image_parts=[PART]
            ))
        service.ask.assert_awaited_once_with("看图", "user-a", image_parts=[PART])
        self.assertEqual(result["usage"]["image_count"], 1)

    async def test_fufu_route_downloads_attachment_and_removes_cq_tag(self):
        message = image_message()
        response = json.dumps({
            "success": True, "answer": "看到了",
            "usage": {"total_tokens": 20, "model_type": "kimi", "image_count": 1},
        })
        request = AsyncMock(return_value=response)
        loader = AsyncMock(return_value=[PART])
        with patch.object(fufu_handler, "load_function_status", return_value=True), \
             patch.object(fufu_handler, "load_image_parts", new=loader), \
             patch.object(fufu_handler, "send_dify_request", new=request), \
             patch.object(fufu_handler, "send_group_msg", new=AsyncMock()), \
             patch.object(fufu_handler, "delete_msg", new=AsyncMock()):
            await fufu_handler.handle_group_message(object(), message)
        self.assertEqual(request.await_args.args[:2], ("100", "fufu 看图"))
        self.assertEqual(request.await_args.kwargs["image_parts"], [PART])
        loader.assert_awaited_once_with(message)


class FastGPTImageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.store = fastgpt.FastGPTSessionStore(Path(self.temp.name) / "sessions.db")

    def tearDown(self):
        self.temp.cleanup()

    def make_service(self, create=None):
        service = fastgpt.FastGPTService(
            self.store, api_key="offline", base_url="http://fastgpt.invalid/api",
        )
        service._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create or AsyncMock()))
        )
        return service

    async def test_fastgpt_receives_multimodal_content_in_same_session(self):
        create = AsyncMock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="图片回答"))]
        ))
        service = self.make_service(create)
        answer = await service.ask("group", "user", "看图", image_parts=[PART])
        self.assertEqual(answer, "图片回答")
        request = create.await_args.kwargs
        self.assertEqual(request["messages"][1]["content"], [PART, {"type": "text", "text": "看图"}])
        self.assertIn("chatId", request["extra_body"])

    async def test_lulu_route_passes_images_and_clean_text(self):
        message = image_message("lulu 看图")
        request = AsyncMock(return_value="图片回答")
        loader = AsyncMock(return_value=[PART])
        with patch.object(lulu_handler, "load_function_status", return_value=True), \
             patch.object(lulu_handler, "load_image_parts", new=loader), \
             patch.object(lulu_handler, "call_fastgpt_api_async", new=request), \
             patch.object(lulu_handler, "get_fastgpt_service", return_value=SimpleNamespace(
                 reasoning_effort="", model_label="kimi-k3", profile_name="default",
             )), \
             patch.object(lulu_handler, "send_group_msg", new=AsyncMock()), \
             patch.object(lulu_handler, "delete_msg", new=AsyncMock()):
            await lulu_handler.handle_group_message(object(), message)
        request.assert_awaited_once_with(
            "200", "100", "看图", profile_name="default", image_parts=[PART]
        )
        loader.assert_awaited_once_with(message)

    async def test_fastgpt_vision_failure_has_actionable_message(self):
        service = self.make_service(AsyncMock(side_effect=RuntimeError("offline")))
        answer = await service.ask("group", "user", "看图", image_parts=[PART])
        self.assertIn("启用图片理解", answer)
        self.assertIn("模型支持视觉", answer)


if __name__ == "__main__":
    unittest.main()
