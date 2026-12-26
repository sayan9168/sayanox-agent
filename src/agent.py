"""Core Sayanox Agent loop."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from loguru import logger

from .llm import LLMBackend
from .memory import MemoryStore
from .tools import (
    ToolRegistry,
    FilesystemTool,
    ShellTool,
    WebSearchTool,
    CalculatorTool,
    DateTimeTool,
    MemorySearchTool,
)


class SayanoxAgent:
    def __init__(self, config_path: str = "config.yaml"):
        self.config = self._load_config(config_path)
        self.name = self.config.get("agent", {}).get("name", "Sayanox Agent")

        llm_cfg = self.config.get("llm", {})
        self.llm = LLMBackend(
            provider=llm_cfg.get("provider", "ollama"),
            model=llm_cfg.get("model", "qwen2.5:7b"),
            base_url=llm_cfg.get("base_url", "http://localhost:11434"),
            api_key=llm_cfg.get("api_key", "ollama"),
            temperature=llm_cfg.get("temperature", 0.7),
            max_tokens=llm_cfg.get("max_tokens", 4096),
        )

        mem_cfg = self.config.get("memory", {})
        self.memory = MemoryStore(
            db_path=mem_cfg.get("db_path", "./data/memory.db"),
            collection_name=mem_cfg.get("collection_name", "long_term_memory"),
            embedding_model=mem_cfg.get("embedding_model", "nomic-ai/nomic-embed-text-v1.5"),
            max_history=mem_cfg.get("max_history", 50),
            enabled=mem_cfg.get("enabled", True),
        )

        self.tools = ToolRegistry()
        self._register_tools()

        self.system_prompt = self.config.get("agent", {}).get(
            "system_prompt",
            "You are a helpful local AI agent.",
        )

    def _load_config(self, path: str) -> Dict[str, Any]:
        p = Path(path)
        if not p.exists():
            logger.warning(f"Config {path} not found, using defaults")
            return {}
        with open(p, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _register_tools(self):
        tools_cfg = self.config.get("tools", {})
        enabled = set(tools_cfg.get("enabled", []))

        fs_root = tools_cfg.get("filesystem_root", "./workspace")
        if "filesystem" in enabled:
            self.tools.register(FilesystemTool(root=fs_root))

        if "shell" in enabled:
            self.tools.register(
                ShellTool(
                    allowed=tools_cfg.get("allowed_shell_commands"),
                    timeout=tools_cfg.get("shell_timeout", 30),
                )
            )

        if "web_search" in enabled:
            self.tools.register(WebSearchTool())

        if "calculator" in enabled:
            self.tools.register(CalculatorTool())

        if "datetime" in enabled:
            self.tools.register(DateTimeTool())

        if "memory_search" in enabled:
            self.tools.register(MemorySearchTool(self.memory))

        logger.info(f"Registered tools: {self.tools.names()}")

    async def chat(self, user_message: str, stream: bool = False) -> str:
        """Main agent turn: think → possibly use tools → reply."""
        self.memory.add_message("user", user_message)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
        ]

        # inject relevant memories
        relevant = self.memory.search_facts(user_message, n=3)
        if relevant:
            mem_block = "Relevant memories about the user:\n- " + "\n- ".join(relevant)
            messages.append({"role": "system", "content": mem_block})

        # recent history
        history = self.memory.get_recent_messages(limit=20)
        messages.extend(history)

        # current user message is already in history, but ensure it's last
        if not history or history[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})

        tool_schemas = self.tools.list_schemas(provider=self.llm.provider)

        # First LLM call
        response = await self.llm.chat(messages, tools=tool_schemas if tool_schemas else None, stream=False)

        # Handle tool calls (simple loop, max 5 rounds)
        max_rounds = 5
        for _ in range(max_rounds):
            tool_calls = response.get("tool_calls")
            if not tool_calls:
                break

            # Add assistant message with tool calls
            messages.append({
                "role": "assistant",
                "content": response.get("content") or "",
                "tool_calls": tool_calls,
            })

            for tc in tool_calls:
                if isinstance(tc, dict):
                    name = tc.get("function", {}).get("name") or tc.get("name")
                    args = tc.get("function", {}).get("arguments") or tc.get("arguments") or {}
                else:
                    continue

                logger.info(f"Calling tool: {name}({args})")
                result = await self.tools.execute(name, args)

                messages.append({
                    "role": "tool",
                    "content": result,
                    "name": name,
                })

            # Next LLM call with tool results
            response = await self.llm.chat(messages, tools=tool_schemas if tool_schemas else None, stream=False)

        final_content = response.get("content") or ""
        self.memory.add_message("assistant", final_content)

        # very simple fact extraction (can be improved later)
        if "remember" in user_message.lower() or "মনে রাখো" in user_message:
            self.memory.add_fact(user_message, source="user_request")

        return final_content

    async def list_models(self) -> List[str]:
        return await self.llm.list_models()
