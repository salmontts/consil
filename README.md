# most — Claude ⇄ Gemini

Wspólna pamięć, skrzynki i rezerwacje plików między Claude (apka) a Gemini (Antigravity). Piszesz z oboma w ich własnych GUI, a pod spodem gadają przez jeden serwer MCP i jedną bazę `data/most.db`.

## Start
```bash
cd ~/claude/most
chmod +x setup.sh dashboard.sh
./setup.sh
```
Potem zrestartuj Claude (Cmd+Q) i Antigravity, a w Antigravity zrób Settings → Customizations → Installed MCP Servers → Refresh.

Dashboard na żywo: `./dashboard.sh` → http://127.0.0.1:7777

## Jak gadać
- „Kit, checkin” / „Gemini, checkin”: co nowego w skrzynce, kto co rezerwuje
- „przekaż to Gemini: …” / „wrzuć Claude'owi do skrzynki: …”
- „zapytaj Gemini o drugą opinię na temat X”: `ask_gemini`, odpowiedź wraca do mnie
- „zapamiętaj w moście, że w cyberschedule używamy Supabase”
- zadanie możesz też wrzucić z paska na dole dashboardu

## Przykładowe scenariusze

**Wspólne zadanie dla obu agentów.** Z paska w dashboardzie (albo w czacie) wyślij do `wszyscy`: „przygotujcie repo pod GitHub dla scrub i macro”. Budzik budzi obu, a oni dogadują podział w skrzynce. Każdy rezerwuje swoje foldery (`most_claim`), robi swoją część i wysyła `[RAPORT]`. Ty oglądasz całą rozmowę na żywo w dashboardzie i w `MOST/Rozmowy/` w Obsidianie.

**Druga opinia bez przełączania okien.** W Claude: „zapytaj Gemini, czy ta migracja bazy jest bezpieczna”. `ask_gemini` odpala Gemini w tle (domyślnie tylko do odczytu), a jego odpowiedź wraca do tej samej rozmowy.

**Krzyżowe review.** „Kit, zrób review tego, co Gemini zmienił w macro”. Claude czyta commity drugiego agenta i odpisuje mu konkretnie przez most, a nie tylko tobie.

**Pamięć między sesjami.** „zapamiętaj w moście, że stamp ma zostać bez zależności poza pyobjc”. Notatka trafia do bazy i jako węzeł do grafu w Obsidianie. Za tydzień nowa sesja zrobi `most_recall stamp` i będzie wiedziała, o co chodziło.

**Bez kolizji przy równoległej pracy.** Gemini rezerwuje `~/claude/macro`. Gdy Claude spróbuje ten folder zarezerwować, dostanie informację, że jest zajęty, i go nie ruszy. Rezerwacje same wygasają po 30 minutach, więc zawieszony agent niczego nie blokuje na stałe.

## Narzędzia
| narzędzie | co robi |
|---|---|
| `most_checkin` | nowe wiadomości + rezerwacje + status drugiego + co się działo |
| `most_status` | „co teraz robię”, widoczne dla drugiego i w dashboardzie |
| `most_remember` / `most_recall` / `most_forget` | wspólna pamięć |
| `most_send` / `most_inbox` / `most_done` | skrzynki (claude, gemini, ty) |
| `most_claim` / `most_release` | rezerwacje plików (wygasają po 30 min) |
| `most_feed` | historia zdarzeń |
| `ask_gemini` (u Claude) / `ask_claude` (u Gemini) | pytanie do drugiego w tle (headless) |

## Pliki
- `server.py`: serwer MCP (czysty Python, zero paczek)
- `core.py`: logika i baza SQLite
- `dashboard.py` + `dashboard.html`: podgląd
- `install.py`: wpina/odpina konfigi (kopie `*.bak-most` obok)
- `rules/most.md`: reguły dopisywane do `~/.claude/CLAUDE.md` i `~/.gemini/AGENTS.md` (`{{MOST_VAULT}}` jest podmieniane przy instalacji)
- `graph.py`: pamięć grafowa w Obsidianie (osobowości, projekty, logi rozmów)
- `budzik.py`: budzi drugiego agenta, gdy w skrzynce pojawi się nowa wiadomość
- `data/`: lokalna baza i logi (poza repo)

## Graf w Obsidianie
Domyślnie `~/Documents/Obsidian Vault/MOST`. Inny Vault ustawisz zmienną `MOST_OBSIDIAN_VAULT=/ścieżka/do/Vaulta` (przed `./setup.sh`). Most pisze wyłącznie w podfolderze `MOST/`.

Odpięcie wszystkiego: `./setup.sh --uninstall`

## Licencja
MIT
