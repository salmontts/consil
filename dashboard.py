#!/usr/bin/env python3
"""
dashboard.py — podgląd consil na żywo: http://127.0.0.1:7777  (v2)
Rozmowa Claude ⇄ Gemini ⇄ ty (pełne wiadomości), skrzynka „wszyscy”,
rezerwacje, pamięć, wybór modeli dla ask_gemini / ask_claude.
"""
import json
import os
import re
import secrets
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

PORT = int(os.environ.get("CONSIL_PORT", "7777"))
HERE = Path(__file__).resolve().parent
VAULT_DIR = Path(os.environ.get("CONSIL_VAULT", Path.home() / "Documents" / "Obsidian Vault" / "CONSIL"))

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


# ------------------------------------------------------------------- approvals
# Token losowany przy starcie, wstrzykiwany w <meta name="consil-token"> przy GET /.
# Inna strona w przeglądarce go nie przeczyta (brak CORS), więc nie kliknie „OK” za Sentio.
TOKEN = secrets.token_urlsafe(24)
GITHUB_DIR = core.WYSTAWA.parent
PUBLISH_SH = GITHUB_DIR / "publish.sh"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MAX_DIFF = 300_000
_approve_lock = threading.Lock()


def _env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1")
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{Path.home() / '.local/bin'}:{env.get('PATH', '/usr/bin:/bin')}"
    return env


def _git(repo_dir, *args, timeout=30):
    """git bez hooków i bez pytań o hasło; zwraca (kod, stdout, stderr)."""
    try:
        r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(repo_dir), *args],
                           capture_output=True, text=True, timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL, errors="replace")
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return 1, "", str(e)


def _cut(s, n):
    return s if len(s) <= n else s[:n] + f"\n… (ucięte, {len(s) - n} znaków więcej)"


def _read_readme(d: Path):
    for name in ("README.md", "readme.md", "README", "README.txt"):
        p = d / name
        if p.is_file():
            return _cut(p.read_text(encoding="utf-8", errors="replace"), 60_000)
    return ""


def _repo_facts(d: Path, sha: str) -> dict:
    """Stan repo w wystawie prosto z dysku."""
    _, head, _ = _git(d, "rev-parse", "HEAD")
    _, porcelain, _ = _git(d, "status", "--porcelain")
    _, branch, _ = _git(d, "symbolic-ref", "--short", "-q", "HEAD")
    code, origin, _ = _git(d, "remote", "get-url", "origin")
    ucode, upstream, _ = _git(d, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return {"head": head.strip(), "head_ok": bool(sha) and head.strip() == sha,
            "dirty": bool(porcelain.strip()), "dirty_files": porcelain.splitlines()[:50],
            "branch": branch.strip(), "origin": origin.strip() if code == 0 else "",
            "upstream": upstream.strip() if ucode == 0 else ""}


def _blockers(a: dict, f: dict) -> list:
    """Powody, dla których OK nie może przejść (sprawdzane przy podglądzie i jeszcze raz przy kliknięciu)."""
    out = []
    if a["akcja"] == "publish_sync":
        if not PUBLISH_SH.is_file():
            out.append(f"brak {PUBLISH_SH.name}")
        return out
    if f["dirty"]:
        out.append("brudne drzewo w wystawie (git status nie jest pusty)")
    if not f["head_ok"]:
        out.append(f"HEAD ({f['head'][:8] or '?'}) ≠ zaakceptowany commit ({(a['sha'] or '')[:8]})")
    if not f["branch"]:
        out.append("odłączony HEAD (brak gałęzi)")
    if a["akcja"] == "gh_create_push":
        if f["origin"]:
            out.append(f"repo ma już origin ({f['origin']}) — to robota dla git_push")
        if not _find("gh"):
            out.append("brak gh (GitHub CLI)")
    if a["akcja"] == "git_push" and not f["origin"]:
        out.append("brak origin — to robota dla gh_create_push")
    return out


def preview(aid: int):
    a = core.get_approval(core.connect(), aid)
    if not a:
        return None
    if a["akcja"] == "publish_sync":
        proj = a["repo"]
        try:
            r = subprocess.run(["bash", str(PUBLISH_SH), "-n", proj], cwd=str(GITHUB_DIR),
                               capture_output=True, text=True, timeout=120, env=_env(),
                               stdin=subprocess.DEVNULL, errors="replace")
            dry = (r.stdout + r.stderr).strip()
            ok = r.returncode == 0
        except Exception as e:
            dry, ok = f"publish.sh -n nie ruszył: {e}", False
        files = [l.strip() for l in dry.splitlines() if l.startswith("    ")]
        target = "macos-toolkit" if proj in ("macro", "stamp", "scrub") else proj
        f = _repo_facts(core.WYSTAWA / target, "")
        blockers = _blockers(a, f) + ([] if ok else ["publish.sh -n (na sucho) nie przeszedł — patrz diff"])
        return {"readme": _read_readme(core.WARSZTAT / proj), "files": files,
                "diff": "$ publish.sh -n " + proj + "\n\n" + _cut(dry, MAX_DIFF),
                "dirty": f["dirty"], "head_ok": True, "target": f"wystawa/{target}",
                "blockers": blockers}
    d = core.WYSTAWA / a["repo"]
    f = _repo_facts(d, a["sha"])
    _, ls, _ = _git(d, "ls-tree", "-r", "--name-only", a["sha"])
    base = f["upstream"] if (a["akcja"] == "git_push" and f["upstream"]) else EMPTY_TREE
    rng = [f"{base}..{a['sha']}"] if base != EMPTY_TREE else [a["sha"]]
    _, lg, _ = _git(d, "log", "--oneline", "-30", *rng)
    _, diff, _ = _git(d, "diff", "--stat", "-p", base, a["sha"], timeout=60)
    head = (f"# {a['akcja']}  {a['repo']}  @ {a['sha'][:12]}\n"
            f"# porównanie z: {'pustym repo' if base == EMPTY_TREE else base}\n\n{lg}\n")
    out = {"readme": "", "files": ls.splitlines()[:2000], "diff": head + _cut(diff, MAX_DIFF),
           "dirty": f["dirty"], "head_ok": f["head_ok"], "branch": f["branch"],
           "origin": f["origin"], "dirty_files": f["dirty_files"], "blockers": _blockers(a, f)}
    _, readme, _ = _git(d, "show", f"{a['sha']}:README.md")
    out["readme"] = _cut(readme, 60_000)
    if a["akcja"] == "gh_create_push":
        out["cel"] = f"UTWORZY PUBLICZNE REPO {core.GH_OWNER}/{a['repo']}"
    return out


def _report(a: dict, ok: bool, text: str):
    """Wynik do rozmowy: sukces = [RAPORT] (nikogo nie budzi), błąd = wiadomość do agenta (budzi)."""
    db = core.connect()
    label = f"#{a['id']} {a['akcja']} {a['repo']}"
    if ok:
        core.send(db, "ty", "wszyscy", f"[RAPORT] akceptacja {label}: zrobione",
                  f"[RAPORT] Sentio zaakceptował {label}" + (f" @ {a['sha'][:8]}" if a["sha"] else "")
                  + f". Wynik:\n{text}")
    else:
        core.send(db, "ty", a["agent"], f"Błąd przy akceptacji {label}",
                  f"Sentio zaakceptował {label}, ale wykonanie się wysypało. Sprawdź i zgłoś poprawiony wniosek "
                  f"(consil_ask_approval), niczego nie pushuj sam.\n\n{text}")


def _execute(aid: int):
    db = core.connect()
    a = core.get_approval(db, aid)
    try:
        if a["akcja"] == "publish_sync":
            cmd, cwd = ["bash", str(PUBLISH_SH), a["repo"]], GITHUB_DIR
        else:
            d = core.WYSTAWA / a["repo"]
            f = _repo_facts(d, a["sha"])
            bl = _blockers(a, f)
            if bl:
                raise RuntimeError("zablokowane: " + "; ".join(bl))
            if a["akcja"] == "git_push":
                # HEAD == sha sprawdzone chwilę wyżej; bez --force, odrzucony non-fast-forward = błąd
                cmd = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(d), "push"]
                cmd += ([] if f["upstream"] else ["-u"]) + ["origin", f["branch"]]
            else:  # gh_create_push
                cmd = [_find("gh"), "repo", "create", f"{core.GH_OWNER}/{a['repo']}", "--public",
                       "--source", str(d), "--remote", "origin", "--push"]
                if a["opis"]:
                    cmd += ["--description", a["opis"]]
            cwd = d
        core.log(db, "ty", "approval", f"wykonuje #{aid}: {a['akcja']} {a['repo']}")
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=600, env=_env(),
                           stdin=subprocess.DEVNULL, errors="replace")
        out = _cut((r.stdout + ("\n" + r.stderr if r.stderr else "")).strip(), 4000) or "(brak wyjścia)"
        ok = r.returncode == 0
        if not ok:
            out = f"[kod {r.returncode}]\n{out}"
    except Exception as e:
        ok, out = False, str(e)
    core.set_approval(db, aid, "done" if ok else "error", wynik=out)
    core.log(db, "ty", "approval", f"#{aid} {a['akcja']} {a['repo']}: {'zrobione' if ok else 'błąd'}")
    _report(a, ok, out)


def approve(data) -> tuple:
    try:
        aid = int(data.get("id"))
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "brak id"}
    decision = data.get("decision")
    uwagi = str(data.get("uwagi") or "").strip()[:4000]
    if decision not in ("ok", "reject"):
        return 400, {"ok": False, "error": "decision: ok | reject"}
    db = core.connect()
    with _approve_lock:
        a = core.get_approval(db, aid)
        if not a:
            return 404, {"ok": False, "error": f"nie ma wniosku #{aid}"}
        if a["status"] != "pending":
            return 409, {"ok": False, "error": f"wniosek #{aid} ma już status {a['status']}"}
        if decision == "reject":
            core.set_approval(db, aid, "rejected", wynik=uwagi or "odrzucone", uwagi=uwagi or None, only_from="pending")
            core.log(db, "ty", "approval", f"odrzucił #{aid}: {a['akcja']} {a['repo']}")
            label = f"#{aid} {a['akcja']} {a['repo']}"
            if uwagi:  # z uwagami = budzimy agenta, żeby poprawił
                core.send(db, "ty", a["agent"], f"Odrzucone {label} — uwagi Sentio",
                          f"Sentio odrzucił {label} z uwagami:\n{uwagi}\n\nPopraw i zgłoś nowy wniosek przez consil_ask_approval.")
            else:
                core.send(db, "ty", "wszyscy", f"[RAPORT] odrzucone {label}", f"[RAPORT] Sentio odrzucił {label} (bez uwag).")
            return 200, {"ok": True, "status": "rejected"}
        if a["akcja"] != "publish_sync":
            bl = _blockers(a, _repo_facts(core.WYSTAWA / a["repo"], a["sha"]))
            if bl:
                return 409, {"ok": False, "error": "zablokowane: " + "; ".join(bl)}
        if not core.set_approval(db, aid, "running", uwagi=uwagi or None, only_from="pending"):
            return 409, {"ok": False, "error": "ktoś był szybszy"}
    threading.Thread(target=_execute, args=(aid,), daemon=True).start()
    return 200, {"ok": True, "status": "running"}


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
        "approvals": core.list_approvals(db, 30),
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
            html = (HERE / "dashboard.html").read_text(encoding="utf-8").replace("__CONSIL_TOKEN__", TOKEN)
            return self._send(200, html, "text/html")
        m = re.fullmatch(r"/api/approvals/(\d+)/preview", path)
        if m:
            p = preview(int(m.group(1)))
            return self._send(200, p) if p is not None else self._send(404, {"error": "nie ma wniosku"})
        if path == "/api/state":
            return self._send(200, state())
        if path == "/api/models":
            return self._send(200, models("refresh=1" in query))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        # tylko z tej samej strony — blokuje inne strony w przeglądarce przed pisaniem do consil
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self._send(403, {"error": "origin"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "json"})
        if self.path == "/api/approve":
            # publikacja: Origin OBOWIĄZKOWY (nie tylko „jeśli jest”) + token ze strony
            if not origin or not secrets.compare_digest(self.headers.get("X-Consil-Token", ""), TOKEN):
                return self._send(403, {"ok": False, "error": "token/origin"})
            code, body = approve(data)
            return self._send(code, body)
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
    print(f"consil dashboard → http://127.0.0.1:{PORT}   (budzik włączony, Ctrl+C żeby zamknąć)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
