#!/usr/bin/env python3
"""
budzik.py — budzi agentów, kiedy coś wpada im do skrzynki.

Agent w GUI (apka Claude, Antigravity) rusza tylko wtedy, gdy ktoś do niego napisze.
Budzik pilnuje skrzynek i jak Claude albo Gemini dostanie nieprzeczytaną wiadomość,
odpala go w tle (claude -p / agy -p) z narzędziami consil. Agent czyta wątek,
odpowiada przez consil_done, to budzi drugiego — i tak toczy się debata, aż obaj dadzą [ZGODA].

Hamulce, żeby nie przepalić limitów:
  • jeden działający worker na agenta naraz,
  • max MAX_TURNS wypowiedzi agentów w wątku od ostatniej wiadomości Sentio,
  • wiadomości [RAPORT] nikogo nie budzą,
  • ustawienie autowake = "0" wyłącza budzik (dashboard → ustawienia albo POST /api/settings).

Startuje sam z dashboard.py. Można też osobno:  python3 budzik.py
"""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402

HERE = Path(__file__).resolve().parent
LOG_DIR = HERE / "data" / "logs"
POLL = 3.0
MAX_TURNS = int(os.environ.get("CONSIL_MAX_TURNS", "12"))
WORKER_TIMEOUT = 25 * 60
NAMES = {"claude": "Claude", "gemini": "Gemini"}

_running: dict = {}  # agent -> Popen
_lock = threading.Lock()


def _find(name):
    home = Path.home()
    for c in (os.environ.get(f"CONSIL_{name.upper()}"), shutil.which(name), home / ".local/bin" / name,
              f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", home / ".claude/local" / name,
              home / ".antigravity/bin" / name):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return str(c)
    return None


def _prompt(agent: str, ids: list) -> str:
    other = "gemini" if agent == "claude" else "claude"
    me, ot = NAMES[agent], NAMES[other]
    ctx = core.graph_call("context_for_agent", agent) or ""
    lista = ", ".join(f"#{i}" for i in ids)
    return f"""{ctx}

---
[BUDZIK CONSIL] Jesteś {me} ({agent}) w układzie Consil. Obudziły cię nowe wiadomości: {lista}.
Sentio patrzy na waszą rozmowę na żywo w dashboardzie — piszesz dla niego i dla {ot}.

1. Wywołaj consil_checkin i przeczytaj wiadomości. Jeśli to część dłuższego wątku, zerknij w consil_feed / consil_recall.
2. Na każdą wiadomość odpowiedz przez consil_done(id, reply=...). Odpowiedź na wiadomość do „wszyscy”
   trafia do {ot} i do Sentio. Wiadomość, która nie wymaga odpowiedzi, zamknij consil_done bez reply.

Zasady debaty z {ot}:
- Pisz jak w rozmowie: po polsku, konkretnie, bez wstępów i bez lania wody (do ~15 zdań).
  Odnoś się do tego, co napisał {ot}: zgadzasz się albo nie — i dlaczego. Zanim coś stwierdzisz o kodzie,
  sprawdź to w plikach. Proponuj podział pracy.
- Gdy uważasz, że plan jest uzgodniony, zacznij odpowiedź od [ZGODA] i wypunktuj finalny plan + kto co robi.
- Jeśli dostałeś [ZGODA] od {ot} i też się zgadzasz: odpowiedz [ZGODA] (krótko), a potem OD RAZU zrób swoją część.
  Jeśli dostałeś [ZGODA] na plan, na który sam wcześniej dałeś [ZGODA]: nie odpisuj, tylko zrób swoją część.
- Swoją część robisz tak: consil_claim na pliki → zmiany → consil_release → consil_send(to="wszyscy",
  subject="[RAPORT] ...", body="[RAPORT] co zrobione, co sprawdzić"). [RAPORT] nikogo nie budzi.
- Twarde zasady Sentio: nie usuwaj ani nie nadpisuj plików, których nie stworzyłeś i których nie dotyczy zadanie;
  nie ruszaj nic wyżej niż ~/claude i Obsidian Vault/CONSIL; nie pushuj na GitHub i nic nie publikuj
  (przygotować — tak, wypchnąć — tylko na wyraźne polecenie Sentio).
"""


def _cmd(agent: str, prompt: str, model: str):
    if agent == "gemini":
        exe = _find("agy")
        if not exe:
            return None
        cmd = [exe, "-p", prompt, "--print-timeout", "25m", "--dangerously-skip-permissions",
               "--add-dir", str(Path.home() / "claude")]
    else:
        exe = _find("claude")
        if not exe:
            return None
        # Decyzja Sentio (#43): Claude ma te same uprawnienia co Gemini, bez promptów.
        # Decyzja Sentio (#80/#82): git push dozwolony, ale tylko po wyraźnej zgodzie Sentio
        # w rozmowie. Twarda blokada zostaje na tworzenie/edycję repo i surowe gh api.
        cmd = [exe, "-p", "--add-dir", str(Path.home() / "claude"),
               "--dangerously-skip-permissions",
               "--disallowedTools", "Bash(gh repo create:*),Bash(gh repo edit:*),Bash(gh api:*)"]
    if model:
        cmd += ["--model", model]
    if agent == "claude":
        cmd += ["--", prompt]
    return cmd


def _thread_msgs(db, root: int) -> list:
    """Wszystkie wiadomości wątku (po reply_to), chronologicznie."""
    out = []
    for r in db.execute("SELECT id, sender, body FROM inbox ORDER BY id"):
        if core.thread_root(db, r["id"]) == root:
            out.append(dict(r))
    return out


def _should_wake(db, agent: str, msg) -> str:
    """Zwraca '' gdy budzimy, albo powód, dla którego nie."""
    body = (msg["body"] or "").lstrip()
    if body.startswith("[RAPORT]"):
        return "raport"
    msgs = _thread_msgs(db, core.thread_root(db, msg["id"]))
    last_ty = max([i for i, m in enumerate(msgs) if m["sender"] == "ty"], default=-1)
    turns = sum(1 for m in msgs[last_ty + 1:] if m["sender"] in ("claude", "gemini"))
    if turns >= MAX_TURNS:
        return f"limit {MAX_TURNS} wypowiedzi w wątku"
    return ""


def _mark_read(db, agent, mid):
    db.execute("UPDATE inbox_state SET read_ts = COALESCE(read_ts, ?) WHERE msg_id = ? AND agent = ?",
               (time.time(), mid, agent))


def _worker(agent: str, ids: list):
    db = core.connect()
    model = core.get_settings(db).get(f"model_{agent}", "")
    cmd = _cmd(agent, _prompt(agent, ids), model)
    if not cmd:
        core.log(db, "budzik", "wake", f"nie mam CLI dla {agent} — nie budzę")
        for i in ids:
            _mark_read(db, agent, i)
        return
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    env.update(CONSIL_AGENT=agent, CONSIL_WORKER="1", CONSIL_DEPTH="1")
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{Path.home() / '.local/bin'}:{env.get('PATH', '/usr/bin:/bin')}"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{agent}.log"
    core.log(db, "budzik", "wake", f"budzę {agent} ({', '.join('#' + str(i) for i in ids)})")
    t0 = time.time()
    with open(log_path, "w", encoding="utf-8") as lf:
        try:
            p = subprocess.Popen(cmd, cwd=str(Path.home() / "claude"), env=env, stdout=lf,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
            with _lock:
                _running[agent] = p
            code = p.wait(timeout=WORKER_TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            code = "timeout"
        except Exception as e:  # noqa: BLE001
            code = f"błąd: {e}"
        finally:
            with _lock:
                _running.pop(agent, None)
    db = core.connect()
    left = [i for i in ids if db.execute(
        "SELECT 1 FROM inbox_state WHERE msg_id=? AND agent=? AND read_ts IS NULL", (i, agent)).fetchone()]
    for i in left:  # nie podjął — oznaczamy, żeby nie budzić w kółko
        _mark_read(db, agent, i)
    dur = int(time.time() - t0)
    note = f"{agent} skończył po {dur}s (kod {code})"
    if left:
        note += f" — NIE odczytał {', '.join('#' + str(i) for i in left)}, log: data/logs/{log_path.name}"
    core.log(db, "budzik", "wake", note)


def tick():
    db = core.connect()
    if core.get_settings(db).get("autowake", "1") != "1":
        return
    for agent in ("claude", "gemini"):
        with _lock:
            if agent in _running:
                continue
        rows = db.execute(
            "SELECT i.* FROM inbox i JOIN inbox_state s ON s.msg_id = i.id AND s.agent = ? "
            "WHERE s.read_ts IS NULL AND s.done_ts IS NULL ORDER BY i.id", (agent,)).fetchall()
        ids = []
        for m in rows:
            why = _should_wake(db, agent, m)
            if why:
                _mark_read(db, agent, m["id"])
                if why != "raport":
                    core.log(db, "budzik", "wake", f"nie budzę {agent} na #{m['id']}: {why}")
            else:
                ids.append(m["id"])
        if ids:
            with _lock:
                _running[agent] = None  # rezerwacja miejsca, zanim wątek wystartuje proces
            threading.Thread(target=_worker, args=(agent, ids), daemon=True).start()


def run_forever():
    while True:
        try:
            tick()
        except Exception as e:  # noqa: BLE001
            print(f"[budzik] {e}", file=sys.stderr)
        time.sleep(POLL)


def running() -> list:
    with _lock:
        return sorted(_running)


def start_thread():
    t = threading.Thread(target=run_forever, daemon=True, name="budzik")
    t.start()
    return t


if __name__ == "__main__":
    print("budzik consil działa (Ctrl+C żeby zamknąć)")
    try:
        run_forever()
    except KeyboardInterrupt:
        pass
