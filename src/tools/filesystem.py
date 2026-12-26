"""Sandboxed filesystem tool."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .base import BaseTool


class FilesystemTool(BaseTool):
    name = "filesystem"
    description = (
        "Read, write, list or delete files inside the allowed workspace directory. "
        "Always use relative paths. Destructive actions require care."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "read", "write", "delete", "mkdir"],
                "description": "Action to perform",
            },
            "path": {
                "type": "string",
                "description": "Relative path inside the workspace",
            },
            "content": {
                "type": "string",
                "description": "Content to write (only for write action)",
            },
        },
        "required": ["action", "path"],
    }

    def __init__(self, root: str = "./workspace"):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, path: str) -> Path:
        target = (self.root / path).resolve()
        try:
            target.relative_to(self.root)
        except ValueError:
            raise PermissionError(f"Path escapes workspace: {path}")
        return target

    async def execute(self, action: str, path: str, content: Optional[str] = None) -> str:
        target = self._safe_path(path)

        if action == "list":
            if not target.exists():
                return f"Path does not exist: {path}"
            if target.is_file():
                return f"File: {path} ({target.stat().st_size} bytes)"
            items = []
            for item in sorted(target.iterdir()):
                kind = "dir" if item.is_dir() else "file"
                size = item.stat().st_size if item.is_file() else "-"
                items.append(f"{kind:4} {size:>10}  {item.name}")
            return "\n".join(items) or "(empty directory)"

        if action == "read":
            if not target.is_file():
                return f"Not a file: {path}"
            return target.read_text(encoding="utf-8", errors="replace")[:20000]

        if action == "write":
            if content is None:
                return "Error: content is required for write"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return f"Wrote {len(content)} characters to {path}"

        if action == "delete":
            if not target.exists():
                return f"Path does not exist: {path}"
            if target.is_dir():
                import shutil
                shutil.rmtree(target)
                return f"Deleted directory {path}"
            target.unlink()
            return f"Deleted file {path}"

        if action == "mkdir":
            target.mkdir(parents=True, exist_ok=True)
            return f"Created directory {path}"

        return f"Unknown action: {action}"
