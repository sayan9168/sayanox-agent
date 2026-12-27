#!/usr/bin/env bash
set -euo pipefail

echo "=============================================="
echo "  Sayanox Agent - Android / Termux Installer"
echo "=============================================="

if ! command -v pkg >/dev/null 2>&1; then
  echo "Warning: 'pkg' not found. This script is designed for Termux on Android."
fi

echo "[1/4] Updating Termux packages..."
if command -v pkg >/dev/null 2>&1; then
  pkg update -y
  pkg install -y python git curl termux-api || true
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "[2/4] Installing lightweight Python dependencies (Termux friendly)..."
pip install --upgrade pip
pip install -r requirements-termux.txt
pip install -e .

echo "[3/4] Creating data/ and workspace/ folders..."
mkdir -p data workspace

echo "[4/4] Creating convenience launcher 'sayanox-server'..."
BIN_DIR="${PREFIX:-/usr/local}/bin"
if [ -w "$BIN_DIR" ]; then
  cat > "$BIN_DIR/sayanox-server" <<EOF
#!/usr/bin/env bash
cd "$REPO_DIR"
exec python main.py serve --host 127.0.0.1 --port 8000
EOF
  chmod +x "$BIN_DIR/sayanox-server"
fi

echo ""
echo "Sayanox Agent is ready on Termux!"
echo "  Start server for Android APK:  python main.py serve --host 127.0.0.1 --port 8000"
echo "  Start interactive CLI chat:    python main.py chat"
echo "  Speak via Termux:API:          python main.py speak 'Hello from Sayanox'"
echo ""
echo "Tip: Connect the Sayanox Agent Android APK to http://127.0.0.1:8000"
