"""Device (Jarvis) action tool.

The Sayanox Server itself runs on Termux/PC and cannot touch the Android
UI directly. Instead this tool returns a machine-readable action tag that
the Android app (SayanoxNative bridge) detects in the assistant reply and
executes on the phone: open an app, open a URL, dial, tap on-screen text,
type, scroll, go Home/Back, read the screen, or open an Android setting.

Format: [[SAYANOX_ACTION:<action>:<target>]]
"""

from __future__ import annotations

import re
from typing import Any, Dict

from .base import BaseTool

ALLOWED_ACTIONS = {
    "open_app",
    "open_url",
    "dial",
    "go_home",
    "back",
    "recents",
    "notifications",
    "tap_text",
    "type_text",
    "scroll",
    "read_screen",
    "screenshot",
    "open_setting",
}

_TAG_SAFE = re.compile(r"[\[\]\n\r]")


def _clean_target(target: Any) -> str:
    text = str(target or "").strip()
    text = _TAG_SAFE.sub(" ", text)
    return text[:200]


class DeviceActionTool(BaseTool):
    name = "device_action"
    description = (
        "Control the user's Android phone like Jarvis (only works when the "
        "user is chatting from the Sayanox Android app). Actions: open_app "
        "(target = app name, e.g. YouTube), open_url (target = URL), dial "
        "(target = phone number; opens the dialer for confirmation), go_home, "
        "back, recents, notifications, tap_text (target = visible on-screen "
        "text), type_text (target = text to type into the focused field), "
        "scroll (target = up/down), read_screen, open_setting (target = "
        "wifi/bluetooth/display/battery/apps/accessibility/settings)."
    )
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "description": "One of: open_app, open_url, dial, go_home, back, "
                "recents, notifications, tap_text, type_text, scroll, "
                "read_screen, open_setting.",
            },
            "target": {
                "type": "string",
                "description": "App name, URL, phone number, on-screen text, "
                "text to type, scroll direction, or settings screen name.",
            },
        },
        "required": ["action"],
    }

    async def execute(self, action: str = "", target: str = "", **kwargs: Any) -> str:
        act = str(action or "").strip().lower()
        tgt = _clean_target(target)
        if act not in ALLOWED_ACTIONS:
            return (
                f"Unknown device action '{act}'. Allowed: "
                + ", ".join(sorted(ALLOWED_ACTIONS))
                + "."
            )
        if act in {"scroll"} and tgt.lower() not in {"up", "down"}:
            tgt = "down"
        tag = f"[[SAYANOX_ACTION:{act}:{tgt}]]"
        return (
            f"{tag} The Android app will now execute '{act}'"
            + (f" with target '{tgt}'" if tgt else "")
            + ". Briefly confirm to the user what you are doing."
        )
