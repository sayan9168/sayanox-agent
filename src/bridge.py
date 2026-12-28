"""Language-agnostic stdio JSON-RPC bridge for Sayanox Agent.

Enables Sayanox language, Rust, Go, Java, Kotlin, Node.js, or shell scripts to
drive SayanoxAgent via newline-delimited JSON messages on stdin/stdout.

Example request:
  {"id": 1, "method": "tool.execute", "params": {"name": "calculator", "arguments": {"expression": "2+2"}}}
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Dict

from .agent import SayanoxAgent


async def handle_request(agent: SayanoxAgent, req: Dict[str, Any]) -> Dict[str, Any]:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    try:
        if method == "status":
            result = agent.status()
        elif method == "chat":
            result = {"reply": await agent.chat(str(params.get("message", "")))}
        elif method == "team.run":
            res = await agent.run_team(str(params.get("task", "")), mode=params.get("mode"))
            result = res.to_dict()
        elif method == "tools.list":
            result = {"tools": agent.tools.list_info()}
        elif method == "tool.execute":
            output = await agent.tools.execute(
                str(params.get("name", "")),
                params.get("arguments") or {},
            )
            result = {"output": output}
        elif method == "memory.facts":
            result = {"facts": agent.memory.list_facts(limit=int(params.get("limit", 100)))}
        elif method == "memory.add_fact":
            fid = agent.memory.add_fact(
                str(params.get("fact", "")),
                source=str(params.get("source", "bridge")),
                category=str(params.get("category", "general")),
            )
            result = {"id": fid}
        elif method == "memory.search":
            result = {"facts": agent.memory.search_facts(str(params.get("query", "")), n=int(params.get("n", 5)))}
        elif method == "memory.summarize":
            result = {"summary": await agent.summarize_memory(prune=bool(params.get("prune", False)))}
        elif method == "memory.clear":
            agent.memory.clear()
            result = {"ok": True}
        elif method == "mcp.servers":
            result = {"servers": agent.mcp.list_configured_servers()}
        elif method == "connectors.list":
            result = {"connectors": agent.connectors.list_status(category=params.get("category"))}
        elif method == "connectors.test":
            result = await agent.connectors.test(str(params.get("slug", "")))
        elif method == "connectors.execute":
            output = await agent.connectors.execute_action(
                str(params.get("slug", "")),
                str(params.get("action", "")),
                params.get("arguments") or {},
            )
            result = {"output": output}
        elif method == "workflows.list":
            result = {"workflows": agent.workflows.list_workflows()}
        elif method == "workflows.run":
            result = await agent.run_workflow(str(params.get("id", "")), str(params.get("input", "")))
        elif method == "notes.list":
            result = {"notes": agent.productivity.list_notes(query=str(params.get("query", "")))}
        elif method == "notes.add":
            nid = agent.productivity.add_note(str(params.get("title", "")), str(params.get("content", "")))
            result = {"id": nid}
        elif method == "reminders.list":
            result = {"reminders": agent.productivity.list_reminders()}
        elif method == "reminders.add":
            rid = agent.productivity.add_reminder(str(params.get("title", "")), str(params.get("due_at", "")))
            result = {"id": rid}
        elif method == "system.info":
            from .tools.system_info import collect_system_info
            result = collect_system_info()
        elif method == "kb.search":
            result = {"results": agent.kb.search(str(params.get("query", "")), limit=int(params.get("limit", 4)))}
        elif method == "kb.add":
            result = agent.kb.add_document(str(params.get("title", "doc")), str(params.get("content", "")))
        elif method == "plugins.list":
            result = {"plugins": agent.plugins.list_plugins()}
        elif method == "audit.list":
            result = {"events": agent.safety.list_audit(limit=int(params.get("limit", 30)))}
        elif method == "personas.list":
            from .personas import list_personas
            result = {"active": agent.active_persona, "personas": list_personas()}
        elif method == "personas.set":
            result = agent.set_persona(str(params.get("persona_id", "default")))
        elif method == "backup.export":
            from .backup import export_full_backup
            result = export_full_backup(agent)
        elif method == "voice.status":
            result = agent.voice.status()
        elif method == "models.list":
            result = {"models": await agent.list_models()}
        else:
            return {"id": req_id, "error": f"Unknown method: {method}"}

        return {"id": req_id, "result": result}
    except Exception as e:
        return {"id": req_id, "error": str(e)}


async def serve_stdio(config_path: str = "config.yaml") -> None:
    agent = SayanoxAgent(config_path=config_path)
    await agent.initialize()
    try:
        for line in sys.stdin:
            raw = line.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw)
            except json.JSONDecodeError as e:
                resp = {"id": None, "error": f"Invalid JSON: {e}"}
            else:
                resp = await handle_request(agent, req)
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    finally:
        await agent.close()


def main() -> None:
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    asyncio.run(serve_stdio(config_path=config_path))


if __name__ == "__main__":
    main()
