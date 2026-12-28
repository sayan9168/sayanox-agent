"""Tests for v0.4.0 features: Local RAG KB, Plugins, Safety/Audit/Approvals, LLM profiles, SSE streaming, and 10 new connectors."""

from pathlib import Path

from fastapi.testclient import TestClient

from src.agent import SayanoxAgent
from src.knowledge import KnowledgeBase, chunk_text
from src.plugins import PluginManager
from src.safety import SafetyManager, redact_args
from src.server import create_app
from src.tools import CalculatorTool, ToolRegistry


class FakeLLM:
    provider = "ollama"
    model = "fake-model"

    def __init__(self):
        self.profiles = {"fast": {"model": "fast-model", "temperature": 0.2, "max_tokens": 512}}

    def apply_profile(self, name: str):
        if name not in self.profiles:
            raise KeyError(name)
        return {"profile": name, **self.profiles[name]}

    def get_stats(self):
        return {"provider": self.provider, "model": self.model, "requests": 1, "errors": 0, "avg_latency_ms": 5.0}

    async def chat(self, messages, tools=None, stream=False):
        return {"content": "Streaming hello from Sayanox v0.4!", "tool_calls": None}

    async def list_models(self):
        return ["fake-model"]


def test_knowledge_base_chunking_ingest_and_search(tmp_path: Path):
    chunks = chunk_text("A" * 1600, chunk_size=700, overlap=100)
    assert len(chunks) >= 3

    kb = KnowledgeBase(db_path=str(tmp_path / "kb.db"))
    doc_file = tmp_path / "guide.md"
    doc_file.write_text("# Sayanox Guide\nLocal AI runs privately in West Bengal using Ollama.", encoding="utf-8")

    ingested = kb.ingest_path(doc_file, tags="docs")
    assert len(ingested) == 1
    assert kb.stats()["documents"] == 1

    hits = kb.search("West Bengal Ollama")
    assert len(hits) == 1
    assert hits[0]["title"] == "guide.md"
    assert kb.delete_document(hits[0]["doc_id"]) is True
    assert kb.stats()["documents"] == 0


def test_plugin_loader_and_error_isolation(tmp_path: Path):
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    (pdir / "good.py").write_text(
        """
from src.tools.base import BaseTool
class PingTool(BaseTool):
    name = "plugin_ping"
    description = "pong"
    parameters = {"type": "object", "properties": {}}
    async def execute(self):
        return "pong"
def register(reg):
    reg.register(PingTool())
""",
        encoding="utf-8",
    )
    (pdir / "broken.py").write_text("raise RuntimeError('boom')", encoding="utf-8")

    reg = ToolRegistry()
    pm = PluginManager(reg, plugin_dir=str(pdir))
    loaded = pm.load_all()
    assert len(loaded) == 2
    assert "plugin_ping" in reg.names()
    statuses = {x["plugin"]: x["status"] for x in loaded}
    assert statuses["good"] == "loaded"
    assert statuses["broken"] == "error"


def test_safety_redaction_audit_and_approvals(tmp_path: Path):
    redacted = redact_args({"api_key": "secret123", "nested": {"password": "pw", "city": "Kolkata"}})
    assert redacted["api_key"] == "***REDACTED***"
    assert redacted["nested"]["password"] == "***REDACTED***"
    assert redacted["nested"]["city"] == "Kolkata"

    sm = SafetyManager(db_path=str(tmp_path / "audit.db"), approval_mode="confirm")
    assert sm.needs_approval("conn_gmail_send", {"to": "a@b.com"}) is True
    assert sm.needs_approval("filesystem", {"action": "delete", "path": "x"}) is True
    assert sm.needs_approval("calculator", {"expression": "1+1"}) is False

    aid = sm.queue_approval("conn_gmail_send", {"to": "a@b.com", "token": "xyz"})
    pending = sm.list_approvals("pending")
    assert len(pending) == 1
    assert pending[0]["arguments"]["token"] == "***REDACTED***"
    assert sm.resolve_approval(aid, "approved", "sent") is True
    assert sm.list_approvals("pending") == []

    sm.log_event("calculator", {"token": "hidden", "expr": "2+2"}, "ok", duration_ms=12, output="4")
    events = sm.list_audit()
    assert events[0]["arguments"]["token"] == "***REDACTED***"


def test_v04_api_endpoints_and_sse_streaming(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem.db').as_posix()}"
  auto_summarize: false
knowledge:
  db_path: "{(tmp_path / 'kb.db').as_posix()}"
safety:
  audit_db_path: "{(tmp_path / 'audit.db').as_posix()}"
  approval_mode: "confirm"
productivity:
  db_path: "{(tmp_path / 'prod.db').as_posix()}"
scheduler:
  db_path: "{(tmp_path / 'sched.db').as_posix()}"
connectors_state_path: "{(tmp_path / 'conn.json').as_posix()}"
plugins:
  enabled: true
  dir: "plugins"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    agent = SayanoxAgent(config_path=str(cfg))
    agent.llm = FakeLLM()
    app = create_app(config_path=str(cfg), agent=agent)

    with TestClient(app) as tc:
        # Knowledge Base
        add_kb = tc.post("/api/kb/text", json={"title": "FAQ", "content": "Sayanox supports Bengali voice and 30 connectors."})
        assert add_kb.status_code == 200
        hits = tc.get("/api/kb/search?q=Bengali").json()["results"]
        assert len(hits) == 1
        assert tc.delete(f"/api/kb/{add_kb.json()['id']}").status_code == 200

        # Plugins
        plugins = tc.get("/api/plugins").json()["plugins"]
        assert any(p["plugin"] == "example_greeting" for p in plugins)

        # Streaming SSE chat
        import json as _json

        stream_resp = tc.post("/api/chat/stream", json={"message": "Hi"})
        assert stream_resp.status_code == 200
        tokens = [
            _json.loads(line[len("data: "):]).get("token", "")
            for line in stream_resp.text.splitlines()
            if line.startswith("data: ")
        ]
        full_stream = "".join(tokens)
        assert "Sayanox v0.4!" in full_stream
        assert '"done": true' in stream_resp.text

        # LLM Stats & Profiles
        assert tc.get("/api/llm/stats").status_code == 200
        assert tc.post("/api/llm/profile", json={"profile": "fast"}).status_code == 200

        # Human-in-the-loop Approval Execution
        aid = agent.safety.queue_approval("calculator", {"expression": "8*8"})
        approve_resp = tc.post(f"/api/approvals/{aid}/approve")
        assert approve_resp.status_code == 200
        assert approve_resp.json()["output"] == "64"
        assert len(tc.get("/api/audit").json()["events"]) >= 1
