"""Command-line interface for Sayanox Agent."""

from __future__ import annotations

import asyncio
import json
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from .agent import SayanoxAgent
from .mcp_client import load_mcp_json

app = typer.Typer(help="Sayanox Agent – local-first personal AI agent")
memory_app = typer.Typer(help="Manage long-term memory, facts & summaries")
mcp_app = typer.Typer(help="Manage MCP (Model Context Protocol) servers")
connectors_app = typer.Typer(help="Manage 20 built-in app & service connectors")
workflow_app = typer.Typer(help="Run reusable bilingual workflows & templates")
notes_app = typer.Typer(help="Manage persistent local notes")
reminders_app = typer.Typer(help="Manage local reminders / to-dos")
schedule_app = typer.Typer(help="Manage scheduled automations")
kb_app = typer.Typer(help="Manage local RAG document Knowledge Base")
plugins_app = typer.Typer(help="Manage custom tool plugins")
backup_app = typer.Typer(help="Export/import full Sayanox backup snapshots")
personas_app = typer.Typer(help="Switch agent personas / modes")
app.add_typer(memory_app, name="memory")
app.add_typer(mcp_app, name="mcp")
app.add_typer(connectors_app, name="connectors")
app.add_typer(workflow_app, name="workflow")
app.add_typer(notes_app, name="notes")
app.add_typer(reminders_app, name="reminders")
app.add_typer(schedule_app, name="schedule")
app.add_typer(kb_app, name="kb")
app.add_typer(plugins_app, name="plugins")
app.add_typer(backup_app, name="backup")
app.add_typer(personas_app, name="personas")

console = Console()


@app.command()
def chat(
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
    model: Optional[str] = typer.Option(None, help="Override model name"),
):
    """Interactive chat with the agent."""
    agent = SayanoxAgent(config_path=config)
    if model:
        agent.llm.model = model

    console.print(
        Panel.fit(
            f"[bold cyan]{agent.name}[/bold cyan]\n"
            f"Model: [green]{agent.llm.model}[/green]\n"
            f"Tools: {', '.join(agent.tools.names())}\n"
            "Commands: /help, /facts, /remember <text>, /summarize, /team <task>, /tools, /mcp, /clear, exit",
            title="Sayanox Agent",
        )
    )

    async def loop():
        await agent.initialize()
        try:
            while True:
                try:
                    user_input = Prompt.ask("\n[bold blue]You[/bold blue]")
                except (KeyboardInterrupt, EOFError):
                    console.print("\n[yellow]Bye![/yellow]")
                    break

                text = user_input.strip()
                if not text:
                    continue
                if text.lower() in ("exit", "quit", "q"):
                    console.print("[yellow]Bye![/yellow]")
                    break
                if text == "/help":
                    console.print(
                        "Slash commands:\n"
                        "  /facts              List stored long-term facts\n"
                        "  /remember <fact>    Store a fact explicitly\n"
                        "  /summarize          Summarize conversation history\n"
                        "  /team <task>        Run multi-agent specialist team\n"
                        "  /tools              List registered tools\n"
                        "  /mcp                Show MCP server status\n"
                        "  /clear              Wipe short-term & long-term memory\n"
                        "  exit / quit         Exit chat"
                    )
                    continue
                if text == "/clear":
                    agent.memory.clear()
                    console.print("[green]Memory cleared.[/green]")
                    continue
                if text == "/facts":
                    facts = agent.memory.list_facts(limit=25)
                    if not facts:
                        console.print("[dim]No facts stored yet.[/dim]")
                    for f in facts:
                        console.print(f"  [{f['id']}] ({f['category']}) {f['fact']}")
                    continue
                if text.startswith("/remember "):
                    fact = text[len("/remember "):].strip()
                    if fact:
                        agent.memory.add_fact(fact, source="user_command", category="reminder")
                        console.print(f"[green]Remembered:[/green] {fact}")
                    continue
                if text == "/summarize":
                    with console.status("[bold green]Summarizing…[/bold green]"):
                        summary = await agent.summarize_memory(prune=False)
                    console.print(Panel(summary, title="Conversation Summary", border_style="cyan"))
                    continue
                if text == "/tools":
                    for t in agent.tools.list_info():
                        console.print(f"  • [bold]{t['name']}[/bold]: {t['description']}")
                    continue
                if text == "/mcp":
                    servers = agent.mcp.list_configured_servers()
                    if not servers:
                        console.print("[dim]No MCP servers configured in config.yaml.[/dim]")
                    for s in servers:
                        state = "[green]connected[/green]" if s["connected"] else "[yellow]disconnected[/yellow]"
                        console.print(f"  • {s['name']} ({s['transport']}) – {state} – tools: {len(s['tools'])}")
                    continue
                if text.startswith("/team "):
                    task = text[len("/team "):].strip()
                    with console.status("[bold green]Team collaborating…[/bold green]"):
                        res = await agent.run_team(task)
                    for step in res.steps:
                        console.print(f"[dim]→ {step.agent.title()}: {step.subtask}[/dim]")
                    console.print(Panel(Markdown(res.final_answer), title="Team Result", border_style="green"))
                    continue

                with console.status("[bold green]Thinking…[/bold green]"):
                    reply = await agent.chat(text)

                console.print()
                console.print(Panel(Markdown(reply), title=f"[bold magenta]{agent.name}[/bold magenta]", border_style="magenta"))
        finally:
            await agent.close()

    asyncio.run(loop())


@app.command()
def team(
    task: str = typer.Argument(..., help="Task for the multi-agent specialist team"),
    mode: str = typer.Option("sequential", help="Execution mode: sequential | parallel"),
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
):
    """Run a task using the multi-agent team (planner, researcher, coder, reviewer)."""
    agent = SayanoxAgent(config_path=config)

    async def run():
        await agent.initialize()
        try:
            with console.status("[bold green]Running specialist team…[/bold green]"):
                res = await agent.run_team(task, mode=mode)
            for step in res.steps:
                console.print(Panel(step.output or "(no output)", title=f"{step.agent.title()} · {step.subtask}", border_style="cyan"))
            console.print(Panel(Markdown(res.final_answer), title="Final Synthesis", border_style="green"))
        finally:
            await agent.close()

    asyncio.run(run())


@app.command()
def serve(
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
    host: Optional[str] = typer.Option(None, help="Bind host (default from config: 0.0.0.0)"),
    port: Optional[int] = typer.Option(None, help="Bind port (default from config: 8000)"),
):
    """Start the FastAPI REST server (for Android APK, Web & bindings)."""
    from .server import run_server

    run_server(config_path=config, host=host, port=port)


@app.command()
def bridge(config: str = typer.Option("config.yaml", help="Path to config.yaml")):
    """Start the stdio JSON-RPC bridge for Sayanox / multi-language bindings."""
    from .bridge import serve_stdio

    asyncio.run(serve_stdio(config_path=config))


@app.command()
def voice(
    seconds: float = typer.Option(5.0, help="Recording duration in seconds"),
    speak_reply: bool = typer.Option(True, help="Speak the agent reply aloud"),
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
):
    """Voice chat turn: record mic -> Whisper STT -> Agent -> local TTS."""
    agent = SayanoxAgent(config_path=config)
    console.print(f"[cyan]Voice status:[/cyan] {agent.voice.status()}")

    async def run():
        audio_path = agent.voice.record_audio(seconds=seconds)
        try:
            text = agent.voice.transcribe(audio_path)
            console.print(f"[bold blue]You (voice):[/bold blue] {text}")
            reply = await agent.chat(text)
            console.print(Panel(Markdown(reply), title=agent.name, border_style="magenta"))
            if speak_reply:
                agent.voice.speak(reply)
        finally:
            audio_path.unlink(missing_ok=True)

    asyncio.run(run())


@app.command()
def speak(
    text: str = typer.Argument(..., help="Text to speak aloud"),
    output: Optional[str] = typer.Option(None, help="Optional WAV output file path"),
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
):
    """Synthesize speech locally using pyttsx3 / piper / espeak / Termux TTS."""
    agent = SayanoxAgent(config_path=config)
    out = agent.voice.speak(text, output_path=output)
    if out:
        console.print(f"[green]Saved audio to {out}[/green]")


@app.command()
def transcribe(
    audio_file: str = typer.Argument(..., help="Path to audio file"),
    language: Optional[str] = typer.Option(None, help="Language hint (en, bn, auto)"),
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
):
    """Transcribe an audio file using local Whisper."""
    agent = SayanoxAgent(config_path=config)
    console.print(agent.voice.transcribe(audio_file, language=language))


@memory_app.command("facts")
def memory_facts(config: str = typer.Option("config.yaml"), limit: int = 50):
    """List long-term facts stored in memory."""
    agent = SayanoxAgent(config_path=config)
    table = Table(title="Sayanox Long-Term Facts")
    table.add_column("ID", style="cyan")
    table.add_column("Category", style="green")
    table.add_column("Fact")
    for f in agent.memory.list_facts(limit=limit):
        table.add_row(str(f["id"]), f["category"], f["fact"])
    console.print(table)


@memory_app.command("summarize")
def memory_summarize(
    prune: bool = typer.Option(False, help="Prune older turns after summarizing"),
    config: str = typer.Option("config.yaml"),
):
    """Generate a summary of conversation history."""
    agent = SayanoxAgent(config_path=config)
    summary = asyncio.run(agent.summarize_memory(prune=prune))
    console.print(Panel(summary, title="Summary", border_style="cyan"))


@memory_app.command("export")
def memory_export(
    output: str = typer.Option("sayanox_memory.json", help="Output JSON file path"),
    config: str = typer.Option("config.yaml"),
):
    """Export memory facts, messages, and summary as JSON."""
    agent = SayanoxAgent(config_path=config)
    data = agent.memory.export_memory()
    with open(output, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    console.print(f"[green]Exported memory to {output}[/green]")


@memory_app.command("stats")
def memory_stats(config: str = typer.Option("config.yaml")):
    """Show memory statistics."""
    agent = SayanoxAgent(config_path=config)
    console.print(agent.memory.stats())


@mcp_app.command("list")
def mcp_list(config: str = typer.Option("config.yaml")):
    """List configured MCP servers."""
    agent = SayanoxAgent(config_path=config)
    console.print(f"MCP SDK available: [bold]{agent.mcp.available}[/bold]")
    servers = agent.mcp.list_configured_servers()
    if not servers:
        console.print("[dim]No MCP servers configured.[/dim]")
        return
    for s in servers:
        console.print(f"  • {s['name']} ({s['transport']}) -> {s['target']}")


@mcp_app.command("import")
def mcp_import(json_file: str = typer.Argument(..., help="Claude Desktop / Cursor mcpServers JSON file")):
    """Validate and preview servers from an MCP JSON config file."""
    configs = load_mcp_json(json_file)
    if not configs:
        console.print("[yellow]No MCP servers found in file.[/yellow]")
        return
    for cfg in configs:
        console.print(f"  • [bold]{cfg.name}[/bold] ({cfg.transport}): {cfg.url or cfg.command}")


@connectors_app.command("list")
def connectors_list(
    category: Optional[str] = typer.Option(None, help="Filter by category"),
    config: str = typer.Option("config.yaml"),
):
    """List all 20 built-in connectors and their status."""
    agent = SayanoxAgent(config_path=config)
    table = Table(title="Sayanox Connectors")
    table.add_column("Slug", style="cyan")
    table.add_column("Name")
    table.add_column("Category", style="dim")
    table.add_column("Status")
    table.add_column("Tools")
    for c in agent.connectors.list_status(category=category):
        if c["enabled"] and c["configured"]:
            st = "[green]active[/green]"
        elif c["enabled"]:
            st = "[yellow]needs config[/yellow]"
        else:
            st = "[dim]disabled[/dim]"
        table.add_row(c["slug"], f"{c['icon']} {c['name']}", c["category"], st, str(len(c["tools"])))
    console.print(table)


@connectors_app.command("enable")
def connectors_enable(slug: str, config: str = typer.Option("config.yaml")):
    """Enable a connector."""
    agent = SayanoxAgent(config_path=config)
    res = agent.connectors.set_enabled(slug, True)
    console.print(f"[green]Enabled {res['name']}[/green] (configured: {res['configured']})")


@connectors_app.command("disable")
def connectors_disable(slug: str, config: str = typer.Option("config.yaml")):
    """Disable a connector."""
    agent = SayanoxAgent(config_path=config)
    res = agent.connectors.set_enabled(slug, False)
    console.print(f"[yellow]Disabled {res['name']}[/yellow]")


@connectors_app.command("test")
def connectors_test(slug: str, config: str = typer.Option("config.yaml")):
    """Test connectivity for a connector."""
    agent = SayanoxAgent(config_path=config)
    res = asyncio.run(agent.connectors.test(slug))
    color = "green" if res.get("ok") else "red"
    console.print(f"[{color}]{res.get('message')}[/{color}]")


@connectors_app.command("catalog")
def connectors_catalog(config: str = typer.Option("config.yaml")):
    """List ready-to-use MCP server templates."""
    agent = SayanoxAgent(config_path=config)
    for item in agent.connectors.catalog()["mcp_templates"]:
        console.print(f"  • [bold]{item['title']}[/bold] ({item['transport']}) — {item['description']}")


@workflow_app.command("list")
def workflow_list(config: str = typer.Option("config.yaml")):
    """List available workflows & prompt templates."""
    agent = SayanoxAgent(config_path=config)
    for wf in agent.workflows.list_workflows():
        mode = "team" if wf["use_team"] else "chat"
        console.print(f"  {wf['icon']} [bold]{wf['id']}[/bold] [{mode}] — {wf['description']}")


@workflow_app.command("run")
def workflow_run(
    workflow_id: str,
    input_text: str = typer.Argument("", help="Input text for the workflow"),
    config: str = typer.Option("config.yaml"),
):
    """Execute a workflow template."""
    agent = SayanoxAgent(config_path=config)
    res = asyncio.run(agent.run_workflow(workflow_id, input_text))
    console.print(Panel(Markdown(res["output"]), title=res["workflow"]["name"], border_style="green"))


@notes_app.command("add")
def notes_add(title: str, content: str, tags: str = "", config: str = typer.Option("config.yaml")):
    """Save a local note."""
    agent = SayanoxAgent(config_path=config)
    nid = agent.productivity.add_note(title, content, tags)
    console.print(f"[green]Saved note #{nid}[/green]")


@notes_app.command("list")
def notes_list(q: str = "", config: str = typer.Option("config.yaml")):
    """List or search local notes."""
    agent = SayanoxAgent(config_path=config)
    for n in agent.productivity.list_notes(query=q):
        console.print(f"  [#{n['id']}] [bold]{n['title']}[/bold]: {n['content']}")


@reminders_app.command("add")
def reminders_add(title: str, due: str = "", config: str = typer.Option("config.yaml")):
    """Add a reminder."""
    agent = SayanoxAgent(config_path=config)
    rid = agent.productivity.add_reminder(title, due)
    console.print(f"[green]Added reminder #{rid}[/green]")


@reminders_app.command("list")
def reminders_list(config: str = typer.Option("config.yaml")):
    """List pending reminders."""
    agent = SayanoxAgent(config_path=config)
    for r in agent.productivity.list_reminders():
        due_txt = f" (due: {r['due_at']})" if r["due_at"] else ""
        console.print(f"  [#{r['id']}] {r['title']}{due_txt}")


@schedule_app.command("list")
def schedule_list(config: str = typer.Option("config.yaml")):
    """List scheduled jobs."""
    agent = SayanoxAgent(config_path=config)
    for j in agent.scheduler.list_jobs():
        console.print(f"  [#{j['id']}] {j['name']} ({j['job_type']}) next={j['next_run_at']} enabled={j['enabled']}")


@schedule_app.command("run-due")
def schedule_run_due(config: str = typer.Option("config.yaml")):
    """Execute all due scheduled jobs now."""
    agent = SayanoxAgent(config_path=config)
    results = asyncio.run(agent.run_due_jobs())
    console.print(f"Executed {len(results)} due job(s).")
    for r in results:
        console.print(f"  • {r['name']}: {r['output'][:200]}")


@kb_app.command("add")
def kb_add(path: str, tags: str = "", config: str = typer.Option("config.yaml")):
    """Ingest a file or folder into the local RAG Knowledge Base."""
    agent = SayanoxAgent(config_path=config)
    docs = agent.kb.ingest_path(path, tags=tags)
    console.print(f"[green]Indexed {len(docs)} document(s).[/green]")
    for d in docs:
        console.print(f"  • [#{d['id']}] {d['title']} ({d['chunks']} chunks)")


@kb_app.command("list")
def kb_list(config: str = typer.Option("config.yaml")):
    """List indexed Knowledge Base documents."""
    agent = SayanoxAgent(config_path=config)
    for d in agent.kb.list_documents():
        console.print(f"  [#{d['id']}] [bold]{d['title']}[/bold] ({d['chunk_count']} chunks)")


@kb_app.command("search")
def kb_search(query: str, limit: int = 5, config: str = typer.Option("config.yaml")):
    """Search the local Knowledge Base."""
    agent = SayanoxAgent(config_path=config)
    for hit in agent.kb.search(query, limit=limit):
        console.print(Panel(hit["content"], title=f"{hit['title']} · chunk {hit['chunk_index']}", border_style="cyan"))


@plugins_app.command("list")
def plugins_list(config: str = typer.Option("config.yaml")):
    """List loaded plugins from ./plugins/."""
    agent = SayanoxAgent(config_path=config)
    for p in agent.plugins.list_plugins():
        console.print(f"  • [bold]{p['plugin']}[/bold] [{p['status']}] tools={p['tools']}")


@app.command()
def audit(limit: int = 20, config: str = typer.Option("config.yaml")):
    """Show recent tool execution audit log (secrets redacted)."""
    agent = SayanoxAgent(config_path=config)
    for ev in agent.safety.list_audit(limit=limit):
        console.print(f"  [#{ev['id']}] {ev['tool_name']} [{ev['status']}] ({ev['duration_ms']}ms)")


@app.command()
def approvals(config: str = typer.Option("config.yaml")):
    """List pending human-in-the-loop approval requests."""
    agent = SayanoxAgent(config_path=config)
    items = agent.safety.list_approvals("pending")
    if not items:
        console.print("[dim]No pending approvals.[/dim]")
        return
    for a in items:
        console.print(f"  [#{a['id']}] {a['tool_name']} args={a['arguments']}")


@personas_app.command("list")
def personas_list():
    """List available agent personas / modes."""
    from .personas import list_personas

    for p in list_personas():
        console.print(f"  {p['icon']} [bold]{p['id']}[/bold] — {p['name']}: {p['description']}")


@backup_app.command("export")
def backup_export(
    output: str = typer.Argument("sayanox_backup.json", help="Output backup JSON file"),
    config: str = typer.Option("config.yaml"),
):
    """Export full portable backup (memory, notes, reminders, KB, scheduled jobs)."""
    from .backup import export_full_backup

    agent = SayanoxAgent(config_path=config)
    data = export_full_backup(agent)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    console.print(f"[green]Full backup saved to {output}[/green]")


@backup_app.command("import")
def backup_import(input_file: str, config: str = typer.Option("config.yaml")):
    """Restore a Sayanox backup JSON snapshot."""
    from .backup import import_full_backup

    agent = SayanoxAgent(config_path=config)
    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    counts = import_full_backup(agent, data)
    console.print(f"[green]Restored backup:[/green] {counts}")


@app.command()
def models(config: str = typer.Option("config.yaml")):
    """List available local models (Ollama)."""
    agent = SayanoxAgent(config_path=config)

    async def run():
        model_list = await agent.list_models()
        console.print("[bold]Available models:[/bold]")
        for m in model_list:
            console.print(f"  • {m}")

    asyncio.run(run())


@app.command()
def version():
    """Show version."""
    from . import __version__
    console.print(f"Sayanox Agent v{__version__}")


if __name__ == "__main__":
    app()
