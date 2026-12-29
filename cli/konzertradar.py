#!/usr/bin/env python3
"""Konzert-Radar für die Kommandozeile: prüft die Quellen live und meldet neue Tourdaten per Push.

Aufruf im Repo-Ordner: python3 cli/konzertradar.py --help
Nur Standardbibliothek. Künstler, Quellen und belegte Termine kommen von der veröffentlichten Seite.
Abruf der Quellen und die Regeln dafür: konzertradar_live.py.

Rückgabecode: 0 = in Ordnung, 1 = Daten nicht lesbar, Push oder Datei fehlgeschlagen, 2 = falscher Aufruf.
"""
import argparse
import configparser
import contextlib
import getpass
import json
import os
import re
import signal
import sys
import tempfile
import textwrap
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import urlencode

import konzertradar_live as live

__version__ = "1.15.0"

SEITE = "https://dazzah87.github.io/dpKonzertRadar/"
VERSIONEN = "https://raw.githubusercontent.com/dazzah87/dpKonzertRadar/main/cli/CHANGELOG.md"
VERSIONEN_SEITE = "https://github.com/dazzah87/dpKonzertRadar/blob/main/cli/CHANGELOG.md"
TICKETMASTER = "https://developer.ticketmaster.com/"
MELDUNG = "https://github.com/dazzah87/dpKonzertRadar/issues/new"  # öffnet nur ein ausgefülltes Formular
MELDE_PLATZ = 900  # Zeichen für den Melde-Link; eine Nachricht in Discord darf insgesamt 2000 haben
TIMEOUT = 15
GEDULD = (10, 60)  # Sekunden vor dem zweiten und dritten Versuch, die Daten der Webseite zu laden (nur im Dienst)

# Status -> (Name, Stufe, Farbe). Muss zu SL in app.js und STATUS in tools/check.py passen.
STATUS = {
    "vvk": ("Vorverkauf läuft", "fest", "32"),
    "best": ("Bestätigt", "fest", "32"),
    "ausv": ("Ausverkauft", "fest", "2"),
    "versch": ("Verschoben", "fest", "31"),
    "ang": ("Stadt angekündigt", "ang", "36"),
    "unb": ("Unbestätigt", "unb", "33"),
    "ger": ("Gerücht", "ger", "2"),
    "abg": ("Abgesagt", "abg", "2"),
}
UNKLAR = ("Status unklar", "ger", "2")
STUFEN = {"fest": "bestätigt, im Vorverkauf, ausverkauft oder verschoben", "ang": "Stadt angekündigt",
          "unb": "unbestätigt", "ger": "Gerücht", "abg": "abgesagt"}

# Abstand zu UTC im Winter; `zeit` ist die Ortszeit der Halle, Verkaufsstarts sind deutsche Zeit
UTC_WINTER = {"Großbritannien": 0, "Portugal": 0, "Irland": 0, "Finnland": 2, "Griechenland": 2, "Rumänien": 2,
              "Bulgarien": 2, "Estland": 2, "Lettland": 2, "Litauen": 2, "Zypern": 2}
WD = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


class Fehler(Exception):
    """Daten nicht lesbar oder nicht schreibbar: Meldung für den Nutzer, Rückgabecode 1."""


# --- Datum und Zeit ---------------------------------------------------------------------------------------------

def _umstellung(jahr, monat):
    """Letzter Sonntag im Monat, 1 Uhr UTC: dann stellt ganz Europa die Uhr um."""
    d = date(jahr, monat, 31)
    d -= timedelta(days=(d.weekday() + 1) % 7)
    return datetime(d.year, d.month, d.day, 1)


def _sommer(utc):
    return _umstellung(utc.year, 3) <= utc < _umstellung(utc.year, 10)


def nach_utc(lokal, winter=1):
    """Ortszeit in UTC umrechnen, ohne Zeitzonendaten (die fehlen unter Windows)."""
    utc = lokal - timedelta(hours=winter)
    return utc - timedelta(hours=1) if _sommer(utc - timedelta(hours=1)) else utc


def jetzt_berlin():
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    return utc + timedelta(hours=2 if _sommer(utc) else 1)


def tag(wert):
    """JJJJ-MM-TT als date, sonst None."""
    if not isinstance(wert, str) or not re.match(r"^\d{4}-\d{2}-\d{2}\Z", wert):
        return None
    try:
        return date.fromisoformat(wert)
    except ValueError:
        return None


def zeitpunkt(wert, muster="%Y-%m-%dT%H:%M"):
    try:
        return datetime.strptime(wert, muster)
    except (TypeError, ValueError):
        return None


def dfmt(d):
    return f"{d.day}.{d.month}.{d.year}"


def tfmt(t):
    return f"{WD[t.weekday()]} {t.day}.{t.month}.{t.year}, {t:%H:%M} Uhr"


# --- Daten laden ------------------------------------------------------------------------------------------------

def sauber(x):
    """Steuerzeichen aus allen Texten entfernen: Daten dürfen das Terminal nicht steuern."""
    if isinstance(x, str):
        return "".join(" " if c in "\r\n\t" else c for c in x
                       if c in "\r\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))
    if isinstance(x, list):
        return [sauber(v) for v in x]
    if isinstance(x, dict):
        return {sauber(k): sauber(v) for k, v in x.items()}
    return x


def https(url):
    return isinstance(url, str) and url.startswith("https://")


class Radar:
    """Die Daten samt den Regeln der Seite: nur feste Künstler, nur Termine mit Beleg, Vergangenes getrennt."""

    def __init__(self, kuenstler, termine, aenderungen, jetzt):
        self.kuenstler = kuenstler.get("kuenstler") or {}
        self.belege = termine.get("belege") or {}
        self.stand = tag(aenderungen.get("stand"))
        self.log = aenderungen.get("aenderungen") or []
        self.jetzt = jetzt
        self.heute = jetzt.date()
        bekannt = [e for e in termine.get("termine") or [] if e.get("kuenstler") in self.kuenstler]
        self.ohne_beleg = [e for e in bekannt if not self.quellen(e)]
        gueltig = sorted((e for e in bekannt if self.quellen(e)), key=lambda e: tag(e.get("datum_iso")) or date.max)
        self.vorbei = [e for e in gueltig if self.ist_vorbei(e)]
        self.termine = [e for e in gueltig if not self.ist_vorbei(e)]

    def name(self, k):
        return self.kuenstler.get(k, {}).get("name") or k

    def schreibweisen(self, k):
        """Der Name und alle weiteren Schreibweisen aus kuenstler.json, unter denen Hallen ihn führen."""
        return (self.name(k), *(self.kuenstler.get(k, {}).get("schreibweisen") or ()))

    def quellen(self, e):
        alle = [self.belege.get(k) for k in e.get("belege") or []]
        return [b for b in alle if b and https(b.get("url"))]

    def nur_schwach(self, e):
        return all(b.get("schwach") is True for b in self.quellen(e))

    def ist_vorbei(self, e):
        d = tag(e.get("datum_bis")) or tag(e.get("datum_iso"))
        if d:
            return d < self.heute
        g = tag(e.get("geaendert"))
        return e.get("status") == "abg" and bool(g) and g + timedelta(days=30) < self.heute

    def verkaufsstarts(self, e):
        """Liste (Zeitpunkt, Eintrag), nur mit gültigem Zeitpunkt."""
        return [(zeitpunkt(v.get("start")), v) for v in e.get("verkauf") or [] if zeitpunkt(v.get("start"))]


def _lies(quelle, name, geduld=()):
    """Eine Datei der Webseite. `geduld`: Pausen vor weiteren Versuchen, wenn sie gerade nicht lesbar ist."""
    for warten in geduld if https(quelle) else ():
        try:
            return _lies(quelle, name)
        except Fehler as e:
            print(f"Neuer Versuch in {warten} Sekunden: {e}", file=sys.stderr)
        time.sleep(warten)
    ort = f"{quelle.rstrip('/')}/{name}" if https(quelle) else os.path.join(quelle, name)
    try:
        if https(quelle):
            anfrage = urllib.request.Request(ort, headers={"User-Agent": f"konzertradar-cli/{__version__}"})
            with urllib.request.urlopen(anfrage, timeout=TIMEOUT) as r:
                daten = json.load(r)
        else:
            with open(ort, encoding="utf-8") as f:
                daten = json.load(f)
    except (OSError, ValueError, HTTPException) as e:  # auch URLError und JSONDecodeError
        raise Fehler(f"{ort} nicht lesbar ({e})") from e
    if not isinstance(daten, dict):
        raise Fehler(f"{ort}: oberste Ebene muss ein Objekt sein")
    return sauber(daten)


def lade(args, geduld=()):
    quelle = args.daten or SEITE + "data"
    R = Radar(*(_lies(quelle, n, geduld) for n in ("kuenstler.json", "termine.json", "aenderungen.json")), jetzt_berlin())
    R.quelle, R.geduld = quelle, geduld
    R.funde, R.hinweise, R.bericht = [], [], None
    return R


# --- Einstellungen und Gedächtnis -------------------------------------------------------------------------------

def config_pfad():
    basis = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.environ.get("KONZERTRADAR_CONFIG") or os.path.join(basis, "konzertradar", "config.ini")


def lies_config():
    c = configparser.ConfigParser(interpolation=None)
    try:
        with open(config_pfad(), encoding="utf-8") as f:
            c.read_file(f)
    except FileNotFoundError:
        pass
    except configparser.Error as e:  # die Meldung zitiert die Zeile, darin kann der geheime Webhook stehen
        raise Fehler(f"{config_pfad()} nicht lesbar ({type(e).__name__}). Aufbau: erste Zeile [konzertradar], "
                     "dann discord_webhook = …") from None
    except (OSError, UnicodeDecodeError) as e:
        raise Fehler(f"{config_pfad()} nicht lesbar ({e})") from e
    cfg = {"discord_webhook": "", "ticketmaster_key": ""}
    if c.has_section("konzertradar"):
        cfg.update({k: v.strip() for k, v in c["konzertradar"].items() if v.strip()})
    if cfg["discord_webhook"] and not live.WEBHOOK.match(cfg["discord_webhook"]):
        raise Fehler(f"discord_webhook in {config_pfad()} ist keine Discord-Webhook-Adresse")
    return cfg


def status_pfad():
    basis = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(os.environ.get("STATE_DIRECTORY") or os.path.join(basis, "konzertradar"), "status.json")


def lies_status(pfad=None):
    pfad = pfad or status_pfad()
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("kein Objekt")
        return d
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:  # nicht still neu anfangen: sonst käme alles noch einmal als „neu“
        raise Fehler(f"{pfad} nicht lesbar ({e}). Zum Neuanfang die Datei löschen.") from e


def _wie_ordner(f):
    """Als root angelegte Dateien dem Besitzer des Ordners geben, sonst kann der Dienst sie nicht mehr lesen."""
    if hasattr(os, "fchown") and os.geteuid() == 0:
        o = os.stat(os.path.dirname(status_pfad()))
        os.fchown(f.fileno(), o.st_uid, o.st_gid)


def schreibe_status(d, pfad=None):
    """Erst daneben schreiben, dann ersetzen: ein Abbruch hinterlässt nie eine halbe Datei."""
    pfad = pfad or status_pfad()
    try:
        os.makedirs(os.path.dirname(pfad), mode=0o700, exist_ok=True)
        f = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=os.path.dirname(pfad), delete=False)
        try:
            with f:
                json.dump(d, f, ensure_ascii=False)
                _wie_ordner(f)
            os.replace(f.name, pfad)
        except BaseException:  # z. B. Platte voll: sonst bliebe bei jedem Lauf eine Datei liegen
            with contextlib.suppress(OSError):
                os.remove(f.name)
            raise
    except OSError as e:
        raise Fehler(f"{pfad} nicht geschrieben ({e})") from e


@contextlib.contextmanager
def sperre():
    """Nur eine Prüfung zur Zeit. Unter Windows gibt es kein fcntl, dort ohne Sperre."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    try:
        os.makedirs(os.path.dirname(status_pfad()), mode=0o700, exist_ok=True)
        # Keinem Verweis folgen: root würde sonst eine fremde Datei öffnen und verschenken
        f = open(os.open(status_pfad() + ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w")
        _wie_ordner(f)
    except OSError as e:
        raise Fehler(f"{status_pfad()} nicht beschreibbar ({e})") from e
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Fehler("es läuft schon eine Prüfung") from None
        yield


# --- Live-Prüfung -----------------------------------------------------------------------------------------------

def pruefe_live(R, cfg, status):
    """Alle Quellen prüfen. Füllt R.funde, R.hinweise und R.bericht und erneuert den Zwischenspeicher in status."""
    def melde(fertig, alle):
        if sys.stderr.isatty():
            print(f"\rPrüfe Quellen: {fertig} von {alle}", end="" if fertig < alle else "\n", file=sys.stderr,
                  flush=True)

    quellen = live.quellenliste(R, _lies(R.quelle, "portale.json", R.geduld))
    jetzt = live.utc_jetzt()
    alt, fertige = status.get("abruf") or {}, {}
    try:
        status["abruf"] = live.pruefe(quellen, {k: R.schreibweisen(k) for k in R.kuenstler}, alt, jetzt, melde, fertige)
    except BaseException:  # abgebrochen: Was fertig ist, muss der nächste Lauf nicht noch einmal abrufen
        status["abruf"] = {**alt, **fertige}
        raise
    bericht = []
    for q in quellen:
        a = status["abruf"].get(q["url"]) or {}
        zustand = "nicht abgefragt" if q["grund"] else "geprüft" if a.get("ok") else "fehlgeschlagen"
        bericht.append({"name": q["name"], "url": q["url"], "zustand": zustand,
                        "grund": q["grund"] or a.get("text", ""), "termine": a.get("termine", 0),
                        "letzter": a.get("letzter", ""), "portal": q["portal"], "festival": bool(q.get("datum"))})
        if a.get("ok"):
            R.funde += [live.Fund(**f) for f in a["funde"]]
            R.hinweise += [{"kuenstler": k, "quelle": q["name"], "url": q["url"]} for k in a["hinweise"]]
    if cfg["ticketmaster_key"]:
        b = {"name": "Ticketmaster (offizielle Schnittstelle)", "url": TICKETMASTER,
             "zustand": "geprüft", "grund": "", "immer": True}
        tm, probleme, gekuerzt = live.ticketmaster({k: R.name(k) for k in R.kuenstler}, cfg["ticketmaster_key"], jetzt)
        R.funde += tm
        if probleme:
            b.update(zustand="fehlgeschlagen",
                     grund="; ".join(f"{was} ({', '.join(wer)})" for was, wer in probleme.items()))
        else:
            b["ergebnis"] = anzahl(len(tm), "Termin", "Termine") + " der festen Künstler" + (
                f", nicht alle Treffer lesbar bei {', '.join(gekuerzt)}" if gekuerzt else "")
        bericht.append(b)
    R.bericht = status["bericht"] = bericht
    status["bericht_zeit"] = jetzt.isoformat()
    # Zwischengespeicherte Funde können inzwischen vorbei sein; je Konzert zählt die verlässlichste Quelle.
    # Unsichere Funde in verschiedenen Städten bleiben getrennt: einer kann eine Party sein, der andere das Konzert
    eindeutig, sicher, mit_ort, orte = {}, set(), set(), set()
    for f in sorted(R.funde, key=lambda f: (not f.sicher, f.feier, not f.stadt)):
        tag_ = f.kuenstler, f.datum
        if (f.bis or f.datum) < R.heute.isoformat():
            continue
        if f.festival:  # ein Konzert am selben Tag anderswo ersetzt es nicht, ein Auftritt am selben Ort schon
            if any((s, live.norm(f.stadt)) in orte for s in f.schluessel()):
                continue
        elif tag_ in sicher or (not f.stadt and tag_ in mit_ort):
            continue
        eindeutig.setdefault((*tag_, "" if f.sicher else live.norm(f.stadt)), f)
        if not f.feier:
            (sicher if f.sicher else mit_ort).add(tag_)
        if f.sicher:
            orte.update((s, live.norm(f.stadt)) for s in f.schluessel())
    R.funde = sorted(eindeutig.values(), key=lambda f: f.datum)


def belegte_funde(R):
    """Termine der Webseite mit festem Datum als Funde (ohne Gerüchte und Absagen)."""
    raus = []
    for e in R.termine:
        d, bis = tag(e.get("datum_iso")), tag(e.get("datum_bis"))
        if d and e.get("status") not in ("ger", "abg"):
            b = R.quellen(e)[0]
            raus.append(live.Fund(e["kuenstler"], d.isoformat(), e.get("stadt") or "", e.get("land") or "", halle(e),
                                  b.get("name") or "Webseite", SEITE if b.get("link") is False else b["url"],
                                  bis.isoformat() if bis and bis > d else "",
                                  info=STATUS.get(e.get("status"), UNKLAR)[0]))
    return raus


def nur_live(R):
    """Live gefundene Konzerte, die noch nicht unter den Terminen der Webseite stehen."""
    bekannt = {s for f in belegte_funde(R) for s in f.schluessel()}
    return [f for f in R.funde if not bekannt.issuperset(f.schluessel()) and not auftritt_bekannt(R, f)
            and not abgesagt(R, f)]


def abgesagt(R, f):
    """Auf der Webseite schon als abgesagt eingetragen? Viele Hallen zeigen das Konzert dann noch eine Weile."""
    return any(e.get("status") == "abg" and e["kuenstler"] == f.kuenstler
               and f.datum <= (e.get("datum_bis") or e.get("datum_iso") or "")
               and (e.get("datum_iso") or "9") <= (f.bis or f.datum)
               and (not f.stadt or live.norm(f.stadt) == live.norm(e.get("stadt"))) for e in R.termine)


def auftritt_bekannt(R, f):
    """Steht der Auftritt bei diesem Festival schon auf der Webseite? Dort reicht der eine Tag des Auftritts."""
    def passt(e):
        fest, name = live.norm(e.get("festival")), live.norm(f.quelle)
        return live.norm(e.get("stadt")) == live.norm(f.stadt) or bool(fest) and (fest in name or name in fest)
    return f.festival and any(e["kuenstler"] == f.kuenstler and e.get("status") not in ("ger", "abg")
                              and f.datum <= (e.get("datum_iso") or "") <= (f.bis or f.datum) and passt(e)
                              for e in R.termine)


NUR_PARTY = "Wohl nur Party oder Tribute, wird nicht gemeldet"


def fund_zeile(f):
    ort = ", ".join(x for x in (f.stadt, f.land, f.halle) if x) or "Ort unbekannt"
    zusatz = "" if f.feier else f.info or ("" if f.sicher else "aus dem Seitentext gelesen, bitte prüfen")
    return f"{wann({'datum_iso': f.datum, 'datum_bis': f.bis})}: {ort}" + (f" ({zusatz})" if zusatz else "")


# --- Ausgabe ----------------------------------------------------------------------------------------------------

def farbe(text, code):
    an = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
    return f"\033[{code}m{text}\033[0m" if an and code else text


def absatz(text, einzug):
    return textwrap.fill(text, 100, initial_indent=einzug, subsequent_indent=einzug,
                         break_long_words=False, break_on_hyphens=False)


def anzahl(n, eins, viele):
    return f"{n} {eins if n == 1 else viele}"


def wann(e):
    d, bis = tag(e.get("datum_iso")), tag(e.get("datum_bis"))
    if not d:
        return f"{e.get('datum') or ''} (offen)".strip()
    if bis and bis != d:
        jahr = "" if d.year == bis.year else str(d.year)
        return f"{d.day}.{d.month}.{jahr}–{dfmt(bis)}"
    return f"{WD[d.weekday()]} {dfmt(d)}"


def halle(e):
    h = e.get("halle") or ""
    return "Halle offen" if not h or "noch nicht bekannt" in h else h


def fuss(R):
    z = f"Webseite: Stand {dfmt(R.stand) if R.stand else 'unbekannt'}"
    if R.bericht:
        n = [sum(b["zustand"] == s for b in R.bericht) for s in ("geprüft", "nicht abgefragt", "fehlgeschlagen")]
        z += f" · live geprüft: {n[0]}, nicht abgefragt: {n[1]}, fehlgeschlagen: {n[2]} (Liste: konzertradar quellen)"
    return farbe(z, "2")


def live_block(R, k):
    """Was die Live-Prüfung über die Webseite hinaus gefunden hat."""
    z = []
    alle = [f for f in nur_live(R) if not k or f.kuenstler == k]
    for titel, feier in (("Live gefunden, noch nicht auf der Webseite", False), (NUR_PARTY, True)):
        if funde := [f for f in alle if f.feier == feier]:
            z.append(farbe(titel, "1"))
            for f in funde:
                z += [f"  {R.name(f.kuenstler)}, {fund_zeile(f)}", f"      {f.quelle}: {f.url}"]
            z.append("")
    hinweise = [h for h in R.hinweise if not k or h["kuenstler"] == k]
    if hinweise:
        z.append(farbe("Name ohne lesbares Datum gefunden, bitte selbst nachsehen", "1"))
        z += [f"  {R.name(h['kuenstler'])} bei {h['quelle']}: {h['url']}" for h in hinweise] + [""]
    return z


def details(R, e):
    z = []
    if tag(e.get("datum_iso")) and e.get("zeit"):
        z.append(f"      Beginn: {e['zeit']} Uhr")
    if tag(e.get("verschoben_von")):
        z.append(f"      Verschoben vom {dfmt(tag(e['verschoben_von']))}")
    if e.get("entfernung"):
        z.append(f"      Entfernung: {e['entfernung']}")
    if e.get("hinweis"):
        z.append(absatz(e["hinweis"], "      "))
    for t, v in R.verkaufsstarts(e):
        z.append(f"      {v.get('art') or 'Vorverkauf'}: {'läuft seit' if t <= R.jetzt else 'ab'} {tfmt(t)}")
    for t in e.get("tickets") or []:
        if https(t.get("url")):
            wv = " (Wiederverkauf)" if t.get("wiederverkauf") and "Wiederverkauf" not in t.get("name", "") else ""
            z.append(f"      Tickets: {t.get('name')}{wv}: {t['url']}")
    for b in R.quellen(e):
        ziel = "nicht verlinkt, leitet weiter" if b.get("link") is False else b["url"]
        z.append(f"      Beleg: {b.get('name')}{' (schwach)' if b.get('schwach') else ''}: {ziel}")
    return z


def als_json(R, termine, k=None):
    """Für Skripte: die Termine wie in den Daten, dazu Name des Künstlers und aufgelöste Belege."""
    return json.dumps({"stand": R.stand and R.stand.isoformat(), "termine": [
        {**e, "kuenstler_name": R.name(e["kuenstler"]), "belege": R.quellen(e)} for e in termine
    ], "live": [asdict(f) for f in nur_live(R) if not k or f.kuenstler == k],
        "hinweise": [h for h in R.hinweise if not k or h["kuenstler"] == k], "quellen": R.bericht},
        ensure_ascii=False, indent=1)


def filtern(R, args):
    """Künstler-, Land- und Stufenfilter. Ein unbekannter Künstler ist ein Aufruffehler, keine Suche."""
    k = kuenstler_schluessel(R, args)
    L = R.vorbei if getattr(args, "vorbei", False) else R.termine
    land, stufe = getattr(args, "land", None), getattr(args, "stufe", None)
    return [e for e in L if (not k or e["kuenstler"] == k)
            and (not land or str(e.get("land", "")).casefold() == land.casefold())
            and (not stufe or STATUS.get(e.get("status"), UNKLAR)[1] == stufe)]


def kuenstler_schluessel(R, args):
    if not args.kuenstler:
        return None

    def norm(s):
        return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).casefold())
    for k in R.kuenstler:
        if norm(args.kuenstler) in (norm(k), norm(R.name(k))):
            return k
    args.parser.error(f"„{sauber(args.kuenstler)}“ gehört nicht zu den festen Künstlern. Möglich: "
                      + ", ".join(R.kuenstler))


def cmd_termine(R, args):
    L = filtern(R, args)
    if os.environ.get("KONZERTRADAR_OHNE_ABRUF") and not (args.vorbei or args.gespeichert):
        # Setzt der Startbefehl auf dem Server für alle außer root: Nur root kennt die Sperrpausen des Dienstes
        print("Ohne Live-Prüfung, nur der Stand der Webseite. Live auf diesem Server: sudo konzertradar", file=sys.stderr)
    elif not (args.vorbei or args.gespeichert):
        with sperre():
            status = lies_status()
            pruefe_live(R, lies_config(), status)
            schreibe_status(status)
    if args.json:
        return als_json(R, L, kuenstler_schluessel(R, args))
    # Land und Stufe sind bei Live-Funden oft unbekannt, deshalb filtert dort nur der Künstler
    block = live_block(R, kuenstler_schluessel(R, args))
    if not L:
        return "\n".join(["Keine Termine mit dieser Auswahl.", ""] + block + [fuss(R)])
    b_wann = max(len(wann(e)) for e in L)
    b_ort = max(len(f"{e.get('stadt')}, {e.get('land')}") for e in L)
    b_halle = max(len(halle(e)) for e in L)
    z, schwach = [], False
    for k in dict.fromkeys(e["kuenstler"] for e in L):  # Künstler mit dem nächsten Termin zuerst
        z.append(farbe(R.name(k), "1"))
        for e in (x for x in L if x["kuenstler"] == k):
            name, _, code = STATUS.get(e.get("status"), UNKLAR)
            stern = " *" if R.nur_schwach(e) else ""
            schwach = schwach or bool(stern)
            ort = f"{e.get('stadt')}, {e.get('land')}"
            z.append(f"  {wann(e):<{b_wann}}  {ort:<{b_ort}}  {halle(e):<{b_halle}}  {farbe(name, code)}{stern}")
            if args.details:
                z += details(R, e) + [""]
        if z[-1]:
            z.append("")
    if schwach:
        z.append("* nur schwache Quelle")
        z.append("")
    z += block
    z.append(f"{anzahl(len(L), 'Termin', 'Termine')} · {fuss(R)}")
    return "\n".join(z)


def cmd_vorverkauf(R, args):
    L = sorted(((t, v, e) for e in filtern(R, args) if e.get("status") != "abg"
                for t, v in R.verkaufsstarts(e) if t > R.jetzt), key=lambda x: x[0])
    if not L:
        return "Kein Verkaufsstart angekündigt.\n" + fuss(R)
    z = []
    for t, v, e in L:
        z.append(f"{tfmt(t)}  {farbe(R.name(e['kuenstler']), '1')}, {e.get('stadt')}: {v.get('art') or 'Vorverkauf'}")
        if v.get("weg"):
            z.append(f"    {v['weg']}")
        if https(v.get("url")):
            z.append(f"    {v['url']}")
    return "\n".join(z + ["", fuss(R)])


def cmd_neu(R, args):
    k = kuenstler_schluessel(R, args)
    ab = R.heute - timedelta(days=args.tage)
    L = [c for c in R.log if tag(c.get("datum")) and tag(c["datum"]) >= ab and (not k or c.get("kuenstler") == k)]
    if not L:
        return f"Keine Änderungen in den letzten {anzahl(args.tage, 'Tag', 'Tagen')}.\n" + fuss(R)
    z = []
    for c in L:
        wer = R.name(c["kuenstler"]) if c.get("kuenstler") else "Allgemein"
        z += [f"{dfmt(tag(c['datum']))}  {farbe(wer, '1')}", absatz(c.get("text") or "", "    ")]
        if https(c.get("url")):
            z.append(f"    {c['url']}")
    return "\n".join(z + ["", fuss(R)])


def cmd_tipps(R, args):
    k = kuenstler_schluessel(R, args)
    z = []
    for s in [k] if k else R.kuenstler:
        z.append(farbe(R.name(s), "1"))
        for w in (R.kuenstler[s].get("vorverkauf") or {}).get("wege") or []:
            z.append(f"  - {w.get('aktion') or w.get('text')}")
            if https(w.get("url")):
                z.append(f"    {w['url']}")
            if args.details and w.get("aktion") and w.get("text"):
                z.append(absatz(w["text"], "    "))
                if w.get("quelle"):
                    beleg = f", {w['beleg']}" if https(w.get("beleg")) else ""
                    z.append(f"    Quelle: {w['quelle']}{beleg}")
        z.append("")
    return "\n".join(z + [fuss(R)])


def cmd_kuenstler(R, args):
    n = {k: sum(e["kuenstler"] == k and e.get("status") != "abg" for e in R.termine) for k in R.kuenstler}
    b_key, b_name = max(map(len, R.kuenstler)), max(len(R.name(k)) for k in R.kuenstler)
    z = [f"{k:<{b_key}}  {farbe(f'{R.name(k):<{b_name}}', '1')}  {anzahl(n[k], 'Termin', 'Termine'):<10}  "
         f"{x.get('status') or ''}" for k, x in R.kuenstler.items()]
    return "\n".join(z + ["", fuss(R)])


KURZ = timedelta(days=60)  # endet ein Programm früher, zeigt die Seite vermutlich nur die nächsten Termine


def cmd_quellen(args):
    status = lies_status()
    if not status.get("bericht"):
        return "Noch nichts geprüft. Erst „konzertradar“ oder „konzertradar wache“ ausführen."
    heute = datetime.fromisoformat(status["bericht_zeit"]).date()
    z = [f"Letzte Prüfung: {status['bericht_zeit'].replace('T', ' ')} UTC", ""]
    gut, blind = "Geprüft, Termine erkannt", "Gelesen, aber kaum oder keine kommenden Termine erkannt"
    kurz = "Nur zum Teil gelesen, spätere Konzerte können fehlen"
    artikel = "Artikel, Künstlerseiten und Festivals ohne Treffer (normal)"
    gruppen = {gut: [], kurz: [], blind: [], artikel: [], "Fehlgeschlagen": [], "Nicht abgefragt": []}
    for b in status["bericht"]:
        n, portal = b.get("termine") or 0, b.get("portal", True)
        text = anzahl(n, "kommendes Datum", "kommende Termine") if n else ""
        if b["zustand"] != "geprüft":
            titel, text = b["zustand"].capitalize(), b["grund"]
        elif b.get("ergebnis"):
            titel, text = gut, b["ergebnis"]
        elif portal:  # ein, zwei Daten können auch aus einer Meldung oder der Fußzeile stammen
            titel = gut if n >= 3 else blind
            letzter = tag(b.get("letzter"))
            if b["grund"] or titel == gut and letzter and letzter < heute + KURZ:
                titel = kurz
                text = ", ".join(filter(None, (text, letzter and f"bis {dfmt(letzter)}", b["grund"])))
        else:
            titel = gut if n else artikel
        gruppen[titel].append(f"  {b['name']}{': ' + text if text else ''}")
    for titel, L in gruppen.items():
        z += [farbe(f"{titel}: {len(L)}", "1"), *L, ""]
    return "\n".join(z + ["Was hier nicht geprüft werden kann, deckt nur die tägliche Prüfung der Webseite ab."])


# --- Dauerbetrieb und Push --------------------------------------------------------------------------------------

def lies_config_push():
    cfg = lies_config()
    if not cfg["discord_webhook"]:
        raise Fehler("kein Discord-Webhook eingestellt. Einmal „konzertradar einrichten“ ausführen.")
    return cfg


def sende(cfg, titel, text, url="", links=()):
    """Bis zu drei Versuche, wenn Discord bremst, gestört oder nicht erreichbar ist. Eine Nachricht kann dabei
    doppelt ankommen, wenn nur die Antwort verloren ging; das ist besser als keine."""
    for warten in (2, 5, None):
        try:
            return live.push(cfg["discord_webhook"], titel, text, url, links)
        except OSError as e:
            code = e.code if isinstance(e, urllib.error.HTTPError) else 0
            if warten is None or (code and code != 429 and code < 500):  # etwa 404: Webhook gelöscht
                raise Fehler(f"Push nicht zugestellt ({e})") from e
            vorgabe = str(e.headers.get("Retry-After") or "") if code == 429 and e.headers else ""
            if re.fullmatch(r"\d{1,6}(?:\.\d+)?", vorgabe):
                warten = min(float(vorgabe) + 0.5, 30)  # länger nicht, sonst läuft die Zeit des Dienstes ab
        time.sleep(warten)


def liste(zeilen, hoechstens=12):
    mehr = len(zeilen) - hoechstens
    return "\n".join(zeilen[:hoechstens] + ([f"… und {mehr} weitere"] if mehr > 0 else []))


def melde_link(was, kuenstler, url, zeilen):
    """[(Text, Adresse)] für die Nachricht: öffnet auf GitHub eine ausgefüllte Meldung an die tägliche Prüfung.

    Das Programm sendet selbst nichts, abschicken muss sie der Besitzer. Meldungen sind öffentlich: Hinein kommt nur,
    was auf den Seiten der Quellen stand. Passen nicht alle Zeilen hinein, steht dabei, wie viele fehlen. Leer, wenn
    schon die Adresse zu lang ist."""
    for n in range(len(zeilen), 0, -1):
        rest = [f"… und {len(zeilen) - n} weitere, bitte auf der Seite nachsehen"] if n < len(zeilen) else []
        ziel = f"{MELDUNG}?" + urlencode({"template": "quelle.yml", "title": was, "url": url, "kuenstler": kuenstler,
                                          "notiz": sauber("; ".join(zeilen[:n] + rest))})
        if len(ziel) <= MELDE_PLATZ:
            return [("An die Webseite melden", ziel)]
    return []


def melde_fund(name, funde):
    """Melde-Link für neue Tourdaten eines Künstlers: jedes Datum mit der Adresse, unter der es steht."""
    gruppen = {}
    for f in funde:
        gruppen.setdefault((f.url, f.gelesen), []).append(f)
    haupt, zeilen = funde[0].url, []
    for (url, gelesen), L in gruppen.items():
        teil = [f"{wann({'datum_iso': f.datum, 'datum_bis': f.bis})}: {f.stadt or 'Ort unbekannt'}"
                + (" (Jahr geschätzt)" if f.geschaetzt else "" if f.sicher else " (bitte prüfen)") for f in L]
        if gelesen or url != haupt:
            teil[0] = f"Auf {gelesen or url} steht {teil[0]}"
        zeilen += teil
    return melde_link(f"Fund: {name}, {funde[0].stadt or 'Ort unbekannt'}", name, haupt, zeilen)


def fund_nachrichten(name, funde, live_funde):
    """[(Funde, Titel, Text, Links)]: so viele Nachrichten, dass jeder Termin ganz in einer davon steht."""
    def baue(L):
        # Was schon auf der Webseite steht, braucht keine Meldung dorthin
        M = [f for f in L if f in live_funde]
        return (L, *fund_nachricht(name, L), melde_fund(name, M) if M else [])
    raus = []
    for f in funde:
        if raus and len(raus[-1][0]) < 12:
            L, titel, text, links = baue([*raus[-1][0], f])
            if live.nachricht(titel, text, L[0].url, links)[1]:
                raus[-1] = L, titel, text, links
                continue
        raus.append(baue([f]))
    return raus


def altes_konzert(f, gesehen):
    """Jahr nur geschätzt und derselbe Tag im Vorjahr schon bekannt: Die Seite zeigt noch das alte Konzert."""
    return f.geschaetzt and f"{f.kuenstler}|{int(f.datum[:4]) - 1}{f.datum[4:]}" in gesehen


def ist_neu(s, f, gesehen):
    """Ein Konzert meldet sich nur einmal. Ausnahme: Bisher gab es an dem Tag nur unsichere Funde in anderen Städten.

    In `gesehen` steht je Künstler und Tag das Datum der Meldung, bei unsicheren Funden dahinter „|Stadt“."""
    _, *orte = gesehen.get(s, "").split("|")
    return s not in gesehen or bool(orte and f.stadt and stadt_schluessel(f) not in orte)


def stadt_schluessel(f):
    return live.norm(f.stadt).replace("|", " ")


def melde_kaputten_status(cfg, fehler):
    """Ohne lesbares Gedächtnis läuft keine Prüfung mehr. Einmal Bescheid geben; das merkt sich eine Datei daneben."""
    merker = status_pfad() + ".gemeldet"
    if not os.path.exists(merker):
        sende(cfg, "Konzert-Radar gestört", f"Es läuft keine Prüfung mehr: {fehler}")
        with contextlib.suppress(OSError):  # dann kommt die Nachricht eben noch einmal
            open(merker, "x").close()


# Stille Ausfälle: Eine Seite antwortet, liefert aber nichts mehr, zum Beispiel nach einem Umbau

AUSFALL_AB = timedelta(days=2)
RUECKBLICK = timedelta(days=3)  # „üblich“ ist der höchste Wert dieser Tage, sonst fiele ein Ausfall in Schritten nicht auf
AUSFALL_ENDE = timedelta(days=30)  # dann gilt der neue Zustand als normal


def pruefe_ausfaelle(R, status):
    """Merkt sich je Quelle, was dort üblich ist und seit wann es fehlt.

    Bei Hallen und Portalen zählt die Zahl der Termine. Bei Künstlerquellen und Festivals ist „nichts gefunden“ normal,
    dort und bei Ticketmaster zählt nur, ob die Abfrage klappt. Künstlerquellen gelten erst als
    ausgefallen, wenn sie schon einmal gingen. Ein Portal, das noch nie lesbar war („nie“), meldet sich einmal, etwa
    wegen eines Tippfehlers in der Adresse. Nach AUSFALL_ENDE wird jeder andere Ausfall ebenso still weitergeführt."""
    jetzt, alt, neu = live.utc_jetzt(), status.get("quellen") or {}, {}

    def fehlt(b, a, grund):
        return {"seit": jetzt.isoformat(), **a, "name": b["name"], "grund": grund}

    def frisch(a):
        return jetzt - datetime.fromisoformat(a.get("seit") or jetzt.isoformat()) < AUSFALL_ENDE

    for b in R.bericht:
        url, geht, a = b["url"], b["zustand"] == "geprüft", alt.get(b["url"])
        if b["zustand"] == "nicht abgefragt":
            continue
        if b.get("festival") or b.get("immer"):
            if not geht:
                neu[url] = fehlt(b, a or {}, b["grund"])
        elif not b.get("portal"):
            if geht:
                neu[url] = {"name": b["name"]}
            elif a and frisch(a):
                neu[url] = fehlt(b, a, b["grund"])
        else:
            n = b["termine"] if geht else 0
            if a and "normal" not in a and (geht or not a.get("nie")):  # war bisher ein Festival oder eine Künstlerquelle
                a = None
            if not geht and (not a or a.get("nie") or not frisch(a)):
                a = {"nie": True, "gemeldet": True} if a and not a.get("nie") else a or {"nie": True}
                neu[url] = fehlt(b, a, f"bisher nicht lesbar: {b['grund']}")
            elif n >= (a["normal"] / 5 if a else 3) and n:
                # Höchster Wert je Tag. Länger zurück darf er nicht reichen: Am Ende einer Saison werden es überall weniger
                tage = {t: x for t, x in ((a or {}).get("verlauf") or {}).items() if t > (jetzt - RUECKBLICK).isoformat()[:10]}
                heute = jetzt.isoformat()[:10]
                tage[heute] = max(n, tage.get(heute, 0))
                neu[url] = {"name": b["name"], "normal": max(tage.values()), "verlauf": tage}
            elif a and frisch(a):
                neu[url] = fehlt(b, a, b["grund"] or (
                    f"nur noch {n} statt {a['normal']} Termine erkannt" if n else
                    f"keine Termine mehr erkannt, vorher {a['normal']}"))
    if R.stand and R.heute - R.stand > AUSFALL_AB:  # ohne die tägliche Prüfung fehlen Eventim, Songkick und andere
        neu[SEITE] = {**(alt.get(SEITE) or {}), "name": "Webseite", "seit": R.stand.isoformat(),
                      "grund": f"zuletzt am {dfmt(R.stand)} geprüft"}
    status["quellen"] = neu


def ausfaelle(status):
    grenze = (live.utc_jetzt() - AUSFALL_AB).isoformat()
    return [a for a in status["quellen"].values() if a.get("seit", "9") <= grenze]


def melde_ausfaelle(cfg, status):
    neu = [a for a in ausfaelle(status) if not a.get("gemeldet")]
    if neu:
        # Fällt die Webseite oder der Schlüssel für Ticketmaster aus, kann die tägliche Prüfung nichts tun
        L = [(url, a) for url, a in status["quellen"].items() if a in neu and url not in (SEITE, TICKETMASTER)]
        links = melde_link(f"Ausfall: {L[0][1]['name']}" + (f" und {len(L) - 1} weitere" if L[1:] else ""), "allgemein",
                           L[0][0], [textwrap.shorten(f"{a['name']}: {a['grund']}", 200, placeholder=" …")
                                     + (f" ({url})" if i else "") for i, (url, a) in enumerate(L)]) if L else []
        eine, viele = ("ist nicht lesbar", "sind nicht lesbar") if all(a.get("nie") for a in neu) else (
            "liefert nichts mehr", "liefern nichts mehr")
        sende(cfg, f"Eine Quelle {eine}" if len(neu) == 1 else f"{len(neu)} Quellen {viele}",
              liste([f"{a['name']}: {a['grund']}" for a in neu])
              + "\nNeue Konzerte von dort kann ich gerade übersehen.", links=links)
        for a in neu:
            a["gemeldet"] = True


def fund_nachricht(name, funde):
    """(Titel, Text) für neue Tourdaten eines Künstlers."""
    titel = "Neues Tourdatum" if len(funde) == 1 else f"{len(funde)} neue Tourdaten"
    quellen = ", ".join(dict.fromkeys(f.quelle for f in funde))
    return f"{titel}: {name}", liste([fund_zeile(f) for f in funde]) + f"\nQuelle: {quellen}"


def absage_nachricht(name, termine):
    """(Titel, Text) für abgesagte Termine eines Künstlers."""
    hinweise = dict.fromkeys(textwrap.shorten(sauber(e["hinweis"]), 300, placeholder=" …")
                             for e in termine if e.get("hinweis"))
    return f"Abgesagt: {name}", "\n".join([liste([f"{wann(e)}: {e.get('stadt')}, {halle(e)}" for e in termine]),
                                           *list(hinweise)[:3], "Die Quellen stehen auf der Webseite."])


def melde_absagen(R, cfg, status):
    """Absagen, die die tägliche Prüfung auf der Webseite eingetragen hat, einmal je Termin und eine Nachricht je Künstler."""
    abgesagt = {f"{e['kuenstler']}|{e.get('datum_iso') or ''}|{live.norm(e.get('stadt'))}": e
                for e in R.termine if e.get("status") == "abg"}
    if "abgesagt" not in status:  # erster Lauf: Was schon länger abgesagt ist, ist keine Neuigkeit
        status["abgesagt"] = sorted(abgesagt)
    status["abgesagt"] = [s for s in status["abgesagt"] if s in abgesagt]
    gruppen, fehler = {}, None
    for s, e in abgesagt.items():
        if s not in status["abgesagt"]:
            gruppen.setdefault(e["kuenstler"], {})[s] = e
    for k, neu in gruppen.items():
        try:
            # Welcher Beleg die Absage nennt, steht nicht in den Daten; der erste ist oft noch die alte Tourseite
            sende(cfg, *absage_nachricht(R.name(k), list(neu.values())), SEITE)
        except Fehler as e:  # die übrigen trotzdem versuchen, diese holt der nächste Lauf nach
            fehler = e
            continue
        status["abgesagt"] += list(neu)
    if fehler:
        raise fehler


def kurzer_punkt(text):
    """Nur der erste Satz, nie mitten im Wort gekürzt. Bei „8. Juli“ oder „z. B. Berlin“ endet kein Satz."""
    satz = re.split(r"(?<=[a-zäöüß“)]{2}[.!?])\s+(?=[A-ZÄÖÜ„])", sauber(text), maxsplit=1)[0]
    return "- " + textwrap.shorten(satz, 200, placeholder=" …")


def neue_versionen():
    """[(Version, Punkte)] aus dem Änderungsprotokoll auf GitHub, nur neuere als diese hier, die neueste zuerst."""
    def zahl(v):
        return tuple(map(int, v.split(".")))
    try:
        code, _, inhalt = live.http(VERSIONEN)
    except (OSError, HTTPException):
        return []  # nicht wichtig genug für eine Störung, der nächste Lauf fragt wieder
    text = inhalt.decode("utf-8", "replace") if code == 200 else ""
    teile = re.split(r"^## (\d+\.\d+\.\d+)[ \t]*$", text, flags=re.M)
    return [(v, [kurzer_punkt(p) for p in re.split(r"^- ", t, flags=re.M)[1:]])
            for v, t in zip(teile[1::2], teile[2::2]) if zahl(v) > zahl(__version__)]


def melde_version(cfg, status):
    """Nur ein Hinweis: Eingespielt wird eine neue Version erst mit dem Befehl."""
    L = neue_versionen()
    if L and status.get("version_gemeldet") != L[0][0]:
        sende(cfg, f"Neue Version {L[0][0]}",
              liste([p for _, punkte in L for p in punkte], 5) + "\n\nEinspielen: sudo konzertradar update",
              links=[("Alle Änderungen", VERSIONEN_SEITE)])
        status["version_gemeldet"] = L[0][0]


def melde_woche(R, cfg, status, funde, feiern):
    """Einmal pro Woche, im ersten Lauf ab Sonntag 12 Uhr: So heißt Stille wirklich „nichts Neues“."""
    w = status["woche"]
    sonntag = datetime.combine(R.heute - timedelta(days=(R.heute.weekday() + 1) % 7), datetime.min.time())
    faellig = sonntag + timedelta(hours=12)
    if faellig > R.jetzt:
        faellig -= timedelta(days=7)
    if datetime.fromisoformat(w["seit"]) >= faellig:
        return
    probleme = [a for a in ausfaelle(status) if not a.get("nie")]  # nie Lesbares steht nur in „konzertradar quellen“
    gut = sum(1 for a in status["quellen"].values() if "normal" in a and "seit" not in a)
    z = [f"Seit {dfmt(datetime.fromisoformat(w['seit']))}: {anzahl(w['gut'], 'Prüfung', 'Prüfungen')} geklappt, "
         f"{w['schlecht']} fehlgeschlagen. {anzahl(gut, 'Halle oder Portal', 'Hallen und Portale')} mit Terminen."]
    if w["neu"]:
        z += ["Neue Tourdaten:", liste(w["neu"], 5)]
    else:
        z.append("Keine neuen Tourdaten.")
    verkauf = sorted((t, f"{tfmt(t)}: {v.get('art') or 'Vorverkauf'} {R.name(e['kuenstler'])}, {e.get('stadt')}")
                     for e in R.termine if e.get("status") not in ("abg", "ger")
                     for t, v in R.verkaufsstarts(e) if t > R.jetzt)
    z += ["Verkaufsstarts:", liste([x for _, x in verkauf], 5)] if verkauf else ["Kein Verkaufsstart angekündigt."]
    if funde:
        z += ["Nächste Konzerte:", liste([f"{R.name(f.kuenstler)}, {fund_zeile(f)}"
                                          for f in sorted(funde, key=lambda f: f.datum)], 3)]
    # Jede Party nur einmal nennen, damit der Bericht kurz bleibt
    genannt = set(status.get("feiern") or [])
    neu = [f for f in feiern if not (genannt | set(status["gesehen"])).issuperset(f.schluessel())]
    rest, neu = len(neu) - 5, neu[:5]  # die übrigen nennt der nächste Bericht
    if neu:
        z += [f"{NUR_PARTY}:", liste([f"{R.name(f.kuenstler)}, {fund_zeile(f)}" for f in neu])]
        z += [f"… und {rest} weitere, im nächsten Bericht"] if rest > 0 else []
    if probleme:
        z += ["Liefern gerade nichts:", liste([f"{a['name']}: {a['grund']}" for a in probleme], 5)]
    titel = f"{anzahl(len(probleme), 'Quelle', 'Quellen')} gestört" if probleme else "alles läuft"
    sende(cfg, f"Wochenbericht: {titel}", "\n".join(z), SEITE)
    status["woche"] = neue_woche(R.jetzt)
    status["feiern"] = sorted({s for s in genannt if s[-10:] >= R.heute.isoformat()}.union(
        *(f.schluessel() for f in neu)))


def neue_woche(jetzt):
    return {"seit": jetzt.isoformat(), "gut": 0, "schlecht": 0, "neu": []}


# Vorverkaufs-Alarm: eigener, häufiger Lauf. Er liest nur die Daten der Webseite, nie fremde Quellen

KURZ_VORHER = timedelta(minutes=20)
NACHZUEGLER = timedelta(minutes=60)  # so lange nach dem Start lohnt sich die Nachricht noch
NEU_LADEN = timedelta(hours=1)
VERALTET = timedelta(hours=6)  # so alte Daten gelten als Störung, benutzt werden sie trotzdem


def verkauf_liste(R):
    """Alles, was die Nachrichten brauchen, als einfache Daten: Zwischen zwei Abrufen kommt es aus der Datei."""
    raus = []
    for e in R.termine:
        if e.get("status") in ("abg", "ger"):
            continue
        name, wege = R.name(e["kuenstler"]), (R.kuenstler[e["kuenstler"]].get("vorverkauf") or {}).get("wege") or []
        karten = [t["url"] for t in e.get("tickets") or []
                  if https(t.get("url")) and t.get("wiederverkauf") is not True]
        for t, v in R.verkaufsstarts(e):
            art = v.get("art") or "Vorverkauf"
            url = next((u for u in (v.get("url"), *karten) if https(u)), "")
            server = live.urlsplit(url).hostname
            # Am besten passt der Tipp zum selben Anbieter, sonst der erste
            tipp = min((w for w in wege if w.get("aktion") and https(w.get("url"))),
                       key=lambda w: live.urlsplit(w["url"]).hostname != server, default=None)
            raus.append({"id": f"{e['kuenstler']}|{e.get('stadt')}|{e.get('datum_iso') or ''}|{art}|{v['start']}",
                         "start": v["start"], "name": name, "art": art, "weg": v.get("weg") or "", "url": url,
                         "ort": f"{e.get('stadt')}, {halle(e)}, {wann(e)}",
                         "tipp": [tipp["aktion"], tipp["url"]] if tipp else None})
    return raus


def alarm_stufe(start, jetzt):
    """„kurz“ ab 20 Minuten vor dem Start, „vortag“ ab 12 Uhr am Tag davor (nachts nicht), sonst None."""
    if start - KURZ_VORHER <= jetzt < start + NACHZUEGLER:
        return "kurz"
    mittag = datetime.combine(start.date() - timedelta(days=1), datetime.min.time()) + timedelta(hours=12)
    return "vortag" if mittag <= jetzt < start and 8 <= jetzt.hour < 22 else None


def cmd_erinnern(args):
    """Ein Lauf für den Zeitgeber alle fünf Minuten. Sagt nichts, wenn nichts zu tun ist."""
    cfg, jetzt = lies_config_push(), jetzt_berlin()
    # Als Dienst unter /run, also im Arbeitsspeicher: Eine volle Platte darf den Alarm nicht verhindern
    pfad = os.path.join(os.environ.get("RUNTIME_DIRECTORY") or os.path.dirname(status_pfad()), "verkauf.json")
    try:
        d = lies_status(pfad)
    except Fehler:
        d = {}  # schlimmstenfalls kommt eine Erinnerung doppelt, das ist besser als keine
    geladen = zeitpunkt(d.get("geladen"))
    if not geladen or not timedelta(0) <= jetzt - geladen < NEU_LADEN:
        try:
            d["verkauf"] = verkauf_liste(lade(args))
            d["geladen"] = f"{jetzt:%Y-%m-%dT%H:%M}"
            geladen = jetzt
        except Fehler as e:
            if "verkauf" not in d or not geladen:
                raise
            print(f"Nutze die Daten vom {tfmt(geladen)}: {e}", file=sys.stderr)
        # Alte Merker wegräumen; das Ende der Kennung ist der Verkaufsstart
        gestern = f"{jetzt - timedelta(days=2):%Y-%m-%dT%H:%M}"
        d["erinnert"] = {k: s for k, s in (d.get("erinnert") or {}).items() if k.rsplit("|", 1)[1] > gestern}
        schreibe_status(d, pfad)
    gruppen, fehler = {}, None
    for v in d["verkauf"]:
        s = alarm_stufe(zeitpunkt(v["start"]), jetzt)
        if s and d["erinnert"].get(v["id"]) not in (s, "kurz"):
            gruppen.setdefault((v["name"], v["art"], v["start"], s), []).append(v)
    for (name, art, start, s), L in gruppen.items():
        t = zeitpunkt(start)
        if s == "kurz":
            vorne = "Läuft" if t <= jetzt else "Gleich"
        else:
            vorne = "Heute" if t.date() == jetzt.date() else "Morgen"
        wege = list(dict.fromkeys(v["weg"] for v in L if v["weg"]))
        links = [("Tickets", u) for u in dict.fromkeys(v["url"] for v in L if v["url"])][:3]
        if s == "vortag" and L[0]["tipp"]:
            links.append((f"Tipp: {L[0]['tipp'][0]}", L[0]["tipp"][1]))
        try:
            sende(cfg, f"{vorne}: {art} für {name}",
                  "\n".join([f"Start: {tfmt(t)} (deutsche Zeit)", liste([v["ort"] for v in L]), *wege]), links=links)
        except Fehler as e:  # die übrigen Erinnerungen trotzdem versuchen, diese holt der nächste Lauf nach
            fehler = e
            continue
        d["erinnert"].update({v["id"]: s for v in L})
        schreibe_status(d, pfad)  # sofort merken, sonst käme sie bei einem Fehler in der nächsten Gruppe doppelt
    if fehler:
        raise fehler
    if jetzt - geladen >= VERALTET:
        raise Fehler(f"die Daten der Webseite sind seit {tfmt(geladen)} nicht mehr lesbar, neue Verkaufsstarts fehlen")
    return f"{anzahl(len(gruppen), 'Erinnerung', 'Erinnerungen')} verschickt." if gruppen else ""


# Dienst -> (Name in der Nachricht, was fehlt, ab so vielen Fehlschlägen in Folge, größter Abstand dazwischen)
DIENSTE = {
    "konzertradar": ("Die Prüfung der Quellen", "Neue Tourdaten melde ich gerade nicht zuverlässig.",
                     4, timedelta(hours=8)),
    "konzertradar-erinnern": ("Der Vorverkaufs-Alarm", "Erinnerungen an Verkaufsstarts können fehlen.",
                              6, timedelta(minutes=9, seconds=30)),  # Lauf alle fünf Minuten, höchstens vier lang
}


def cmd_stoerung(args):
    """Startet systemd nach jedem Fehlschlag eines Dienstes, auch nach Absturz oder Zeitüberschreitung.

    Gemeldet wird einmal je Ausfall. Ein gelungener Lauf dazwischen zeigt sich nur am größeren Abstand."""
    name, folge, ab, abstand = DIENSTE[args.dienst]
    pfad = os.path.join(os.environ.get("RUNTIME_DIRECTORY") or os.path.dirname(status_pfad()),
                        f"stoerung-{args.dienst}.json")
    jetzt = live.utc_jetzt()
    try:
        d = lies_status(pfad)
    except Fehler:
        d = {}
    if not d or jetzt - datetime.fromisoformat(d["zuletzt"]) > abstand:
        d = {"zahl": 0}
    d.update(zahl=d["zahl"] + 1, zuletzt=jetzt.isoformat())
    schreibe_status(d, pfad)
    if d["zahl"] < ab or d.get("gemeldet"):
        return ""
    grund = " (Zeitüberschreitung)" if os.environ.get("MONITOR_SERVICE_RESULT") == "timeout" else ""
    sende(lies_config_push(), "Konzert-Radar gestört", f"{name} ist {d['zahl']}-mal in Folge fehlgeschlagen{grund}. "
          f"{folge}\nGrund auf dem Server nachsehen: journalctl -u {args.dienst} -n 30")
    d["gemeldet"] = True
    schreibe_status(d, pfad)
    return "Störung gemeldet."


def cmd_update(args):
    raise Fehler("das geht nur auf einem Server, der mit seedbox/install.sh eingerichtet ist: sudo konzertradar update")


class Abbruch(BaseException):
    """systemd beendet den Dienst, zum Beispiel weil seine Zeit um ist."""


@contextlib.contextmanager
def abbruch_melden():
    """Aus SIGTERM wird Abbruch, sonst endete das Programm auf der Stelle und verlöre den ganzen Lauf."""
    def melde(*_):
        raise Abbruch
    vorher = signal.signal(signal.SIGTERM, melde)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, vorher)


def cmd_wache(args):
    """Ein Lauf für den Zeitgeber: prüfen, neue Tourdaten melden, merken."""
    cfg = lies_config_push()
    with sperre():
        try:
            status = lies_status()
        except Fehler as e:
            melde_kaputten_status(cfg, e)
            raise
        with contextlib.suppress(OSError):
            os.remove(status_pfad() + ".gemeldet")
        try:
            with abbruch_melden():
                R = lade(args, GEDULD)
                pruefe_live(R, cfg, status)
            offen = [b["name"] for b in R.bericht if b["grund"] == live.ZEIT_UM]
            if offen:
                print(f"Zeit um, nicht geprüft: {', '.join(offen)}", file=sys.stderr)
            if not any(b["zustand"] == "geprüft" for b in R.bericht):
                raise Fehler("keine einzige Quelle erreichbar")
        except (Exception, Abbruch) as e:  # auch Programmfehler zählen im Wochenbericht; Störungen meldet cmd_stoerung
            if "woche" in status:
                status["woche"]["schlecht"] += 1
            with contextlib.suppress(Fehler):  # der eigentliche Fehler ist wichtiger
                schreibe_status(status)
            if isinstance(e, Abbruch):  # jetzt wirklich enden, ohne auf hängende Server zu warten
                os.kill(os.getpid(), signal.SIGTERM)
            raise
        status.setdefault("woche", neue_woche(R.jetzt))["gut"] += 1
        pruefe_ausfaelle(R, status)
        schreibe_status(status)  # vor dem Senden: Scheitert das, gelten Abrufpausen und Stundenabstand trotzdem
        erster = "gesehen" not in status
        gesehen = status.setdefault("gesehen", {})
        live_funde = nur_live(R)
        # Partys und Tributes nicht merken: Wird später ein Konzert daraus, soll es sich noch melden
        feiern = [f for f in live_funde if f.feier]
        funde = belegte_funde(R) + [f for f in live_funde if not f.feier]
        neu = [f for f in funde if any(ist_neu(s, f, gesehen) for s in f.schluessel()) and not altes_konzert(f, gesehen)]

        def merke(L):
            for f in L:
                for s in f.schluessel():
                    if ist_neu(s, f, gesehen):
                        alt = gesehen.get(s, R.heute.isoformat())
                        gesehen[s] = alt[:10] if f.sicher or not f.stadt else f"{alt}|{stadt_schluessel(f)}"
            schreibe_status(status)

        if erster:
            bekannt = liste([f"{R.name(f.kuenstler)}, {fund_zeile(f)}" for f in funde]) or "Noch kein festes Datum."
            sende(cfg, "Konzert-Radar läuft",
                  "Ab jetzt melde ich neue Tourdaten, Verkaufsstarts und Ausfälle. Sonntags kommt ein kurzer Bericht. "
                  f"Schon bekannt:\n{bekannt}", SEITE)
            merke(funde)
            melde_absagen(R, cfg, status)  # merkt sich nur den Stand
            schreibe_status(status)
        else:
            # Je Künstler eine Nachricht, bei langen Touren mehrere. Erst nach dem Senden merken, sonst ginge sie bei einem Fehler verloren.
            # Scheitert eine, kommen die übrigen trotzdem dran; der nächste Lauf holt sie nach
            fehler = None
            for k in dict.fromkeys(f.kuenstler for f in neu):
                L = [f for f in neu if f.kuenstler == k]
                for teil, titel, text, links in fund_nachrichten(R.name(k), L, live_funde):
                    try:
                        sende(cfg, titel, text, teil[0].url, links)
                    except Fehler as e:
                        fehler = e
                        continue
                    status["woche"]["neu"] += [f"{R.name(k)}, {fund_zeile(f)}" for f in teil]
                    merke(teil)
            for melde in (lambda: melde_absagen(R, cfg, status), lambda: melde_ausfaelle(cfg, status), lambda: melde_version(cfg, status),
                          lambda: melde_woche(R, cfg, status, funde, feiern)):
                try:
                    melde()
                except Fehler as e:
                    fehler = e
                schreibe_status(status)
            if fehler:
                raise fehler
    return f"{anzahl(len(neu), 'neues Tourdatum', 'neue Tourdaten')}. {fuss(R)}"


def cmd_einrichten(args):
    """Webhook abfragen und so speichern, dass nur der Besitzer ihn lesen kann (er ist ein Geheimnis)."""
    pfad = config_pfad()
    if os.path.exists(pfad):
        raise Fehler(f"{pfad} gibt es schon. Dort ändern oder die Datei löschen und neu einrichten.")
    if sys.stdin.isatty():
        print("Discord: Kanal bearbeiten → Integrationen → Webhooks → Neuer Webhook → URL kopieren.")
        webhook = getpass.getpass("Webhook-URL einfügen (bleibt unsichtbar): ").strip()
    else:
        webhook = sys.stdin.readline().strip()
    if not live.WEBHOOK.match(webhook):
        raise Fehler("das ist keine Discord-Webhook-Adresse (https://discord.com/api/webhooks/…)")
    sende({"discord_webhook": webhook}, "Konzert-Radar", "Test: Push-Nachrichten kommen an.", SEITE)
    text = (f"[konzertradar]\ndiscord_webhook = {webhook}\n"
            "# freiwillig: kostenloser Schlüssel von https://developer.ticketmaster.com/\nticketmaster_key =\n")
    try:
        os.makedirs(os.path.dirname(pfad) or ".", mode=0o700, exist_ok=True)
        with open(os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        raise Fehler(f"{pfad} nicht geschrieben ({e})") from e
    return f"Testnachricht verschickt, gespeichert in {pfad}."


def cmd_push_test(args):
    """Beispiele für ein neues Tourdatum und eine Absage, gebaut wie die echten Nachrichten. Merkt sich nichts."""
    cfg, d = lies_config_push(), (jetzt_berlin() + timedelta(days=100)).date().isoformat()
    f = live.Fund("", d, "Berlin", "Deutschland", "Beispielhalle", "Beispielquelle", SEITE)
    e = {"datum_iso": d, "stadt": "Berlin", "halle": "Beispielhalle",
         "hinweis": "Hier steht, wie es mit der Erstattung läuft, wenn das bekannt ist."}
    # Der Titel beginnt nicht mit „Fund:“: Auch versehentlich abgeschickt hält ihn die tägliche Prüfung nicht für echt
    links = melde_link("Test: bitte nicht abschicken", "allgemein", SEITE, [f"Beispiel, kein echtes Konzert: {fund_zeile(f)}"])
    for (titel, text), mehr in ((fund_nachricht("Beispielkünstler", [f]), links),
                                (absage_nachricht("Beispielkünstler", [e]), ())):
        sende(cfg, f"TEST, {titel}", f"Nur ein Beispiel, kein echtes Konzert.\n{text}", SEITE, mehr)
    return "Zwei Testnachrichten verschickt: ein neues Tourdatum und eine Absage."


# --- Kalender (.ics) --------------------------------------------------------------------------------------------

def _ics_text(s):
    return re.sub(r"([\\;,])", r"\\\1", str(s or ""))


def _falten(zeile):
    """Zeilen über 75 Byte umbrechen (RFC 5545), ohne ein Zeichen zu zerschneiden."""
    teile, akt = [], ""
    for c in zeile:
        if len((akt + c).encode()) > 75:
            teile.append(akt)
            akt = " "
        akt += c
    return "\r\n".join(teile + [akt])


def _ics_id(e):
    """Gleiche Kennung wie auf der Seite (icsId in app.js): doppelt importieren ergibt keine doppelten Termine."""
    s = f"{e['kuenstler']}-{e.get('stadt')}-{e.get('datum_iso') or 'offen'}"
    s = "".join(c for c in unicodedata.normalize("NFD", s) if not "\u0300" <= c <= "\u036f")
    return re.sub(r"[^A-Za-z0-9_-]", "", re.sub(r"\s+", "-", s.replace("ß", "ss")))


def kalender(R, termine):
    """Ein Eintrag je Abend und je Verkaufsstart. Uhrzeiten in UTC, der Kalender rechnet selbst um."""
    stempel = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    z, n = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Konzert-Radar//DE", "CALSCALE:GREGORIAN"], 0

    def eintrag(uid, zeiten, titel, text, ort="", alarm=""):
        nonlocal n
        n += 1
        z.extend(["BEGIN:VEVENT", f"UID:{uid}@konzert-radar", f"DTSTAMP:{stempel}", *zeiten,
                  f"SUMMARY:{_ics_text(titel)}", f"DESCRIPTION:{_ics_text(text)}"])
        if ort:
            z.append(f"LOCATION:{_ics_text(ort)}")
        if alarm:
            z.extend(["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_text(alarm)}", "TRIGGER:-PT15M",
                      "END:VALARM"])
        z.append("END:VEVENT")

    for e in termine:
        uid, name = _ics_id(e), R.name(e["kuenstler"])
        d = tag(e.get("datum_iso"))
        if d:
            bis = max(tag(e.get("datum_bis")) or d, d)
            zeit = zeitpunkt(e.get("zeit"), "%H:%M")
            text = f"{STATUS.get(e.get('status'), UNKLAR)[0]}. {e.get('hinweis') or ''}".strip()
            ort = ", ".join(x for x in (e.get("halle"), e.get("stadt")) if x)
            if zeit:
                for i in range(min((bis - d).days, 31) + 1):
                    utc = nach_utc(datetime.combine(d + timedelta(days=i), zeit.time()),
                                   UTC_WINTER.get(e.get("land"), 1))
                    eintrag(uid + (f"-{i}" if i else ""), [f"DTSTART:{utc:%Y%m%dT%H%M%SZ}", "DURATION:PT3H"],
                            f"{name} in {e.get('stadt')}", text, ort)
            else:
                eintrag(uid, [f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{bis + timedelta(days=1):%Y%m%d}"],
                        f"{name} in {e.get('stadt')}", text, ort)
        for i, (t, v) in enumerate(R.verkaufsstarts(e)):
            art = v.get("art") or "Vorverkauf"
            url = v["url"] if https(v.get("url")) else ""
            eintrag(f"{uid}-vk{i}", [f"DTSTART:{nach_utc(t):%Y%m%dT%H%M%SZ}", "DURATION:PT30M"],
                    f"{art}: {name} {e.get('stadt')}", f"{v.get('weg') or ''} {url}".strip(),
                    alarm=f"{art} startet gleich")
    return "\r\n".join(map(_falten, z + ["END:VCALENDAR"])) + "\r\n", n


def cmd_kalender(R, args):
    text, n = kalender(R, [e for e in filtern(R, args) if e.get("status") != "abg"])
    if not n:
        return "Kein Termin mit festem Datum, keine Kalenderdatei geschrieben.\n" + fuss(R)
    try:
        with open(args.datei, "w" if args.ueberschreiben else "x", encoding="utf-8", newline="") as f:
            f.write(text)
    except FileExistsError:
        raise Fehler(f"{args.datei} gibt es schon. Mit --ueberschreiben ersetzen oder --datei angeben.") from None
    except OSError as e:
        raise Fehler(f"{args.datei} nicht geschrieben ({e})") from e
    return f"{anzahl(n, 'Eintrag', 'Einträge')} in {args.datei} geschrieben.\n" + fuss(R)


# --- Aufruf -----------------------------------------------------------------------------------------------------

class Hilfe(argparse.RawDescriptionHelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(usage, actions, groups, "Aufruf: ")


class Parser(argparse.ArgumentParser):
    def __init__(self, **kw):
        super().__init__(formatter_class=Hilfe, add_help=False, allow_abbrev=False, **kw)
        self.opt = self.add_argument_group("Optionen")
        self.opt.add_argument("-h", "--help", "--hilfe", action="help", help="diese Hilfe zeigen")

    def error(self, message):
        self.exit(2, f"Fehler: {message}\nHilfe: {self.prog} --help\n")


def tage(s):
    if not s.isdecimal() or not 0 < int(s) <= 3650:
        raise argparse.ArgumentTypeError("eine Zahl von 1 bis 3650 angeben")
    return int(s)


def stufe(s):
    if s not in STUFEN:
        raise argparse.ArgumentTypeError("möglich sind " + ", ".join(STUFEN))
    return s


BEFEHLE = {
    "termine": (cmd_termine, "alle Quellen live prüfen und kommende Termine zeigen (Standard)"),
    "vorverkauf": (cmd_vorverkauf, "angekündigte Verkaufsstarts, der nächste zuerst"),
    "neu": (cmd_neu, "Änderungen der letzten Tage"),
    "tipps": (cmd_tipps, "Presale-Tipps je Künstler"),
    "kuenstler": (cmd_kuenstler, "die festen Künstler mit Zahl der Termine"),
    "kalender": (cmd_kalender, "Termine und Verkaufsstarts als Kalenderdatei (.ics) speichern"),
    "quellen": (cmd_quellen, "Ergebnis der letzten Prüfung je Quelle, mit Grund"),
    "wache": (cmd_wache, "alle Quellen prüfen und neue Tourdaten per Push melden (für den Zeitgeber)"),
    "erinnern": (cmd_erinnern, "vor Verkaufsstarts per Push erinnern (für den Zeitgeber)"),
    "stoerung": (cmd_stoerung, "Ausfall eines Dienstes per Push melden (startet systemd selbst)"),
    "einrichten": (cmd_einrichten, "Push über Discord einrichten"),
    "push-test": (cmd_push_test, "Beispiele für Nachrichten schicken"),
    "update": (cmd_update, "neue Version einspielen (auf dem Server, mit sudo)"),
}
# Laden die Daten der Webseite selbst oder gar nicht
OHNE_DATEN = {"quellen", "wache", "erinnern", "stoerung", "einrichten", "push-test", "update"}


def baue_parser():
    p = Parser(prog="konzertradar", usage="konzertradar [Befehl] [Optionen]",
               description="Kommende Konzerte fester Künstler in Deutschland und großen Städten Europas.",
               epilog="Befehle:\n" + "\n".join(f"  {n:<11} {t}" for n, (_, t) in BEFEHLE.items())
               + "\n\nOptionen eines Befehls: konzertradar <Befehl> --help")
    p.opt.add_argument("--version", action="version", version=f"konzertradar {__version__}",
                       help="Version zeigen")
    sub = p.add_subparsers(dest="befehl", metavar="Befehl", help=argparse.SUPPRESS)
    for name, (funktion, text) in BEFEHLE.items():
        s = sub.add_parser(name, prog=f"konzertradar {name}", description=text[0].upper() + text[1:] + ".",
                           usage=f"konzertradar {name} [Optionen]")
        s.set_defaults(funktion=funktion, parser=s, kuenstler=None)
        o = s.opt.add_argument
        if name not in OHNE_DATEN | {"kuenstler"}:
            o("-k", "--kuenstler", metavar="NAME", help="nur dieser Künstler, z. B. maluma")
        if name in ("termine", "kalender"):
            o("-l", "--land", metavar="LAND", help="nur dieses Land, z. B. Deutschland")
            o("-s", "--stufe", type=stufe, metavar="STUFE",
              help="nur diese Stufe: " + "; ".join(f"{a} = {b}" for a, b in STUFEN.items()))
        if name in ("termine", "tipps"):
            o("-d", "--details", action="store_true", help="mit Hintergrund, Quellen und Links")
        if name == "termine":
            o("--gespeichert", action="store_true", help="nur der Stand der Webseite, ohne Live-Prüfung")
            o("--vorbei", action="store_true", help="vergangene statt kommender Termine")
            o("--json", action="store_true", help="als JSON ausgeben, für eigene Skripte")
        if name == "stoerung":
            o("dienst", choices=DIENSTE, metavar="DIENST", help=" oder ".join(DIENSTE))
        if name == "neu":
            o("-t", "--tage", type=tage, default=7, metavar="N", help="Zeitraum in Tagen (Standard: 7)")
        if name == "kalender":
            o("--datei", default="konzertradar.ics", metavar="PFAD", help="Zieldatei (Standard: konzertradar.ics)")
            o("--ueberschreiben", action="store_true", help="vorhandene Datei ersetzen")
        if name not in OHNE_DATEN - {"wache", "erinnern"}:
            o("--daten", metavar="ORDNER", help="Daten aus diesem Ordner statt von der Webseite")
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for strom in (sys.stdout, sys.stderr):  # Windows: Umlaute auch in Dateien und Pipes als UTF-8
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(encoding="utf-8")
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--hilfe", "--version")):
        argv.insert(0, "termine")
    parser = baue_parser()
    if not argv[0].startswith("-") and argv[0] not in BEFEHLE:
        parser.error(f"Befehl „{sauber(argv[0])}“ gibt es nicht. Möglich: {', '.join(BEFEHLE)}")
    args = parser.parse_args(argv)
    try:
        if args.befehl in OHNE_DATEN:
            text = args.funktion(args)
            if text:
                print(text)
        else:
            R = lade(args)
            for e in R.ohne_beleg:
                print(f"Warnung: Termin ohne Beleg ausgeblendet: {R.name(e['kuenstler'])}, {e.get('stadt')}",
                      file=sys.stderr)
            print(args.funktion(R, args))
        sys.stdout.flush()
    except Fehler as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:  # z. B. „konzertradar | head“
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
