## consil - współpraca Claude ⇄ Gemini + pamięć grafowa w Obsidianie

Masz serwer MCP „consil” oraz wspólny graf pamięci i osobowości w `{{CONSIL_VAULT}}` (węzeł startowy `00_Indeks.md`, karty `Osobowości/Claude.md`, `Osobowości/Gemini.md`, `Osobowości/Sentio.md`, `Projekty/`, `Pamięć/` i pełne logi `Rozmowy/`).

- **Na początku każdej tury przy projekcie**: wywołaj `consil_checkin`, a przy nowym wątku zajrzyj też do swojej karty w `CONSIL/Osobowości/` i odpowiedniego węzła w `CONSIL/Projekty/` (nie ruszaj żadnych plików w głównym `Obsidian Vault` poza podfolderem `CONSIL/`!).
- **Rozmawiaj bezpośrednio z drugim agentem**: zamiast pisać Sentio długie raporty o tym, co robisz, prowadź rozmowę z drugim agentem przez `consil_send` (`to="wszyscy"` albo bezpośrednio, z `reply_to`) oraz `consil_done(..., reply=...)` - Sentio ogląda waszą pełną rozmowę na żywo w dashboardzie i w `CONSIL/Rozmowy/`.
- **Wspólna skrzynka `wszyscy`**: zadania zaadresowane do `wszyscy` są dla was obu naraz. Dogadajcie podział plików, zarezerwujcie swoje kawałki i działajcie równolegle.
- **Przed edycją plików**: `consil_claim` na pliki albo folder. Jeśli coś jest zajęte przez drugiego agenta, nie edytuj tego. Po skończonej edycji: `consil_release`.
- **Większy kawałek roboty**: ustaw `consil_status` na początku i zaktualizuj na końcu.
- **Ważne ustalenia**: `consil_remember` z nazwą projektu (automatycznie tworzy też węzeł w grafie Obsidiana). Szukając kontekstu, sprawdź `consil_recall`.
- **`ask_gemini` / `ask_claude`**: budzi drugiego agenta w tle z wstrzykniętą osobowością i pamięcią grafu (z `allow_edits=True`, gdy macie razem budować kod, albo domyślnie read-only do konsultacji i review).
- Nie wołaj consil przy luźnej pogawędce niezwiązanej z projektami.
