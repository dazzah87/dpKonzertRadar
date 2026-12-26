#!/usr/bin/env python3
"""Schreibt feed.xml (RSS 2.0) aus data/aenderungen.json.

Aufruf im Repo-Ordner: python3 tools/feed.py
Nur Standardbibliothek, keine Abhängigkeiten. Nach jeder täglichen Prüfung ausführen.
"""
import hashlib, json, os
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

SEITE = "https://dazzah87.github.io/dpKonzertRadar/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def aufzaehlung(namen):
    """„A, B und C“, auch für die Texte, die tools/kuenstler.py schreibt."""
    *vorne, letzter = namen
    return ", ".join(vorne) + " und " + letzter if vorne else letzter


def erzeuge():
    """Der Feed als Text; tools/check.py vergleicht ihn mit feed.xml."""
    with open(os.path.join(ROOT, "data", "aenderungen.json"), encoding="utf-8") as f:
        L = json.load(f)
    with open(os.path.join(ROOT, "data", "kuenstler.json"), encoding="utf-8") as f:
        A = json.load(f).get("kuenstler", {})
    namen = aufzaehlung([x["name"] for x in A.values()])
    items = []
    for i, c in enumerate(L.get("aenderungen", [])[:50]):
        d = datetime.strptime(c["datum"], "%Y-%m-%d").replace(hour=7, tzinfo=timezone.utc)
        name = A.get(c.get("kuenstler") or "", {}).get("name", "")
        titel = (name + ": " if name else "") + c["text"]
        link = c.get("url") if str(c.get("url", "")).startswith("https://") else SEITE + "#neu-h"
        guid = c["datum"] + "-" + hashlib.sha1(titel.encode()).hexdigest()[:10]
        items.append(
            "<item>"
            f"<title>{escape(titel[:120])}</title>"
            f"<description>{escape(titel)}</description>"
            f"<link>{escape(link)}</link>"
            f'<guid isPermaLink="false">{escape(guid)}</guid>'
            f"<pubDate>{format_datetime(d)}</pubDate>"
            "</item>")
    stand = datetime.strptime(L.get("stand", "2026-12-19"), "%Y-%m-%d").replace(hour=7, tzinfo=timezone.utc)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0"><channel>'
            "<title>Konzert-Radar: Änderungen</title>"
            f"<link>{SEITE}</link>"
            f"<description>Neue und geänderte Konzerttermine von {escape(namen)} in Deutschland und Europa.</description>"
            "<language>de</language>"
            f"<lastBuildDate>{format_datetime(stand)}</lastBuildDate>"
            + "".join(items) + "</channel></rss>\n")


def main():
    xml = erzeuge()  # erst fertig bauen, sonst bliebe bei einem Fehler eine leere Datei
    with open(os.path.join(ROOT, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(xml)

if __name__ == "__main__":
    main()
