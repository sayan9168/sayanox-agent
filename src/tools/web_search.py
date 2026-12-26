"""Simple web search tool using DuckDuckGo HTML (no API key)."""

from __future__ import annotations

import httpx
from .base import BaseTool


class WebSearchTool(BaseTool):
    name = "web_search"
    description = "Search the web for current information. Returns titles, links and short snippets."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results (default 5)",
                "default": 5,
            },
        },
        "required": ["query"],
    }

    async def execute(self, query: str, max_results: int = 5) -> str:
        url = "https://html.duckduckgo.com/html/"
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; SayanoxAgent/0.1)",
        }
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.post(url, data={"q": query}, headers=headers)
                resp.raise_for_status()
                html = resp.text

            import re
            results = []
            for m in re.finditer(
                r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
                html,
                re.DOTALL | re.IGNORECASE,
            ):
                link, title, snippet = m.groups()
                title = re.sub(r"<[^>]+>", "", title).strip()
                snippet = re.sub(r"<[^>]+>", "", snippet).strip()
                results.append(f"- {title}\n  {link}\n  {snippet}")
                if len(results) >= max_results:
                    break

            if not results:
                return f"No results found for: {query}"
            return f"Search results for '{query}':\n\n" + "\n\n".join(results)
        except Exception as e:
            return f"Search failed: {e}"
