"""Tests for extended features: WebFetch, Notes, Reminders, TextUtils, SystemInfo, Workflows, Scheduler, Sessions & API."""

from pathlib import Path

from fastapi.testclient import TestClient

from src.agent import SayanoxAgent
from src.scheduler import TaskScheduler
from src.server import create_app
from src.tools.notes import NotesTool, ProductivityStore, RemindersTool
from src.tools.system_info import collect_system_info
from src.tools.text_utils import TextUtilsTool
from src.tools.web_fetch import WebFetchTool, _is_safe_url, html_to_text
from src.workflows import WorkflowManager


class FakeLLM:
    provider = "ollama"
    model = "fake-model"

    async def chat(self, messages, tools=None, stream=False):
        return {"content": f"OK: {messages[-1]['content'][:50]}", "tool_calls": None}

    async def list_models(self):
        return ["fake-model"]


async def test_web_fetch_safety_and_html_clean():
    assert _is_safe_url("http://127.0.0.1:8000/secret") is False
    assert _is_safe_url("http://192.168.1.10/admin") is False
    assert _is_safe_url("file:///etc/passwd") is False
    assert _is_safe_url("https://example.com/article") is True

    text = html_to_text("<html><script>bad()</script><body><h1>Hello</h1><p>World &amp; AI</p></body></html>")
    assert "Hello" in text
    assert "World & AI" in text
    assert "bad()" not in text

    tool = WebFetchTool()
    blocked = await tool.execute("http://localhost:11434/api/tags")
    assert "Blocked" in blocked


async def test_notes_and_reminders(tmp_path: Path):
    store = ProductivityStore(db_path=str(tmp_path / "prod.db"))
    notes = NotesTool(store)
    rem = RemindersTool(store)

    assert "Saved note" in await notes.execute("add", title="Idea", content="Build Sayanox Android v0.3", tags="ai")
    assert "Sayanox Android" in await notes.execute("search", query="Android")
    assert "Deleted note" in await notes.execute("delete", note_id=1)

    assert "Added reminder" in await rem.execute("add", title="Release APK", due_at="2026-12-30")
    assert "Release APK" in await rem.execute("list")
    assert "Completed reminder" in await rem.execute("complete", reminder_id=1)
    assert "No pending reminders" in await rem.execute("list")


async def test_text_utils_and_system_info():
    tu = TextUtilsTool()
    assert "Words: 2" in await tu.execute("word_count", "hello world")
    assert await tu.execute("base64_decode", await tu.execute("base64_encode", "সায়নক্স")) == "সায়নক্স"
    assert len(await tu.execute("sha256", "sayanox")) == 64
    assert len(await tu.execute("uuid")) == 36
    assert "\n" in await tu.execute("json_format", '{"a":1,"b":2}')

    info = collect_system_info()
    assert "os" in info and "local_ip" in info


async def test_workflows_and_scheduler(tmp_path: Path):
    wm = WorkflowManager()
    wfs = wm.list_workflows()
    assert len(wfs) >= 8
    prompt = wm.render_prompt("daily_briefing", "Dhaka")
    assert "Dhaka" in prompt

    sched = TaskScheduler(db_path=str(tmp_path / "sched.db"))
    jid = sched.add_job("Calc Job", "tool", {"name": "calculator", "arguments": {"expression": "3*4"}}, interval_minutes=60, run_in_minutes=0)
    assert jid >= 1

    async def fake_exec(job_type, payload):
        return f"ran:{job_type}:{payload['name']}"

    res = await sched.run_due(fake_exec)
    assert len(res) == 1
    assert "ran:tool:calculator" in res[0]["output"]
    assert sched.delete_job(jid) is True


def test_extended_fastapi_endpoints_and_sessions(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem.db').as_posix()}"
  auto_summarize: false
productivity:
  db_path: "{(tmp_path / 'prod.db').as_posix()}"
scheduler:
  db_path: "{(tmp_path / 'sched.db').as_posix()}"
connectors_state_path: "{(tmp_path / 'connectors.json').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    agent = SayanoxAgent(config_path=str(cfg))
    agent.llm = FakeLLM()
    app = create_app(config_path=str(cfg), agent=agent)

    with TestClient(app) as tc:
        # Connectors & Catalog
        cat = tc.get("/api/connectors/catalog")
        assert cat.status_code == 200
        assert len(cat.json()["connectors"]) == 40
        assert len(cat.json()["mcp_templates"]) == 10

        cfg_resp = tc.post("/api/connectors/github/configure", json={"config": {"token": "ghp_abcdef123456"}, "enabled": True})
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["configured"] is True
        assert "abcdef" not in cfg_resp.text

        # Multi-session chat
        tc.post("/api/chat", json={"message": "Hello session A", "session_id": "sess-a"})
        tc.post("/api/chat", json={"message": "Hello session B", "session_id": "sess-b"})
        sessions = tc.get("/api/sessions").json()["sessions"]
        assert {s["session_id"] for s in sessions} >= {"sess-a", "sess-b"}
        assert tc.delete("/api/sessions/sess-b").status_code == 200

        # Notes & Reminders
        note_id = tc.post("/api/notes", json={"title": "Test", "content": "Note body"}).json()["id"]
        assert len(tc.get("/api/notes").json()["notes"]) == 1
        assert tc.delete(f"/api/notes/{note_id}").status_code == 200

        rem_id = tc.post("/api/reminders", json={"title": "Ship it"}).json()["id"]
        assert tc.post(f"/api/reminders/{rem_id}/complete").status_code == 200

        # Workflows, Scheduler & System Info
        assert len(tc.get("/api/workflows").json()["workflows"]) >= 8
        wf_run = tc.post("/api/workflows/daily_briefing/run", json={"input": "Kolkata"})
        assert wf_run.status_code == 200

        job_id = tc.post("/api/scheduler", json={"name": "Echo", "job_type": "tool", "payload": {"name": "calculator", "arguments": {"expression": "2+2"}}}).json()["id"]
        ran = tc.post("/api/scheduler/run-due").json()["results"]
        assert any(r["id"] == job_id and r["output"] == "4" for r in ran)

        assert tc.get("/api/system/info").status_code == 200
