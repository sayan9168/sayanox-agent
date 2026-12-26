"""Tests for MCP client, Voice engine, Multi-Agent orchestration, Bindings, Bridge & API server."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from bindings.sayanox import SayanoxClient, sayanox_tool
from src.agent import SayanoxAgent
from src.bridge import handle_request
from src.mcp_client import MCPClientManager, MCPToolAdapter, load_mcp_json
from src.multi_agent import MultiAgentOrchestrator
from src.server import create_app
from src.tools import CalculatorTool, ToolRegistry
from src.voice import VoiceEngine


class FakeLLM:
    provider = "ollama"
    model = "fake-model"

    async def chat(self, messages, tools=None, stream=False):
        sys_text = messages[0]["content"] if messages else ""
        if "Planner" in sys_text:
            return {
                "content": json.dumps(
                    [
                        {"agent": "researcher", "subtask": "Check context"},
                        {"agent": "coder", "subtask": "Compute result"},
                    ]
                ),
                "tool_calls": None,
            }
        if "Synthesize" in sys_text:
            return {"content": "Final synthesized answer for Sayanox.", "tool_calls": None}
        return {"content": f"Mock reply from model for: {messages[-1]['content'][:40]}", "tool_calls": None}

    async def list_models(self):
        return ["fake-model"]


def test_mcp_json_import_and_adapter(tmp_path: Path):
    cfg_file = tmp_path / "claude_desktop_config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},
                    "n8n": {"url": "http://localhost:5678/mcp/sse"},
                }
            }
        ),
        encoding="utf-8",
    )
    configs = load_mcp_json(cfg_file)
    assert {c.name for c in configs} == {"fs", "n8n"}
    transports = {c.name: c.transport for c in configs}
    assert transports["fs"] == "stdio"
    assert transports["n8n"] == "sse"

    reg = ToolRegistry()
    mgr = MCPClientManager(registry=reg, config_files=[str(cfg_file)], enabled=True)
    assert len(mgr.list_configured_servers()) == 2
    adapter = MCPToolAdapter("n8n", "run-flow", "Run workflow", {}, mgr)
    assert adapter.name == "mcp_n8n_run_flow"


def test_voice_engine_status():
    engine = VoiceEngine(enabled=True, stt_backend="disabled", tts_backend="disabled")
    st = engine.status()
    assert st["stt_backend"] is None
    assert st["tts_backend"] is None


async def test_multi_agent_sequential_and_parallel():
    reg = ToolRegistry()
    reg.register(CalculatorTool())
    orch = MultiAgentOrchestrator(llm=FakeLLM(), tools=reg, memory=None)

    seq = await orch.run("Build a local AI roadmap", mode="sequential")
    assert seq.mode == "sequential"
    assert len(seq.steps) == 2
    assert "synthesized" in seq.final_answer.lower()

    par = await orch.run("Build a local AI roadmap", mode="parallel")
    assert par.mode == "parallel"
    assert len(par.steps) == 2


async def test_agent_bindings_and_bridge(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
agent:
  name: "Test Sayanox"
llm:
  provider: "ollama"
  model: "fake-model"
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem.db').as_posix()}"
  auto_extract_facts: true
  auto_summarize: false
tools:
  enabled: ["calculator", "datetime"]
  filesystem_root: "{(tmp_path / 'ws').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )

    client = SayanoxClient(config_path=str(cfg))
    client.local_agent.llm = FakeLLM()

    @sayanox_tool("greet", "Greet someone", {"type": "object", "properties": {"who": {"type": "string"}}})
    def greet(who: str) -> str:
        return f"নমস্কার, {who}!"

    client.register_tool(greet)
    assert "greet" in client.local_agent.tools.names()
    assert await client.local_agent.tools.execute("greet", {"who": "Sayan"}) == "নমস্কার, Sayan!"

    reply = await client.chat("My name is Sayan. Hello!")
    assert "Mock reply" in reply
    assert any("Sayan" in f["fact"] for f in await client.facts())

    bridge_resp = await handle_request(
        client.local_agent,
        {"id": 42, "method": "tool.execute", "params": {"name": "calculator", "arguments": {"expression": "6 * 7"}}},
    )
    assert bridge_resp["id"] == 42
    assert bridge_resp["result"]["output"] == "42"


def test_fastapi_server_endpoints(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
memory:
  enabled: true
  db_path: "{(tmp_path / 'api.db').as_posix()}"
  auto_summarize: false
tools:
  enabled: ["calculator", "datetime"]
  filesystem_root: "{(tmp_path / 'ws').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    agent = SayanoxAgent(config_path=str(cfg))
    agent.llm = FakeLLM()
    app = create_app(config_path=str(cfg), agent=agent)

    with TestClient(app) as tc:
        assert tc.get("/api/health").status_code == 200
        assert tc.get("/").status_code == 200
        assert tc.get("/styles.css").status_code == 200
        assert tc.get("/app.js").status_code == 200

        calc_resp = tc.post("/api/tools/execute", json={"name": "calculator", "arguments": {"expression": "10+5"}})
        assert calc_resp.json()["output"] == "15"

        chat_resp = tc.post("/api/chat", json={"message": "I live in Kolkata"})
        assert chat_resp.status_code == 200
        assert "reply" in chat_resp.json()

        facts_resp = tc.get("/api/memory/facts")
        assert len(facts_resp.json()["facts"]) >= 1

        team_resp = tc.post("/api/agents/run", json={"task": "Test task", "mode": "sequential"})
        assert team_resp.status_code == 200
        assert "final_answer" in team_resp.json()
