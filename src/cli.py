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
app.add_typer(memory_app, name="memory")
app.add_typer(mcp_app, name="mcp")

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
