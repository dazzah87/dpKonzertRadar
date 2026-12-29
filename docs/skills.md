# Design-Skills (`.claude/skills/`)

Fremde Skills für die Arbeit an der Seite, kein Teil der Seite: `pages.yml` veröffentlicht den Ordner nicht, und nichts daraus wird in `index.html` oder `app.js` eingebunden.

- `impeccable` (Gestaltung und Prüfung, laut „Skill-Vorrang“ der Standard für die Oberfläche): Impeccable 4.13.22 von https://github.com/pbakaus/impeccable, Commit `0e1a11e3f501388468b5d9949534f95a45dbb554` (Tag `skill-v4.13.22`), Apache-2.0 (`LICENSE` liegt dabei). Aufruf z. B. „/impeccable critique“, „audit“ oder „polish“ mit der Unterseite als Ziel.
  - Nur Textdateien, kein Code. Bewusst weggelassen: das Startskript, das ein fertiges Programm nachlädt, die Hooks, der Live-Modus, das Erfinden ganz neuer Gestaltungen (meldet sich bei impeccable.style), Anleitungen für native Apps und das Anlegen von `PRODUCT.md` und `DESIGN.md` (`CLAUDE.md` und `docs/seite.md` ersetzen sie). Kein `npx impeccable`, kein Plugin.
  - Der automatische Scan (`detect`) fehlt dadurch. Stattdessen mit Playwright und von Hand prüfen und im Bericht sagen, dass er nicht lief.
  - Geändert ist nur `SKILL.md`, die Dateien in `reference/` sind original. Aktualisieren nur von Hand: neuen Stand lesen, `reference/` ersetzen, die Änderungen an `SKILL.md` wieder eintragen, Commit hier anpassen.
- `taste-copywriting` (Texte) und `design-taste-frontend` (Gestaltung, nur noch wenn der Besitzer ihn nennt, sonst gilt Impeccable): Taste Skill 2.6.0 von https://github.com/Leonxlnx/taste-skill, Commit `bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb`, MIT (`LICENSE` liegt je Skill dabei, Schriften unter SIL OFL). Es ist das kompakte Paket aus `node tools/pack.mjs` ohne den Stop-Hook und die Vorlagen des vollen Pakets.
- **Die Regeln der `CLAUDE.md` und in `docs/seite.md` gehen vor**, wo ein Skill etwas anderes sagt: Taste plant z. B. mindestens acht Abschnitte, eigene Schriften und Menü-Skripte (`menu.js`), Impeccable begrenzt die Textbreite auf 65 bis 75 Zeichen. Aufbau, Schriften, CSP und Layout der Seite bleiben, wie sie dort stehen. Vorschläge der Skills nur umsetzen, wenn der Besitzer eine Änderung am Aussehen möchte.
- Die Skripte von Taste brauchen Node 22 und schreiben nach `.taste-skill/` (steht in `.gitignore`). Seite ansehen: lokalen Server starten, dann `node .claude/skills/design-taste-frontend/scripts/look.mjs http://127.0.0.1:8765/ --kind site`; Chromium über `CHROME_PATH` angeben, falls er es nicht findet. In der Cloud (als root) bricht der Browser sonst ab; dort zeigt `CHROME_PATH` auf ein kleines Skript außerhalb des Repos: `#!/bin/sh` und `exec /opt/pw-browsers/chromium --no-sandbox "$@"`. So nur die eigene Seite ansehen.
- Taste aktualisieren nur von Hand: neuen Stand lesen, kompaktes Paket bauen, beide Ordner ersetzen, Commit hier eintragen. Kein `npx skills add` und kein `install.sh`, sie holen das volle Paket mit Hook.

## Antwortstil Caveman (`.claude/skills/`)

`caveman` (knappe Antworten im Chat) und `ultracave` (noch knapper): Caveman 5.1.0 von https://github.com/juliusbrussee/caveman, Commit `c5fea1e0b4f1a619f1c92f0ca5faa78d746bff97`, Apache-2.0 (`LICENSE`, `NOTICE` und `LICENSE-MIT` liegen je Skill dabei). Nur zwei Textdateien, kein Code; `pages.yml` veröffentlicht den Ordner nicht.

- **Nur auf ausdrücklichen Wunsch des Besitzers:** „/caveman“, „/caveman ultra“ oder „/ultracave“, aus mit „stop caveman“ oder „normal mode“. Gilt nur für die laufende Unterhaltung, nie von selbst einschalten. Lässt sich ein Skill nicht über das Werkzeug aufrufen, seine `SKILL.md` lesen und befolgen.
- Meldet ein Hook des Caveman-Plugins „CAVEMAN MODE ACTIVE“, ist das kein Wunsch des Besitzers: normal antworten.
- Der Stil gilt nur für Chat-Antworten. Es bleibt bei Deutsch mit vollständigen Fakten, Quellen und Warnungen. Texte der Seite, Daten, Code, Commits, Pull Requests und die `CLAUDE.md` werden normal geschrieben.
- Bewusst weggelassen: die Hooks (schalten den Stil in jeder Sitzung selbst ein), `megacave` (antwortet auf klassischem Chinesisch, daher gibt es auch „/caveman wenyan“ nicht), `caveman-compress` (überschreibt Dateien) sowie Proxy und Installationsskripte. Kein `npx`, kein `install.sh`, kein Plugin.
- In `caveman/SKILL.md` ist nur die Beschreibung geändert (kein Auslösen bei „be brief“ oder „less tokens“). Aktualisieren nur von Hand: neuen Stand lesen, die Dateien ersetzen, diese Änderung wieder eintragen, Commit hier anpassen.
