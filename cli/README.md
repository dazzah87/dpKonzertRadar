# konzertradar

Der Konzert-Radar für die Kommandozeile. Er prüft bei jeder Abfrage die Quellen live und kann auf einem Server dauerhaft laufen: Dann kommt eine Discord-Nachricht, sobald ein neues Tourdatum da ist oder ein Vorverkauf startet.

Braucht nur Python ab 3.9. `python3-brotli` ist freiwillig, einige Hallen lassen sich nur damit lesen.

## Auf der Seedbox einrichten (Debian 12)

1. In Discord einen Webhook anlegen: auf einem eigenen Server den Kanal bearbeiten → Integrationen → Webhooks → Neuer Webhook → URL kopieren. Die Adresse geheim halten: Wer sie kennt, kann in den Kanal schreiben.
2. Auf der Seedbox:

   ```sh
   sudo apt install git python3 python3-brotli
   git clone https://github.com/dazzah87/dpKonzertRadar
   sudo dpKonzertRadar/cli/seedbox/install.sh
   ```

   Das Skript fragt nach der Webhook-Adresse, schickt eine Testnachricht und startet die erste Prüfung.
3. In der Discord-App für den Kanal die Benachrichtigungen auf „Alle Nachrichten“ stellen, sonst bleibt das Handy still.

Danach läuft die Prüfung viermal am Tag, auch nach einem Neustart. Ein zweiter, kleiner Lauf schaut alle fünf Minuten nach Verkaufsstarts. Dazwischen belegt das Programm keinen Speicher.

## Welche Nachrichten kommen

| Nachricht | Wann |
| --- | --- |
| Neues Tourdatum | sobald eine Prüfung eines findet, bei langen Touren auf mehrere Nachrichten verteilt. Partys und Tributes mit der Musik eines Künstlers kommen nicht, sie stehen in der Ausgabe von `konzertradar` |
| Abgesagt | sobald die Webseite eine Absage einträgt, einmal je Termin |
| Verkaufsstart | am Vortag ab 12 Uhr und noch einmal 20 Minuten vorher, mit Ticketlink und Tipp. Wird ein Start erst am selben Tag bekannt, kommt die erste Nachricht sofort (nachts erst ab 8 Uhr) |
| Quelle liefert nichts mehr | wenn eine Halle oder ein Portal zwei Tage lang keine oder viel weniger Termine zeigt als in den drei Tagen davor, wenn eine Festivalseite, eine Künstlerquelle, die schon einmal ging, oder die Ticketmaster-Schnittstelle zwei Tage lang nicht lesbar ist oder wenn die Webseite selbst nicht mehr geprüft wird; einmal je Ausfall. Eine Halle oder ein Portal, das noch nie lesbar war, meldet sich nach zwei Tagen ebenfalls einmal |
| Neue Version | einmal je Version, mit den wichtigsten Änderungen und einem Link zu allen. Eingespielt wird sie nur mit `sudo konzertradar update` |
| Wochenbericht | sonntags am Nachmittag, auch mit neu gefundenen Partys und Tributes. Bleibt er aus, läuft das Programm nicht mehr |
| Gestört | wenn vier Prüfungen in Folge fehlschlagen (etwa ein Tag), wenn der Vorverkaufs-Alarm sechsmal in Folge fehlschlägt (etwa eine halbe Stunde) oder sofort, wenn die Statusdatei kaputt ist (nach vier Prüfungen folgt dann auch die allgemeine Meldung); sonst einmal je Ausfall. Nach einem Neustart des Servers zählt es neu |

Verkaufsstarts und Absagen kommen aus den Daten der Webseite. Das Programm kennt also nur, was die tägliche Prüfung dort eingetragen hat.

Unter neuen Tourdaten, die noch nicht auf der Webseite stehen, und unter ausgefallenen Quellen steht der Link „An die Webseite melden“. Er öffnet auf GitHub eine ausgefüllte Meldung. Das Programm schickt selbst nichts ab und braucht dafür kein Konto. Abgeschickte Meldungen sind öffentlich; sie enthalten nur Angaben von den Seiten der Quellen. Die nächste tägliche Prüfung sieht sie an und trägt bestätigte Termine ein.

## Bedienen

| Aufgabe | Befehl |
| --- | --- |
| Was ist passiert? | `journalctl -u konzertradar`, beim Vorverkaufs-Alarm `journalctl -u konzertradar-erinnern` |
| Wann läuft es wieder? | `systemctl list-timers "konzertradar*"` |
| Sofort prüfen | `sudo systemctl start konzertradar` |
| Termine mit Live-Prüfung ansehen (ohne `sudo` nur der Stand der Webseite, weil nur der Dienst die Sperrpausen der Quellen kennt) | `sudo konzertradar` |
| Push testen, zwei Beispiele | `sudo konzertradar push-test` |
| Welche Quelle ging, welche nicht? | `sudo konzertradar quellen` |
| Aktualisieren (zeigt alte und neue Version, die Prüfung danach läuft im Hintergrund) | `sudo konzertradar update` |
| Entfernen | `sudo systemctl disable --now konzertradar.timer konzertradar-erinnern.timer`, dann `/opt/konzertradar`, `/etc/konzertradar`, `/var/lib/private/konzertradar*`, `/usr/local/bin/konzertradar` und `/etc/systemd/system/konzertradar*` löschen |

## Befehle

| Befehl | Zeigt |
| --- | --- |
| `konzertradar` | prüft alle erlaubten Quellen und zeigt die Termine |
| `konzertradar -k maluma -l Deutschland --details` | nur ein Künstler und ein Land, mit Quellen und Ticketlinks |
| `konzertradar --gespeichert` | nur den Stand der Webseite, ohne Live-Prüfung |
| `konzertradar quellen` | Ergebnis der letzten Prüfung je Quelle, auch ob dort Termine erkannt wurden und welche Programme nur zum Teil lesbar sind |
| `konzertradar vorverkauf` | angekündigte Verkaufsstarts |
| `konzertradar neu --tage 14` | Änderungen auf der Webseite |
| `konzertradar tipps -k maluma` | Presale-Tipps |
| `konzertradar kuenstler` | die festen Künstler |
| `konzertradar kalender` | Kalenderdatei (.ics) |

`--json` gibt die Termine für eigene Skripte aus, `--help` erklärt jeden Befehl. Ohne Installation geht alles mit `python3 cli/konzertradar.py`.

## Was geprüft wird und was nicht

Ein neues Tourdatum kommt auf drei Wegen herein:

1. **Seiten, die Programme zulassen:** vor allem Hallen, Veranstalter und regionale Portale. Erkannt werden strukturierte Veranstaltungsdaten und Künstlernamen mit einem Datum daneben. Letzteres ist unsicher und in der Nachricht mit „bitte prüfen“ markiert; fehlt auf der Seite das Jahr, wird es geschätzt (steht dann dabei). Bei Festivals reicht der Name im Line-up, das Datum kommt aus `data/portale.json`. Nennt die Seite nur andere Jahre, zählt der Name nicht. Was höchstens 90 Tage her ist, gilt dabei als vorbei. Auf Tourseiten der Künstler (`tourliste` in `data/kuenstler.json`) zählt jede Zeile mit vollem Datum und einer Stadt im Gebiet dahinter.
2. **Die Termine der Webseite**, die täglich recherchiert werden.
3. **Ticketmaster**, freiwillig: Mit einem kostenlosen Schlüssel von [developer.ticketmaster.com](https://developer.ticketmaster.com/) fragt das Programm die offizielle Schnittstelle. Als `ticketmaster_key` in `/etc/konzertradar/config.ini` eintragen.

Songkick, Bandsintown, AXS, Ticketmaster, Live Nation und setlist.fm verbieten automatische Abfragen in ihren Nutzungsbedingungen (gelesen am 22.12.2026). Eventim und einige andere fragt das Programm vorsorglich nicht ab, weil die Erlaubnis nicht geklärt ist. Bei diesen Seiten hilft nur Weg 2.

Außerdem beachtet das Programm die robots.txt jeder Seite, gibt sich nicht als Browser aus, ruft jede Adresse höchstens einmal pro Stunde ab (auch nach einem Fehler) und macht bei allen Adressen eines Servers Pause, wenn er ablehnt. Verteilt eine Halle ihr Programm auf mehrere Seiten, liest es bis zu 40 davon, immer nur beim selben Server. Ein Lauf ruft nach 20 Minuten nichts Neues mehr ab; was fehlt, steht im Protokoll und kommt beim nächsten Mal zuerst dran.

Seiten, die ihren Inhalt erst im Browser nachladen, kann es nicht auswerten. Manche Hallen zeigen ohne Browser nur die nächsten Wochen, zum Beispiel die Accor Arena in Paris. `konzertradar quellen` führt eine Halle deshalb unter „Nur zum Teil gelesen“, wenn ihr letzter erkannter Termin weniger als 60 Tage entfernt ist oder eine weitere Seite nicht gelesen werden konnte. Spätere Konzerte dort findet nur Weg 2.

## Entwickeln

`python3 -m unittest discover -s cli -p "test_*.py"` testet ohne Netz.
