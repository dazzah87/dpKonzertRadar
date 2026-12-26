#!/usr/bin/env python3
"""Prüft die Daten des Konzert-Radars, bevor sie veröffentlicht werden.

Aufruf im Repo-Ordner: python3 tools/check.py
Nur Standardbibliothek, keine Abhängigkeiten. Liest nur, ändert nichts.

FEHLER  = harte Regel aus CLAUDE.md verletzt. Endet mit Code 1: erst beheben, dann committen.
WARNUNG = bitte ansehen, blockiert aber nicht (Code 0).
"""
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import feed  # noqa: E402
import fmt  # noqa: E402
import kuenstler  # noqa: E402

STATUS = {"vvk", "best", "ausv", "versch", "ang", "unb", "ger", "abg"}
FEST = {"vvk", "best", "ausv", "versch"}
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
ISOT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\Z")
ZEIT = re.compile(r"^\d{2}:\d{2}\Z")
HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")
KEY = re.compile(r"^[a-z0-9_-]+$")

# Gebiet laut CLAUDE.md: Deutschland, EU, Großbritannien, Schweiz (Schreibweise wie auf der Seite)
GEBIET = {
    "Deutschland", "Österreich", "Schweiz", "Großbritannien", "Frankreich", "Italien", "Spanien", "Portugal",
    "Niederlande", "Belgien", "Luxemburg", "Dänemark", "Schweden", "Finnland", "Irland", "Polen", "Tschechien",
    "Slowakei", "Ungarn", "Rumänien", "Bulgarien", "Griechenland", "Kroatien", "Slowenien", "Estland", "Lettland",
    "Litauen", "Malta", "Zypern",
}
# Wiederverkauf: Tickets von diesen Seiten brauchen "wiederverkauf": true
WIEDERVERKAUF = ("viagogo.", "stubhub.", "hellotickets.", "eventworld.", "ticketswap.", "seatgeek.", "vividseats.",
                 "fansale.", "twickets.", "gigsberg.")

fehler, warnungen = [], []


def wert_ok(wert, rx, fmt):
    """Format per Regex und echter Wertebereich (z. B. kein 25:99 oder 13. Monat)."""
    if not isinstance(wert, str) or not rx.match(wert):
        return False
    try:
        datetime.strptime(wert, fmt)
    except ValueError:
        return False
    return True


def err(wo, text):
    fehler.append(f"{wo}: {text}")


def warn(wo, text):
    warnungen.append(f"{wo}: {text}")


def lade(name):
    """Inhalt von data/<name>, None nach einer Fehlermeldung. Leere Daten {} prüfen die Regeln selbst."""
    pfad = os.path.join(ROOT, "data", name)
    try:
        with open(pfad, encoding="utf-8") as f:
            daten = json.load(f, object_pairs_hook=fmt.eindeutig)
    except (OSError, ValueError) as e:
        err(f"data/{name}", f"nicht lesbar oder kein gültiges JSON ({e})")
        return None
    if not isinstance(daten, dict):
        err(f"data/{name}", "oberste Ebene muss ein Objekt sein")
        return None
    return daten


def https(url):
    return isinstance(url, str) and url.startswith("https://") and " " not in url and "." in host(url)


def host(url):
    try:
        return urlsplit(url).netloc.lower() if isinstance(url, str) else ""
    except ValueError:  # z. B. „https://[x.de/“
        return ""


def url_pflicht(wo, url):
    if not https(url):
        err(wo, f"Adresse fehlt oder beginnt nicht mit https:// ({url!r})")


def url_optional(wo, url):
    if url not in (None, "") and not https(url):
        err(wo, f"Adresse beginnt nicht mit https:// ({url!r})")


def datum(wo, feld, wert, pflicht=False):
    """Prüft ein Datum JJJJ-MM-TT. Gibt es zurück, wenn es gültig ist."""
    if wert in (None, ""):
        if pflicht:
            err(wo, f"{feld} fehlt")
        return ""
    if not isinstance(wert, str) or not ISO.match(wert):
        err(wo, f"{feld} ist kein Datum JJJJ-MM-TT ({wert!r})")
        return ""
    try:
        datetime.strptime(wert, "%Y-%m-%d")
    except ValueError:
        err(wo, f"{feld} ist kein gültiges Datum ({wert!r})")
        return ""
    return wert


SPRACHEN = {"es", "en", "de"}


def pruefe_websuche(wo, w):
    """Feld websuche: namen, sprachen (es/en/de), medien (nur Domains)."""
    if w is None:
        warn(wo, "websuche fehlt: tools/plan.py sucht dann nur mit dem Namen auf Englisch und Deutsch")
        return
    if not isinstance(w, dict):
        err(wo, "websuche muss ein Objekt sein")
        return
    for feld in ("namen", "sprachen", "medien"):
        v = w.get(feld, [])
        if not isinstance(v, list) or not all(isinstance(t, str) and t.strip() for t in v):
            err(wo, f"websuche.{feld} muss eine Liste von Texten sein")
            return
    for s in w.get("sprachen") or []:
        if s not in SPRACHEN:
            err(wo, f"websuche.sprachen: unbekannte Sprache {s!r} (erlaubt: {', '.join(sorted(SPRACHEN))})")
    for m in w.get("medien") or []:
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", m):
            err(wo, f"websuche.medien: {m!r} ist keine reine Domain (ohne https:// und Pfad)")


def pruefe_kuenstler(K):
    A = K.get("kuenstler")
    if not isinstance(A, dict) or not A:
        err("data/kuenstler.json", "„kuenstler“ fehlt oder ist leer")
        return {}
    for k, x in A.items():
        wo = f"Künstler {k}"
        if not KEY.match(k):
            err(wo, "Schlüssel darf nur a-z, 0-9, _ und - enthalten")
        if not isinstance(x, dict):
            err(wo, "Eintrag muss ein Objekt sein")
            continue
        if not x.get("name"):
            err(wo, "name fehlt")
        if not HEX.match(str(x.get("farbe", ""))):
            err(wo, f"farbe ist keine #hex-Farbe ({x.get('farbe')!r})")
        for feld in ("songkick", "bandsintown", "axs"):
            url_optional(f"{wo}, {feld}", x.get(feld))
        for i, q in enumerate(x.get("quellen") or [], 1):
            qwo = f"{wo}, Quelle {i} ({q.get('name', '?')})"
            if not q.get("name"):
                err(qwo, "name fehlt")
            url_pflicht(qwo, q.get("url"))
            if not q.get("ergebnis"):
                warn(qwo, "ergebnis fehlt: was hat die Quelle bei der Prüfung gezeigt?")
            if "geprueft" in q:
                datum(qwo, "geprueft", q.get("geprueft"))
            if "versucht" in q:
                datum(qwo, "versucht", q.get("versucht"))
            if "tourliste" in q and not isinstance(q["tourliste"], bool):
                err(qwo, "tourliste muss true oder false sein")
        pruefe_websuche(wo, x.get("websuche"))
        for i, w in enumerate((x.get("vorverkauf") or {}).get("wege") or [], 1):
            wwo = f"{wo}, Presale-Weg {i}"
            url_optional(wwo, w.get("url"))
            url_optional(wwo + " (beleg)", w.get("beleg"))
            if not (w.get("beleg") or w.get("quelle")):
                warn(wwo, "ohne Quelle: Presale-Tipps nur mit Beleg")
        f = x.get("foto")
        if f:
            fwo = f"{wo}, foto"
            datei = str(f.get("datei", ""))
            if not re.match(r"^img/[a-z0-9_-]+\.(webp|jpg|png)$", datei):
                err(fwo, f"datei muss unter img/ liegen ({datei!r})")
            elif not os.path.isfile(os.path.join(ROOT, datei)):
                err(fwo, f"Datei fehlt: {datei}")
            for feld in ("urheber", "lizenz"):
                if not f.get(feld):
                    err(fwo, f"{feld} fehlt: Bildnachweis ist Pflicht")
            url_pflicht(fwo + " (quelle)", f.get("quelle"))
            url_pflicht(fwo + " (lizenz_url)", f.get("lizenz_url"))
        for netz, handle in (x.get("social") or {}).items():
            if handle and not re.match(r"^[A-Za-z0-9._-]{1,60}$", str(handle)):
                err(f"{wo}, social.{netz}", f"nur der Handle ohne @ und ohne Adresse ({handle!r})")
    if "portale" in K:
        err("data/kuenstler.json", "portale gehören nach data/portale.json")
    return A


# Arten der Portale; tools/plan.py ordnet ihnen die Prüftage zu
ARTEN = {"festival", "erstanbieter", "regional", "club", "veranstalter", "halle", "shop", "ausland", "wiederverkauf",
         "international", "referenz"}


def pruefe_portale(P, stand=""):
    """data/portale.json: Kategorien mit art, Einträge mit https-Adresse, Hallen und Festivals mit Ort."""
    kats = P.get("portale")
    if not isinstance(kats, list) or not kats:
        err("data/portale.json", "portale fehlt oder ist leer")
        return
    namen = set()
    for i, c in enumerate(kats, 1):
        cwo = f"Ticketportale, {c.get('kategorie') or i}"
        if not c.get("kategorie"):
            err(cwo, "kategorie fehlt")
        if c.get("art") not in ARTEN:
            err(cwo, f"art unbekannt ({c.get('art')!r}), erlaubt: {', '.join(sorted(ARTEN))}")
        for e in c.get("eintraege") or []:
            wo = f"{cwo}, {e.get('name', '?')}"
            if not e.get("name"):
                err(wo, "name fehlt")
            elif e["name"] in namen:
                warn(wo, "steht doppelt in den Ticketportalen")
            namen.add(e.get("name"))
            url_pflicht(wo, e.get("url"))
            url_optional(wo, e.get("daten"))
            if e.get("daten") and host(e["daten"]) != host(e.get("url")):
                err(wo, "daten muss auf demselben Server liegen wie url")
            if c.get("art") in ("halle", "festival"):
                if not e.get("stadt"):
                    err(wo, "stadt fehlt (Hallen und Festivals brauchen Stadt und Land)")
                if e.get("land") not in GEBIET:
                    err(wo, f"land fehlt oder liegt außerhalb des Gebiets ({e.get('land')!r})")
            if c.get("art") == "festival":
                von = datum(wo, "datum_iso", e.get("datum_iso"), pflicht=True)
                bis = datum(wo, "datum_bis", e.get("datum_bis"))
                if von and bis and bis < von:
                    err(wo, "datum_bis liegt vor datum_iso")
                if von and stand and (bis or von) < stand:
                    warn(wo, "Festival ist vorbei: Datum der nächsten Ausgabe eintragen, sobald es feststeht")
            if "versucht" in e:
                datum(wo, "versucht", e.get("versucht"))
            if "geprueft" in e:
                datum(wo, "geprueft", e.get("geprueft"))
                if not e.get("ergebnis"):
                    warn(wo, "geprueft ohne ergebnis: was hat die Seite gezeigt?")


def pruefe_belegliste(belege):
    for k, b in belege.items():
        wo = f"Beleg {k}"
        if not isinstance(b, dict) or not b.get("name"):
            err(wo, "name fehlt")
            continue
        url_pflicht(wo, b.get("url"))


def pruefe_ort(wo, e, A):
    if e.get("kuenstler") not in A:
        err(wo, "Künstler steht nicht in kuenstler.json: der Termin wird ausgeblendet")
    if not e.get("stadt"):
        err(wo, "stadt fehlt")
    land = e.get("land")
    if not land:
        err(wo, "land fehlt")
    elif land not in GEBIET:
        warn(wo, f"Land „{land}“ liegt außerhalb des Gebiets (Deutschland, EU, Großbritannien, Schweiz) oder ist anders geschrieben")
    # Entfernung nur „ab Berlin“
    ent = str(e.get("entfernung") or "")
    if ent and ent != "in Berlin" and not ent.endswith("ab Berlin"):
        err(wo, f"entfernung nur „in Berlin“ oder „… ab Berlin“ ({ent!r})")


def pruefe_belege(wo, e, belege):
    """Mindestens ein Beleg, jeder Schlüssel muss existieren, schwache Quellen reichen nicht für „bestätigt“."""
    st, bl = e.get("status"), e.get("belege")
    if not isinstance(bl, list) or not bl:
        err(wo, "ohne Beleg: der Termin wird auf der Seite ausgeblendet")
        return
    fehlend = [k for k in bl if k not in belege]
    if fehlend:
        err(wo, f"Beleg-Schlüssel gibt es nicht: {', '.join(map(str, fehlend))}")
    gueltig = [k for k in bl if k in belege and https(belege[k].get("url"))]
    if not gueltig:
        err(wo, "kein Beleg mit gültiger https-Adresse: der Termin wird ausgeblendet")
    elif all(belege[k].get("schwach") is True for k in gueltig):
        if st in FEST:
            err(wo, f"Status „{st}“ nur mit schwachen Quellen: braucht Veranstalter, Halle, Erstverkäufer oder offizielle Seite")
        elif st == "ang":
            warn(wo, "„Stadt angekündigt“ nur mit schwachen Quellen: eher „unb“ oder zweite Quelle suchen")


def pruefe_zeiten(wo, e, stand):
    von = datum(wo, "datum_iso", e.get("datum_iso"))
    bis = datum(wo, "datum_bis", e.get("datum_bis"))
    if bis and not von:
        err(wo, "datum_bis ohne datum_iso")
    if von and bis and bis < von:
        err(wo, "datum_bis liegt vor datum_iso")
    if not von and not re.search(r"\d{4}", str(e.get("datum", ""))):
        warn(wo, "ohne datum_iso sollte „datum“ das Jahr nennen (z. B. „2027“)")
    if e.get("zeit") not in (None, "") and not wert_ok(e.get("zeit"), ZEIT, "%H:%M"):
        err(wo, f"zeit ist keine Uhrzeit HH:MM ({e.get('zeit')!r})")
    seit = datum(wo, "seit", e.get("seit"), pflicht=True)
    gea = datum(wo, "geaendert", e.get("geaendert"))
    for feld, wert in (("seit", seit), ("geaendert", gea)):
        if wert and stand and wert > stand:
            warn(wo, f"{feld} ({wert}) liegt nach dem Stand ({stand}): bleibt sonst dauerhaft „Neu“")
    datum(wo, "verschoben_von", e.get("verschoben_von"), pflicht=(e.get("status") == "versch"))


def pruefe_stufe(wo, e):
    """Der Status muss zu Datum, Halle und Tickets passen."""
    st, tickets = e.get("status"), e.get("tickets") or []
    if st not in STATUS:
        err(wo, f"unbekannter Status {st!r}; erlaubt: {', '.join(sorted(STATUS))}")
    halle = str(e.get("halle") or "")
    halle_offen = not halle or "noch nicht bekannt" in halle or "vermutet" in halle
    if st in FEST and (not e.get("datum_iso") or halle_offen):
        err(wo, f"Status „{st}“ braucht datum_iso und eine bekannte Halle")
    erstverkauf = any(t.get("wiederverkauf") is not True for t in tickets)
    if st in ("ang", "unb", "ger") and erstverkauf:
        warn(wo, f"Erstverkauf-Tickets eingetragen, Status aber „{st}“: läuft der Verkauf wirklich?")
    if st == "vvk" and not erstverkauf:
        err(wo, "Status „vvk“ ohne Ticketlink beim Erstverkäufer")


def pruefe_verkauf(wo, e):
    """Ticketlinks und Verkaufsstarts."""
    for j, t in enumerate(e.get("tickets") or [], 1):
        two = f"{wo}, Ticket {j} ({t.get('name', '?')})"
        if not t.get("name"):
            err(two, "name fehlt")
        url_pflicht(two, t.get("url"))
        if any(w in host(t.get("url")) for w in WIEDERVERKAUF) and t.get("wiederverkauf") is not True:
            err(two, "Wiederverkauf ohne \"wiederverkauf\": true")
    for j, v in enumerate(e.get("verkauf") or [], 1):
        vwo = f"{wo}, Verkaufsstart {j}"
        if not wert_ok(v.get("start"), ISOT, "%Y-%m-%dT%H:%M"):
            err(vwo, f"start ist kein Zeitpunkt JJJJ-MM-TTTHH:MM ({v.get('start')!r})")
        url_optional(vwo, v.get("url"))


def pruefe_termine(T, A, stand):
    belege = T.get("belege")
    if not isinstance(belege, dict):
        err("data/termine.json", "„belege“ fehlt")
        belege = {}
    pruefe_belegliste(belege)
    termine = T.get("termine")
    if not isinstance(termine, list):
        err("data/termine.json", "„termine“ fehlt oder ist keine Liste")
        return
    gesehen, genutzt = set(), set()
    for i, e in enumerate(termine, 1):
        if not isinstance(e, dict):
            err(f"Termin {i}", "Eintrag muss ein Objekt sein")
            continue
        wo = f"Termin {i} ({e.get('kuenstler', '?')}, {e.get('stadt', '?')})"
        pruefe_ort(wo, e, A)
        pruefe_belege(wo, e, belege)
        pruefe_zeiten(wo, e, stand)
        pruefe_stufe(wo, e)
        pruefe_verkauf(wo, e)
        genutzt.update(e.get("belege") or [])
        sig = (e.get("kuenstler"), e.get("stadt"), e.get("datum_iso") or e.get("datum"), str(e.get("halle") or ""))
        if sig in gesehen:
            warn(wo, "gleicher Künstler, Ort und Datum wie ein früherer Eintrag")
        gesehen.add(sig)
    for k in belege:
        if k not in genutzt:
            warn(f"Beleg {k}", "wird von keinem Termin benutzt")


def letzter_commit(name):
    """data/<name>, wie es im letzten Commit steht. None ohne Git oder wenn es die Datei dort nicht gibt."""
    try:
        text = subprocess.run(["git", "show", f"HEAD:data/{name}"], cwd=ROOT, capture_output=True, check=True).stdout
        return json.loads(text)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def pruefe_verschwunden(alt, neu, stand):
    """Meldet kommende Termine, die im letzten Commit standen und jetzt fehlen (Termine nie löschen, nur Status setzen).

    Ein geändertes Datum oder eine neue Halle ist kein Verlust: Gezählt wird je Künstler und Stadt."""
    def zaehle(T):
        return Counter((e.get("kuenstler"), e.get("stadt")) for e in (T or {}).get("termine") or []
                       if isinstance(e, dict) and not "" < str(e.get("datum_bis") or e.get("datum_iso") or "") < stand)
    for (k, stadt), n in (zaehle(alt) - zaehle(neu)).items():
        warn("data/termine.json", f"{n} Termin(e) von {k} in {stadt} fehlen gegenüber dem letzten Commit: "
                                  "Termine nicht löschen, nur den Status setzen")


def pruefe_aenderungen(L, A):
    stand = datum("data/aenderungen.json", "stand", L.get("stand"), pflicht=True)
    erster = datum("data/aenderungen.json", "erster_stand", L.get("erster_stand"), pflicht=True)
    if stand and erster and erster > stand:
        err("data/aenderungen.json", "erster_stand liegt nach stand")
    log = L.get("aenderungen")
    if not isinstance(log, list):
        err("data/aenderungen.json", "„aenderungen“ fehlt oder ist keine Liste")
        return stand
    vorher = ""
    for i, c in enumerate(log, 1):
        wo = f"Änderung {i}"
        d = datum(wo, "datum", c.get("datum"), pflicht=True)
        if not c.get("text"):
            err(wo, "text fehlt")
        if c.get("kuenstler") and c["kuenstler"] not in A:
            err(wo, f"Künstler {c['kuenstler']!r} steht nicht in kuenstler.json")
        url_optional(wo, c.get("url"))
        if d and stand and d > stand:
            warn(wo, f"datum ({d}) liegt nach dem Stand ({stand})")
        if d and vorher and d > vorher:
            warn(wo, "nicht „neueste zuerst“ sortiert")
        vorher = d or vorher
    return stand


def pruefe_seite():
    """Die Seite selbst: kein Inline-Skript, CSP unverändert streng, nichts von fremden Servern."""
    try:
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
            html = f.read()
    except OSError as e:
        err("index.html", f"nicht lesbar ({e})")
        return
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', html)
    if not csp:
        err("index.html", "Content-Security-Policy fehlt")
    else:
        teile = {t.strip().split(" ")[0]: t.strip() for t in csp.group(1).split(";") if t.strip()}
        if teile.get("default-src") != "default-src 'none'":
            err("index.html", "CSP: default-src muss 'none' sein")
        if teile.get("script-src") != "script-src 'self'":
            err("index.html", f"CSP: script-src muss genau 'self' sein, ist: {teile.get('script-src')}")
        if "http" in csp.group(1):
            err("index.html", "CSP nennt einen fremden Server")
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S):
        if 'src="app.js"' not in m.group(1) or m.group(2).strip():
            err("index.html", "Skript im HTML gefunden: JavaScript gehört nach app.js")
    if re.search(r"\son[a-z]+\s*=\s*[\"']", re.sub(r"<meta[^>]*>", "", html)):
        err("index.html", "Inline-Ereignis (onclick o. ä.) gefunden: die CSP blockiert das")
    if re.search(r"""(?:src|href)\s*=\s*["']https?://(?!github\.com/dazzah87/)""", re.sub(r"<a\b[^>]*>", "", html)):
        err("index.html", "lädt etwas von einem fremden Server")
    if not os.path.exists(os.path.join(ROOT, "app.js")):
        err("app.js", "fehlt")
    try:
        with open(os.path.join(ROOT, "version.json"), encoding="utf-8") as f:
            v = json.load(f)
        if not re.match(r"^\d+\.\d+\.\d+$", str(v.get("version", ""))):
            err("version.json", f"version muss MAJOR.MINOR.PATCH sein ({v.get('version')!r})")
        if v.get("commit") not in ("", None) and not re.match(r"^[0-9a-f]{7,40}$", str(v.get("commit"))):
            err("version.json", "commit ist kein Commit-Hash")
    except (OSError, ValueError, AttributeError) as e:
        err("version.json", f"fehlt oder ist kein gültiges JSON ({e})")


def pruefe_format():
    """Alle data/*.json im festen Format (tools/fmt.py), damit Skripte sie sicher schreiben können."""
    for name in fmt.abweichend():
        err(name, "nicht im festen Format: python3 tools/fmt.py ausführen")


def pruefe_feed():
    """feed.xml muss zu den Daten passen, sonst fehlen Abonnenten die neuesten Änderungen."""
    try:
        with open(os.path.join(ROOT, "feed.xml"), encoding="utf-8") as f:
            ist = f.read()
    except OSError as e:
        err("feed.xml", f"nicht lesbar ({e})")
        return
    if ist != feed.erzeuge():
        err("feed.xml", "passt nicht zu den Daten: python3 tools/feed.py ausführen")


def pruefe_status(A, T, stand):
    """Seit er aufgenommen wurde, können Termine dazugekommen sein: Dann stimmt „Keine Termine gefunden“ nicht mehr."""
    mit = {e.get("kuenstler") for e in T.get("termine") or [] if e.get("status") != "abg"
           and (e.get("datum_bis") or e.get("datum_iso") or stand) >= stand}
    for k, x in A.items():
        if k in mit and x.get("status") == "Keine Termine gefunden":
            warn(f"Künstler {k}", "hat Termine, sein status sagt aber „Keine Termine gefunden“")


def pruefe_aufnahme(A, P):
    """Jeder Künstler ist vollständig aufgenommen, und seine Namen stehen überall, wo sie fest im Text stehen."""
    orte = kuenstler.ortsnamen(P.get("portale") or [])
    for k in A:
        for bereich, mangel in kuenstler.pruefliste(k, A, orte):
            for m in mangel:
                err(f"Künstler {k}, {bereich}", m)
    for datei, was in kuenstler.pruefe_listen(A):
        err(datei, was)


def main():
    K, T, L = lade("kuenstler.json"), lade("termine.json"), lade("aenderungen.json")
    P = lade("portale.json")
    A = pruefe_kuenstler(K) if K is not None else {}
    stand = pruefe_aenderungen(L, A) if L is not None else ""
    if T is not None:
        pruefe_termine(T, A, stand)
        pruefe_verschwunden(letzter_commit("termine.json"), T, stand)
    if P is not None:
        pruefe_portale(P, stand)
    pruefe_format()
    pruefe_seite()
    if not fehler:  # aus fehlerhaften Daten lässt sich kein Feed bauen, und die Prüfliste setzt den Aufbau voraus
        pruefe_status(A, T, stand)
        pruefe_aufnahme(A, P)
        pruefe_feed()
    for w in warnungen:
        print("WARNUNG", w)
    for f in fehler:
        print("FEHLER ", f)
    n = len((T or {}).get("termine") or [])
    print(f"{n} Termine, {len(A)} Künstler geprüft: {len(fehler)} Fehler, {len(warnungen)} Warnungen.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
