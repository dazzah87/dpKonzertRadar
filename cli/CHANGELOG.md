# Änderungen am Programm

Das Programm liest diese Datei auf GitHub und meldet neue Versionen in Discord. Jede Version braucht eine Überschrift wie `## 1.3.0` und darunter kurze Punkte in einfachen Worten, die neueste zuerst. In Discord steht von jedem Punkt nur der erste Satz, dazu ein Link hierher. Das Wichtigste gehört also in den ersten Satz und nach oben.

## 1.15.0

- Hallen und Portale, die noch nie lesbar waren, werden nach zwei Tagen einmal gemeldet. Bisher standen sie nur in „konzertradar quellen“, zum Beispiel nach einem Tippfehler in der Adresse.
- Seiten mit Umlauten in der Adresse werden gelesen, auch nach einer Weiterleitung.
- Hat ein Server abgelehnt, gilt die Pause auch dann weiter, wenn die Adresse der Quelle inzwischen geändert wurde.
- Beim Einspielen wird zuerst getestet, ob die neue Version auf dem Server startet. Wenn nicht, bleibt die alte.

## 1.14.0

- Bei langen Touren nennt Discord jetzt jeden Termin, wenn nötig in mehreren Nachrichten. Bisher fehlten ab etwa neun Terminen die übrigen ohne Hinweis und kamen auch später nicht.
- Eine Quelle, die über wenige Tage in Schritten ausfällt, wird gemeldet. Verglichen wird mit dem höchsten Wert der letzten drei Tage statt nur mit der Prüfung davor.
- Ein sehr langsamer Server kann keine ganze Prüfung mehr kosten. Jede Antwort hat höchstens etwa eine Minute, und bei einem Abbruch bleibt erhalten, was schon geprüft ist; der Wochenbericht zählt ihn als Fehlschlag.
- Ist die Webseite kurz nicht erreichbar, versucht es die Prüfung nach zehn Sekunden und nach einer Minute noch einmal. Bisher fiel sie bis zum nächsten Lauf aus.
- Auf dem Server prüft „sudo konzertradar“ mit dem Gedächtnis des Dienstes und hält dessen Sperrpausen ein. Ohne „sudo“ zeigt es dort nur noch den Stand der Webseite.

## 1.13.0

- München Ticket wird jetzt gelesen, mit allen Veranstaltungen. Bisher sah das Programm dort nur die Startseite ohne Termine.
- Bei großen Portalen reicht ein Verzeichnis aller Adressen (`sitemap.xml`). Geöffnet werden dann nur die Seiten, in deren Adresse einer der Künstler steht.

## 1.12.0

- Datumsangaben wie „23rd January 2027“ werden erkannt. Im Eventim Apollo London fehlte dadurch mehr als die Hälfte der Konzerte.
- Auch portugiesische, polnische, tschechische, ungarische, dänische, schwedische, katalanische und österreichische Monatsnamen werden gelesen, dazu „12-07-2027“ und „2027/07/12“.
- Nach jeder neuen Version werden alle Quellen automatisch einmal neu gelesen. So bleibt kein altes Ergebnis stehen, das eine Verbesserung noch nicht kennt.

## 1.11.0

- Künstlernamen werden auch ohne Akzente und Umlaute gefunden, zum Beispiel „ROSALIA“ für „Rosalía“. Viele Hallen schreiben sie so.
- Ein Künstler kann mehrere Schreibweisen haben. Kommt auf der Webseite eine dazu, werden alle Quellen damit sofort neu gelesen.

## 1.10.2

- „sudo konzertradar push-test“ schickt jetzt zwei Beispiele: ein neues Tourdatum mit dem Link „An die Webseite melden“ und eine Absage. Beide sind klar als Test markiert.
- TivoliVredenburg Utrecht, Ancienne Belgique Brüssel und das FZW Dortmund werden ganz gelesen. Bisher fehlten dort die spätesten Konzerte.
- Die Termine im Tottenham Hotspur Stadium London werden erkannt.
- Der Mojo Club Hamburg steht nicht mehr fälschlich unter „Nur zum Teil gelesen“.

## 1.10.1

- Eine neue Tour mit vielen Terminen oder langen Adressen kommt sicher in Discord an. Bisher konnte der lange Link „An die Webseite melden“ die Nachricht verdrängen oder blockieren.
- Die Meldung an die Webseite nennt jedes Datum mit der Seite, auf der es steht. Passen nicht alle hinein, steht dabei, wie viele fehlen.
- Ein Konzert, das auf der Webseite schon abgesagt ist, wird nicht mehr als neues Tourdatum gemeldet.
- Die Nachricht über eine Absage verlinkt die Webseite statt der alten Tourseite.
- Orte wie „Paris, La Défense Arena“ und „Manchester, Co-op Live“ werden erkannt.

## 1.10.0

- Unter neuen Tourdaten und ausgefallenen Quellen steht jetzt der Link „An die Webseite melden“. Er öffnet eine ausgefüllte Meldung auf GitHub, die du nur noch abschickst; die tägliche Prüfung kümmert sich darum. Bei Tourdaten, die schon auf der Webseite stehen, fehlt er.
- Eine Absage, die auf der Webseite eingetragen wird, kommt als eigene Nachricht. Wenn bekannt, steht dabei, wie es mit der Erstattung läuft.

## 1.9.2

- Das Hallenstadion Zürich wird ganz gelesen, nicht nur die ersten zehn Termine.
- Auch Listen, die eine Halle erst beim Klick auf „mehr laden“ holt, können über mehrere Seiten gelesen werden.

## 1.9.1

- Eine Prüfung ist schneller fertig, weil 32 statt 8 Server gleichzeitig dran sind. Jeder einzelne Server bekommt weiter nur einen Abruf nach dem anderen, mit denselben Pausen.
- „sudo konzertradar update“ wartet nicht mehr auf die Prüfung, sie läuft im Hintergrund weiter.
- Das Protokoll nennt jeden Server, der länger als eine Minute braucht, bisher erst ab fünf Minuten.

## 1.9.0

- Tourseiten der Künstler werden gelesen, mit allen Städten im Gebiet, sobald dort ein Datum steht. Den Anfang macht die Seite von Maluma, weitere brauchen `tourliste` in `data/kuenstler.json`.
- Konzerte im Herbst und Winter gelten nicht mehr als vergangen, wenn auf der Seite nur „19. Dez.“ unter der Überschrift „Dezember 2027“ steht.
- Viele Hallen werden viel weiter gelesen, zum Beispiel Uber Arena, Uber Eats Music Hall, Roundhouse London und Roig Arena Valencia.
- Bei Veranstaltern mit Konzerten in vielen Städten steht jetzt meist die Stadt dabei.
- Partys wie „Bad Bunny Songs & Coded Artists“ lösen keine Nachricht aus.
- Zeigt eine weitere Seite nur dasselbe Programm noch einmal, endet das Lesen dort.

## 1.8.2

- Konzerte auf hinteren Seiten eines Programms werden auch gefunden, wenn sie nur in Skripten stehen.
- Mehrere Abende wie „July 7+8+9, 2027“ oder „Columbia Theater 4 - 6. Juli“ werden vollständig erkannt.
- Eine Tour wie „Maluma Night: World Tour“ gilt nicht mehr als Party, eine Party am 1. bis 9. eines Monats nicht mehr als Konzert.
- Reicht die Zeit nicht, kommen auch bei mehreren Quellen auf einem Server die übrigen beim nächsten Mal zuerst dran.
- Die freiwillige Ticketmaster-Abfrage hat ein eigenes Zeitlimit und kann keine Prüfung mehr zum Abbruch bringen.

## 1.8.1

- Die Nachricht über eine neue Version ist kürzer und verlinkt alle Änderungen.

## 1.8.0

- Fällt eine Künstlerquelle oder die freiwillige Ticketmaster-Abfrage zwei Tage lang aus, kommt eine Nachricht. Bisher stand das nur in „konzertradar quellen“.
- Eine Hallenseite, die sich nie mehr ändert, fällt jetzt auf. Bisher zählten dort auch vergangene Termine weiter.
- Dauert eine Prüfung zu lange, bleibt das bisher Gelesene erhalten, und der nächste Lauf beginnt mit dem Rest. Langsame Server stehen im Protokoll.
- Ticketmaster: Scheitert die Abfrage für einen Künstler, bleiben die Termine der anderen erhalten, und es werden mehr Treffer gelesen.
- Fehler behoben: Wurde ein als ausgefallen vermerktes Festival in der Liste zur Halle, brach jede Prüfung ab.

## 1.7.1

- Steht ein Konzert erst auf einer hinteren Seite des Programms, verdeckt eine Party am selben Tag es nicht mehr.
- Touren wie „Maluma Party-Tour“ oder „Partytour“ und Abende wie „Maluma Night II“ werden wieder gemeldet.
- Programme auf mehreren Seiten werden vollständiger gelesen, auch mit anderen Zeichensätzen und nach Weiterleitungen.
- Aus „Jul 9 - 18+“ (Altersangabe) oder „Halle 4 - 8. Juli“ werden keine zusätzlichen Abende mehr.
- Der Wochenbericht nennt wirklich jede Party einmal, auch wenn es mehr als fünf sind.

## 1.7.0

- Partys und Tributes wie „A Tribute to Bad Bunny Party“ lösen keine Meldung mehr aus.
- Sie verschwinden nicht: „konzertradar“ zeigt sie in einem eigenen Abschnitt, und der Wochenbericht nennt jede einmal.
- Ist nicht eindeutig, ob es ein Konzert ist, etwa bei „Maluma + Aftershowparty“, kommt die Meldung weiterhin.

## 1.6.0

- Mit der Webseite kommen 43 neue Quellen dazu: 32 Clubs in Deutschland und elf Veranstalter, vor allem für kleinere Konzerte wie die von Chefket.
- Programme mit dem Monat als Überschrift („Januar 2027“, darunter „Freitag 08“) werden gelesen, zum Beispiel im WERK 2 in Leipzig.
- Knöpfe wie „Mehr laden“ führen das Programm zur nächsten Seite, zum Beispiel im Zoom in Frankfurt.
- Partys mit der Musik eines Künstlers sind jetzt auch dann als „vielleicht nur eine Party“ markiert, wenn sie nur im Seitentext stehen.

## 1.5.0

- Mehrere Abende in einer Angabe („7. und 8. Juli“, „del 26 al 28 de ene.“) werden vollständig gelesen, bisher zählte nur der letzte.
- Verteilt eine Halle ihr Programm auf mehrere Seiten, liest das Programm alle. Das hilft bei Palladium und E-Werk in Köln.
- „konzertradar quellen“ zeigt, welche Hallen nur zum Teil gelesen wurden, zum Beispiel die Uber Arena.
- Zeigt eine Halle statt des Programms nur „One moment, please“, gilt sie nicht mehr als geprüft.

## 1.4.1

- Festivals: Ein geändertes Datum wirkt sofort, auch wenn die Festivalseite gleich geblieben ist. Namen aus dem Line-up eines anderen Jahres lösen keine Nachricht mehr aus.
- Festivals: Was schon auf der Webseite steht, kommt nicht noch einmal. Ist eine Festivalseite zwei Tage nicht lesbar, kommt eine Nachricht.
- Deutsche Daten direkt nach einer Jahreszahl („Herbst 2027. 12.06.“) werden wieder richtig gelesen.
- Einzelne Aussetzer des Vorverkaufs-Alarms mit gelungenen Läufen dazwischen gelten nicht mehr als Störung.

## 1.4.0

- Festivals: Steht einer der Künstler im Line-up von splash!, Openair Frauenfeld, Summerjam oder Mad Cool, kommt eine Nachricht.
- Neue Hallen und Stadien, unter anderem in Wien, Lissabon, Stockholm, Krakau, Budapest, Düsseldorf, Köln und London.
- Ungarische Datumsangaben wie „2027. 03. 09.“ werden richtig gelesen.

## 1.3.3

- „sudo konzertradar update“ zeigt am Anfang die aktuelle Version und am Ende, welche neue Version erfolgreich installiert wurde.

## 1.3.2

- Sicherheit: Adressen in Texten fremder Seiten sind in Discord nicht mehr anklickbar. Anklickbar ist nur noch der Link am Ende der Nachricht.
- Sehr lange Seiten mit vielen Absagen halten die Prüfung nicht mehr auf.

## 1.3.1

- Fällt der Vorverkaufs-Alarm aus, kommt nach etwa einer halben Stunde eine Störungsmeldung.
- Auch Abstürze, Zeitüberschreitungen und eine volle Platte werden jetzt gemeldet.
- Der Vorverkaufs-Alarm funktioniert auch bei voller Platte.
- Ist Discord kurz gestört, versucht das Programm es sofort noch einmal statt erst Stunden später.

## 1.3.0

- Vorverkaufs-Alarm: Nachricht am Vortag und 20 Minuten vor dem Start, mit Ticketlink und Tipp.
- Warnung, wenn eine Halle zwei Tage lang plötzlich keine Termine mehr liefert.
- Kurzer Wochenbericht am Sonntag.
- Hinweis auf neue Versionen, eingespielt mit „sudo konzertradar update“.
