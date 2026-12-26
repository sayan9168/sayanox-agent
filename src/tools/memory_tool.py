"""Tool that lets the agent search its own long-term memory."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import BaseTool

if TYPE_CHECKING:
    from ..memory import MemoryStore


class MemorySearchTool(BaseTool):
    name = "memory_search"
    description = "Search the agent's long-term memory for relevant facts or past information about the user."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for in memory",
            },
            "n_results": {
                "type": "integer",
                "description": "How many results to return (default 5)",
                "default": 5,
            },
        },
        "required": ["query"],
    }

    def __init__(self, memory: "MemoryStore"):
        self.memory = memory

    async def execute(self, query: str, n_results: int = 5) -> str:
        facts = self.memory.search_facts(query, n=n_results)
        if not facts:
            return "No relevant memories found."
        return "Relevant memories:\n- " + "\n- ".join(facts)
