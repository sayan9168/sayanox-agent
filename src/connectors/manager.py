"""Connector manager: dynamic configuration, secret masking, tool registration & testing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from loguru import logger

from ..tools.base import ToolRegistry
from .base import BaseConnector
from .cloud_more import (
    CloudflareConnector,
    DropboxConnector,
    GitHubPublicConnector,
    HackerNewsConnector,
    HuggingFaceConnector,
    IPInfoConnector,
    NetlifyConnector,
    QuotesConnector,
    ResendConnector,
    TwilioConnector,
)
from .communication import (
    DiscordConnector,
    GmailConnector,
    SlackConnector,
    TelegramConnector,
    WhatsAppConnector,
)
from .developer import (
    DockerConnector,
    GitHubConnector,
    HomeAssistantConnector,
    N8NConnector,
    VercelConnector,
    WebhookConnector,
)
from .extras import (
    AirtableConnector,
    CryptoConnector,
    CurrencyConnector,
    DictionaryConnector,
    GitLabConnector,
    JiraConnector,
    RedditConnector,
    SpotifyConnector,
    SupabaseConnector,
    TrelloConnector,
)
from .knowledge import (
    RSSConnector,
    WeatherConnector,
    WikipediaConnector,
    YouTubeConnector,
)
from .mcp_catalog import MCP_CATALOG
from .productivity import (
    GoogleCalendarConnector,
    GoogleDriveConnector,
    LinearConnector,
    NotionConnector,
    TodoistConnector,
)

BUILTIN_CONNECTORS: List[Type[BaseConnector]] = [
    # Information (zero-key ready!)
    WeatherConnector,
    WikipediaConnector,
    RSSConnector,
    YouTubeConnector,
    # Communication
    GmailConnector,
    TelegramConnector,
    DiscordConnector,
    SlackConnector,
    WhatsAppConnector,
    # Developer
    GitHubConnector,
    VercelConnector,
    DockerConnector,
    # Productivity
    NotionConnector,
    GoogleCalendarConnector,
    GoogleDriveConnector,
    LinearConnector,
    TodoistConnector,
    # Smart Home & Automation
    HomeAssistantConnector,
    N8NConnector,
    WebhookConnector,
    # Extended Zero-Key & Cloud Integrations (total 30!)
    CurrencyConnector,
    DictionaryConnector,
    CryptoConnector,
    RedditConnector,
    GitLabConnector,
    JiraConnector,
    TrelloConnector,
    AirtableConnector,
    SupabaseConnector,
    SpotifyConnector,
    # v0.5.0 Cloud & Zero-Key Pack (total 40!)
    IPInfoConnector,
    HackerNewsConnector,
    GitHubPublicConnector,
    QuotesConnector,
    CloudflareConnector,
    NetlifyConnector,
    HuggingFaceConnector,
    TwilioConnector,
    ResendConnector,
    DropboxConnector,
]

DEFAULT_ENABLED = {
    "weather",
    "wikipedia",
    "rss",
    "currency",
    "dictionary",
    "crypto",
    "reddit",
    "ip_info",
    "hackernews",
    "github_public",
    "quotes",
}


class ConnectorManager:
    """Manages all built-in connectors, runtime config overrides, and ToolRegistry binding."""

    def __init__(
        self,
        registry: ToolRegistry,
        config: Optional[Dict[str, Any]] = None,
        state_path: str = "./data/connectors.json",
    ):
        self.registry = registry
        self.state_path = Path(state_path)
        self._connectors: Dict[str, BaseConnector] = {}
        self._registered_tools: Dict[str, List[str]] = {}

        cfg = config or {}
        saved = self._load_state()

        for cls in BUILTIN_CONNECTORS:
            slug = cls.slug
            yaml_entry = cfg.get(slug) if isinstance(cfg.get(slug), dict) else {}
            saved_entry = saved.get(slug) if isinstance(saved.get(slug), dict) else {}

            merged_config = {**yaml_entry.get("config", {}), **saved_entry.get("config", {})}
            # Allow flat keys in config.yaml too (e.g. connectors.weather.default_city: "Dhaka")
            for k, v in yaml_entry.items():
                if k not in ("enabled", "config"):
                    merged_config.setdefault(k, v)

            if "enabled" in saved_entry:
                enabled = bool(saved_entry["enabled"])
            elif "enabled" in yaml_entry:
                enabled = bool(yaml_entry["enabled"])
            else:
                enabled = slug in DEFAULT_ENABLED

            connector = cls(config=merged_config, enabled=enabled)
            self._connectors[slug] = connector
            self._sync_tools(slug)

    def _load_state(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            return {}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as e:
            logger.debug(f"Could not read connector state: {e}")
            return {}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            slug: {"enabled": c.enabled, "config": c.config}
            for slug, c in self._connectors.items()
        }
        self.state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _sync_tools(self, slug: str) -> List[str]:
        # Remove previously registered tools for this connector
        for old_name in self._registered_tools.pop(slug, []):
            self.registry.unregister(old_name)

        conn = self._connectors.get(slug)
        if not conn or not conn.enabled or not conn.is_configured():
            return []

        names: List[str] = []
        for tool in conn.build_tools():
            self.registry.register(tool)
            names.append(tool.name)
        self._registered_tools[slug] = names
        return names

    def get(self, slug: str) -> Optional[BaseConnector]:
        return self._connectors.get(slug)

    def list_status(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        items = [c.metadata() for c in self._connectors.values()]
        if category:
            cat = category.lower()
            items = [i for i in items if i["category"].lower() == cat]
        return items

    def catalog(self) -> Dict[str, Any]:
        return {
            "connectors": self.list_status(),
            "mcp_templates": MCP_CATALOG,
            "categories": sorted({c.category for c in self._connectors.values()}),
        }

    def configure(
        self,
        slug: str,
        config_updates: Dict[str, Any],
        enabled: Optional[bool] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        conn = self._connectors.get(slug)
        if not conn:
            raise KeyError(f"Unknown connector: {slug}")
        for k, v in config_updates.items():
            if v is not None and str(v) != "":
                # Skip accidentally re-submitted masked secrets
                if "***" in str(v):
                    continue
                conn.config[k] = v
        if enabled is not None:
            conn.enabled = bool(enabled)
        self._sync_tools(slug)
        if persist:
            self._save_state()
        return conn.metadata()

    def set_enabled(self, slug: str, enabled: bool, persist: bool = True) -> Dict[str, Any]:
        conn = self._connectors.get(slug)
        if not conn:
            raise KeyError(f"Unknown connector: {slug}")
        conn.enabled = bool(enabled)
        self._sync_tools(slug)
        if persist:
            self._save_state()
        return conn.metadata()

    async def test(self, slug: str) -> Dict[str, Any]:
        conn = self._connectors.get(slug)
        if not conn:
            raise KeyError(f"Unknown connector: {slug}")
        return await conn.test_connection()

    async def execute_action(self, slug: str, action: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        conn = self._connectors.get(slug)
        if not conn:
            raise KeyError(f"Unknown connector: {slug}")
        if not conn.is_configured():
            missing = [f.key for f in conn.fields if f.required and not conn.get_setting(f.key)]
            return f"Connector '{slug}' is not configured. Missing: {', '.join(missing)}"
        tool_map = {t.action_name: t for t in conn.build_tools()}
        tool = tool_map.get(action)
        if not tool:
            return f"Unknown action '{action}' for connector '{slug}'. Available: {', '.join(sorted(tool_map))}"
        return await tool.execute(**(arguments or {}))

    def active_count(self) -> int:
        return sum(1 for c in self._connectors.values() if c.enabled and c.is_configured())
