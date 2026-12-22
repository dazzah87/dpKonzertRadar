#!/usr/bin/env python3
"""Prüfplan für heute: was die tägliche Prüfung ansehen muss.

Aufruf im Repo-Ordner:
  python3 tools/plan.py                 Plan für heute (Datum in Europe/Berlin)
  python3 tools/plan.py --datum 2027-01-04
Liest nur data/*.json und gibt eine Liste in Markdown aus. Nur Standardbibliothek.

Vier Teile (siehe CLAUDE.md, „Tägliche Prüfung: Ablauf“):
1. Täglich je Künstler: Songkick, Bandsintown, AXS, Eventim, Ticketmaster DE und UK, alle Quellen mit Treffer.
2. Portale nach Wochentag (ROTATION, Hallen in Deutschland donnerstags, übrige Hallen freitags).
3. Überfällig: Quellen und Portale, die länger als UEBERFAELLIG Tage nicht geprüft wurden.
4. Websuche: feste Suchanfragen je Künstler aus dem Feld `websuche` (Portale, Sprachen, Medien, Vorverkauf).
"""
import json
import os
import sys
from datetime import date, datetime, timezone
from urllib.parse import quote_plus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UEBERFAELLIG = 8
MAX_ALT = 25
TAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
# Wochentag (0 = Montag) -> Arten aus data/portale.json; Hallen werden nach Land aufgeteilt
ROTATION = {
    0: {"erstanbieter"},
    1: {"regional", "club"},
    2: {"veranstalter"},
    3: {"halle:de"},
    4: {"halle:ausland"},
    5: {"ausland", "international"},
    6: {"shop", "festival"},
}
# Nur am Sonntag zusätzlich per Websuche: Festivals, deren Seite Programme verbietet oder nicht lesbar ist, und News
EXTRA = {6: "Per Websuche (Presse, nicht die Festivalseite): Line-ups von Lollapalooza Berlin und Paris, Wireless London, "
            "Primavera Sound; dazu Musik-News"}


# Suchanfragen je Sprache; {n} = Name, {j} = Tourjahr. Nur Gebiet: Deutschland, große EU-Städte, UK, Schweiz.
SPRACHEN = {
    "es": '"{n}" gira {j} Europa fechas conciertos España entradas',
    "en": '"{n}" tour {j} UK Europe dates London tickets',
    "de": '"{n}" Tour {j} Deutschland Konzert Tickets',
}
VORVERKAUF = {
    "es": '"{n}" preventa entradas España Madrid Barcelona fecha hora',
    "en": '"{n}" presale UK Europe date time tickets on sale',
    "de": '"{n}" Vorverkauf Deutschland Start Uhr Presale',
}
PORTALE = [
    "site:eventim.de OR site:ticketmaster.de OR site:ticketmaster.co.uk",
    "site:songkick.com OR site:bandsintown.com OR site:axs.com",
]
FRISCH = 14  # Tage: ältere Artikel nur, wenn sie etwas Neues belegen


def tourjahr(tag):
    """Ab Oktober zählt schon das nächste Jahr, vorher das laufende."""
    return f"{tag.year} {tag.year + 1}" if tag.month >= 10 else str(tag.year)


def suchanfragen(x, tag):
    """Feste Suchanfragen für einen Künstler (Liste von (Zweck, Anfrage))."""
    w = x.get("websuche") or {}
    namen = w.get("namen") or [x.get("suchbegriff") or x.get("name", "")]
    n, j = namen[0], tourjahr(tag)
    sprachen = [s for s in w.get("sprachen") or ["en", "de"] if s in SPRACHEN]
    q = [("Portale", f'"{n}" ({p})') for p in PORTALE]
    q += [(f"Tour ({s})", SPRACHEN[s].format(n=n, j=j)) for s in sprachen]
    q += [("Anderer Name", f'"{a}" tour {j}') for a in namen[1:]]
    if w.get("medien"):
        q.append(("Medien", f'"{n}" (' + " OR ".join("site:" + m for m in w["medien"]) + ")"))
    q += [(f"Vorverkauf ({s})", VORVERKAUF[s].format(n=n)) for s in sprachen]
    return q


def websuche(A, tag):
    raus = []
    for k, x in A.items():
        raus.append(f"- **{x.get('name', k)}**")
        raus += [f"  - {zweck}: `{anfrage}`" for zweck, anfrage in suchanfragen(x, tag)]
    raus += ["", "Regeln für Treffer: nur Artikel und Einträge der letzten "
             f"{FRISCH} Tage oder neuer als das `geprueft` der Quelle zählen, alte Tourartikel aussortieren (Datum im Artikel prüfen). "
             "Ein Treffer wird erst mit Beleg von offizieller Seite, Veranstalter, Halle oder Erstverkäufer ein fester Termin, "
             "sonst höchstens `unb` oder `ger`. Verkaufsstarts nur mit Datum und Uhrzeit (`start` JJJJ-MM-TTTHH:MM, deutsche Zeit) "
             "eintragen; fehlt die Uhrzeit, im `hinweis` nennen und weitersuchen. Ein Suchtreffer ersetzt kein `geprueft`."]
    return raus


def lade(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def heute_berlin():
    """Heutiges Datum in Berlin (zoneinfo ist Standardbibliothek; ohne Zeitzonendaten gilt UTC)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Berlin")).date()
    except Exception:  # keine Zeitzonendaten auf dem System
        return datetime.now(timezone.utc).date()


def faellig(eintrag, tag):
    """True, wenn eine Quelle nie oder vor mehr als UEBERFAELLIG Tagen geprüft wurde."""
    g = eintrag.get("geprueft")
    try:
        return not g or (tag - date.fromisoformat(g)).days > UEBERFAELLIG
    except ValueError:
        return True


def art_key(kat, eintrag):
    if kat.get("art") == "halle":
        return "halle:de" if eintrag.get("land") == "Deutschland" else "halle:ausland"
    return kat.get("art")


def taeglich(A):
    zeilen = []
    for k, x in A.items():
        q = quote_plus(x.get("suchbegriff") or x.get("name", k))
        links = [("Songkick", x.get("songkick")), ("Bandsintown", x.get("bandsintown")), ("AXS", x.get("axs")),
                 ("Eventim", f"https://www.eventim.de/search/?searchterm={q}"),
                 ("Ticketmaster DE", f"https://www.ticketmaster.de/search?q={q}"),
                 ("Ticketmaster UK", f"https://www.ticketmaster.co.uk/search?q={q}")]
        links += [(c["name"], c["url"]) for c in x.get("quellen") or []
                  if c.get("treffer") and c.get("link") is not False]
        gesehen, teile = set(), []
        for n, u in links:
            if u and u not in gesehen:
                gesehen.add(u)
                teile.append(f"[{n}]({u})")
        fehlt = [n for n, u in links[:3] if not u]
        zeilen.append(f"- **{x.get('name', k)}**: " + ", ".join(teile)
                      + (f" (ohne {', '.join(fehlt)}: per Websuche suchen)" if fehlt else "")
                      + " + Websuche nach Tourankündigungen")
    return zeilen


def plan(tag, A, P):
    raus = [f"# Prüfplan {tag.isoformat()} ({TAGE[tag.weekday()]})", "", "## Täglich, für jeden Künstler", ""]
    raus += taeglich(A)
    raus += ["", "## Websuche, für jeden Künstler", ""]
    raus += websuche(A, tag)
    arten = ROTATION[tag.weekday()]
    raus += ["", f"## Heute im Wechsel: {', '.join(sorted(arten))}", ""]
    for kat in P:
        for e in kat.get("eintraege") or []:
            if art_key(kat, e) in arten:
                ort = f" ({e['stadt']})" if e.get("stadt") else ""
                raus.append(f"- [{e['name']}]({e['url']}){ort}: nach allen Künstlern durchsuchen")
    if tag.weekday() in EXTRA:
        raus.append(f"- {EXTRA[tag.weekday()]}")
    # Überfällige zuerst die nie geprüften, dann die ältesten; pro Lauf höchstens MAX_ALT, Rest folgt beim nächsten Mal
    alt = [(c.get("geprueft") or "", f"- {x.get('name', k)}: [{c['name']}]({c['url']})") for k, x in A.items()
           for c in x.get("quellen") or [] if not c.get("treffer") and c.get("link") is not False and faellig(c, tag)]
    alt += [(e.get("geprueft") or "", f"- Portal: [{e['name']}]({e['url']})") for kat in P
            if kat.get("art") not in ("wiederverkauf", "referenz")
            for e in kat.get("eintraege") or [] if art_key(kat, e) not in arten and faellig(e, tag)]
    alt.sort(key=lambda t: t[0])
    raus += ["", f"## Überfällig (länger als {UEBERFAELLIG} Tage oder nie geprüft): {len(alt)}, heute die {min(len(alt), MAX_ALT)} ältesten", ""]
    raus += [z for _, z in alt[:MAX_ALT]] or ["- nichts"]
    raus += ["", "Nach dem Ansehen: geprueft auf heute und ergebnis setzen, dann python3 tools/fmt.py und tools/check.py."]
    return "\n".join(raus)


def main(argv):
    tag = heute_berlin()
    if "--datum" in argv:
        tag = date.fromisoformat(argv[argv.index("--datum") + 1])
    A = lade("kuenstler.json").get("kuenstler") or {}
    P = lade("portale.json").get("portale") or []
    print(plan(tag, A, P))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
