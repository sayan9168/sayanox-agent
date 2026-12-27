"""Reusable bilingual workflows & prompt templates for Sayanox Agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class WorkflowTemplate:
    id: str
    name: str
    description: str
    icon: str
    prompt_template: str
    use_team: bool = False
    mode: str = "sequential"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "use_team": self.use_team,
            "mode": self.mode,
            "prompt_template": self.prompt_template,
        }


BUILTIN_WORKFLOWS: List[WorkflowTemplate] = [
    WorkflowTemplate(
        id="daily_briefing",
        name="Daily Briefing",
        description="Get today's date, weather, pending reminders, and top tech headlines.",
        icon="☀️",
        prompt_template=(
            "Give me a crisp daily briefing for {input_or_default}. "
            "Include current date/time, weather (if available), any pending reminders, and 3 top tech highlights."
        ),
    ),
    WorkflowTemplate(
        id="code_review",
        name="Code Review",
        description="Deep review of code for bugs, security risks, readability, and tests.",
        icon="🔍",
        prompt_template=(
            "Review the following code or feature for correctness, security issues, performance, "
            "and concrete improvements:\n\n{input}"
        ),
        use_team=True,
    ),
    WorkflowTemplate(
        id="research_report",
        name="Research Report",
        description="Multi-agent research synthesis with sources, pros/cons, and recommendations.",
        icon="📊",
        prompt_template="Research thoroughly and produce a structured summary with key facts, trade-offs, and next steps on: {input}",
        use_team=True,
        mode="sequential",
    ),
    WorkflowTemplate(
        id="email_draft",
        name="Email Draft",
        description="Draft a polished, concise email in English or Bengali.",
        icon="✉️",
        prompt_template="Draft a clear, polite email (do NOT send it yet) based on these details: {input}",
    ),
    WorkflowTemplate(
        id="bengali_translate",
        name="Bengali ↔ English",
        description="Natural translation between Bengali and English preserving tone and nuance.",
        icon="🌐",
        prompt_template="Translate naturally between Bengali and English (auto-detect source language) while preserving tone:\n\n{input}",
    ),
    WorkflowTemplate(
        id="study_planner",
        name="Study Planner",
        description="Build a realistic day-by-day learning plan with milestones and practice ideas.",
        icon="🎓",
        prompt_template="Create a practical, step-by-step study plan with daily milestones and hands-on exercises for: {input}",
    ),
    WorkflowTemplate(
        id="project_spec",
        name="Project Spec",
        description="Turn a rough app idea into architecture, MVP scope, stack, and milestones.",
        icon="🏗️",
        prompt_template="Write a concise technical specification (goals, architecture, MVP features, risks, roadmap) for: {input}",
        use_team=True,
    ),
    WorkflowTemplate(
        id="meeting_summary",
        name="Meeting Summary",
        description="Extract decisions, owners, and action items from raw meeting notes.",
        icon="🗒️",
        prompt_template="Summarize these notes into (1) Key Decisions, (2) Action Items with owners, and (3) Open Questions:\n\n{input}",
    ),
]


class WorkflowManager:
    def __init__(self, custom_workflows: Optional[List[Dict[str, Any]]] = None):
        self._workflows: Dict[str, WorkflowTemplate] = {w.id: w for w in BUILTIN_WORKFLOWS}
        for item in custom_workflows or []:
            if isinstance(item, dict) and item.get("id") and item.get("prompt_template"):
                w = WorkflowTemplate(
                    id=str(item["id"]),
                    name=str(item.get("name", item["id"])),
                    description=str(item.get("description", "")),
                    icon=str(item.get("icon", "✨")),
                    prompt_template=str(item["prompt_template"]),
                    use_team=bool(item.get("use_team", False)),
                    mode=str(item.get("mode", "sequential")),
                )
                self._workflows[w.id] = w

    def list_workflows(self) -> List[Dict[str, Any]]:
        return [w.to_dict() for w in self._workflows.values()]

    def get(self, workflow_id: str) -> Optional[WorkflowTemplate]:
        return self._workflows.get(workflow_id)

    def render_prompt(self, workflow_id: str, user_input: str = "") -> str:
        wf = self._workflows.get(workflow_id)
        if not wf:
            raise KeyError(f"Unknown workflow: {workflow_id}")
        clean = user_input.strip()
        return wf.prompt_template.replace("{input_or_default}", clean or "Kolkata").replace("{input}", clean)
