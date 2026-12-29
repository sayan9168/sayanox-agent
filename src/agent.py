"""Core Sayanox Agent loop integrating tools, 20 connectors, smart memory, MCP, voice, workflows, scheduler, and multi-agent team."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from loguru import logger

from .connectors import ConnectorManager
from .knowledge import KnowledgeBase, KnowledgeSearchTool
from .llm import LLMBackend
from .mcp_client import MCPClientManager
from .memory import MemoryStore
from .multi_agent import MultiAgentOrchestrator, OrchestrationResult
from .plugins import PluginManager
from .safety import SafetyManager
from .scheduler import TaskScheduler
from .tools import (
    CalculatorTool,
    DateTimeTool,
    DeviceActionTool,
    FilesystemTool,
    MemorySearchTool,
    NotesTool,
    ProductivityStore,
    RemindersTool,
    ShellTool,
    SystemInfoTool,
    TextUtilsTool,
    ToolRegistry,
    WebFetchTool,
    WebSearchTool,
)
from .voice import VoiceEngine
from .workflows import WorkflowManager


class SayanoxAgent:
    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = config_path
        self.config = self._load_config(config_path)
        self.name = self.config.get("agent", {}).get("name", "Sayanox Agent")

        llm_cfg = self.config.get("llm", {})
        self._llm = LLMBackend(
            provider=llm_cfg.get("provider", "ollama"),
            model=llm_cfg.get("model", "qwen2.5:7b"),
            base_url=llm_cfg.get("base_url", "http://localhost:11434"),
            api_key=llm_cfg.get("api_key", "ollama"),
            temperature=llm_cfg.get("temperature", 0.7),
            max_tokens=llm_cfg.get("max_tokens", 4096),
        )

        mem_cfg = self.config.get("memory", {})
        data_dir = Path(mem_cfg.get("db_path", "./data/memory.db")).parent
        self.memory = MemoryStore(
            db_path=mem_cfg.get("db_path", "./data/memory.db"),
            collection_name=mem_cfg.get("collection_name", "long_term_memory"),
            embedding_model=mem_cfg.get("embedding_model", "nomic-ai/nomic-embed-text-v1.5"),
            max_history=mem_cfg.get("max_history", 50),
            enabled=mem_cfg.get("enabled", True),
            auto_extract_facts=mem_cfg.get("auto_extract_facts", True),
            use_llm_extraction=mem_cfg.get("use_llm_extraction", False),
            auto_summarize=mem_cfg.get("auto_summarize", True),
            summarize_after=mem_cfg.get("summarize_after", 30),
            keep_recent_after_summary=mem_cfg.get("keep_recent_after_summary", 12),
        )

        prod_db = self.config.get("productivity", {}).get("db_path", str(data_dir / "productivity.db"))
        self.productivity = ProductivityStore(db_path=prod_db)

        sched_db = self.config.get("scheduler", {}).get("db_path", str(data_dir / "scheduler.db"))
        self.scheduler = TaskScheduler(db_path=sched_db)

        kb_cfg = self.config.get("knowledge", {})
        self.kb = KnowledgeBase(db_path=kb_cfg.get("db_path", str(data_dir / "knowledge.db")))

        safety_cfg = self.config.get("safety", {})
        self.safety = SafetyManager(
            db_path=safety_cfg.get("audit_db_path", str(data_dir / "audit.db")),
            approval_mode=safety_cfg.get("approval_mode", "auto"),
            sensitive_tools=safety_cfg.get("sensitive_tools"),
        )

        self.workflows = WorkflowManager(custom_workflows=self.config.get("workflows"))

        self.tools = ToolRegistry()
        self._register_tools()
        self.tools.register(KnowledgeSearchTool(self.kb))

        conn_state = self.config.get("connectors_state_path", str(data_dir / "connectors.json"))
        self.connectors = ConnectorManager(
            registry=self.tools,
            config=self.config.get("connectors", {}),
            state_path=conn_state,
        )

        plugin_cfg = self.config.get("plugins", {})
        self.plugins = PluginManager(
            registry=self.tools,
            plugin_dir=plugin_cfg.get("dir", "./plugins"),
            enabled=plugin_cfg.get("enabled", True),
        )
        self.plugins.load_all()

        mcp_cfg = self.config.get("mcp", {})
        self.mcp = MCPClientManager(
            registry=self.tools,
            servers=mcp_cfg.get("servers", []),
            config_files=mcp_cfg.get("config_files", []),
            enabled=mcp_cfg.get("enabled", True),
        )

        voice_cfg = self.config.get("voice", {})
        self.voice = VoiceEngine(
            enabled=voice_cfg.get("enabled", True),
            stt_backend=voice_cfg.get("stt_backend", "auto"),
            stt_model=voice_cfg.get("stt_model", "base"),
            language=voice_cfg.get("language", "auto"),
            tts_backend=voice_cfg.get("tts_backend", "auto"),
            tts_rate=voice_cfg.get("tts_rate", 170),
            piper_model=voice_cfg.get("piper_model", ""),
        )

        ma_cfg = self.config.get("multi_agent", {})
        self.orchestrator = MultiAgentOrchestrator(
            llm=self._llm,
            tools=self.tools,
            memory=self.memory,
            profiles=ma_cfg.get("agents"),
            default_mode=ma_cfg.get("default_mode", "sequential"),
            max_steps=ma_cfg.get("max_steps", 4),
        )

        self.system_prompt = self.config.get("agent", {}).get(
            "system_prompt",
            "You are a helpful local AI agent.",
        )
        self.system_prompt += (
            " You can also control the user's Android phone like Jarvis when "
            "they chat from the Sayanox app: use the device_action tool (or emit "
            "a [[SAYANOX_ACTION:open_app:YouTube]] style tag) to open apps, open "
            "URLs, dial numbers (dialer opens for confirmation), tap visible "
            "on-screen text, type into the focused field, scroll, go Home/Back, "
            "read the screen, or open Android settings screens. Always briefly "
            "confirm in words what you are doing on the phone."
        )
        self.active_persona = "default"
        self._initialized = False

    def set_persona(self, persona_id: str) -> Dict[str, str]:
        from .personas import get_persona

        persona = get_persona(persona_id)
        self.active_persona = persona["id"]
        self.system_prompt = persona["system_prompt"] + (
            " You can also control the user's Android phone like Jarvis via "
            "the device_action tool / [[SAYANOX_ACTION:...]] tags when they "
            "chat from the Sayanox Android app, and briefly confirm actions."
        )
        return persona

    @property
    def llm(self) -> LLMBackend:
        return self._llm

    @llm.setter
    def llm(self, backend: LLMBackend) -> None:
        self._llm = backend
        if hasattr(self, "orchestrator"):
            self.orchestrator.llm = backend

    def _load_config(self, path: str) -> Dict[str, Any]:
        p = Path(path)
        if not p.exists():
            logger.warning(f"Config {path} not found, using defaults")
            return {}
        with open(p, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _register_tools(self):
        tools_cfg = self.config.get("tools", {})
        enabled = set(
            tools_cfg.get(
                "enabled",
                [
                    "filesystem",
                    "shell",
                    "web_search",
                    "web_fetch",
                    "calculator",
                    "datetime",
                    "memory_search",
                    "notes",
                    "reminders",
                    "system_info",
                    "text_utils",
                ],
            )
        )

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
        if "web_fetch" in enabled:
            self.tools.register(WebFetchTool())
        if "calculator" in enabled:
            self.tools.register(CalculatorTool())
        if "datetime" in enabled:
            self.tools.register(DateTimeTool())
        if "memory_search" in enabled:
            self.tools.register(MemorySearchTool(self.memory))
        if "notes" in enabled:
            self.tools.register(NotesTool(self.productivity))
        if "reminders" in enabled:
            self.tools.register(RemindersTool(self.productivity))
        if "system_info" in enabled:
            self.tools.register(SystemInfoTool())
        if "text_utils" in enabled:
            self.tools.register(TextUtilsTool())
        # Jarvis device actions: always available; executed by the Android app.
        self.tools.register(DeviceActionTool())

        logger.info(f"Registered tools: {self.tools.names()}")

    async def initialize(self) -> None:
        """Async startup hook (connects configured MCP servers)."""
        if self._initialized:
            return
        if self.mcp.enabled:
            await self.mcp.connect_all()
        self._initialized = True

    async def close(self) -> None:
        """Async cleanup hook."""
        await self.mcp.close()
        self._initialized = False

    async def chat(self, user_message: str, stream: bool = False, session_id: str = "default") -> str:
        """Main agent turn: load memory + summary -> think -> use tools/connectors -> reply -> extract facts."""
        self.memory.add_message("user", user_message, session_id=session_id)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
        ]

        latest_summary = self.memory.get_latest_summary()
        if latest_summary and latest_summary.get("summary"):
            messages.append(
                {
                    "role": "system",
                    "content": f"Summary of earlier conversation:\n{latest_summary['summary']}",
                }
            )

        relevant = self.memory.search_facts(user_message, n=5)
        if relevant:
            mem_block = "Relevant memories about the user:\n- " + "\n- ".join(relevant)
            messages.append({"role": "system", "content": mem_block})

        kb_hits = self.kb.search(user_message, limit=3)
        if kb_hits:
            kb_block = "Relevant local Knowledge Base excerpts:\n" + "\n---\n".join(
                f"[{h['title']}] {h['content'][:500]}" for h in kb_hits
            )
            messages.append({"role": "system", "content": kb_block})

        history = self.memory.get_recent_messages(limit=20, session_id=session_id)
        messages.extend(history)

        if not history or history[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})

        tool_schemas = self.tools.list_schemas(provider=self.llm.provider)

        response = await self.llm.chat(
            messages,
            tools=tool_schemas if tool_schemas else None,
            stream=False,
        )

        max_rounds = 5
        for _ in range(max_rounds):
            tool_calls = response.get("tool_calls")
            if not tool_calls:
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": response.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )

            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                name = tc.get("function", {}).get("name") or tc.get("name")
                args = tc.get("function", {}).get("arguments") or tc.get("arguments") or {}
                if not name:
                    continue

                logger.info(f"Calling tool: {name}({args})")
                result = await self.execute_tool_safe(name, args)

                messages.append(
                    {
                        "role": "tool",
                        "content": result,
                        "name": name,
                    }
                )

            response = await self.llm.chat(
                messages,
                tools=tool_schemas if tool_schemas else None,
                stream=False,
            )

        final_content = response.get("content") or ""
        self.memory.add_message("assistant", final_content, session_id=session_id)

        if self.memory.use_llm_extraction:
            await self.memory.extract_facts_with_llm(self.llm, user_message, final_content)
        else:
            self.memory.extract_and_store_facts(user_message)

        if (
            self.memory.auto_summarize
            and self.memory.count_messages(session_id=session_id) >= self.memory.summarize_after
        ):
            await self.memory.summarize_history(llm=self.llm, prune=True)

        return final_content

    async def execute_tool_safe(self, name: str, args: Any) -> str:
        """Execute a tool with audit logging and optional human-in-the-loop approval."""
        import time

        if self.safety.needs_approval(name, args):
            aid = self.safety.queue_approval(name, args if isinstance(args, dict) else {"raw": str(args)})
            self.safety.log_event(name, args, status="pending_approval", output=f"Approval #{aid}")
            return (
                f"Action '{name}' requires user confirmation and was queued as Approval #{aid}. "
                "Please ask the user to approve it via CLI ('sayanox approvals'), API, or the Android app."
            )

        t0 = time.monotonic()
        output = await self.tools.execute(name, args)
        ms = int((time.monotonic() - t0) * 1000)
        status = "error" if output.startswith("Error") else "ok"
        self.safety.log_event(name, args, status=status, duration_ms=ms, output=output)
        return output

    async def run_team(self, task: str, mode: Optional[str] = None) -> OrchestrationResult:
        """Delegate a complex task across the multi-agent specialist team."""
        return await self.orchestrator.run(task, mode=mode)

    async def run_workflow(self, workflow_id: str, user_input: str = "", session_id: str = "default") -> Dict[str, Any]:
        wf = self.workflows.get(workflow_id)
        if not wf:
            raise KeyError(f"Unknown workflow: {workflow_id}")
        prompt = self.workflows.render_prompt(workflow_id, user_input)
        if wf.use_team:
            res = await self.run_team(prompt, mode=wf.mode)
            return {"workflow": wf.to_dict(), "output": res.final_answer, "steps": res.to_dict()["steps"]}
        reply = await self.chat(prompt, session_id=session_id)
        return {"workflow": wf.to_dict(), "output": reply, "steps": []}

    async def run_due_jobs(self) -> List[Dict[str, Any]]:
        async def _exec(job_type: str, payload: Dict[str, Any]) -> str:
            if job_type == "prompt":
                return await self.chat(str(payload.get("message", "")), session_id=str(payload.get("session_id", "scheduler")))
            if job_type == "tool":
                return await self.tools.execute(str(payload.get("name", "")), payload.get("arguments") or {})
            if job_type == "connector":
                return await self.connectors.execute_action(
                    str(payload.get("slug", "")),
                    str(payload.get("action", "")),
                    payload.get("arguments") or {},
                )
            return f"Unknown job type: {job_type}"

        return await self.scheduler.run_due(_exec)

    async def summarize_memory(self, prune: bool = False) -> str:
        return await self.memory.summarize_history(llm=self.llm, prune=prune)

    async def list_models(self) -> List[str]:
        return await self.llm.list_models()

    def status(self) -> Dict[str, Any]:
        from . import __version__

        return {
            "name": self.name,
            "version": __version__,
            "provider": self.llm.provider,
            "model": self.llm.model,
            "tools": self.tools.names(),
            "connectors": {
                "total": len(self.connectors.list_status()),
                "active": self.connectors.active_count(),
            },
            "knowledge_base": self.kb.stats(),
            "plugins": len(self.plugins.list_plugins()),
            "persona": self.active_persona,
            "safety": {
                "approval_mode": self.safety.approval_mode,
                "pending_approvals": len(self.safety.list_approvals("pending")),
            },
            "workflows": len(self.workflows.list_workflows()),
            "memory": self.memory.stats(),
            "mcp": {
                "sdk_available": self.mcp.available,
                "servers": self.mcp.list_configured_servers(),
            },
            "voice": self.voice.status(),
            "agents": self.orchestrator.list_agents(),
        }
