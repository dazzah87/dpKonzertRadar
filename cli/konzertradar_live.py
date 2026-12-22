"""Live-Prüfung für den Konzert-Radar: ruft die Quellen ab, findet Tourdaten und schickt Push-Nachrichten.

Regeln, damit es keinen Ärger mit den Quellen gibt:
- Seiten, deren Bedingungen Programme verbieten (GESPERRT), werden nie abgerufen, auch nicht über Umwege.
- robots.txt gilt. Lehnt eine Seite ab (401, 403, 429), ist Pause. Nichts gibt sich als Browser aus.
- Jede Adresse höchstens einmal je MIN_ALTER, je Server nacheinander.
Was nicht geprüft wurde, steht mit Grund im Ergebnis. Nur Standardbibliothek, brotli ist freiwillig.
"""
import bisect
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    import brotli  # freiwillig (Debian: python3-brotli): einige Hallen wie die Uber Arena schicken nur so gepackt
except ImportError:
    brotli = None

AGENT = "konzertradar-cli"
TIMEOUT = 20
MAX_BYTES = 5_000_000
MIN_ALTER = timedelta(hours=1)
FASSUNG = 6  # erhöhen, wenn sich die Auswertung ändert: dann zählt kein altes Ergebnis mehr
PAUSE = {401: 7, 403: 7, 429: 1, 503: 1}  # Tage Pause nach dieser Antwort
SERVER_ABSTAND = 3  # Sekunden zwischen zwei Abrufen beim selben Server

_VERBOT = "Nutzungsbedingungen verbieten automatische Abfragen"
_VORSICHT = "vorsorglich nicht abgefragt, Erlaubnis nicht geklärt"
# Teil des Servernamens -> Grund. _VERBOT nur, wenn die Bedingungen gelesen wurden (Stand 22.12.2026).
GESPERRT = {
    **dict.fromkeys(("songkick", "bandsintown", "axs", "ticketmaster", "livenation", "setlist"), _VERBOT),
    **dict.fromkeys(("eventim", "eventim-light", "ticketonline", "koelnticket", "bonnticket", "seetickets", "oeticket",
                     "ticketcorner", "ticketone", "entradas", "eventbrite", "dice", "ra", "hellotickets",
                     "eventworld", "viagogo", "stubhub", "ticketswap", "twickets", "fansale"), _VORSICHT),
    **dict.fromkeys(("instagram", "facebook", "tiktok", "twitter", "x", "youtube", "threads"),
                    "ohne Anmeldung nicht lesbar"),
}
UEBERSPRINGEN = {"wiederverkauf": "Wiederverkauf, keine Quelle für neue Termine", "referenz": "außerhalb des Gebiets"}

# Gebiet: Ländercode -> Name wie auf der Seite (GEBIET in tools/check.py)
LAENDER = {
    "DE": "Deutschland", "AT": "Österreich", "CH": "Schweiz", "GB": "Großbritannien", "FR": "Frankreich",
    "IT": "Italien", "ES": "Spanien", "PT": "Portugal", "NL": "Niederlande", "BE": "Belgien", "LU": "Luxemburg",
    "DK": "Dänemark", "SE": "Schweden", "FI": "Finnland", "IE": "Irland", "PL": "Polen", "CZ": "Tschechien",
    "SK": "Slowakei", "HU": "Ungarn", "RO": "Rumänien", "BG": "Bulgarien", "GR": "Griechenland", "HR": "Kroatien",
    "SI": "Slowenien", "EE": "Estland", "LV": "Lettland", "LT": "Litauen", "MT": "Malta", "CY": "Zypern"}
_ENGLISCH = {
    "germany": "DE", "austria": "AT", "switzerland": "CH", "united kingdom": "GB", "uk": "GB", "england": "GB",
    "scotland": "GB", "wales": "GB", "great britain": "GB", "france": "FR", "italy": "IT", "spain": "ES",
    "españa": "ES", "netherlands": "NL", "the netherlands": "NL", "nederland": "NL", "belgium": "BE",
    "belgië": "BE", "luxembourg": "LU", "denmark": "DK", "sweden": "SE", "finland": "FI", "ireland": "IE",
    "poland": "PL", "czech republic": "CZ", "czechia": "CZ", "slovakia": "SK", "hungary": "HU", "romania": "RO",
    "bulgaria": "BG", "greece": "GR", "croatia": "HR", "slovenia": "SI", "estonia": "EE", "latvia": "LV",
    "lithuania": "LT", "cyprus": "CY"}
MONATE = {"jan": 1, "gen": 1, "ene": 1, "feb": 2, "fév": 2, "mar": 3, "mär": 3, "mrz": 3, "maa": 3, "mrt": 3, "apr": 4,
          "avr": 4, "abr": 4, "mai": 5, "may": 5, "mei": 5, "mag": 5, "jun": 6, "giu": 6, "juin": 6, "jul": 7,
          "lug": 7, "juil": 7, "aug": 8, "ago": 8, "aoû": 8, "sep": 9, "set": 9, "okt": 10, "oct": 10, "ott": 10,
          "nov": 11, "dez": 12, "dec": 12, "déc": 12, "dic": 12}
# Datum ohne Jahr: nur ganze Monatsnamen und übliche Kürzel, sonst würde aus „12 Marktplatz“ der 12. März.
# Ohne das italienische „set“ (DJ Set 22:00); Monat zuerst nur auf Englisch, „Juli 27“ meint oft das Jahr
MONATSWORT = """jan januar january januari janvier janv enero ene gennaio gen feb februar february februari février
févr febrero febbraio mär mrz märz mar march mars marzo maart mrt apr april avril avr abril abr aprile mai may mei mayo
maggio mag jun juni june juin junio giugno giu jul juli july juillet juil julio luglio lug aug august augustus août
agosto ago sep sept september septembre septiembre settembre okt oktober oct october octobre octubre ottobre ott
nov november novembre noviembre dez dezember dec december décembre déc diciembre dicembre dic""".split()
MONATSWORT_EN = """jan january feb february mar march apr april may jun june jul july aug august sep sept september
oct october nov november dec december""".split()
WOCHENTAGE = {w: i for i, L in enumerate((
    "mo montag mon monday", "di dienstag tue tues tuesday", "mi mittwoch wed wednesday", "do donnerstag thu thur thurs "
    "thursday", "fr freitag fri friday", "sa samstag sat saturday", "so sonntag sun sunday")) for w in L.split()}
VORBEI = timedelta(days=90)  # so lange gilt ein Datum ohne Jahr als vergangen, danach als das im nächsten Jahr


@dataclass
class Fund:
    """Ein gefundenes Tourdatum. `sicher` ist False, wenn es nur aus dem Seitentext gelesen wurde."""
    kuenstler: str
    datum: str
    stadt: str
    land: str
    halle: str
    quelle: str
    url: str
    bis: str = ""
    sicher: bool = True
    info: str = ""
    geschaetzt: bool = False  # das Jahr stand nicht auf der Seite

    def schluessel(self):
        """Künstler und Tag: ein Konzert meldet sich nur einmal, egal wie viele Quellen es nennen."""
        d = date.fromisoformat(self.datum)
        n = min((date.fromisoformat(self.bis) - d).days, 31) if self.bis else 0
        return [f"{self.kuenstler}|{d + timedelta(days=i)}" for i in range(max(n, 0) + 1)]


# --- Seiten auswerten -------------------------------------------------------------------------------------------

def norm(s):
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def sauber(s):
    """Text fremder Seiten auf eine kurze Zeile ohne Steuerzeichen bringen."""
    s = "".join(c if unicodedata.category(c) not in ("Cc", "Cf") else " " for c in str(s or ""))
    return " ".join(s.split())[:120]


def saubere_url(url, ersatz):
    """Adresse einer fremden Seite: Steuerzeichen, Leerzeichen und <> kodiert, sonst `ersatz`.

    Sie landet im Terminal und in Discord und darf dort weder etwas steuern noch aus dem Link ausbrechen.
    """
    url = quote(url, safe="!#$%&'()*+,/:;=?@[]~", errors="replace") if isinstance(url, str) else ""
    return url if url.startswith("https://") and len(url) <= 500 else ersatz


def muster(name):
    """Regex für den Namen als ganzes Wort im normalisierten Text, auch „A.R. Rahman“ oder „AR Rahman“."""
    return re.compile(r"(?<!\w)" + r"[\s.-]*".join(map(re.escape, re.split(r"[\s.]+", norm(name)))) + r"(?!\w)")


def nennt(name, text):
    return muster(name).search(text) is not None


LEER = {"area", "base", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Seite(HTMLParser):
    """Sichtbarer Text, JSON-LD, Skripte und Links.

    Merkt sich die Verschachtelung, um Name und Datum eines Eintrags zuzuordnen."""

    def __init__(self):
        super().__init__()
        self.ld, self._stumm, self._ld = [], 0, False
        self.links, self.skripte, self._skript = [], [], False
        self._stuecke, self._anfang, self._laenge = [], [], 0
        self._tiefe, self._flachste, self._grenzen = 0, 0, []  # _grenzen: flachste Ebene seit dem Stück davor

    def text(self):
        """Der ganze Text, normalisiert."""
        return " ".join(self._stuecke)

    def naehe(self, a, b):
        """Ebene des kleinsten Elements mit beiden Textstellen: je höher, desto eher gehören sie zusammen."""
        i, j = sorted(bisect.bisect(self._anfang, x) - 1 for x in (a, b))
        return min(self._grenzen[i + 1:j + 1], default=float("inf"))

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag, attrs):
        if tag == "br":  # trennt schwächer als ein eigenes Element
            self._flachste = min(self._flachste, self._tiefe - 0.5)
        elif tag not in LEER:
            self._tiefe += 1
        if tag == "a":
            self.links.append(dict(attrs).get("href") or "")
        if tag in ("script", "style", "noscript"):
            self._stumm += 1
            self._skript = tag == "script"
            self._ld = tag == "script" and norm(dict(attrs).get("type")) == "application/ld+json"
            if self._ld:
                self.ld.append("")

    def handle_endtag(self, tag):
        if tag != "br" and tag not in LEER:
            self._tiefe = max(self._tiefe - 1, 0)
            self._flachste = min(self._flachste, self._tiefe)
        if tag in ("script", "style", "noscript") and self._stumm:
            self._stumm -= 1
            self._ld = self._skript = False

    def handle_data(self, data):
        if self._ld:
            self.ld[-1] += data
        elif self._skript:
            self.skripte.append(data)
        elif not self._stumm and norm(data):
            self._stuecke.append(norm(data))
            self._anfang.append(self._laenge)
            self._laenge += len(self._stuecke[-1]) + 1
            self._grenzen.append(self._flachste)
            self._flachste = self._tiefe


def _liste(x):
    return x if isinstance(x, list) else [] if x is None else [x]


def _events(x):
    """Alle schema.org-Veranstaltungen in beliebig verschachteltem JSON-LD."""
    stapel = [x]
    while stapel:
        x = stapel.pop()
        if isinstance(x, list):
            stapel.extend(x)
        elif isinstance(x, dict):
            if any(isinstance(t, str) and (t.endswith("Event") or t == "Festival") for t in _liste(x.get("@type"))):
                yield x
            stapel.extend(v for v in x.values() if isinstance(v, (dict, list)))


def _name(x):
    return x.get("name") if isinstance(x, dict) else x


def _tag(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def land_name(wert):
    """Deutscher Ländername; None, wenn das Land bekannt ist, aber nicht zum Gebiet gehört; "" wenn unbekannt."""
    w = sauber(_name(wert))
    if not w:
        return ""
    return LAENDER.get(w.upper()) or LAENDER.get(_ENGLISCH.get(norm(w), "")) or (w if w in LAENDER.values() else None)


def _ld(roh):
    try:
        return list(_events(json.loads(roh, strict=False)))
    except (ValueError, RecursionError):
        return []


def termine_ld(roh, heute):
    return sum((_tag(e.get("endDate")) or _tag(e.get("startDate")) or date.min) >= heute for e in _ld(roh))


def funde_ld(bloecke, namen, quelle, heute):
    raus = []
    for roh in bloecke:
        for e in _ld(roh):
            d, bis = _tag(e.get("startDate")), _tag(e.get("endDate"))
            if not d or (bis or d) < heute or "Cancelled" in str(e.get("eventStatus")):
                continue
            ort = next((o for o in _liste(e.get("location")) if isinstance(o, dict)), {})
            adr = next((a for a in _liste(ort.get("address")) if isinstance(a, dict)), {})
            land = land_name(adr.get("addressCountry"))
            if land is None:
                continue
            wer = norm(" | ".join(str(_name(p) or "") for p in [e, *_liste(e.get("performer"))]))
            try:
                url = urljoin(quelle["url"], e["url"]) if isinstance(e.get("url"), str) else ""
            except ValueError:  # z. B. „https://[“
                url = ""
            for k, name in namen.items():
                if nennt(name, wer):
                    raus.append(Fund(
                        k, d.isoformat(), sauber(adr.get("addressLocality")) or quelle["stadt"],
                        land or quelle["land"], sauber(ort.get("name")), quelle["name"],
                        saubere_url(url, quelle["url"]),
                        # Ende nach Mitternacht ist kein zweiter Abend
                        bis.isoformat() if bis and (bis - d).days > 1 else ""))
    return raus


_VORNE = r"(?<!\d)(?<!\d[:.])(?<![£€$])(?<!strasse des )(?<!str\. des )"  # weder Uhrzeit, Preis noch Adresse
_DATUM = re.compile(
    r"(?P<iso>20\d\d-\d\d-\d\d)|(?<!\d)(?P<t>\d{1,2})[./]\s?(?P<m>\d{1,2})[./](?P<j>\s?20\d\d|\d\d(?!\d|[:.]\d))"
    rf"|{_VORNE}(?P<t2>\d{{1,2}})\.?\s*(?:de\s+)?(?P<m2>[^\W\d_]{{3,10}})\.?,?\s+(?:de\s+)?"
    r"(?P<j2>20\d\d|['’]\d\d(?!\d))"
    r"|(?P<m3>[^\W\d_]{3,10})\.?\s+(?P<t3>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<j3>20\d\d)"
    r"|(?<!\d)(?P<t4>\d{1,2})\.\s?(?P<m4>\d{1,2})\.(?:(?!\d)|(?=\d{1,2}:\d\d))"
    # „7 March 13, 2028“: die 7 gehört nicht zum Datum
    rf"|{_VORNE}(?P<t5>\d{{1,2}})\.?\s*(?:de\s+)?(?P<m5>{'|'.join(MONATSWORT)})(?!\w)"
    r"(?!\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+20\d\d)"
    rf"|(?<!\w)(?P<m6>{'|'.join(MONATSWORT_EN)})\.?\s+(?P<t6>\d{{1,2}})(?!\d|[:.]\d)")
_WOCHENTAG = re.compile(r"([^\W\d_]+)\.?,?\s*$")


def _monat(wort):
    return int(wort) if wort.isdecimal() else MONATE.get(wort[:4]) or MONATE[wort[:3]]


def _mit_jahr(tag, monat, wochentag, heute):
    """Das wahrscheinlichste Datum zu einer Angabe ohne Jahr. Hallen lassen alte Termine oft noch stehen.

    Ein passender Wochentag entscheidet. Sonst ist es vergangen, wenn es höchstens VORBEI her ist, sonst das nächste."""
    tage = []
    for jahr in range(heute.year - 1, heute.year + 3):
        try:
            tage.append(date(jahr, monat, tag))
        except ValueError:  # 29. Februar, oder kein Datum
            pass
    for d in tage:
        if d.weekday() == wochentag and d.year <= heute.year + 1:
            return d
    return next((d for d in tage if d >= heute - VORBEI), None)


def daten_im_text(text, heute):
    """(Anfang, Ende, Datum, Jahr stand da) für jedes Datum im normalisierten Text."""
    raus = []
    for m in _DATUM.finditer(text):
        g = m.groupdict()
        try:
            if g["iso"]:
                raus.append((*m.span(), date.fromisoformat(g["iso"]), True))
                continue
            n = next(n for n in ("", "2", "3", "4", "5", "6") if g["t" + n])
            monat, tag, jahr = _monat(g["m" + n]), int(g["t" + n]), g.get("j" + n)
            if jahr:
                d = date(2000 + int(jahr[-2:]), monat, tag)
            else:
                w = _WOCHENTAG.search(text[max(m.start() - 20, 0):m.start()])
                d = _mit_jahr(tag, monat, w and WOCHENTAGE.get(w[1]), heute)
        except (ValueError, KeyError):
            continue
        if d:
            raus.append((*m.span(), d, bool(jahr)))
    return raus


def funde_text(seite, text, alle, namen, quelle, heute):
    """Künstlername im Programm einer Halle oder eines Portals: (Funde mit nahem Datum, Namen ohne Datum).

    `text` ist seite.text(), `alle` sind die Daten daraus. Im Umkreis von 120 Zeichen zählt das Datum aus demselben
    Eintrag der Seite; stehen dort mehrere, geht eines mit Jahr vor, dann das nächste."""
    funde, hinweise, anfaenge = [], [], [x[0] for x in alle]
    for k, name in namen.items():
        stellen = [m.span() for m in muster(name).finditer(text)]
        if not stellen:
            continue
        tage = {}
        for von, bis in stellen:
            nah = [(-seite.naehe(a, von), not jahr, abstand, d) for a, e, d, jahr
                   in alle[bisect.bisect_left(anfaenge, von - 200):bisect.bisect(anfaenge, bis + 120)]
                   if (abstand := max(a - bis, von - e)) <= 120]
            if nah:
                _, geschaetzt, _, d = min(nah)
                if heute <= d <= heute + timedelta(days=1100):
                    tage[d] = tage.get(d, True) and geschaetzt
        funde += [Fund(k, d.isoformat(), quelle["stadt"], quelle["land"], quelle["name"] if quelle["halle"] else "",
                       quelle["name"], quelle["url"], sicher=False, geschaetzt=geschaetzt,
                       info="aus dem Seitentext gelesen, Jahr geschätzt, bitte prüfen" if geschaetzt else "")
                  for d, geschaetzt in sorted(tage.items())]
        if not tage:
            hinweise.append(k)
    return funde, hinweise


# Programme, die erst der Browser anzeigt: Datensätze in Skripten und Adressen wie „/event/name-17-03-2027“
_BEGINN = re.compile(r'[{}]|"(?!\w*sale)(?:start\w*|event_?date\w*)"\s*:\s*"(20\d\d-\d\d-\d\d[^"]{0,30})"', re.I)
_TITEL = re.compile(r'"(?:\w*title|\w*name)"\s*:\s*"', re.I)
_ABGESAGT = re.compile(r'"(?:is_?)?cancell?ed"\s*:\s*true', re.I)
_IM_LINK = re.compile(r".*-(?:(\d{1,2})-(\d{1,2})-(20\d\d)|(20\d\d)-(\d\d)-(\d\d))(?!\d)")


def _tag_hier(s):
    """Datum aus einem Zeitstempel in deutscher Zeit: 23:00 UTC ist hier schon der nächste Tag."""
    try:
        d = datetime.fromisoformat(re.sub(r"\.\d+", "", s).replace("Z", "+00:00"))
        return (d.astimezone(ZoneInfo("Europe/Berlin")) if d.tzinfo else d).date()
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return _tag(s)


def eintraege_versteckt(seite, adresse):
    """(Datum, normalisierter Text) je Veranstaltung. Name und Datum müssen im selben Datensatz oder Link stehen."""
    raus, stapel = [], []
    code = "\n".join(seite.skripte).replace("\\", "")
    for m in _BEGINN.finditer(code):
        if m[0] == "{":
            stapel.append([m.start(), None])
        elif m[0] != "}":
            if stapel:
                stapel[-1][1] = stapel[-1][1] or _tag_hier(m[1])
        elif stapel:
            von, d = stapel.pop()
            satz = code[von:m.end()] if d and m.end() - von <= 20_000 else ""
            if _TITEL.search(satz):
                if not _ABGESAGT.search(satz):
                    raus.append((d, norm(satz)))
            elif satz and stapel:  # {"title": …, "date": {"start": …}}: das Datum gehört zum Datensatz darüber
                stapel[-1][1] = stapel[-1][1] or d
    for link in seite.links:
        try:
            ziel = urlsplit(urljoin(adresse, link))
        except ValueError:
            continue
        if ziel.netloc != urlsplit(adresse).netloc:  # eine andere Halle
            continue
        stueck = norm(ziel.path.rstrip("/").rsplit("/", 1)[-1])
        if m := _IM_LINK.match(stueck):
            t, mon, j, j2, mon2, t2 = m.groups()
            if d := _tag(f"{j or j2}-{mon or mon2:0>2}-{t or t2:0>2}"):
                raus.append((d, stueck))
    return raus


def funde_versteckt(eintraege, namen, quelle, heute):
    return [Fund(k, d.isoformat(), quelle["stadt"], quelle["land"], quelle["name"] if quelle["halle"] else "",
                 quelle["name"], quelle["url"], sicher=False)
            for k, name in namen.items()
            for d in sorted({d for d, text in eintraege if nennt(name, text)})
            if heute <= d <= heute + timedelta(days=1100)]


def auswerten(html, namen, quelle, heute):
    """(Funde, Namen ohne Datum, Zahl erkannter kommender Termine beliebiger Künstler).

    Die Zahl ist ein Anhaltspunkt, ob das Programm eine Halle oder ein Portal lesen kann: Veranstaltungen aus JSON-LD
    oder verschiedene Tage im Text, in Skripten und Links, der größte Wert.
    Bei Artikeln zählt nur JSON-LD, dort ist 0 normal."""
    s = _Seite()
    if html.lstrip()[:1] == '"':  # HTML als JSON-Text, so laden manche Hallen ihre Liste nach
        html = json.loads(html)
    if html.lstrip()[:1] in ("{", "["):  # reines JSON
        s.skripte.append(html)
    else:
        s.feed(html)
    funde = funde_ld(s.ld, namen, quelle, heute)
    hinweise, gesehen = [], sum(termine_ld(b, heute) for b in s.ld)
    if quelle["portal"]:  # Artikel über einen Künstler nennen ihn immer, dort zählt nur das strukturierte Datum
        rest = {k: n for k, n in namen.items() if k not in {f.kuenstler for f in funde}}
        text = s.text()
        alle = daten_im_text(text, heute)
        mehr, hinweise = funde_text(s, text, alle, rest, quelle, heute)
        funde += mehr
        versteckt = eintraege_versteckt(s, quelle["url"])
        mehr = funde_versteckt(versteckt, {k: n for k, n in rest.items() if k not in {f.kuenstler for f in mehr}},
                               quelle, heute)
        funde += mehr
        hinweise = [k for k in hinweise if k not in {f.kuenstler for f in mehr}]
        tage = {d for _, _, d, _ in alle}, {d for d, _ in versteckt}
        gesehen = max(gesehen, *(sum(d > heute for d in t) for t in tage))
    return funde, hinweise, gesehen


# --- Abrufen ----------------------------------------------------------------------------------------------------

class NichtErlaubt(Exception):
    """Diese Adresse darf oder soll nicht abgerufen werden; der Text ist der Grund."""


class _KeineWeiterleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_oeffner = urllib.request.build_opener(_KeineWeiterleitung)


def entpacken(inhalt, art):
    """Manche Server schicken gepackt, auch wenn niemand danach fragt. Höchstens MAX_BYTES auspacken."""
    if art in ("", "identity"):
        return inhalt
    if art == "br" and not brotli:
        raise OSError("Seite kommt nur mit Brotli gepackt, dafür fehlt das Paket python3-brotli")
    if art not in ("gzip", "x-gzip", "br"):
        raise OSError(f"Seite kommt in unbekannter Kompression ({art[:20]})")
    try:
        if art == "br":
            d, raus = brotli.Decompressor(), bytearray()
            for i in range(0, len(inhalt), 256):  # kleine Stücke, damit eine Packbombe früh auffällt
                raus += d.process(inhalt[i:i + 256])
                if len(raus) > MAX_BYTES:
                    break
            return bytes(raus[:MAX_BYTES])
        return zlib.decompressobj(31).decompress(inhalt, MAX_BYTES)
    except (zlib.error, brotli.error if brotli else zlib.error) as e:
        raise OSError("Seite nicht entpackbar") from e


def http(url, kopf=None):
    """Ein GET ohne Weiterleitung: (Code, Kopfzeilen, Inhalt)."""
    kopf = {"User-Agent": AGENT, "Accept-Encoding": "gzip, br" if brotli else "gzip", **(kopf or {})}
    anfrage = urllib.request.Request(url, headers=kopf)
    try:
        with _oeffner.open(anfrage, timeout=TIMEOUT) as r:
            return r.status, r.headers, entpacken(r.read(MAX_BYTES), norm(r.headers.get("Content-Encoding")))
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers, b""


def sperrgrund(url):
    teile = (urlsplit(url).hostname or "").split(".")[:-1]
    return next((GESPERRT[t] for t in teile if t in GESPERRT), "")


def robots(url, cache):
    """Regeln aus robots.txt; wirft NichtErlaubt, wenn sie den Abruf verbieten oder nicht lesbar sind."""
    s = urlsplit(url)
    if s.netloc not in cache:
        rp = RobotFileParser()
        ziel = f"https://{s.netloc}/robots.txt"
        for _ in range(4):
            code, kopf, inhalt = http(ziel)
            if code not in (301, 302, 303, 307, 308) or not kopf.get("Location"):
                break
            ziel = urljoin(ziel, kopf["Location"])
            if not ziel.startswith("https://") or sperrgrund(ziel):
                raise NichtErlaubt("robots.txt leitet auf eine fremde Seite")
        if code == 200:
            rp.parse(inhalt.decode("utf-8", "replace").splitlines())
        elif code in (401, 403) or not 400 <= code < 500 or code == 429:
            raise NichtErlaubt(f"robots.txt nicht lesbar (HTTP {code})")
        else:
            rp.parse([])  # keine robots.txt: alles erlaubt
        cache[s.netloc] = rp
    rp = cache[s.netloc]
    if not rp.can_fetch(AGENT, url):
        raise NichtErlaubt("robots.txt verbietet den Abruf")
    warten = rp.crawl_delay(AGENT) or SERVER_ABSTAND
    if warten > 60:
        raise NichtErlaubt("robots.txt verlangt sehr lange Pausen")
    return warten


def abrufen(url, cache, kopf):
    """Seite holen, jede Weiterleitung neu prüfen: (Code, Kopfzeilen, Inhalt, Wartezeit)."""
    for _ in range(5):
        if not url.startswith("https://"):
            raise NichtErlaubt("leitet auf eine unverschlüsselte Seite")
        if sperrgrund(url):
            raise NichtErlaubt(f"leitet weiter: {sperrgrund(url)}")
        warten = robots(url, cache)
        code, k, inhalt = http(url, kopf)
        if code in (301, 302, 303, 307, 308) and k.get("Location"):
            url = urljoin(url, k["Location"])
            continue
        return code, k, inhalt, warten
    raise NichtErlaubt("zu viele Weiterleitungen")


def quellenliste(R, portale):
    """Alle Quellen der Künstler und alle Portale, jede Adresse einmal."""
    raus = {}
    for k, x in R.kuenstler.items():
        for q in x.get("quellen") or []:
            grund = "nicht mehr erreichbar oder leitet weiter" if q.get("link") is False else ""
            raus.setdefault(q.get("url"), {"name": f"{R.name(k)}: {q.get('name')}", "url": q.get("url"), "stadt": "",
                                           "land": "", "halle": False, "portal": False, "grund": grund})
    for kat in portale.get("portale") or []:
        for e in kat.get("eintraege") or []:
            raus[e.get("url")] = {"name": e.get("name") or "?", "url": e.get("url"), "daten": e.get("daten"),
                                  "stadt": e.get("stadt") or "", "land": e.get("land") or "", "halle": kat.get("art") == "halle", "portal": True,
                                  "grund": UEBERSPRINGEN.get(kat.get("art"), "")}
    for url, q in raus.items():
        q["grund"] = sperrgrund(url or "") or q["grund"]
    return [q for url, q in raus.items() if isinstance(url, str) and url.startswith("https://")]


def _pruefe_server(quellen, namen, alt, jetzt, schlafen=time.sleep):
    """Alle Quellen eines Servers nacheinander: {url: Eintrag für den Zwischenspeicher}."""
    raus, cache, warten = {}, {}, 0
    for q in quellen:
        a = alt.get(q["url"]) or {}
        gleich = a.get("kuenstler") == sorted(namen) and a.get("fassung") == FASSUNG
        if a.get("pause_bis", "") > jetzt.isoformat() or (
                gleich and a.get("ok") and jetzt - datetime.fromisoformat(a["zeit"]) < MIN_ALTER):
            raus[q["url"]] = a
            continue
        schlafen(warten)
        n = {"zeit": jetzt.isoformat(), "kuenstler": sorted(namen), "ok": False, "text": "", "funde": [],
             "hinweise": [], "termine": 0, "fassung": FASSUNG}
        # Nichts verändert? Dann schickt der Server keine Seite, das spart beiden Seiten Last
        kopf = {}
        if gleich and "inhalt_ok" in a:
            kopf = {h: a[f] for h, f in (("If-None-Match", "etag"), ("If-Modified-Since", "geaendert")) if a.get(f)}
        try:
            code, k, inhalt, warten = abrufen(q.get("daten") or q["url"], cache, kopf)
            if code == 304:
                n = {**a, "zeit": n["zeit"], "ok": True}
            elif code == 200:
                art = k.get_content_charset() or "utf-8"
                try:
                    html = inhalt.decode(art, "replace")
                except LookupError:
                    html = inhalt.decode("utf-8", "replace")
                funde, hinweise, gesehen = auswerten(html, namen, q, jetzt.date())
                n.update(ok=True, inhalt_ok=True, funde=[asdict(f) for f in funde], hinweise=hinweise, termine=gesehen,
                         etag=k.get("ETag") or "", geaendert=k.get("Last-Modified") or "")
            else:
                n["text"] = f"Seite antwortet mit HTTP {code}"
                if code in PAUSE:
                    n["pause_bis"] = (jetzt + timedelta(days=PAUSE[code])).isoformat()
                    n["text"] += f", Pause {PAUSE[code]} Tag{'e' if PAUSE[code] > 1 else ''}"
        except NichtErlaubt as e:
            n["text"] = str(e)
        except Exception as e:  # eine kaputte Seite darf die übrigen nicht aufhalten; der Grund steht im Ergebnis
            n["text"] = f"nicht erreichbar ({sauber(getattr(e, 'reason', None) or e) or type(e).__name__})"
        raus[q["url"]] = n
    return raus


def pruefe(quellen, namen, alt, jetzt, melde=lambda fertig, alle: None):
    """Alle erlaubten Quellen abrufen, verschiedene Server gleichzeitig. Gibt den neuen Zwischenspeicher zurück."""
    server = {}
    for q in quellen:
        if not q["grund"]:
            server.setdefault(urlsplit(q["url"]).hostname, []).append(q)
    raus = {}
    with ThreadPoolExecutor(8) as pool:
        for teil in pool.map(lambda qs: _pruefe_server(qs, namen, alt, jetzt), server.values()):
            raus.update(teil)
            melde(len(raus), sum(map(len, server.values())))
    return raus


def ticketmaster(namen, schluessel, jetzt, schlafen=time.sleep):
    """Offizielle Ticketmaster-Schnittstelle (Discovery API) mit eigenem kostenlosen Schlüssel."""
    raus = []
    for k, name in namen.items():
        frage = urlencode({"apikey": schluessel, "keyword": name, "size": 200, "locale": "*", "sort": "date,asc"})
        code, _, inhalt = http("https://app.ticketmaster.com/discovery/v2/events.json?" + frage)
        if code != 200:  # Adresse nie ausgeben, sie enthält den Schlüssel
            raise OSError("Schlüssel ungültig" if code == 401 else f"HTTP {code}")
        for e in (json.loads(inhalt).get("_embedded") or {}).get("events") or []:
            em, dates = e.get("_embedded") or {}, e.get("dates") or {}
            d = _tag((dates.get("start") or {}).get("localDate"))
            ort = (em.get("venues") or [{}])[0]
            land = LAENDER.get((ort.get("country") or {}).get("countryCode"))
            if (d and d >= jetzt.date() and land and (dates.get("status") or {}).get("code") != "canceled"
                    and any(norm(a.get("name")) == norm(name) for a in em.get("attractions") or [])):
                raus.append(Fund(k, d.isoformat(), sauber((ort.get("city") or {}).get("name")), land,
                                 sauber(ort.get("name")), "Ticketmaster",
                                 saubere_url(e.get("url"), "https://www.ticketmaster.de/")))
        schlafen(0.5)  # erlaubt sind 5 Anfragen je Sekunde
    return raus


# --- Push über Discord ------------------------------------------------------------------------------------------

WEBHOOK = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+\Z")


def push(webhook, titel, text, url=""):
    """Nachricht an einen Discord-Webhook schicken. Wirft OSError, wenn sie nicht angekommen ist."""
    def roh(s):  # Texte fremder Seiten dürfen in Discord nichts formatieren oder verlinken
        return re.sub(r"([\\*_~`|<>\[\]()#])", r"\\\1", s)
    ende = f"\n<{url}>" if url else ""
    inhalt = f"**{roh(titel)}**\n{roh(text)}"[:2000 - len(ende)] + ende  # Discord erlaubt 2000 Zeichen
    d = {"content": inhalt, "allowed_mentions": {"parse": []}}
    anfrage = urllib.request.Request(webhook, json.dumps(d).encode(),
                                     {"Content-Type": "application/json", "User-Agent": AGENT}, method="POST")
    with _oeffner.open(anfrage, timeout=TIMEOUT) as r:
        r.read(MAX_BYTES)


def utc_jetzt():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
