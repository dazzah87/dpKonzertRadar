# dpKonzertRadar

Kommende Konzerte von Maluma, Bad Bunny, Danny Ocean, Guitarricadelafuente, Arijit Singh, Pritam, Himesh Reshammiya, A. R. Rahman, Kendrick Lamar und Chefket in Deutschland, großen EU-Städten, Großbritannien und der Schweiz, mit Beleg zu jedem Termin, Ticketlinks und einer Liste der geprüften Quellen je Künstler.

## Ansehen

Die Seite besteht aus `index.html` (Gerüst und Aussehen), `app.js` (Logik), den Daten in `data/` und den Schriften in `fonts/`. Lokal im Ordner `python3 -m http.server` starten und http://localhost:8000 öffnen (direkt per Doppelklick lädt der Browser die Daten nicht). Online läuft sie über GitHub Pages: Settings → Pages → Source **„GitHub Actions“**. Der Workflow `.github/workflows/pages.yml` veröffentlicht bei jedem Push auf `main` und trägt dabei den Commit ein.

Oben gibt es ein Menü mit fünf Unterseiten: **Termine** (Start), **Tipps** (Presale-Wege), **Ticketportale**, **Quellen** (mit „Quelle vorschlagen“) und **Was ist neu?**. Jede Unterseite hat eine eigene Adresse, zum Beispiel `…/#tipps`, und lässt sich als Lesezeichen speichern.

## Kommandozeile und Push

In [`cli/`](cli/README.md) liegt ein eigenes Programm: `python3 cli/konzertradar.py` prüft die erlaubten Quellen live und zeigt alle Termine im Terminal. Auf einem Server läuft es im Hintergrund und schickt eine Nachricht an Discord, wenn ein neues Tourdatum da ist, ein Vorverkauf startet oder eine Quelle ausfällt. Was sich je Version geändert hat, steht in [`cli/CHANGELOG.md`](cli/CHANGELOG.md).

## Aktualisieren

- `data/kuenstler.json`: Künstlerliste mit Presale-Tipps und geprüften Quellen. Künstler kommen ohne Änderung am Code dazu; die Schritte stehen in [CLAUDE.md](CLAUDE.md) unter „Neuen Künstler aufnehmen“.
- `data/portale.json`: Ticketportale, Veranstalter, Hallen, Stadien und Festivals mit Stadt, Land und Datum der letzten Prüfung.
- `data/termine.json`: Termine mit Belegen und Ticketlinks.
- `data/aenderungen.json`: Änderungsprotokoll und Datum der letzten Prüfung.
- `feed.xml`: RSS-Feed der Änderungen, erzeugt mit `python3 tools/feed.py` nach jeder Prüfung. Mit einer Feed-App abonnieren, um bei neuen Terminen Bescheid zu bekommen.
- `python3 tools/check.py`: prüft die Daten vor dem Veröffentlichen (Belege, Status, Datumsformate, Links, JSON-Format). Bei „FEHLER“ erst beheben.
- `python3 tools/kuenstler.py`: zeigt, was bei einem Künstler noch fehlt. Mit `--listen` schreibt es die Künstlernamen in Seite, Formular und Anleitungen.
- `python3 tools/fmt.py`: bringt alle JSON-Dateien in das feste Format.
- `python3 tools/plan.py`: zeigt, welche Seiten und Suchanfragen im nächsten Lauf dran sind.
- `python3 tools/abhaken.py`: trägt ein, welche Seiten angesehen wurden.
- `python3 -m unittest discover -s tools -p "test_*.py"`: Tests der Werkzeuge. Mit `-s cli` laufen die Tests der Kommandozeile.
- `python3 tools/browsertest.py`: öffnet die Seite in Chrome und prüft, ob jeder Termin aus den Daten in Liste, Filtern und Kalender steht.
- `node tools/smoke.js`: Klick-Test der Seite, braucht Playwright und einen lokalen Webserver auf Port 8765.

Die Daten werden täglich neu geprüft. Regeln dafür stehen in [CLAUDE.md](CLAUDE.md).

## Datenschutz

Kein Tracking, keine Cookies, keine fremden Server. Im Browser werden nur die Filter und das Datum des letzten Besuchs gespeichert. Der Hinweis dazu steht unten auf der Seite.

## Automatische Prüfung und Vorschläge

- `.github/workflows/check.yml` führt `tools/check.py`, die Tests von Werkzeugen und Kommandozeile und einen Test der Seite im Browser bei jedem Pull Request und vor jeder Veröffentlichung aus.
- `.github/ISSUE_TEMPLATE/quelle.yml` ist das Formular für „Quelle vorschlagen“. Vorschläge bekommen das Label `quelle`.

## Version

Unten auf der Seite steht „Version 1.10.0 · abc1234“ (Beispiel). Die Nummer steht in `version.json`, der Commit-Hash kommt beim Veröffentlichen automatisch dazu und verlinkt auf den Commit. Die Kommandozeile hat eine eigene Versionsnummer. Lokal und in der Vorschau steht statt des Hashs „dev“.

## Lizenz

Code: MIT, siehe [LICENSE](LICENSE). Schriften: SIL Open Font License 1.1, siehe `fonts/`.

## Hinweis

Die Daten werden per Hand bzw. mit Claude recherchiert und können veralten. Vor dem Ticketkauf immer die offizielle Seite des Künstlers oder den Erstverkäufer prüfen.

## Schriften

Anton und Archivo liegen lokal in `fonts/` (SIL Open Font License 1.1, siehe `fonts/OFL-*.txt`). Die Seite lädt nichts von fremden Servern und führt nur das eigene `app.js` aus.
