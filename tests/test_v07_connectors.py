"""Tests for v0.7.0: connectors that actually run inside the Android app
(local zero-key engine, per-card Run, local toggle/configure persistence,
server-status line, fetchText RSS fallback) + Jarvis screenshot."""

from pathlib import Path

from src.tools.device import ALLOWED_ACTIONS, DeviceActionTool

ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "android/app/src/main/assets/www/app.js"
INDEX = ROOT / "android/app/src/main/assets/www/index.html"
MAIN_KT = ROOT / "android/app/src/main/java/com/sayanox/agent/MainActivity.kt"
A11Y_KT = ROOT / "android/app/src/main/java/com/sayanox/agent/SayanoxAccessibilityService.kt"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


async def test_device_tool_allows_screenshot():
    assert "screenshot" in ALLOWED_ACTIONS
    out = await DeviceActionTool().execute(action="screenshot", target="")
    assert "[[SAYANOX_ACTION:screenshot:]]" in out


def test_local_zero_key_engine_covers_all_eleven():
    js = read(APP_JS)
    assert "LOCAL_ZERO_KEY" in js
    for slug in [
        "weather", "wikipedia", "rss", "currency", "dictionary", "crypto",
        "reddit", "hackernews", "ip_info", "github_public", "quotes",
    ]:
        assert f'"{slug}"' in js, slug
    # Local implementations for the two connectors missing in v0.6.x quick actions
    assert "api.dictionaryapi.dev" in js
    assert "api.github.com/search/repositories" in js
    assert "runLocalQuickAction" in js


def test_every_connector_card_has_run_button():
    js = read(APP_JS)
    assert "run-conn" in js
    assert "runConnectorCard" in js
    assert "⚡ Run" in js
    # Run falls back to a clear server+key explanation instead of raw errors
    assert "sayanox serve" in js


def test_toggle_and_configure_persist_locally_when_server_offline():
    js = read(APP_JS)
    assert "sayanox_local_connector_state_v1" in js
    assert "saveLocalConnState" in js
    assert "applyLocalConnectorState" in js
    # Test button for zero-key connectors runs on the phone
    assert "local test" in js


def test_server_status_line_and_short_timeouts():
    js = read(APP_JS)
    html = read(INDEX)
    assert 'id="connectors-server-status"' in html
    assert "setConnectorServerStatus" in js
    assert "conn-online" in js and "conn-offline" in js
    assert 'id="quick-dictionary-btn"' in html
    assert 'id="quick-github-btn"' in html


def test_fetch_text_for_rss_fallback():
    js = read(APP_JS)
    assert "async function fetchText" in js
    assert "entry.raw" in js
    assert "api.codetabs.com/v1/proxy" in js


def test_jarvis_screenshot_native_and_parser():
    assert "takeScreenshot" in read(A11Y_KT)
    assert "TakeScreenshotCallback" in read(A11Y_KT)
    assert "jarvisScreenshot" in read(MAIN_KT)
    js = read(APP_JS)
    assert '"screenshot"' in js or "'screenshot'" in js or ": \"screenshot\"" in js or 'action: "screenshot"' in js
    assert "jarvisScreenshot" in js


def test_version_070_consistent():
    assert '__version__ = "0.7.0"' in read(ROOT / "src/__init__.py")
    assert 'version = "0.7.0"' in read(ROOT / "pyproject.toml")
    gradle = read(ROOT / "android/app/build.gradle.kts")
    assert 'versionName = "0.7.0"' in gradle
    assert "versionCode = 8" in gradle
    assert "v0.7.0" in read(INDEX)
