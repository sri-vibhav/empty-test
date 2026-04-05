#!/usr/bin/env bash
set -e

echo ""
echo "  ════════════════════════════════════════"
echo "    Meeting Notes Tracker — Setup"
echo "  ════════════════════════════════════════"
echo ""

# ── ffmpeg check ─────────────────────────────────────────────────────────────
if ! command -v ffmpeg &>/dev/null; then
  echo "  ⚠  ffmpeg not found. Installing via apt …"
  if command -v apt-get &>/dev/null; then
    sudo apt-get update -qq && sudo apt-get install -y ffmpeg
  elif command -v brew &>/dev/null; then
    brew install ffmpeg
  else
    echo "  ✗  Please install ffmpeg manually: https://ffmpeg.org/download.html"
    exit 1
  fi
else
  echo "  ✓  ffmpeg found: $(ffmpeg -version 2>&1 | head -1)"
fi

# ── Python venv ───────────────────────────────────────────────────────────────
if [ ! -d ".venv" ]; then
  echo "  Creating Python virtual environment …"
  python3 -m venv .venv
fi

echo "  Activating virtual environment …"
# shellcheck disable=SC1091
source .venv/bin/activate

# ── Dependencies ──────────────────────────────────────────────────────────────
echo "  Installing Python dependencies …"
pip install -q --upgrade pip
pip install -q -r requirements.txt

# ── Env file ──────────────────────────────────────────────────────────────────
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo ""
  echo "  ⚠  .env file created from template."
  echo "     Please open .env and set your ANTHROPIC_API_KEY before starting."
  echo ""
fi

# ── Static dir ────────────────────────────────────────────────────────────────
mkdir -p static database temp_audio

echo ""
echo "  ════════════════════════════════════════"
echo "    Setup complete!"
echo ""
echo "    To start the app:"
echo "      source .venv/bin/activate"
echo "      python app.py"
echo ""
echo "    Then open: http://localhost:5000"
echo "  ════════════════════════════════════════"
echo ""
