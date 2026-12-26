#!/usr/bin/env python3
"""Prüfplan für einen Lauf: was die tägliche Prüfung (zweimal am Tag) ansehen muss.

Aufruf im Repo-Ordner:
  python3 tools/plan.py                 Plan für jetzt (Datum und Tageszeit in Europe/Berlin)
  python3 tools/plan.py --datum 2027-01-04 --lauf abend
Liest nur data/*.json und gibt eine Liste in Markdown aus. Nur Standardbibliothek.

Ein Lauf soll den Plan ganz schaffen, deshalb ist er begrenzt (siehe CLAUDE.md, „Tägliche Prüfung: Ablauf“):
1. Seiten öffnen: MAX_SEITEN fällige Quellen und Portale (Abstand je Gruppe in ABSTAND). Zuerst die, die das
   Programm in cli/ nie abruft (GESPERRT dort), denn die übrigen liest es viermal am Tag; dann die am längsten fälligen,
   dazu die Seiten eines Künstlers bei Songkick, Bandsintown, AXS, Eventim und Ticketmaster, reihum.
2. Websuche: für jeden Künstler die Portale, die übrigen Anfragen verteilt auf RUNDEN Läufe.
   Künstler mit bekannten Terminen (Quelle mit Treffer) bekommen immer alle Anfragen.
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timezone
from urllib.parse import quote_plus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "cli"))
from konzertradar_live import sperrgrund  # noqa: E402

MAX_SEITEN = 18  # Quellen und Portale je Lauf, dazu kommen die Seiten eines Künstlers
RUNDEN = 4  # auf so viele Läufe verteilen sich die Suchanfragen, die nicht jedes Mal dran sind (zwei Tage)
ABSTAND = {"treffer": 2, "quelle": 8, "portal": 14}  # nach so vielen Tagen ist eine Seite wieder dran
NIE = ("wiederverkauf", "referenz")  # Portale, die nicht reihum geprüft werden
TAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
# Nur im Lauf am Morgen zusätzlich per Websuche
EXTRA = {
    5: "Länderseiten: ticketmaster.co.uk, axs.com/uk, ticketmaster.ch, ticketmaster.it, ticketmaster.pl, eventim.pl, "
       "ticketmaster.dk, ticketmaster.se nach den Künstlern",
    6: "Presse, nicht die Festivalseite: Line-ups von Lollapalooza Berlin und Paris, Wireless London, Primavera Sound; "
       "dazu Musik-News",
}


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


def nummer(tag, abend):
    """Fortlaufende Nummer des Laufs, zwei je Tag."""
    return tag.toordinal() * 2 + bool(abend)


def hat_treffer(x):
    return any(c.get("treffer") for c in x.get("quellen") or [])


def anfragen_heute(x, i, tag, abend):
    """Anfragen für Künstler Nummer i in diesem Lauf: die Portale immer, der Rest reihum."""
    q = suchanfragen(x, tag)
    if hat_treffer(x):
        return q
    fest = len(PORTALE)
    return q[:fest] + [a for j, a in enumerate(q[fest:]) if (i + j - nummer(tag, abend)) % RUNDEN == 0]


def websuche(A, tag, abend):
    raus = []
    for i, (k, x) in enumerate(A.items()):
        raus.append(f"- **{x.get('name', k)}**")
        raus += [f"  - {zweck}: `{anfrage}`" for zweck, anfrage in anfragen_heute(x, i, tag, abend)]
    if not abend and tag.weekday() in EXTRA:
        raus.append(f"- {EXTRA[tag.weekday()]}")
    raus += ["", "Regeln für Treffer: nur Artikel und Einträge der letzten "
             f"{FRISCH} Tage oder neuer als das `geprueft` der Quelle zählen, alte Tourartikel aussortieren (Datum im Artikel prüfen). "
             "Ein Treffer wird erst mit Beleg von offizieller Seite, Veranstalter, Halle oder Erstverkäufer ein fester Termin, "
             "sonst höchstens `unb` oder `ger`. Verkaufsstarts nur mit Datum und Uhrzeit (`start` JJJJ-MM-TTTHH:MM, deutsche Zeit) "
             "eintragen; fehlt die Uhrzeit, im `hinweis` nennen und weitersuchen. Ein Suchtreffer ersetzt kein `geprueft`."]
    return raus


def lade(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def jetzt_berlin():
    """Zeit in Berlin (zoneinfo ist Standardbibliothek; ohne Zeitzonendaten gilt UTC)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Berlin"))
    except Exception:  # keine Zeitzonendaten auf dem System
        return datetime.now(timezone.utc)


def zuletzt(eintrag):
    """Tag der letzten Prüfung oder des letzten vergeblichen Versuchs, date.min wenn es keinen gibt."""
    tage = [date.min]
    for feld in ("geprueft", "versucht"):
        try:
            tage.append(date.fromisoformat(eintrag.get(feld) or ""))
        except ValueError:
            pass
    return max(tage)


def faellig(A, P, tag):
    """Alle fälligen Seiten: zuerst die, die cli/ nicht abruft, darin die am längsten überfällige vorn. (Zeile, Adresse)"""
    alle = [("treffer" if c.get("treffer") else "quelle", c, f"{x.get('name', k)} (`{k}`)")
            for k, x in A.items() for c in x.get("quellen") or [] if c.get("link") is not False]
    alle += [("portal", e, "Portal" + (f" ({e['stadt']})" if e.get("stadt") else ""))
             for kat in P if kat.get("art") not in NIE for e in kat.get("eintraege") or []]
    raus = []
    for gruppe, e, wer in alle:
        tage = (tag - zuletzt(e)).days
        if tage >= ABSTAND[gruppe]:
            # Verhältnis zum Abstand: So verdrängen viele Hallen nicht die Seiten mit Terminen. Nie geprüft: zuerst
            raus.append(((not sperrgrund(e["url"]), -tage / ABSTAND[gruppe]), f"- {wer}: [{e['name']}]({e['url']})", e["url"]))
    raus.sort(key=lambda t: t[0])  # stabil, bei Gleichstand gilt die Reihenfolge der Dateien
    return [(zeile, url) for _, zeile, url in raus]


def kuenstlerseiten(x):
    """Seiten eines Künstlers bei den großen Portalen: Liste von (Name, Adresse)."""
    q = quote_plus(x.get("suchbegriff") or x.get("name", ""))
    links = [("Songkick", x.get("songkick")), ("Bandsintown", x.get("bandsintown")), ("AXS", x.get("axs")),
             ("Eventim", f"https://www.eventim.de/search/?searchterm={q}"),
             ("Ticketmaster DE", f"https://www.ticketmaster.de/search?q={q}"),
             ("Ticketmaster UK", f"https://www.ticketmaster.co.uk/search?q={q}")]
    return [(n, u) for n, u in links if u]


def plan(tag, A, P, abend=False):
    alt = faellig(A, P, tag)
    heute, schon = alt[:MAX_SEITEN], {u for _, u in alt[:MAX_SEITEN]}
    raus = [f"# Prüfplan {tag.isoformat()} ({TAGE[tag.weekday()]}, {'Abend' if abend else 'Morgen'})", "",
            f"## 1. Seiten öffnen: {len(heute)} von {len(alt)} fälligen", "",
            "Zuerst erledigen, vor der Websuche. Jede Seite wirklich öffnen und nach allen Künstlern durchsehen.", ""]
    raus += [z for z, _ in heute] or ["- nichts fällig"]
    if A:
        k, x = list(A.items())[nummer(tag, abend) % len(A)]
        raus += [f"- {x.get('name', k)} bei den großen Portalen: [{n}]({u})"
                 for n, u in kuenstlerseiten(x) if u not in schon]
    raus += ["", "Danach jede Seite mit `python3 tools/abhaken.py` eintragen, auch die nicht lesbaren (Aufruf steht dort).",
             "", "## 2. Websuche", ""]
    raus += websuche(A, tag, abend)
    return "\n".join(raus)


def main(argv):
    p = argparse.ArgumentParser(description="Prüfplan für einen Lauf der täglichen Prüfung")
    p.add_argument("--datum", type=date.fromisoformat, help="JJJJ-MM-TT statt heute")
    p.add_argument("--lauf", choices=("morgen", "abend"), help="statt der Tageszeit (Abend ab 14 Uhr)")
    a = p.parse_args(argv)
    jetzt = jetzt_berlin()
    abend = a.lauf == "abend" if a.lauf else jetzt.hour >= 14
    A = lade("kuenstler.json").get("kuenstler") or {}
    P = lade("portale.json").get("portale") or []
    print(plan(a.datum or jetzt.date(), A, P, abend))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
