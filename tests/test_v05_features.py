"""Tests for v0.5.0 features: auth/rate-limit, full backup/restore, personas, and 10 new connectors (total 40)."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from src.agent import SayanoxAgent
from src.auth import RateLimiter, verify_api_key
from src.backup import export_full_backup, import_full_backup
from src.connectors import ConnectorManager
from src.personas import list_personas
from src.server import create_app
from src.tools import ToolRegistry


def test_auth_and_rate_limiter():
    assert verify_api_key("") is True
    assert verify_api_key("secret", auth_header="Bearer secret") is True
    assert verify_api_key("secret", x_api_key="secret") is True
    assert verify_api_key("secret", auth_header="Bearer wrong") is False
    assert verify_api_key("secret") is False

    rl = RateLimiter(requests_per_minute=2)
    assert rl.allow("1.2.3.4") is True
    assert rl.allow("1.2.3.4") is True
    assert rl.allow("1.2.3.4") is False
    assert rl.allow("5.6.7.8") is True


def test_personas_and_full_backup_roundtrip(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem1.db').as_posix()}"
knowledge:
  db_path: "{(tmp_path / 'kb1.db').as_posix()}"
safety:
  audit_db_path: "{(tmp_path / 'audit1.db').as_posix()}"
productivity:
  db_path: "{(tmp_path / 'prod1.db').as_posix()}"
scheduler:
  db_path: "{(tmp_path / 'sched1.db').as_posix()}"
connectors_state_path: "{(tmp_path / 'conn1.json').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    a1 = SayanoxAgent(config_path=str(cfg))
    assert len(list_personas()) == 6
    p = a1.set_persona("bengali")
    assert p["id"] == "bengali"
    assert a1.active_persona == "bengali"

    a1.memory.add_fact("Lives in West Bengal", category="location")
    a1.productivity.add_note("Plan", "Ship Sayanox v0.5")
    a1.productivity.add_reminder("Tag release")
    a1.kb.add_document("Readme", "Sayanox supports 40 connectors.")
    a1.scheduler.add_job("Daily check", "tool", {"name": "datetime", "arguments": {}})

    snap = export_full_backup(a1)
    assert snap["format"] == "sayanox-backup-v1"

    cfg2 = tmp_path / "config2.yaml"
    cfg2.write_text(
        f"""
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem2.db').as_posix()}"
knowledge:
  db_path: "{(tmp_path / 'kb2.db').as_posix()}"
safety:
  audit_db_path: "{(tmp_path / 'audit2.db').as_posix()}"
productivity:
  db_path: "{(tmp_path / 'prod2.db').as_posix()}"
scheduler:
  db_path: "{(tmp_path / 'sched2.db').as_posix()}"
connectors_state_path: "{(tmp_path / 'conn2.json').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    a2 = SayanoxAgent(config_path=str(cfg2))
    counts = import_full_backup(a2, snap)
    assert counts["facts"] == 1
    assert counts["notes"] == 1
    assert counts["reminders"] == 1
    assert counts["kb_docs"] == 1
    assert counts["jobs"] == 1


def test_api_key_middleware_and_security_headers(tmp_path: Path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
server:
  api_key: "top-secret-key"
memory:
  enabled: true
  db_path: "{(tmp_path / 'mem.db').as_posix()}"
knowledge:
  db_path: "{(tmp_path / 'kb.db').as_posix()}"
safety:
  audit_db_path: "{(tmp_path / 'audit.db').as_posix()}"
productivity:
  db_path: "{(tmp_path / 'prod.db').as_posix()}"
scheduler:
  db_path: "{(tmp_path / 'sched.db').as_posix()}"
connectors_state_path: "{(tmp_path / 'conn.json').as_posix()}"
mcp:
  enabled: false
""",
        encoding="utf-8",
    )
    agent = SayanoxAgent(config_path=str(cfg))
    app = create_app(config_path=str(cfg), agent=agent)

    with TestClient(app) as tc:
        # /api/health stays accessible and includes security headers
        h = tc.get("/api/health")
        assert h.status_code == 200
        assert h.headers.get("x-content-type-options") == "nosniff"
        assert h.headers.get("x-frame-options") == "DENY"

        # Protected endpoints require valid key
        assert tc.get("/api/personas").status_code == 401
        ok = tc.get("/api/personas", headers={"Authorization": "Bearer top-secret-key"})
        assert ok.status_code == 200
        assert len(ok.json()["personas"]) == 6

        exp = tc.get("/api/backup/export", headers={"X-API-Key": "top-secret-key"})
        assert exp.status_code == 200
        assert exp.json()["format"] == "sayanox-backup-v1"


async def test_v05_connectors_mocked(tmp_path: Path):
    mgr = ConnectorManager(registry=ToolRegistry(), state_path=str(tmp_path / "c.json"))
    mgr.configure("cloudflare", {"api_token": "cf_12345"}, enabled=True)
    mgr.configure("resend", {"api_key": "re_12345", "from_email": "a@example.com"}, enabled=True)
    mgr.configure("huggingface", {}, enabled=True)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.side_effect = [
        {"ip": "1.2.3.4", "city": "Kolkata", "region": "WB", "country_name": "India", "timezone": "Asia/Kolkata", "org": "ISP"},
        {"quote": "Build local AI", "author": "Sayanox"},
        [{"id": "Qwen/Qwen2.5-7B", "downloads": 99999}],
        {"result": [{"name": "sayanox.dev", "status": "active", "id": "z1"}]},
        {"id": "email_123"},
    ]

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.get.return_value = mock_resp
    mock_client.post.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_client):
        assert "Kolkata" in await mgr.execute_action("ip_info", "lookup", {})
        assert "Sayanox" in await mgr.execute_action("quotes", "random", {})
        assert "Qwen" in await mgr.execute_action("huggingface", "search_models", {"query": "qwen"})
        assert "sayanox.dev" in await mgr.execute_action("cloudflare", "list_zones", {})
        assert "Resend" in await mgr.execute_action("resend", "send_email", {"to": "u@example.com", "subject": "Hi", "html_body": "<b>Hi</b>"})
