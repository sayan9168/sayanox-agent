#!/usr/bin/env bash
set -euo pipefail

echo "========================================="
echo "  Sayanox Agent - One-Click Installer"
echo "========================================="

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required. Please install Python 3.10+ first."
  exit 1
fi

echo "[1/4] Creating virtual environment (.venv)..."
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip

MODE="${1:-core}"
if [ "$MODE" = "--full" ]; then
  echo "[2/4] Installing full dependencies (LLM + Memory + MCP + Voice + UI + API)..."
  pip install -r requirements.txt
  pip install -e ".[voice]"
else
  echo "[2/4] Installing lightweight core + API server dependencies..."
  echo "      (Run './scripts/install.sh --full' to include ChromaDB, MCP, Gradio & Voice.)"
  pip install -r requirements-termux.txt
  pip install -e .
fi

echo "[3/4] Creating data/ and workspace/ directories..."
mkdir -p data workspace

echo "[4/4] Checking Ollama..."
if command -v ollama >/dev/null 2>&1; then
  echo "  Ollama found! Pull a model with: ollama pull qwen2.5:7b"
else
  echo "  Ollama not detected. Install from https://ollama.com for local LLMs."
fi

echo ""
echo "Done! Next steps:"
echo "  source .venv/bin/activate"
echo "  sayanox chat              # CLI chat"
echo "  sayanox serve             # API server for Android APK (port 8000)"
echo "  python web/app.py         # Gradio Web UI (port 7860, requires --full)"
