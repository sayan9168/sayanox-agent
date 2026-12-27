"""Persistent short-term and long-term memory with fact extraction & summarization."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from .llm import LLMBackend

try:
    import chromadb
    from chromadb.config import Settings
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    logger.debug("chromadb not installed – using SQLite keyword fallback for long-term memory")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Bilingual (English + Bengali) lightweight heuristic patterns for offline fact extraction.
_FACT_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("identity", re.compile(r"\b(?:my name is|i am called|call me)\s+([^\n.,!?]{2,60})", re.I)),
    ("identity", re.compile(r"আমার\s+নাম\s+([^\n.,!?।]{2,60})", re.I)),
    ("location", re.compile(r"\b(?:i live in|i am from|i'm from|i stay in)\s+([^\n.,!?]{2,60})", re.I)),
    ("location", re.compile(r"আমি\s+([^\n.,!?।]{2,40})\s*(?:এ|তে|থেকে)\s*(?:থাকি|এসেছি)", re.I)),
    ("preference", re.compile(r"\b(?:i prefer|i like|i love|my favorite\s+\w+\s+is)\s+([^\n.,!?]{2,80})", re.I)),
    ("preference", re.compile(r"(?:আমার\s+পছন্দ|আমি\s+পছন্দ\s+করি)\s+([^\n.,!?।]{2,80})", re.I)),
    ("work", re.compile(r"\b(?:i work as|i work at|i am working on|my project is)\s+([^\n.,!?]{2,80})", re.I)),
    ("goal", re.compile(r"\b(?:my goal is|i want to build|i am building)\s+([^\n.,!?]{2,80})", re.I)),
    ("reminder", re.compile(r"\b(?:remember that|remember:|please remember|don't forget)\s+([^\n]{3,200})", re.I)),
    ("reminder", re.compile(r"(?:মনে\s+রাখো|মনে\s+রেখো|ভুলে\s+যেও\s+না)[:\s,]*([^\n]{3,200})", re.I)),
]


def extract_facts_heuristic(text: str) -> List[Dict[str, str]]:
    """Extract structured candidate facts from a user message without an LLM call."""
    if not text or not text.strip():
        return []

    found: List[Dict[str, str]] = []
    seen: set[str] = set()
    cleaned = text.strip()

    for category, pattern in _FACT_PATTERNS:
        for match in pattern.finditer(cleaned):
            snippet = match.group(0).strip(" .,:;")
            normalized = snippet.lower()
            if len(snippet) >= 5 and normalized not in seen:
                seen.add(normalized)
                found.append({"fact": snippet, "category": category, "confidence": "0.8"})

    return found


def _parse_json_list(raw: str) -> List[Dict[str, Any]]:
    """Extract a JSON array of fact objects from potentially noisy LLM output."""
    if not raw:
        return []
    raw = raw.strip()
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    candidate = match.group(0) if match else raw
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict) and item.get("fact")]
    except json.JSONDecodeError:
        pass
    return []


class MemoryStore:
    def __init__(
        self,
        db_path: str = "./data/memory.db",
        collection_name: str = "long_term_memory",
        embedding_model: str = "nomic-ai/nomic-embed-text-v1.5",
        max_history: int = 50,
        enabled: bool = True,
        auto_extract_facts: bool = True,
        use_llm_extraction: bool = False,
        auto_summarize: bool = True,
        summarize_after: int = 30,
        keep_recent_after_summary: int = 12,
    ):
        self.enabled = enabled
        self.max_history = max_history
        self.auto_extract_facts = auto_extract_facts
        self.use_llm_extraction = use_llm_extraction
        self.auto_summarize = auto_summarize
        self.summarize_after = summarize_after
        self.keep_recent_after_summary = keep_recent_after_summary
        self.embedding_model = embedding_model
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

        self.collection = None
        if enabled and CHROMA_AVAILABLE:
            try:
                self.chroma = chromadb.PersistentClient(
                    path=str(self.db_path.parent / "chroma"),
                    settings=Settings(anonymized_telemetry=False),
                )
                self.collection = self.chroma.get_or_create_collection(
                    name=collection_name,
                    metadata={"hnsw:space": "cosine"},
                )
                logger.info("Long-term vector memory ready")
            except Exception as e:
                logger.warning(f"ChromaDB init failed: {e}")

    def _init_db(self):
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_calls TEXT,
                session_id TEXT DEFAULT 'default',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact TEXT NOT NULL UNIQUE,
                source TEXT,
                category TEXT DEFAULT 'general',
                confidence REAL DEFAULT 0.8,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                summary TEXT NOT NULL,
                message_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        # Safe migration for existing databases created by v0.1.0 / v0.2.0
        cur.execute("PRAGMA table_info(messages)")
        msg_cols = {row[1] for row in cur.fetchall()}
        if "session_id" not in msg_cols:
            cur.execute("ALTER TABLE messages ADD COLUMN session_id TEXT DEFAULT 'default'")

        cur.execute("PRAGMA table_info(facts)")
        columns = {row[1] for row in cur.fetchall()}
        if "category" not in columns:
            cur.execute("ALTER TABLE facts ADD COLUMN category TEXT DEFAULT 'general'")
        if "confidence" not in columns:
            cur.execute("ALTER TABLE facts ADD COLUMN confidence REAL DEFAULT 0.8")
        if "updated_at" not in columns:
            cur.execute("ALTER TABLE facts ADD COLUMN updated_at TEXT")
        self.conn.commit()

    def _fact_id(self, fact: str) -> str:
        return f"fact_{sha256(fact.strip().lower().encode('utf-8')).hexdigest()[:16]}"

    def add_message(self, role: str, content: str, tool_calls: Any = None, session_id: str = "default"):
        if not self.enabled:
            return
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO messages (role, content, tool_calls, session_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (role, content, json.dumps(tool_calls) if tool_calls else None, session_id or "default", _utcnow_iso()),
        )
        self.conn.commit()
        cur.execute(
            "DELETE FROM messages WHERE session_id = ? AND id NOT IN (SELECT id FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?)",
            (session_id or "default", session_id or "default", self.max_history * 2),
        )
        self.conn.commit()

    def list_sessions(self) -> List[Dict[str, Any]]:
        if not self.enabled:
            return []
        cur = self.conn.cursor()
        cur.execute(
            "SELECT session_id, COUNT(*), MAX(created_at) FROM messages GROUP BY session_id ORDER BY MAX(created_at) DESC"
        )
        return [
            {"session_id": r[0] or "default", "messages": int(r[1]), "last_active": r[2]}
            for r in cur.fetchall()
        ]

    def delete_session(self, session_id: str) -> int:
        if not self.enabled:
            return 0
        cur = self.conn.cursor()
        cur.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        self.conn.commit()
        return cur.rowcount

    def count_messages(self, session_id: Optional[str] = None) -> int:
        if not self.enabled:
            return 0
        cur = self.conn.cursor()
        if session_id:
            cur.execute("SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,))
        else:
            cur.execute("SELECT COUNT(*) FROM messages")
        return int(cur.fetchone()[0])

    def get_recent_messages(self, limit: Optional[int] = None, session_id: str = "default") -> List[Dict[str, Any]]:
        if not self.enabled:
            return []
        limit = limit or self.max_history
        cur = self.conn.cursor()
        cur.execute(
            "SELECT role, content, tool_calls FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id or "default", limit),
        )
        rows = cur.fetchall()
        messages: List[Dict[str, Any]] = []
        for role, content, tool_calls in reversed(rows):
            msg: Dict[str, Any] = {"role": role, "content": content}
            if tool_calls:
                try:
                    msg["tool_calls"] = json.loads(tool_calls)
                except Exception:
                    pass
            messages.append(msg)
        return messages

    def add_fact(
        self,
        fact: str,
        source: str = "conversation",
        category: str = "general",
        confidence: float = 0.8,
    ) -> Optional[int]:
        if not self.enabled or not fact or not fact.strip():
            return None
        clean_fact = fact.strip()
        now = _utcnow_iso()
        cur = self.conn.cursor()
        try:
            cur.execute(
                """
                INSERT INTO facts (fact, source, category, confidence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(fact) DO UPDATE SET
                    category = excluded.category,
                    confidence = MAX(facts.confidence, excluded.confidence),
                    updated_at = excluded.updated_at
                """,
                (clean_fact, source, category, float(confidence), now, now),
            )
            self.conn.commit()
            cur.execute("SELECT id FROM facts WHERE fact = ?", (clean_fact,))
            row = cur.fetchone()
            fact_id = int(row[0]) if row else None
        except Exception as e:
            logger.debug(f"Fact insert skipped: {e}")
            fact_id = None

        if self.collection is not None:
            try:
                self.collection.upsert(
                    documents=[clean_fact],
                    ids=[self._fact_id(clean_fact)],
                    metadatas=[{"source": source, "category": category}],
                )
            except Exception as e:
                logger.debug(f"Vector upsert failed: {e}")

        return fact_id

    def list_facts(self, limit: int = 100, category: Optional[str] = None) -> List[Dict[str, Any]]:
        if not self.enabled:
            return []
        cur = self.conn.cursor()
        if category:
            cur.execute(
                "SELECT id, fact, source, category, confidence, created_at FROM facts WHERE category = ? ORDER BY id DESC LIMIT ?",
                (category, limit),
            )
        else:
            cur.execute(
                "SELECT id, fact, source, category, confidence, created_at FROM facts ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [
            {
                "id": r[0],
                "fact": r[1],
                "source": r[2],
                "category": r[3] or "general",
                "confidence": r[4] if r[4] is not None else 0.8,
                "created_at": r[5],
            }
            for r in cur.fetchall()
        ]

    def delete_fact(self, fact_id: int) -> bool:
        if not self.enabled:
            return False
        cur = self.conn.cursor()
        cur.execute("SELECT fact FROM facts WHERE id = ?", (fact_id,))
        row = cur.fetchone()
        if not row:
            return False
        fact_text = row[0]
        cur.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
        self.conn.commit()
        if self.collection is not None:
            try:
                self.collection.delete(ids=[self._fact_id(fact_text)])
            except Exception:
                pass
        return True

    def search_facts(self, query: str, n: int = 5) -> List[str]:
        if not self.enabled:
            return []

        if self.collection is not None:
            try:
                results = self.collection.query(query_texts=[query], n_results=n)
                docs = results["documents"][0] if results.get("documents") else []
                if docs:
                    return docs
            except Exception as e:
                logger.warning(f"Vector search failed, falling back to SQLite: {e}")

        # Keyword-scored SQLite fallback (works cleanly offline without embeddings)
        cur = self.conn.cursor()
        tokens = [t.lower() for t in re.findall(r"\w+", query or "") if len(t) >= 2]
        if not tokens:
            cur.execute("SELECT fact FROM facts ORDER BY id DESC LIMIT ?", (n,))
            return [r[0] for r in cur.fetchall()]

        cur.execute("SELECT fact FROM facts ORDER BY id DESC LIMIT 200")
        all_facts = [r[0] for r in cur.fetchall()]
        scored: List[tuple[int, str]] = []
        for fact in all_facts:
            low = fact.lower()
            score = sum(1 for t in tokens if t in low)
            if score > 0:
                scored.append((score, fact))
        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            return [f for _, f in scored[:n]]

        return all_facts[:n]

    def extract_and_store_facts(self, user_message: str) -> List[Dict[str, str]]:
        """Offline heuristic extraction + persistence from a conversation turn."""
        if not self.enabled or not self.auto_extract_facts:
            return []
        extracted = extract_facts_heuristic(user_message)
        for item in extracted:
            self.add_fact(
                item["fact"],
                source="auto_extract",
                category=item["category"],
                confidence=float(item.get("confidence", 0.8)),
            )
        return extracted

    async def extract_facts_with_llm(
        self,
        llm: "LLMBackend",
        user_message: str,
        assistant_message: str = "",
    ) -> List[Dict[str, Any]]:
        """Use the local LLM to extract durable user facts, falling back to heuristics."""
        if not self.enabled:
            return []

        prompt = [
            {
                "role": "system",
                "content": (
                    "Extract durable personal facts, preferences, projects, locations, or reminders "
                    "about the user from the conversation. Return ONLY a JSON array of objects like "
                    '[{"fact": "...", "category": "identity|location|preference|work|goal|reminder|general", "confidence": 0.9}]. '
                    "Return [] if there are no durable facts."
                ),
            },
            {
                "role": "user",
                "content": f"User: {user_message}\nAssistant: {assistant_message}",
            },
        ]
        try:
            resp = await llm.chat(prompt, tools=None, stream=False)
            items = _parse_json_list(resp.get("content", ""))
            for item in items:
                self.add_fact(
                    str(item["fact"]),
                    source="llm_extract",
                    category=str(item.get("category", "general")),
                    confidence=float(item.get("confidence", 0.85)),
                )
            if items:
                return items
        except Exception as e:
            logger.debug(f"LLM fact extraction failed, using heuristics: {e}")

        return self.extract_and_store_facts(user_message)

    def get_latest_summary(self) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, summary, message_count, created_at FROM summaries ORDER BY id DESC LIMIT 1"
        )
        row = cur.fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "summary": row[1],
            "message_count": row[2],
            "created_at": row[3],
        }

    def save_summary(self, summary: str, message_count: int = 0) -> int:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO summaries (summary, message_count, created_at) VALUES (?, ?, ?)",
            (summary.strip(), message_count, _utcnow_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def _fallback_summarize(self, messages: List[Dict[str, Any]], previous_summary: Optional[str]) -> str:
        lines: List[str] = []
        if previous_summary:
            lines.append(f"Earlier context: {previous_summary[:400]}")
        user_points = [
            m["content"].strip().replace("\n", " ")[:140]
            for m in messages
            if m.get("role") == "user" and m.get("content", "").strip()
        ]
        if user_points:
            lines.append("Recent user topics: " + "; ".join(user_points[-6:]))
        return "\n".join(lines).strip() or "No significant conversation content yet."

    async def summarize_history(
        self,
        llm: Optional["LLMBackend"] = None,
        prune: bool = False,
        keep_recent: Optional[int] = None,
    ) -> str:
        """Summarize conversation history using LLM (or deterministic fallback) and optionally prune old turns."""
        if not self.enabled:
            return ""
        messages = self.get_recent_messages(limit=self.max_history * 2)
        if not messages:
            return "No messages to summarize."

        keep = keep_recent if keep_recent is not None else self.keep_recent_after_summary
        to_summarize = messages[:-keep] if (prune and len(messages) > keep) else messages
        if not to_summarize:
            return self.get_latest_summary()["summary"] if self.get_latest_summary() else ""

        prev = self.get_latest_summary()
        prev_text = prev["summary"] if prev else None
        summary_text = ""

        if llm is not None:
            transcript = "\n".join(
                f"{m['role'].upper()}: {str(m.get('content', ''))[:500]}"
                for m in to_summarize[-40:]
            )
            prompt = [
                {
                    "role": "system",
                    "content": (
                        "Summarize this conversation concisely in 4-6 bullet points, preserving "
                        "user goals, decisions, key facts, and open tasks. Preserve Bengali terms if used."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        (f"Previous summary:\n{prev_text}\n\n" if prev_text else "")
                        + f"Conversation to summarize:\n{transcript}"
                    ),
                },
            ]
            try:
                resp = await llm.chat(prompt, tools=None, stream=False)
                summary_text = (resp.get("content") or "").strip()
            except Exception as e:
                logger.debug(f"LLM summarization failed, using fallback: {e}")

        if not summary_text:
            summary_text = self._fallback_summarize(to_summarize, prev_text)

        self.save_summary(summary_text, message_count=len(to_summarize))

        if prune and len(messages) > keep:
            cur = self.conn.cursor()
            cur.execute(
                "DELETE FROM messages WHERE id NOT IN (SELECT id FROM messages ORDER BY id DESC LIMIT ?)",
                (keep,),
            )
            self.conn.commit()

        return summary_text

    def stats(self) -> Dict[str, Any]:
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM messages")
        msg_count = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM facts")
        fact_count = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM summaries")
        summary_count = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(DISTINCT session_id) FROM messages")
        session_count = int(cur.fetchone()[0])
        return {
            "enabled": self.enabled,
            "messages": msg_count,
            "sessions": session_count,
            "facts": fact_count,
            "summaries": summary_count,
            "vector_memory": self.collection is not None,
        }

    def export_memory(self) -> Dict[str, Any]:
        return {
            "exported_at": _utcnow_iso(),
            "facts": self.list_facts(limit=10000),
            "messages": self.get_recent_messages(limit=self.max_history * 2),
            "latest_summary": self.get_latest_summary(),
        }

    def import_memory(self, payload: Dict[str, Any]) -> Dict[str, int]:
        facts_added = 0
        for f in payload.get("facts", []):
            if isinstance(f, str):
                if self.add_fact(f, source="import"):
                    facts_added += 1
            elif isinstance(f, dict) and f.get("fact"):
                if self.add_fact(
                    str(f["fact"]),
                    source=str(f.get("source", "import")),
                    category=str(f.get("category", "general")),
                    confidence=float(f.get("confidence", 0.8)),
                ):
                    facts_added += 1

        summary = payload.get("latest_summary")
        if isinstance(summary, dict) and summary.get("summary"):
            self.save_summary(str(summary["summary"]), int(summary.get("message_count", 0)))

        return {"facts_imported": facts_added}

    def clear(self):
        cur = self.conn.cursor()
        cur.execute("DELETE FROM messages")
        cur.execute("DELETE FROM facts")
        cur.execute("DELETE FROM summaries")
        self.conn.commit()
        if self.collection is not None:
            try:
                name = self.collection.name
                self.chroma.delete_collection(name)
                self.collection = self.chroma.get_or_create_collection(name=name)
            except Exception:
                pass
        logger.info("Memory cleared")
