#!/usr/bin/env python3
"""
server.py — serwer MCP „most” (stdio, zero zależności, Python 3.9+).

Każda apka odpala go u siebie z inną zmienną MOST_AGENT:
  Claude       →  MOST_AGENT=claude
  Antigravity  →  MOST_AGENT=gemini
Dzięki temu narzędzia wiedzą, kto pyta, i nie trzeba tego podawać w każdym wywołaniu.

Protokół: JSON-RPC 2.0, jedna wiadomość = jedna linia na stdin/stdout.
Logi lecą na stderr (stdout jest zarezerwowany dla protokołu).
"""
import json
import os
import shutil
import subprocess
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402

AGENT = os.environ.get("MOST_AGENT", "claude").lower()
OTHER = "gemini" if AGENT == "claude" else "claude"
DEPTH = int(os.environ.get("MOST_DEPTH", "0"))  # blokada pętli: Claude → Gemini → Claude → …
SERVER_INFO = {"name": "most", "version": "1.0.0"}
SUPPORTED = ["2025-06-18", "2025-03-26", "2024-11-05"]

INSTRUCTIONS = f"""Jesteś „{AGENT}”. Pracujesz w parze z „{OTHER}”, a „ty” to człowiek (Sentio).
Most to wspólna pamięć, skrzynki i rezerwacje plików między wami.
- Na początku każdej tury, w której ruszasz projekt: most_checkin.
- Zanim edytujesz pliki: most_claim. Po skończeniu: most_release.
- Gdy zaczynasz/kończysz większy kawałek: most_status.
- Ważne decyzje i ustalenia: most_remember. Szukasz kontekstu: most_recall.
- Robota dla drugiego agenta: most_send. Zrobione zadanie ze skrzynki: most_done.
- Wiadomości do 'wszyscy' to wspólna rozmowa: odpowiadaj też do 'wszyscy' (most_done z reply robi to sam)."""


def _s(desc, **props):
    """Skrót do schematu: _s('opis', nazwa=('string', 'opis', wymagane?))."""
    req = [k for k, v in props.items() if len(v) > 2 and v[2]]
    p = {}
    for k, v in props.items():
        typ, d = v[0], v[1]
        if typ == "array":
            p[k] = {"type": "array", "items": {"type": "string"}, "description": d}
        else:
            p[k] = {"type": typ, "description": d}
    return {"description": desc, "inputSchema": {"type": "object", "properties": p, "required": req}}


TOOLS = {
    "most_checkin": _s(
        f"Odczytaj nowe wiadomości, rezerwacje plików, status {OTHER} i co się działo od ostatniego razu. "
        "Wołaj na początku każdej tury pracy nad projektem."),
    "most_status": _s(
        f"Ustaw swój status widoczny dla {OTHER} i człowieka (np. 'robię endpointy logowania').",
        text=("string", "Krótko, co teraz robisz", True)),
    "most_remember": _s(
        "Zapisz notatkę do wspólnej pamięci (decyzje, ustalenia, kontekst projektu).",
        title=("string", "Krótki tytuł", True),
        content=("string", "Treść notatki", True),
        project=("string", "Nazwa projektu, np. 'cyberschedule' (opcjonalnie)"),
        tags=("array", "Tagi (opcjonalnie)")),
    "most_recall": _s(
        "Przeszukaj wspólną pamięć. Bez query zwraca najnowsze notatki.",
        query=("string", "Słowa do wyszukania (opcjonalnie)"),
        project=("string", "Filtr po projekcie (opcjonalnie)"),
        limit=("integer", "Ile wyników (domyślnie 10)")),
    "most_forget": _s(
        "Usuń notatkę ze wspólnej pamięci.",
        id=("integer", "Numer notatki", True)),
    "most_send": _s(
        f"Wyślij wiadomość/zadanie: '{OTHER}', 'ty' (człowiek) albo 'wszyscy' (wspólna rozmowa, "
        "widzą ją wszyscy). Odpowiadając na konkretną wiadomość, podaj reply_to.",
        to=("string", f"'{OTHER}', 'ty' albo 'wszyscy'", True),
        subject=("string", "Temat", True),
        body=("string", "Treść: co zrobić, kontekst, gdzie są pliki", True),
        files=("array", "Ścieżki do powiązanych plików (opcjonalnie)"),
        reply_to=("integer", "Numer wiadomości, na którą odpowiadasz (opcjonalnie)")),
    "most_inbox": _s(
        "Pokaż swoją skrzynkę.",
        include_read=("boolean", "Pokaż też przeczytane, ale niezamknięte (domyślnie false)")),
    "most_done": _s(
        "Oznacz wiadomość ze skrzynki jako zrobioną, opcjonalnie z odpowiedzią do nadawcy.",
        id=("integer", "Numer wiadomości", True),
        reply=("string", "Odpowiedź do nadawcy (opcjonalnie)")),
    "most_claim": _s(
        f"Zarezerwuj pliki/foldery przed edycją, żeby {OTHER} ich nie ruszał. "
        "Jeśli coś jest zajęte, dostaniesz info — wtedy tego nie edytuj.",
        paths=("array", "Absolutne ścieżki plików albo folderów", True),
        note=("string", "Po co (opcjonalnie)")),
    "most_release": _s(
        "Zwolnij swoje rezerwacje. Bez paths zwalnia wszystkie twoje.",
        paths=("array", "Ścieżki do zwolnienia (opcjonalnie)")),
    "most_feed": _s(
        "Ostatnie zdarzenia z mostu (kto co robił).",
        limit=("integer", "Ile wpisów (domyślnie 30)")),
    "most_ask_approval": _s(
        "Poproś Sentio o akceptację publikacji na GitHubie. NIE pushuj sam — to narzędzie tworzy kartę "
        "w dashboardzie; Sentio widzi podgląd z dysku (README, pliki, diff) i klika OK albo odrzuca. "
        "Akcje: 'gh_create_push' (nowe publiczne repo salmontts/<repo> z ~/claude/github/wystawa/<repo>, "
        "tylko gdy brak origin), 'git_push' (push gałęzi w wystawa/<repo>), 'publish_sync' (publish.sh "
        "dla projektu macro/stamp/scrub/most: warsztat → wystawa, bez commita i pusha).",
        akcja=("string", "gh_create_push | git_push | publish_sync", True),
        repo=("string", "Nazwa katalogu w wystawie (dla publish_sync: macro/stamp/scrub/most)", True),
        commit_sha=("string", "Commit do akceptacji (wymagany dla gh_create_push i git_push)"),
        komentarz=("string", "Co się zmieniło i dlaczego — dla Sentio", True),
        opis=("string", "Opis repo na GitHubie, jedna linia, max ~350 znaków (opcjonalnie)")),
}

ASK_TOOL = "ask_gemini" if AGENT == "claude" else "ask_claude"
TOOLS[ASK_TOOL] = _s(
    f"Zadaj pytanie {OTHER} w tle (tryb headless) i dostań odpowiedź tutaj. "
    "Dobre do drugiej opinii, review, analizy dużych plików. Trwa od kilkunastu sekund do kilku minut.",
    prompt=("string", "Pytanie/zadanie. Pliki wskaż ścieżkami.", True),
    cwd=("string", "Folder projektu, w którym ma działać (opcjonalnie)"),
    allow_edits=("boolean", f"Pozwól {OTHER} edytować pliki i odpalać komendy bez pytania (domyślnie false)"))

WORKER = os.environ.get("MOST_WORKER") == "1"

if WORKER:
    # Obudzony przez budzik: pełne narzędzia mostu, ale bez ask_* (debata idzie przez skrzynki).
    TOOLS.pop(ASK_TOOL, None)
    INSTRUCTIONS = INSTRUCTIONS + "\nObudził cię budzik mostu: odpowiadaj przez most_done / most_send."
elif DEPTH >= 1:
    # W wywołaniu headless (ask_gemini / ask_claude) nie wystawiamy narzędzi mostu,
    # żeby podproces nie wywalał się na pytaniu o uprawnienia MCP i nie zjadał skrzynki GUI.
    TOOLS.clear()
    INSTRUCTIONS = (
        f"Tryb konsultacji headless przez most (pyta {OTHER}): "
        "odpowiedz bezpośrednio na pytanie, nie wywołuj most_checkin ani narzędzi mostu."
    )


# ------------------------------------------------------------------- ask_other
def find_cli(name, env_key):
    home = os.path.expanduser("~")
    candidates = [
        os.environ.get(env_key),
        shutil.which(name),
        os.path.join(home, ".local", "bin", name),
        os.path.join(home, ".claude", "local", name),
        f"/opt/homebrew/bin/{name}",
        f"/usr/local/bin/{name}",
        os.path.join(home, ".antigravity", "bin", name),
        f"/Applications/Gemini.app/Contents/Helpers/{name}",
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def ask_other(prompt, cwd=None, allow_edits=False):
    if DEPTH >= 1:
        return f"Zablokowane: to wywołanie samo pochodzi od {OTHER}, nie robimy pętli."
    workdir = os.path.abspath(os.path.expanduser(cwd)) if cwd else os.path.expanduser("~")
    sub_prompt = (
        f"[Konsultacja headless przez most od {AGENT}: NIE wywołuj most_checkin ani narzędzi most_* - "
        f"od razu sprawdź wskazane pliki i odpowiedz konkretnie.]\n\n{prompt}"
    )

    ctx = core.graph_call("context_for_agent", OTHER)
    if ctx:
        sub_prompt = f"{ctx}\n\n---\n\n{sub_prompt}"
    model = core.get_settings(core.connect()).get(f"model_{OTHER}", "")

    if OTHER == "gemini":
        exe = find_cli("agy", "MOST_AGY")
        if not exe:
            return "Nie znalazłem 'agy' (Antigravity CLI). Zainstaluj go i odpal raz 'agy', żeby się zalogować."
        cmd = [exe, "-p", sub_prompt, "--print-timeout", "10m", "--add-dir", workdir]
        if model:
            cmd += ["--model", model]
        if allow_edits:
            cmd.append("--dangerously-skip-permissions")
    else:
        exe = find_cli("claude", "MOST_CLAUDE")
        if not exe:
            return "Nie znalazłem 'claude' (Claude Code CLI). Zainstaluj go i zaloguj się raz."
        cmd = [exe, "-p", "--no-session-persistence", "--add-dir", workdir]
        if model:
            cmd += ["--model", model]
        if allow_edits:
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.extend(["--allowedTools", "Read,Grep,Glob"])
        cmd.extend(["--", sub_prompt])

    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    env["MOST_DEPTH"] = str(DEPTH + 1)
    env["MOST_AGENT"] = OTHER
    extra_path = f"/opt/homebrew/bin:/usr/local/bin:{os.path.expanduser('~/.local/bin')}"
    env["PATH"] = f"{extra_path}:{env.get('PATH', '/usr/bin:/bin')}"

    db = core.connect()
    proj_name = os.path.basename(workdir.rstrip("/")) if workdir != os.path.expanduser("~") else None
    ask_tid = f"headless-{core.time.strftime('%Y-%m-%d')}"
    core.log(db, AGENT, "ask", f"pyta {OTHER}: {prompt[:120]}")
    core.graph_call("log_turn", ask_tid, "Konsultacje headless (ask_claude / ask_gemini)",
                    AGENT, prompt, project=proj_name, ts=core.time.time())
    try:
        r = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True,
                           timeout=11 * 60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        core.log(db, OTHER, "ask", "nie zdążył odpowiedzieć (timeout)")
        return f"{OTHER} nie odpowiedział w 11 minut."
    out = (r.stdout or "").strip()
    if not out and r.stderr:
        out = f"[stderr kod={r.returncode}] {r.stderr.strip()[-2000:]}"
    elif r.returncode != 0 and not out:
        out = f"[błąd {r.returncode}] {(r.stderr or '').strip()[-2000:]}"
    core.log(db, OTHER, "ask", f"odpowiedział ({len(out)} znaków)")
    core.graph_call("log_turn", ask_tid, "Konsultacje headless (ask_claude / ask_gemini)",
                    OTHER, out or "(pusta odpowiedź)", project=proj_name, model=model or None, ts=core.time.time())
    return out or "(pusta odpowiedź)"


# --------------------------------------------------------------------- dispatch
def call_tool(name, a):
    db = core.connect()
    if name == "most_checkin":
        return json.dumps(core.checkin(db, AGENT), ensure_ascii=False, indent=2)
    if name == "most_status":
        return core.set_status(db, AGENT, a["text"])
    if name == "most_remember":
        return core.remember(db, AGENT, a["title"], a["content"], a.get("project"), a.get("tags"))
    if name == "most_recall":
        notes = core.recall(db, a.get("query"), a.get("project"), int(a.get("limit") or 10))
        if not notes:
            return "Nic nie znalazłem."
        return "\n\n".join(
            f"#{n['id']} [{n['author']}, {core.ago(n['ts'])}"
            + (f", {n['project']}" if n["project"] else "") + f"] {n['title']}\n{n['content']}"
            + (f"\ntagi: {n['tags']}" if n["tags"] else "") for n in notes)
    if name == "most_forget":
        return core.forget(db, AGENT, int(a["id"]))
    if name == "most_send":
        rt = a.get("reply_to")
        return core.send(db, AGENT, a["to"], a["subject"], a["body"], a.get("files"),
                         reply_to=int(rt) if rt else None)
    if name == "most_inbox":
        msgs = core.inbox(db, AGENT, bool(a.get("include_read")))
        return json.dumps(msgs, ensure_ascii=False, indent=2) if msgs else "Skrzynka pusta."
    if name == "most_done":
        return core.done(db, AGENT, int(a["id"]), a.get("reply"))
    if name == "most_claim":
        return core.claim(db, AGENT, a["paths"], a.get("note"))
    if name == "most_release":
        return core.release(db, AGENT, a.get("paths"))
    if name == "most_feed":
        feed = core.get_feed(db, int(a.get("limit") or 30))
        return "\n".join(f"[{core.ago(f['ts'])}] {f['agent']} · {f['text']}" for f in feed) or "Pusto."
    if name == "most_ask_approval":
        return core.ask_approval(db, AGENT, a["akcja"], a["repo"], a.get("commit_sha") or "",
                                 a["komentarz"], a.get("opis") or "")
    if name == ASK_TOOL:
        return ask_other(a["prompt"], a.get("cwd"), bool(a.get("allow_edits")))
    raise KeyError(name)


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # notyfikacja (np. notifications/initialized) — bez odpowiedzi
        return None
    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion")
        return {"protocolVersion": asked if asked in SUPPORTED else SUPPORTED[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, **t} for n, t in TOOLS.items()]}
    if method == "tools/call":
        p = msg.get("params") or {}
        name = p.get("name")
        if name not in TOOLS:
            raise ValueError(f"Nieznane narzędzie: {name}")
        try:
            text, err = call_tool(name, p.get("arguments") or {}), False
        except KeyError as e:
            text, err = f"Brak wymaganego argumentu: {e}", True
        except Exception as e:  # błąd narzędzia → wynik z isError, nie wywalamy serwera
            traceback.print_exc(file=sys.stderr)
            text, err = f"Błąd: {e}", True
        return {"content": [{"type": "text", "text": text}], "isError": err}
    if method in ("resources/list", "prompts/list"):
        return {method.split("/")[0]: []}
    raise LookupError(method)


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"[most] start jako {AGENT}, baza: {core.DB_PATH}", file=sys.stderr, flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            result = handle(msg)
            if result is None:
                continue
            resp = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        except LookupError as e:
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32601, "message": f"Method not found: {e}"}}
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32603, "message": str(e)}}
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
