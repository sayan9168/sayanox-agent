"""Full MCP (Model Context Protocol) client manager for Sayanox Agent.

Supports:
- stdio servers (e.g. Claude Desktop / Cursor / npx MCP servers)
- SSE / HTTP servers (e.g. n8n or remote local MCP servers)
- Importing standard `mcpServers` JSON configs (Claude Desktop / Cursor format)
- Graceful degradation if the optional `mcp` package is not installed
"""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from .tools.base import BaseTool, ToolRegistry

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    MCP_AVAILABLE = True
except ImportError:
    ClientSession = Any  # type: ignore
    StdioServerParameters = Any  # type: ignore
    stdio_client = None  # type: ignore
    MCP_AVAILABLE = False

try:
    from mcp.client.sse import sse_client
    MCP_SSE_AVAILABLE = True
except ImportError:
    sse_client = None  # type: ignore
    MCP_SSE_AVAILABLE = False


@dataclass
class MCPServerConfig:
    name: str
    transport: str = "stdio"  # "stdio" | "sse"
    command: Optional[str] = None
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    url: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    enabled: bool = True

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "MCPServerConfig":
        transport = data.get("transport")
        if not transport:
            transport = "sse" if data.get("url") else "stdio"
        return cls(
            name=name,
            transport=str(transport).lower(),
            command=data.get("command"),
            args=list(data.get("args") or []),
            env=dict(data.get("env") or {}),
            url=data.get("url"),
            headers=dict(data.get("headers") or {}),
            enabled=bool(data.get("enabled", True)),
        )


def load_mcp_json(path: str | Path) -> List[MCPServerConfig]:
    """Load MCP server configs from a Claude Desktop / Cursor / n8n JSON file."""
    p = Path(path)
    if not p.exists():
        logger.warning(f"MCP config file not found: {path}")
        return []

    raw = json.loads(p.read_text(encoding="utf-8"))
    servers_map = raw.get("mcpServers") or raw.get("servers") or {}
    configs: List[MCPServerConfig] = []

    if isinstance(servers_map, dict):
        for name, cfg in servers_map.items():
            if isinstance(cfg, dict):
                configs.append(MCPServerConfig.from_dict(name, cfg))
    elif isinstance(servers_map, list):
        for item in servers_map:
            if isinstance(item, dict) and item.get("name"):
                configs.append(MCPServerConfig.from_dict(str(item["name"]), item))

    return configs


def _extract_tool_output(result: Any) -> str:
    """Convert an MCP CallToolResult into a plain string for the LLM."""
    content = getattr(result, "content", None)
    if not content:
        return str(result)

    parts: List[str] = []
    for item in content:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(str(text))
        elif isinstance(item, dict) and "text" in item:
            parts.append(str(item["text"]))
        else:
            parts.append(str(item))
    return "\n".join(parts).strip() or "(empty MCP tool output)"


class MCPToolAdapter(BaseTool):
    """Adapts a remote MCP tool so it works transparently inside Sayanox's ToolRegistry."""

    def __init__(
        self,
        server_name: str,
        tool_name: str,
        description: str,
        parameters: Dict[str, Any],
        manager: "MCPClientManager",
    ):
        self.server_name = server_name
        self.remote_name = tool_name
        safe_server = server_name.replace("-", "_").replace(" ", "_")
        safe_tool = tool_name.replace("-", "_").replace(" ", "_")
        self.name = f"mcp_{safe_server}_{safe_tool}"
        self.description = f"[MCP:{server_name}] {description or tool_name}"
        self.parameters = parameters or {"type": "object", "properties": {}}
        self._manager = manager

    async def execute(self, **kwargs) -> str:
        return await self._manager.call_tool(self.server_name, self.remote_name, kwargs)


class MCPClientManager:
    """Manages lifecycle, discovery, and tool execution across multiple MCP servers."""

    def __init__(
        self,
        registry: ToolRegistry,
        servers: Optional[List[Dict[str, Any]]] = None,
        config_files: Optional[List[str]] = None,
        enabled: bool = True,
    ):
        self.registry = registry
        self.enabled = enabled
        self._exit_stack = AsyncExitStack()
        self._sessions: Dict[str, Any] = {}
        self._server_tools: Dict[str, List[str]] = {}
        self._configs: Dict[str, MCPServerConfig] = {}
        self._errors: Dict[str, str] = {}

        for item in servers or []:
            if isinstance(item, dict) and item.get("name"):
                cfg = MCPServerConfig.from_dict(str(item["name"]), item)
                self._configs[cfg.name] = cfg

        for file_path in config_files or []:
            for cfg in load_mcp_json(file_path):
                self._configs[cfg.name] = cfg

    @property
    def available(self) -> bool:
        return MCP_AVAILABLE

    def add_server_config(self, cfg: MCPServerConfig) -> None:
        self._configs[cfg.name] = cfg

    def list_configured_servers(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for name, cfg in self._configs.items():
            items.append(
                {
                    "name": name,
                    "transport": cfg.transport,
                    "target": cfg.url if cfg.transport == "sse" else f"{cfg.command} {' '.join(cfg.args)}".strip(),
                    "enabled": cfg.enabled,
                    "connected": name in self._sessions,
                    "tools": self._server_tools.get(name, []),
                    "error": self._errors.get(name),
                }
            )
        return items

    async def connect_all(self) -> Dict[str, List[str]]:
        if not self.enabled:
            return {}
        if not MCP_AVAILABLE:
            logger.info("MCP SDK not installed; configured servers will remain disconnected. Install with: pip install mcp")
            return {}

        connected: Dict[str, List[str]] = {}
        for name, cfg in self._configs.items():
            if not cfg.enabled or name in self._sessions:
                continue
            try:
                tools = await self.connect_server(cfg)
                connected[name] = tools
            except Exception as e:
                self._errors[name] = str(e)
                logger.warning(f"Failed to connect MCP server '{name}': {e}")
        return connected

    async def connect_server(self, cfg: MCPServerConfig) -> List[str]:
        if not MCP_AVAILABLE:
            raise RuntimeError("MCP SDK is not installed. Run: pip install mcp")

        self._configs[cfg.name] = cfg
        self._errors.pop(cfg.name, None)

        if cfg.transport == "sse":
            if not MCP_SSE_AVAILABLE:
                raise RuntimeError("MCP SSE client is not available in installed mcp version.")
            if not cfg.url:
                raise ValueError(f"MCP SSE server '{cfg.name}' requires 'url'")
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                sse_client(cfg.url, headers=cfg.headers or None)
            )
        else:
            if not cfg.command:
                raise ValueError(f"MCP stdio server '{cfg.name}' requires 'command'")
            params = StdioServerParameters(
                command=cfg.command,
                args=cfg.args,
                env=cfg.env or None,
            )
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                stdio_client(params)
            )

        session = await self._exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await session.initialize()
        self._sessions[cfg.name] = session

        tools_resp = await session.list_tools()
        registered_names: List[str] = []
        for tool in getattr(tools_resp, "tools", []) or []:
            schema = getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}}
            adapter = MCPToolAdapter(
                server_name=cfg.name,
                tool_name=tool.name,
                description=getattr(tool, "description", "") or "",
                parameters=schema,
                manager=self,
            )
            self.registry.register(adapter)
            registered_names.append(adapter.name)

        self._server_tools[cfg.name] = registered_names
        logger.info(f"Connected MCP server '{cfg.name}' with {len(registered_names)} tools")
        return registered_names

    async def disconnect_server(self, name: str) -> bool:
        removed = False
        if name in self._server_tools:
            for tool_name in self._server_tools.pop(name):
                self.registry.unregister(tool_name)
            removed = True
        if self._sessions.pop(name, None) is not None:
            removed = True
        return removed

    async def call_tool(self, server_name: str, tool_name: str, arguments: Dict[str, Any]) -> str:
        session = self._sessions.get(server_name)
        if session is None:
            return f"Error: MCP server '{server_name}' is not connected."
        try:
            result = await session.call_tool(tool_name, arguments or {})
            return _extract_tool_output(result)
        except Exception as e:
            return f"MCP error calling {server_name}.{tool_name}: {e}"

    async def close(self) -> None:
        for server_name in list(self._server_tools.keys()):
            for tool_name in self._server_tools[server_name]:
                self.registry.unregister(tool_name)
        self._server_tools.clear()
        self._sessions.clear()
        try:
            await self._exit_stack.aclose()
        except Exception as e:
            logger.debug(f"MCP close warning: {e}")
        self._exit_stack = AsyncExitStack()
