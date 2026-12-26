"""Command-line interface for Sayanox Agent."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt

from .agent import SayanoxAgent

app = typer.Typer(help="Sayanox Agent – personal AI that runs fully on your machine")
console = Console()


@app.command()
def chat(
    config: str = typer.Option("config.yaml", help="Path to config.yaml"),
    model: str = typer.Option(None, help="Override model name"),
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
            "Type 'exit' or 'quit' to leave. Type '/clear' to wipe memory.",
            title="Sayanox Agent",
        )
    )

    async def loop():
        while True:
            try:
                user_input = Prompt.ask("\n[bold blue]You[/bold blue]")
            except (KeyboardInterrupt, EOFError):
                console.print("\n[yellow]Bye![/yellow]")
                break

            if not user_input.strip():
                continue
            if user_input.lower() in ("exit", "quit", "q"):
                console.print("[yellow]Bye![/yellow]")
                break
            if user_input.strip() == "/clear":
                agent.memory.clear()
                console.print("[green]Memory cleared.[/green]")
                continue

            with console.status("[bold green]Thinking…[/bold green]"):
                reply = await agent.chat(user_input)

            console.print()
            console.print(Panel(Markdown(reply), title=f"[bold magenta]{agent.name}[/bold magenta]", border_style="magenta"))

    asyncio.run(loop())


@app.command()
def models(config: str = typer.Option("config.yaml")):
    """List available local models (Ollama)."""
    agent = SayanoxAgent(config_path=config)

    async def run():
        models = await agent.list_models()
        console.print("[bold]Available models:[/bold]")
        for m in models:
            console.print(f"  • {m}")

    asyncio.run(run())


@app.command()
def version():
    """Show version."""
    from . import __version__
    console.print(f"Sayanox Agent v{__version__}")


if __name__ == "__main__":
    app()
