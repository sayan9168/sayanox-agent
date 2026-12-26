# 🧠 Sayanox Agent

**Local-first personal AI agent** inspired by Meta's Muse.

Fully offline-capable • Runs on your own machine with Ollama / LM Studio • Persistent memory • Tool use • MCP-ready for connecting any app.

Built by [Sayan Mahata](https://github.com/sayan9168) (Sayanox).

---

## Features

- **Local models only** – Ollama, LM Studio, vLLM, any OpenAI-compatible endpoint
- **Persistent memory** – short-term conversation history + long-term facts (SQLite + optional ChromaDB)
- **Built-in tools**
  - Sandboxed filesystem (read/write only inside `./workspace`)
  - Safe shell (whitelist of non-destructive commands)
  - Web search (DuckDuckGo, no API key)
  - Calculator
  - DateTime (any timezone)
  - Memory search
- **MCP ready** – connect external apps (email, calendar, browser, code editors, etc.)
- **CLI** + **Gradio Web UI**
- **Bengali + English** friendly
- **Completely private** – nothing leaves your machine unless you explicitly use web_search

---

## Quick Start

### 1. Prerequisites

```bash
# Install Ollama (https://ollama.com)
# Then pull a good local model:
ollama pull qwen2.5:7b
# or any other: llama3.2, gemma2, phi3, mistral, etc.
```

### 2. Install

```bash
git clone https://github.com/sayan9168/sayanox-agent.git
cd sayanox-agent
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure

Edit `config.yaml`:

```yaml
llm:
  model: "qwen2.5:7b"          # change to your pulled model
  base_url: "http://localhost:11434"
```

### 4. Run

**CLI chat:**
```bash
python main.py chat
```

**Web UI:**
```bash
python web/app.py
# open http://127.0.0.1:7860
```

**List models:**
```bash
python main.py models
```

---

## Architecture

```
User → CLI / Gradio UI
         ↓
   SayanoxAgent
         ↓
   ┌─────┬─────┐
   LLM (Ollama)   Memory (SQLite + Chroma)
         ↓
   Tool Registry → filesystem | shell | web_search | calculator | datetime | memory_search
         ↓
   (future) MCP Client → external apps
```

---

## Safety

- Filesystem tool is **sandboxed** to `./workspace` only
- Shell tool only allows a strict whitelist of read-only / inspection commands
- No automatic email, payment, or account actions
- Always ask the user before anything irreversible

---

## Roadmap

- [ ] Full MCP client (connect Claude Desktop / Cursor / n8n / custom servers)
- [ ] Better long-term memory extraction & summarization
- [ ] Voice input / output (Whisper + local TTS)
- [ ] Multi-agent orchestration
- [ ] Docker + one-click installer
- [ ] Android / Termux friendly package
- [ ] Sayanox language bindings

---

## License

MIT – do whatever you want, just keep the spirit of local-first privacy.

---

Made with ❤️ in West Bengal by Sayan Mahata  
Sayanox Enterprises Private Limited
