from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.api import get_group_member_list, set_group_ban, set_group_kick
from app.official.client import OfficialAPI, OfficialAPIError
from app.official.codec import iter_text_chunks, official_to_onebot, parse_outgoing
from app.official.socket import OfficialOneBotSocket
from app.official.store import AdapterStore

TEST_TMP = Path(__file__).resolve().parent / ".tmp"
TEST_TMP.mkdir(exist_ok=True)


class AdapterStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.store = AdapterStore(
            Path(self.temp.name),
            group_aliases={"group-openid": "12345"},
            user_aliases={"user-openid": "67890"},
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_group_event_uses_persistent_legacy_aliases(self):
        payload = {
            "id": "event-1",
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_group",
                "group_openid": "group-openid",
                "author": {"member_openid": "user-openid", "username": "tester"},
                "content": "hello",
                "timestamp": "2026-07-21T10:00:00+08:00",
            },
        }
        message = official_to_onebot(payload, self.store, "bot")
        self.assertIsNotNone(message)
        assert message is not None
        self.assertEqual(message["group_id"], "12345")
        self.assertEqual(message["user_id"], "67890")
        self.assertEqual(message["raw_message"], "hello")
        self.assertIsInstance(message["message_id"], int)
        self.assertEqual(self.store.openid("group", "12345"), "group-openid")
        self.assertEqual(self.store.openid("user", "67890"), "user-openid")

        reopened = AdapterStore(Path(self.temp.name))
        self.assertEqual(reopened.openid("group", "12345"), "group-openid")
        duplicate = official_to_onebot(payload, reopened, "bot")
        self.assertEqual(duplicate["message_id"], message["message_id"])

    def test_group_event_trims_platform_command_whitespace(self):
        payload = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_whitespace",
                "group_openid": "group-openid",
                "author": {"member_openid": "user-openid"},
                "content": "  lulu 请介绍你自己  ",
            },
        }
        message = official_to_onebot(payload, self.store, "bot")
        self.assertEqual(message["raw_message"], "lulu 请介绍你自己")

    def test_group_event_strips_official_mentions(self):
        for index, content in enumerate((
            "@ACE-BOT lulu，请用一句话介绍自己",
            "<@54A65C46CBC33094DD7A4CC5B339364C>  lulu，请用一句话介绍自己",
        )):
            with self.subTest(content=content):
                payload = {
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "id": f"ROBOT1.0_mention_{index}",
                        "group_openid": "group-openid",
                        "author": {"member_openid": "user-openid"},
                        "content": content,
                    },
                }
                message = official_to_onebot(payload, self.store, "bot")
                self.assertEqual(message["raw_message"], "lulu，请用一句话介绍自己")

    def test_private_event_and_attachment(self):
        payload = {
            "t": "C2C_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_private",
                "author": {"user_openid": "private-user", "username": "tester"},
                "content": "look",
                "attachments": [{"content_type": "image/png", "url": "https://example.com/a.png"}],
            },
        }
        message = official_to_onebot(payload, self.store, "bot")
        self.assertEqual(message["message_type"], "private")
        self.assertEqual(message["message"][1]["type"], "image")
        self.assertIn("[CQ:image,file=https://example.com/a.png]", message["raw_message"])

    def test_gateway_resume_and_event_dedup_survive_reopen(self):
        self.store.save_gateway_state("session", 42)
        self.store.mark_processed("event-42")
        reopened = AdapterStore(Path(self.temp.name))
        self.assertEqual(reopened.gateway_state(), ("session", 42))
        self.assertTrue(reopened.is_processed("event-42"))
        reopened.clear_session()
        self.assertEqual(reopened.gateway_state(), (None, 0))

    def test_discovered_openid_can_be_bound_afterwards(self):
        self.assertEqual(self.store.compat_id("group", "new-group"), "new-group")
        self.store.bind_alias("group", "new-group", "old-qq-group")
        self.assertEqual(self.store.compat_id("group", "new-group"), "old-qq-group")
        self.assertEqual(self.store.openid("group", "old-qq-group"), "new-group")

    def test_group_event_preserves_sender_role_and_nickname(self):
        payload = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_role",
                "group_openid": "group-openid",
                "author": {
                    "member_openid": "user-openid",
                    "username": "account-name",
                    "member_nickname": "group-card",
                    "member_role": "admin",
                },
                "content": "管理命令",
            },
        }
        message = official_to_onebot(payload, self.store, "bot")
        self.assertEqual(message["sender"]["role"], "admin")
        self.assertEqual(message["sender"]["card"], "group-card")

    def test_group_mentions_become_at_segments_with_persistent_mapping(self):
        for index, content in enumerate((
            "ban<@target-openid> 5",
            "ban@目标用户 5",
        )):
            with self.subTest(content=content):
                payload = {
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "id": f"ROBOT1.0_target_{index}",
                        "group_openid": "group-openid",
                        "author": {"member_openid": "user-openid", "member_role": "admin"},
                        "content": content,
                        "mentions": [{
                            "member_openid": "target-openid",
                            "member_nickname": "目标用户",
                            "scope": "single",
                        }],
                    },
                }
                message = official_to_onebot(payload, self.store, "bot")
                self.assertEqual([part["type"] for part in message["message"]], [
                    "text", "at", "text"
                ])
                self.assertEqual(message["message"][0]["data"]["text"], "ban")
                self.assertEqual(message["message"][1]["data"]["qq"], "target-openid")
                self.assertEqual(message["message"][2]["data"]["text"], " 5")
                self.assertEqual(message["raw_message"], "ban[CQ:at,qq=target-openid] 5")
                self.assertEqual(self.store.openid("user", "target-openid"), "target-openid")

    def test_join_request_event_and_mapping_survive_reopen(self):
        payload = {
            "t": "GROUP_JOIN_REQUEST",
            "d": {
                "group_openid": "group-openid",
                "join_request_id": "join-request-1",
                "member_openid": "user-openid",
                "username": "applicant",
                "apply_at": "2026-12-23T02:00:00+08:00",
                "apply_source": "self_apply",
                "verify_info": {
                    "verify_message": "申请理由",
                    "review_qa_list": [{"question": "问题", "answer": "答案"}],
                },
            },
        }
        request = official_to_onebot(payload, self.store, "bot")
        self.assertEqual(request["post_type"], "request")
        self.assertEqual(request["request_type"], "group")
        self.assertEqual(request["sub_type"], "add")
        self.assertEqual(request["group_id"], "12345")
        self.assertEqual(request["user_id"], "67890")
        self.assertEqual(request["flag"], "join-request-1")
        self.assertIn("申请理由", request["comment"])
        self.assertIn("问：问题", request["comment"])
        reopened = AdapterStore(Path(self.temp.name))
        saved = reopened.join_request("join-request-1")
        self.assertEqual(saved["group_openid"], "group-openid")
        self.assertEqual(saved["member_openid"], "user-openid")

        auto_approved = {
            "t": "GROUP_JOIN_REQUEST",
            "d": {**payload["d"], "auto_approved": {"strategy_id": "strategy"}},
        }
        self.assertIsNone(official_to_onebot(auto_approved, reopened, "bot"))


class MemberEventTests(unittest.TestCase):
    def test_join_leave_and_message_reference(self):
        with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
            store = AdapterStore(Path(temp))
            joined = official_to_onebot({
                "t": "GROUP_MEMBER_ADD",
                "d": {"group_openid": "group-openid", "member_openid": "user-openid", "timestamp": 123},
            }, store, "bot")
            self.assertEqual(joined["notice_type"], "group_increase")
            self.assertEqual(joined["sub_type"], "approve")
            self.assertEqual(joined["operator_id"], "")
            left = official_to_onebot({
                "t": "GROUP_MEMBER_REMOVE",
                "d": {"group_openid": "group-openid", "member_openid": "user-openid", "timestamp": 124},
            }, store, "bot")
            self.assertEqual(left["notice_type"], "group_decrease")
            self.assertEqual(left["sub_type"], "leave")

            reply = official_to_onebot({
                "t": "GROUP_MESSAGE_CREATE",
                "d": {
                    "id": "command", "group_openid": "group-openid", "content": "del",
                    "author": {"member_openid": "admin-openid"},
                    "message_reference": {"message_id": "referenced-message"},
                },
            }, store, "bot")
            self.assertEqual(reply["message"][0]["type"], "reply")
            self.assertRegex(reply["raw_message"], r"^\[CQ:reply,id=\d+\]del$")
            self.assertEqual(
                store.message(reply["message"][0]["data"]["id"])["official_id"],
                "referenced-message",
            )


class CodecTests(unittest.TestCase):
    def test_outgoing_cq_reply_and_image(self):
        parsed = parse_outgoing(
            "hello[CQ:reply,id=42][CQ:image,file=/tmp/a.png][CQ:at,qq=123]"
        )
        self.assertEqual(parsed.text_parts, ["hello"])
        self.assertEqual(parsed.reply_compat_id, 42)
        self.assertEqual(parsed.media, [{"kind": "image", "source": "/tmp/a.png", "name": None}])

    def test_outgoing_segment_array(self):
        parsed = parse_outgoing([
            {"type": "text", "data": {"text": "one"}},
            {"type": "text", "data": {"text": "two"}},
        ])
        self.assertEqual(parsed.text_parts, ["one", "two"])

    def test_long_text_chunks_preserve_all_content(self):
        text = "第一段\n" + "x" * 1490 + "\n第二段" + "y" * 1600
        chunks = list(iter_text_chunks([text]))
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 1500 for chunk in chunks))
        self.assertEqual("".join(chunks), text)


class FakeAPI:
    def __init__(self):
        self.text_calls = []
        self.mute_calls = []
        self.remove_calls = []
        self.recall_calls = []
        self.join_list_calls = []
        self.approval_calls = []
        self.member_list_calls = []

    async def send_text(self, chat_type, openid, content, reply=None):
        self.text_calls.append((chat_type, openid, content, reply))
        return {"id": "ROBOT1.0_outgoing"}

    async def set_member_mute(self, group_openid, member_openid, duration):
        self.mute_calls.append((group_openid, member_openid, duration))

    async def remove_members(self, group_openid, member_openids):
        self.remove_calls.append((group_openid, member_openids))

    async def recall(self, chat_type, openid, official_message_id):
        self.recall_calls.append((chat_type, openid, official_message_id))

    async def list_join_requests(self, group_openid):
        self.join_list_calls.append(group_openid)
        return {
            "list": [{
                "join_request_id": "join-request-1",
                "member_openid": "user-openid",
                "username": "applicant",
                "apply_source": "self_apply",
                "verify_info": {"verify_message": "申请理由"},
            }],
            "next_cursor": "",
        }

    async def group_info(self, group_openid):
        return {"group_name": "测试群", "group_member_num": 11}

    async def list_members(self, group_openid, cursor=""):
        self.member_list_calls.append((group_openid, cursor))
        return {"members": [], "next_cursor": ""}

    async def approve_join_request(self, group_openid, member_openid, join_request_id,
                                   approve, reason="", add_to_blacklist=False):
        self.approval_calls.append((
            group_openid, member_openid, join_request_id, approve, reason, add_to_blacklist
        ))


class SocketTests(unittest.TestCase):
    def test_legacy_action_becomes_passive_official_reply(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp), group_aliases={"group-openid": "12345"})
                incoming_id = store.register_message(
                    "ROBOT1.0_incoming", "group", "group-openid", "user-openid"
                )
                store.compat_id("group", "group-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                request = {
                    "action": "send_group_msg",
                    "params": {
                        "group_id": "12345",
                        "message": f"[CQ:reply,id={incoming_id}]answer",
                    },
                    "echo": "test-echo",
                }
                await socket.send(json.dumps(request))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "ok")
                self.assertEqual(response["echo"], "test-echo")
                self.assertEqual(api.text_calls[0][0:3], ("group", "group-openid", "answer"))
                self.assertEqual(api.text_calls[0][3], {
                    "msg_id": "ROBOT1.0_incoming", "msg_seq": 1
                })
                self.assertIsNotNone(store.message(response["data"]["message_id"]))

        asyncio.run(scenario())

    def test_group_ban_unban_and_kick_actions(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(
                    Path(temp),
                    group_aliases={"group-openid": "12345"},
                    user_aliases={"user-openid": "67890"},
                )
                store.compat_id("group", "group-openid")
                store.compat_id("user", "user-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")

                for duration in (600, 0):
                    await socket.send(json.dumps({
                        "action": "set_group_ban",
                        "params": {"group_id": "12345", "user_id": "67890", "duration": duration},
                    }))
                    response = await socket.responses.get()
                    self.assertEqual(response["status"], "ok")
                self.assertEqual(api.mute_calls, [
                    ("group-openid", "user-openid", 600),
                    ("group-openid", "user-openid", 0),
                ])

                await socket.send(json.dumps({
                    "action": "set_group_kick",
                    "params": {"group_id": "12345", "user_id": "67890"},
                }))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "ok")
                self.assertEqual(api.remove_calls, [("group-openid", ["user-openid"])])

        asyncio.run(scenario())

    def test_recall_incoming_group_message(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp))
                message_id = store.register_message(
                    "ROBOT1.0_member_message", "group", "group-openid", "user-openid"
                )
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                await socket.send(json.dumps({
                    "action": "delete_msg", "params": {"message_id": message_id}
                }))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "ok")
                self.assertEqual(api.recall_calls, [
                    ("group", "group-openid", "ROBOT1.0_member_message")
                ])

        asyncio.run(scenario())

    def test_join_request_list_and_rejection(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp), group_aliases={"group-openid": "12345"})
                store.compat_id("group", "group-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                await socket.send(json.dumps({
                    "action": "get_group_system_msg", "params": {"group_id": "12345"}
                }))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "ok")
                request = response["data"]["join_requests"][0]
                self.assertEqual(request["request_id"], "join-request-1")
                self.assertEqual(request["requester_uin"], "user-openid")
                self.assertEqual(request["comment"], "申请理由")

                await socket.send(json.dumps({
                    "action": "set_group_add_request",
                    "params": {
                        "flag": "join-request-1",
                        "type": "group",
                        "approve": False,
                        "reason": "验证答案不正确",
                    },
                }))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "ok")
                self.assertEqual(api.approval_calls, [(
                    "group-openid", "user-openid", "join-request-1",
                    False, "验证答案不正确", False,
                )])

        asyncio.run(scenario())

    def test_notice_replies_use_event_id_without_borrowing_message(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp), group_aliases={"group-openid": "12345"})
                store.compat_id("group", "group-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                notice = {"group_id": "12345", "user_id": "user-openid"}
                with socket.event_scope("event-join", notice):
                    result = await socket.request("send_group_msg", {
                        "group_id": "12345", "message": "欢迎入群"
                    })
                self.assertIn("message_id", result)
                self.assertEqual(api.text_calls[0][3], {"event_id": "event-join"})

        asyncio.run(scenario())

    def test_forward_degrades_to_chunked_text(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp), group_aliases={"group-openid": "12345"})
                store.compat_id("group", "group-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                result = await socket.request("send_forward_msg", {
                    "group_id": "12345",
                    "message": [
                        {"type": "node", "data": {"content": "甲" * 1600}},
                        {"type": "node", "data": {"content": "乙"}},
                    ],
                })
                self.assertIn("message_id", result)
                self.assertGreater(len(api.text_calls), 1)
                self.assertIn("[合并转发已转为纯文本]", api.text_calls[0][2])
                self.assertIn("乙", api.text_calls[-1][2])

        asyncio.run(scenario())

    def test_group_info_and_member_permission_error(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                store = AdapterStore(Path(temp), group_aliases={"group-openid": "12345"})
                store.compat_id("group", "group-openid")
                api = FakeAPI()
                socket = OfficialOneBotSocket(api, store, "bot")
                info = await socket.request("get_group_info", {"group_id": "12345"})
                self.assertEqual(info["group_name"], "测试群")
                self.assertEqual(info["member_count"], 11)
                api.list_members = AsyncMock(side_effect=OfficialAPIError("应用无接口访问权限", 11253))
                with self.assertRaises(OfficialAPIError) as caught:
                    await socket.request("get_group_member_list", {"group_id": "12345"})
                self.assertEqual(caught.exception.code, 11253)

        asyncio.run(scenario())

    def test_unsupported_action_is_explicit_failure(self):
        async def scenario():
            with tempfile.TemporaryDirectory(dir=TEST_TMP) as temp:
                socket = OfficialOneBotSocket(FakeAPI(), AdapterStore(Path(temp)), "bot")
                await socket.send(json.dumps({"action": "set_group_whole_ban", "params": {}}))
                response = await socket.responses.get()
                self.assertEqual(response["status"], "failed")
                self.assertEqual(response["retcode"], 1404)
                self.assertIn("set_group_whole_ban", response["message"])

        asyncio.run(scenario())


class LegacyWrapperTests(unittest.IsolatedAsyncioTestCase):
    async def test_official_action_success_and_failure_are_distinct(self):
        websocket = SimpleNamespace(request=AsyncMock(return_value={}))
        self.assertEqual(await set_group_kick(websocket, "group", "user"), {})
        self.assertEqual(await set_group_ban(websocket, "group", "user", 60), {})
        websocket.request = AsyncMock(side_effect=OfficialAPIError("权限不足", 11253))
        self.assertIsNone(await set_group_kick(websocket, "group", "user"))
        self.assertIsNone(await set_group_ban(websocket, "group", "user", 60))

    async def test_napcat_write_and_official_member_list_results(self):
        napcat = SimpleNamespace(send=AsyncMock())
        self.assertTrue(await set_group_kick(napcat, "group", "user"))
        official = SimpleNamespace(request=AsyncMock(return_value={"data": [{"user_id": "u"}]}))
        self.assertEqual(await get_group_member_list(official, "group"), [{"user_id": "u"}])
        official.request = AsyncMock(side_effect=OfficialAPIError("权限不足", 11253))
        self.assertIsNone(await get_group_member_list(official, "group"))


class OfficialAPIPayloadTests(unittest.TestCase):
    def setUp(self):
        self.api = OfficialAPI.__new__(OfficialAPI)
        self.api.request = AsyncMock(return_value={})

    def test_mute_and_unmute_payloads(self):
        async def scenario():
            fixed = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)
            with patch("app.official.client.datetime") as mocked_datetime:
                mocked_datetime.now.return_value = fixed
                await self.api.set_member_mute("group-openid", "user-openid", 600)
            call = self.api.request.await_args_list[0]
            self.assertEqual(call.args[0:2], (
                "POST", "/v2/groups/group-openid/restrict_chat_setting"
            ))
            self.assertEqual(call.kwargs["json_body"], {"members": [{
                "member_openid": "user-openid",
                "op": "add",
                "mute_expire_at": "2026-12-22T18:10:00Z",
            }]})

            await self.api.set_member_mute("group-openid", "user-openid", 0)
            call = self.api.request.await_args_list[1]
            self.assertEqual(call.kwargs["json_body"], {"members": [{
                "member_openid": "user-openid", "op": "del", "mute_expire_at": ""
            }]})

        asyncio.run(scenario())

    def test_remove_list_and_approval_payloads(self):
        async def scenario():
            await self.api.remove_members("group-openid", ["user-openid"])
            self.assertEqual(self.api.request.await_args_list[0].kwargs["json_body"], {
                "member_openids": ["user-openid"]
            })

            await self.api.list_join_requests("group-openid")
            self.assertEqual(self.api.request.await_args_list[1].args[0:2], (
                "GET", "/v2/groups/group-openid/join_request_list?cursor=&limit=50"
            ))

            await self.api.approve_join_request(
                "group-openid", "user-openid", "join-request-1", False, "拒绝理由"
            )
            self.assertEqual(self.api.request.await_args_list[2].args[0:2], (
                "POST", "/v2/groups/group-openid/approval_join_request/user-openid"
            ))
            self.assertEqual(self.api.request.await_args_list[2].kwargs["json_body"], {
                "op": "decline",
                "join_request_id": "join-request-1",
                "reject_reason": "拒绝理由",
                "add_to_member_blacklist": False,
            })

        asyncio.run(scenario())

    def test_mute_duration_validation(self):
        async def scenario():
            for duration in (-1, 2592001):
                with self.assertRaises(ValueError):
                    await self.api.set_member_mute("group-openid", "user-openid", duration)
            self.api.request.assert_not_awaited()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
