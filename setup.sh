#!/usr/bin/env bash
# =============================================================================
#  setup.sh — jednorazowa instalacja consil (Claude ⇄ Gemini)
#  1. znajduje Pythona 3.9+ (consil nie potrzebuje żadnych paczek)
#  2. znajduje CLI: claude (Claude Code) i agy (Antigravity CLI)
#  3. podpina serwer MCP „consil” do:
#       • Claude Code (zakładka Code w apce + terminal)
#       • Claude (zwykły czat w apce desktop)
#       • Antigravity 2.0 / IDE / CLI (wspólny ~/.gemini/config/mcp_config.json)
#  4. dopisuje reguły współpracy do ~/.claude/CLAUDE.md i ~/.gemini/AGENTS.md
#  Każdy zmieniany plik dostaje kopię *.bak-consil obok.
#
#  Użycie:  ./setup.sh              — instalacja (można odpalać wielokrotnie)
#           ./setup.sh --uninstall  — odpina consil wszędzie (baza w data/ zostaje)
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m  %s\n' "$*"; }
die()  { printf '\033[1;31mxx\033[0m  %s\n' "$*"; exit 1; }

[[ "$(uname)" == "Darwin" ]] || die "Ten setup jest pod macOS."

# --- 1. Python ----------------------------------------------------------------
py_ok() { "$1" -c 'import sys, sqlite3; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }
PY=""
for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3 || true)" /usr/bin/python3; do
  if [[ -n "$cand" && -x "$cand" ]] && py_ok "$cand"; then PY="$cand"; break; fi
done
[[ -n "$PY" ]] || die "Brak Pythona 3.9+. Zainstaluj: brew install python  i odpal jeszcze raz."
echo "$PY" > .python_path

# --- odpinanie ----------------------------------------------------------------
if [[ "${1:-}" == "--uninstall" ]]; then
  if command -v claude >/dev/null 2>&1; then
    claude mcp remove -s user consil >/dev/null 2>&1 && say "usunięto consil z Claude Code" || true
    claude mcp remove -s user most >/dev/null 2>&1 || true  # stara nazwa sprzed rename
  fi
  "$PY" install.py uninstall
  say "Gotowe. Zrestartuj Claude i Antigravity. Baza (data/*.db) została — usuń ręcznie, jak chcesz."
  exit 0
fi

say "Python: $PY ($("$PY" -V 2>&1))"

# --- 2. CLI -------------------------------------------------------------------
# apki z GUI nie widzą PATH z twojego terminala, więc zapisujemy pełne ścieżki
find_bin() {
  local name="$1"; shift
  for cand in "$(command -v "$name" || true)" "$@"; do
    [[ -n "$cand" && -x "$cand" ]] && { echo "$cand"; return 0; }
  done
  return 1
}
AGY="$(find_bin agy "$HOME/.local/bin/agy" /opt/homebrew/bin/agy /usr/local/bin/agy "$HOME/.antigravity/bin/agy" || true)"
CLAUDE="$(find_bin claude "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" /opt/homebrew/bin/claude /usr/local/bin/claude || true)"

if [[ -n "$AGY" ]]; then say "Antigravity CLI: $AGY"
else warn "Nie znalazłem 'agy' — consil zadziała, tylko ask_gemini nie. Zainstaluj Antigravity CLI i odpal setup jeszcze raz."; fi
if [[ -n "$CLAUDE" ]]; then say "Claude Code CLI: $CLAUDE"
else warn "Nie znalazłem 'claude' — consil zadziała, tylko ask_claude (z Gemini) nie."; fi

# --- 3. szybki test serwera -----------------------------------------------------
say "Test serwera…"
RESP="$(printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' \
  | CONSIL_AGENT=claude "$PY" server.py 2>/dev/null | head -1)"
[[ "$RESP" == *'"name": "consil"'* || "$RESP" == *'"name":"consil"'* ]] || die "Serwer nie odpowiada poprawnie: $RESP"
say "Serwer odpowiada ✓"

# --- 4. podpinanie -------------------------------------------------------------
SKIP=""
if [[ -n "$CLAUDE" ]]; then
  JSON="$("$PY" -c 'import json,sys; print(json.dumps({"type":"stdio","command":sys.argv[1],"args":[sys.argv[2]],"env":{k:v for k,v in {"CONSIL_AGENT":"claude","CONSIL_AGY":sys.argv[3]}.items() if v}}))' \
    "$PY" "$DIR/server.py" "$AGY")"
  "$CLAUDE" mcp remove -s user consil >/dev/null 2>&1 || true
  "$CLAUDE" mcp remove -s user most >/dev/null 2>&1 || true  # stara nazwa sprzed rename
  if "$CLAUDE" mcp add-json -s user consil "$JSON" >/dev/null 2>&1; then
    say "podpięto consil do: Claude Code (przez claude mcp add-json)"
    SKIP="--skip-claude-code"
  else
    warn "claude mcp add-json nie przeszło — wpisuję ręcznie do ~/.claude.json"
  fi
fi
"$PY" install.py install --py "$PY" --agy "$AGY" --claude "$CLAUDE" $SKIP

chmod +x dashboard.sh server.py 2>/dev/null || true
echo
say "Gotowe. Teraz:"
echo "   1. Zamknij i otwórz ponownie apkę Claude (Cmd+Q) i Antigravity."
echo "   2. W Antigravity: Settings → Customizations → Installed MCP Servers → Refresh."
echo "   3. Dashboard:  ./dashboard.sh"
echo "   4. Napisz do mnie: „Kit, zrób consil_checkin”"
