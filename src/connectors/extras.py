"""Additional 10 connectors (total 30 built-in!):
Zero-key: Currency (Frankfurter), Dictionary, Crypto (CoinGecko), Reddit
API-backed: GitLab, Jira, Trello, Airtable, Supabase, Spotify
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField


class CurrencyConnector(BaseConnector):
    slug = "currency"
    name = "Currency Exchange"
    category = "information"
    description = "Live currency conversion (USD, INR, BDT, EUR, GBP, etc.) via Frankfurter API. No API key needed."
    icon = "💱"
    auth_type = "none"
    fields = []

    async def convert(self, amount: float = 1.0, from_currency: str = "USD", to_currency: str = "INR") -> str:
        src = from_currency.upper().strip()
        dst = to_currency.upper().strip()
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(
                    "https://api.frankfurter.app/latest",
                    params={"amount": amount, "from": src, "to": dst},
                )
                resp.raise_for_status()
                data = resp.json()
                rate = (data.get("rates") or {}).get(dst)
                if rate is None:
                    return f"Currency pair not supported: {src} -> {dst}"
                return f"{amount} {src} = {rate} {dst} (date: {data.get('date')})"
        except Exception as e:
            return f"Currency error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "convert",
                "Convert an amount between two currencies (e.g. USD to INR).",
                {
                    "type": "object",
                    "properties": {
                        "amount": {"type": "number", "default": 1.0},
                        "from_currency": {"type": "string", "default": "USD"},
                        "to_currency": {"type": "string", "default": "INR"},
                    },
                },
                self.convert,
            )
        ]


class DictionaryConnector(BaseConnector):
    slug = "dictionary"
    name = "Dictionary"
    category = "information"
    description = "Word definitions, phonetics, and examples via Free Dictionary API. No API key needed."
    icon = "📖"
    auth_type = "none"
    fields = []

    async def define(self, word: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{word.strip()}")
                resp.raise_for_status()
                entry = (resp.json() or [{}])[0]
                phonetic = entry.get("phonetic") or ""
                lines = [f"{entry.get('word', word)} {phonetic}".strip()]
                for meaning in (entry.get("meanings") or [])[:3]:
                    pos = meaning.get("partOfSpeech", "")
                    defs = meaning.get("definitions") or []
                    if defs:
                        lines.append(f"- ({pos}) {defs[0].get('definition', '')}")
                return "\n".join(lines)
        except Exception as e:
            return f"Dictionary error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "define",
                "Look up the definition and pronunciation of an English word.",
                {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]},
                self.define,
            )
        ]


class CryptoConnector(BaseConnector):
    slug = "crypto"
    name = "Crypto Prices (CoinGecko)"
    category = "information"
    description = "Live cryptocurrency prices in USD/INR via public CoinGecko API. No API key needed."
    icon = "🪙"
    auth_type = "none"
    fields = []

    async def price(self, ids: str = "bitcoin,ethereum,solana", vs_currencies: str = "usd,inr") -> str:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(
                    "https://api.coingecko.com/api/v3/simple/price",
                    params={"ids": ids.lower(), "vs_currencies": vs_currencies.lower()},
                )
                resp.raise_for_status()
                data = resp.json()
                if not data:
                    return f"No price data for: {ids}"
                lines = []
                for coin, prices in data.items():
                    formatted = ", ".join(f"{cur.upper()} {val:,.2f}" for cur, val in prices.items())
                    lines.append(f"- {coin.title()}: {formatted}")
                return "\n".join(lines)
        except Exception as e:
            return f"Crypto price error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "price",
                "Get live crypto prices (e.g. bitcoin, ethereum, solana) in USD/INR.",
                {
                    "type": "object",
                    "properties": {
                        "ids": {"type": "string", "default": "bitcoin,ethereum,solana"},
                        "vs_currencies": {"type": "string", "default": "usd,inr"},
                    },
                },
                self.price,
            )
        ]


class RedditConnector(BaseConnector):
    slug = "reddit"
    name = "Reddit"
    category = "information"
    description = "Read top posts from any public subreddit. No API key needed."
    icon = "👽"
    auth_type = "none"
    fields = [
        ConnectorField("default_subreddit", "Default Subreddit", required=False, default="LocalLLaMA"),
    ]

    async def top(self, subreddit: str = "", limit: int = 6) -> str:
        sub = (subreddit or self.get_setting("default_subreddit", "LocalLLaMA")).strip().lstrip("r/")
        try:
            async with httpx.AsyncClient(
                timeout=12.0,
                headers={"User-Agent": "SayanoxAgent/0.4"},
                follow_redirects=True,
            ) as client:
                resp = await client.get(f"https://www.reddit.com/r/{sub}/hot.json", params={"limit": max(1, min(limit, 15))})
                resp.raise_for_status()
                children = resp.json().get("data", {}).get("children") or []
                lines = []
                for ch in children[:limit]:
                    d = ch.get("data") or {}
                    lines.append(f"- {d.get('title')} (↑ {d.get('score', 0)})\n  https://reddit.com{d.get('permalink', '')}")
                return "\n".join(lines) or f"No posts found in r/{sub}"
        except Exception as e:
            return f"Reddit error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "top",
                "Read top/hot posts from a public subreddit.",
                {"type": "object", "properties": {"subreddit": {"type": "string"}, "limit": {"type": "integer", "default": 6}}},
                self.top,
            )
        ]


class GitLabConnector(BaseConnector):
    slug = "gitlab"
    name = "GitLab"
    category = "developer"
    description = "List GitLab projects and issues via GitLab REST API."
    icon = "🦊"
    auth_type = "token"
    fields = [
        ConnectorField("token", "Personal Access Token", secret=True, required=True, env_var="GITLAB_TOKEN"),
        ConnectorField("base_url", "GitLab URL", required=False, default="https://gitlab.com"),
    ]

    async def list_projects(self, limit: int = 10) -> str:
        base = self.get_setting("base_url", "https://gitlab.com").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{base}/api/v4/projects",
                    headers={"PRIVATE-TOKEN": self.get_setting("token")},
                    params={"membership": "true", "per_page": limit},
                )
                resp.raise_for_status()
                return "\n".join(f"- {p['path_with_namespace']} (★ {p.get('star_count', 0)})" for p in resp.json()) or "No GitLab projects."
        except Exception as e:
            return f"GitLab error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_projects",
                "List GitLab projects accessible with your token.",
                {"type": "object", "properties": {"limit": {"type": "integer", "default": 10}}},
                self.list_projects,
            )
        ]


class JiraConnector(BaseConnector):
    slug = "jira"
    name = "Jira Cloud"
    category = "productivity"
    description = "Search and create issues on Atlassian Jira Cloud."
    icon = "🗂️"
    auth_type = "basic"
    fields = [
        ConnectorField("domain", "Jira Domain (e.g. org.atlassian.net)", required=True, env_var="JIRA_DOMAIN"),
        ConnectorField("email", "Email", required=True, env_var="JIRA_EMAIL"),
        ConnectorField("api_token", "API Token", secret=True, required=True, env_var="JIRA_API_TOKEN"),
    ]

    async def search_issues(self, jql: str = "ORDER BY updated DESC", max_results: int = 10) -> str:
        domain = self.get_setting("domain").rstrip("/")
        auth = (self.get_setting("email"), self.get_setting("api_token"))
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://{domain}/rest/api/3/search",
                    auth=auth,
                    params={"jql": jql, "maxResults": max_results},
                )
                resp.raise_for_status()
                issues = resp.json().get("issues") or []
                return "\n".join(
                    f"- {i['key']} [{i['fields']['status']['name']}] {i['fields']['summary']}"
                    for i in issues
                ) or "No Jira issues found."
        except Exception as e:
            return f"Jira error: {e}"

    async def create_issue(self, project_key: str, summary: str, issue_type: str = "Task") -> str:
        domain = self.get_setting("domain").rstrip("/")
        auth = (self.get_setting("email"), self.get_setting("api_token"))
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://{domain}/rest/api/3/issue",
                    auth=auth,
                    json={"fields": {"project": {"key": project_key}, "summary": summary, "issuetype": {"name": issue_type}}},
                )
                resp.raise_for_status()
                return f"Created Jira issue: {resp.json().get('key')}"
        except Exception as e:
            return f"Jira create error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(self.slug, "search", "Search Jira issues with JQL.", {"type": "object", "properties": {"jql": {"type": "string"}}}, self.search_issues),
            ConnectorActionTool(
                self.slug,
                "create_issue",
                "Create a Jira issue.",
                {"type": "object", "properties": {"project_key": {"type": "string"}, "summary": {"type": "string"}, "issue_type": {"type": "string", "default": "Task"}}, "required": ["project_key", "summary"]},
                self.create_issue,
            ),
        ]


class TrelloConnector(BaseConnector):
    slug = "trello"
    name = "Trello"
    category = "productivity"
    description = "List boards and create cards on Trello."
    icon = "📋"
    auth_type = "api_key"
    fields = [
        ConnectorField("api_key", "Trello API Key", secret=True, required=True, env_var="TRELLO_API_KEY"),
        ConnectorField("token", "Trello Token", secret=True, required=True, env_var="TRELLO_TOKEN"),
    ]

    async def list_boards(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.trello.com/1/members/me/boards",
                    params={"key": self.get_setting("api_key"), "token": self.get_setting("token"), "fields": "name,url"},
                )
                resp.raise_for_status()
                return "\n".join(f"- {b['name']} [{b['id']}]" for b in resp.json()) or "No Trello boards."
        except Exception as e:
            return f"Trello error: {e}"

    async def create_card(self, list_id: str, name: str, desc: str = "") -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.trello.com/1/cards",
                    params={"key": self.get_setting("api_key"), "token": self.get_setting("token"), "idList": list_id, "name": name, "desc": desc},
                )
                resp.raise_for_status()
                return f"Created Trello card: {resp.json().get('shortUrl', name)}"
        except Exception as e:
            return f"Trello create error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(self.slug, "list_boards", "List Trello boards.", {"type": "object", "properties": {}}, self.list_boards),
            ConnectorActionTool(
                self.slug,
                "create_card",
                "Create a card inside a Trello list.",
                {"type": "object", "properties": {"list_id": {"type": "string"}, "name": {"type": "string"}, "desc": {"type": "string"}}, "required": ["list_id", "name"]},
                self.create_card,
            ),
        ]


class AirtableConnector(BaseConnector):
    slug = "airtable"
    name = "Airtable"
    category = "productivity"
    description = "Query and append records inside Airtable bases."
    icon = "🧮"
    auth_type = "token"
    fields = [
        ConnectorField("api_key", "Personal Access Token", secret=True, required=True, env_var="AIRTABLE_API_KEY"),
        ConnectorField("base_id", "Base ID (app...)", required=True, env_var="AIRTABLE_BASE_ID"),
    ]

    async def list_records(self, table_name: str, max_records: int = 10) -> str:
        base = self.get_setting("base_id")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://api.airtable.com/v0/{base}/{table_name}",
                    headers={"Authorization": f"Bearer {self.get_setting('api_key')}"},
                    params={"maxRecords": max_records},
                )
                resp.raise_for_status()
                records = resp.json().get("records") or []
                return "\n".join(f"- [{r['id']}] {json.dumps(r.get('fields', {}), ensure_ascii=False)}" for r in records) or "No records."
        except Exception as e:
            return f"Airtable error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_records",
                "List records from an Airtable table.",
                {"type": "object", "properties": {"table_name": {"type": "string"}, "max_records": {"type": "integer", "default": 10}}, "required": ["table_name"]},
                self.list_records,
            )
        ]


class SupabaseConnector(BaseConnector):
    slug = "supabase"
    name = "Supabase"
    category = "developer"
    description = "Query rows from Supabase tables via PostgREST API."
    icon = "⚡"
    auth_type = "api_key"
    fields = [
        ConnectorField("url", "Supabase Project URL", required=True, env_var="SUPABASE_URL"),
        ConnectorField("api_key", "Anon / Service API Key", secret=True, required=True, env_var="SUPABASE_KEY"),
    ]

    async def select(self, table: str, limit: int = 10) -> str:
        url = self.get_setting("url").rstrip("/")
        key = self.get_setting("api_key")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{url}/rest/v1/{table}",
                    headers={"apikey": key, "Authorization": f"Bearer {key}"},
                    params={"limit": limit},
                )
                resp.raise_for_status()
                return json.dumps(resp.json(), indent=2, ensure_ascii=False)[:4000]
        except Exception as e:
            return f"Supabase error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "select",
                "Fetch rows from a Supabase table.",
                {"type": "object", "properties": {"table": {"type": "string"}, "limit": {"type": "integer", "default": 10}}, "required": ["table"]},
                self.select,
            )
        ]


class SpotifyConnector(BaseConnector):
    slug = "spotify"
    name = "Spotify"
    category = "information"
    description = "Check currently playing track and search songs via Spotify Web API."
    icon = "🎵"
    auth_type = "oauth_token"
    fields = [
        ConnectorField("access_token", "Spotify OAuth Token", secret=True, required=True, env_var="SPOTIFY_ACCESS_TOKEN"),
    ]

    async def now_playing(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(
                    "https://api.spotify.com/v1/me/player/currently-playing",
                    headers={"Authorization": f"Bearer {self.get_setting('access_token')}"},
                )
                if resp.status_code == 204:
                    return "Nothing is currently playing on Spotify."
                resp.raise_for_status()
                item = resp.json().get("item") or {}
                artists = ", ".join(a.get("name", "") for a in item.get("artists") or [])
                return f"Now playing: {item.get('name', 'Unknown')} — {artists}"
        except Exception as e:
            return f"Spotify error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "now_playing",
                "Get the currently playing Spotify track.",
                {"type": "object", "properties": {}},
                self.now_playing,
            )
        ]
