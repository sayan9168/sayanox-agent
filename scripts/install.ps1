# Sayanox Agent - Windows PowerShell One-Click Installer
param(
    [switch]$Full
)

$ErrorActionPreference = "Stop"
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host "  Sayanox Agent - Windows Installer" -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Cyan

$RepoDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $RepoDir

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "Python 3.10+ is required. Download from https://python.org"
}

Write-Host "[1/4] Creating virtual environment (.venv)..."
python -m venv .venv
& ".\.venv\Scripts\Activate.ps1"
python -m pip install --upgrade pip

if ($Full) {
    Write-Host "[2/4] Installing full dependencies..."
    pip install -r requirements.txt
    pip install -e ".[voice]"
} else {
    Write-Host "[2/4] Installing core + API server dependencies (use -Full for everything)..."
    pip install -r requirements-termux.txt
    pip install -e .
}

Write-Host "[3/4] Creating data/ and workspace/ directories..."
New-Item -ItemType Directory -Force -Path data, workspace | Out-Null

Write-Host "[4/4] Checking Ollama..."
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host "  Ollama found! Run: ollama pull qwen2.5:7b" -ForegroundColor Green
} else {
    Write-Host "  Ollama not found. Install from https://ollama.com" -ForegroundColor Yellow
}

Write-Host "`nDone! Activate with .\.venv\Scripts\Activate.ps1 then run: sayanox chat" -ForegroundColor Green
