#!/usr/bin/env python3
"""
dashboard.py — podgląd mostu na żywo: http://127.0.0.1:7777  (v2)
Rozmowa Claude ⇄ Gemini ⇄ ty (pełne wiadomości), skrzynka „wszyscy”,
rezerwacje, pamięć, wybór modeli dla ask_gemini / ask_claude.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402
import budzik  # noqa: E402

PORT = int(os.environ.get("MOST_PORT", "7777"))
HERE = Path(__file__).resolve().parent
VAULT_DIR = Path(os.environ.get("MOST_VAULT", Path.home() / "Documents" / "Obsidian Vault" / "MOST"))

CLAUDE_MODELS = [
    {"id": "", "label": "domyślny"},
    {"id": "opus", "label": "Opus"},
    {"id": "sonnet", "label": "Sonnet"},
    {"id": "haiku", "label": "Haiku"},
]
_models_cache = {"ts": 0.0, "data": None}
_models_lock = threading.Lock()


def _find(name):
    home = Path.home()
    for c in (shutil.which(name), home / ".local/bin" / name, f"/opt/homebrew/bin/{name}",
              f"/usr/local/bin/{name}", home / ".antigravity/bin" / name):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return str(c)
    return None


def gemini_models() -> list:
    out = [{"id": "", "label": "domyślny"}]
    exe = _find("agy")
    if not exe:
        return out
    try:
        r = subprocess.run([exe, "models"], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except Exception:
        return out
    seen = set()
    for line in (r.stdout or "").splitlines():
        m = re.search(r"\b(gemini-[a-z0-9.\-]+)\b", line)
        if not m or m.group(1) in seen:
            continue
        mid = m.group(1)
        seen.add(mid)
        rest = line.replace(mid, "").strip(" \t-–→|:*")
        label = re.sub(r"\s{2,}", " ", rest).strip().strip('"') or mid
        out.append({"id": mid, "label": label})
    return out


def models(refresh=False) -> dict:
    with _models_lock:
        if refresh or not _models_cache["data"] or time.time() - _models_cache["ts"] > 600:
            _models_cache["data"] = {"gemini": gemini_models(), "claude": CLAUDE_MODELS}
            _models_cache["ts"] = time.time()
        return _models_cache["data"]


def vault_link():
    if not VAULT_DIR.exists():
        return None
    target = VAULT_DIR / "00_Indeks.md"
    if target.exists():
        return "obsidian://open?path=" + urllib.parse.quote(str(target))
    return "obsidian://open?vault=" + urllib.parse.quote(VAULT_DIR.parent.name) + "&file=" + urllib.parse.quote(f"{VAULT_DIR.name}/00_Indeks")


def state():
    db = core.connect()
    st = {r["agent"]: r for r in core.rows(db.execute("SELECT * FROM status"))}
    unread = core.unread_counts(db)
    last_seen = {r["agent"]: r["t"] for r in core.rows(db.execute(
        "SELECT agent, MAX(ts) t FROM feed WHERE agent IN ('claude','gemini') GROUP BY agent"))}
    return {
        "now": time.time(),
        "agents": {a: {"status": st[a]["text"] if a in st else None,
                       "status_ts": st[a]["ts"] if a in st else None,
                       "last_seen": last_seen.get(a),
                       "unread": unread.get(a, 0)} for a in ("claude", "gemini")},
        "unread_ty": unread.get("ty", 0),
        "thread": core.thread(db, 150),
        "feed": core.get_feed(db, 80),
        "claims": core.get_claims(db),
        "memory": core.rows(db.execute(
            "SELECT id, ts, author, project, title, content, tags FROM memory ORDER BY id DESC LIMIT 20")),
        "memory_total": db.execute("SELECT COUNT(*) FROM memory").fetchone()[0],
        "settings": core.get_settings(db),
        "vault": vault_link(),
        "workers": budzik.running(),
    }


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path in ("/", "/index.html"):
            # czytane przy każdym wejściu — edycje dashboard.html widać po odświeżeniu, bez restartu
            return self._send(200, (HERE / "dashboard.html").read_text(encoding="utf-8"), "text/html")
        if path == "/api/state":
            return self._send(200, state())
        if path == "/api/models":
            return self._send(200, models("refresh=1" in query))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        # tylko z tej samej strony — blokuje inne strony w przeglądarce przed pisaniem do mostu
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self._send(403, {"error": "origin"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "json"})
        db = core.connect()
        if self.path == "/api/send":
            body = (data.get("body") or "").strip()
            if not body:
                return self._send(400, {"ok": False, "error": "pusta wiadomość"})
            rt = data.get("reply_to")
            msg = core.send(db, "ty", data.get("to", "wszyscy"), data.get("subject") or "", body,
                            reply_to=int(rt) if rt else None)
            return self._send(200, {"ok": msg.startswith("Wysłane"), "msg": msg})
        if self.path == "/api/done":
            n = core.done_all(db, int(data["id"]), data.get("agent"))
            return self._send(200, {"ok": True, "closed": n})
        if self.path == "/api/release":
            db.execute("DELETE FROM claims WHERE path = ?", (data.get("path", ""),))
            core.log(db, "ty", "claim", f"zwolnił ręcznie: {data.get('path')}")
            return self._send(200, {"ok": True})
        if self.path == "/api/settings":
            s = core.set_settings(db, {k: data[k] for k in ("model_gemini", "model_claude", "autowake") if k in data})
            return self._send(200, {"ok": True, "settings": s})
        self._send(404, {"error": "not found"})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    budzik.start_thread()
    print(f"most dashboard → http://127.0.0.1:{PORT}   (budzik włączony, Ctrl+C żeby zamknąć)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
