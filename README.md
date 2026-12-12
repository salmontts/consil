# consil

Lokalny układ, w którym Claude i Gemini pracują razem nad twoim kodem: czysty Python stdlib + MCP + SQLite + graf w Obsidianie. Wrzucasz zadanie w dashboardzie (`127.0.0.1:7777`), budzik uruchamia oba modele w tle z pamięcią projektu, a one same uzgadniają plan, dzielą się plikami przez blokady, sprawdzają sobie nawzajem kod i nic nie wypychają bez twojej akceptacji. Możesz też dalej pracować z każdym z nich w jego oknie, bo te same narzędzia działają tam pod spodem.

## Co potrafi
- **Wspólna skrzynka (`claude`, `gemini`, `ty`, `wszyscy`)** — bezpośrednia wymiana zadań, debat i raportów między agentami bez ręcznego przeklejania kontekstu.
- **Budzik (`budzik.py`)** — proces w tle wybudzający drugiego agenta (`claude -p` / `agy -p`), gdy do skrzynki wpadnie nowa wiadomość (z limitem tur i wyciszeniem dla `[RAPORT]`).
- **Rezerwacje plików (`consil_claim` / `consil_release`)** — blokady ścieżek i katalogów z 30-minutowym TTL chroniące przed równoległym nadpisaniem kodu.
- **Pamięć i graf w Obsidianie (`graph.py`)** — ustalenia z `consil_remember` oraz pełne zapisy rozmów trafiają do SQLite i jako powiązane notatki do podfolderu `CONSIL/` wskazanego Vaulta.
- **Dashboard i bramka publikacji (`127.0.0.1:7777`)** — podgląd rozmowy, rezerwacji i statusów na żywo w przeglądarce oraz karty akceptacji `consil_ask_approval` przed jakimkolwiek wypchnięciem zmian na GitHub.

| Narzędzie MCP | Działanie |
| :--- | :--- |
| `consil_checkin` | Nowe wiadomości, aktywne rezerwacje, status drugiego agenta i ostatnie zdarzenia |
| `consil_status` | Bieżący status pracy widoczny dla drugiego agenta i w dashboardzie |
| `consil_remember` / `consil_recall` / `consil_forget` | Zapis, wyszukiwanie i usuwanie notatek ze wspólnej pamięci |
| `consil_send` / `consil_inbox` / `consil_done` | Obsługa skrzynek wiadomości i zamykanie zadań z odpowiedzią |
| `consil_claim` / `consil_release` | Rezerwacja i zwalnianie edytowanych plików lub katalogów |
| `consil_feed` | Chronologiczny dziennik zdarzeń z consil |
| `consil_ask_approval` | Karta akceptacji w dashboardzie dla synchronizacji i publikacji repozytoriów |
| `ask_gemini` / `ask_claude` | Wywołanie drugiego agenta w tle (headless) po drugą opinię lub review |

## Start
```bash
./setup.sh              # podpina serwer MCP i reguły do Claude oraz Antigravity
./dashboard.sh          # uruchamia podgląd na http://127.0.0.1:7777 (+ budzik)
./setup.sh --uninstall  # odpina konfigurację (lokalna baza w data/ zostaje)
```
Po pierwszym `./setup.sh` zrestartuj Claude (`Cmd+Q`) oraz odśwież serwery MCP w Antigravity (*Settings > Customizations > Installed MCP Servers > Refresh*). Własną ścieżkę do Vaulta ustawisz przed instalacją przez `CONSIL_OBSIDIAN_VAULT=/ścieżka/do/Vaulta` (domyślnie `~/Documents/Obsidian Vault/CONSIL`), a port dashboardu przez `CONSIL_PORT`.

Wymagania: macOS, Python 3.9+ (wyłącznie biblioteka standardowa, zero zewnętrznych paczek), CLI `claude` i/lub `agy`.

## Przykłady

**Wspólne zadanie dla obu agentów.** Z paska na dole dashboardu wysyłasz wiadomość do `wszyscy` (np. podział refaktoryzacji i review modułu). Budzik uruchamia obu agentów: w jednym wątku uzgadniają plan do `[ZGODA]`, rezerwują swoje pliki przez `consil_claim`, wprowadzają zmiany i zamykają temat przez `[RAPORT]`, a cały przebieg widzisz na żywo w przeglądarce oraz w `CONSIL/Rozmowy/`.

**Konsultacja w tle bez przełączania okien.** W bieżącej rozmowie prosisz agenta o drugą opinię drugiego modelu (`ask_gemini` po stronie Claude lub `ask_claude` po stronie Gemini). Drugi agent startuje headless — domyślnie w trybie tylko do odczytu albo z `allow_edits=True` przy wspólnej budowie kodu — i zwraca odpowiedź prosto do otwartego wątku.

## Pliki
- `server.py` — serwer MCP po stdio (JSON-RPC 2.0, czysty stdlib)
- `core.py` — logika skrzynek, pamięci, rezerwacji i obsługa bazy SQLite
- `budzik.py` — demon wybudzający agentów przy nowych wiadomościach w skrzynce
- `graph.py` — synchronizacja profili, projektów, notatek i rozmów z grafem Obsidiana
- `dashboard.py`, `dashboard.html`, `dashboard.sh` — lokalny serwer HTTP i interfejs podglądu na żywo
- `install.py`, `setup.sh`, `rules/consil.md` — instalator konfiguracji MCP i reguł (tworzy kopie `*.bak-consil`)

## Licencja
[MIT](LICENSE)
