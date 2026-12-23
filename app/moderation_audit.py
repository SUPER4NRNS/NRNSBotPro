"""Append-only moderation audit events stored inside the realtime-backup dataset.

Only explicit identifiers and action metadata are accepted. Message text, blocked
words and model/cloud request payloads are deliberately not part of the schema.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

CHINA_TZ = timezone(timedelta(hours=8))
DEFAULT_AUDIT_DIR = Path(__file__).resolve().parent / "data" / "ModerationAudit"
AUDIT_FILENAME = "events.jsonl"
_WRITE_LOCK = threading.Lock()
_MESSAGE_CONTEXT: ContextVar[dict[str, str]] = ContextVar(
    "nrns_message_audit_context", default={}
)
_RULE_CONTEXT: ContextVar[dict[str, str]] = ContextVar(
    "nrns_moderation_rule_context", default={}
)


def audit_path(root: str | os.PathLike[str] | None = None) -> Path:
    """Return the JSONL path; root may be either a data dir or an audit dir."""
    if root is not None:
        base = Path(root)
        if base.name != "ModerationAudit":
            base = base / "ModerationAudit"
    else:
        base = Path(os.environ.get("NRNS_AUDIT_DIR", DEFAULT_AUDIT_DIR))
    return base / AUDIT_FILENAME


@contextmanager
def message_audit_context(message: dict[str, Any]) -> Iterator[None]:
    """Propagate safe event identifiers through every legacy module."""
    sender = message.get("sender") if isinstance(message.get("sender"), dict) else {}
    operator_id = sender.get("user_id", message.get("user_id", ""))
    context = {
        "incident_id": uuid.uuid4().hex,
        "group_id": _identifier(message.get("group_id")),
        "operator_id": _identifier(operator_id),
        "target_user_id": _identifier(operator_id),
        "message_id": _identifier(message.get("message_id")),
    }
    token = _MESSAGE_CONTEXT.set(context)
    try:
        yield
    finally:
        _MESSAGE_CONTEXT.reset(token)


@contextmanager
def moderation_rule(source: str, reason_code: str) -> Iterator[None]:
    """Mark automatic sanctions as bot-initiated without recording matched text."""
    token = _RULE_CONTEXT.set({
        "source": _clean(source, 120),
        "reason_code": _clean(reason_code, 120),
        "operator_id": "nrnsbot",
    })
    try:
        yield
    finally:
        _RULE_CONTEXT.reset(token)


def record_audit_event(
    action: str,
    *,
    status: str,
    group_id: Any = None,
    operator_id: Any = None,
    target_user_id: Any = None,
    message_id: Any = None,
    source: str | None = None,
    reason_code: str = "",
    duration_seconds: int | None = None,
    error: str = "",
) -> dict[str, Any]:
    """Write one whitelisted JSON event and never interrupt bot business logic."""
    message_context = _MESSAGE_CONTEXT.get()
    rule_context = _RULE_CONTEXT.get()
    event_id = uuid.uuid4().hex
    event = {
        "schema_version": 1,
        "event_id": event_id,
        "incident_id": message_context.get("incident_id") or event_id,
        "timestamp": datetime.now(CHINA_TZ).isoformat(timespec="milliseconds"),
        "action": _clean(action, 80),
        "status": _clean(status, 40),
        "group_id": _first_identifier(group_id, message_context.get("group_id")),
        "operator_id": _first_identifier(
            operator_id,
            rule_context.get("operator_id"),
            message_context.get("operator_id"),
        ),
        "target_user_id": _first_identifier(
            target_user_id, message_context.get("target_user_id")
        ),
        "message_id": _first_identifier(message_id, message_context.get("message_id")),
        "source": _clean(
            source or rule_context.get("source") or _calling_module(), 160
        ),
        "reason_code": _clean(
            reason_code or rule_context.get("reason_code", ""), 120
        ),
        "error": _clean(error, 400),
    }
    if duration_seconds is not None:
        event["duration_seconds"] = int(duration_seconds)
    try:
        path = audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
        with _WRITE_LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(serialized)
                handle.flush()
    except OSError as exc:
        logging.error("写入处置审计日志失败: %s", exc)
    return event


def query_audit_events(
    root: str | os.PathLike[str] | None = None,
    *,
    group_id: Any = None,
    user_id: Any = None,
    action: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read newest events first and optionally filter by group/user/action/status."""
    wanted_group = _identifier(group_id) if group_id is not None else ""
    wanted_user = _identifier(user_id) if user_id is not None else ""
    matched: list[dict[str, Any]] = []
    try:
        with audit_path(root).open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    logging.warning("跳过损坏的审计日志行: %s", line_number)
                    continue
                if not isinstance(event, dict):
                    continue
                if wanted_group and event.get("group_id") != wanted_group:
                    continue
                if wanted_user and wanted_user not in {
                    _identifier(event.get("operator_id")),
                    _identifier(event.get("target_user_id")),
                }:
                    continue
                if action and event.get("action") != action:
                    continue
                if status and event.get("status") != status:
                    continue
                matched.append(event)
    except FileNotFoundError:
        return []
    return list(reversed(matched[-max(1, int(limit)):]))


def _identifier(value: Any) -> str:
    return "" if value is None else str(value)


def _first_identifier(*values: Any) -> str:
    for value in values:
        if value is not None and str(value):
            return str(value)
    return ""


def _clean(value: Any, limit: int) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()[:limit]


def _calling_module() -> str:
    """Identify the business call site without including message arguments."""
    try:
        for frame in inspect.stack()[2:]:
            filename = frame.filename.replace("\\", "/")
            if filename.endswith("/app/api.py") or filename.endswith(
                "/app/moderation_audit.py"
            ):
                continue
            module = Path(filename).stem
            return f"{module}.{frame.function}"[:160]
    finally:
        # Break frame reference cycles promptly.
        del frame
    return "unknown"


def action_status(result: Any) -> str:
    """Distinguish confirmed official results from legacy fire-and-forget writes."""
    if result is None:
        return "submitted"
    if result is False:
        return "failed"
    if isinstance(result, dict):
        if result.get("status") in {"failed", "error"}:
            return "failed"
        if result.get("retcode", 0) not in {0, None}:
            return "failed"
    return "succeeded"
