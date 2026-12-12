"""
core.py — wspólny rdzeń consil (SQLite).

Używają go: server.py (MCP dla Claude i Gemini) oraz dashboard.py (podgląd na żywo).
Każdy agent odpala WŁASNY proces server.py, ale wszystkie piszą do jednej bazy
data/consil.db — dzięki temu pamięć, skrzynki i rezerwacje są wspólne.

v2: skrzynka „wszyscy” (stan przeczytania/zamknięcia osobno per agent w inbox_state),
wątki (reply_to), ustawienia (modele dla ask_*).
"""
import json
import os
import sqlite3
import time
from pathlib import Path

# Zgodność wstecz: stare zmienne MOST_* (sprzed rename na consil) działają dalej,
# o ile nie ma nowszej CONSIL_* o tej samej nazwie.
for _k, _v in list(os.environ.items()):
    if _k.startswith("MOST_") and "CONSIL_" + _k[5:] not in os.environ:
        os.environ["CONSIL_" + _k[5:]] = _v

HERE = Path(__file__).resolve().parent
# Stara instalacja (sprzed rename) ma bazę data/most.db: zostaje, jak jest. Świeży klon dostaje consil.db.
_DB_NAME = "most.db" if (HERE / "data" / "most.db").exists() else "consil.db"
DB_PATH = Path(os.environ.get("CONSIL_DB", HERE / "data" / _DB_NAME))

PARTICIPANTS = ("claude", "gemini", "ty")
RECIPIENTS = PARTICIPANTS + ("wszyscy",)
CLAIM_TTL = 30 * 60  # rezerwacja pliku wygasa po 30 min, żeby nic nie wisiało wiecznie

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, author TEXT NOT NULL,
  project TEXT, title TEXT NOT NULL, content TEXT NOT NULL, tags TEXT
);
CREATE TABLE IF NOT EXISTS inbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, files TEXT,
  read_ts REAL, done_ts REAL
);
CREATE TABLE IF NOT EXISTS inbox_state (
  msg_id INTEGER NOT NULL, agent TEXT NOT NULL,
  read_ts REAL, done_ts REAL,
  PRIMARY KEY (msg_id, agent)
);
CREATE TABLE IF NOT EXISTS claims (
  path TEXT PRIMARY KEY, agent TEXT NOT NULL, note TEXT, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS feed (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, agent TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS status (
  agent TEXT PRIMARY KEY, text TEXT NOT NULL, ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, agent TEXT NOT NULL,
  akcja TEXT NOT NULL, repo TEXT NOT NULL, sha TEXT,
  opis TEXT, komentarz TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  wynik TEXT, uwagi TEXT, decided_ts REAL
);
"""

SETTINGS_DEFAULTS = {"model_gemini": "", "model_claude": "", "autowake": "1"}

_migrated = False


# ------------------------------------------------------------- graf (Obsidian)
def graph_call(fn: str, *args, **kw):
    """Woła funkcję z graph.py (pamięć grafowa w Obsidianie, pisze ją Gemini).
    Nigdy nie wywala consil: brak pliku albo błąd w grafie = cicho pomijamy (log na stderr)."""
    try:
        import graph  # noqa: WPS433 — leniwy import, graph.py może jeszcze nie istnieć
        return getattr(graph, fn)(*args, **kw)
    except Exception as e:  # pragma: no cover
        import sys
        print(f"[consil] graph.{fn}: {e}", file=sys.stderr)
        return None


def thread_root(db, msg_id) -> int:
    seen = set()
    cur = msg_id
    while cur and cur not in seen:
        seen.add(cur)
        r = db.execute("SELECT reply_to FROM inbox WHERE id = ?", (cur,)).fetchone()
        if not r or not r["reply_to"]:
            return cur
        cur = r["reply_to"]
    return msg_id


def _migrate(db):
    """Idempotentnie: kolumna reply_to + przeniesienie starych stanów skrzynki do inbox_state."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(inbox)")}
    if "reply_to" not in cols:
        db.execute("ALTER TABLE inbox ADD COLUMN reply_to INTEGER")
    db.execute(
        "INSERT OR IGNORE INTO inbox_state(msg_id, agent, read_ts, done_ts) "
        "SELECT id, recipient, read_ts, done_ts FROM inbox WHERE recipient IN ('claude','gemini','ty')")


def connect() -> sqlite3.Connection:
    global _migrated
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(DB_PATH), timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    # WAL = kilka procesów (Claude, Gemini, dashboard) może czytać i pisać naraz
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    db.executescript(SCHEMA)
    if not _migrated:
        _migrate(db)
        _migrated = True
    return db


def rows(cur) -> list:
    return [dict(r) for r in cur.fetchall()]


def ago(ts: float) -> str:
    s = int(time.time() - ts)
    if s < 60:
        return f"{s}s temu"
    if s < 3600:
        return f"{s // 60} min temu"
    if s < 86400:
        return f"{s // 3600} h temu"
    return f"{s // 86400} d temu"


def norm_path(p: str) -> str:
    return os.path.normpath(os.path.expanduser(p.strip()))


# ---------------------------------------------------------------- feed / status
def log(db, agent: str, kind: str, text: str) -> None:
    db.execute("INSERT INTO feed(ts, agent, kind, text) VALUES (?,?,?,?)",
               (time.time(), agent, kind, text))
    # feed trzyma ostatnie 2000 wpisów, starsze lecą
    db.execute("DELETE FROM feed WHERE id <= (SELECT MAX(id) FROM feed) - 2000")


def set_status(db, agent: str, text: str) -> str:
    db.execute("INSERT INTO status(agent, text, ts) VALUES (?,?,?) "
               "ON CONFLICT(agent) DO UPDATE SET text=excluded.text, ts=excluded.ts",
               (agent, text, time.time()))
    log(db, agent, "status", text)
    return f"Status ustawiony: {text}"


def get_feed(db, limit: int = 30, since_id: int = 0) -> list:
    return list(reversed(rows(db.execute(
        "SELECT * FROM feed WHERE id > ? ORDER BY id DESC LIMIT ?", (since_id, limit)))))


# -------------------------------------------------------------------- settings
def get_settings(db) -> dict:
    out = dict(SETTINGS_DEFAULTS)
    for r in db.execute("SELECT key, value FROM settings"):
        out[r["key"]] = r["value"]
    return out


def set_settings(db, changes: dict) -> dict:
    for k, v in changes.items():
        if k in SETTINGS_DEFAULTS and isinstance(v, str):
            db.execute("INSERT INTO settings(key, value) VALUES (?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v.strip()))
            log(db, "ty", "settings", f"{k} = {v.strip() or 'domyślny'}")
    return get_settings(db)


# ---------------------------------------------------------------------- memory
def remember(db, agent, title, content, project=None, tags=None) -> str:
    tags_s = ",".join(t.strip() for t in (tags or []) if t.strip()) or None
    cur = db.execute(
        "INSERT INTO memory(ts, author, project, title, content, tags) VALUES (?,?,?,?,?,?)",
        (time.time(), agent, project, title, content, tags_s))
    log(db, agent, "memory", f"zapisał notatkę #{cur.lastrowid}: {title}")
    graph_call("sync_memory_note", cur.lastrowid, agent, title, content,
               project=project, tags=tags, ts=time.time())
    return f"Zapisane jako notatka #{cur.lastrowid}."


def recall(db, query=None, project=None, limit=10) -> list:
    sql, args = "SELECT * FROM memory WHERE 1=1", []
    if project:
        sql += " AND project = ?"
        args.append(project)
    if query:
        for word in query.split():
            sql += " AND (title LIKE ? OR content LIKE ? OR tags LIKE ?)"
            args += [f"%{word}%"] * 3
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return rows(db.execute(sql, args))


def forget(db, agent, note_id: int) -> str:
    cur = db.execute("DELETE FROM memory WHERE id = ?", (note_id,))
    if cur.rowcount:
        log(db, agent, "memory", f"usunął notatkę #{note_id}")
        graph_call("remove_memory_note", note_id)
        return f"Notatka #{note_id} usunięta."
    return f"Nie ma notatki #{note_id}."


# ----------------------------------------------------------------------- inbox
def _targets(sender: str, recipient: str) -> list:
    """Kto dostaje wiadomość do skrzynki. „wszyscy” = obaj agenci (bez nadawcy)."""
    if recipient == "wszyscy":
        return [a for a in ("claude", "gemini") if a != sender]
    return [recipient]


def send(db, sender, recipient, subject, body, files=None, reply_to=None) -> str:
    recipient = (recipient or "").lower().strip()
    if recipient not in RECIPIENTS:
        return f"Nieznany odbiorca '{recipient}'. Dozwoleni: {', '.join(RECIPIENTS)}"
    if recipient == sender:
        return "Nie wysyłaj wiadomości do siebie."
    cur = db.execute(
        "INSERT INTO inbox(ts, sender, recipient, subject, body, files, reply_to) VALUES (?,?,?,?,?,?,?)",
        (time.time(), sender, recipient, subject or "", body, json.dumps(files or []), reply_to))
    mid = cur.lastrowid
    for t in _targets(sender, recipient):
        db.execute("INSERT OR IGNORE INTO inbox_state(msg_id, agent) VALUES (?,?)", (mid, t))
    label = subject or (body[:60] + ("…" if len(body) > 60 else ""))
    log(db, sender, "inbox", f"→ {recipient}: {label}")
    root = thread_root(db, mid)
    root_subj = db.execute("SELECT subject FROM inbox WHERE id = ?", (root,)).fetchone()["subject"]
    graph_call("log_turn", f"watek-{root}", root_subj or label, sender, body, ts=time.time())
    return f"Wysłane do {recipient} (wiadomość #{mid})."


def _msg(row) -> dict:
    m = dict(row)
    m["files"] = json.loads(m.get("files") or "[]")
    return m


def inbox(db, agent, include_read=False, limit=20) -> list:
    sql = ("SELECT i.*, s.read_ts AS my_read, s.done_ts AS my_done FROM inbox i "
           "JOIN inbox_state s ON s.msg_id = i.id AND s.agent = ? WHERE s.done_ts IS NULL")
    if not include_read:
        sql += " AND s.read_ts IS NULL"
    msgs = [_msg(r) for r in db.execute(sql + " ORDER BY i.id LIMIT ?", (agent, limit))]
    now = time.time()
    for m in msgs:
        if m["my_read"] is None:
            db.execute("UPDATE inbox_state SET read_ts = ? WHERE msg_id = ? AND agent = ?",
                       (now, m["id"], agent))
        for k in ("read_ts", "done_ts", "my_read", "my_done"):
            m.pop(k, None)
    return msgs


def done(db, agent, msg_id: int, reply=None) -> str:
    row = db.execute("SELECT * FROM inbox WHERE id = ?", (msg_id,)).fetchone()
    st = db.execute("SELECT 1 FROM inbox_state WHERE msg_id = ? AND agent = ?", (msg_id, agent)).fetchone()
    if not row or not st:
        return f"Nie ma wiadomości #{msg_id} w twojej skrzynce."
    now = time.time()
    db.execute("UPDATE inbox_state SET done_ts = ?, read_ts = COALESCE(read_ts, ?) "
               "WHERE msg_id = ? AND agent = ?", (now, now, msg_id, agent))
    log(db, agent, "inbox", f"zamknął #{msg_id}" + (f": {row['subject']}" if row["subject"] else ""))
    out = f"Wiadomość #{msg_id} oznaczona jako zrobiona."
    if reply:
        # odpowiedź na „wszyscy” leci znowu do wszystkich, żeby rozmowa była wspólna
        to = "wszyscy" if row["recipient"] == "wszyscy" else row["sender"]
        subj = row["subject"]
        subj = f"Re: {subj}" if subj and not subj.startswith("Re:") else subj
        out += " " + send(db, agent, to, subj, reply, reply_to=msg_id)
    return out


def done_all(db, msg_id: int, agent=None) -> int:
    """Zamknięcie z dashboardu: bez agent zamyka wszystkim, którzy jeszcze nie zamknęli."""
    now = time.time()
    sql = "UPDATE inbox_state SET done_ts = ?, read_ts = COALESCE(read_ts, ?) WHERE msg_id = ? AND done_ts IS NULL"
    args = [now, now, msg_id]
    if agent:
        sql += " AND agent = ?"
        args.append(agent)
    n = db.execute(sql, args).rowcount
    if n:
        log(db, "ty", "inbox", f"zamknął #{msg_id}" + (f" za {agent}" if agent else ""))
    return n


def thread(db, limit=150) -> list:
    msgs = [_msg(r) for r in db.execute(
        "SELECT * FROM (SELECT * FROM inbox ORDER BY id DESC LIMIT ?) ORDER BY id", (limit,))]
    if not msgs:
        return []
    ids = [m["id"] for m in msgs]
    states = {}
    q = "SELECT * FROM inbox_state WHERE msg_id IN (%s)" % ",".join("?" * len(ids))
    for s in db.execute(q, ids):
        states.setdefault(s["msg_id"], {})[s["agent"]] = {"read_ts": s["read_ts"], "done_ts": s["done_ts"]}
    for m in msgs:
        m.pop("read_ts", None)
        m.pop("done_ts", None)
        m["state"] = states.get(m["id"], {})
    return msgs


def unread_counts(db) -> dict:
    return {r["agent"]: r["n"] for r in db.execute(
        "SELECT agent, COUNT(*) n FROM inbox_state WHERE read_ts IS NULL AND done_ts IS NULL GROUP BY agent")}


# ---------------------------------------------------------------------- claims
def _expire(db):
    db.execute("DELETE FROM claims WHERE ts < ?", (time.time() - CLAIM_TTL,))


def claim(db, agent, paths, note=None) -> str:
    _expire(db)
    ok, taken = [], []
    for p in paths:
        p = norm_path(p)
        row = db.execute("SELECT * FROM claims WHERE path = ?", (p,)).fetchone()
        if row and row["agent"] != agent:
            taken.append(f"{p} (zajęte przez {row['agent']}, {ago(row['ts'])}"
                         + (f" — {row['note']}" if row["note"] else "") + ")")
            continue
        db.execute("INSERT INTO claims(path, agent, note, ts) VALUES (?,?,?,?) "
                   "ON CONFLICT(path) DO UPDATE SET note=excluded.note, ts=excluded.ts",
                   (p, agent, note, time.time()))
        ok.append(p)
    if ok:
        log(db, agent, "claim", "rezerwuje: " + ", ".join(ok) + (f" ({note})" if note else ""))
    out = []
    if ok:
        out.append("Zarezerwowane: " + ", ".join(ok))
    if taken:
        out.append("ZAJĘTE, nie ruszaj: " + "; ".join(taken))
    return "\n".join(out) or "Nic nie podano."


def release(db, agent, paths=None) -> str:
    if not paths:
        cur = db.execute("DELETE FROM claims WHERE agent = ?", (agent,))
        if cur.rowcount:
            log(db, agent, "claim", f"zwolnił wszystkie rezerwacje ({cur.rowcount})")
        return f"Zwolniono {cur.rowcount} rezerwacji."
    freed = []
    for p in paths:
        p = norm_path(p)
        if db.execute("DELETE FROM claims WHERE path = ? AND agent = ?", (p, agent)).rowcount:
            freed.append(p)
    if freed:
        log(db, agent, "claim", "zwolnił: " + ", ".join(freed))
    return "Zwolnione: " + (", ".join(freed) if freed else "nic (to nie były twoje rezerwacje)")


def get_claims(db) -> list:
    _expire(db)
    return rows(db.execute("SELECT * FROM claims ORDER BY ts DESC"))


# ------------------------------------------------------------------- approvals
# Agent prosi o publikację, Sentio klika w dashboardzie, wykonuje dashboard.py.
# Podgląd i wykonanie zawsze z dysku (WYSTAWA/<repo>), nigdy z tekstu od agenta.
WYSTAWA = Path(os.environ.get("CONSIL_WYSTAWA", Path.home() / "claude" / "github" / "wystawa"))
WARSZTAT = Path(os.environ.get("CONSIL_WARSZTAT", Path.home() / "claude"))
GH_OWNER = "salmontts"
APPROVAL_ACTIONS = ("gh_create_push", "git_push", "publish_sync")
PUBLISH_PROJECTS = ("macro", "stamp", "scrub", "consil")  # musi się zgadzać z cel_dla() w publish.sh
APPROVAL_STATUSES = ("pending", "running", "done", "rejected", "error")


def _clean_line(s, limit):
    return " ".join(str(s or "").split())[:limit]


def ask_approval(db, agent, akcja, repo, sha="", komentarz="", opis="") -> str:
    import re
    import subprocess
    akcja = (akcja or "").strip()
    repo = (repo or "").strip()
    sha = (sha or "").strip().lower()
    if akcja not in APPROVAL_ACTIONS:
        return f"Nieznana akcja '{akcja}'. Dozwolone: {', '.join(APPROVAL_ACTIONS)}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", repo) or ".." in repo:
        return f"Zła nazwa repo '{repo}' (sama nazwa katalogu, bez ścieżek)."
    if akcja == "publish_sync":
        if repo not in PUBLISH_PROJECTS:
            return f"publish_sync zna tylko projekty: {', '.join(PUBLISH_PROJECTS)}"
        sha = ""
    else:
        d = WYSTAWA / repo
        if not (d / ".git").is_dir():
            return f"Brak repo gita w wystawie: {d}"
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            return "Podaj commit_sha (hex, 7-40 znaków) — Sentio akceptuje konkretny commit."
        r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(d), "rev-parse",
                            "--verify", "--quiet", sha + "^{commit}"],
                           capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            return f"Nie ma commita {sha} w {repo}."
        sha = r.stdout.strip()
    dup = db.execute("SELECT id FROM approvals WHERE akcja = ? AND repo = ? AND status IN ('pending','running')",
                     (akcja, repo)).fetchone()
    if dup:
        return f"Już czeka wniosek #{dup['id']} ({akcja} {repo}). Poczekaj na decyzję Sentio."
    cur = db.execute(
        "INSERT INTO approvals(ts, agent, akcja, repo, sha, opis, komentarz) VALUES (?,?,?,?,?,?,?)",
        (time.time(), agent, akcja, repo, sha, _clean_line(opis, 350), str(komentarz or "")[:4000]))
    log(db, agent, "approval", f"prosi o akceptację #{cur.lastrowid}: {akcja} {repo}"
        + (f" @ {sha[:8]}" if sha else ""))
    return (f"Wniosek #{cur.lastrowid} ({akcja} {repo}) czeka na akceptację Sentio w dashboardzie. "
            "Nic nie zostało wypchnięte. Wynik dostaniesz jako [RAPORT] (albo wiadomość, jeśli odrzuci z uwagami / będzie błąd). "
            "Nie ruszaj repo do decyzji — zmiana HEAD albo brudne drzewo zablokują wykonanie.")


def get_approval(db, aid: int):
    r = db.execute("SELECT * FROM approvals WHERE id = ?", (aid,)).fetchone()
    return dict(r) if r else None


def list_approvals(db, limit=30) -> list:
    return rows(db.execute(
        "SELECT id, agent, ts, akcja, repo, sha, opis, komentarz, status, wynik, uwagi, decided_ts "
        "FROM approvals ORDER BY (status IN ('pending','running')) DESC, id DESC LIMIT ?", (limit,)))


def set_approval(db, aid: int, status: str, wynik=None, uwagi=None, only_from=None) -> bool:
    """Zmiana statusu; only_from = atomowe przejście (np. pending → running tylko raz)."""
    sql = "UPDATE approvals SET status = ?, wynik = COALESCE(?, wynik), uwagi = COALESCE(?, uwagi), decided_ts = ? WHERE id = ?"
    args = [status, wynik, uwagi, time.time(), aid]
    if only_from:
        sql += " AND status = ?"
        args.append(only_from)
    return db.execute(sql, args).rowcount == 1


# ---------------------------------------------------------------------- checkin
def checkin(db, agent) -> dict:
    """Wszystko, co agent powinien wiedzieć na początku tury — jednym strzałem."""
    other = "gemini" if agent == "claude" else "claude"
    last_seen = db.execute(
        "SELECT MAX(id) FROM feed WHERE agent = ? AND kind = 'checkin'", (agent,)).fetchone()[0] or 0
    news = [f for f in get_feed(db, 25, last_seen) if f["agent"] != agent and f["kind"] != "checkin"]
    st = db.execute("SELECT * FROM status WHERE agent = ?", (other,)).fetchone()
    result = {
        "ty_jestes": agent,
        "nowe_wiadomosci": inbox(db, agent),
        "rezerwacje": get_claims(db),
        f"status_{other}": (f"{st['text']} ({ago(st['ts'])})" if st else "brak"),
        "co_sie_dzialo_od_ostatniego_checkin": [
            f"[{ago(f['ts'])}] {f['agent']}: {f['text']}" for f in news],
    }
    log(db, agent, "checkin", "checkin")
    return result
