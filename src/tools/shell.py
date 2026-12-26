"""Sandboxed shell tool – only allowed commands."""

from __future__ import annotations

import asyncio
import shlex
from typing import List, Optional

from .base import BaseTool


class ShellTool(BaseTool):
    name = "shell"
    description = (
        "Run a safe shell command. Only a whitelist of non-destructive commands is allowed. "
        "Use for inspection (ls, cat, grep, etc.). Never for installation or network."
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to run (will be validated against whitelist)",
            },
        },
        "required": ["command"],
    }

    def __init__(
        self,
        allowed: Optional[List[str]] = None,
        timeout: int = 30,
        cwd: str = ".",
    ):
        self.allowed = set(allowed or [
            "ls", "cat", "head", "tail", "grep", "find", "pwd",
            "echo", "date", "whoami", "df", "free", "uname", "wc",
            "sort", "uniq", "file", "stat",
        ])
        self.timeout = timeout
        self.cwd = cwd

    async def execute(self, command: str) -> str:
        try:
            parts = shlex.split(command)
        except ValueError as e:
            return f"Invalid command syntax: {e}"

        if not parts:
            return "Empty command"

        binary = parts[0]
        if binary not in self.allowed:
            return (
                f"Command '{binary}' is not in the allowed list. "
                f"Allowed: {', '.join(sorted(self.allowed))}"
            )

        try:
            proc = await asyncio.create_subprocess_exec(
                *parts,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=self.timeout)
            except asyncio.TimeoutError:
                proc.kill()
                return f"Command timed out after {self.timeout}s"

            out = stdout.decode("utf-8", errors="replace").strip()
            err = stderr.decode("utf-8", errors="replace").strip()
            result = out
            if err:
                result += f"\n[stderr]\n{err}"
            if proc.returncode != 0:
                result += f"\n[exit code {proc.returncode}]"
            return result or "(no output)"
        except Exception as e:
            return f"Execution error: {e}"
