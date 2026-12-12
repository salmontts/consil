#!/usr/bin/env python3
"""
install.py — robi brudną robotę dla setup.sh (edycja plików JSON i reguł).
Przed każdą zmianą pliku robi kopię *.bak-consil.

  install.py install   --py P --agy A --claude C [--skip-claude-code]
  install.py uninstall
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path

# Zgodność wstecz: stare zmienne MOST_* (sprzed rename na consil) działają dalej,
# o ile nie ma nowszej CONSIL_* o tej samej nazwie.
for _k, _v in list(os.environ.items()):
    if _k.startswith("MOST_") and "CONSIL_" + _k[5:] not in os.environ:
        os.environ["CONSIL_" + _k[5:]] = _v

HOME = Path.home()
HERE = Path(__file__).resolve().parent
SERVER = str(HERE / "server.py")
# ta sama ścieżka co w graph.py (bez importu graph, żeby instalator nie tworzył plików w Vaulcie)
VAULT = Path(os.environ.get("CONSIL_OBSIDIAN_VAULT") or HOME / "Documents" / "Obsidian Vault") / "CONSIL"
RULES = (HERE / "rules" / "consil.md").read_text(encoding="utf-8").replace("{{CONSIL_VAULT}}", str(VAULT))
START, END = "<!-- consil:start -->", "<!-- consil:end -->"
# nazwy sprzed rename (most) — instalator je sprząta
LEGACY_SERVER = "most"
LEGACY_START, LEGACY_END = "<!-- most:start -->", "<!-- most:end -->"

CLAUDE_CODE_JSON = HOME / ".claude.json"
CLAUDE_DESKTOP_JSON = HOME / "Library/Application Support/Claude/claude_desktop_config.json"
GEMINI_MCP_JSON = HOME / ".gemini/config/mcp_config.json"
CLAUDE_RULES = HOME / ".claude/CLAUDE.md"
GEMINI_RULES = HOME / ".gemini/AGENTS.md"


def say(msg):
    print(f"\033[1;36m==>\033[0m {msg}")


def backup(p: Path):
    if p.exists():
        b = p.with_name(p.name + ".bak-consil")
        shutil.copy2(p, b)


def load_json(p: Path) -> dict:
    if not p.exists() or not p.read_text(encoding="utf-8").strip():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def save_json(p: Path, data: dict):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp{int(time.time())}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)  # atomowa podmiana — nie zostawi połówki pliku


def set_server(p: Path, entry: dict | None, label: str):
    data = load_json(p)
    servers = data.setdefault("mcpServers", {})
    if entry is None:
        if "consil" not in servers and LEGACY_SERVER not in servers:
            return
        backup(p)
        servers.pop(LEGACY_SERVER, None)
        servers.pop("consil", None)
        save_json(p, data)
        say(f"usunięto consil z: {label}")
        return
    backup(p)
    servers.pop(LEGACY_SERVER, None)  # stary wpis sprzed rename (most)
    servers["consil"] = entry
    save_json(p, data)
    say(f"podpięto consil do: {label}  ({p})")


def set_rules(p: Path, add: bool, label: str):
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    for s, e in ((LEGACY_START, LEGACY_END), (START, END)):  # najpierw stary blok most, potem consil
        if s in text and e in text:
            before, rest = text.split(s, 1)
            after = rest.split(e, 1)[1]
            text = before.rstrip("\n") + ("\n\n" if before.strip() else "") + after.lstrip("\n")
    if add:
        text = text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"{START}\n{RULES.strip()}\n{END}\n"
    if p.exists():
        backup(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    say(("dopisano" if add else "usunięto") + f" reguły consil: {label}  ({p})")


def entry(py, agent, extra_env):
    env = {"CONSIL_AGENT": agent}
    env.update({k: v for k, v in extra_env.items() if v})
    if os.environ.get("CONSIL_OBSIDIAN_VAULT"):  # niestandardowy Vault trafia też do serwera
        env["CONSIL_OBSIDIAN_VAULT"] = os.environ["CONSIL_OBSIDIAN_VAULT"]
    return {"command": py, "args": [SERVER], "env": env}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["install", "uninstall"])
    ap.add_argument("--py", default="")
    ap.add_argument("--agy", default="")
    ap.add_argument("--claude", default="")
    ap.add_argument("--skip-claude-code", action="store_true",
                    help="Claude Code podpięty już przez 'claude mcp add'")
    a = ap.parse_args()
    add = a.action == "install"

    claude_e = entry(a.py, "claude", {"CONSIL_AGY": a.agy}) if add else None
    gemini_e = entry(a.py, "gemini", {"CONSIL_CLAUDE": a.claude}) if add else None

    # Claude Code (zakładka Code w apce + CLI) — format: {"type":"stdio", ...} na górnym poziomie
    if not a.skip_claude_code:
        cc = dict(claude_e, type="stdio") if claude_e else None
        if add or CLAUDE_CODE_JSON.exists():
            set_server(CLAUDE_CODE_JSON, cc, "Claude Code")
    # Claude desktop — zwykły czat w apce (i czaty w chmurze połączone z tym Makiem)
    if add or CLAUDE_DESKTOP_JSON.exists():
        set_server(CLAUDE_DESKTOP_JSON, claude_e, "Claude (czat w apce)")
    # Antigravity 2.0 / IDE / CLI — jedna wspólna konfiguracja
    if add or GEMINI_MCP_JSON.exists():
        set_server(GEMINI_MCP_JSON, gemini_e, "Antigravity (2.0 / IDE / CLI)")

    set_rules(CLAUDE_RULES, add, "Claude")
    set_rules(GEMINI_RULES, add, "Gemini / Antigravity")


if __name__ == "__main__":
    main()
