"""Lightweight persistent SQLite task scheduler / automations for Sayanox Agent."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TaskScheduler:
    """Stores scheduled tool/prompt/connector jobs in SQLite and executes due jobs."""

    def __init__(self, db_path: str = "./data/scheduler.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

    def _init_db(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                job_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                interval_minutes INTEGER DEFAULT 0,
                next_run_at TEXT NOT NULL,
                last_run_at TEXT,
                last_result TEXT,
                enabled INTEGER DEFAULT 1
            )
            """
        )
        self.conn.commit()

    def add_job(
        self,
        name: str,
        job_type: str,  # "prompt" | "tool" | "connector"
        payload: Dict[str, Any],
        interval_minutes: int = 0,
        run_in_minutes: int = 0,
    ) -> int:
        next_run = (_now() + timedelta(minutes=max(0, run_in_minutes))).isoformat()
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO scheduled_jobs (name, job_type, payload_json, interval_minutes, next_run_at, enabled)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (name.strip(), job_type, json.dumps(payload), max(0, int(interval_minutes)), next_run),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_jobs(self) -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, name, job_type, payload_json, interval_minutes, next_run_at, last_run_at, last_result, enabled FROM scheduled_jobs ORDER BY id DESC"
        )
        rows = []
        for r in cur.fetchall():
            rows.append(
                {
                    "id": r[0],
                    "name": r[1],
                    "job_type": r[2],
                    "payload": json.loads(r[3] or "{}"),
                    "interval_minutes": r[4],
                    "next_run_at": r[5],
                    "last_run_at": r[6],
                    "last_result": r[7],
                    "enabled": bool(r[8]),
                }
            )
        return rows

    def delete_job(self, job_id: int) -> bool:
        cur = self.conn.cursor()
        cur.execute("DELETE FROM scheduled_jobs WHERE id = ?", (job_id,))
        self.conn.commit()
        return cur.rowcount > 0

    async def run_due(
        self,
        executor: Callable[[str, Dict[str, Any]], Awaitable[str]],
    ) -> List[Dict[str, Any]]:
        now_iso = _now().isoformat()
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, name, job_type, payload_json, interval_minutes FROM scheduled_jobs WHERE enabled = 1 AND next_run_at <= ?",
            (now_iso,),
        )
        due = cur.fetchall()
        results: List[Dict[str, Any]] = []

        for job_id, name, job_type, payload_json, interval in due:
            payload = json.loads(payload_json or "{}")
            try:
                output = await executor(job_type, payload)
            except Exception as e:
                output = f"Job error: {e}"

            ran_at = _now()
            if interval and interval > 0:
                next_run = (ran_at + timedelta(minutes=interval)).isoformat()
                cur.execute(
                    "UPDATE scheduled_jobs SET last_run_at = ?, last_result = ?, next_run_at = ? WHERE id = ?",
                    (ran_at.isoformat(), output[:1000], next_run, job_id),
                )
            else:
                cur.execute(
                    "UPDATE scheduled_jobs SET last_run_at = ?, last_result = ?, enabled = 0 WHERE id = ?",
                    (ran_at.isoformat(), output[:1000], job_id),
                )
            self.conn.commit()
            results.append({"id": job_id, "name": name, "output": output})

        return results
