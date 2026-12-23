from __future__ import annotations

import json
import os
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

SOURCE = Path(__file__).resolve().parents[1]
for path in (str(SOURCE), str(SOURCE / "app")):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.api import delete_msg, set_group_ban, set_group_kick
from app.moderation_audit import (
    action_status,
    audit_path,
    message_audit_context,
    moderation_rule,
    query_audit_events,
    record_audit_event,
)

TEST_TMP = Path(__file__).resolve().parent / ".tmp"
TEST_TMP.mkdir(exist_ok=True)


class ModerationAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEST_TMP)
        self.audit_dir = Path(self.temp.name) / "ModerationAudit"
        self.env = patch.dict(os.environ, {"NRNS_AUDIT_DIR": str(self.audit_dir)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def events(self, **filters):
        return query_audit_events(Path(self.temp.name), **filters)

    def test_schema_is_queryable_and_has_no_message_content_field(self):
        event = record_audit_event(
            "aliyun_check_exempt", status="exempted", group_id="group-a",
            operator_id="nrnsbot", target_user_id="user-a", message_id="message-a",
            source="AliyunBanwords.is_ban_words", reason_code="official_sender_is_bot",
        )
        path = audit_path(Path(self.temp.name))
        self.assertEqual(path, self.audit_dir / "events.jsonl")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved, event)
        self.assertNotIn("raw_message", saved)
        self.assertNotIn("content", saved)
        self.assertNotIn("keyword", saved)
        self.assertEqual(self.events(user_id="user-a"), [event])

    async def test_recall_and_mute_share_incident_and_use_bot_operator(self):
        websocket = AsyncMock()
        websocket.request.return_value = {"status": "ok", "retcode": 0}
        message = {
            "group_id": "group-a", "user_id": "member-a", "message_id": "message-a",
            "sender": {"user_id": "member-a"},
        }
        with message_audit_context(message):
            with moderation_rule("AliyunBanwords.is_ban_words", "aliyun_comment_professional"):
                await delete_msg(websocket, "message-a")
                await set_group_ban(websocket, "group-a", "member-a", 1200)
        events = self.events(group_id="group-a")
        self.assertEqual([item["action"] for item in events], ["mute", "recall"])
        self.assertEqual(len({item["incident_id"] for item in events}), 1)
        self.assertTrue(all(item["operator_id"] == "nrnsbot" for item in events))
        self.assertTrue(all(item["status"] == "succeeded" for item in events))
        self.assertTrue(all(item["message_id"] == "message-a" for item in events))
        self.assertEqual(events[0]["duration_seconds"], 1200)

    async def test_admin_action_keeps_group_operator_target_and_message(self):
        websocket = AsyncMock()
        websocket.request.return_value = {"status": "ok"}
        with message_audit_context({
            "group_id": "group-a", "message_id": 99,
            "sender": {"user_id": "admin-a"},
        }):
            await set_group_ban(websocket, "group-a", "target-a", 60)
            await set_group_kick(websocket, "group-a", "target-a", True)
        mute = self.events(action="mute")[0]
        kick = self.events(action="kick_and_reject")[0]
        self.assertEqual(mute["operator_id"], "admin-a")
        self.assertEqual(mute["target_user_id"], "target-a")
        self.assertEqual(mute["message_id"], "99")
        self.assertEqual(kick["incident_id"], mute["incident_id"])

    async def test_official_failure_is_not_recorded_as_success(self):
        websocket = AsyncMock()
        websocket.request.side_effect = PermissionError("permission denied")
        result = await set_group_ban(websocket, "group-a", "target-a", 60)
        self.assertIsNone(result)
        event = self.events()[0]
        self.assertEqual(event["status"], "failed")
        self.assertIn("PermissionError", event["error"])
        self.assertIn("permission denied", event["error"])

    async def test_legacy_submission_is_explicitly_not_confirmed_success(self):
        class LegacySocket:
            async def send(self, _payload):
                return None

        result = await delete_msg(LegacySocket(), "legacy-message")
        self.assertTrue(result)
        event = self.events()[0]
        self.assertEqual(event["action"], "recall")
        self.assertEqual(event["status"], "submitted")

    async def test_kick_unmute_and_filters(self):
        websocket = AsyncMock()
        websocket.request.return_value = {"status": "ok"}
        await set_group_kick(websocket, "group-a", "target-a")
        await set_group_ban(websocket, "group-a", "target-a", 0)
        await set_group_ban(websocket, "group-b", "target-b", 60)
        self.assertEqual(len(self.events(group_id="group-a")), 2)
        self.assertEqual(len(self.events(user_id="target-a")), 2)
        self.assertEqual(self.events(action="unmute")[0]["duration_seconds"], 0)
        self.assertEqual(len(self.events(limit=2)), 2)

    def test_status_mapping_rejects_failed_api_results(self):
        self.assertEqual(action_status({"status": "failed"}), "failed")
        self.assertEqual(action_status({"retcode": 403}), "failed")
        self.assertEqual(action_status({"retcode": 0}), "succeeded")
        self.assertEqual(action_status(None), "submitted")
        self.assertEqual(action_status(False), "failed")

    def test_query_tolerates_a_trailing_partial_line(self):
        record_audit_event("mute", status="succeeded", group_id="group-a")
        with audit_path(Path(self.temp.name)).open("a", encoding="utf-8") as handle:
            handle.write('{"partial":')
        self.assertEqual(len(self.events()), 1)

    def test_backup_root_uses_same_query_layout(self):
        backup_data = Path(self.temp.name) / "ONEBOT" / "data"
        record_audit_event("mute", status="succeeded", group_id="group-a")
        backup_path = audit_path(backup_data)
        backup_path.parent.mkdir(parents=True)
        backup_path.write_bytes(audit_path().read_bytes())
        events = query_audit_events(backup_data, group_id="group-a")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "mute")


if __name__ == "__main__":
    unittest.main()
