"""Local RAG / Document Knowledge Base for Sayanox Agent.

Pure SQLite + chunked scoring (works everywhere including Android/Termux with
zero heavy ML dependencies). Supports .txt, .md, .py, .json, .csv, .yaml, .html,
and optional .pdf (when pypdf is installed).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .tools.base import BaseTool
from .tools.web_fetch import html_to_text

SUPPORTED_EXTENSIONS = {".txt", ".md", ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".rst", ".log", ".pdf"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def chunk_text(text: str, chunk_size: int = 700, overlap: int = 100) -> List[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    chunks: List[str] = []
    start = 0
    step = max(100, chunk_size - overlap)
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        snippet = clean[start:end].strip()
        if snippet:
            chunks.append(snippet)
        if end >= len(clean):
            break
        start += step
    return chunks


def read_document_file(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            return "\n\n".join((page.extract_text() or "") for page in reader.pages)
        except ImportError as e:
            raise RuntimeError("PDF support requires optional package: pip install pypdf") from e
    raw = path.read_text(encoding="utf-8", errors="replace")
    if suffix in (".html", ".htm"):
        return html_to_text(raw, max_chars=200000)
    return raw


class KnowledgeBase:
    """Chunked document store backed by SQLite."""

    def __init__(self, db_path: str = "./data/knowledge.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_db()

    def _init_db(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                source TEXT DEFAULT '',
                tags TEXT DEFAULT '',
                char_count INTEGER DEFAULT 0,
                chunk_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                FOREIGN KEY(doc_id) REFERENCES kb_documents(id) ON DELETE CASCADE
            )
            """
        )
        self.conn.commit()

    def add_document(
        self,
        title: str,
        content: str,
        source: str = "manual",
        tags: str = "",
        chunk_size: int = 700,
        overlap: int = 100,
    ) -> Dict[str, Any]:
        chunks = chunk_text(content, chunk_size=chunk_size, overlap=overlap)
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO kb_documents (title, source, tags, char_count, chunk_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (title.strip() or "Untitled", source, tags.strip(), len(content or ""), len(chunks), _now_iso()),
        )
        doc_id = int(cur.lastrowid)
        for idx, chunk in enumerate(chunks):
            cur.execute(
                "INSERT INTO kb_chunks (doc_id, chunk_index, content) VALUES (?, ?, ?)",
                (doc_id, idx, chunk),
            )
        self.conn.commit()
        return {"id": doc_id, "title": title, "chunks": len(chunks), "chars": len(content or "")}

    def ingest_path(self, path: str | Path, tags: str = "") -> List[Dict[str, Any]]:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"Path not found: {path}")
        results: List[Dict[str, Any]] = []
        files = [target] if target.is_file() else sorted(p for p in target.rglob("*") if p.is_file())
        for fp in files:
            if fp.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            text = read_document_file(fp)
            if text.strip():
                results.append(self.add_document(title=fp.name, content=text, source=str(fp), tags=tags))
        return results

    def list_documents(self, limit: int = 100) -> List[Dict[str, Any]]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, title, source, tags, char_count, chunk_count, created_at FROM kb_documents ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [
            {
                "id": r[0],
                "title": r[1],
                "source": r[2],
                "tags": r[3],
                "char_count": r[4],
                "chunk_count": r[5],
                "created_at": r[6],
            }
            for r in cur.fetchall()
        ]

    def delete_document(self, doc_id: int) -> bool:
        cur = self.conn.cursor()
        cur.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
        cur.execute("DELETE FROM kb_documents WHERE id = ?", (doc_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        tokens = [t.lower() for t in re.findall(r"\w+", query or "") if len(t) >= 2]
        if not tokens:
            return []
        cur = self.conn.cursor()
        cur.execute(
            """
            SELECT c.doc_id, d.title, d.source, c.chunk_index, c.content
            FROM kb_chunks c
            JOIN kb_documents d ON d.id = c.doc_id
            """
        )
        scored: List[tuple[int, Dict[str, Any]]] = []
        for doc_id, title, source, chunk_index, content in cur.fetchall():
            low = f"{title} {content}".lower()
            score = sum(low.count(t) for t in tokens)
            if score > 0:
                scored.append(
                    (
                        score,
                        {
                            "doc_id": doc_id,
                            "title": title,
                            "source": source,
                            "chunk_index": chunk_index,
                            "score": score,
                            "content": content,
                        },
                    )
                )
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:limit]]

    def stats(self) -> Dict[str, int]:
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM kb_documents")
        docs = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM kb_chunks")
        chunks = int(cur.fetchone()[0])
        return {"documents": docs, "chunks": chunks}


class KnowledgeSearchTool(BaseTool):
    name = "knowledge_search"
    description = "Search the user's local Knowledge Base (uploaded documents, manuals, notes, code files)."
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"},
            "limit": {"type": "integer", "description": "Max chunks to return (default 4)", "default": 4},
        },
        "required": ["query"],
    }

    def __init__(self, kb: KnowledgeBase):
        self.kb = kb

    async def execute(self, query: str, limit: int = 4) -> str:
        hits = self.kb.search(query, limit=max(1, min(limit, 10)))
        if not hits:
            return "No matching documents found in the local Knowledge Base."
        return "\n\n".join(
            f"[{h['title']} · chunk {h['chunk_index']}]\n{h['content']}" for h in hits
        )
