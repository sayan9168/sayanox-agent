"""Extensible connectors ecosystem for Sayanox Agent (20 built-in integrations + MCP catalog)."""

from .base import BaseConnector, ConnectorActionTool, ConnectorField
from .manager import BUILTIN_CONNECTORS, ConnectorManager
from .mcp_catalog import MCP_CATALOG

__all__ = [
    "BaseConnector",
    "ConnectorActionTool",
    "ConnectorField",
    "ConnectorManager",
    "BUILTIN_CONNECTORS",
    "MCP_CATALOG",
]
