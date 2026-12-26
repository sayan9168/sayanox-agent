"""Current date/time tool."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .base import BaseTool


class DateTimeTool(BaseTool):
    name = "datetime"
    description = "Get the current date and time. Optionally in a specific timezone."
    parameters = {
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": "IANA timezone name, e.g. 'Asia/Kolkata'. Defaults to local.",
            },
        },
        "required": [],
    }

    async def execute(self, timezone: str | None = None) -> str:
        if timezone:
            try:
                tz = ZoneInfo(timezone)
                now = datetime.now(tz)
            except Exception:
                return f"Unknown timezone: {timezone}"
        else:
            now = datetime.now()

        return (
            f"Current time: {now.strftime('%Y-%m-%d %H:%M:%S %Z')}\n"
            f"ISO: {now.isoformat()}\n"
            f"Weekday: {now.strftime('%A')}"
        )
