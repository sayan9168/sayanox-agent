"""Python SDK & Sayanox custom tool bindings for Sayanox Agent."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union

import httpx

from src.agent import SayanoxAgent
from src.tools.base import BaseTool

ToolFn = Callable[..., Union[str, Awaitable[str]]]


class FunctionTool(BaseTool):
    """Wraps a plain sync or async Python function as a Sayanox tool."""

    def __init__(
        self,
        func: ToolFn,
        name: str,
        description: str,
        parameters: Optional[Dict[str, Any]] = None,
    ):
        self._func = func
        self.name = name
        self.description = description
        self.parameters = parameters or {"type": "object", "properties": {}}

    async def execute(self, **kwargs) -> str:
        res = self._func(**kwargs)
        if asyncio.iscoroutine(res):
            res = await res
        return str(res)


def sayanox_tool(
    name: str,
    description: str,
    parameters: Optional[Dict[str, Any]] = None,
) -> Callable[[ToolFn], FunctionTool]:
    """Decorator to register a custom function as a Sayanox tool.

    Example:
        @sayanox_tool("greet", "Greet someone", {"type": "object", "properties": {"who": {"type": "string"}}, "required": ["who"]})
        def greet(who: str) -> str:
            return f"নমস্কার, {who}!"
    """

    def decorator(func: ToolFn) -> FunctionTool:
        return FunctionTool(func=func, name=name, description=description, parameters=parameters)

    return decorator


class SayanoxClient:
    """High-level SDK client supporting both direct local Agent mode and HTTP API mode."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        config_path: str = "config.yaml",
        timeout: float = 120.0,
    ):
        self.base_url = base_url.rstrip("/") if base_url else None
        self.timeout = timeout
        self._agent: Optional[SayanoxAgent] = None if self.base_url else SayanoxAgent(config_path=config_path)

    @property
    def local_agent(self) -> Optional[SayanoxAgent]:
        return self._agent

    def register_tool(self, tool: BaseTool) -> None:
        if not self._agent:
            raise RuntimeError("register_tool is only available in local (in-process) mode.")
        self._agent.tools.register(tool)

    async def chat(self, message: str, model: Optional[str] = None) -> str:
        if self._agent:
            prev = self._agent.llm.model
            if model:
                self._agent.llm.model = model
            try:
                return await self._agent.chat(message)
            finally:
                if model:
                    self._agent.llm.model = prev

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            payload: Dict[str, Any] = {"message": message}
            if model:
                payload["model"] = model
            resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            resp.raise_for_status()
            return resp.json()["reply"]

    def chat_sync(self, message: str, model: Optional[str] = None) -> str:
        return asyncio.run(self.chat(message, model=model))

    async def run_team(self, task: str, mode: str = "sequential") -> Dict[str, Any]:
        if self._agent:
            result = await self._agent.run_team(task, mode=mode)
            return result.to_dict()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/api/agents/run", json={"task": task, "mode": mode})
            resp.raise_for_status()
            return resp.json()

    async def remember(self, fact: str, category: str = "general") -> Optional[int]:
        if self._agent:
            return self._agent.memory.add_fact(fact, source="sdk", category=category)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/api/memory/facts",
                json={"fact": fact, "category": category, "source": "sdk"},
            )
            resp.raise_for_status()
            return resp.json().get("id")

    async def facts(self, limit: int = 50) -> List[Dict[str, Any]]:
        if self._agent:
            return self._agent.memory.list_facts(limit=limit)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.base_url}/api/memory/facts", params={"limit": limit})
            resp.raise_for_status()
            return resp.json().get("facts", [])

    async def status(self) -> Dict[str, Any]:
        if self._agent:
            return self._agent.status()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.base_url}/api/health")
            resp.raise_for_status()
            return resp.json()
