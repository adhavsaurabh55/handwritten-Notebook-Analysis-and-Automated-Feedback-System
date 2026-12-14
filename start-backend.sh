#!/usr/bin/env bash
cd "$(dirname "$0")/backend"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" -m uvicorn api.main:app --host 127.0.0.1 --port 8000
