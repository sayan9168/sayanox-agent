"""Base classes for Sayanox Agent connectors."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..tools.base import BaseTool

ActionHandler = Callable[..., Awaitable[str]]


def mask_secret(value: Any) -> str:
    """Mask sensitive credentials before returning status to CLI/UI/API."""
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 6:
        return "***"
    return f"{text[:2]}***{text[-2:]}"


@dataclass
class ConnectorField:
    key: str
    label: str
    secret: bool = False
    required: bool = True
    env_var: Optional[str] = None
    default: str = ""
    placeholder: str = ""


class ConnectorActionTool(BaseTool):
    """Wraps a connector action so it works directly inside ToolRegistry."""

    def __init__(
        self,
        connector_slug: str,
        action_name: str,
        description: str,
        parameters: Dict[str, Any],
        handler: ActionHandler,
    ):
        self.connector_slug = connector_slug
        self.action_name = action_name
        self.name = f"conn_{connector_slug}_{action_name}"
        self.description = f"[{connector_slug}] {description}"
        self.parameters = parameters
        self._handler = handler

    async def execute(self, **kwargs) -> str:
        return await self._handler(**kwargs)


class BaseConnector(ABC):
    slug: str
    name: str
    category: str
    description: str
    icon: str = "🔌"
    auth_type: str = "api_key"  # none | api_key | token | webhook | oauth_token | basic
    fields: List[ConnectorField] = []

    def __init__(self, config: Optional[Dict[str, Any]] = None, enabled: bool = False):
        self.config: Dict[str, Any] = dict(config or {})
        self.enabled = enabled

    def get_setting(self, key: str, default: str = "") -> str:
        val = self.config.get(key)
        if val not in (None, ""):
            return str(val)
        for f in self.fields:
            if f.key == key and f.env_var:
                env_val = os.getenv(f.env_var)
                if env_val:
                    return env_val
            if f.key == key and f.default:
                return f.default
        return default

    def is_configured(self) -> bool:
        for f in self.fields:
            if f.required and not self.get_setting(f.key):
                return False
        return True

    def masked_config(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for f in self.fields:
            raw = self.get_setting(f.key)
            out[f.key] = mask_secret(raw) if f.secret and raw else raw
        return out

    def metadata(self) -> Dict[str, Any]:
        tools = [t.name for t in self.build_tools()] if (self.enabled and self.is_configured()) else []
        return {
            "slug": self.slug,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "icon": self.icon,
            "auth_type": self.auth_type,
            "enabled": self.enabled,
            "configured": self.is_configured(),
            "fields": [
                {
                    "key": f.key,
                    "label": f.label,
                    "secret": f.secret,
                    "required": f.required,
                    "env_var": f.env_var,
                    "placeholder": f.placeholder,
                }
                for f in self.fields
            ],
            "config": self.masked_config(),
            "tools": tools,
        }

    @abstractmethod
    def build_tools(self) -> List[ConnectorActionTool]:
        ...

    async def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            missing = [f.key for f in self.fields if f.required and not self.get_setting(f.key)]
            return {"ok": False, "message": f"Missing required config: {', '.join(missing)}"}
        return {"ok": True, "message": f"{self.name} is configured."}
