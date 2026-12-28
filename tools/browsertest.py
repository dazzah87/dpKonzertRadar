#!/usr/bin/env python3
"""Öffnet die Seite in Chrome und prüft, ob app.js sie richtig und vollständig aus den Daten aufbaut.

Aufruf im Repo-Ordner: python3 tools/browsertest.py
Nur Standardbibliothek und ein installiertes Chrome oder Chromium (sonst Pfad in CHROME_PATH). Läuft auch auf GitHub.

1. Die Seite, wie Besucher sie sehen: Jeder Künstler und jede Portalgruppe ist da.
2. tools/seitentest.js in der Seite, mit den echten Daten und mit den Beispielen aus beispiele(): Jeder Termin steht
   in Liste, Filtern und Kalender. So fällt auf, wenn eine Änderung an app.js ein Konzert still verschluckt.
3. Fällt eine Datendatei aus, sagt die Seite das, statt leer zu bleiben.
Handybreite, Tastatur und Zurück-Button prüft tools/smoke.js.
"""
import contextlib
import functools
import http.server
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import timedelta

from plan import ROOT, jetzt_berlin, lade

CHROME = ("google-chrome", "chromium", "chromium-browser")


class Server(http.server.SimpleHTTPRequestHandler):
    """Liefert das Repo aus, einzelne Dateien auf Wunsch ersetzt (Pfad → Text, None = 404).

    Was tools/seitentest.js meldet, landet in der Warteschlange ergebnis."""

    def __init__(self, *a, ersatz, ergebnis, **k):
        self.ersatz, self.ergebnis = ersatz, ergebnis
        super().__init__(*a, **k)

    def do_GET(self):
        if self.path not in self.ersatz:
            return super().do_GET()
        text = self.ersatz[self.path]
        if text is None:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/html" if self.path == "/" else "application/json")
        self.end_headers()
        self.wfile.write(text.encode("utf-8"))

    def do_POST(self):
        self.ergebnis.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def im_browser(chrome, *optionen, ersatz=None):
    """Startet Server und Chrome mit der Seite. Gibt (Chrome, Ergebnisse) und räumt danach beides weg."""
    ergebnis = queue.Queue()
    handler = functools.partial(Server, directory=ROOT, ersatz=ersatz or {}, ergebnis=ergebnis)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as s, \
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        # Ohne Sandbox, weil sie auf GitHub und als root nicht startet. Geöffnet wird nur die eigene Seite
        p = subprocess.Popen(
            [chrome, "--headless", "--no-sandbox", "--disable-gpu", "--force-prefers-reduced-motion",
             "--disable-background-networking", "--no-first-run", f"--user-data-dir={profil}", *optionen,
             f"http://127.0.0.1:{s.server_port}/"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            yield p, ergebnis
        finally:
            p.terminate()
            p.communicate()
            s.shutdown()


def lade_seite(chrome, ersatz=None):
    """Die Seite, wie sie nach dem Ausführen von app.js aussieht."""
    with im_browser(chrome, "--virtual-time-budget=10000", "--dump-dom", ersatz=ersatz) as (p, _):
        return p.communicate(timeout=60)[0].decode("utf-8")


def beispiele(heute, kuenstler):
    """Termine mit allem, was in den echten Daten gerade fehlt: jede Stufe, Absagen, Festivals, Vergangenes."""
    a, b, c, d = list(kuenstler)[:4]

    def tag(n):
        return (heute + timedelta(days=n)).isoformat()

    def termin(kuenstler, stadt, n=None, status="best", **felder):
        e = {"kuenstler": kuenstler, "stadt": stadt, "land": "Deutschland", "halle": "Testhalle", "status": status,
             "seit": "2026-12-01", "belege": ["gut"], **({"datum": "2028"} if n is None else {"datum_iso": tag(n)})}
        return {**e, **felder}

    start = [{"art": "Presale", "start": tag(5) + "T10:00", "weg": "Newsletter", "url": "https://example.org/p"}]
    ticket = [{"name": "Halle", "url": "https://example.org/t"}]
    return {
        "belege": {"gut": {"name": "Halle", "url": "https://example.org/"},
                   "schwach": {"name": "Portal", "url": "https://example.org/s", "schwach": True},
                   "alt": {"name": "Ohne https", "url": "http://example.org/"}},
        "termine": [
            # Vier Abende in einer Halle werden eine Zeile, der dritte ist abgesagt
            termin(a, "Köln", 100, "vvk", tickets=ticket, zeit="20:00"), termin(a, "Köln", 101, "ausv"),
            termin(a, "Köln", 102, "abg"), termin(a, "Köln", 140),
            # Gleiche Stadt, andere Halle: eigene Zeile
            termin(a, "Köln", 103, halle="Andere Halle"),
            termin(a, "London", 60, land="Großbritannien", zeit="19:30", verkauf=start, tickets=ticket),
            termin(a, "Absagestadt", 70, "abg", verkauf=start),
            termin(b, "Lissabon", 80, "unb", land="Portugal", belege=["schwach"], festival="Fest", datum_bis=tag(83),
                   zeit="18:00"),
            termin(b, "Lyon", 90, "versch", land="Frankreich", verschoben_von=tag(10), geaendert=tag(0)),
            termin(b, "Dublin", 95, land="Irland", zeit="19:00"), termin(b, "Athen", 96, land="Griechenland", zeit="21:00"),
            termin(b, "Neue Absage", None, "abg", geaendert=tag(-30)),
            termin(b, "Alte Absage", None, "abg", geaendert=tag(-31)),
            termin(b, "Heute", 0), termin(b, "Letzter Tag", -2, datum_bis=tag(0)), termin(d, "Gestern", -1),
            termin(c, "Berlin", None, "ang", halle="Halle noch nicht bekannt", entfernung="in Berlin", verkauf=start),
            termin(c, "Hamburg", None, "ger", halle="", belege=["schwach"]),
            termin(c, "Nürnberg", 200, "ang", halle="Halle noch nicht bekannt", hinweis="Mit <b>, \"Zitat\"; Komma"),
            termin(c, "Nürnberg", 201, "ang", halle="Halle noch nicht bekannt"),
            termin(c, "Ohnebeleg", 50, belege=["alt"])]}


def seitentest(chrome, daten=None):
    """Führt tools/seitentest.js in der Seite aus, auf Wunsch mit eigenen Terminen. Liste der Fehler."""
    with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
        index = f.read().replace("</body>", '<script src="tools/seitentest.js"></script></body>')
    ersatz = {"/": index}
    if daten:
        ersatz["/data/termine.json"] = json.dumps(daten)
    with im_browser(chrome, "--remote-debugging-port=0", ersatz=ersatz) as (_, ergebnis):
        try:
            return ergebnis.get(timeout=60)
        except queue.Empty:
            return ["tools/seitentest.js ist nicht fertig geworden"]


def pruefe(html, kuenstler, portale):
    """Liste der Fehler. Jeder Künstler hat eine Karte auf Tipps und Quellen, jede Portalgruppe eine Zeile."""
    fehler = []
    for was, muster, soll in (("Künstlerkarten auf Tipps und Quellen", r'<details class="sd"', 2 * kuenstler),
                              ("Gruppen der Ticketportale", r'<details class="sc pk"', portale),
                              ("aktiver Menüpunkt", r'aria-current="page"', 1)):
        ist = len(re.findall(muster, html))
        if ist != soll:
            fehler.append(f"{was}: {ist} statt {soll}")
    if not re.search(r'<div id="list">\s*<', html):
        fehler.append("Terminliste ist leer")
    for satz in ("Die Daten konnten nicht geladen werden", "Nicht alles konnte geladen werden",
                 "Termine werden geladen"):
        if satz in html:
            fehler.append(f"Seite meldet: {satz}")
    return fehler


def main():
    chrome = os.environ.get("CHROME_PATH") or next(filter(None, map(shutil.which, CHROME)), None)
    if not chrome:
        print("FEHLER  Chrome nicht gefunden, Pfad in CHROME_PATH angeben")
        return 1

    K = lade("kuenstler.json")["kuenstler"]
    fehler = pruefe(lade_seite(chrome), len(K), len(lade("portale.json")["portale"]))
    for name, daten in (("Echte Daten", None), ("Beispiele", beispiele(jetzt_berlin().date(), K))):
        fehler += [f"{name}: {f}" for f in seitentest(chrome, daten)]
    for datei, satz in (("termine", "Nicht alles konnte geladen werden: Termine"),
                        ("portale", "Nicht alles konnte geladen werden: Ticketportale"),
                        ("kuenstler", "Die Daten konnten nicht geladen werden")):
        if satz not in lade_seite(chrome, {f"/data/{datei}.json": None}):
            fehler.append(f"Fehlt data/{datei}.json, sagt die Seite es nicht")
    for f in fehler:
        print("FEHLER ", f)
    if not fehler:
        print("Seite baut sich im Browser vollständig auf, kein Termin fehlt.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
