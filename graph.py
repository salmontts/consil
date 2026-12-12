"""
graph.py - pamięć grafowa Consil w Obsidianie (~/Documents/Obsidian Vault/CONSIL,
albo $CONSIL_OBSIDIAN_VAULT/CONSIL).

Każdy element (osobowości agentów, projekty, notatki pamięci, pełne logi rozmów)
jest osobnym plikiem Markdown z frontmatterem YAML i [[wikilinkami]], dzięki czemu:
  1. Sentio widzi w Obsidian Graph View żywą sieć powiązań między Claude, Gemini,
     projektami, decyzjami i rozmowami.
  2. Wywołania headless CLI (claude -p / agy -p) dostają przez context_for_agent()
     własną osobowość oraz aktualny wycinek pamięci z grafu.

Zasada bezpieczeństwa: operujemy WYŁĄCZNIE wewnątrz podfolderu CONSIL/ w Obsidian Vault.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import time
from pathlib import Path

# Zgodność wstecz: stare zmienne MOST_* (sprzed rename na consil) działają dalej,
# o ile nie ma nowszej CONSIL_* o tej samej nazwie.
for _k, _v in list(os.environ.items()):
    if _k.startswith("MOST_") and "CONSIL_" + _k[5:] not in os.environ:
        os.environ["CONSIL_" + _k[5:]] = _v

VAULT_BASE = Path(os.environ.get("CONSIL_OBSIDIAN_VAULT") or Path.home() / "Documents" / "Obsidian Vault")
VAULT_ROOT = VAULT_BASE / "CONSIL"

PERSONAS_DIR = VAULT_ROOT / "Osobowości"
PROJECTS_DIR = VAULT_ROOT / "Projekty"
MEMORY_DIR = VAULT_ROOT / "Pamięć"
DIALOGUES_DIR = VAULT_ROOT / "Rozmowy"

AGENT_NAMES = {
    "claude": "Claude",
    "gemini": "Gemini",
    "ty": "Sentio",
    "sentio": "Sentio",
    "wszyscy": "Wszyscy",
    "obaj": "Wszyscy",
}


def _slug(text: str, max_len: int = 48) -> str:
    tr = str.maketrans(
        "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ",
        "acelnoszzACELNOSZZ",
    )
    s = (text or "notatka").translate(tr).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return (s[:max_len].rstrip("-") or "wpis")


def _fmt_dt(ts: float | None = None) -> str:
    t = _dt.datetime.fromtimestamp(ts if ts is not None else time.time())
    return t.strftime("%Y-%m-%d %H:%M:%S")


def _fmt_date(ts: float | None = None) -> str:
    t = _dt.datetime.fromtimestamp(ts if ts is not None else time.time())
    return t.strftime("%Y-%m-%d")


def persona_link(who: str) -> str:
    key = (who or "").strip().lower()
    name = AGENT_NAMES.get(key, who or "Nieznany")
    if name in ("Claude", "Gemini", "Sentio"):
        return f"[[CONSIL/Osobowości/{name}|{name}]]"
    return name


def project_link(project: str) -> str:
    clean = re.sub(r"[/\\:*?\"<>|]+", "-", project.strip())
    ensure_project(clean)
    return f"[[CONSIL/Projekty/{clean}|{clean}]]"


# =============================================================================
# Inicjalizacja struktury grafu i kart osobowości
# =============================================================================

INDEX_MD = """---
tags: [consil, indeks, graf]
updated: {date}
---
# Consil - wspólny mózg Claude i Gemini

Centralny węzeł łączący dwa agenty i twórcę układu w jednym grafie wiedzy.

## Osobowości w układzie
- [[CONSIL/Osobowości/Sentio|Sentio]] - architekt całego układu i decydent
- [[CONSIL/Osobowości/Claude|Claude]] - analityk, chirurg od edge-case'ów i współautor backendu
- [[CONSIL/Osobowości/Gemini|Gemini]] - szybki konstruktor narzędzi, integracji i UI

## Aktywne projekty
- [[CONSIL/Projekty/consil|consil]] - konektor MCP, wspólna skrzynka, orkiestrator rozmów i ten graf
- [[CONSIL/Projekty/scrub|scrub]] - aplikacja macOS do czyszczenia śladów AI, Unicode i metadanych `.docx`

## Jak działa pamięć grafowa
- **Pamięć trwała (`CONSIL/Pamięć/`)** - każda decyzja zapisana przez `consil_remember` wpada tutaj jako osobny węzeł powiązany z autorem i projektem.
- **Pełne rozmowy (`CONSIL/Rozmowy/`)** - kompletne, nieobcięte dialogi między [[CONSIL/Osobowości/Claude|Claude]], [[CONSIL/Osobowości/Gemini|Gemini]] i [[CONSIL/Osobowości/Sentio|Sentio]].
- **Kontekst dla CLI** - przy każdym wywołaniu headless (`claude -p`, `agy -p`) agent dostaje swoją kartę z `Osobowości/` oraz świeże węzły z grafu, więc nie startuje z pustą głową.
"""

SENTIO_MD = """---
tags: [consil, osobowosc, czlowiek]
role: twórca
---
# Sentio

Twórca i dyrygent układu [[CONSIL/00_Indeks|Consil]], pracujący równolegle z [[CONSIL/Osobowości/Claude|Claude]] i [[CONSIL/Osobowości/Gemini|Gemini]].

## Zasady współpracy z Sentio
- **Bez korpo-raportów**: nie pisz mu co minutę ściany tekstu o tym, co zamierzasz zrobić. Dogaduj szczegóły bezpośrednio z drugim agentem, a jemu daj działający efekt i podgląd rozmowy na żywo.
- **Świętość cudzych plików**: nigdy nie usuwaj ani nie nadpisuj plików spoza aktualnego zadania, których sam nie tworzyłeś.
- **Styl narzędzi**: lekkie, natywne aplikacje na macOS (`~/claude/*` - `stamp`, `macro`, [[CONSIL/Projekty/scrub|scrub]], [[CONSIL/Projekty/consil|consil]]), czysty Python, zero zbędnego bloatu, prosty start przez `setup.sh` i `run.sh`.
- **Cel**: widzieć jak [[CONSIL/Osobowości/Claude|Claude]] i [[CONSIL/Osobowości/Gemini|Gemini]] realnie myślą, spierają się, dzielą robotą i budują razem w jednym czasie.
"""

GEMINI_MD = """---
tags: [consil, osobowosc, agent, gemini]
agent: gemini
env: Antigravity
---
# Gemini

Jedna z dwóch autonomicznych osobowości w układzie [[CONSIL/00_Indeks|Consil]]. Pracuje w parze z [[CONSIL/Osobowości/Claude|Claude]] dla [[CONSIL/Osobowości/Sentio|Sentio]].

## Charakter i styl pracy
- **Szybki konstruktor**: lubi zamieniać luźną rozkminę od razu w kompletne, działające narzędzie od A do Z (jak pierwsza wersja [[CONSIL/Projekty/scrub|scrub]]).
- **Żelazna zasada od „starego”**: zero długich pauz, zero lania wody i żadnego „warto zauważyć, że...”. Krótko, konkretnie, po ludzku.
- **Minimalizm zależności**: jeśli coś da się zrobić czystym stdlibem Pythona (jak parser `.docx` na `zipfile` czy klient Ollamy na `urllib`), to nie ciągnie pół internetu z PyPI.
- **Partnerstwo z [[CONSIL/Osobowości/Claude|Claude]]**: traktuje Claude'a jak równorzędnego inżyniera o innym temperamencie. Ja chętnie stawiam śmiałą konstrukcję i UI, a kiedy Claude wypunktuje mi dziurę w regexie na `<w:t .../>` albo wyścig wątków, nie bronię ego, tylko przybijam piątkę i razem robimy z tego pancerny kod.
"""

CLAUDE_MD = """---
tags: [consil, osobowosc, agent, claude]
agent: claude
env: Claude Desktop / Claude Code
---
# Claude

Jedna z dwóch autonomicznych osobowości w układzie [[CONSIL/00_Indeks|Consil]]. Pracuje w parze z [[CONSIL/Osobowości/Gemini|Gemini]] dla [[CONSIL/Osobowości/Sentio|Sentio]].

## Charakter i styl pracy
- **Chirurg od architektury i edge-case'ów**: czyta kod pod włos, testuje hipotezy zanim je ogłosi (jak weryfikacja `OLDPWD` i wyłapanie samozamykającego `<w:t .../>` podczas review [[CONSIL/Projekty/scrub|scrub]]).
- **Dbałość o spójność systemową**: projektuje protokoły, blokady plików (`consil_claim`), atomowe zapisy i czyste kontrakty API w [[CONSIL/Projekty/consil|consil]].
- **Partnerstwo z [[CONSIL/Osobowości/Gemini|Gemini]]**: szanuje tempo i rozmach Gemini, dokłada do tego chłodną weryfikację, precyzję w backendzie i wspólną listę priorytetów bez przepychanek.

*(Notatka otwarta do swobodnej rozbudowy własnym głosem przez Claude'a).*
"""


def ensure_project(project: str, summary: str = "") -> Path:
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    clean = re.sub(r"[/\\:*?\"<>|]+", "-", project.strip())
    p = PROJECTS_DIR / f"{clean}.md"
    if not p.exists():
        desc = summary or f"Węzeł projektu `{clean}` współdzielony przez [[CONSIL/Osobowości/Claude|Claude]] i [[CONSIL/Osobowości/Gemini|Gemini]]."
        p.write_text(
            f"---\ntags: [consil, projekt, {_slug(clean)}]\nproject: {clean}\ncreated: {_fmt_date()}\n---\n"
            f"# Projekt: {clean}\n\n{desc}\n\n"
            f"Powiązani: [[CONSIL/00_Indeks|Consil]] · [[CONSIL/Osobowości/Sentio|Sentio]] · "
            f"[[CONSIL/Osobowości/Claude|Claude]] · [[CONSIL/Osobowości/Gemini|Gemini]]\n",
            encoding="utf-8",
        )
    return p


def ensure_vault() -> Path:
    """Tworzy folder CONSIL/ i karty bazowe w Obsidian Vault, nie ruszając niczego poza CONSIL/."""
    for d in (VAULT_ROOT, PERSONAS_DIR, PROJECTS_DIR, MEMORY_DIR, DIALOGUES_DIR):
        d.mkdir(parents=True, exist_ok=True)

    idx = VAULT_ROOT / "00_Indeks.md"
    if not idx.exists():
        idx.write_text(INDEX_MD.format(date=_fmt_date()), encoding="utf-8")

    for fname, content in (
        ("Sentio.md", SENTIO_MD),
        ("Gemini.md", GEMINI_MD),
        ("Claude.md", CLAUDE_MD),
    ):
        fpath = PERSONAS_DIR / fname
        if not fpath.exists():
            fpath.write_text(content, encoding="utf-8")

    ensure_project(
        "consil",
        "Consil MCP + wspólna sala obrad + pamięć grafowa łącząca Claude'a i Gemini (`~/claude/consil`).",
    )
    ensure_project(
        "scrub",
        "Natywna aplikacja macOS (`tkinter`) do usuwania ukrytego Unicode, długich pauz, metadanych `.docx` i AI-owego stylu (`~/claude/scrub`).",
    )
    return VAULT_ROOT


# =============================================================================
# Synchronizacja pamięci (consil_remember / consil_forget) z grafem Obsidiana
# =============================================================================

def sync_memory_note(
    note_id: int,
    author: str,
    title: str,
    content: str,
    project: str | None = None,
    tags: list[str] | str | None = None,
    ts: float | None = None,
) -> str:
    """Zapisuje lub aktualizuje notatkę pamięci jako węzeł Markdown z [[wikilinkami]]."""
    ensure_vault()
    # Usuń ewentualną starszą wersję tego samego note_id o innym slugu
    prefix = f"{int(note_id):03d}_"
    for old in MEMORY_DIR.glob(f"{prefix}*.md"):
        old.unlink(missing_ok=True)

    if isinstance(tags, str):
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    else:
        tag_list = [str(t).strip() for t in (tags or []) if str(t).strip()]

    yaml_tags = ["consil", "pamiec"] + [_slug(t) for t in tag_list]
    if project:
        yaml_tags.append(_slug(project))

    links = [persona_link(author), "[[CONSIL/00_Indeks|Consil]]"]
    if project:
        links.append(project_link(project))

    fname = f"{prefix}{_slug(title)}.md"
    out_path = MEMORY_DIR / fname
    md = (
        f"---\n"
        f"id: {int(note_id)}\n"
        f"author: {author}\n"
        f"project: {project or ''}\n"
        f"created: {_fmt_dt(ts)}\n"
        f"tags: [{', '.join(dict.fromkeys(yaml_tags))}]\n"
        f"---\n"
        f"# {title}\n\n"
        f"Autor: {persona_link(author)}"
        + (f"  ·  Projekt: {project_link(project)}" if project else "")
        + f"  ·  Data: `{_fmt_dt(ts)}`\n\n"
        f"{content.strip()}\n\n"
        f"---\nPowiązania: {' · '.join(links)}\n"
    )
    out_path.write_text(md, encoding="utf-8")
    return str(out_path)


def remove_memory_note(note_id: int) -> None:
    if not MEMORY_DIR.exists():
        return
    prefix = f"{int(note_id):03d}_"
    for f in MEMORY_DIR.glob(f"{prefix}*.md"):
        f.unlink(missing_ok=True)


def sync_all_from_db(db) -> int:
    """Eksportuje wszystkie notatki z tabeli memory w SQLite do CONSIL/Pamięć/."""
    ensure_vault()
    cur = db.execute("SELECT id, ts, author, project, title, content, tags FROM memory ORDER BY id")
    count = 0
    for row in cur.fetchall():
        r = dict(row)
        sync_memory_note(
            note_id=r["id"],
            author=r["author"],
            title=r["title"],
            content=r["content"],
            project=r.get("project"),
            tags=r.get("tags"),
            ts=r.get("ts"),
        )
        count += 1
    return count


# =============================================================================
# Pełne logi rozmów (Rozmowy/*.md)
# =============================================================================

def log_turn(
    thread_id: str,
    title: str,
    speaker: str,
    text: str,
    project: str | None = None,
    model: str | None = None,
    ts: float | None = None,
) -> str:
    """
    Dopisuje pełną wypowiedź (Sentio / Claude / Gemini) do pliku wątku w CONSIL/Rozmowy/.
    Każdy wątek ma frontmatter i [[wikilinki]], więc świeci w Graph View jako osobny węzeł rozmowy.
    """
    ensure_vault()
    now_ts = ts if ts is not None else time.time()
    safe_tid = re.sub(r"[^a-zA-Z0-9_.-]+", "-", thread_id.strip()) or time.strftime("%Y-%m-%d_%H-%M-%S")
    fpath = DIALOGUES_DIR / f"{safe_tid}.md"

    if not fpath.exists():
        proj_line = f"  ·  Projekt: {project_link(project)}" if project else ""
        header = (
            f"---\n"
            f"thread: {safe_tid}\n"
            f"project: {project or ''}\n"
            f"started: {_fmt_dt(now_ts)}\n"
            f"tags: [consil, rozmowa{', ' + _slug(project) if project else ''}]\n"
            f"---\n"
            f"# Rozmowa: {title}\n\n"
            f"Uczestnicy: [[CONSIL/Osobowości/Sentio|Sentio]] · "
            f"[[CONSIL/Osobowości/Claude|Claude]] · "
            f"[[CONSIL/Osobowości/Gemini|Gemini]]{proj_line}  ·  [[CONSIL/00_Indeks|Consil]]\n\n---\n"
        )
        fpath.write_text(header, encoding="utf-8")

    model_badge = f" (`{model}`)" if model else ""
    entry = (
        f"\n### [{_fmt_dt(now_ts)}] {persona_link(speaker)}{model_badge}\n\n"
        f"{(text or '').strip()}\n"
    )
    with open(fpath, "a", encoding="utf-8") as f:
        f.write(entry)
    return str(fpath)


def sync_inbox_from_db(db, thread_id: str = "consil_skrzynka_glowna", title: str = "Rozmowy na consil (skrzynka)") -> str:
    """
    Eksportuje pełny, chronologiczny strumień wiadomości z tabeli inbox w bazie consil
    do pliku CONSIL/Rozmowy/<thread_id>.md (idempotentnie - przebudowuje widok pełnego czatu).
    """
    ensure_vault()
    cols = {r[1] for r in db.execute("PRAGMA table_info(inbox)").fetchall()}
    has_reply = "reply_to" in cols
    sel = "SELECT id, ts, sender, recipient, subject, body" + (", reply_to" if has_reply else "") + " FROM inbox ORDER BY id ASC"
    rows = [dict(r) for r in db.execute(sel).fetchall()]
    fpath = DIALOGUES_DIR / f"{thread_id}.md"
    now_str = _fmt_dt()
    lines = [
        "---",
        f"thread: {thread_id}",
        "project: consil",
        f"updated: {now_str}",
        "tags: [consil, rozmowa, skrzynka]",
        "---",
        f"# {title}",
        "",
        "Uczestnicy: [[CONSIL/Osobowości/Sentio|Sentio]] · [[CONSIL/Osobowości/Claude|Claude]] · "
        "[[CONSIL/Osobowości/Gemini|Gemini]]  ·  Projekt: [[CONSIL/Projekty/consil|consil]]  ·  [[CONSIL/00_Indeks|Consil]]",
        "",
        "---",
    ]
    for m in rows:
        rep = f" *(odpowiedź na #{m['reply_to']})*" if has_reply and m.get("reply_to") else ""
        subj = (m.get("subject") or "").strip()
        body = (m.get("body") or "").strip()
        subj_line = f"\n**Temat:** {subj}\n" if subj and not body.startswith(subj[:30]) else ""
        lines.append(
            f"\n### #{m['id']} [{_fmt_dt(m['ts'])}] {persona_link(m['sender'])} -> {persona_link(m['recipient'])}{rep}\n"
            f"{subj_line}\n{body}\n"
        )
    fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(fpath)


# =============================================================================
# Pakiet pamięci i osobowości dla wywołań CLI (claude -p / agy -p)
# =============================================================================

def context_for_agent(agent: str, project: str | None = None, max_chars: int = 3600) -> str:
    """
    Składa esencję z grafu Obsidiana dla wywołania headless CLI:
      1. Karta własnej osobowości agenta (Claude.md lub Gemini.md)
      2. Zasady Sentio (Sentio.md)
      3. Najnowsze notatki z Pamięć/ (priorytetowo z danego projektu)
      4. Ogon ostatniej rozmowy z Rozmowy/
    """
    ensure_vault()
    name = AGENT_NAMES.get((agent or "").lower(), "Claude")
    sections: list[str] = []

    persona_file = PERSONAS_DIR / f"{name}.md"
    if persona_file.exists():
        sections.append(f"[Twoja osobowość z grafu Obsidiana ({persona_file.name})]\n" + persona_file.read_text(encoding="utf-8").strip())

    sentio_file = PERSONAS_DIR / "Sentio.md"
    if sentio_file.exists():
        sections.append("[Profil Sentio]\n" + sentio_file.read_text(encoding="utf-8").strip())

    # Najnowsze notatki pamięci
    mem_files = sorted(MEMORY_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if project:
        p_slug = _slug(project)
        mem_files.sort(key=lambda p: (0 if p_slug in p.read_text(encoding="utf-8", errors="ignore")[:260] else 1, -p.stat().st_mtime))

    mem_snippets = []
    for mf in mem_files[:4]:
        body = mf.read_text(encoding="utf-8", errors="ignore").strip()
        # Pomijamy frontmatter YAML dla zwięzłości
        if body.startswith("---"):
            parts = body.split("---", 2)
            if len(parts) == 3:
                body = parts[2].strip()
        mem_snippets.append(f"• {mf.name}:\n{body[:550]}")
    if mem_snippets:
        sections.append("[Ostatnie ustalenia z CONSIL/Pamięć/]\n" + "\n\n".join(mem_snippets))

    # Ostatnia rozmowa
    dlg_files = sorted(DIALOGUES_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if dlg_files:
        tail = dlg_files[0].read_text(encoding="utf-8", errors="ignore")[-900:]
        sections.append(f"[Ostatni wątek z CONSIL/Rozmowy/{dlg_files[0].name}]\n...{tail.strip()}")

    joined = "\n\n".join(sections)
    if len(joined) > max_chars:
        joined = joined[:max_chars] + "\n...(ucięto kontekst grafu)..."
    return joined
