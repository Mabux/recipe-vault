# Recipe Vault – Importer

Holt neue Dateien aus einem Eingangsordner (z. B. ein per Cloud-Sync gespiegelter OneDrive-Ordner) und legt sie als Rezepte im privaten **Daten-Repo** an (`REPO_URL`; Vorlage: [`examples/data-repo/`](../examples/data-repo/)). Dazu nimmt er Dateien und Links aus der App entgegen (**+ Rezept**).

```
OneDrive o. Ä. ─(Cloud-Sync, nur Download)→ Eingangsordner ─(dieser Container)→ Claude → Commit/Push → Gitea → App
```

## Ablauf

Alle 5 Minuten (`INTERVAL`) wird der Ordner gescannt. Eine Datei wird verarbeitet, wenn ihr Pfad **und** ihr Inhalt neu sind und sie seit 2 Minuten unverändert ist (Cloud Sync ist fertig).

1. Claude (`claude-opus-5-5`) bekommt die Datei: PDF als Dokument, Fotos als Bild (auch HEIC), DOCX/XLSX/TXT/MD als Text – dazu die Regeln aus `prompt.md` und die Liste der vorhandenen Titel (Duplikatprüfung).
2. Antwort: ein oder mehrere Rezepte (Sammel-PDFs werden aufgeteilt) oder „überspringen“ mit Grund.
3. Prüfung: Frontmatter, Kategorie, Zutaten-Abschnitt, eindeutiger Slug. `source_file` wird erzwungen.
4. Foto: von der Rezeptseite (`source_url`: og:image bzw. YouTube-/TikTok-Vorschaubild) oder das größte Foto auf der Rezeptseite des PDFs (`images.py`; auch kleine Kopfzeilen-Fotos ab 400×150 px aus komprimierten Kochbüchern; hat die Rezeptseite keins, eine reine Fotoseite direkt davor). Gibt es keins, bekommt das Rezept keins – Eintrag „ohne Foto“ im Bericht, dann von Hand ergänzen (keine automatische Stockfoto-Suche, ein falsches Gericht wäre schlimmer).
5. Ein Commit pro Rezept (`recipe: add …`) inkl. Foto und `INDEX.md`, dann Push. `INDEX.md` baut `scripts/build_index.py`, das im Image mitgeliefert wird – das Daten-Repo braucht dafür nichts.
6. Übersprungenes, Fehlgeschlagenes und Rezepte ohne Foto stehen in **`IMPORT-REPORT.md`** im Daten-Repo.

Nur neue Dateien: Änderungen oder Löschungen im Eingangsordner ändern nichts am Repo. Netzwerk-/API-Ausfälle werden beim nächsten Scan wiederholt (max. 3 Versuche). Ein Rezept gilt erst als importiert, wenn der Push geklappt hat.

Bremsen: max. 10 Dateien pro Scan (`MAX_FILES_PER_SCAN`), max. 30 MB pro Datei (`MAX_FILE_MB`), dazu das Monatslimit des Anthropic-Workspace.

## Einrichtung

Konfiguration über `.env` bzw. die Stack-Variablen in Portainer – Vorlage mit Beispielwerten: [`.env.example`](.env.example). Pflicht ist `REPO_URL` (SSH-Clone-URL des Daten-Repos, z. B. `ssh://git@192.168.1.10:2222/dein-user/recipe-vault-data.git`). Ändert sich `REPO_URL`, stellt der Importer seine Arbeitskopie beim nächsten Abgleich auf das neue Repo um. Das Image wird aus dem Repo-Wurzelordner gebaut (`build.context: ..`), weil es `scripts/build_index.py` enthält.

| Pfad auf dem Host | Inhalt |
|---|---|
| `INBOX_HOST_PATH` (Standard `./inbox`) | Eingangsordner, z. B. das Ziel einer Cloud-Sync-Aufgabe („nur Remote-Änderungen herunterladen“). Nur lesend eingebunden. |
| `BASE/secrets/anthropic_api_key` | API-Key (Modus 600), als Docker-Secret eingebunden |
| `BASE/secrets/deploy_key` | SSH-Deploy-Key mit Schreibrecht nur für das Daten-Repo |
| `BASE/data/` | `state.json` (was schon verarbeitet ist), `importer.log` und Arbeitskopie des Repos |

`BASE` ist standardmäßig dieser Ordner (`importer/`), z. B. `/srv/recipe-importer` für einen festen Ort.

Optional: `seed-done.txt` im Wurzelordner des Daten-Repos – Dateinamen aus dem Eingangsordner (eine pro Zeile), die schon von Hand importiert wurden. Sie gelten immer als erledigt, auch wenn der Sync sie erst später liefert. Die Liste liegt im Daten-Repo, weil sie private Dateinamen enthält.

## Bedienung

- **Datei erneut importieren:** ihren Eintrag aus `data/state.json` löschen (oder die Datei umbenennen *und* inhaltlich ändern).
- **Logs:** `BASE/data/importer.log` (rotiert, 1 MB × 4). Auf Synology bleibt das Log in Portainer leer (`db`-Log-Treiber) – dann diese Datei lesen.
- **Code-Änderungen:** Portainer → Stack `recipe-vault-importer` → *Pull and redeploy*.
- **Tests:** `pip install -r requirements.txt -r requirements-dev.txt`, dann `python -m pytest tests` (im Ordner `importer/`).
- **Fotos nachträglich ergänzen:** `scripts/backfill_photos.py` (siehe Haupt-README, „Adding photos afterwards“).
- **Lokal testen** (schreibt/pusht nichts): `DRY_RUN=1 ONCE=1 SETTLE_SECONDS=0 INBOX=… DATA=… REPO_URL=… ANTHROPIC_API_KEY_FILE=… python importer.py`

## Import aus der App

Kleine HTTP-Schnittstelle auf Port 8080 im Container (auf dem Host `API_HOST_PORT`, Standard `8099`), aufgerufen über das nginx der App:

| Aufruf | Zweck |
|---|---|
| `POST /api/import/file` (Body = Datei, Header `X-Filename`) | Datei wie aus OneDrive verarbeiten; `source_file: "App-Upload/<Name>"`, Kopie in `data/uploads/` |
| `POST /api/import/url` (`{"url": "…"}`) | Link: schema.org-Rezeptdaten (JSON-LD) bzw. Seitentext, bei YouTube/TikTok die Videobeschreibung |
| `POST /api/import/text` (`{"text": "…", "title": "…"}`) | Rezepttext; wird wie eine `.txt`-Datei verarbeitet (`title` optional, nur für den Dateinamen) |
| `GET /api/import/jobs/<id>` | Status: `queued` → `running` (mit Schritt) → `done` / `skipped` / `failed` |
| `POST /api/import/edit/ai` (`{"path", "markdown", "instruction"}`) | Rezept nach Anweisung von Claude überarbeiten lassen; Ergebnis (`markdown`, `message`) ist nur ein Vorschlag, gespeichert wird nichts |
| `POST /api/import/edit/save` (`{"path", "base", "markdown"}`) | Bearbeitetes Rezept prüfen, committen, pushen. Abgelehnt, wenn die Datei nicht mehr `base` entspricht (anderswo geändert); `slug` bleibt immer gleich |
| `POST /api/import/image/upload` (Body = Bild, Header `X-Recipe`, `X-Filename`) | Eigenes Foto: als WebP speichern, `image_source: "eigenes Foto"`, sofort committen |
| `POST /api/import/image/find` (`{"path", "markdown", "exclude"}`) | Foto-Vorschlag: Bild der Quellseite, sonst Foto aus dem Quell-PDF (wenn es noch im Eingangsordner liegt), sonst Wikimedia Commons (Suchbegriffe von Claude). `exclude` = bereits gezeigte Quellen |
| `POST /api/import/image/generate` (`{"path", "markdown", "hint"}`) | Foto-Vorschlag von Gemini (`GEMINI_API_KEY`, `IMAGE_MODEL`) |
| `GET /api/import/candidates/<id>.webp` | Vorschaubild eines Vorschlags (liegt 24 h in `data/candidates/`) |
| `POST /api/import/image/accept` (`{"path", "candidate"}`) | Vorschlag als Foto übernehmen und committen; ein altes Foto, das kein anderes Rezept nutzt, wird gelöscht |
| `GET /api/import/health` | `{"ok", "queue", "generate"}`; `generate` = Bild-KI eingerichtet |

Aufträge laufen nacheinander und teilen sich mit dem OneDrive-Scan eine Sperre auf Arbeitskopie und `state.json`. Bereits importierte Dateien (gleicher Inhalt, auch aus OneDrive) und Links werden sofort als „bereits importiert“ beantwortet. Grenzen: `MAX_JOBS_PER_HOUR` (20, zählt Importe und KI-Aufträge beim Bearbeiten; die Fotosuche nur, wenn sie Claude für die Commons-Suche braucht), `MAX_FILE_MB` (30). Übersprungenes landet hier nicht in `IMPORT-REPORT.md` – die App zeigt den Grund direkt an.

Bei `url` und `text` kann `"via": "api"` mitgegeben werden: dann steht in der Quelle-Zeile „per API“ statt „per App-Upload“, und `source_file` beginnt mit `API/`.

## In Bring! (Einkaufsliste)

Der Knopf **In Bring!** in der App schickt die Zutaten eines Rezepts an die Bring!-Einkaufsliste. Bring! bekommt dafür nur eine Adresse: Sein Server lädt die Seite und liest das schema.org-Rezept (JSON-LD). Weil die App hinter dem Login liegt, liefert der Importer pro Rezept eine öffentliche Seite unter einem nicht zu erratenden Pfad:

- `GET /api/import/bring-link?path=recipes/<jahr>/<datei>.md` (hinter dem App-Login) → `{"path": "/bring/<signatur>/<jahr>/<slug>", "url": "<PUBLIC_URL>/bring/…"}`
- `GET /bring/<signatur>/<jahr>/<slug>` (ohne Login, nginx reicht nur diesen Pfad durch) → Titel, Portionen und Zutaten als HTML + schema.org `Recipe`; mit falscher Signatur `404`. Anmerkungen nur in US-Einheiten wie „(2 cups)“ fallen weg, damit Bring! keine zweite Menge liest.
- Signatur: HMAC-SHA256 über den Rezeptpfad mit einem Schlüssel, den der Importer beim ersten Aufruf in `data/bring_secret` anlegt. Datei löschen = alle Bring!-Links ungültig.
- `PUBLIC_URL` (z. B. `https://rezepte.example.org`): Adresse der App, die Bring!s Server aus dem Internet erreicht. Ohne sie nimmt die App ihre eigene Adresse, im Heimnetz (`http://…`) klappt der Import dann nicht.

## Sprache und Einheiten

Jedes Rezept wird auf **Deutsch** angelegt. Ist die Quelle in einer anderen Sprache, übersetzt Claude den kompletten Text (Titel, Beschreibung, Zutaten, Schritte, Notizen, Stichwörter). `language: de`, dazu `original_language` (z. B. `en`) und `original_title`. Nicht-metrische Einheiten werden umgerechnet, das Original bleibt in Klammern: `120 g Weizenmehl (1 cup)`, `bei 180 °C (360 °F)`. EL/TL werden direkt übersetzt. Ältere fremdsprachige Rezepte lassen sich in der App über **Bearbeiten** → Claude („ins Deutsche übersetzen“) nachziehen.

## MCP-Server

Dieselbe Schnittstelle spricht unter **`POST /mcp`** das Model Context Protocol (Streamable HTTP, JSON-Antworten, kein SSE). So kann Claude Rezepte direkt anlegen, statt den Umweg über die Web-App zu nehmen.

| Tool | Zweck |
|---|---|
| `add_recipe_from_url` | Link importieren (Rezeptseite, YouTube, TikTok) |
| `add_recipe_from_text` | Rezepttext importieren (jede Sprache) |
| `add_recipe_from_file` | Datei als Base64 (PDF, Foto, DOCX, XLSX, TXT, MD; max. 30 MB) |
| `get_import_status` | Status eines Auftrags, falls er länger als `MCP_WAIT_SECONDS` dauert |
| `search_recipes` | Vorhandene Rezepte suchen (Text, Kategorie) |
| `get_recipe` | Markdown eines Rezepts (Pfad oder Slug) |

Die Import-Tools warten, bis der Auftrag fertig ist (Standard bis 240 s), und liefern Titel, Pfad und – mit `APP_URL` – den Link in der App. Es gelten dieselben Grenzen wie in der App (`MAX_JOBS_PER_HOUR`, Duplikatprüfung). Quelle-Zeile: „per API“ bzw. „per Link über die API“.

Einbinden, z. B. in Claude Code:

```bash
claude mcp add --transport http recipe-vault http://<host>:8099/mcp
```

Optional `MCP_TOKEN` setzen: dann verlangt `/mcp` den Header `Authorization: Bearer <token>` (die übrige API bleibt wie bisher offen für das nginx der App).
