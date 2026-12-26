"""Tests for built-in Sayanox Agent tools."""

from pathlib import Path

import pytest

from src.tools import CalculatorTool, DateTimeTool, FilesystemTool, ShellTool, ToolRegistry


async def test_calculator_basic_and_functions():
    calc = CalculatorTool()
    assert await calc.execute("2 + 3 * 4") == "14"
    assert await calc.execute("sqrt(144)") == "12.0"
    assert await calc.execute("abs(-7)") == "7"
    assert "error" in (await calc.execute("2 ** 5000")).lower()


async def test_datetime_tool():
    dt = DateTimeTool()
    out = await dt.execute(timezone="Asia/Kolkata")
    assert "IST" in out or "ISO:" in out
    assert "Unknown timezone" in await dt.execute(timezone="Invalid/Nowhere")


async def test_filesystem_sandbox_blocks_traversal_and_prefix_escape(tmp_path: Path):
    ws = tmp_path / "workspace"
    sibling = tmp_path / "workspace2"
    sibling.mkdir()
    (sibling / "secret.txt").write_text("top secret", encoding="utf-8")

    fs = FilesystemTool(root=str(ws))
    assert "Wrote" in await fs.execute("write", "notes/hello.txt", "hello")
    assert await fs.execute("read", "notes/hello.txt") == "hello"

    with pytest.raises(PermissionError):
        await fs.execute("read", "../workspace2/secret.txt")

    with pytest.raises(PermissionError):
        await fs.execute("read", "../../etc/passwd")


async def test_shell_whitelist():
    shell = ShellTool()
    out = await shell.execute("echo sayanox")
    assert "sayanox" in out
    blocked = await shell.execute("rm -rf /tmp/fake")
    assert "not in the allowed list" in blocked


async def test_registry_register_unregister():
    reg = ToolRegistry()
    reg.register(CalculatorTool())
    assert "calculator" in reg.names()
    assert len(reg.list_info()) == 1
    assert reg.unregister("calculator") is True
    assert reg.names() == []
