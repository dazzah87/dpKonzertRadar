#!/usr/bin/env python3
"""Öffnet die Seite in Chrome und prüft, ob app.js sie aus den Daten aufbaut.

Aufruf im Repo-Ordner: python3 tools/browsertest.py
Nur Standardbibliothek und ein installiertes Chrome oder Chromium (sonst Pfad in CHROME_PATH). Läuft auch auf GitHub.
Klicks, Filter und Handybreite prüft tools/smoke.js.
"""
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = ("google-chrome", "chromium", "chromium-browser")


class Server(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def lade_seite(chrome):
    """Die Seite, wie sie nach dem Ausführen von app.js aussieht."""
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Server, directory=ROOT)) as s, \
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            # Ohne Sandbox, weil sie auf GitHub und als root nicht startet. Geöffnet wird nur die eigene Seite
            return subprocess.run(
                [chrome, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={profil}",
                 "--virtual-time-budget=10000", "--dump-dom", f"http://127.0.0.1:{s.server_port}/"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, check=True).stdout.decode("utf-8")
        finally:
            s.shutdown()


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
    for satz in ("Die Daten konnten nicht geladen werden", "Nicht alles konnte geladen werden"):
        if satz in html:
            fehler.append(f"Seite meldet: {satz}")
    return fehler


def main():
    chrome = os.environ.get("CHROME_PATH") or next(filter(None, map(shutil.which, CHROME)), None)
    if not chrome:
        print("FEHLER  Chrome nicht gefunden, Pfad in CHROME_PATH angeben")
        return 1

    def lade(name):
        with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
            return json.load(f)
    fehler = pruefe(lade_seite(chrome), len(lade("kuenstler.json")["kuenstler"]), len(lade("portale.json")["portale"]))
    for f in fehler:
        print("FEHLER ", f)
    if not fehler:
        print("Seite baut sich im Browser vollständig auf.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
