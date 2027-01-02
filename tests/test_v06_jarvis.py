"""Tests for v0.6.0: connector-404 fix (separate server base URL + built-in
catalog fallback + local quick actions) and Jarvis mode (Android
accessibility service, native bridges, JS command parser, device tags)."""

from pathlib import Path

from src.tools.device import ALLOWED_ACTIONS, DeviceActionTool

ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "android/app/src/main/assets/www/app.js"
INDEX = ROOT / "android/app/src/main/assets/www/index.html"
MAIN_KT = ROOT / "android/app/src/main/java/com/sayanox/agent/MainActivity.kt"
A11Y_KT = ROOT / "android/app/src/main/java/com/sayanox/agent/SayanoxAccessibilityService.kt"
MANIFEST = ROOT / "android/app/src/main/AndroidManifest.xml"
A11Y_XML = ROOT / "android/app/src/main/res/xml/accessibility_service_config.xml"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------- Python device tool ----------


async def test_device_tool_emits_android_action_tag():
    tool = DeviceActionTool()
    out = await tool.execute(action="open_app", target="YouTube")
    assert "[[SAYANOX_ACTION:open_app:YouTube]]" in out


async def test_device_tool_rejects_unknown_action_and_sanitizes_target():
    tool = DeviceActionTool()
    out = await tool.execute(action="nonsense", target="x")
    assert "Unknown device action" in out
    out2 = await tool.execute(action="tap_text", target="Search]]\n[[evil")
    assert out2.count("[[SAYANOX_ACTION:") == 1
    assert "\n[[" not in out2.split("] ")[0]


async def test_device_tool_scroll_defaults_down():
    tool = DeviceActionTool()
    out = await tool.execute(action="scroll", target="")
    assert "[[SAYANOX_ACTION:scroll:down]]" in out
    assert "open_app" in ALLOWED_ACTIONS and "read_screen" in ALLOWED_ACTIONS


# ---------- Android accessibility service ----------


def test_accessibility_service_declared_in_manifest():
    manifest = read(MANIFEST)
    assert "SayanoxAccessibilityService" in manifest
    assert "android.permission.BIND_ACCESSIBILITY_SERVICE" in manifest
    assert "accessibility_service_config" in manifest
    # Package visibility so getInstalledApps/openAppByName can see launcher apps on Android 11+
    assert "android.intent.category.LAUNCHER" in manifest


def test_accessibility_config_enables_gestures_and_content():
    xml = read(A11Y_XML)
    assert 'android:canPerformGestures="true"' in xml
    assert 'android:canRetrieveWindowContent="true"' in xml
    strings = read(ROOT / "android/app/src/main/res/values/strings.xml")
    assert "jarvis_accessibility_desc" in strings


def test_accessibility_service_implements_tap_type_scroll_read():
    kt = read(A11Y_KT)
    assert "dispatchGesture" in kt  # tap / swipe gestures
    assert "ACTION_SET_TEXT" in kt  # typing into focused field
    assert "performGlobalAction" in kt  # home/back/recents/notifications
    assert "rootInActiveWindow" in kt  # screen reading (Kotlin property for getRootInActiveWindow())
    assert "ACTION_SCROLL_FORWARD" in kt


def test_main_activity_jarvis_bridge_methods():
    kt = read(MAIN_KT)
    for method in [
        "openAppByName",
        "getInstalledApps",
        "openUrl",
        "dialNumber",
        "openAndroidSetting",
        "isAccessibilityEnabled",
        "openAccessibilitySettings",
        "jarvisGlobal",
        "jarvisTapByText",
        "jarvisTypeText",
        "jarvisScroll",
        "jarvisReadScreen",
        "goHome",
        "getLaunchIntentForPackage",
    ]:
        assert method in kt, method


# ---------- app.js: 404 fix + Jarvis parser ----------


def test_api_url_uses_server_base_not_llm_url():
    js = read(APP_JS)
    assert "function serverBase()" in js
    assert "return serverBase() + path;" in js
    # Ollama direct mode must still hit the Ollama URL, not the Sayanox server
    assert '/api/tags`' in js and "settings.url" in js
    # Settings now persist a separate serverUrl
    assert "serverUrl:" in js
    assert "setting-serverurl" in js or "setting-serverurl" in read(INDEX)


def test_built_in_connector_catalog_fallback_embedded():
    js = read(APP_JS)
    assert js.count('"slug":') >= 40
    assert '"slug": "weather"' in js
    assert '"slug": "github_public"' in js or '"slug": "hackernews"' in js
    # Offline path renders the catalog with a friendly note (no raw 404 card)
    assert "connectorsOffline = true" in js
    assert "built-in catalog" in js
    # Zero-key quick actions run locally when the server is offline
    assert "runLocalQuickAction" in js
    assert "open-meteo.com" in js
    assert "open.er-api.com" in js


def test_jarvis_command_parser_and_tag_execution():
    js = read(APP_JS)
    for needle in [
        "parseJarvisCommand",
        "executeJarvisCommand",
        "handleJarvisTags",
        "SAYANOX_ACTION",
        "JARVIS_SYSTEM_PROMPT",
        "openAppByName",
        "jarvisTapByText",
        "jarvisTypeText",
        "jarvisReadScreen",
        "refreshJarvisStatus",
        "loadJarvisApps",
    ]:
        assert needle in js, needle
    # Banglish/Bengali open-app patterns are recognized
    assert "khulo" in js and "খোলো" in js


def test_index_has_jarvis_ui_and_server_url_field():
    html = read(INDEX)
    for needle in [
        'id="jarvis-status"',
        'id="jarvis-a11y-btn"',
        'id="jarvis-say-btn"',
        'id="jarvis-apps-btn"',
        'id="setting-serverurl"',
        'id="setting-jarvis"',
        "Sayanox Agent v",
    ]:
        assert needle in html, needle


def test_version_060_consistent():
    # Version-agnostic consistency (bumped each release; see test_v07 for 0.7.0).
    import re

    py_ver = re.search(r'__version__ = "([\d.]+)"', read(ROOT / "src/__init__.py")).group(1)
    assert f'version = "{py_ver}"' in read(ROOT / "pyproject.toml")
    gradle = read(ROOT / "android/app/build.gradle.kts")
    assert f'versionName = "{py_ver}"' in gradle
    assert "versionCode =" in gradle
