from __future__ import annotations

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

from app import model_admin
from app import model_settings
from app import menu as bot_menu
from app import switch as group_switch
from app.scripts.LLM import LLM as fufu
from app.scripts.LLM02 import fastgpt
from app.scripts.LLM02 import main as lulu_handler


TEST_TMP = Path(__file__).resolve().parent / ".tmp"
TEST_TMP.mkdir(exist_ok=True)


class ModelSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.path = Path(self.temp.name) / "settings.json"
        self.store = model_settings.ModelSettingsStore(self.path)
        self.env = patch.dict(os.environ, {
            "KIMI_MODEL": "kimi-k3",
            "KIMI_REASONING_EFFORT": "",
            "FASTGPT_DEFAULT_PROFILE": "default",
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_group_settings_persist_reload_and_reset(self):
        saved = self.store.set(
            "group-a", "fufu", model="kimi-k3.1-pro",
            reasoning_effort="high", user_id="admin-a",
        )
        self.assertEqual(saved["model"], "kimi-k3.1-pro")
        self.assertEqual(saved["reasoning_effort"], "high")

        reopened = model_settings.ModelSettingsStore(self.path)
        self.assertEqual(reopened.get("group-a", "fufu")["reasoning_effort"], "high")
        self.assertEqual(reopened.get("group-a", "fufu")["updated_by"], "admin-a")
        self.assertEqual(reopened.get("group-b", "fufu")["model"], "kimi-k3")
        self.assertFalse(reopened.get("group-b", "fufu")["customized"])

        reopened.reset("group-a", "fufu")
        self.assertEqual(reopened.get("group-a", "fufu")["model"], "kimi-k3")
        self.assertFalse(reopened.get("group-a", "fufu")["customized"])

    def test_only_kimi_models_and_registered_efforts_are_accepted(self):
        with self.assertRaises(ValueError):
            self.store.set("group-a", "fufu", model="deepseek-v3")
        with self.assertRaises(ValueError):
            self.store.set("group-a", "lulu", model="not-a-profile")

        self.assertEqual(model_settings.validate_effort("kimi-k3", "HIGH"), "high")
        self.assertEqual(model_settings.validate_effort("kimi-k3", "默认"), "")
        self.assertEqual(model_settings.validate_effort("kimi-future", "default"), "")
        with self.assertRaises(ValueError):
            model_settings.validate_effort("kimi-future", "high")


class FufuReasoningTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def make_service():
        service = object.__new__(fufu.LLMService)
        service.model_config = {
            "model_name": "kimi-k3", "temperature": 1.0, "max_tokens": 100,
        }
        create = AsyncMock(return_value=SimpleNamespace())
        service.client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        return service, create

    async def test_reasoning_effort_is_only_sent_when_configured(self):
        service, create = self.make_service()
        await service._chat([], "user-a")
        self.assertNotIn("reasoning_effort", create.await_args.kwargs)

        service.reasoning_effort = "high"
        await service._chat([], "user-a")
        self.assertEqual(create.await_args.kwargs["reasoning_effort"], "high")
        self.assertEqual(create.await_args.kwargs["model"], "kimi-k3")

    def test_reasoning_content_survives_tool_message_conversion(self):
        message = SimpleNamespace(
            role="assistant", content=None, tool_calls=[],
            reasoning_content="encrypted-reasoning",
        )
        converted = fufu.LLMService._assistant_message(message)
        self.assertEqual(converted["reasoning_content"], "encrypted-reasoning")


class FastGPTProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.store = fastgpt.FastGPTSessionStore(Path(self.temp.name) / "sessions.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_profile_sessions_are_isolated_and_legacy_keys_are_preserved(self):
        profiles = {
            "kimi-k3.1-pro-high": {
                "model": "kimi-k3.1-pro",
                "app_id": "second-app",
                "reasoning_effort": "high",
            }
        }
        with patch.dict(os.environ, {"FASTGPT_PROFILES_JSON": json.dumps(profiles)}):
            default = fastgpt.FastGPTService(self.store, api_key="offline", base_url="http://invalid")
            extra = fastgpt.FastGPTService(
                self.store, api_key="offline", base_url="http://invalid",
                profile_name="kimi-k3.1-pro-high",
            )

        self.assertEqual(default._session_key("group", "user"), "group:user")
        self.assertEqual(
            extra._session_key("group", "user"),
            "kimi-k3.1-pro-high:group:user",
        )
        self.assertNotEqual(
            default._session_key("group", "user"), extra._session_key("group", "user")
        )
        self.assertEqual(extra.model, fastgpt.config.FASTGPT_MODEL)
        self.assertEqual(extra.model_label, "kimi-k3.1-pro")
        self.assertEqual(extra.reasoning_effort, "high")


class ModelAdminTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.store = model_settings.ModelSettingsStore(Path(self.temp.name) / "settings.json")
        self.sender = AsyncMock()
        self.patches = [
            patch.object(model_admin, "settings_store", self.store),
            patch.object(model_admin, "send_group_msg", self.sender),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    @staticmethod
    def message(raw, role="admin"):
        return {
            "raw_message": raw, "group_id": "group-a", "user_id": "user-a",
            "message_id": "message-a", "sender": {"role": role},
        }

    def sent_text(self):
        return self.sender.await_args.args[2]

    async def test_non_admin_cannot_change_model(self):
        with patch.object(model_admin, "is_authorized", return_value=False):
            handled = await model_admin.handle_model_admin(
                object(), self.message("llm模型 fufu kimi-k3.1-pro", role="member")
            )
        self.assertTrue(handled)
        self.assertIn("仅群主、管理员或超级管理员", self.sent_text())
        self.assertFalse(self.store.get("group-a", "fufu")["customized"])

    async def test_admin_switches_fufu_and_rejects_unknown_model(self):
        catalog = model_settings.CatalogResult(("kimi-k3", "kimi-k3.1-pro"), True)
        with patch.object(model_admin, "is_authorized", return_value=True), \
             patch.object(model_admin.model_catalog, "list_models", new=AsyncMock(return_value=catalog)):
            await model_admin.handle_model_admin(
                object(), self.message("llm模型 fufu kimi-k3.1-pro")
            )
            self.assertEqual(self.store.get("group-a", "fufu")["model"], "kimi-k3.1-pro")

            await model_admin.handle_model_admin(
                object(), self.message("llm模型 fufu kimi-not-listed")
            )
        self.assertIn("当前目录没有", self.sent_text())
        self.assertEqual(self.store.get("group-a", "fufu")["model"], "kimi-k3.1-pro")

    async def test_unknown_lulu_profile_is_not_saved(self):
        with patch.object(model_admin, "is_authorized", return_value=True):
            await model_admin.handle_model_admin(
                object(), self.message("llm模型 lulu kimi-not-configured")
            )
        self.assertIn("未配置 lulu 档案", self.sent_text())
        self.assertFalse(self.store.get("group-a", "lulu")["customized"])


class HelpMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_menu_lists_dialogue_and_model_help(self):
        sender = AsyncMock()
        with patch.object(bot_menu, "send_group_msg", new=sender):
            await bot_menu.menu(object(), "group-a", "message-a")
        text = sender.await_args.args[2]
        self.assertIn("fufu帮助 / lulu帮助", text)
        self.assertIn("llm帮助——模型管理命令（仅管理员）", text)

    async def test_fufu_help_lists_model_commands_without_calling_llm(self):
        sender = AsyncMock()
        message = {
            "group_id": "group-a", "message_id": "message-a",
            "raw_message": "fufu帮助", "self_id": "bot",
        }
        with patch.object(bot_menu, "send_group_msg", new=sender):
            await bot_menu.handle_Menu_group_message(object(), message)
        text = sender.await_args.args[2]
        self.assertIn("fufu+问题", text)
        self.assertIn("llm模型列表", text)
        self.assertIn("llm帮助", text)

    async def test_lulu_help_does_not_call_fastgpt(self):
        sender = AsyncMock()
        request = AsyncMock()
        message = {
            "user_id": "user-a", "group_id": "group-a", "message_id": "message-a",
            "raw_message": "lulu", "self_id": "bot", "sender": {"role": "member"},
        }
        with patch.object(lulu_handler, "load_function_status", return_value=True), \
             patch.object(lulu_handler, "send_group_msg", new=sender), \
             patch.object(lulu_handler, "call_fastgpt_api_async", new=request):
            await lulu_handler.handle_group_message(object(), message)
        text = sender.await_args.args[2]
        self.assertIn("lulu+问题", text)
        self.assertIn("lulu重置", text)
        self.assertIn("llm帮助", text)
        request.assert_not_awaited()

    async def test_group_switch_status_links_to_model_help(self):
        sender = AsyncMock()
        with patch.object(group_switch, "GroupSwitch", return_value={"LLM": True}), \
             patch.object(group_switch, "send_group_msg", new=sender):
            await group_switch.view_group_status(
                object(), "group-a", "groupswitch", "message-a"
            )
        text = sender.await_args.args[2]
        self.assertIn("LLM: 开", text)
        self.assertIn("llm当前 / llm模型列表 / llm帮助（仅管理员）", text)


if __name__ == "__main__":
    unittest.main()
