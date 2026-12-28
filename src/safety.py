"""Safety policy, human-in-the-loop approvals, and SQLite audit log for Sayanox Agent."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_SECRET_KEY_HINTS = ("token", "key", "password", "secret", "auth", "webhook")

DEFAULT_SENSITIVE_TOOLS = {
    "conn_gmail_send",
    "conn_telegram_send",
    "conn_discord_send",
    "conn_slack_send",
    "conn_whatsapp_send",
    "conn_github_create_issue",
    "conn_jira_create_issue",
    "conn_linear_create_issue",
    "conn_webhook_send",
    "conn_twilio_send_sms",
    "conn_resend_send_email",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact_args(args: Any) -> Any:
    """Recursively redact values whose keys look like credentials/secrets."""
    if isinstance(args, dict):
        out: Dict[str, Any] = {}
        for k, v in args.items():
            if any(hint in str(k).lower() for hint in _SECRET_KEY_HINTS):
                out[k] = "***REDACTED***"
            else:
                out[k] = redact_args(v)
        return out
    if isinstance(args, list):
        return [redact_args(item) for item in args]
    return args


class SafetyManager:
    """Audit logs every tool invocation and supports optional human approval queue."""

    def __init__(
        self,
        db_path: str = "./data/audit.db",
        approval_mode: str = "auto",  # "auto" | "confirm"
        sensitive_tools: Optional[List[str]] = None,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.approval_mode = approval_mode.lower()
        self.sensitive_tools = set(sensitive_tools) if sensitive_tools is not None else set(DEFAULT_SENSITIVE_TOOLS)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

    def _init_db(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT NOT NULL,
                args_json TEXT,
                status TEXT NOT NULL,
                duration_ms INTEGER DEFAULT 0,
                output_preview TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_approvals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT NOT NULL,
                args_json TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                result TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            )
            """
        )
        self.conn.commit()

    def needs_approval(self, tool_name: str, arguments: Any = None) -> bool:
        if self.approval_mode != "confirm":
            return False
        if tool_name in self.sensitive_tools:
            return True
        if tool_name == "filesystem" and isinstance(arguments, dict) and arguments.get("action") == "delete":
            return True
        return False

    def queue_approval(self, tool_name: str, arguments: Any) -> int:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO pending_approvals (tool_name, args_json, status, created_at) VALUES (?, ?, 'pending', ?)",
            (tool_name, json.dumps(arguments, ensure_ascii=False), _now_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_approvals(self, status: Optional[str] = "pending") -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        if status:
            cur.execute(
                "SELECT id, tool_name, args_json, status, result, created_at, resolved_at FROM pending_approvals WHERE status = ? ORDER BY id DESC LIMIT 100",
                (status,),
            )
        else:
            cur.execute(
                "SELECT id, tool_name, args_json, status, result, created_at, resolved_at FROM pending_approvals ORDER BY id DESC LIMIT 100"
            )
        return [
            {
                "id": r[0],
                "tool_name": r[1],
                "arguments": redact_args(json.loads(r[2] or "{}")),
                "status": r[3],
                "result": r[4],
                "created_at": r[5],
                "resolved_at": r[6],
            }
            for r in cur.fetchall()
        ]

    def get_raw_approval(self, approval_id: int) -> Optional[Dict[str, Any]]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, tool_name, args_json, status FROM pending_approvals WHERE id = ?",
            (approval_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return {"id": row[0], "tool_name": row[1], "arguments": json.loads(row[2] or "{}"), "status": row[3]}

    def resolve_approval(self, approval_id: int, status: str, result: str = "") -> bool:
        cur = self.conn.cursor()
        cur.execute(
            "UPDATE pending_approvals SET status = ?, result = ?, resolved_at = ? WHERE id = ?",
            (status, result[:2000], _now_iso(), approval_id),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def log_event(
        self,
        tool_name: str,
        arguments: Any,
        status: str,
        duration_ms: int = 0,
        output: str = "",
    ) -> None:
        safe_args = json.dumps(redact_args(arguments), ensure_ascii=False)[:1000]
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO audit_log (tool_name, args_json, status, duration_ms, output_preview, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (tool_name, safe_args, status, int(duration_ms), (output or "")[:400], _now_iso()),
        )
        self.conn.commit()

    def list_audit(self, limit: int = 50) -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, tool_name, args_json, status, duration_ms, output_preview, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "id": r[0],
                "tool_name": r[1],
                "arguments": json.loads(r[2] or "{}") if r[2] else {},
                "status": r[3],
                "duration_ms": r[4],
                "output_preview": r[5],
                "created_at": r[6],
            }
            for r in cur.fetchall()
        ]
