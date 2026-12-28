"""Additional 10 connectors for Sayanox Agent v0.5.0 (total: 40 built-in!).

Zero-key: ip_info, hackernews, github_public, quotes
API-backed: cloudflare, netlify, huggingface, twilio, resend, dropbox
"""

from __future__ import annotations

import random
from typing import Any, Dict, List

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField

_FALLBACK_QUOTES = [
    ("Simplicity is the soul of efficiency.", "Austin Freeman"),
    ("ছোট ছোট পদক্ষেপেই বড় স্বপ্ন পূরণ হয়।", "Sayanox"),
    ("Local-first software keeps you in control of your mind and data.", "Sayanox"),
    ("Talk is cheap. Show me the code.", "Linus Torvalds"),
]


class IPInfoConnector(BaseConnector):
    slug = "ip_info"
    name = "IP & Network Info"
    category = "information"
    description = "Lookup geolocation, ISP, country, and timezone for any public IP address. No API key needed."
    icon = "🌍"
    auth_type = "none"
    fields = []

    async def lookup(self, ip: str = "") -> str:
        target = ip.strip()
        url = f"https://ipapi.co/{target}/json/" if target else "https://ipapi.co/json/"
        try:
            async with httpx.AsyncClient(timeout=12.0, headers={"User-Agent": "SayanoxAgent/0.5"}) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                d = resp.json()
                return (
                    f"IP: {d.get('ip')}\n"
                    f"Location: {d.get('city')}, {d.get('region')}, {d.get('country_name')}\n"
                    f"Timezone: {d.get('timezone')}\n"
                    f"ISP/Org: {d.get('org')}"
                )
        except Exception as e:
            return f"IP lookup error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "lookup",
                "Look up city, country, timezone, and ISP for an IP address (blank = current public IP).",
                {"type": "object", "properties": {"ip": {"type": "string", "default": ""}}},
                self.lookup,
            )
        ]


class HackerNewsConnector(BaseConnector):
    slug = "hackernews"
    name = "Hacker News"
    category = "information"
    description = "Read live top/best stories from Hacker News Firebase API. No API key needed."
    icon = "🟧"
    auth_type = "none"
    fields = []

    async def top_stories(self, limit: int = 8) -> str:
        count = max(1, min(limit, 15))
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get("https://hacker-news.firebaseio.com/v0/topstories.json")
                resp.raise_for_status()
                ids = (resp.json() or [])[:count]
                lines: List[str] = []
                for sid in ids:
                    ir = await client.get(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json")
                    if ir.status_code == 200:
                        item = ir.json() or {}
                        title = item.get("title", "")
                        link = item.get("url") or f"https://news.ycombinator.com/item?id={sid}"
                        score = item.get("score", 0)
                        lines.append(f"- {title} (▲ {score})\n  {link}")
                return "\n".join(lines) or "No Hacker News stories found."
        except Exception as e:
            return f"Hacker News error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "top",
                "Fetch current top stories from Hacker News.",
                {"type": "object", "properties": {"limit": {"type": "integer", "default": 8}}},
                self.top_stories,
            )
        ]


class GitHubPublicConnector(BaseConnector):
    slug = "github_public"
    name = "GitHub Public Search"
    category = "developer"
    description = "Search public GitHub repositories and read repo stats with no API token required."
    icon = "🔎"
    auth_type = "none"
    fields = []

    async def search_repos(self, query: str, limit: int = 6) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=12.0,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "SayanoxAgent/0.5"},
            ) as client:
                resp = await client.get(
                    "https://api.github.com/search/repositories",
                    params={"q": query, "sort": "stars", "per_page": max(1, min(limit, 15))},
                )
                resp.raise_for_status()
                items = resp.json().get("items") or []
                return "\n".join(
                    f"- {r['full_name']} (★ {r.get('stargazers_count', 0)}) — {r.get('description') or ''}\n  {r.get('html_url')}"
                    for r in items
                ) or f"No repositories matched '{query}'."
        except Exception as e:
            return f"GitHub search error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "search",
                "Search public GitHub repositories by keyword (no token needed).",
                {
                    "type": "object",
                    "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 6}},
                    "required": ["query"],
                },
                self.search_repos,
            )
        ]


class QuotesConnector(BaseConnector):
    slug = "quotes"
    name = "Daily Quotes"
    category = "information"
    description = "Get inspiring quotes online (with offline Bengali/English fallback). No API key needed."
    icon = "💭"
    auth_type = "none"
    fields = []

    async def random_quote(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get("https://dummyjson.com/quotes/random")
                resp.raise_for_status()
                d = resp.json()
                return f"“{d.get('quote')}” — {d.get('author')}"
        except Exception:
            quote, author = random.choice(_FALLBACK_QUOTES)
            return f"“{quote}” — {author}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "random",
                "Return an inspiring daily quote.",
                {"type": "object", "properties": {}},
                self.random_quote,
            )
        ]


class CloudflareConnector(BaseConnector):
    slug = "cloudflare"
    name = "Cloudflare"
    category = "developer"
    description = "List Cloudflare zones and DNS records via Cloudflare REST API."
    icon = "☁️"
    auth_type = "token"
    fields = [
        ConnectorField("api_token", "Cloudflare API Token", secret=True, required=True, env_var="CLOUDFLARE_API_TOKEN"),
    ]

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.get_setting('api_token')}", "Content-Type": "application/json"}

    async def list_zones(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get("https://api.cloudflare.com/client/v4/zones", headers=self._headers())
                resp.raise_for_status()
                zones = resp.json().get("result") or []
                return "\n".join(f"- {z['name']} [{z['status']}] ({z['id']})" for z in zones) or "No Cloudflare zones found."
        except Exception as e:
            return f"Cloudflare error: {e}"

    async def list_dns(self, zone_id: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records", headers=self._headers())
                resp.raise_for_status()
                recs = resp.json().get("result") or []
                return "\n".join(f"- {r['type']} {r['name']} -> {r['content']}" for r in recs[:25]) or "No DNS records."
        except Exception as e:
            return f"Cloudflare DNS error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(self.slug, "list_zones", "List Cloudflare DNS zones.", {"type": "object", "properties": {}}, self.list_zones),
            ConnectorActionTool(
                self.slug,
                "list_dns",
                "List DNS records in a Cloudflare zone.",
                {"type": "object", "properties": {"zone_id": {"type": "string"}}, "required": ["zone_id"]},
                self.list_dns,
            ),
        ]


class NetlifyConnector(BaseConnector):
    slug = "netlify"
    name = "Netlify"
    category = "developer"
    description = "List Netlify sites and latest deploy statuses."
    icon = "💠"
    auth_type = "token"
    fields = [
        ConnectorField("token", "Netlify Personal Access Token", secret=True, required=True, env_var="NETLIFY_TOKEN"),
    ]

    async def list_sites(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.netlify.com/api/v1/sites",
                    headers={"Authorization": f"Bearer {self.get_setting('token')}"},
                )
                resp.raise_for_status()
                sites = resp.json()
                return "\n".join(f"- {s.get('name')} ({s.get('ssl_url') or s.get('url')})" for s in sites[:20]) or "No Netlify sites."
        except Exception as e:
            return f"Netlify error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(self.slug, "list_sites", "List Netlify sites.", {"type": "object", "properties": {}}, self.list_sites)
        ]


class HuggingFaceConnector(BaseConnector):
    slug = "huggingface"
    name = "Hugging Face Hub"
    category = "developer"
    description = "Search open-weight AI models (GGUF/Ollama/Whisper) on Hugging Face Hub."
    icon = "🤗"
    auth_type = "token"
    fields = [
        ConnectorField("token", "HF Access Token (optional for public search)", secret=True, required=False, env_var="HF_TOKEN"),
    ]

    async def search_models(self, query: str, limit: int = 8) -> str:
        headers = {}
        if self.get_setting("token"):
            headers["Authorization"] = f"Bearer {self.get_setting('token')}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://huggingface.co/api/models",
                    headers=headers,
                    params={"search": query, "sort": "downloads", "direction": -1, "limit": max(1, min(limit, 20))},
                )
                resp.raise_for_status()
                models = resp.json() or []
                return "\n".join(
                    f"- {m.get('id')} (⬇ {m.get('downloads', 0):,})" for m in models
                ) or f"No HF models found for '{query}'."
        except Exception as e:
            return f"Hugging Face error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "search_models",
                "Search open-weight models on Hugging Face Hub.",
                {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 8}}, "required": ["query"]},
                self.search_models,
            )
        ]


class TwilioConnector(BaseConnector):
    slug = "twilio"
    name = "Twilio SMS"
    category = "communication"
    description = "Send SMS messages via Twilio REST API (requires confirmation in confirm mode)."
    icon = "📨"
    auth_type = "basic"
    fields = [
        ConnectorField("account_sid", "Account SID", required=True, env_var="TWILIO_ACCOUNT_SID"),
        ConnectorField("auth_token", "Auth Token", secret=True, required=True, env_var="TWILIO_AUTH_TOKEN"),
        ConnectorField("from_number", "From Phone Number", required=True, env_var="TWILIO_FROM_NUMBER", placeholder="+1..."),
    ]

    async def send_sms(self, to: str, body: str) -> str:
        sid = self.get_setting("account_sid")
        auth = (sid, self.get_setting("auth_token"))
        from_num = self.get_setting("from_number")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                    auth=auth,
                    data={"From": from_num, "To": to, "Body": body},
                )
                resp.raise_for_status()
                return f"SMS queued to {to} (sid: {resp.json().get('sid')})."
        except Exception as e:
            return f"Twilio SMS error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send_sms",
                "Send an SMS message via Twilio. Always confirm recipient with the user first.",
                {"type": "object", "properties": {"to": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "body"]},
                self.send_sms,
            )
        ]


class ResendConnector(BaseConnector):
    slug = "resend"
    name = "Resend Email"
    category = "communication"
    description = "Send transactional emails cleanly via Resend API."
    icon = "✉️"
    auth_type = "api_key"
    fields = [
        ConnectorField("api_key", "Resend API Key", secret=True, required=True, env_var="RESEND_API_KEY", placeholder="re_..."),
        ConnectorField("from_email", "Verified Sender Email", required=True, env_var="RESEND_FROM_EMAIL", placeholder="Sayanox <noreply@yourdomain.com>"),
    ]

    async def send_email(self, to: str, subject: str, html_body: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {self.get_setting('api_key')}", "Content-Type": "application/json"},
                    json={"from": self.get_setting("from_email"), "to": [to], "subject": subject, "html": html_body},
                )
                resp.raise_for_status()
                return f"Email sent via Resend to {to} (id: {resp.json().get('id')})."
        except Exception as e:
            return f"Resend error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send_email",
                "Send an email via Resend API. Confirm with user before sending.",
                {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "html_body": {"type": "string"}}, "required": ["to", "subject", "html_body"]},
                self.send_email,
            )
        ]


class DropboxConnector(BaseConnector):
    slug = "dropbox"
    name = "Dropbox"
    category = "productivity"
    description = "List and search files in your Dropbox via Dropbox API v2."
    icon = "📦"
    auth_type = "oauth_token"
    fields = [
        ConnectorField("access_token", "Dropbox Access Token", secret=True, required=True, env_var="DROPBOX_ACCESS_TOKEN"),
    ]

    async def list_folder(self, path: str = "") -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.dropboxapi.com/2/files/list_folder",
                    headers={"Authorization": f"Bearer {self.get_setting('access_token')}", "Content-Type": "application/json"},
                    json={"path": path, "limit": 25},
                )
                resp.raise_for_status()
                entries = resp.json().get("entries") or []
                return "\n".join(f"- [{e.get('.tag')}] {e.get('path_display')}" for e in entries) or "Folder is empty."
        except Exception as e:
            return f"Dropbox error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_folder",
                "List files in a Dropbox folder (blank = root).",
                {"type": "object", "properties": {"path": {"type": "string", "default": ""}}},
                self.list_folder,
            )
        ]
