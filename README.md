# 🧠 Sayanox Agent

**Local-first personal AI agent** inspired by Meta's Muse.

Fully offline-capable • Runs on your own machine or Android phone • Persistent smart memory • Full MCP client • Voice (Whisper + TTS) • Multi-agent team • Android APK built automatically via GitHub Actions.

Built by [Sayan Mahata](https://github.com/sayan9168) (Sayanox).

---

## Features

- **Local models only** – Ollama, LM Studio, vLLM, or any OpenAI-compatible endpoint
- **Smart persistent memory** – SQLite + optional ChromaDB, schema migration, bilingual (Bengali + English) automatic fact extraction, conversation summarization, export/import
- **Full MCP client** – stdio & SSE/HTTP transports, import Claude Desktop / Cursor / n8n `mcpServers` JSON configs
- **Voice input & output** – local STT (`faster-whisper`, `openai-whisper`, `whisper.cpp`) and local TTS (`pyttsx3`, `piper`, `espeak-ng`, `termux-tts-speak`)
- **Multi-agent orchestration** – Planner, Researcher, Coder & Reviewer specialists (`sequential` or `parallel` mode)
- **Built-in sandboxed tools (12)** – filesystem (`./workspace` strictly jailed), safe shell whitelist, DuckDuckGo web search, safe `web_fetch` (blocks private IPs), math calculator, timezone datetime, memory search, `knowledge_search` (local RAG), persistent `notes`, `reminders`, `system_info`, and offline `text_utils`
- **40 App & Service Connectors (`src/connectors/`)** – 11 zero-key instant-ready (**Weather**, **Wikipedia EN/বাংলা**, **RSS/Atom**, **Currency**, **Dictionary**, **Crypto**, **Reddit**, **IP Info**, **Hacker News**, **GitHub Public Search**, **Quotes**) plus **Gmail/IMAP+SMTP**, **Resend**, **Twilio SMS**, **Telegram**, **Discord**, **Slack**, **WhatsApp**, **GitHub**, **GitLab**, **Vercel**, **Netlify**, **Cloudflare**, **Docker**, **Hugging Face**, **Supabase**, **Notion**, **Google Calendar**, **Google Drive**, **Dropbox**, **Linear**, **Jira**, **Trello**, **Airtable**, **Todoist**, **Spotify**, **YouTube**, **Home Assistant**, **n8n**, and **Custom Webhook** — plus a **10-template MCP Catalog**
- **Agent Personas (`src/personas.py`)** – instant switch between `default`, `developer`, `tutor`, `researcher`, `executive`, and `bengali` (বাংলা সহায়ক)
- **Full Backup & Restore (`src/backup.py`)** – portable JSON snapshot of memory, notes, reminders, KB docs & scheduled jobs
- **API Auth, Rate Limiting & Security Headers (`src/auth.py`)** – optional `SAYANOX_API_KEY` Bearer / `X-API-Key` auth + per-IP rate limiting for public deployments
- **Local RAG Knowledge Base (`src/knowledge.py`)** – ingest `.txt`, `.md`, `.py`, `.json`, `.csv`, `.yaml`, `.html`, and optional `.pdf` into SQLite chunked search with automatic chat context injection
- **Plugin Hot-Loader (`src/plugins.py`)** – drop custom Python tools into `./plugins/` with safe error isolation
- **Safety, Audit Log & Human-in-the-Loop Approvals (`src/safety.py`)** – secret-redacted SQLite audit log and optional `confirm` approval queue for sensitive sends/deletes
- **Model Profiles & SSE Streaming (`src/llm.py`, `/api/chat/stream`)** – `fast`, `balanced`, `coder`, `creative` presets + latency/usage metrics
- **8 Reusable Workflows (`src/workflows.py`)** – Daily Briefing, Code Review, Research Report, Email Draft, Bengali ↔ English, Study Planner, Project Spec, Meeting Summary
- **Task Scheduler (`src/scheduler.py`)** – persistent SQLite recurring/one-shot automations
- **Multi-Session Memory** – separate conversation sessions alongside shared long-term facts & summaries
- **Multiple interfaces** – CLI (`sayanox`), Gradio Web UI (`web/app.py`), FastAPI REST server (`sayanox serve`), and **Android APK v0.5** (`android/`)
- **Release Automation** – `.github/workflows/release.yml` (Python wheel/sdist) + `android-apk.yml` (APK on tags) + `Makefile` shortcuts
- **Android / Termux friendly** – lightweight `requirements-termux.txt`, one-click Termux installer, native Android APK built via GitHub Actions
- **Docker + one-click installers** – `Dockerfile`, `docker-compose.yml`, `scripts/install.sh`, `scripts/install.ps1`, `scripts/termux-install.sh`
- **Sayanox language bindings** – Python SDK + `@sayanox_tool` decorator, zero-dependency JS/TS SDK, and stdio JSON-RPC bridge for any language

---

## 📱 Android App (APK via GitHub Actions)

The Android app (`android/`) is compiled automatically by GitHub Actions (`.github/workflows/android-apk.yml`):

1. Open this repository on GitHub → **Actions** tab → **Build Android APK**
2. Select the latest workflow run → download **`sayanox-agent-android-apk`** artifact
3. Unzip & install `sayanox-agent-debug.apk` on your Android phone
4. Open **Settings** inside the app and choose:
   - **Sayanox Server API** (`http://127.0.0.1:8000` for Termux or your PC's LAN IP) — full tools, MCP, multi-agent team & memory
   - **Direct Ollama API** (`http://127.0.0.1:11434`) — direct chat with Ollama
   - **OpenAI-Compatible** — LM Studio / vLLM / custom local server

The Android APK includes native Bengali/English **Voice Input** (Android SpeechRecognizer), **Text-to-Speech**, dark/light theme, offline calculator, clipboard/share bridge, and persistent local storage.

Tagging a release (e.g. `git tag v0.2.0 && git push --tags`) automatically builds and attaches both debug and unsigned release APKs to a **GitHub Release**.

---

## Quick Start

### One-Click Install

**Linux / macOS:**
```bash
chmod +x scripts/install.sh
./scripts/install.sh          # lightweight core + API server
./scripts/install.sh --full   # includes ChromaDB, MCP, Gradio & Voice
```

**Windows (PowerShell):**
```powershell
.\scripts\install.ps1
.\scripts\install.ps1 -Full
```

**Android (Termux):**
```bash
chmod +x scripts/termux-install.sh
./scripts/termux-install.sh
python main.py serve --host 127.0.0.1 --port 8000
```

**Docker Compose (Agent + Ollama):**
```bash
docker compose up -d --build
# API + Mobile Web UI: http://localhost:8000
# Docs:                http://localhost:8000/docs
```

---

## Usage

```bash
# Interactive CLI chat (supports /help, /facts, /remember, /summarize, /team, /tools, /mcp, /clear)
python main.py chat

# Multi-agent specialist team
python main.py team "Design a local AI setup for Bengali voice chat" --mode sequential

# FastAPI REST server + mobile web UI (port 8000)
python main.py serve

# Gradio full dashboard (port 7860, requires full dependencies)
python web/app.py

# Voice commands
python main.py voice
python main.py speak "নমস্কার, আমি সায়নক্স এজেন্ট"
python main.py transcribe sample.wav

# Memory management
python main.py memory facts
python main.py memory summarize
python main.py memory export --output backup.json
python main.py memory stats

# MCP management
python main.py mcp list
python main.py mcp import ./claude_desktop_config.json

# Stdio JSON-RPC bridge for Sayanox / other languages
python main.py bridge
```

---

## Sayanox Language Bindings

See [`bindings/README.md`](bindings/README.md) for:
- Python SDK & `@sayanox_tool` decorator (`bindings/sayanox`)
- Zero-dependency JavaScript/TypeScript SDK (`bindings/js`)
- Language-agnostic stdio JSON-RPC bridge (`src/bridge.py`)

---

## Architecture

```
User → Android APK / CLI / Gradio UI / Bindings / REST API
                      ↓
                 SayanoxAgent
     ┌────────────────┼────────────────┐
     ↓                ↓                ↓
LLM (Ollama /     MemoryStore    MultiAgentOrchestrator
OpenAI-compat)  (SQLite+Chroma   (Planner / Researcher /
                 + Extraction     Coder / Reviewer)
                 + Summary)
                      ↓
   ToolRegistry → built-in tools + MCPClientManager (stdio / SSE)
                      ↓
   VoiceEngine → Whisper STT + pyttsx3 / Piper / Termux / espeak-ng TTS
```

---

## Roadmap

- [x] Full MCP client (connect Claude Desktop / Cursor / n8n / custom servers)
- [x] Better long-term memory extraction & summarization
- [x] Voice input / output (Whisper + local TTS)
- [x] Multi-agent orchestration
- [x] Docker + one-click installer
- [x] Android / Termux friendly package + GitHub Actions APK build
- [x] Sayanox language bindings

---

## License

MIT – do whatever you want, just keep the spirit of local-first privacy.

---

Made with ❤️ in West Bengal by Sayan Mahata  
Sayanox Enterprises Private Limited
