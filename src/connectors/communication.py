"""Communication connectors: Gmail/IMAP+SMTP, Telegram, Discord, Slack, WhatsApp."""

from __future__ import annotations

import asyncio
import email
import imaplib
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, List

import httpx

from .base import BaseConnector, ConnectorActionTool, ConnectorField


class GmailConnector(BaseConnector):
    slug = "gmail"
    name = "Gmail / Email (IMAP/SMTP)"
    category = "communication"
    description = "Read recent/unread emails via IMAP and send emails via SMTP (use an App Password)."
    icon = "📧"
    auth_type = "basic"
    fields = [
        ConnectorField("email", "Email Address", required=True, env_var="GMAIL_ADDRESS", placeholder="you@gmail.com"),
        ConnectorField("app_password", "App Password", secret=True, required=True, env_var="GMAIL_APP_PASSWORD", placeholder="xxxx xxxx xxxx xxxx"),
        ConnectorField("imap_host", "IMAP Host", required=False, default="imap.gmail.com", env_var="EMAIL_IMAP_HOST"),
        ConnectorField("smtp_host", "SMTP Host", required=False, default="smtp.gmail.com", env_var="EMAIL_SMTP_HOST"),
    ]

    def _list_recent_sync(self, limit: int = 5, unread_only: bool = False) -> str:
        user = self.get_setting("email")
        pw = self.get_setting("app_password")
        host = self.get_setting("imap_host", "imap.gmail.com")
        criteria = "UNSEEN" if unread_only else "ALL"
        with imaplib.IMAP4_SSL(host) as mail:
            mail.login(user, pw)
            mail.select("INBOX")
            _, data = mail.search(None, criteria)
            ids = (data[0] or b"").split()
            ids = ids[-max(1, min(limit, 20)):]
            if not ids:
                return "No matching emails found."
            lines: List[str] = []
            for msg_id in reversed(ids):
                _, msg_data = mail.fetch(msg_id, "(RFC822.HEADER)")
                raw = msg_data[0][1] if msg_data and isinstance(msg_data[0], tuple) else b""
                parsed = email.message_from_bytes(raw)
                lines.append(
                    f"- [{msg_id.decode()}] {parsed.get('Subject', '(no subject)')}\n"
                    f"  From: {parsed.get('From', '')} | Date: {parsed.get('Date', '')}"
                )
            return "\n".join(lines)

    def _send_sync(self, to: str, subject: str, body: str) -> str:
        user = self.get_setting("email")
        pw = self.get_setting("app_password")
        host = self.get_setting("smtp_host", "smtp.gmail.com")
        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP_SSL(host, 465) as smtp:
            smtp.login(user, pw)
            smtp.send_message(msg)
        return f"Email sent to {to} with subject '{subject}'."

    async def list_emails(self, limit: int = 5, unread_only: bool = False) -> str:
        try:
            return await asyncio.to_thread(self._list_recent_sync, limit, unread_only)
        except Exception as e:
            return f"Gmail list error: {e}"

    async def send_email(self, to: str, subject: str, body: str) -> str:
        try:
            return await asyncio.to_thread(self._send_sync, to, subject, body)
        except Exception as e:
            return f"Gmail send error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "list",
                "List recent or unread emails from the inbox.",
                {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "default": 5},
                        "unread_only": {"type": "boolean", "default": False},
                    },
                },
                self.list_emails,
            ),
            ConnectorActionTool(
                self.slug,
                "send",
                "Send an email via SMTP. Always ask the user for confirmation before calling this.",
                {
                    "type": "object",
                    "properties": {
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to", "subject", "body"],
                },
                self.send_email,
            ),
        ]


class TelegramConnector(BaseConnector):
    slug = "telegram"
    name = "Telegram Bot"
    category = "communication"
    description = "Send messages and read updates via a Telegram Bot token."
    icon = "✈️"
    auth_type = "token"
    fields = [
        ConnectorField("bot_token", "Bot Token", secret=True, required=True, env_var="TELEGRAM_BOT_TOKEN", placeholder="123456:ABC-DEF..."),
        ConnectorField("default_chat_id", "Default Chat ID (optional)", required=False, env_var="TELEGRAM_CHAT_ID"),
    ]

    async def send_message(self, text: str, chat_id: str = "") -> str:
        token = self.get_setting("bot_token")
        target = chat_id.strip() or self.get_setting("default_chat_id")
        if not target:
            return "Error: chat_id is required (or set default_chat_id)."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": target, "text": text},
                )
                resp.raise_for_status()
                return f"Telegram message sent to {target}."
        except Exception as e:
            return f"Telegram error: {e}"

    async def get_updates(self, limit: int = 5) -> str:
        token = self.get_setting("bot_token")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"limit": limit})
                resp.raise_for_status()
                updates = resp.json().get("result") or []
                lines = []
                for u in updates[-limit:]:
                    msg = u.get("message") or {}
                    lines.append(f"- [{msg.get('chat', {}).get('id', '?')}] {msg.get('text', '')}")
                return "\n".join(lines) or "No recent Telegram updates."
        except Exception as e:
            return f"Telegram updates error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send",
                "Send a Telegram message via bot token.",
                {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "chat_id": {"type": "string"},
                    },
                    "required": ["text"],
                },
                self.send_message,
            ),
            ConnectorActionTool(
                self.slug,
                "updates",
                "Read recent incoming Telegram bot messages.",
                {
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "default": 5}},
                },
                self.get_updates,
            ),
        ]

    async def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            return await super().test_connection()
        token = self.get_setting("bot_token")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"https://api.telegram.org/bot{token}/getMe")
                resp.raise_for_status()
                username = resp.json().get("result", {}).get("username", "bot")
                return {"ok": True, "message": f"Connected to @{username}"}
        except Exception as e:
            return {"ok": False, "message": str(e)}


class DiscordConnector(BaseConnector):
    slug = "discord"
    name = "Discord"
    category = "communication"
    description = "Post messages to Discord channels via Webhook URL."
    icon = "💬"
    auth_type = "webhook"
    fields = [
        ConnectorField("webhook_url", "Webhook URL", secret=True, required=True, env_var="DISCORD_WEBHOOK_URL", placeholder="https://discord.com/api/webhooks/..."),
    ]

    async def send(self, content: str, username: str = "Sayanox Agent") -> str:
        url = self.get_setting("webhook_url")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json={"content": content, "username": username})
                resp.raise_for_status()
                return "Message posted to Discord."
        except Exception as e:
            return f"Discord error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send",
                "Post a message to the configured Discord webhook channel.",
                {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string"},
                        "username": {"type": "string", "default": "Sayanox Agent"},
                    },
                    "required": ["content"],
                },
                self.send,
            )
        ]


class SlackConnector(BaseConnector):
    slug = "slack"
    name = "Slack"
    category = "communication"
    description = "Post messages and list channels using a Slack Bot Token or Webhook URL."
    icon = "💼"
    auth_type = "token"
    fields = [
        ConnectorField("bot_token", "Bot Token (xoxb-...)", secret=True, required=False, env_var="SLACK_BOT_TOKEN"),
        ConnectorField("webhook_url", "Incoming Webhook URL", secret=True, required=False, env_var="SLACK_WEBHOOK_URL"),
        ConnectorField("default_channel", "Default Channel ID", required=False, env_var="SLACK_CHANNEL"),
    ]

    def is_configured(self) -> bool:
        return bool(self.get_setting("bot_token") or self.get_setting("webhook_url"))

    async def send(self, text: str, channel: str = "") -> str:
        token = self.get_setting("bot_token")
        webhook = self.get_setting("webhook_url")
        target = channel.strip() or self.get_setting("default_channel")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if webhook and not (token and target):
                    resp = await client.post(webhook, json={"text": text})
                    resp.raise_for_status()
                    return "Message sent to Slack webhook."
                resp = await client.post(
                    "https://slack.com/api/chat.postMessage",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"channel": target, "text": text},
                )
                resp.raise_for_status()
                data = resp.json()
                if not data.get("ok"):
                    return f"Slack API error: {data.get('error')}"
                return f"Message posted to Slack channel {target}."
        except Exception as e:
            return f"Slack error: {e}"

    async def list_channels(self, limit: int = 15) -> str:
        token = self.get_setting("bot_token")
        if not token:
            return "Slack bot_token is required to list channels."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://slack.com/api/conversations.list",
                    headers={"Authorization": f"Bearer {token}"},
                    params={"limit": limit},
                )
                resp.raise_for_status()
                channels = resp.json().get("channels") or []
                return "\n".join(f"- #{c.get('name')} ({c.get('id')})" for c in channels) or "No channels found."
        except Exception as e:
            return f"Slack channels error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send",
                "Post a message to Slack.",
                {
                    "type": "object",
                    "properties": {"text": {"type": "string"}, "channel": {"type": "string"}},
                    "required": ["text"],
                },
                self.send,
            ),
            ConnectorActionTool(
                self.slug,
                "list_channels",
                "List Slack channels visible to the bot.",
                {"type": "object", "properties": {"limit": {"type": "integer", "default": 15}}},
                self.list_channels,
            ),
        ]


class WhatsAppConnector(BaseConnector):
    slug = "whatsapp"
    name = "WhatsApp Cloud API"
    category = "communication"
    description = "Send WhatsApp messages via Meta WhatsApp Business Cloud API."
    icon = "📱"
    auth_type = "token"
    fields = [
        ConnectorField("access_token", "Meta Access Token", secret=True, required=True, env_var="WHATSAPP_ACCESS_TOKEN"),
        ConnectorField("phone_number_id", "Phone Number ID", required=True, env_var="WHATSAPP_PHONE_NUMBER_ID"),
    ]

    async def send(self, to: str, text: str) -> str:
        token = self.get_setting("access_token")
        phone_id = self.get_setting("phone_number_id")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://graph.facebook.com/v20.0/{phone_id}/messages",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "messaging_product": "whatsapp",
                        "to": to,
                        "type": "text",
                        "text": {"body": text},
                    },
                )
                resp.raise_for_status()
                return f"WhatsApp message sent to {to}."
        except Exception as e:
            return f"WhatsApp error: {e}"

    def build_tools(self) -> List[ConnectorActionTool]:
        return [
            ConnectorActionTool(
                self.slug,
                "send",
                "Send a WhatsApp text message (confirm recipient with user first).",
                {
                    "type": "object",
                    "properties": {"to": {"type": "string", "description": "E.164 phone digits without +"}, "text": {"type": "string"}},
                    "required": ["to", "text"],
                },
                self.send,
            )
        ]
