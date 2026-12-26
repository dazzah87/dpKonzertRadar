#!/usr/bin/env python3
"""Prüft, ob ein Künstler vollständig aufgenommen ist. Ablauf: CLAUDE.md, „Neuen Künstler aufnehmen“.

Aufruf im Repo-Ordner:
  python3 tools/kuenstler.py            alle Künstler, nur was fehlt
  python3 tools/kuenstler.py maluma     Prüfliste für einen Künstler
  python3 tools/kuenstler.py --listen   Namen in Seite, Formular, README und CLAUDE.md aus den Daten schreiben
Liest sonst nur. Nur Standardbibliothek. tools/check.py ruft dieselben Prüfungen auf, auch auf GitHub.

Was es für einen Künstler nachweislich nicht gibt, steht mit Grund im Feld `offen`, z. B.
"offen": {"axs": "Am 26.12.2026 per Websuche keine Künstlerseite gefunden."}
"""
import argparse
import contextlib
import glob
import html
import json
import os
import re
import sys
import unicodedata
from datetime import date

import feed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "cli"))
import konzertradar_live as live  # noqa: E402

MIN_QUELLEN = 3
MIN_FARBE = 30  # Abstand im RGB-Raum; darunter sind zwei Punkte auf der Seite kaum zu unterscheiden
FOTO = 320  # Pixel, quadratisch
FREI = re.compile(r"(?:CC0|CC BY(?:-SA)?|Public Domain)(?: \d\.\d)?(?: [A-Z]{2})?")
# Diese Angaben müssen da sein oder in `offen` einen Grund haben
SUCHEN = {
    "foto": lambda x: x.get("foto"),
    "instagram": lambda x: (x.get("social") or {}).get("instagram"),
    "songkick": lambda x: x.get("songkick"),
    "bandsintown": lambda x: x.get("bandsintown"),
    "axs": lambda x: x.get("axs"),
    "vorverkauf": lambda x: (x.get("vorverkauf") or {}).get("wege"),
    "quellen": lambda x: len(x.get("quellen") or []) >= MIN_QUELLEN,
}


def webp_groesse(pfad):
    """(Breite, Höhe) aus dem Kopf einer WebP-Datei, None bei jeder anderen Datei."""
    with open(pfad, "rb") as f:
        b = f.read(30)
    if len(b) < 30 or b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        return None
    if b[12:16] == b"VP8X":
        return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
    if b[12:16] == b"VP8L":
        n = int.from_bytes(b[21:25], "little")
        return (n & 0x3FFF) + 1, (n >> 14 & 0x3FFF) + 1
    return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF


def _angaben(x):
    fehlt = [f for f in ("name", "status", "text", "suchbegriff") if not str(x.get(f) or "").strip()]
    raus = [f"{', '.join(fehlt)} fehlt"] if fehlt else []
    s = x.get("schreibweisen", [])
    if not isinstance(s, list) or not all(isinstance(t, str) and re.search(r"\w", t) for t in s):
        raus.append("schreibweisen muss eine Liste von Namen sein")
    return raus


def _rgb(farbe):
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(farbe))
    return tuple(bytes.fromhex(m.group(1))) if m else None


def _farbe(k, x, A):
    a = _rgb(x.get("farbe"))
    if not a:
        return ["sechsstellige #hex-Farbe fehlt"]
    return [f"zu ähnlich wie {y.get('name', j)} ({y['farbe']})" for j, y in A.items()
            if j != k and (b := _rgb(y.get("farbe"))) and sum((p - q) ** 2 for p, q in zip(a, b)) < MIN_FARBE ** 2]


def _offen(x):
    offen = x.get("offen") or {}
    if not isinstance(offen, dict):
        return ["muss ein Objekt aus Angabe und Grund sein"]
    raus = [f"{f}: unbekannte Angabe, möglich: {', '.join(SUCHEN)}" for f in offen if f not in SUCHEN]
    raus += [f"{f}: Grund fehlt" for f, g in offen.items() if not (isinstance(g, str) and g.strip())]
    return raus + [f"{f}: ist inzwischen eingetragen, Grund löschen" for f in offen if f in SUCHEN and SUCHEN[f](x)]


def _foto(k, x):
    f = x.get("foto")
    if not f:
        return []
    raus, datei = [], str(f.get("datei", ""))
    if datei != f"img/{k}.webp":
        raus.append(f"Datei muss img/{k}.webp heißen, nicht {datei!r}")
    elif not os.path.isfile(pfad := os.path.join(ROOT, datei)):
        raus.append(f"Datei fehlt: {datei}")
    elif webp_groesse(pfad) != (FOTO, FOTO):
        raus.append(f"{datei} muss ein WebP mit {FOTO} x {FOTO} Pixeln sein")
    if not FREI.fullmatch(str(f.get("lizenz", ""))):
        raus.append(f"Lizenz {f.get('lizenz')!r} ist nicht als frei bekannt (CC0, CC BY, CC BY-SA)")
    return raus


def _websuche(x):
    w = x.get("websuche") or {}
    fehlt = [f for f in ("namen", "sprachen", "medien") if not w.get(f)]
    return [f"{', '.join(fehlt)} fehlt"] if fehlt else []


def _ohne_akzente(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def erkannt(namen, schreibweise):
    """Findet das Programm in cli/ ein Konzert, wenn der Name auf der Seite einer Halle so geschrieben ist?"""
    halle = {"name": "Testhalle", "url": "https://halle.example/", "stadt": "Berlin", "land": "Deutschland",
             "halle": True, "portal": True}
    text = f"<li>12.07.2027 <b>{html.escape(schreibweise)}</b></li>"
    return bool(live.auswerten(text, {"x": namen}, halle, date(2027, 1, 1))[0])


def _name_in_cli(k, x, A, orte):
    if _angaben(x):  # steht dort schon
        return []
    namen = (x["name"], *x.get("schreibweisen", []))
    formen = dict.fromkeys(f for n in namen for f in (n, n.upper(), _ohne_akzente(n)))
    raus = [f"cli/ erkennt „{f}“ nicht" for f in formen if not erkannt(namen, f)]
    for n in namen:
        raus += [f"„{n}“ steckt auch im Namen „{o}“, das gäbe falsche Meldungen" for o in orte if live.nennt(n, live.norm(o))]
        raus += [f"„{n}“ steckt auch im Künstler „{y['name']}“" for j, y in A.items()
                 if j != k and y.get("name") and live.nennt(n, live.norm(y["name"]))]
    return raus


def ortsnamen(P):
    """Hallen, Portale, Festivals, Städte und Länder: Heißt ein Künstler so, meldet cli/ jede Nennung."""
    namen = [e.get("name") for kat in P for e in kat.get("eintraege") or []]
    return [n for n in dict.fromkeys([*namen, *live.STAEDTE, *live.LAENDER.values()]) if n]


def pruefliste(k, A, orte=()):
    """[(Bereich, [was fehlt])] für einen Künstler, in der Reihenfolge des Ablaufs in CLAUDE.md."""
    x = A[k]
    offen = x.get("offen") if isinstance(x.get("offen"), dict) else {}
    raus = [("Angaben", _angaben(x)), ("Farbe", _farbe(k, x, A)), ("Name in cli/", _name_in_cli(k, x, A, orte)),
            ("Websuche", _websuche(x))]
    for f, da in SUCHEN.items():
        was = f"weniger als {MIN_QUELLEN}" if f == "quellen" else "fehlt"
        mangel = [] if da(x) or f in offen else [f"{was}: eintragen oder Grund in „offen“ nennen"]
        raus.append((f, mangel + (_foto(k, x) if f == "foto" else [])))
    return raus + [("offen", _offen(x))]


# --- Stellen, an denen die Namen fest im Text stehen --------------------------------------------------------------

def _yaml(name):
    """Name als YAML-Wert; was YAML anders lesen könnte (1975, No, mit Doppelpunkt), kommt in Anführungszeichen."""
    einfach = re.fullmatch(r"[^\W\d_][\w .-]*", name) and name.casefold() not in (
        "y", "n", "yes", "no", "on", "off", "true", "false", "null")
    return name if einfach else json.dumps(name, ensure_ascii=False)


STELLEN = {
    "README.md": (r"(?<=Kommende Konzerte von ).+?(?= in Deutschland)", feed.aufzaehlung),
    "index.html": (r"(?<=kommender Konzerte von ).+?(?= in Deutschland)", lambda n: html.escape(feed.aufzaehlung(n))),
    "manifest.webmanifest": (r"(?<=Kommende Konzerte von ).+?(?= in Deutschland)",
                             lambda n: json.dumps(feed.aufzaehlung(n), ensure_ascii=False)[1:-1]),
    "CLAUDE.md": (r"(?<=\*\*Nur diese Künstler:\*\* ).+?(?=\. Neue Künstler)", ", ".join),
    ".github/ISSUE_TEMPLATE/quelle.yml": (r"(?<=        - allgemein\n)(?: {8}- .+\n)+",
                                          lambda n: "".join(f"        - {_yaml(x)}\n" for x in n)),
}


def listen(A):
    """{Datei: Text mit den Namen aus den Daten}, None, wenn die Stelle in der Datei fehlt. Dazu die alten Texte."""
    namen, alt, neu = [x["name"] for x in A.values()], {}, {}
    for datei, (rx, schreibe) in STELLEN.items():
        alt[datei] = ""  # fehlt die Datei, fehlt auch die Stelle
        with contextlib.suppress(OSError), open(os.path.join(ROOT, datei), encoding="utf-8") as f:
            alt[datei] = f.read()
        text, n = re.subn(rx, lambda m: schreibe(namen), alt[datei], count=1)
        neu[datei] = text if n else None
    return alt, neu


def pruefe_listen(A):
    """[(Datei, was nicht stimmt)] für die Namen im Text und für übrig gebliebene Fotos."""
    alt, neu = listen(A)
    raus = [(d, "Stelle mit den Künstlernamen nicht gefunden (STELLEN in tools/kuenstler.py)" if t is None else
             "Künstlernamen passen nicht zu kuenstler.json: python3 tools/kuenstler.py --listen ausführen")
            for d, t in neu.items() if t != alt[d]]
    return raus + [(f"img/{f}", "gehört zu keinem Künstler") for f in sorted(map(os.path.basename, glob.glob(os.path.join(ROOT, "img", "*"))))
                   if os.path.splitext(f)[0] not in A]


def lade(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    p = argparse.ArgumentParser(description="Prüft, ob Künstler vollständig aufgenommen sind")
    p.add_argument("schluessel", nargs="?", help="Schlüssel aus data/kuenstler.json, z. B. maluma")
    p.add_argument("--listen", action="store_true", help="Namen in Seite, Formular, README und CLAUDE.md schreiben")
    a = p.parse_args(argv)
    A, orte = lade("kuenstler.json")["kuenstler"], ortsnamen(lade("portale.json")["portale"])
    if a.schluessel and a.schluessel not in A:
        p.error(f"„{a.schluessel}“ steht nicht in data/kuenstler.json. Möglich: {', '.join(A)}")
    if a.listen:
        alt, neu = listen(A)
        for d, t in neu.items():
            if t not in (None, alt[d]):
                with open(os.path.join(ROOT, d), "w", encoding="utf-8") as f:
                    f.write(t)
                print(f"geschrieben: {d}")
    zahl = 0
    for k in [a.schluessel] if a.schluessel else A:
        for bereich, mangel in pruefliste(k, A, orte):
            zahl += len(mangel)
            grund = (A[k].get("offen") or {}).get(bereich) if not mangel else ""
            if mangel or a.schluessel:
                print(f"{'FEHLT' if mangel else 'offen' if grund else 'ok   '} {k}, {bereich}"
                      + (f": {'; '.join(mangel) or grund}" if mangel or grund else ""))
    for d, was in pruefe_listen(A):
        zahl += 1
        print(f"FEHLT {d}: {was}")
    print(f"{zahl} offene Punkte." if zahl else "Vollständig.")
    return 1 if zahl else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
