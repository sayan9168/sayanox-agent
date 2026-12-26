"""Lightweight cross-platform system info tool (desktop, Docker, and Termux/Android)."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import sys
from typing import Any, Dict

from .base import BaseTool


def collect_system_info() -> Dict[str, Any]:
    disk = shutil.disk_usage("/")
    local_ip = "127.0.0.1"
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.5)
        sock.connect(("8.8.8.8", 80))
        local_ip = sock.getsockname()[0]
        sock.close()
    except Exception:
        pass

    return {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count() or 1,
        "local_ip": local_ip,
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "is_termux": bool(os.getenv("TERMUX_VERSION")),
    }


class SystemInfoTool(BaseTool):
    name = "system_info"
    description = "Get system details: OS, CPU cores, free disk space, Python version, local LAN IP, and Termux detection."
    parameters = {"type": "object", "properties": {}}

    async def execute(self) -> str:
        info = collect_system_info()
        return (
            f"OS: {info['os']} {info['release']} ({info['machine']})\n"
            f"Python: {info['python']} | CPUs: {info['cpu_count']}\n"
            f"Disk Free: {info['disk_free_gb']} GB / {info['disk_total_gb']} GB\n"
            f"Local LAN IP: {info['local_ip']}\n"
            f"Termux: {info['is_termux']}"
        )
