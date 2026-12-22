#!/usr/bin/env python3
"""Bringt alle JSON-Dateien in data/ in das feste Format des Konzert-Radars.

Format: UTF-8, Umlaute nicht maskiert, Einrückung 1 Leerzeichen je Ebene, Zeilenende am Schluss.
So können Menschen und Skripte die Dateien gleich schreiben, und Diffs bleiben klein.

Aufruf im Repo-Ordner:
  python3 tools/fmt.py          Dateien neu schreiben
  python3 tools/fmt.py --check  nur prüfen, Code 1 wenn eine Datei abweicht (für check.py und CI)
Nur Standardbibliothek.
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def kanonisch(daten):
    return json.dumps(daten, ensure_ascii=False, indent=1) + "\n"


def eindeutig(paare):
    """Für json.load: Gleiche Schlüssel melden. Sonst bliebe nur der letzte Eintrag, der andere wäre still weg."""
    d = {}
    for k, v in paare:
        if k in d:
            raise ValueError(f"Schlüssel „{k}“ steht doppelt")
        d[k] = v
    return d


def dateien():
    return sorted(glob.glob(os.path.join(ROOT, "data", "*.json")))


def abweichend():
    """Liste der Dateien (relativ zum Repo), deren Inhalt nicht dem festen Format entspricht."""
    raus = []
    for pfad in dateien():
        with open(pfad, encoding="utf-8") as f:
            text = f.read()
        try:
            soll = kanonisch(json.loads(text))
        except ValueError:
            continue  # ungültiges JSON meldet check.py selbst
        if text != soll:
            raus.append(os.path.relpath(pfad, ROOT))
    return raus


def main(argv):
    if "--check" in argv:
        falsch = abweichend()
        for name in falsch:
            print(f"{name}: nicht im festen Format, bitte python3 tools/fmt.py ausführen")
        return 1 if falsch else 0
    for pfad in dateien():
        with open(pfad, encoding="utf-8") as f:
            daten = json.load(f, object_pairs_hook=eindeutig)
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(kanonisch(daten))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
