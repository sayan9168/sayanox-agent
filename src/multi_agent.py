"""Multi-agent orchestration for Sayanox Agent.

Coordinates specialized sub-agents (Planner, Researcher, Coder, Reviewer)
that share the local LLM backend and memory while staying scoped to their
assigned tools.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from .llm import LLMBackend
    from .memory import MemoryStore
    from .tools.base import ToolRegistry


@dataclass
class AgentProfile:
    name: str
    role: str
    tools: List[str] = field(default_factory=list)
    system_prompt: Optional[str] = None


@dataclass
class AgentStepResult:
    agent: str
    subtask: str
    output: str
    tools_used: List[str] = field(default_factory=list)


@dataclass
class OrchestrationResult:
    task: str
    mode: str
    steps: List[AgentStepResult]
    final_answer: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task": self.task,
            "mode": self.mode,
            "steps": [
                {
                    "agent": s.agent,
                    "subtask": s.subtask,
                    "output": s.output,
                    "tools_used": s.tools_used,
                }
                for s in self.steps
            ],
            "final_answer": self.final_answer,
        }


DEFAULT_PROFILES: List[AgentProfile] = [
    AgentProfile(
        name="planner",
        role="Breaks complex goals into clear, actionable steps assigned to specialists.",
        tools=[],
    ),
    AgentProfile(
        name="researcher",
        role="Gathers facts using web search and long-term memory, verifying sources.",
        tools=["web_search", "memory_search", "datetime"],
    ),
    AgentProfile(
        name="coder",
        role="Handles files, safe shell inspection, math, and technical implementation.",
        tools=["filesystem", "shell", "calculator"],
    ),
    AgentProfile(
        name="reviewer",
        role="Reviews answers for clarity, accuracy, safety, and Bengali/English tone.",
        tools=["memory_search"],
    ),
]


def _extract_plan_json(raw: str) -> List[Dict[str, str]]:
    if not raw:
        return []
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    candidate = match.group(0) if match else raw
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, list):
            result = []
            for item in parsed:
                if isinstance(item, dict) and item.get("agent") and item.get("subtask"):
                    result.append({"agent": str(item["agent"]).lower(), "subtask": str(item["subtask"])})
            return result
    except json.JSONDecodeError:
        pass
    return []


class MultiAgentOrchestrator:
    def __init__(
        self,
        llm: "LLMBackend",
        tools: "ToolRegistry",
        memory: Optional["MemoryStore"] = None,
        profiles: Optional[List[Dict[str, Any]]] = None,
        default_mode: str = "sequential",
        max_steps: int = 4,
    ):
        self.llm = llm
        self.tools = tools
        self.memory = memory
        self.default_mode = default_mode
        self.max_steps = max_steps
        self.profiles: Dict[str, AgentProfile] = {}

        if profiles:
            for item in profiles:
                if isinstance(item, dict) and item.get("name"):
                    p = AgentProfile(
                        name=str(item["name"]).lower(),
                        role=str(item.get("role", "Specialist assistant")),
                        tools=list(item.get("tools") or []),
                        system_prompt=item.get("system_prompt"),
                    )
                    self.profiles[p.name] = p
        else:
            for p in DEFAULT_PROFILES:
                self.profiles[p.name] = p

    def list_agents(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": p.name,
                "role": p.role,
                "tools": [t for t in p.tools if self.tools.get(t) is not None],
            }
            for p in self.profiles.values()
        ]

    async def _plan(self, task: str) -> List[Dict[str, str]]:
        workers = [p for name, p in self.profiles.items() if name != "planner"] or list(self.profiles.values())
        worker_desc = "\n".join(f"- {p.name}: {p.role}" for p in workers)
        prompt = [
            {
                "role": "system",
                "content": (
                    "You are the Planner in a local multi-agent team. "
                    f"Assign at most {self.max_steps} concise subtasks to the specialists below.\n"
                    f"{worker_desc}\n"
                    'Return ONLY JSON: [{"agent": "researcher", "subtask": "..."}]'
                ),
            },
            {"role": "user", "content": task},
        ]
        try:
            resp = await self.llm.chat(prompt, tools=None, stream=False)
            steps = _extract_plan_json(resp.get("content", ""))
            valid = [s for s in steps if s["agent"] in self.profiles][: self.max_steps]
            if valid:
                return valid
        except Exception as e:
            logger.debug(f"Planner LLM call failed, using default pipeline: {e}")

        # Deterministic fallback plan
        fallback: List[Dict[str, str]] = []
        if "researcher" in self.profiles:
            fallback.append({"agent": "researcher", "subtask": f"Gather relevant facts for: {task}"})
        if "coder" in self.profiles:
            fallback.append({"agent": "coder", "subtask": f"Solve technical/calculation/file aspects of: {task}"})
        if "reviewer" in self.profiles:
            fallback.append({"agent": "reviewer", "subtask": f"Review and refine the response for: {task}"})
        return fallback[: self.max_steps] or [{"agent": workers[0].name, "subtask": task}]

    async def _run_specialist(
        self,
        profile: AgentProfile,
        subtask: str,
        context: str = "",
        max_rounds: int = 3,
    ) -> AgentStepResult:
        allowed_schemas = [
            self.tools.get(name).to_ollama_schema()
            if self.llm.provider == "ollama"
            else self.tools.get(name).to_openai_schema()
            for name in profile.tools
            if self.tools.get(name) is not None
        ]

        sys_prompt = profile.system_prompt or (
            f"You are the '{profile.name}' specialist in Sayanox Agent. "
            f"Role: {profile.role} "
            "Be concise, factual, and match the user's language (Bengali or English)."
        )
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
        ]
        if context:
            messages.append({"role": "system", "content": f"Prior team outputs:\n{context}"})
        messages.append({"role": "user", "content": subtask})

        tools_used: List[str] = []
        response = await self.llm.chat(messages, tools=allowed_schemas or None, stream=False)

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
                if not name or name not in profile.tools:
                    result = f"Tool '{name}' is not permitted for agent '{profile.name}'."
                else:
                    tools_used.append(name)
                    result = await self.tools.execute(name, args)
                messages.append({"role": "tool", "name": name or "unknown", "content": result})
            response = await self.llm.chat(messages, tools=allowed_schemas or None, stream=False)

        return AgentStepResult(
            agent=profile.name,
            subtask=subtask,
            output=(response.get("content") or "").strip(),
            tools_used=tools_used,
        )

    async def run(self, task: str, mode: Optional[str] = None) -> OrchestrationResult:
        exec_mode = (mode or self.default_mode).lower()
        plan = await self._plan(task)
        steps: List[AgentStepResult] = []

        if exec_mode == "parallel":
            coros = [
                self._run_specialist(self.profiles[item["agent"]], item["subtask"])
                for item in plan
            ]
            steps = list(await asyncio.gather(*coros))
        else:
            accumulated = ""
            for item in plan:
                profile = self.profiles[item["agent"]]
                step_result = await self._run_specialist(profile, item["subtask"], context=accumulated)
                steps.append(step_result)
                accumulated += f"\n[{step_result.agent.upper()}] {step_result.output}\n"

        # Synthesize cohesive final answer
        combined = "\n\n".join(
            f"### {s.agent.title()} ({s.subtask})\n{s.output}" for s in steps
        )
        synth_prompt = [
            {
                "role": "system",
                "content": (
                    "Synthesize the team's findings into one clear, helpful final answer. "
                    "Prefer Bengali if the user's task is in Bengali or Banglish, otherwise English."
                ),
            },
            {
                "role": "user",
                "content": f"Original task: {task}\n\nTeam outputs:\n{combined}",
            },
        ]
        try:
            synth = await self.llm.chat(synth_prompt, tools=None, stream=False)
            final_answer = (synth.get("content") or "").strip() or combined
        except Exception:
            final_answer = combined

        if self.memory is not None:
            self.memory.add_message("user", f"[TEAM] {task}")
            self.memory.add_message("assistant", final_answer)

        return OrchestrationResult(
            task=task,
            mode=exec_mode,
            steps=steps,
            final_answer=final_answer,
        )
