"""Persistent short-term and long-term memory for the agent."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

try:
    import chromadb
    from chromadb.config import Settings
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    logger.warning("chromadb not installed – long-term semantic memory disabled")


class MemoryStore:
    def __init__(
        self,
        db_path: str = "./data/memory.db",
        collection_name: str = "long_term_memory",
        embedding_model: str = "nomic-ai/nomic-embed-text-v1.5",
        max_history: int = 50,
        enabled: bool = True,
    ):
        self.enabled = enabled
        self.max_history = max_history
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
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def add_message(self, role: str, content: str, tool_calls: Any = None):
        if not self.enabled:
            return
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO messages (role, content, tool_calls, created_at) VALUES (?, ?, ?, ?)",
            (role, content, json.dumps(tool_calls) if tool_calls else None, datetime.utcnow().isoformat()),
        )
        self.conn.commit()
        cur.execute(
            "DELETE FROM messages WHERE id NOT IN (SELECT id FROM messages ORDER BY id DESC LIMIT ?)",
            (self.max_history * 2,),
        )
        self.conn.commit()

    def get_recent_messages(self, limit: Optional[int] = None) -> List[Dict[str, str]]:
        if not self.enabled:
            return []
        limit = limit or self.max_history
        cur = self.conn.cursor()
        cur.execute(
            "SELECT role, content, tool_calls FROM messages ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cur.fetchall()
        messages = []
        for role, content, tool_calls in reversed(rows):
            msg: Dict[str, Any] = {"role": role, "content": content}
            if tool_calls:
                try:
                    msg["tool_calls"] = json.loads(tool_calls)
                except Exception:
                    pass
            messages.append(msg)
        return messages

    def add_fact(self, fact: str, source: str = "conversation"):
        if not self.enabled:
            return
        cur = self.conn.cursor()
        try:
            cur.execute(
                "INSERT OR IGNORE INTO facts (fact, source, created_at) VALUES (?, ?, ?)",
                (fact.strip(), source, datetime.utcnow().isoformat()),
            )
            self.conn.commit()
        except Exception as e:
            logger.debug(f"Fact insert skipped: {e}")

        if self.collection is not None:
            try:
                self.collection.add(
                    documents=[fact],
                    ids=[f"fact_{hash(fact)}"],
                    metadatas=[{"source": source}],
                )
            except Exception as e:
                logger.debug(f"Vector add failed: {e}")

    def search_facts(self, query: str, n: int = 5) -> List[str]:
        if not self.enabled or self.collection is None:
            cur = self.conn.cursor()
            cur.execute("SELECT fact FROM facts ORDER BY id DESC LIMIT ?", (n,))
            return [r[0] for r in cur.fetchall()]

        try:
            results = self.collection.query(query_texts=[query], n_results=n)
            return results["documents"][0] if results["documents"] else []
        except Exception as e:
            logger.warning(f"Vector search failed: {e}")
            return []

    def clear(self):
        cur = self.conn.cursor()
        cur.execute("DELETE FROM messages")
        cur.execute("DELETE FROM facts")
        self.conn.commit()
        if self.collection is not None:
            try:
                self.chroma.delete_collection(self.collection.name)
                self.collection = self.chroma.get_or_create_collection(name=self.collection.name)
            except Exception:
                pass
        logger.info("Memory cleared")
