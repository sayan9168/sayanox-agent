"""Tests for enhanced MemoryStore (extraction, migration, search, summarization)."""

import sqlite3
from pathlib import Path

from src.memory import MemoryStore, extract_facts_heuristic


def test_bilingual_fact_extraction():
    facts_en = extract_facts_heuristic("My name is Sayan and I live in West Bengal. I love local AI.")
    categories = {f["category"] for f in facts_en}
    assert "identity" in categories
    assert "location" in categories
    assert "preference" in categories

    facts_bn = extract_facts_heuristic("আমার নাম সায়ন। মনে রাখো আমি বাংলায় কথা বলতে পছন্দ করি")
    bn_categories = {f["category"] for f in facts_bn}
    assert "identity" in bn_categories
    assert "reminder" in bn_categories


def test_legacy_db_migration(tmp_path: Path):
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE facts (id INTEGER PRIMARY KEY AUTOINCREMENT, fact TEXT NOT NULL UNIQUE, source TEXT, created_at TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO facts (fact, source, created_at) VALUES (?, ?, ?)",
        ("User prefers dark mode", "old", "2026-01-01T00:00:00"),
    )
    conn.commit()
    conn.close()

    store = MemoryStore(db_path=str(db_file))
    facts = store.list_facts()
    assert len(facts) == 1
    assert facts[0]["fact"] == "User prefers dark mode"
    assert facts[0]["category"] == "general"


async def test_summarize_export_import_delete(tmp_path: Path):
    store = MemoryStore(db_path=str(tmp_path / "mem.db"))
    store.add_message("user", "Tell me about local AI models")
    store.add_message("assistant", "Ollama runs models locally.")
    store.add_message("user", "How do I build an Android APK on GitHub Actions?")
    store.add_message("assistant", "Use gradle assembleDebug in GitHub Actions.")

    summary = await store.summarize_history(llm=None, prune=True, keep_recent=2)
    assert "Recent user topics" in summary
    assert store.count_messages() == 2

    fid = store.add_fact("I live in West Bengal", source="test", category="location")
    assert fid is not None
    assert "West Bengal" in store.search_facts("Bengal")[0]

    exported = store.export_memory()
    store.clear()
    assert store.stats()["facts"] == 0

    imported = store.import_memory(exported)
    assert imported["facts_imported"] == 1
    assert store.get_latest_summary() is not None
    assert store.delete_fact(store.list_facts()[0]["id"]) is True
