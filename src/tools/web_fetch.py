"""Safe webpage fetcher tool – converts HTML pages into clean readable text."""

from __future__ import annotations

import html
import ipaddress
import re
from urllib.parse import urlparse

import httpx

from .base import BaseTool

_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"}


def _is_safe_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host in _BLOCKED_HOSTS:
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return True


def html_to_text(raw_html: str, max_chars: int = 12000) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned[:max_chars]


class WebFetchTool(BaseTool):
    name = "web_fetch"
    description = "Fetch a public HTTP/HTTPS webpage and extract readable plain text (blocks private/local IPs)."
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Public http:// or https:// URL to fetch"},
            "max_chars": {"type": "integer", "description": "Maximum characters to return (default 8000)", "default": 8000},
        },
        "required": ["url"],
    }

    async def execute(self, url: str, max_chars: int = 8000) -> str:
        if not _is_safe_url(url):
            return "Blocked URL: only public http:// and https:// URLs are allowed."
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": "SayanoxAgent/0.2"},
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "")
                if "html" in content_type.lower():
                    text = html_to_text(resp.text, max_chars=max(500, min(max_chars, 20000)))
                else:
                    text = resp.text[: max(500, min(max_chars, 20000))]
            return text or "(empty page)"
        except Exception as e:
            return f"Web fetch failed: {e}"
