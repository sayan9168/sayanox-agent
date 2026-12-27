"""Productivity & workspace connectors: Notion, Google Calendar, Google Drive, Linear, Todoist."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField


class NotionConnector(BaseConnector):
    slug = "notion"
    name = "Notion"
    category = "productivity"
    description = "Search Notion pages/databases and append notes via Notion API."
    icon = "📝"
    auth_type = "token"
    fields = [
        ConnectorField("api_key", "Integration Token", secret=True, required=True, env_var="NOTION_API_KEY", placeholder="ntn_..."),
        ConnectorField("default_parent_id", "Default Parent Page ID (optional)", required=False, env_var="NOTION_PARENT_ID"),
    ]

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.get_setting('api_key')}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        }

    async def search(self, query: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.notion.com/v1/search",
                    headers=self._headers(),
                    json={"query": query, "page_size": 10},
                )
                resp.raise_for_status()
                results = resp.json().get("results") or []
                lines = []
                for item in results:
                    title = item.get("id", "")
                    props = item.get("properties") or {}
                    for prop in props.values():
                        if isinstance(prop, dict) and prop.get("type") == "title":
                            t_arr = prop.get("title") or []
                            if t_arr:
                                title = t_arr[0].get("plain_text", title)
                                break
                    lines.append(f"- [{item.get('object')}] {title} ({item.get('url', '')})")
                return "\n".join(lines) or "No matching Notion pages found."
        except Exception as e:
            return f"Notion search error: {e}"

    async def create_note(self, title: str, content: str, parent_page_id: str = "") -> str:
        parent = parent_page_id.strip() or self.get_setting("default_parent_id")
        if not parent:
            return "Error: parent_page_id is required (or configure default_parent_id)."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.notion.com/v1/pages",
                    headers=self._headers(),
                    json={
                        "parent": {"page_id": parent},
                        "properties": {
                            "title": {"title": [{"text": {"content": title}}]},
                        },
                        "children": [
                            {
                                "object": "block",
                                "type": "paragraph",
                                "paragraph": {"rich_text": [{"type": "text", "text": {"content": content[:2000]}}]},
                            }
                        ],
                    },
                )
                resp.raise_for_status()
                return f"Created Notion page: {resp.json().get('url', title)}"
        except Exception as e:
            return f"Notion create error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "search",
                "Search pages and databases in Notion.",
                {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
                self.search,
            ),
            ConnectorActionTool(
                self.slug,
                "create_note",
                "Create a new child note page in Notion.",
                {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "content": {"type": "string"}, "parent_page_id": {"type": "string"}},
                    "required": ["title", "content"],
                },
                self.create_note,
            ),
        ]


class GoogleCalendarConnector(BaseConnector):
    slug = "google_calendar"
    name = "Google Calendar"
    category = "productivity"
    description = "List upcoming events and create calendar events with an OAuth access token."
    icon = "📅"
    auth_type = "oauth_token"
    fields = [
        ConnectorField("access_token", "Google OAuth Access Token", secret=True, required=True, env_var="GOOGLE_ACCESS_TOKEN"),
        ConnectorField("calendar_id", "Calendar ID", required=False, default="primary"),
    ]

    async def list_events(self, max_results: int = 10) -> str:
        token = self.get_setting("access_token")
        cal_id = self.get_setting("calendar_id", "primary")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events",
                    headers={"Authorization": f"Bearer {token}"},
                    params={
                        "maxResults": max_results,
                        "singleEvents": "true",
                        "orderBy": "startTime",
                        "timeMin": datetime.now(timezone.utc).isoformat(),
                    },
                )
                resp.raise_for_status()
                items = resp.json().get("items") or []
                return "\n".join(
                    f"- {e.get('summary', '(no title)')} @ {(e.get('start') or {}).get('dateTime') or (e.get('start') or {}).get('date')}"
                    for e in items
                ) or "No upcoming events."
        except Exception as e:
            return f"Google Calendar error: {e}"

    async def create_event(self, summary: str, start_iso: str, end_iso: str, description: str = "") -> str:
        token = self.get_setting("access_token")
        cal_id = self.get_setting("calendar_id", "primary")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "summary": summary,
                        "description": description,
                        "start": {"dateTime": start_iso},
                        "end": {"dateTime": end_iso},
                    },
                )
                resp.raise_for_status()
                return f"Created event: {resp.json().get('htmlLink', summary)}"
        except Exception as e:
            return f"Google Calendar create error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_events",
                "List upcoming Google Calendar events.",
                {"type": "object", "properties": {"max_results": {"type": "integer", "default": 10}}},
                self.list_events,
            ),
            ConnectorActionTool(
                self.slug,
                "create_event",
                "Create a Google Calendar event using ISO-8601 start/end timestamps.",
                {
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string"},
                        "start_iso": {"type": "string"},
                        "end_iso": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["summary", "start_iso", "end_iso"],
                },
                self.create_event,
            ),
        ]


class GoogleDriveConnector(BaseConnector):
    slug = "google_drive"
    name = "Google Drive"
    category = "productivity"
    description = "Search and list files stored in Google Drive."
    icon = "📁"
    auth_type = "oauth_token"
    fields = [
        ConnectorField("access_token", "Google OAuth Access Token", secret=True, required=True, env_var="GOOGLE_ACCESS_TOKEN"),
    ]

    async def list_files(self, query: str = "", page_size: int = 15) -> str:
        token = self.get_setting("access_token")
        params: Dict[str, Any] = {"pageSize": page_size, "fields": "files(id,name,mimeType,modifiedTime)"}
        if query:
            safe_q = query.replace("'", "")
            params["q"] = f"name contains '{safe_q}' and trashed = false"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://www.googleapis.com/drive/v3/files",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params,
                )
                resp.raise_for_status()
                files = resp.json().get("files") or []
                return "\n".join(f"- {f['name']} ({f['mimeType']}) [{f['id']}]" for f in files) or "No Drive files found."
        except Exception as e:
            return f"Google Drive error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_files",
                "Search or list files in Google Drive.",
                {"type": "object", "properties": {"query": {"type": "string"}, "page_size": {"type": "integer", "default": 15}}},
                self.list_files,
            )
        ]


class LinearConnector(BaseConnector):
    slug = "linear"
    name = "Linear"
    category = "productivity"
    description = "List teams/issues and create issues via Linear GraphQL API."
    icon = "📐"
    auth_type = "api_key"
    fields = [
        ConnectorField("api_key", "Linear API Key", secret=True, required=True, env_var="LINEAR_API_KEY", placeholder="lin_api_..."),
        ConnectorField("default_team_id", "Default Team ID (optional)", required=False, env_var="LINEAR_TEAM_ID"),
    ]

    async def _graphql(self, query: str, variables: Dict[str, Any] | None = None) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.linear.app/graphql",
                headers={"Authorization": self.get_setting("api_key"), "Content-Type": "application/json"},
                json={"query": query, "variables": variables or {}},
            )
            resp.raise_for_status()
            return resp.json()

    async def list_issues(self, first: int = 10) -> str:
        try:
            data = await self._graphql(
                "query($n: Int) { issues(first: $n) { nodes { identifier title state { name } } } }",
                {"n": first},
            )
            nodes = data.get("data", {}).get("issues", {}).get("nodes") or []
            return "\n".join(f"- {n['identifier']} [{n['state']['name']}] {n['title']}" for n in nodes) or "No Linear issues found."
        except Exception as e:
            return f"Linear error: {e}"

    async def create_issue(self, title: str, description: str = "", team_id: str = "") -> str:
        team = team_id.strip() or self.get_setting("default_team_id")
        if not team:
            return "Error: team_id is required (or set default_team_id)."
        try:
            data = await self._graphql(
                "mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { identifier url } } }",
                {"input": {"title": title, "description": description, "teamId": team}},
            )
            issue = data.get("data", {}).get("issueCreate", {}).get("issue") or {}
            return f"Created Linear issue {issue.get('identifier')}: {issue.get('url')}"
        except Exception as e:
            return f"Linear create error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list_issues",
                "List recent Linear issues.",
                {"type": "object", "properties": {"first": {"type": "integer", "default": 10}}},
                self.list_issues,
            ),
            ConnectorActionTool(
                self.slug,
                "create_issue",
                "Create a new issue in Linear.",
                {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "description": {"type": "string"}, "team_id": {"type": "string"}},
                    "required": ["title"],
                },
                self.create_issue,
            ),
        ]


class TodoistConnector(BaseConnector):
    slug = "todoist"
    name = "Todoist"
    category = "productivity"
    description = "List, create, and complete tasks in Todoist."
    icon = "✅"
    auth_type = "token"
    fields = [
        ConnectorField("api_token", "Todoist API Token", secret=True, required=True, env_var="TODOIST_API_TOKEN"),
    ]

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.get_setting('api_token')}", "Content-Type": "application/json"}

    async def list_tasks(self) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get("https://api.todoist.com/rest/v2/tasks", headers=self._headers())
                resp.raise_for_status()
                tasks = resp.json()
                return "\n".join(f"- [{t['id']}] {t['content']}" for t in tasks[:25]) or "No active Todoist tasks."
        except Exception as e:
            return f"Todoist error: {e}"

    async def create_task(self, content: str, due_string: str = "") -> str:
        payload: Dict[str, Any] = {"content": content}
        if due_string:
            payload["due_string"] = due_string
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post("https://api.todoist.com/rest/v2/tasks", headers=self._headers(), json=payload)
                resp.raise_for_status()
                t = resp.json()
                return f"Created Todoist task [{t['id']}]: {t['content']}"
        except Exception as e:
            return f"Todoist create error: {e}"

    async def complete_task(self, task_id: str) -> str:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(f"https://api.todoist.com/rest/v2/tasks/{task_id}/close", headers=self._headers())
                resp.raise_for_status()
                return f"Completed Todoist task {task_id}."
        except Exception as e:
            return f"Todoist complete error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(self.slug, "list_tasks", "List active Todoist tasks.", {"type": "object", "properties": {}}, self.list_tasks),
            ConnectorActionTool(
                self.slug,
                "create_task",
                "Create a new Todoist task.",
                {"type": "object", "properties": {"content": {"type": "string"}, "due_string": {"type": "string"}}, "required": ["content"]},
                self.create_task,
            ),
            ConnectorActionTool(
                self.slug,
                "complete_task",
                "Complete a Todoist task by ID.",
                {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
                self.complete_task,
            ),
        ]
