"""Persistent SQLite Notes & Reminders store and tools."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .base import BaseTool


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProductivityStore:
    def __init__(self, db_path: str = "./data/productivity.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

    def _init_db(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                tags TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                due_at TEXT DEFAULT '',
                completed INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    # Notes
    def add_note(self, title: str, content: str, tags: str = "") -> int:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO notes (title, content, tags, created_at) VALUES (?, ?, ?, ?)",
            (title.strip(), content.strip(), tags.strip(), _now_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_notes(self, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        if query:
            like = f"%{query}%"
            cur.execute(
                "SELECT id, title, content, tags, created_at FROM notes WHERE title LIKE ? OR content LIKE ? OR tags LIKE ? ORDER BY id DESC LIMIT ?",
                (like, like, like, limit),
            )
        else:
            cur.execute(
                "SELECT id, title, content, tags, created_at FROM notes ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [
            {"id": r[0], "title": r[1], "content": r[2], "tags": r[3], "created_at": r[4]}
            for r in cur.fetchall()
        ]

    def delete_note(self, note_id: int) -> bool:
        cur = self.conn.cursor()
        cur.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        self.conn.commit()
        return cur.rowcount > 0

    # Reminders
    def add_reminder(self, title: str, due_at: str = "") -> int:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO reminders (title, due_at, completed, created_at) VALUES (?, ?, 0, ?)",
            (title.strip(), due_at.strip(), _now_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_reminders(self, include_completed: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        if include_completed:
            cur.execute(
                "SELECT id, title, due_at, completed, created_at FROM reminders ORDER BY completed ASC, id DESC LIMIT ?",
                (limit,),
            )
        else:
            cur.execute(
                "SELECT id, title, due_at, completed, created_at FROM reminders WHERE completed = 0 ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [
            {"id": r[0], "title": r[1], "due_at": r[2], "completed": bool(r[3]), "created_at": r[4]}
            for r in cur.fetchall()
        ]

    def complete_reminder(self, reminder_id: int) -> bool:
        cur = self.conn.cursor()
        cur.execute("UPDATE reminders SET completed = 1 WHERE id = ?", (reminder_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        cur = self.conn.cursor()
        cur.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        self.conn.commit()
        return cur.rowcount > 0


class NotesTool(BaseTool):
    name = "notes"
    description = "Save, list, search, and delete persistent local personal notes."
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "search", "delete"]},
            "title": {"type": "string"},
            "content": {"type": "string"},
            "tags": {"type": "string"},
            "query": {"type": "string"},
            "note_id": {"type": "integer"},
        },
        "required": ["action"],
    }

    def __init__(self, store: ProductivityStore):
        self.store = store

    async def execute(
        self,
        action: str,
        title: str = "",
        content: str = "",
        tags: str = "",
        query: str = "",
        note_id: Optional[int] = None,
    ) -> str:
        if action == "add":
            if not title and not content:
                return "Error: title or content is required."
            nid = self.store.add_note(title or content[:40], content or title, tags)
            return f"Saved note #{nid}: {title or content[:40]}"
        if action in ("list", "search"):
            notes = self.store.list_notes(query=query if action == "search" else "")
            if not notes:
                return "No notes found."
            return "\n".join(f"- [#{n['id']}] {n['title']}: {n['content'][:120]}" for n in notes)
        if action == "delete":
            if note_id is None:
                return "Error: note_id is required."
            return f"Deleted note #{note_id}." if self.store.delete_note(note_id) else f"Note #{note_id} not found."
        return f"Unknown notes action: {action}"


class RemindersTool(BaseTool):
    name = "reminders"
    description = "Create, list, complete, and delete local personal reminders / to-dos."
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "complete", "delete"]},
            "title": {"type": "string"},
            "due_at": {"type": "string", "description": "Optional due date/time text or ISO string"},
            "reminder_id": {"type": "integer"},
        },
        "required": ["action"],
    }

    def __init__(self, store: ProductivityStore):
        self.store = store

    async def execute(
        self,
        action: str,
        title: str = "",
        due_at: str = "",
        reminder_id: Optional[int] = None,
    ) -> str:
        if action == "add":
            if not title:
                return "Error: title is required."
            rid = self.store.add_reminder(title, due_at)
            return f"Added reminder #{rid}: {title}" + (f" (due {due_at})" if due_at else "")
        if action == "list":
            items = self.store.list_reminders()
            if not items:
                return "No pending reminders."
            return "\n".join(
                f"- [#{r['id']}] {r['title']}" + (f" (due: {r['due_at']})" if r["due_at"] else "")
                for r in items
            )
        if action == "complete":
            if reminder_id is None:
                return "Error: reminder_id is required."
            return f"Completed reminder #{reminder_id}." if self.store.complete_reminder(reminder_id) else f"Reminder #{reminder_id} not found."
        if action == "delete":
            if reminder_id is None:
                return "Error: reminder_id is required."
            return f"Deleted reminder #{reminder_id}." if self.store.delete_reminder(reminder_id) else f"Reminder #{reminder_id} not found."
        return f"Unknown reminders action: {action}"
