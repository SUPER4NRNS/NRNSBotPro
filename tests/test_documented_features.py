from __future__ import annotations

import asyncio
import importlib.util
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

SOURCE = Path(__file__).resolve().parents[1]
WORKSPACE = SOURCE.parent
APP = SOURCE / "app"
TEST_PACKAGES = WORKSPACE / "test_env" / "packages"
for path in (str(TEST_PACKAGES), str(SOURCE), str(APP)):
    if path not in sys.path:
        sys.path.insert(0, path)

TEST_TMP = Path(__file__).resolve().parent / ".tmp"
TEST_TMP.mkdir(exist_ok=True)


def _install_alibaba_stubs() -> None:
    """Allow pure routing tests to import without installing or calling the cloud SDK."""
    if importlib.util.find_spec("alibabacloud_green20220302") is not None:
        return
    green = types.ModuleType("alibabacloud_green20220302")
    green_client = types.ModuleType("alibabacloud_green20220302.client")
    green_models = types.ModuleType("alibabacloud_green20220302.models")
    green_client.Client = type("Client", (), {})
    green_models.TextModerationRequest = type("TextModerationRequest", (), {})
    tea = types.ModuleType("alibabacloud_tea_openapi")
    tea_models = types.ModuleType("alibabacloud_tea_openapi.models")
    tea_models.Config = type("Config", (), {})
    util = types.ModuleType("alibabacloud_tea_util")
    util_client = types.ModuleType("alibabacloud_tea_util.client")
    util_models = types.ModuleType("alibabacloud_tea_util.models")
    util_client.Client = type("UtilClient", (), {"equal_number": staticmethod(lambda a, b: a == b)})
    util_models.RuntimeOptions = type("RuntimeOptions", (), {})
    for name, module in {
        "alibabacloud_green20220302": green,
        "alibabacloud_green20220302.client": green_client,
        "alibabacloud_green20220302.models": green_models,
        "alibabacloud_tea_openapi": tea,
        "alibabacloud_tea_openapi.models": tea_models,
        "alibabacloud_tea_util": util,
        "alibabacloud_tea_util.client": util_client,
        "alibabacloud_tea_util.models": util_models,
    }.items():
        sys.modules[name] = module


_install_alibaba_stubs()

from app import switch as group_switch
from app.official.codec import official_to_onebot
from app.official.store import AdapterStore
from app.scripts.AliyunBanwords import ALYBW as aliyun_api
from app.scripts.AliyunBanwords import isBanWords as cloud_moderation
from app.scripts.AliyunBanwords import main as cloud_handler
from app.scripts.AliyunBanwords import whitelist as cloud_whitelist
from app.scripts.AliyunBanwords.ALYBW import TextAutoRoute
from app.scripts.BanWords import main as basic_moderation
from app.scripts.BanWords2 import isBanWords as weighted_moderation
from app.scripts.BanWords2 import BanWordsManager as weighted_store
from app.scripts.BlacklistSystem import main as blacklist
from app.scripts.GroupManager import group_management
from app.scripts.GroupManager import main as group_manager
from app.scripts.ImageGenerate import main as image_generate
from app.scripts.GetIPInfo import main as ip_info
from app.scripts.Tools import api as tools_api
from app.scripts.InviteChain import main as invite_chain
from app.scripts.LLM import LLM as deepseek
from app.scripts.LLM import main as deepseek_handler
from app.scripts.LLM02 import fastgpt
from app.scripts.LLM02 import main as lulu_handler
from app.scripts.MuteWheel import main as mute_wheel
from app.scripts.NoAddOne import main as no_add_one
from app.scripts.QASystem import main as qa
from app.scripts.QFNUTracker import monitor_announcements as notices
from app.scripts.QRCodeInspector import main as qr
from app.scripts.SoftBan import main as softban
from app.scripts.WelcomeFarewell import main as welcome_farewell
from app.official import gateway


class ModelTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def make_web_service(create):
        service = object.__new__(deepseek.LLMService)
        service.model_type = "kimi"
        service.model_config = {
            "api_key": "offline-test", "base_url": "https://api.example/v1",
            "model_name": "kimi-k3", "temperature": 1.0, "max_tokens": 100,
            "web_search": True, "web_search_formula": "moonshot/web-search:latest",
            "web_search_max_rounds": 3, "web_search_timeout": 10,
        }
        service.client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        return service

    async def test_deepseek_request_and_response_are_mocked(self):
        service = SimpleNamespace(
            ask=AsyncMock(return_value=("离线回答", 17, 0)),
        )
        with patch.object(deepseek, "LLMService", return_value=service):
            raw = await deepseek.send_dify_request("user-a", "问题")
        result = json.loads(raw)
        self.assertTrue(result["success"])
        self.assertEqual(result["answer"], "离线回答")
        service.ask.assert_awaited_once_with("问题", "user-a")
        answer, tokens, _, currency = deepseek.handle_dify_response(raw)
        self.assertEqual((answer, tokens, currency), ("离线回答", 17, "CNY"))

    async def test_fufu_route_does_not_call_fastgpt(self):
        message = {
            "user_id": "100", "group_id": "200", "message_id": 1,
            "self_id": "bot", "raw_message": "fufu 你好",
            "sender": {"role": "member"},
        }
        with patch.object(deepseek_handler, "load_function_status", return_value=True), \
             patch.object(deepseek_handler, "send_dify_request", new=AsyncMock(return_value=json.dumps({
                 "success": True, "answer": "fufu回答",
                 "usage": {"total_tokens": 1, "model_type": "kimi", "web_search_count": 1},
             }))) as request, \
             patch.object(deepseek_handler, "send_group_msg", new=AsyncMock()) as sender, \
             patch.object(deepseek_handler, "delete_msg", new=AsyncMock()), \
             patch.object(lulu_handler, "call_fastgpt_api_async", new=AsyncMock()) as fastgpt_request:
            await deepseek_handler.handle_group_message(object(), message)
        self.assertEqual(request.await_count, 1)
        fastgpt_request.assert_not_awaited()
        response_text = sender.await_args.args[2][1]["data"]["text"]
        self.assertIn(
            f"当前模型：{deepseek.MODEL_CONFIG['kimi']['model_name']}", response_text
        )
        self.assertNotIn("DeepSeek-V3/R1", response_text)
        self.assertIn("本次联网搜索：1 次", response_text)

    def test_fufu_defaults_to_kimi_without_hardcoded_key(self):
        self.assertEqual(deepseek.DEFAULT_MODEL, "kimi")
        self.assertEqual(deepseek.MODEL_CONFIG["kimi"]["model_name"], "kimi-k3")
        self.assertEqual(deepseek.MODEL_CONFIG["kimi"]["temperature"], 1.0)
        self.assertEqual(deepseek.MODEL_CONFIG["deepseek"]["api_key"], "")
        self.assertIn("平台开放的机器人 API 接口", deepseek.SYSTEM_PROMPT)
        for restricted_name in ("腾讯", "QQ", "NapCat"):
            self.assertNotIn(restricted_name, deepseek.SYSTEM_PROMPT)

    def test_fufu_resolves_new_year_and_protects_ticket_queries(self):
        now = datetime(2026, 12, 23, 5, 21, tzinfo=deepseek.CHINA_TZ)
        context = deepseek._temporal_context(now)
        self.assertIn("2026-12-23 05:21", context)
        self.assertIn("2027 年 1 月 1 日", context)
        service = self.make_web_service(AsyncMock())
        with patch.object(deepseek, "datetime") as datetime_mock:
            datetime_mock.now.return_value = now
            messages = service._build_messages("fufu 查一下元旦回家的火车")
        self.assertIn(context, messages[0]["content"])
        self.assertIn("缺少出发地或目的地时先简短追问", deepseek.WEB_SEARCH_PROMPT)
        self.assertIn("固定列车时刻表不等于指定日期的实时余票", deepseek.WEB_SEARCH_PROMPT)
        self.assertIn("2026 年 12 月 28 日起实施新运行图", deepseek.WEB_SEARCH_PROMPT)
        self.assertIn("T 字头可指最高时速 300 公里动车组", deepseek.WEB_SEARCH_PROMPT)
        self.assertIn("不得把调图前的信息外推到调图后", deepseek.WEB_SEARCH_PROMPT)

    async def test_fufu_web_search_tool_loop_and_source_response(self):
        call = SimpleNamespace(
            id="search-1", type="function",
            function=SimpleNamespace(name="web_search", arguments='{"query":"Kimi 最新模型"}'),
        )
        first = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                role="assistant", content=None, tool_calls=[call],
            ))],
            usage=SimpleNamespace(total_tokens=10),
        )
        final = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                role="assistant", content="最新回答\n来源：示例 https://example.com/news", tool_calls=[],
            ))],
            usage=SimpleNamespace(total_tokens=20),
        )
        create = AsyncMock(side_effect=[first, final])
        service = self.make_web_service(create)
        fiber = AsyncMock(return_value={
            "status": "succeeded", "context": {"output": "搜索证据"},
        })
        with patch.object(service, "_get_web_search_tools", new=AsyncMock(return_value=[{"type": "function"}])), \
             patch.object(service, "_formula_request", new=fiber):
            answer, tokens, search_count = await service.ask("fufu Kimi 最新模型", "user-a")

        self.assertIn("https://example.com/news", answer)
        self.assertEqual((tokens, search_count), (30, 1))
        self.assertEqual(create.await_args_list[0].kwargs["tool_choice"], "auto")
        messages = create.await_args_list[1].kwargs["messages"]
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertEqual(messages[-1]["tool_call_id"], "search-1")
        self.assertEqual(messages[-1]["content"], "搜索证据")
        self.assertEqual(fiber.await_args.args[2]["name"], "web_search")

    async def test_fufu_web_search_failure_falls_back_to_plain_answer(self):
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="普通回答"))],
            usage=SimpleNamespace(total_tokens=8),
        )
        service = self.make_web_service(AsyncMock(return_value=response))
        with patch.object(
            service, "_get_web_search_tools", new=AsyncMock(side_effect=RuntimeError("offline"))
        ):
            answer, tokens, search_count = await service.ask("fufu 你好", "user-a")
        self.assertIn("普通回答", answer)
        self.assertIn("未联网回答", answer)
        self.assertEqual((tokens, search_count), (8, 0))

    async def test_lulu_route_uses_fastgpt_without_real_http(self):
        message = {
            "user_id": "100", "group_id": "200", "message_id": 1,
            "self_id": "bot", "raw_message": "lulu 你好",
            "sender": {"role": "member"},
        }
        with patch.object(lulu_handler, "load_function_status", return_value=True), \
             patch.object(lulu_handler, "call_fastgpt_api_async", new=AsyncMock(return_value="lulu回答")) as request, \
             patch.object(lulu_handler, "send_group_msg", new=AsyncMock()), \
             patch.object(lulu_handler, "delete_msg", new=AsyncMock()), \
             patch.object(deepseek_handler, "send_dify_request", new=AsyncMock()) as fufu:
            await lulu_handler.handle_group_message(object(), message)
        request.assert_awaited_once_with("200", "100", "你好", profile_name="default")
        fufu.assert_not_awaited()

    async def test_lulu_reset_only_resets_current_group_user(self):
        message = {
            "user_id": "100", "group_id": "200", "message_id": 1,
            "self_id": "bot", "raw_message": "lulu重置",
            "sender": {"role": "member"},
        }
        reset = unittest.mock.Mock()
        with patch.object(lulu_handler, "load_function_status", return_value=True), \
             patch.object(lulu_handler, "reset_fastgpt_session", new=reset), \
             patch.object(lulu_handler, "call_fastgpt_api_async", new=AsyncMock()) as request, \
             patch.object(lulu_handler, "send_group_msg", new=AsyncMock()):
            await lulu_handler.handle_group_message(object(), message)
        reset.assert_called_once_with("200", "100", profile_name="default")
        request.assert_not_awaited()

    def test_input_sanitization(self):
        self.assertEqual(deepseek.LLMService._sanitize_input("  你好  "), "你好")
        with self.assertRaises(ValueError):
            deepseek.LLMService._sanitize_input("暴力")
        limited = deepseek.LLMService._sanitize_input("x" * 2001)
        self.assertEqual(len(limited), 2003)
        self.assertTrue(limited.endswith("..."))


class FastGPTServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.store = fastgpt.FastGPTSessionStore(Path(self.temp.name) / "sessions.db")

    async def asyncTearDown(self):
        self.temp.cleanup()

    def make_service(self):
        service = fastgpt.FastGPTService(
            self.store,
            api_key="offline-key",
            base_url="http://fastgpt.invalid/api",
            model="fastgpt",
            app_id="offline-app",
        )
        create = AsyncMock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="知识库回答"))]
        ))
        service._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        return service, create

    async def test_sessions_persist_and_are_isolated_by_group_user(self):
        service, create = self.make_service()
        self.assertEqual(await service.ask("group-a", "user-a", "第一问"), "知识库回答")
        first_body = create.await_args.kwargs["extra_body"]
        messages = create.await_args.kwargs["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("平台开放的机器人 API 接口", messages[0]["content"])
        for restricted_name in ("腾讯", "QQ", "NapCat"):
            self.assertNotIn(restricted_name, messages[0]["content"])
        self.assertEqual(messages[1], {"role": "user", "content": "第一问"})
        await service.ask("group-a", "user-a", "第二问")
        self.assertEqual(create.await_args.kwargs["extra_body"]["chatId"], first_body["chatId"])
        self.assertEqual(first_body["appId"], "offline-app")
        self.assertNotIn("customUid", first_body)

        await service.ask("group-b", "user-a", "另一个群")
        other_body = create.await_args.kwargs["extra_body"]
        self.assertNotEqual(other_body["chatId"], first_body["chatId"])
        self.assertNotIn("customUid", other_body)

        reopened, reopened_create = self.make_service()
        await reopened.ask("group-a", "user-a", "重启后的追问")
        self.assertEqual(
            reopened_create.await_args.kwargs["extra_body"]["chatId"],
            first_body["chatId"],
        )

    async def test_reset_creates_a_new_chat_id(self):
        service, create = self.make_service()
        await service.ask("group", "user", "第一问")
        old_chat_id = create.await_args.kwargs["extra_body"]["chatId"]
        service.reset("group", "user")
        await service.ask("group", "user", "新会话")
        self.assertNotEqual(create.await_args.kwargs["extra_body"]["chatId"], old_chat_id)

    async def test_missing_configuration_returns_safe_error(self):
        service = fastgpt.FastGPTService(self.store, api_key="", base_url="")
        answer = await service.ask("group", "user", "问题")
        self.assertIn("暂时不可用", answer)
        self.assertNotIn("offline-key", answer)


class KnowledgeBaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.root = Path(self.temp.name)
        self.db_patch = patch.object(qa, "get_db_path", side_effect=lambda group: str(self.root / f"{group}.db"))
        self.db_patch.start()
        qa.init_db("group-a")
        qa.init_db("group-b")

    async def asyncTearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    async def test_crud_exact_matching_and_group_isolation(self):
        self.assertTrue(await qa.add_or_update_qa_pair("group-a", "图书馆开放时间", "八点至二十二点"))
        self.assertTrue(await qa.add_or_update_qa_pair("group-b", "图书馆开放时间", "另一个群的答案"))
        self.assertEqual((await qa.list_QASystem("group-a"))[0][1], "八点至二十二点")
        self.assertTrue(await qa.add_or_update_qa_pair("group-a", "图书馆开放时间", "更新后的答案"))
        self.assertEqual(len(await qa.list_QASystem("group-a")), 1)
        sender = AsyncMock()
        with patch.object(qa, "load_switch", return_value=True), patch.object(qa, "send_group_msg", new=sender):
            matched = await qa.identify_question(object(), "group-a", 9, "图书馆开放时间")
        self.assertTrue(matched)
        self.assertIn("更新后的答案", sender.await_args.args[2])
        self.assertTrue(await qa.delete_qa_pair("group-a", "图书馆开放时间"))
        self.assertEqual(await qa.list_QASystem("group-a"), [])
        self.assertEqual(len(await qa.list_QASystem("group-b")), 1)

    async def test_legacy_databases_remain_read_only_and_queryable(self):
        # Public clones contain no real group databases; use synthetic legacy rows.
        await qa.add_or_update_qa_pair("group-a", "示例问题", "示例回答")
        paths = sorted(self.root.glob("*.db"))
        self.assertEqual(len(paths), 2)
        populated = 0
        rows = 0
        for path in paths:
            uri = f"file:{path.as_posix()}?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as connection:
                connection.execute("PRAGMA query_only=ON")
                count = connection.execute("SELECT COUNT(*) FROM QASystem").fetchone()[0]
            rows += count
            populated += bool(count)
        self.assertGreater(populated, 0)
        self.assertGreater(rows, 0)


class ModerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_group_warnings_never_echo_blocked_content(self):
        blocked_word = "绝密违禁词"
        raw_message = f"请勿复述这段原文：{blocked_word}"
        message = {
            "message_id": 7,
            "raw_message": raw_message,
            "sender": {"user_id": "member", "role": "member"},
        }
        basic_sender = AsyncMock()
        with patch.object(basic_moderation, "load_BanWords_switch", return_value=True), \
             patch.object(basic_moderation, "load_BanWords", return_value=[blocked_word]), \
             patch.object(basic_moderation, "load_switch", return_value=False), \
             patch.object(basic_moderation, "delete_msg", new=AsyncMock(return_value={})), \
             patch.object(basic_moderation, "set_group_ban", new=AsyncMock(return_value={})), \
             patch.object(basic_moderation, "send_group_msg", new=basic_sender):
            matched = await basic_moderation.check_BanWords(object(), "group", message)
        self.assertTrue(matched)
        basic_warning = basic_sender.await_args.args[2]
        self.assertIn("后台查询日志", basic_warning)
        self.assertIn("你干嘛~哈哈~哎呦", basic_warning)
        self.assertNotIn(blocked_word, basic_warning)
        self.assertNotIn(raw_message, basic_warning)

        cloud_sender = AsyncMock()
        with patch.object(TextAutoRoute, "bwalyplus", return_value=True), \
             patch.object(cloud_moderation, "delete_msg", new=AsyncMock(return_value={})), \
             patch.object(cloud_moderation, "set_group_ban", new=AsyncMock(return_value={})), \
             patch.object(cloud_moderation, "send_group_msg", new=cloud_sender):
            handled = await cloud_moderation.is_ban_words(
                object(), "group", "member", raw_message, 7
            )
        self.assertTrue(handled)
        cloud_warning = cloud_sender.await_args.args[2]
        self.assertIn("后台查询日志", cloud_warning)
        self.assertIn("你干嘛~哈哈~哎呦", cloud_warning)
        self.assertNotIn(blocked_word, cloud_warning)
        self.assertNotIn(raw_message, cloud_warning)

    async def test_weighted_admin_notifications_never_echo_blocked_content(self):
        blocked_word = "绝密违禁词"
        raw_message = f"请勿转发这段原文：{blocked_word}"
        private = AsyncMock()
        with patch.object(weighted_moderation, "get_default_ban_words", return_value={blocked_word: 11}), \
             patch.object(weighted_moderation, "get_ban_words", return_value={}), \
             patch.object(weighted_moderation, "owner_id", ["owner"]), \
             patch.object(weighted_moderation, "delete_msg", new=AsyncMock(return_value={})), \
             patch.object(weighted_moderation, "set_group_ban", new=AsyncMock(return_value={})), \
             patch.object(weighted_moderation, "send_private_msg", new=private), \
             patch.object(weighted_moderation.asyncio, "sleep", new=AsyncMock()):
            await weighted_moderation.is_ban_words(
                object(), "group", "member", raw_message, 7
            )
        notifications = [call.args[2] for call in private.await_args_list]
        self.assertTrue(any("后台查询日志" in text for text in notifications))
        self.assertTrue(any("你干嘛~哈哈~哎呦" in text for text in notifications))
        for text in notifications:
            self.assertNotIn(blocked_word, text)
            self.assertNotIn(raw_message, text)

    async def test_aliyun_user_whitelist_management_and_permissions(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp) / "adapter")
            sender = AsyncMock()

            def message(command, event_id, role="admin"):
                return official_to_onebot({
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "id": event_id, "group_openid": "group-openid", "content": command,
                        "author": {"member_openid": "operator-openid", "member_role": role},
                        "mentions": [{"member_openid": "member-openid", "scope": "single"}],
                    },
                }, store, "bot")

            with patch.object(cloud_whitelist, "DATA_DIR", temp), \
                 patch.object(cloud_handler, "send_group_msg", new=sender), \
                 patch.object(cloud_handler, "load_function_status", return_value=False):
                await cloud_handler.handle_group_message(
                    object(), message("alywadd<@member-openid>", "whitelist-add")
                )
                self.assertEqual(cloud_whitelist.load_user_whitelist("group-openid"), ["member-openid"])

                await cloud_handler.handle_group_message(
                    object(), message("alywlist", "whitelist-list")
                )
                self.assertIn("member-openid", sender.await_args.args[2])

                await cloud_handler.handle_group_message(
                    object(), message("alywrm<@member-openid>", "whitelist-member-remove", "member")
                )
                self.assertIn("仅群主或管理员", sender.await_args.args[2])
                self.assertIn("member-openid", cloud_whitelist.load_user_whitelist("group-openid"))

                await cloud_handler.handle_group_message(
                    object(), message("alywrm<@member-openid>", "whitelist-remove")
                )
                self.assertEqual(cloud_whitelist.load_user_whitelist("group-openid"), [])

    async def test_aliyun_whitelisted_member_skips_api_and_sanctions(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            with patch.object(cloud_whitelist, "DATA_DIR", temp):
                cloud_whitelist.add_whitelist_user("group", "member")
                check = unittest.mock.Mock(return_value=True)
                delete = AsyncMock()
                mute = AsyncMock()
                with patch.object(TextAutoRoute, "bwalyplus", check), \
                     patch.object(cloud_moderation, "delete_msg", new=delete), \
                     patch.object(cloud_moderation, "set_group_ban", new=mute):
                    handled = await cloud_moderation.is_ban_words(
                        object(), "group", "member", "待检测文本", 123
                    )
            self.assertFalse(handled)
            check.assert_not_called()
            delete.assert_not_awaited()
            mute.assert_not_awaited()

    async def test_aliyun_official_bot_sender_is_auto_exempt(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            message = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "other-bot-message", "group_openid": "group-openid",
                    "content": "其他机器人待检测消息",
                    "author": {
                        "member_openid": "other-bot-openid", "member_role": "member", "bot": True,
                    },
                },
            }, store, "bot")
            self.assertIs(message["sender"]["bot"], True)
            check = unittest.mock.Mock(return_value=True)
            delete = AsyncMock()
            mute = AsyncMock()
            with patch.object(cloud_handler, "load_function_status", return_value=True), \
                 patch.object(TextAutoRoute, "bwalyplus", check), \
                 patch.object(cloud_moderation, "delete_msg", new=delete), \
                 patch.object(cloud_moderation, "set_group_ban", new=mute):
                await cloud_handler.handle_group_message(object(), message)
            check.assert_not_called()
            delete.assert_not_awaited()
            mute.assert_not_awaited()

    async def test_aliyun_comment_professional_contract_without_api(self):
        call = unittest.mock.Mock(return_value=SimpleNamespace(
            status_code=200,
            body=SimpleNamespace(
                code=200,
                data=SimpleNamespace(risk_level="none"),
            ),
        ))
        client = SimpleNamespace(text_moderation_plus_with_options=call)
        with patch.object(aliyun_api, "Client", return_value=client):
            risk = aliyun_api.TextAutoRoute.bwaly("正常校园讨论")
        self.assertEqual(risk, "none")
        request = call.call_args.args[0]
        self.assertIsInstance(request, aliyun_api.models.TextModerationPlusRequest)
        self.assertEqual(request.service, "comment_detection_pro")
        self.assertEqual(call.call_count, 1)

    async def test_weighted_words_threshold_and_no_match(self):
        async def run(text):
            delete = AsyncMock()
            ban = AsyncMock()
            private = AsyncMock()
            with patch.object(weighted_moderation, "get_default_ban_words", return_value={"代\\s*写": 6, "考试": 5}), \
                 patch.object(weighted_moderation, "get_ban_words", return_value={}), \
                 patch.object(weighted_moderation, "delete_msg", new=delete), \
                 patch.object(weighted_moderation, "set_group_ban", new=ban), \
                 patch.object(weighted_moderation, "send_private_msg", new=private), \
                 patch.object(weighted_moderation, "owner_id", []), \
                 patch.object(weighted_moderation.asyncio, "sleep", new=AsyncMock()):
                await weighted_moderation.is_ban_words(object(), "group", "user", text, 7)
            return delete, ban, private

        delete, ban, private = await run("代 写 考试")
        delete.assert_awaited_once()
        ban.assert_awaited_once_with(unittest.mock.ANY, "group", "user", 600)
        private.assert_not_awaited()
        delete, ban, private = await run("正常讨论")
        delete.assert_not_awaited()
        ban.assert_not_awaited()
        private.assert_not_awaited()

    async def test_official_mention_reaches_legacy_ban_duration(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            event = {
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "ban-target-message",
                    "group_openid": "group-openid",
                    "content": "ban<@target-openid> 5",
                    "author": {"member_openid": "admin-openid", "member_role": "admin"},
                    "mentions": [{"member_openid": "target-openid", "scope": "single"}],
                },
            }
            message = official_to_onebot(event, store, "bot")
            ban = AsyncMock()
            with patch.object(group_management, "set_group_ban", new=ban):
                await group_management.ban_user(
                    object(), "group-openid", message["message"], "bot", "admin-openid"
                )
            ban.assert_awaited_once_with(
                unittest.mock.ANY, "group-openid", "target-openid", 5
            )

    async def test_banyou_recognizes_current_bot_member_openid(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            message = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "banyou-self", "group_openid": "group-openid",
                    "content": "banyou<@bot-member-openid>",
                    "author": {"member_openid": "member-openid", "member_role": "member"},
                    "mentions": [{
                        "member_openid": "bot-member-openid", "scope": "single", "is_you": True,
                    }],
                },
            }, store, "ready-user-id")
            self.assertEqual(message["self_id"], "ready-user-id")
            self.assertEqual(message["self_member_id"], "bot-member-openid")
            self.assertEqual(message["self_member_openid"], "bot-member-openid")
            sender = AsyncMock()
            ban = AsyncMock()
            with patch.object(group_management, "send_group_msg", new=sender), \
                 patch.object(group_management, "set_group_ban", new=ban):
                await group_manager.handle_GroupManager_group_message(object(), message)
            self.assertIn("禁我干什么", sender.await_args.args[2])
            ban.assert_not_awaited()

    async def test_admin_can_manage_persistent_banyou_dads(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp) / "adapter")
            sender = AsyncMock()
            ban = AsyncMock(return_value={})

            def message(command, event_id, role="admin"):
                return official_to_onebot({
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "id": event_id, "group_openid": "group-openid", "content": command,
                        "author": {"member_openid": "operator-openid", "member_role": role},
                        "mentions": [{"member_openid": "dad-openid", "scope": "single"}],
                    },
                }, store, "bot")

            with patch.object(group_management, "BAN_RECORDS", temp), \
                 patch.object(group_manager, "send_group_msg", new=sender), \
                 patch.object(group_management, "send_group_msg", new=sender), \
                 patch.object(group_management, "set_group_ban", new=ban):
                await group_manager.handle_GroupManager_group_message(
                    object(), message("setdad<@dad-openid>", "set-dad")
                )
                self.assertIn("dad-openid", group_management.load_banyou_dads("group-openid"))

                await group_manager.handle_GroupManager_group_message(
                    object(), message("dadlist", "list-dads")
                )
                self.assertIn("dad-openid", sender.await_args.args[2])

                await group_manager.handle_GroupManager_group_message(
                    object(), message("banyou<@dad-openid>", "ban-dad")
                )
                self.assertIn("禁我爹干什么", sender.await_args.args[2])
                ban.assert_awaited_once_with(
                    unittest.mock.ANY, "group-openid", "operator-openid", 60
                )

                await group_manager.handle_GroupManager_group_message(
                    object(), message("deldad<@dad-openid>", "delete-dad")
                )
                self.assertNotIn("dad-openid", group_management.load_banyou_dads("group-openid"))

    async def test_member_cannot_change_banyou_dads(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp) / "adapter")
            message = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "member-set-dad", "group_openid": "group-openid",
                    "content": "setdad<@dad-openid>",
                    "author": {"member_openid": "member-openid", "member_role": "member"},
                    "mentions": [{"member_openid": "dad-openid", "scope": "single"}],
                },
            }, store, "bot")
            sender = AsyncMock()
            with patch.object(group_management, "BAN_RECORDS", temp), \
                 patch.object(group_manager, "send_group_msg", new=sender):
                await group_manager.handle_GroupManager_group_message(object(), message)
                self.assertNotIn("dad-openid", group_management.load_banyou_dads("group-openid"))
            self.assertIn("仅群主或管理员", sender.await_args.args[2])

    async def test_group_switch_lists_unset_keys_and_preserves_saved_values(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            with open(Path(temp) / "group.json", "w", encoding="utf-8") as file:
                json.dump({"LLM": True, "遗留开关": True}, file)
            sender = AsyncMock()
            with patch.object(group_switch, "SWITCH_DATA_DIR", temp), \
                 patch.object(group_switch, "send_group_msg", new=sender):
                status = group_switch.GroupSwitch("group")
                self.assertEqual(set(group_switch.ACTIVE_SWITCH_KEYS) - set(status), set())
                self.assertIs(status["LLM"], True)
                self.assertIs(status["TimeAwareGreetings"], False)
                self.assertIs(status["遗留开关"], True)
                empty_status = group_switch.GroupSwitch("new-group")
                self.assertTrue(all(not value for value in empty_status.values()))

                await group_switch.view_group_status(
                    object(), "group", "groupswitch", 123
                )
            response = sender.await_args.args[2]
            self.assertIn("LLM: 开", response)
            self.assertIn("TimeAwareGreetings: 关", response)
            self.assertIn("QFNU教务处监控: 关", response)
            self.assertIn("遗留开关: 开", response)

    async def test_aliyun_risk_mapping_and_chunking_without_api(self):
        for risk in ("high", "medium", "low"):
            with self.subTest(risk=risk), patch.object(TextAutoRoute, "bwaly", return_value=risk):
                self.assertTrue(TextAutoRoute.bwalyplus0("文本 https://example.com"))
        with patch.object(TextAutoRoute, "bwaly", return_value=None):
            self.assertFalse(TextAutoRoute.bwalyplus0("正常文本"))
        with patch.object(TextAutoRoute, "bwalyplus0", side_effect=[False, True]) as check:
            self.assertTrue(TextAutoRoute.bwalyplus("x" * 600))
            self.assertEqual(check.call_count, 2)

    def test_qr_detection_with_generated_local_sample(self):
        import cv2
        import numpy as np

        encoder = cv2.QRCodeEncoder_create()
        image = encoder.encode("https://example.com/offline-test")
        image = cv2.copyMakeBorder(image, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
        encoded, buffer = cv2.imencode(".png", image)
        self.assertTrue(encoded)
        self.assertTrue(qr.detect_qr_code(buffer.tobytes()))
        blank = np.full((240, 240, 3), 255, dtype=np.uint8)
        encoded, buffer = cv2.imencode(".png", blank)
        self.assertTrue(encoded)
        self.assertFalse(qr.detect_qr_code(buffer.tobytes()))


class GovernanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.root = Path(self.temp.name)
        self.patches = [
            patch.object(invite_chain, "DATA_DIR", str(self.root / "invite")),
            patch.object(blacklist, "DATA_DIR", str(self.root / "blacklist")),
            patch.object(softban, "DATA_DIR", str(self.root / "softban")),
        ]
        for item in self.patches:
            item.start()
        for folder in ("invite", "blacklist", "softban"):
            (self.root / folder).mkdir()

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    async def test_invite_chain_and_blacklist_local_persistence(self):
        with patch.object(invite_chain, "load_function_status", return_value=True):
            await invite_chain.save_invite_chain("group", "new-user", "inviter")
            await invite_chain.save_invite_chain("group", "second-user", "inviter")
            invited = invite_chain.get_invited_users("group", "inviter")
        self.assertEqual(set(invited.split(",")), {"new-user", "second-user"})
        blacklist.add_to_blacklist("group", "new-user")
        self.assertTrue(blacklist.is_blacklisted("group", "new-user"))
        self.assertTrue(blacklist.remove_from_blacklist("group", "new-user"))
        self.assertFalse(blacklist.is_blacklisted("group", "new-user"))

    async def test_blacklist_commands_accept_official_openid_mentions(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))

            def message(command, message_id):
                return official_to_onebot({
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "id": message_id,
                        "group_openid": "group-openid",
                        "content": command,
                        "author": {"member_openid": "admin-openid", "member_role": "admin"},
                        "mentions": [{
                            "member_openid": "target-openid",
                            "member_nickname": "测试成员",
                            "scope": "single",
                        }],
                    },
                }, store, "bot")

            kick = AsyncMock()
            reply = AsyncMock()
            with patch.object(blacklist, "set_group_kick", new=kick), \
                 patch.object(blacklist, "send_group_msg", new=reply):
                await blacklist.handle_blacklist_group_message(
                    object(), message("Bladd<@target-openid>", "blacklist-add")
                )
                self.assertEqual(blacklist.read_blacklist("group-openid"), ["target-openid"])
                kick.assert_awaited_once_with(
                    unittest.mock.ANY, "group-openid", "target-openid"
                )

                await blacklist.handle_blacklist_group_message(
                    object(), message("blcheck<@target-openid>", "blacklist-check")
                )
                self.assertIn("用户target-openid在黑名单中", reply.await_args.args[2])

                await blacklist.handle_blacklist_group_message(
                    object(), message("blrm<@target-openid>", "blacklist-remove")
                )
                self.assertFalse(blacklist.is_blacklisted("group-openid", "target-openid"))

            kick.assert_awaited_once()
            self.assertEqual(blacklist.extract_target_user_ids("bladd123456"), ["123456"])

    async def test_softban_storage_and_recall_action(self):
        softban.add_SoftBan_user("group", "target")
        self.assertIn("target", softban.load_SoftBan_users("group"))
        recall = AsyncMock()
        message = {
            "user_id": "target", "group_id": "group", "raw_message": "hello",
            "message_id": 4, "sender": {"role": "member"},
        }
        with patch.object(softban, "delete_msg", new=recall):
            await softban.handle_SoftBan_group_message(object(), message)
        recall.assert_awaited_once_with(unittest.mock.ANY, "4")
        softban.remove_SoftBan_user("group", "target")
        self.assertNotIn("target", softban.load_SoftBan_users("group"))


class RecoveredPluginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.root = Path(self.temp.name)
        self.patches = [
            patch.object(welcome_farewell, "DATA_DIR", str(self.root / "welcome")),
            patch.object(welcome_farewell, "DB_PATH", str(self.root / "welcome" / "events.db")),
            patch.object(softban, "DATA_DIR", str(self.root / "softban")),
            patch.object(mute_wheel, "DATA_DIR", str(self.root / "mute-wheel")),
        ]
        for item in self.patches:
            item.start()
        for folder in ("welcome", "softban", "mute-wheel"):
            (self.root / folder).mkdir()

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    async def test_welcome_notice_persists_join_and_sends_openid_text(self):
        sender = AsyncMock()
        message = {
            "post_type": "notice", "notice_type": "group_increase", "sub_type": "approve",
            "group_id": "group-openid", "user_id": "A" * 32,
        }
        with patch.object(welcome_farewell, "load_status", return_value=True), \
             patch.object(welcome_farewell, "is_blacklisted", return_value=False), \
             patch.object(welcome_farewell, "send_group_msg", new=sender):
            await welcome_farewell.handle_WelcomeFarewell_group_notice(object(), message)
        self.assertIsNotNone(welcome_farewell.load_join_time("group-openid", "A" * 32))
        text = sender.await_args.args[2]
        self.assertIn("A" * 32, text)
        self.assertIn("入群时间", text)
        self.assertNotIn("[CQ:at", text)

    async def test_softban_openid_commands_persist_and_remove(self):
        openid = "B" * 32
        sender = AsyncMock()
        message = {
            "user_id": "admin", "group_id": "group", "message_id": 8,
            "raw_message": f"sbadd[CQ:at,qq={openid}]", "sender": {"role": "admin"},
        }
        with patch.object(softban, "send_group_msg", new=sender):
            await softban.handle_SoftBan_group_message(object(), message)
            self.assertEqual(softban.load_SoftBan_users("group"), [openid])
            message["raw_message"] = f"sbrm {openid.lower()}"
            await softban.handle_SoftBan_group_message(object(), message)
        self.assertEqual(softban.load_SoftBan_users("group"), [])

    async def test_mute_wheel_failure_does_not_report_success_or_reset_probability(self):
        message = {
            "user_id": "member", "group_id": "group", "message_id": 9,
            "raw_message": "普通消息", "sender": {"role": "member"},
        }
        ban = AsyncMock(return_value=None)
        sender = AsyncMock()
        reset = unittest.mock.Mock()
        with patch.object(mute_wheel, "load_function_status", return_value=True), \
             patch.object(mute_wheel.random, "random", return_value=0.0), \
             patch.object(mute_wheel.random, "randint", return_value=5), \
             patch.object(mute_wheel, "set_group_ban", new=ban), \
             patch.object(mute_wheel, "reset_probability", new=reset), \
             patch.object(mute_wheel, "send_group_msg", new=sender):
            await mute_wheel.handle_MuteWheel_group_message(object(), message)
        ban.assert_awaited_once_with(unittest.mock.ANY, "group", "member", 5)
        reset.assert_not_called()
        self.assertIn("禁言失败", sender.await_args.args[2])
        self.assertNotIn("命中", sender.await_args.args[2])

    async def test_no_add_one_only_interrupts_second_consecutive_repeat(self):
        no_add_one.group_states.clear()
        self.assertIsNone(no_add_one.process_message("group", "复读内容"))
        with patch.object(no_add_one.random, "sample", return_value=list("打断复读")):
            self.assertEqual(no_add_one.process_message("group", "复读内容"), "打断复读")
        self.assertIsNone(no_add_one.process_message("group", "另一条消息"))

    async def test_official_scheduler_survives_a_failed_round_and_runs_again(self):
        start = AsyncMock(side_effect=[RuntimeError("offline failure"), None])
        sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
        with patch("app.scripts.QFNUTracker.main.start_qfnu_tracker", new=start), \
             patch.object(gateway.asyncio, "sleep", new=sleep):
            with self.assertRaises(asyncio.CancelledError):
                await gateway._plugin_scheduler(object())
        self.assertEqual(start.await_count, 2)
        self.assertEqual(sleep.await_args_list[-1].args, (60,))


class RecoveryRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_image_generators_use_available_bundled_fonts(self):
        from PIL import Image

        bundled = image_generate.resolve_font("missing-win-font", "missing-linux-font")
        self.assertTrue(Path(bundled).is_file())
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp, \
             patch.object(image_generate, "OUTPUT_DIR", temp):
            generators = (
                image_generate.add_text_kf,
                image_generate.add_text_up_hand,
                image_generate.add_text_welcome_party,
            )
            for generator in generators:
                with self.subTest(generator=generator.__name__):
                    output = Path(generator("验收"))
                    self.assertTrue(output.is_file())
                    self.assertGreater(output.stat().st_size, 1000)
                    with Image.open(output) as image:
                        image.verify()

    async def test_ip_query_primary_and_fallback_contracts(self):
        primary = {
            "success": True, "ip": "1.1.1.1", "country": "Australia",
            "region": "Queensland", "city": "Brisbane", "latitude": -27.4,
            "longitude": 153.0, "timezone": {"id": "Australia/Brisbane"},
            "connection": {"asn": 13335, "isp": "Cloudflare"},
        }
        with patch.object(tools_api, "_resolve_ip", new=AsyncMock(return_value="1.1.1.1")), \
             patch.object(tools_api, "_request_json", new=AsyncMock(return_value=primary)) as request:
            result = await tools_api.fetch_ip_info("1.1.1.1")
        self.assertIn("Cloudflare", result["result"]["disp"])
        self.assertIn("Australia/Brisbane", result["result"]["disp"])
        request.assert_awaited_once()

        fallback = {
            "ip": "1.1.1.1", "country_name": "Australia", "city": "Brisbane",
            "org": "Cloudflare", "timezone": "Australia/Brisbane",
        }
        with patch.object(tools_api, "_resolve_ip", new=AsyncMock(return_value="1.1.1.1")), \
             patch.object(tools_api, "_request_json", new=AsyncMock(side_effect=[RuntimeError("down"), fallback])) as request:
            result = await tools_api.fetch_ip_info("1.1.1.1")
        self.assertIn("Cloudflare", result["result"]["disp"])
        self.assertEqual(request.await_count, 2)

    async def test_delivery_prefix_and_response_mapping_without_api(self):
        response = {
            "status": "200", "state": "3",
            "data": [{"time": "2026-12-23 04:00:00", "context": "测试轨迹"}],
        }
        request = AsyncMock(return_value=response)
        with patch.object(tools_api, "_request_json", new=request):
            result = await tools_api.fetch_delivery_info("SF1234567890123")
        self.assertEqual(result["result"]["status"], "已签收")
        self.assertEqual(result["result"]["info"][0]["context"], "测试轨迹")
        self.assertEqual(request.await_args.kwargs["params"]["type"], "shunfeng")

    async def test_delivery_no_result_is_not_reported_as_delivered(self):
        response = {
            "status": "200", "state": "3",
            "data": [{"time": "2026-12-23 04:00:00", "context": "查无结果"}],
        }
        request = AsyncMock(return_value=response)
        with patch.object(tools_api, "_request_json", new=request):
            result = await tools_api.fetch_delivery_info("SF1234567890123")
        self.assertIn("查无结果", result["error"])
        self.assertNotIn("result", result)

    async def test_missing_ping_binary_has_explicit_error(self):
        with patch.object(tools_api.shutil, "which", return_value=None):
            result = await tools_api.ping_test("www.qfnu.edu.cn")
        self.assertIn("未安装 ping", result["error"])

    @staticmethod
    def make_openid_query_message(store, role="admin", command="id<@target-openid>"):
        return official_to_onebot({
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "openid-query", "group_openid": "group-openid", "content": command,
                "author": {"member_openid": "operator-openid", "member_role": role},
                "mentions": [{"member_openid": "target-openid", "scope": "single"}],
            },
        }, store, "bot")

    async def test_admin_can_query_member_openid(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            message = self.make_openid_query_message(AdapterStore(Path(temp)))
            sender = AsyncMock()
            with patch.object(group_manager, "send_group_msg", new=sender):
                await group_manager.handle_GroupManager_group_message(object(), message)
            response = sender.await_args.args[2]
            self.assertIn("member_openid", response)
            self.assertIn("target-openid", response)

    async def test_member_cannot_query_member_openid(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            message = self.make_openid_query_message(
                AdapterStore(Path(temp)), role="member", command="查ID<@target-openid>"
            )
            sender = AsyncMock()
            with patch.object(group_manager, "send_group_msg", new=sender):
                await group_manager.handle_GroupManager_group_message(object(), message)
            response = sender.await_args.args[2]
            self.assertIn("仅群主或管理员", response)
            self.assertNotIn("target-openid", response)

    async def test_new_reference_event_reaches_recall_target(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            original = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "official-target", "group_openid": "group-openid",
                    "content": "待撤回消息", "message_type": 0,
                    "author": {"member_openid": "member-openid", "member_role": "member"},
                    "message_scene": {"ext": ["msg_idx=REFIDX-target"]},
                },
            }, store, "bot")
            command = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "official-del", "group_openid": "group-openid",
                    "content": "del", "message_type": 103,
                    "author": {"member_openid": "admin-openid", "member_role": "admin"},
                    "message_scene": {"ext": ["msg_idx=REFIDX-del", "ref_msg_idx=REFIDX-target"]},
                    "msg_elements": [{"msg_idx": "REFIDX-target", "message_type": 103}],
                },
            }, store, "bot")
            self.assertEqual(command["message"][0]["data"]["id"], original["message_id"])
            self.assertEqual(command["raw_message"], f"[CQ:reply,id={original['message_id']}]del")
            recall = AsyncMock(return_value={})
            with patch.object(group_manager, "delete_msg", new=recall):
                await group_manager.handle_GroupManager_group_message(object(), command)
            recall.assert_awaited_once_with(unittest.mock.ANY, original["message_id"])


class NoticeAndAdapterTests(unittest.TestCase):
    def test_notice_parser_and_change_detection(self):
        html = """
        <ul class="n_listxx1"><li><a href="/info/1.htm">  新公告  </a><p>摘要</p></li></ul>
        """
        response = SimpleNamespace(text=html, encoding="")
        with patch.object(notices.requests, "get", return_value=response) as get:
            parsed = notices.get_first_announcement("https://school.example/list.htm")
        get.assert_called_once_with("https://school.example/list.htm", timeout=3)
        self.assertEqual(parsed, ("新公告", "https://school.example/info/1.htm", "摘要"))
        with patch.object(notices, "get_first_announcement", return_value=parsed):
            self.assertEqual(notices.fetch_content("url", None)[1], None)
            self.assertEqual(notices.fetch_content("url", "旧公告")[1], "新公告")
            self.assertEqual(notices.fetch_content("url", "新公告")[1], None)

    def test_current_adapter_preserves_official_member_role(self):
        """The legacy permission checks must receive the official sender role."""
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            event = {
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "message", "group_openid": "group-openid", "content": "test",
                    "author": {"member_openid": "owner-openid", "member_role": "owner"},
                },
            }
            message = official_to_onebot(event, store, "bot")
            self.assertEqual(message["sender"]["role"], "owner")


if __name__ == "__main__":
    unittest.main(verbosity=2)
