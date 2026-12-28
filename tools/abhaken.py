#!/usr/bin/env python3
"""Trägt ein, welche Seiten aus dem Prüfplan angesehen wurden (`geprueft`, `ergebnis`, `versucht` in data/).

Aufruf im Repo-Ordner, eine Seite je Zeile:
  python3 tools/abhaken.py <<'ENDE'
  https://halle.de/programm | Im Programm stand kein Termin der Künstler.
  https://weg.de/ | ! Server lehnt ab (403)
  https://ovo.uk/events | Kein Termin von Pritam im Spielplan. | pritam
  https://ovo.uk/events | Kein Termin der Künstler im Spielplan. | -
  ENDE
- Gelesene Seite: setzt `geprueft` auf heute und `ergebnis` auf den Text.
- `!` vor dem Text: Seite war nicht lesbar. Setzt nur `versucht` auf heute, `geprueft` und `ergebnis` bleiben.
- Dritter Teil: Schlüssel des Künstlers, nötig, wenn mehrere Künstler dieselbe Adresse als Quelle haben.
  `-` meint den Eintrag in portale.json mit dieser Adresse (z. B. eine Halle, die auch Quelle von Künstlern ist).
Fehlt bei einer Zeile etwas, wird nichts geschrieben. Adressen, die nicht in den Daten stehen (z. B. die Suche bei
Eventim), nennt das Skript nur. Termine und `treffer` ändert es nicht. Nur Standardbibliothek.
"""
import os
import sys

import fmt
from plan import ROOT, jetzt_berlin, lade


def eintraege(A, P):
    """Alle Einträge mit Adresse: Liste von (Schlüssel des Künstlers oder leer, Eintrag)."""
    return ([(k, c) for k, x in A.items() for c in x.get("quellen") or []]
            + [("", e) for kat in P for e in kat.get("eintraege") or []])


def abhaken(zeilen, A, P, heute):
    """Ändert A und P. Gibt (Zahl gelesen, Zahl nicht lesbar, unbekannte Adressen, Fehler) zurück."""
    alle, auftraege, unbekannt, fehler = eintraege(A, P), [], [], []
    for z in filter(None, map(str.strip, zeilen)):
        url, text, wer = (*(t.strip() for t in z.split(" | ")), "", "")[:3]
        treffer = [(k, e) for k, e in alle if e.get("url") == url and (not wer or k == wer.strip("-"))]
        if not text.lstrip("! "):
            fehler.append(f"Text fehlt: {z}")
        elif wer and wer != "-" and wer not in A:
            fehler.append(f"Künstler „{wer}“ gibt es nicht: {z}")
        elif not treffer:
            unbekannt.append(url)
        elif len({k for k, _ in treffer if k}) > 1 and not text.startswith("!"):
            fehler.append(f"Mehrere Künstler haben diese Adresse, Schlüssel ergänzen ({', '.join(k or '-' for k, _ in treffer)}): {z}")
        else:
            auftraege.append((text, [e for _, e in treffer]))
    if fehler:
        return 0, 0, unbekannt, fehler
    gelesen = 0
    for text, treffer in auftraege:
        gelesen += not text.startswith("!")
        for e in treffer:
            if text.startswith("!"):
                e["versucht"] = heute
            else:
                e.update(geprueft=heute, ergebnis=text)
                e.pop("versucht", None)
    return gelesen, len(auftraege) - gelesen, unbekannt, []


def main():
    kuenstler, portale = lade("kuenstler.json"), lade("portale.json")
    gelesen, nicht, unbekannt, fehler = abhaken(sys.stdin, kuenstler["kuenstler"], portale["portale"],
                                                jetzt_berlin().date().isoformat())
    for u in unbekannt:
        print(f"Nicht in den Daten, nichts eingetragen: {u}")
    if fehler:
        print("\n".join(fehler), "Nichts geschrieben.", sep="\n", file=sys.stderr)
        return 1
    for name, daten in (("kuenstler.json", kuenstler), ("portale.json", portale)):
        with open(os.path.join(ROOT, "data", name), "w", encoding="utf-8") as f:
            f.write(fmt.kanonisch(daten))
    print(f"{gelesen} Seiten als geprüft eingetragen, {nicht} als nicht lesbar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
