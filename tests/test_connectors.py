"""Tests for Sayanox Agent's 20 connectors ecosystem and ConnectorManager."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.connectors import BUILTIN_CONNECTORS, ConnectorManager, MCP_CATALOG
from src.connectors.base import mask_secret
from src.connectors.knowledge import RSSConnector
from src.tools import ToolRegistry


def test_mask_secret():
    assert mask_secret("") == ""
    assert mask_secret("12345") == "***"
    assert mask_secret("ghp_1234567890abcd") == "gh***cd"


def test_all_40_connectors_registered_and_secrets_masked(tmp_path: Path):
    reg = ToolRegistry()
    mgr = ConnectorManager(registry=reg, state_path=str(tmp_path / "connectors.json"))

    assert len(BUILTIN_CONNECTORS) == 40
    assert len(mgr.list_status()) == 40
    assert len(MCP_CATALOG) == 10

    # Zero-key defaults are immediately active (11 total!)
    assert mgr.active_count() == 11
    for tname in [
        "conn_weather_current",
        "conn_wikipedia_summary",
        "conn_rss_fetch",
        "conn_currency_convert",
        "conn_crypto_price",
        "conn_dictionary_define",
        "conn_reddit_top",
        "conn_ip_info_lookup",
        "conn_hackernews_top",
        "conn_github_public_search",
        "conn_quotes_random",
    ]:
        assert tname in reg.names()

    # Configure GitHub and verify secret masking + dynamic tool registration
    meta = mgr.configure(
        "github",
        {"token": "ghp_supersecrettoken12345", "default_repo": "sayan9168/sayanox-agent"},
        enabled=True,
    )
    assert meta["configured"] is True
    assert "supersecret" not in json.dumps(meta)
    assert meta["config"]["token"] == "gh***45"
    assert "conn_github_list_repos" in reg.names()
    assert mgr.active_count() == 12

    # Re-submitting masked value does NOT overwrite real secret
    mgr.configure("github", {"token": "gh***45"})
    assert mgr.get("github").get_setting("token") == "ghp_supersecrettoken12345"

    # Disable removes tools cleanly from registry
    mgr.set_enabled("github", False)
    assert "conn_github_list_repos" not in reg.names()

    # Persistence reloads state on new manager instance
    mgr2 = ConnectorManager(registry=ToolRegistry(), state_path=str(tmp_path / "connectors.json"))
    assert mgr2.get("github").get_setting("default_repo") == "sayan9168/sayanox-agent"


def test_rss_and_atom_parsing():
    rss = RSSConnector(enabled=True)
    rss_xml = """<rss><channel>
      <item><title>Local AI Rocks</title><link>https://example.com/1</link></item>
      <item><title>Sayanox Release</title><link>https://example.com/2</link></item>
    </channel></rss>"""
    parsed = rss._parse_feed(rss_xml, limit=5)
    assert len(parsed) == 2
    assert "Local AI Rocks" in parsed[0]

    atom_xml = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>Atom Story</title><link href="https://example.com/a"/></entry>
    </feed>"""
    parsed_atom = rss._parse_feed(atom_xml, limit=5)
    assert len(parsed_atom) == 1
    assert "Atom Story" in parsed_atom[0]


async def test_connector_mocked_http_actions(tmp_path: Path):
    reg = ToolRegistry()
    mgr = ConnectorManager(registry=reg, state_path=str(tmp_path / "c.json"))
    mgr.configure("telegram", {"bot_token": "123:abc", "default_chat_id": "999"}, enabled=True)
    mgr.configure("discord", {"webhook_url": "https://discord.com/api/webhooks/1/x"}, enabled=True)
    mgr.configure("vercel", {"token": "vcp_123456"}, enabled=True)
    mgr.configure("todoist", {"api_token": "td_123456"}, enabled=True)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = MagicMock()
    mock_resp.text = '{"ok": true}'
    mock_resp.json.return_value = {
        "ok": True,
        "id": "t1",
        "content": "Ship v0.3",
        "result": {"username": "sayanox_bot"},
        "projects": [{"name": "sayanox-web", "framework": "nextjs"}],
    }

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    mock_client.post.return_value = mock_resp
    mock_client.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_client):
        assert "sent" in await mgr.execute_action("telegram", "send", {"text": "Hello"})
        assert (await mgr.test("telegram"))["ok"] is True
        assert "Discord" in await mgr.execute_action("discord", "send", {"content": "Hi"})
        assert "sayanox-web" in await mgr.execute_action("vercel", "list_projects", {})
        assert "Created Todoist" in await mgr.execute_action("todoist", "create_task", {"content": "Ship v0.3"})


@pytest.mark.parametrize("slug", ["gmail", "slack", "whatsapp", "notion", "google_calendar", "google_drive", "linear", "home_assistant", "n8n", "webhook", "docker", "youtube"])
def test_connector_metadata_shape(slug: str, tmp_path: Path):
    mgr = ConnectorManager(registry=ToolRegistry(), state_path=str(tmp_path / "m.json"))
    conn = mgr.get(slug)
    assert conn is not None
    meta = conn.metadata()
    assert meta["slug"] == slug
    assert meta["name"]
    assert meta["category"]
