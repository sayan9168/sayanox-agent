"""FastAPI REST server for Sayanox Agent.

Used by the Android APK, web clients, Docker deployments, and language bindings.
Start with: python main.py serve
"""

from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from .agent import SayanoxAgent
from .mcp_client import MCPServerConfig

try:
    from fastapi import UploadFile
    from pydantic import BaseModel, Field

    class ChatRequest(BaseModel):
        message: str = Field(..., min_length=1)
        model: Optional[str] = None
        session_id: str = "default"

    class ConnectorConfigRequest(BaseModel):
        config: Dict[str, Any] = Field(default_factory=dict)
        enabled: Optional[bool] = None

    class ConnectorToggleRequest(BaseModel):
        enabled: bool

    class ConnectorExecuteRequest(BaseModel):
        action: str
        arguments: Dict[str, Any] = Field(default_factory=dict)

    class NoteRequest(BaseModel):
        title: str = Field(..., min_length=1)
        content: str = ""
        tags: str = ""

    class ReminderRequest(BaseModel):
        title: str = Field(..., min_length=1)
        due_at: str = ""

    class WorkflowRunRequest(BaseModel):
        input: str = ""
        session_id: str = "default"

    class ScheduleJobRequest(BaseModel):
        name: str = Field(..., min_length=1)
        job_type: str = "prompt"
        payload: Dict[str, Any] = Field(default_factory=dict)
        interval_minutes: int = 0
        run_in_minutes: int = 0

    class KBTextRequest(BaseModel):
        title: str = Field(..., min_length=1)
        content: str = Field(..., min_length=1)
        tags: str = ""

    class ProfileApplyRequest(BaseModel):
        profile: str = Field(..., min_length=1)

    class PersonaRequest(BaseModel):
        persona_id: str = Field(..., min_length=1)

    class BackupImportRequest(BaseModel):
        backup: Dict[str, Any]

    class FactRequest(BaseModel):
        fact: str = Field(..., min_length=1)
        category: str = "general"
        source: str = "api"
        confidence: float = 0.9

    class SummarizeRequest(BaseModel):
        prune: bool = False

    class ToolExecuteRequest(BaseModel):
        name: str
        arguments: Dict[str, Any] = Field(default_factory=dict)

    class TeamRequest(BaseModel):
        task: str = Field(..., min_length=1)
        mode: Optional[str] = None

    class MCPConnectRequest(BaseModel):
        name: str
        transport: str = "stdio"
        command: Optional[str] = None
        args: List[str] = Field(default_factory=list)
        env: Dict[str, str] = Field(default_factory=dict)
        url: Optional[str] = None
        headers: Dict[str, str] = Field(default_factory=dict)

    class SpeakRequest(BaseModel):
        text: str = Field(..., min_length=1)

except ImportError:
    BaseModel = object  # type: ignore


def create_app(config_path: str = "config.yaml", agent: Optional[SayanoxAgent] = None):
    try:
        from fastapi import FastAPI, File, HTTPException
        from fastapi.middleware.cors import CORSMiddleware
        from fastapi.responses import FileResponse, HTMLResponse
    except ImportError as e:
        raise RuntimeError(
            "FastAPI server dependencies missing. Install with: pip install fastapi uvicorn python-multipart"
        ) from e

    sayanox = agent or SayanoxAgent(config_path=config_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await sayanox.initialize()
        yield
        await sayanox.close()

    app = FastAPI(
        title="Sayanox Agent API",
        version=sayanox.status()["version"],
        description="Local-first personal AI agent REST API",
        lifespan=lifespan,
    )

    cors_origins = sayanox.config.get("server", {}).get("cors_origins", ["*"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    from .auth import RateLimiter, resolve_api_key, verify_api_key
    from fastapi import Request
    from fastapi.responses import JSONResponse

    srv_cfg = sayanox.config.get("server", {})
    expected_api_key = resolve_api_key(srv_cfg.get("api_key"))
    limiter = RateLimiter(int(srv_cfg.get("rate_limit_per_minute", 0)))

    @app.middleware("http")
    async def security_and_auth(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and path != "/api/health":
            client_ip = request.client.host if request.client else "unknown"
            if not limiter.allow(client_ip):
                return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})
            if not verify_api_key(
                expected_api_key,
                auth_header=request.headers.get("authorization", ""),
                x_api_key=request.headers.get("x-api-key", ""),
            ):
                return JSONResponse(status_code=401, content={"detail": "Invalid or missing API key"})

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    www_dir = Path(__file__).resolve().parents[1] / "android" / "app" / "src" / "main" / "assets" / "www"

    @app.get("/", response_class=HTMLResponse)
    async def root():
        mobile_html = www_dir / "index.html"
        if mobile_html.exists():
            return FileResponse(str(mobile_html))
        return HTMLResponse(
            f"<h1>{sayanox.name} API</h1><p>Status: online · Docs: <a href='/docs'>/docs</a></p>"
        )

    @app.get("/styles.css")
    async def web_styles():
        css = www_dir / "styles.css"
        if not css.exists():
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(str(css), media_type="text/css")

    @app.get("/app.js")
    async def web_script():
        js = www_dir / "app.js"
        if not js.exists():
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(str(js), media_type="application/javascript")

    @app.get("/api/health")
    async def health():
        return {"ok": True, **sayanox.status()}

    @app.get("/api/models")
    async def list_models():
        return {"models": await sayanox.list_models(), "active": sayanox.llm.model}

    @app.post("/api/chat")
    async def chat(req: ChatRequest):
        previous_model = sayanox.llm.model
        if req.model:
            sayanox.llm.model = req.model
        try:
            reply = await sayanox.chat(req.message, session_id=req.session_id)
            return {"reply": reply, "model": sayanox.llm.model, "session_id": req.session_id}
        except Exception as e:
            logger.error(f"Chat error: {e}")
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            if req.model:
                sayanox.llm.model = previous_model

    # ---- Sessions ----
    @app.get("/api/sessions")
    async def list_sessions():
        return {"sessions": sayanox.memory.list_sessions()}

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str):
        removed = sayanox.memory.delete_session(session_id)
        return {"ok": True, "deleted_messages": removed}

    # ---- Connectors & MCP Catalog ----
    @app.get("/api/connectors")
    async def list_connectors(category: Optional[str] = None):
        return {
            "connectors": sayanox.connectors.list_status(category=category),
            "active": sayanox.connectors.active_count(),
        }

    @app.get("/api/connectors/catalog")
    async def connectors_catalog():
        return sayanox.connectors.catalog()

    @app.post("/api/connectors/{slug}/configure")
    async def configure_connector(slug: str, req: ConnectorConfigRequest):
        try:
            return sayanox.connectors.configure(slug, req.config, enabled=req.enabled)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/connectors/{slug}/toggle")
    async def toggle_connector(slug: str, req: ConnectorToggleRequest):
        try:
            return sayanox.connectors.set_enabled(slug, req.enabled)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/connectors/{slug}/test")
    async def test_connector(slug: str):
        try:
            return await sayanox.connectors.test(slug)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/connectors/{slug}/execute")
    async def execute_connector(slug: str, req: ConnectorExecuteRequest):
        try:
            output = await sayanox.connectors.execute_action(slug, req.action, req.arguments)
            return {"slug": slug, "action": req.action, "output": output}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---- Notes & Reminders ----
    @app.get("/api/notes")
    async def list_notes(q: str = "", limit: int = 50):
        return {"notes": sayanox.productivity.list_notes(query=q, limit=limit)}

    @app.post("/api/notes")
    async def add_note(req: NoteRequest):
        nid = sayanox.productivity.add_note(req.title, req.content or req.title, req.tags)
        return {"ok": True, "id": nid}

    @app.delete("/api/notes/{note_id}")
    async def delete_note(note_id: int):
        if not sayanox.productivity.delete_note(note_id):
            raise HTTPException(status_code=404, detail="Note not found")
        return {"ok": True}

    @app.get("/api/reminders")
    async def list_reminders(include_completed: bool = False):
        return {"reminders": sayanox.productivity.list_reminders(include_completed=include_completed)}

    @app.post("/api/reminders")
    async def add_reminder(req: ReminderRequest):
        rid = sayanox.productivity.add_reminder(req.title, req.due_at)
        return {"ok": True, "id": rid}

    @app.post("/api/reminders/{reminder_id}/complete")
    async def complete_reminder(reminder_id: int):
        if not sayanox.productivity.complete_reminder(reminder_id):
            raise HTTPException(status_code=404, detail="Reminder not found")
        return {"ok": True}

    @app.delete("/api/reminders/{reminder_id}")
    async def delete_reminder(reminder_id: int):
        if not sayanox.productivity.delete_reminder(reminder_id):
            raise HTTPException(status_code=404, detail="Reminder not found")
        return {"ok": True}

    # ---- Workflows ----
    @app.get("/api/workflows")
    async def list_workflows():
        return {"workflows": sayanox.workflows.list_workflows()}

    @app.post("/api/workflows/{workflow_id}/run")
    async def run_workflow(workflow_id: str, req: WorkflowRunRequest):
        try:
            return await sayanox.run_workflow(workflow_id, req.input, session_id=req.session_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # ---- Scheduler ----
    @app.get("/api/scheduler")
    async def list_scheduled_jobs():
        return {"jobs": sayanox.scheduler.list_jobs()}

    @app.post("/api/scheduler")
    async def add_scheduled_job(req: ScheduleJobRequest):
        jid = sayanox.scheduler.add_job(
            req.name,
            req.job_type,
            req.payload,
            interval_minutes=req.interval_minutes,
            run_in_minutes=req.run_in_minutes,
        )
        return {"ok": True, "id": jid}

    @app.delete("/api/scheduler/{job_id}")
    async def delete_scheduled_job(job_id: int):
        if not sayanox.scheduler.delete_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found")
        return {"ok": True}

    @app.post("/api/scheduler/run-due")
    async def run_due_jobs():
        return {"results": await sayanox.run_due_jobs()}

    # ---- System Info ----
    @app.get("/api/system/info")
    async def system_info():
        from .tools.system_info import collect_system_info

        return collect_system_info()

    # ---- Streaming Chat (SSE) ----
    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest):
        import json as _json
        from fastapi.responses import StreamingResponse

        async def _events():
            try:
                reply = await sayanox.chat(req.message, session_id=req.session_id)
                chunk_size = 24
                for i in range(0, len(reply), chunk_size):
                    yield f"data: {_json.dumps({'token': reply[i:i + chunk_size]}, ensure_ascii=False)}\n\n"
                yield f"data: {_json.dumps({'done': True})}\n\n"
            except Exception as e:
                yield f"data: {_json.dumps({'error': str(e)})}\n\n"

        return StreamingResponse(_events(), media_type="text/event-stream")

    # ---- LLM Profiles & Stats ----
    @app.get("/api/llm/stats")
    async def llm_stats():
        return sayanox.llm.get_stats() if hasattr(sayanox.llm, "get_stats") else {"model": sayanox.llm.model}

    @app.post("/api/llm/profile")
    async def llm_apply_profile(req: ProfileApplyRequest):
        try:
            return sayanox.llm.apply_profile(req.profile)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---- Local RAG Knowledge Base ----
    @app.get("/api/kb")
    async def kb_list():
        return {"documents": sayanox.kb.list_documents(), "stats": sayanox.kb.stats()}

    @app.post("/api/kb/text")
    async def kb_add_text(req: KBTextRequest):
        return sayanox.kb.add_document(req.title, req.content, source="api", tags=req.tags)

    @app.post("/api/kb/upload")
    async def kb_upload(file: UploadFile = File(...), tags: str = ""):
        suffix = Path(file.filename or "doc.txt").suffix or ".txt"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await file.read())
            tmp_path = Path(tmp.name)
        try:
            docs = sayanox.kb.ingest_path(tmp_path, tags=tags)
            if not docs:
                raise HTTPException(status_code=400, detail=f"Unsupported or empty file type: {suffix}")
            return {"ok": True, "document": docs[0]}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.get("/api/kb/search")
    async def kb_search(q: str, limit: int = 5):
        return {"results": sayanox.kb.search(q, limit=limit)}

    @app.delete("/api/kb/{doc_id}")
    async def kb_delete(doc_id: int):
        if not sayanox.kb.delete_document(doc_id):
            raise HTTPException(status_code=404, detail="Document not found")
        return {"ok": True}

    # ---- Plugins ----
    @app.get("/api/plugins")
    async def list_plugins():
        return {"plugins": sayanox.plugins.list_plugins()}

    @app.post("/api/plugins/reload")
    async def reload_plugins():
        return {"plugins": sayanox.plugins.load_all()}

    # ---- Safety: Audit Log & Approvals ----
    @app.get("/api/audit")
    async def get_audit(limit: int = 50):
        return {"events": sayanox.safety.list_audit(limit=limit)}

    @app.get("/api/approvals")
    async def get_approvals(status: Optional[str] = "pending"):
        return {"approvals": sayanox.safety.list_approvals(status=status)}

    @app.post("/api/approvals/{approval_id}/approve")
    async def approve_action(approval_id: int):
        item = sayanox.safety.get_raw_approval(approval_id)
        if not item or item["status"] != "pending":
            raise HTTPException(status_code=404, detail="Pending approval not found")
        output = await sayanox.tools.execute(item["tool_name"], item["arguments"])
        sayanox.safety.resolve_approval(approval_id, "approved", output)
        sayanox.safety.log_event(item["tool_name"], item["arguments"], status="approved_executed", output=output)
        return {"ok": True, "output": output}

    @app.post("/api/approvals/{approval_id}/reject")
    async def reject_action(approval_id: int):
        item = sayanox.safety.get_raw_approval(approval_id)
        if not item or item["status"] != "pending":
            raise HTTPException(status_code=404, detail="Pending approval not found")
        sayanox.safety.resolve_approval(approval_id, "rejected", "Rejected by user")
        sayanox.safety.log_event(item["tool_name"], item["arguments"], status="rejected")
        return {"ok": True}

    # ---- Personas ----
    @app.get("/api/personas")
    async def api_list_personas():
        from .personas import list_personas

        return {"active": sayanox.active_persona, "personas": list_personas()}

    @app.post("/api/personas/set")
    async def api_set_persona(req: PersonaRequest):
        try:
            persona = sayanox.set_persona(req.persona_id)
            return {"ok": True, "persona": persona}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---- Full Backup & Restore ----
    @app.get("/api/backup/export")
    async def api_backup_export():
        from .backup import export_full_backup

        return export_full_backup(sayanox)

    @app.post("/api/backup/import")
    async def api_backup_import(req: BackupImportRequest):
        from .backup import import_full_backup

        return {"ok": True, "imported": import_full_backup(sayanox, req.backup)}

    @app.get("/api/tools")
    async def list_tools():
        return {"tools": sayanox.tools.list_info()}

    @app.post("/api/tools/execute")
    async def execute_tool(req: ToolExecuteRequest):
        output = await sayanox.tools.execute(req.name, req.arguments)
        return {"name": req.name, "output": output}

    @app.get("/api/memory/history")
    async def memory_history(limit: int = 40):
        return {"messages": sayanox.memory.get_recent_messages(limit=limit)}

    @app.get("/api/memory/facts")
    async def memory_facts(category: Optional[str] = None, limit: int = 100):
        return {
            "facts": sayanox.memory.list_facts(limit=limit, category=category),
            "summary": sayanox.memory.get_latest_summary(),
            "stats": sayanox.memory.stats(),
        }

    @app.post("/api/memory/facts")
    async def add_fact(req: FactRequest):
        fact_id = sayanox.memory.add_fact(
            req.fact,
            source=req.source,
            category=req.category,
            confidence=req.confidence,
        )
        return {"ok": fact_id is not None, "id": fact_id}

    @app.delete("/api/memory/facts/{fact_id}")
    async def delete_fact(fact_id: int):
        deleted = sayanox.memory.delete_fact(fact_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Fact not found")
        return {"ok": True}

    @app.post("/api/memory/summarize")
    async def summarize(req: SummarizeRequest):
        summary = await sayanox.summarize_memory(prune=req.prune)
        return {"summary": summary, "stats": sayanox.memory.stats()}

    @app.post("/api/memory/clear")
    async def clear_memory():
        sayanox.memory.clear()
        return {"ok": True}

    @app.get("/api/memory/export")
    async def export_memory():
        return sayanox.memory.export_memory()

    @app.get("/api/agents")
    async def list_agents():
        return {"agents": sayanox.orchestrator.list_agents()}

    @app.post("/api/agents/run")
    async def run_team(req: TeamRequest):
        try:
            result = await sayanox.run_team(req.task, mode=req.mode)
            return result.to_dict()
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/mcp/servers")
    async def mcp_servers():
        return {
            "sdk_available": sayanox.mcp.available,
            "servers": sayanox.mcp.list_configured_servers(),
        }

    @app.post("/api/mcp/connect")
    async def mcp_connect(req: MCPConnectRequest):
        cfg = MCPServerConfig.from_dict(req.name, req.model_dump())
        try:
            tools = await sayanox.mcp.connect_server(cfg)
            return {"ok": True, "server": req.name, "tools": tools}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.delete("/api/mcp/servers/{name}")
    async def mcp_disconnect(name: str):
        removed = await sayanox.mcp.disconnect_server(name)
        return {"ok": removed, "server": name}

    @app.get("/api/voice/status")
    async def voice_status():
        return sayanox.voice.status()

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(file: UploadFile = File(...), language: Optional[str] = None):
        suffix = Path(file.filename or "audio.wav").suffix or ".wav"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await file.read())
            tmp_path = Path(tmp.name)
        try:
            text = sayanox.voice.transcribe(tmp_path, language=language)
            return {"text": text}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/voice/speak")
    async def voice_speak(req: SpeakRequest):
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
                out_path = Path(tmp.name)
            result = sayanox.voice.speak(req.text, output_path=out_path)
            if result and result.exists():
                return FileResponse(str(result), media_type="audio/wav", filename="speech.wav")
            return {"ok": True, "message": "Played locally"}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    return app


def run_server(config_path: str = "config.yaml", host: Optional[str] = None, port: Optional[int] = None):
    import uvicorn

    agent = SayanoxAgent(config_path=config_path)
    srv_cfg = agent.config.get("server", {})
    bind_host = host or srv_cfg.get("host", "0.0.0.0")
    bind_port = port or int(srv_cfg.get("port", 8000))
    app = create_app(config_path=config_path, agent=agent)
    uvicorn.run(app, host=bind_host, port=bind_port)
