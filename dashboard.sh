#!/usr/bin/env bash
# dashboard.sh — odpala podgląd consil i otwiera go w przeglądarce
cd "$(dirname "$0")"
PY="$(cat .python_path 2>/dev/null || command -v python3)"
PORT="${CONSIL_PORT:-7777}"
(sleep 0.8 && open "http://127.0.0.1:$PORT") &
exec "$PY" dashboard.py
