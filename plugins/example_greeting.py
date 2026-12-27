"""Example Sayanox Agent plugin demonstrating custom tool registration."""

from __future__ import annotations

from src.tools.base import BaseTool, ToolRegistry


class GreetingPluginTool(BaseTool):
    name = "plugin_greeting"
    description = "Return a warm bilingual Bengali/English greeting for a user."
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Person's name"},
        },
        "required": ["name"],
    }

    async def execute(self, name: str = "Friend") -> str:
        return f"নমস্কার, {name}! Welcome to Sayanox Agent v0.4 — local, private, and ready to help."


def register(registry: ToolRegistry) -> None:
    registry.register(GreetingPluginTool())
