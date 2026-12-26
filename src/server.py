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
            reply = await sayanox.chat(req.message)
            return {"reply": reply, "model": sayanox.llm.model}
        except Exception as e:
            logger.error(f"Chat error: {e}")
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            if req.model:
                sayanox.llm.model = previous_model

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
