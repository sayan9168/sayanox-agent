"""Zero-key / open knowledge & media connectors (Weather, Wikipedia, RSS, YouTube)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Dict, List

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField


class WeatherConnector(BaseConnector):
    slug = "weather"
    name = "Weather (Open-Meteo)"
    category = "information"
    description = "Live weather and 5-day forecast for any city worldwide. No API key required."
    icon = "🌤️"
    auth_type = "none"
    fields = [
        ConnectorField(
            key="default_city",
            label="Default City",
            required=False,
            default="Kolkata",
            placeholder="Kolkata",
        ),
    ]

    async def current_weather(self, city: str = "") -> str:
        target = city.strip() or self.get_setting("default_city", "Kolkata")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                geo = await client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": target, "count": 1, "language": "en", "format": "json"},
                )
                geo.raise_for_status()
                results = geo.json().get("results") or []
                if not results:
                    return f"City not found: {target}"
                place = results[0]
                lat, lon = place["latitude"], place["longitude"]
                wx = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
                        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                        "forecast_days": 3,
                        "timezone": "auto",
                    },
                )
                wx.raise_for_status()
                data = wx.json()
                cur = data.get("current", {})
                daily = data.get("daily", {})
                days = []
                for i, day in enumerate(daily.get("time", [])[:3]):
                    hi = daily.get("temperature_2m_max", ["?"])[i]
                    lo = daily.get("temperature_2m_min", ["?"])[i]
                    rain = daily.get("precipitation_probability_max", ["?"])[i]
                    days.append(f"  - {day}: {lo}°C to {hi}°C (rain {rain}%)")
                return (
                    f"Weather for {place.get('name')}, {place.get('country', '')}:\n"
                    f"  Temperature: {cur.get('temperature_2m')}°C (feels {cur.get('apparent_temperature')}°C)\n"
                    f"  Humidity: {cur.get('relative_humidity_2m')}%\n"
                    f"  Wind: {cur.get('wind_speed_10m')} km/h\n"
                    f"Forecast:\n" + "\n".join(days)
                )
        except Exception as e:
            return f"Weather error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "current",
                "Get current weather and 3-day forecast for a city.",
                {
                    "type": "object",
                    "properties": {
                        "city": {"type": "string", "description": "City name (e.g. Kolkata, Dhaka, London)"},
                    },
                },
                self.current_weather,
            )
        ]

    async def test_connection(self) -> Dict[str, Any]:
        out = await self.current_weather(self.get_setting("default_city", "Kolkata"))
        return {"ok": "Weather for" in out, "message": out.splitlines()[0]}


class WikipediaConnector(BaseConnector):
    slug = "wikipedia"
    name = "Wikipedia (EN & বাংলা)"
    category = "information"
    description = "Search and read article summaries from English or Bengali Wikipedia. No API key needed."
    icon = "📚"
    auth_type = "none"
    fields = [
        ConnectorField(
            key="default_lang",
            label="Default Language (en / bn)",
            required=False,
            default="en",
            placeholder="en",
        ),
    ]

    async def summary(self, topic: str, lang: str = "") -> str:
        language = (lang or self.get_setting("default_lang", "en")).strip().lower()
        if language not in ("en", "bn", "hi", "es", "fr", "de"):
            language = "en"
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                headers={"User-Agent": "SayanoxAgent/0.2 (https://github.com/sayan9168/sayanox-agent)"},
                follow_redirects=True,
            ) as client:
                title = topic.strip().replace(" ", "_")
                resp = await client.get(f"https://{language}.wikipedia.org/api/rest_v1/page/summary/{title}")
                if resp.status_code == 404:
                    search = await client.get(
                        f"https://{language}.wikipedia.org/w/api.php",
                        params={"action": "opensearch", "search": topic, "limit": 1, "format": "json"},
                    )
                    search.raise_for_status()
                    data = search.json()
                    if len(data) >= 2 and data[1]:
                        title = str(data[1][0]).replace(" ", "_")
                        resp = await client.get(f"https://{language}.wikipedia.org/api/rest_v1/page/summary/{title}")
                resp.raise_for_status()
                item = resp.json()
                url = item.get("content_urls", {}).get("desktop", {}).get("page", "")
                return f"{item.get('title', topic)} ({language}):\n{item.get('extract', '')}\n{url}".strip()
        except Exception as e:
            return f"Wikipedia error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "summary",
                "Get a concise Wikipedia article summary in English ('en') or Bengali ('bn').",
                {
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string", "description": "Article topic or search phrase"},
                        "lang": {"type": "string", "description": "Language code: en or bn"},
                    },
                    "required": ["topic"],
                },
                self.summary,
            )
        ]


class RSSConnector(BaseConnector):
    slug = "rss"
    name = "RSS / Atom Feeds"
    category = "information"
    description = "Read latest headlines from any RSS or Atom news/blog feed. No API key needed."
    icon = "📰"
    auth_type = "none"
    fields = [
        ConnectorField(
            key="default_feed",
            label="Default Feed URL",
            required=False,
            default="https://hnrss.org/frontpage",
            placeholder="https://hnrss.org/frontpage",
        ),
    ]

    def _parse_feed(self, xml_text: str, limit: int = 8) -> List[str]:
        root = ET.fromstring(xml_text)
        items: List[str] = []
        # RSS 2.0
        for item in root.findall(".//item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if title:
                items.append(f"- {title}\n  {link}")
        if items:
            return items
        # Atom
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns)[:limit]:
            title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
            link_el = entry.find("atom:link", ns)
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            if title:
                items.append(f"- {title}\n  {link}")
        return items

    async def fetch(self, url: str = "", limit: int = 8) -> str:
        target = url.strip() or self.get_setting("default_feed", "https://hnrss.org/frontpage")
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(target, headers={"User-Agent": "SayanoxAgent/0.2"})
                resp.raise_for_status()
                items = self._parse_feed(resp.text, limit=max(1, min(limit, 20)))
            if not items:
                return f"No feed entries found at {target}"
            return f"Feed entries from {target}:\n\n" + "\n".join(items)
        except Exception as e:
            return f"RSS error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "fetch",
                "Fetch latest headlines from an RSS or Atom feed URL.",
                {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "RSS/Atom feed URL"},
                        "limit": {"type": "integer", "description": "Max items (default 8)"},
                    },
                },
                self.fetch,
            )
        ]


class YouTubeConnector(BaseConnector):
    slug = "youtube"
    name = "YouTube"
    category = "information"
    description = "Get video info via oEmbed (no key) or search YouTube via Data API v3 (optional key)."
    icon = "▶️"
    auth_type = "api_key"
    fields = [
        ConnectorField(
            key="api_key",
            label="YouTube Data API Key (optional for search)",
            secret=True,
            required=False,
            env_var="YOUTUBE_API_KEY",
            placeholder="AIza...",
        ),
    ]

    async def video_info(self, url: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"})
                resp.raise_for_status()
                d = resp.json()
                return f"Title: {d.get('title')}\nAuthor: {d.get('author_name')}\nChannel: {d.get('author_url')}"
        except Exception as e:
            return f"YouTube info error: {e}"

    async def search(self, query: str, max_results: int = 5) -> str:
        key = self.get_setting("api_key")
        if not key:
            return "YouTube search requires YOUTUBE_API_KEY. Use conn_youtube_video_info for direct video URLs."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://www.googleapis.com/youtube/v3/search",
                    params={
                        "part": "snippet",
                        "type": "video",
                        "maxResults": max(1, min(max_results, 15)),
                        "q": query,
                        "key": key,
                    },
                )
                resp.raise_for_status()
                items = resp.json().get("items") or []
                lines = []
                for it in items:
                    vid = it.get("id", {}).get("videoId", "")
                    sn = it.get("snippet", {})
                    lines.append(f"- {sn.get('title')} ({sn.get('channelTitle')})\n  https://youtu.be/{vid}")
                return "\n".join(lines) or "No videos found."
        except Exception as e:
            return f"YouTube search error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "video_info",
                "Get metadata (title, channel) for a YouTube video URL.",
                {
                    "type": "object",
                    "properties": {"url": {"type": "string", "description": "YouTube URL"}},
                    "required": ["url"],
                },
                self.video_info,
            ),
            ConnectorActionTool(
                self.slug,
                "search",
                "Search YouTube videos (requires YouTube Data API key).",
                {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer", "default": 5},
                    },
                    "required": ["query"],
                },
                self.search,
            ),
        ]
