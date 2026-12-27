"""Developer, DevOps & Automation connectors: GitHub, Vercel, Docker, Home Assistant, n8n, Webhook."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField


class GitHubConnector(BaseConnector):
    slug = "github"
    name = "GitHub"
    category = "developer"
    description = "Browse repos, issues, pull requests, and create issues via GitHub REST API."
    icon = "🐙"
    auth_type = "token"
    fields = [
        ConnectorField("token", "Personal Access Token", secret=True, required=True, env_var="GITHUB_TOKEN", placeholder="ghp_..."),
        ConnectorField("default_repo", "Default Repo (owner/repo)", required=False, env_var="GITHUB_REPO", placeholder="sayan9168/sayanox-agent"),
    ]

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.get_setting('token')}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "SayanoxAgent/0.2",
        }

    async def list_repos(self, limit: int = 10) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.github.com/user/repos",
                    headers=self._headers(),
                    params={"sort": "updated", "per_page": max(1, min(limit, 30))},
                )
                resp.raise_for_status()
                repos = resp.json()
                return "\n".join(f"- {r['full_name']} (★ {r.get('stargazers_count', 0)}) – {r.get('description') or ''}" for r in repos) or "No repos found."
        except Exception as e:
            return f"GitHub error: {e}"

    async def list_issues(self, repo: str = "", state: str = "open") -> str:
        target = repo.strip() or self.get_setting("default_repo")
        if not target:
            return "Error: repo (owner/repo) is required."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://api.github.com/repos/{target}/issues",
                    headers=self._headers(),
                    params={"state": state, "per_page": 15},
                )
                resp.raise_for_status()
                items = [i for i in resp.json() if "pull_request" not in i]
                return "\n".join(f"- #{i['number']} [{i['state']}] {i['title']}" for i in items) or f"No {state} issues in {target}."
        except Exception as e:
            return f"GitHub issues error: {e}"

    async def create_issue(self, title: str, body: str = "", repo: str = "") -> str:
        target = repo.strip() or self.get_setting("default_repo")
        if not target:
            return "Error: repo (owner/repo) is required."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://api.github.com/repos/{target}/issues",
                    headers=self._headers(),
                    json={"title": title, "body": body},
                )
                resp.raise_for_status()
                data = resp.json()
                return f"Created issue #{data['number']}: {data['html_url']}"
        except Exception as e:
            return f"GitHub create issue error: {e}"

    async def list_prs(self, repo: str = "", state: str = "open") -> str:
        target = repo.strip() or self.get_setting("default_repo")
        if not target:
            return "Error: repo (owner/repo) is required."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://api.github.com/repos/{target}/pulls",
                    headers=self._headers(),
                    params={"state": state, "per_page": 15},
                )
                resp.raise_for_status()
                return "\n".join(f"- #{p['number']} [{p['state']}] {p['title']} ({p['html_url']})" for p in resp.json()) or f"No {state} PRs in {target}."
        except Exception as e:
            return f"GitHub PRs error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_repos",
                "List recently updated GitHub repositories.",
                {"type": "object", "properties": {"limit": {"type": "integer", "default": 10}}},
                self.list_repos,
            ),
            ConnectorActionTool(
                self.slug,
                "list_issues",
                "List issues in a GitHub repository.",
                {"type": "object", "properties": {"repo": {"type": "string"}, "state": {"type": "string", "default": "open"}}},
                self.list_issues,
            ),
            ConnectorActionTool(
                self.slug,
                "create_issue",
                "Create a new GitHub issue.",
                {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "body": {"type": "string"}, "repo": {"type": "string"}},
                    "required": ["title"],
                },
                self.create_issue,
            ),
            ConnectorActionTool(
                self.slug,
                "list_prs",
                "List pull requests in a GitHub repository.",
                {"type": "object", "properties": {"repo": {"type": "string"}, "state": {"type": "string", "default": "open"}}},
                self.list_prs,
            ),
        ]

    async def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            return await super().test_connection()
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get("https://api.github.com/user", headers=self._headers())
                resp.raise_for_status()
                return {"ok": True, "message": f"Authenticated as @{resp.json().get('login')}"}
        except Exception as e:
            return {"ok": False, "message": str(e)}


class VercelConnector(BaseConnector):
    slug = "vercel"
    name = "Vercel"
    category = "developer"
    description = "List Vercel projects and check deployment statuses."
    icon = "▲"
    auth_type = "token"
    fields = [
        ConnectorField("token", "Vercel API Token", secret=True, required=True, env_var="VERCEL_TOKEN"),
        ConnectorField("team_id", "Team ID (optional)", required=False, env_var="VERCEL_TEAM_ID"),
    ]

    async def list_projects(self) -> str:
        token = self.get_setting("token")
        params: Dict[str, Any] = {"limit": 20}
        if self.get_setting("team_id"):
            params["teamId"] = self.get_setting("team_id")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.vercel.com/v9/projects",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                resp.raise_for_status()
                projects = resp.json().get("projects") or []
                return "\n".join(f"- {p.get('name')} ({p.get('framework') or 'static'})" for p in projects) or "No Vercel projects found."
        except Exception as e:
            return f"Vercel error: {e}"

    async def list_deployments(self, project_id: str = "", limit: int = 10) -> str:
        token = self.get_setting("token")
        params: Dict[str, Any] = {"limit": limit}
        if project_id:
            params["projectId"] = project_id
        if self.get_setting("team_id"):
            params["teamId"] = self.get_setting("team_id")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.vercel.com/v6/deployments",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                resp.raise_for_status()
                deps = resp.json().get("deployments") or []
                return "\n".join(f"- {d.get('name')} [{d.get('state')}] https://{d.get('url')}" for d in deps) or "No deployments found."
        except Exception as e:
            return f"Vercel deployments error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_projects",
                "List Vercel projects.",
                {"type": "object", "properties": {}},
                self.list_projects,
            ),
            ConnectorActionTool(
                self.slug,
                "list_deployments",
                "List recent Vercel deployments.",
                {"type": "object", "properties": {"project_id": {"type": "string"}, "limit": {"type": "integer", "default": 10}}},
                self.list_deployments,
            ),
        ]


class DockerConnector(BaseConnector):
    slug = "docker"
    name = "Docker Engine"
    category = "developer"
    description = "Inspect containers and images via a local Docker Engine HTTP endpoint."
    icon = "🐳"
    auth_type = "none"
    fields = [
        ConnectorField("base_url", "Docker API URL", required=True, default="http://127.0.0.1:2375", env_var="DOCKER_HOST_URL"),
    ]

    async def list_containers(self, all_containers: bool = True) -> str:
        url = self.get_setting("base_url", "http://127.0.0.1:2375").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{url}/containers/json", params={"all": 1 if all_containers else 0})
                resp.raise_for_status()
                items = resp.json()
                return "\n".join(
                    f"- {(c.get('Names') or ['?'])[0].lstrip('/')} [{c.get('State')}] {c.get('Image')}"
                    for c in items
                ) or "No containers found."
        except Exception as e:
            return f"Docker API error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_containers",
                "List Docker containers and their states.",
                {"type": "object", "properties": {"all_containers": {"type": "boolean", "default": True}}},
                self.list_containers,
            )
        ]


class HomeAssistantConnector(BaseConnector):
    slug = "home_assistant"
    name = "Home Assistant"
    category = "automation"
    description = "Read smart-home sensor states and trigger services on your local Home Assistant."
    icon = "🏠"
    auth_type = "token"
    fields = [
        ConnectorField("url", "Home Assistant URL", required=True, env_var="HA_URL", placeholder="http://homeassistant.local:8123"),
        ConnectorField("token", "Long-Lived Access Token", secret=True, required=True, env_var="HA_TOKEN"),
    ]

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.get_setting('token')}", "Content-Type": "application/json"}

    async def get_state(self, entity_id: str) -> str:
        base = self.get_setting("url").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{base}/api/states/{entity_id}", headers=self._headers())
                resp.raise_for_status()
                d = resp.json()
                return f"{entity_id}: {d.get('state')} (updated {d.get('last_updated')})"
        except Exception as e:
            return f"Home Assistant error: {e}"

    async def call_service(self, domain: str, service: str, entity_id: str) -> str:
        base = self.get_setting("url").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{base}/api/services/{domain}/{service}",
                    headers=self._headers(),
                    json={"entity_id": entity_id},
                )
                resp.raise_for_status()
                return f"Called {domain}.{service} on {entity_id}."
        except Exception as e:
            return f"Home Assistant service error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "get_state",
                "Read state of a Home Assistant entity (e.g. sensor.temperature).",
                {"type": "object", "properties": {"entity_id": {"type": "string"}}, "required": ["entity_id"]},
                self.get_state,
            ),
            ConnectorActionTool(
                self.slug,
                "call_service",
                "Call a Home Assistant service (e.g. light.turn_on).",
                {
                    "type": "object",
                    "properties": {"domain": {"type": "string"}, "service": {"type": "string"}, "entity_id": {"type": "string"}},
                    "required": ["domain", "service", "entity_id"],
                },
                self.call_service,
            ),
        ]


class N8NConnector(BaseConnector):
    slug = "n8n"
    name = "n8n Workflows"
    category = "automation"
    description = "Trigger local or cloud n8n automations via webhook or REST API."
    icon = "⚡"
    auth_type = "webhook"
    fields = [
        ConnectorField("webhook_url", "Webhook URL", required=True, env_var="N8N_WEBHOOK_URL", placeholder="http://localhost:5678/webhook/..."),
        ConnectorField("api_key", "API Key (optional)", secret=True, required=False, env_var="N8N_API_KEY"),
    ]

    async def trigger(self, payload_json: str = "{}") -> str:
        url = self.get_setting("webhook_url")
        headers = {}
        if self.get_setting("api_key"):
            headers["X-N8N-API-KEY"] = self.get_setting("api_key")
        try:
            body = json.loads(payload_json) if payload_json else {}
        except json.JSONDecodeError:
            body = {"text": payload_json}
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, json=body, headers=headers)
                resp.raise_for_status()
                return f"n8n triggered ({resp.status_code}): {resp.text[:500]}"
        except Exception as e:
            return f"n8n trigger error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "trigger",
                "Trigger an n8n webhook workflow with JSON payload.",
                {"type": "object", "properties": {"payload_json": {"type": "string", "default": "{}"}}},
                self.trigger,
            )
        ]


class WebhookConnector(BaseConnector):
    slug = "webhook"
    name = "Custom Webhook / REST"
    category = "automation"
    description = "Send authenticated HTTP GET/POST JSON calls to any custom automation endpoint."
    icon = "🪝"
    auth_type = "webhook"
    fields = [
        ConnectorField("url", "Webhook Endpoint URL", required=True, env_var="CUSTOM_WEBHOOK_URL"),
        ConnectorField("auth_header", "Authorization Header (optional)", secret=True, required=False, env_var="CUSTOM_WEBHOOK_AUTH"),
    ]

    async def send(self, payload_json: str = "{}", method: str = "POST") -> str:
        url = self.get_setting("url")
        headers = {"Content-Type": "application/json"}
        if self.get_setting("auth_header"):
            headers["Authorization"] = self.get_setting("auth_header")
        try:
            payload = json.loads(payload_json) if payload_json else {}
        except json.JSONDecodeError:
            payload = {"message": payload_json}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if method.upper() == "GET":
                    resp = await client.get(url, headers=headers, params=payload if isinstance(payload, dict) else None)
                else:
                    resp = await client.request(method.upper(), url, headers=headers, json=payload)
                resp.raise_for_status()
                return f"Webhook {method.upper()} {resp.status_code}: {resp.text[:500]}"
        except Exception as e:
            return f"Webhook error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send",
                "Send a GET or POST request to the configured custom webhook URL.",
                {
                    "type": "object",
                    "properties": {
                        "payload_json": {"type": "string", "default": "{}"},
                        "method": {"type": "string", "default": "POST"},
                    },
                },
                self.send,
            )
        ]
