#!/usr/bin/env bash
# One-time setup for macOS / Linux.  Usage: ./setup.sh [--neural]
set -euo pipefail
cd "$(dirname "$0")"
REQ=requirements.txt; [ "${1:-}" = "--neural" ] && REQ=requirements-llm.txt
echo "== Backend =="; cd backend
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r "$REQ"
./.venv/bin/python -m scripts.make_demo_pdfs
cd ..
echo "== Frontend =="; cd frontend && npm install && cd ..
echo; echo "Setup complete. Run ./start-backend.sh and ./start-frontend.sh in two terminals, then open http://localhost:5173"
