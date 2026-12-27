"""Offline text & developer utility tool (JSON, Base64, Hash, UUID, URL, Stats)."""

from __future__ import annotations

import base64
import hashlib
import json
import urllib.parse
import uuid

from .base import BaseTool


class TextUtilsTool(BaseTool):
    name = "text_utils"
    description = "Offline text & dev utilities: word_count, json_format, base64_encode, base64_decode, sha256, md5, url_encode, url_decode, uuid."
    parameters = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "word_count",
                    "json_format",
                    "base64_encode",
                    "base64_decode",
                    "sha256",
                    "md5",
                    "url_encode",
                    "url_decode",
                    "uuid",
                ],
            },
            "text": {"type": "string", "description": "Input text (not needed for uuid)"},
        },
        "required": ["action"],
    }

    async def execute(self, action: str, text: str = "") -> str:
        try:
            if action == "uuid":
                return str(uuid.uuid4())
            if action == "word_count":
                words = text.split()
                lines = text.splitlines() or ([""] if text else [])
                return f"Words: {len(words)} | Characters: {len(text)} | Lines: {len(lines)}"
            if action == "json_format":
                return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
            if action == "base64_encode":
                return base64.b64encode(text.encode("utf-8")).decode("ascii")
            if action == "base64_decode":
                return base64.b64decode(text.encode("ascii")).decode("utf-8", errors="replace")
            if action == "sha256":
                return hashlib.sha256(text.encode("utf-8")).hexdigest()
            if action == "md5":
                return hashlib.md5(text.encode("utf-8")).hexdigest()
            if action == "url_encode":
                return urllib.parse.quote(text, safe="")
            if action == "url_decode":
                return urllib.parse.unquote(text)
            return f"Unknown action: {action}"
        except Exception as e:
            return f"Text utility error: {e}"
