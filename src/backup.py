"""Full portable backup & restore for Sayanox Agent (Memory, Notes, Reminders, KB, Scheduler)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import SayanoxAgent


def export_full_backup(agent: "SayanoxAgent") -> Dict[str, Any]:
    from . import __version__

    kb_docs = []
    for doc in agent.kb.list_documents(limit=5000):
        cur = agent.kb.conn.cursor()
        cur.execute("SELECT content FROM kb_chunks WHERE doc_id = ? ORDER BY chunk_index ASC", (doc["id"],))
        full_text = "\n".join(r[0] for r in cur.fetchall())
        kb_docs.append({"title": doc["title"], "tags": doc["tags"], "source": doc["source"], "content": full_text})

    return {
        "format": "sayanox-backup-v1",
        "version": __version__,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "memory": agent.memory.export_memory(),
        "notes": agent.productivity.list_notes(limit=5000),
        "reminders": agent.productivity.list_reminders(include_completed=True, limit=5000),
        "scheduled_jobs": agent.scheduler.list_jobs(),
        "knowledge_base": kb_docs,
    }


def import_full_backup(agent: "SayanoxAgent", payload: Dict[str, Any]) -> Dict[str, int]:
    counts = {"facts": 0, "notes": 0, "reminders": 0, "kb_docs": 0, "jobs": 0}

    mem = payload.get("memory")
    if isinstance(mem, dict):
        res = agent.memory.import_memory(mem)
        counts["facts"] = res.get("facts_imported", 0)

    for note in payload.get("notes") or []:
        if isinstance(note, dict) and (note.get("title") or note.get("content")):
            agent.productivity.add_note(
                str(note.get("title") or note.get("content", "")[:40]),
                str(note.get("content") or note.get("title", "")),
                str(note.get("tags", "")),
            )
            counts["notes"] += 1

    for rem in payload.get("reminders") or []:
        if isinstance(rem, dict) and rem.get("title"):
            rid = agent.productivity.add_reminder(str(rem["title"]), str(rem.get("due_at", "")))
            if rem.get("completed"):
                agent.productivity.complete_reminder(rid)
            counts["reminders"] += 1

    for doc in payload.get("knowledge_base") or []:
        if isinstance(doc, dict) and doc.get("content"):
            agent.kb.add_document(
                str(doc.get("title", "Imported Doc")),
                str(doc["content"]),
                source=str(doc.get("source", "backup")),
                tags=str(doc.get("tags", "")),
            )
            counts["kb_docs"] += 1

    for job in payload.get("scheduled_jobs") or []:
        if isinstance(job, dict) and job.get("name") and job.get("job_type"):
            agent.scheduler.add_job(
                str(job["name"]),
                str(job["job_type"]),
                dict(job.get("payload") or {}),
                interval_minutes=int(job.get("interval_minutes", 0)),
            )
            counts["jobs"] += 1

    return counts
