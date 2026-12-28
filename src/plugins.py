"""Dynamic plugin / custom tool loader for Sayanox Agent.

Place any `.py` file inside `./plugins/` exporting either:
- `register(registry: ToolRegistry)` function, OR
- `TOOLS = [BaseTool(), ...]` list.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Dict, List

from loguru import logger

from .tools.base import BaseTool, ToolRegistry


class PluginManager:
    def __init__(self, registry: ToolRegistry, plugin_dir: str = "./plugins", enabled: bool = True):
        self.registry = registry
        self.plugin_dir = Path(plugin_dir)
        self.enabled = enabled
        self._loaded: List[Dict[str, Any]] = []

    def load_all(self) -> List[Dict[str, Any]]:
        self._loaded = []
        if not self.enabled:
            return []
        if not self.plugin_dir.exists():
            return []

        for file_path in sorted(self.plugin_dir.glob("*.py")):
            if file_path.name.startswith("_"):
                continue
            self._loaded.append(self._load_file(file_path))
        return self._loaded

    def _load_file(self, path: Path) -> Dict[str, Any]:
        module_name = f"sayanox_plugin_{path.stem}"
        before = set(self.registry.names())
        try:
            spec = importlib.util.spec_from_file_location(module_name, str(path))
            if spec is None or spec.loader is None:
                return {"plugin": path.stem, "status": "error", "error": "Could not load spec", "tools": []}
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            if hasattr(module, "register") and callable(module.register):
                module.register(self.registry)
            elif hasattr(module, "TOOLS"):
                for item in getattr(module, "TOOLS"):
                    if isinstance(item, BaseTool):
                        self.registry.register(item)

            added = sorted(set(self.registry.names()) - before)
            logger.info(f"Loaded plugin '{path.stem}' with tools: {added}")
            return {"plugin": path.stem, "status": "loaded", "tools": added, "error": None}
        except Exception as e:
            logger.warning(f"Plugin '{path.stem}' failed to load: {e}")
            return {"plugin": path.stem, "status": "error", "tools": [], "error": str(e)}

    def list_plugins(self) -> List[Dict[str, Any]]:
        return list(self._loaded)
