"""Live-Prüfung für den Konzert-Radar: ruft die Quellen ab, findet Tourdaten und schickt Push-Nachrichten.

Regeln, damit es keinen Ärger mit den Quellen gibt:
- Seiten, deren Bedingungen Programme verbieten (GESPERRT), werden nie abgerufen, auch nicht über Umwege.
- robots.txt gilt. Lehnt ein Server ab (401, 403, 429), ist dort Pause. Nichts gibt sich als Browser aus.
- Jede Adresse höchstens einmal je MIN_ALTER, auch nach einem Fehler. Je Server nacheinander.
Was nicht geprüft wurde, steht mit Grund im Ergebnis. Nur Standardbibliothek, brotli ist freiwillig.
"""
import bisect
import contextlib
import functools
import hashlib
import io
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from http import client as http_client
from http.client import HTTPException, IncompleteRead
from pathlib import Path
from urllib.parse import quote, unquote, urldefrag, urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    import brotli  # freiwillig (Debian: python3-brotli): einige Hallen wie die Uber Arena schicken nur so gepackt
except ImportError:
    brotli = None

AGENT = "konzertradar-cli"
TIMEOUT = 20  # Sekunden ohne ein einziges Datenpaket
GESAMT = 60  # Sekunden für eine Antwort samt Kopfzeilen, sonst hielte ein tröpfelnder Server den ganzen Lauf auf
MAX_BYTES = 5_000_000
MIN_ALTER = timedelta(hours=1)
# Prüfsumme dieser Datei: Nach jeder Änderung an der Auswertung zählt kein gespeichertes Ergebnis mehr, von selbst
FASSUNG = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
PAUSE = {401: 7, 403: 7, 429: 1, 503: 1}  # Tage Pause nach dieser Antwort
SERVER_ABSTAND = 3  # Sekunden zwischen zwei Abrufen beim selben Server
TM_FRIST = 3 * 60  # Sekunden für Ticketmaster danach, eigene Zeit, damit langsame Hallen sie nicht aufbrauchen
FRIST = 20 * 60  # Sekunden für alle Quellen zusammen; der Dienst bricht nach 30 Minuten ab und verlöre dann alles
LANGSAM = 60  # ab so vielen Sekunden nennt das Protokoll den Server
GLEICHZEITIG = 32  # so viele Server auf einmal; jeder einzelne bekommt trotzdem nur einen Abruf nach dem anderen
NEU_LESEN = timedelta(days=7)  # so oft auch unveränderte Seiten ganz lesen, sonst gälten vergangene Termine weiter
MAX_SEITEN = 40  # so viele Seiten eines Programms, das sich auf mehrere verteilt
LEERE_SEITEN = 2  # nach so vielen Seiten ohne einen Termin in Folge ist Schluss

_VERBOT = "Nutzungsbedingungen verbieten automatische Abfragen"
_VORSICHT = "vorsorglich nicht abgefragt, Erlaubnis nicht geklärt"
# Teil des Servernamens -> Grund. _VERBOT nur, wenn die Bedingungen gelesen wurden (Stand 22.12.2026).
GESPERRT = {
    **dict.fromkeys(("songkick", "bandsintown", "axs", "ticketmaster", "livenation", "setlist",
                     "lollapaloozade", "i-ticketz"), _VERBOT),
    **dict.fromkeys(("eventim", "eventim-light", "ticketonline", "koelnticket", "bonnticket", "seetickets", "oeticket",
                     "ticketcorner", "ticketone", "entradas", "eventbrite", "dice", "ra", "hellotickets",
                     "eventworld", "viagogo", "stubhub", "ticketswap", "twickets", "fansale",
                     "royalarena", "unipolforum", "veltins-arena"), _VORSICHT),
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
# Ländernamen in den Sprachen der Tourseiten, dazu die aus _ENGLISCH und LAENDER
_LAENDERWORT = {
    **_ENGLISCH, **{v.casefold(): k for k, v in LAENDER.items()}, "alemania": "DE", "germania": "DE", "allemagne": "DE",
    "suiza": "CH", "suisse": "CH", "svizzera": "CH", "francia": "FR", "italia": "IT", "italie": "IT",
    "spagna": "ES", "espagne": "ES", "reino unido": "GB", "inglaterra": "GB", "royaume-uni": "GB", "regno unito": "GB",
    "países bajos": "NL", "holanda": "NL", "pays-bas": "NL", "bélgica": "BE", "belgica": "BE", "belgique": "BE",
    "belgio": "BE", "polonia": "PL", "pologne": "PL", "hungria": "HU", "hungría": "HU", "hongrie": "HU",
    "dinamarca": "DK", "suecia": "SE", "irlanda": "IE", "irlande": "IE", "república checa": "CZ", "rumania": "RO",
    "grecia": "GR", "croacia": "HR", "finlandia": "FI", "luxemburgo": "LU", "autriche": "AT"}
# Große Städte im Gebiet: Name wie auf der Seite, Land, andere Schreibweisen (ohne Akzente, siehe _glatt)
_STAEDTE = """Berlin DE berlino|Hamburg DE hamburgo|München DE munich,muenchen,monaco di baviera|Köln DE cologne,koeln,colonia
Frankfurt DE frankfurt am main,frankfurt/main,francfort|Stuttgart DE|Düsseldorf DE duesseldorf|Leipzig DE
Dortmund DE|Essen DE|Bremen DE|Dresden DE|Hannover DE hanover|Nürnberg DE nuremberg,nuernberg|Duisburg DE|Bochum DE
Bielefeld DE|Bonn DE|Münster DE|Mannheim DE|Karlsruhe DE|Augsburg DE|Wiesbaden DE|Oberhausen DE|Kiel DE|Rostock DE
Freiburg DE|Mainz DE|Erfurt DE|Saarbrücken DE|Göttingen DE|Heidelberg DE|Würzburg DE|Ulm DE|Regensburg DE
Gelsenkirchen DE|Magdeburg DE|Osnabrück DE|Braunschweig DE|Kassel DE|Aachen DE|Ludwigsburg DE|Chemnitz DE
Wien AT vienna,viena,vienne|Graz AT|Linz AT|Salzburg AT|Innsbruck AT
Zürich CH zurich,zurigo|Genf CH geneva,geneve,ginebra|Basel CH|Bern CH|Lausanne CH
London GB londres,londra|Manchester GB|Birmingham GB|Glasgow GB|Leeds GB|Liverpool GB|Edinburgh GB|Bristol GB
Nottingham GB|Newcastle GB|Sheffield GB|Cardiff GB|Belfast GB
Paris FR parigi|Lyon FR|Marseille FR marsella|Toulouse FR|Bordeaux FR|Lille FR|Nizza FR nice|Nantes FR|Straßburg FR strasbourg
Mailand IT milan,milano|Rom IT rome,roma|Turin IT torino|Bologna IT|Florenz IT florence,firenze|Neapel IT naples,napoli|Verona IT
Madrid ES|Barcelona ES|Valencia ES|Sevilla ES seville|Málaga ES|Bilbao ES|Zaragoza ES|Murcia ES|Alicante ES|Granada ES
Lissabon PT lisbon,lisboa|Porto PT oporto|Braga PT
Amsterdam NL|Rotterdam NL|Utrecht NL|Eindhoven NL|Den Haag NL the hague|Groningen NL
Brüssel BE brussels,bruxelles,brussel,bruselas|Antwerpen BE antwerp,anvers,amberes|Gent BE ghent|Luxemburg LU luxembourg
Kopenhagen DK copenhagen,kobenhavn,copenhague|Aarhus DK|Stockholm SE|Göteborg SE gothenburg|Malmö SE
Helsinki FI|Dublin IE|Warschau PL warsaw,warszawa,varsovia|Krakau PL krakow,cracow,cracovia|Danzig PL gdansk
Breslau PL wroclaw|Lodz PL|Prag CZ prague,praha,praga|Brünn CZ brno|Bratislava SK|Budapest HU
Bukarest RO bucharest,bucuresti|Sofia BG|Athen GR athens,atenas|Thessaloniki GR|Zagreb HR|Ljubljana SI
Tallinn EE|Riga LV|Vilnius LT|Valletta MT"""
MONATE = {"jan": 1, "gen": 1, "ene": 1, "feb": 2, "fév": 2, "mar": 3, "mär": 3, "mrz": 3, "maa": 3, "mrt": 3, "apr": 4,
          "avr": 4, "abr": 4, "mai": 5, "may": 5, "mei": 5, "mag": 5, "jun": 6, "giu": 6, "juin": 6, "jul": 7,
          "lug": 7, "juil": 7, "aug": 8, "ago": 8, "aoû": 8, "sep": 9, "set": 9, "okt": 10, "oct": 10, "ott": 10,
          "nov": 11, "dez": 12, "dec": 12, "déc": 12, "dic": 12}
# Sprachen, deren Monate nicht an den ersten drei Buchstaben zu erkennen sind („března“ und „märz“, „června“ und
# „července“): Monat -> ganze Wörter. Kürzel nur, wenn sie kein anderes Wort sind
MONATE_GANZ = {w: i for i, L in enumerate((
    "jänner jän január janeiro gener stycznia ledna", "feber február fevereiro fev febrer lutego února",
    "március março març marts marca března", "április kwietnia dubna", "május maj maio maig maja května",
    "június junho juny czerwca června", "július julho juliol lipca července", "augusztus augusti agost sierpnia srpna",
    "szeptember setembro setembre września září", "október outubro października paź října",
    "novembro novembre listopada listopadu", "dezembro desembre grudnia prosince"), 1) for w in L.split()}
MONATE_HU = """január február március április május június július augusztus szeptember október november
december""".split()
# Datum ohne Jahr: nur ganze Monatsnamen und übliche Kürzel, sonst würde aus „12 Marktplatz“ der 12. März.
# Ohne das italienische „set“ (DJ Set 22:00); Monat zuerst nur auf Englisch, „Juli 27“ meint oft das Jahr
MONATSWORT = """jan januar january januari janvier janv enero ene gennaio gen feb februar february februari février
févr febrero febbraio mär mrz märz mar march mars marzo maart mrt apr april avril avr abril abr aprile mai may mei mayo
maggio mag jun juni june juin junio giugno giu jul juli july juillet juil julio luglio lug aug august augustus août
agosto ago sep sept september septembre septiembre settembre okt oktober oct october octobre octubre ottobre ott
nov november novembre noviembre dez dezember dec december décembre déc diciembre dicembre dic""".split() + sorted(MONATE_GANZ)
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
    festival: bool = False  # datum bis bis ist das ganze Festival, der Tag des Auftritts ist offen
    gelesen: str = ""  # Adresse, unter der es stand, wenn das nicht `url` ist (nachgeladene Liste, spätere Seite)
    feier: bool = False  # Party oder Tribute mit der Musik des Künstlers: nur anzeigen, nicht melden

    def schluessel(self):
        """Künstler und Tag: ein Konzert meldet sich nur einmal, egal wie viele Quellen es nennen."""
        d = date.fromisoformat(self.datum)
        n = min((date.fromisoformat(self.bis) - d).days, 31) if self.bis else 0
        return [f"{self.kuenstler}|{d + timedelta(days=i)}" for i in range(max(n, 0) + 1)]


# --- Orte erkennen ----------------------------------------------------------------------------------------------

def _glatt(s):
    """Ohne Akzente, aber gleich lang, damit Stellen im Text gültig bleiben: „zürich“ -> „zurich“, „ł“ -> „l“."""
    return "".join({"ł": "l", "ø": "o"}.get(c) or unicodedata.normalize("NFD", c)[0] for c in s)


def _staedte():
    raus = {}
    for z in re.split(r"[|\n]", _STAEDTE):
        name, land, andere = re.fullmatch(r"(.+?) ([A-Z]{2})(?: (.+))?", z).groups()
        for wort in (name.casefold(), *(andere or "").split(",")):
            if wort:
                raus[_glatt(wort)] = name, LAENDER[land]
    return raus


STAEDTE = _staedte()


def _wort(woerter):
    return "|".join(re.escape(w) for w in sorted(woerter, key=len, reverse=True))


_ORT = re.compile(rf"(?<![\w-])(?P<s>{_wort(STAEDTE)})(?![\w-])")
_LAND_WORT = {_glatt(w): LAENDER[k] for w, k in _LAENDERWORT.items()}
_LAND = re.compile(rf"\s*[,(–-]?\s*(?P<l>{_wort(_LAND_WORT)})(?!\w)")
# „Birmingham, AL“, „Valencia, Venezuela“, „Paris, Texas“ liegen nicht im Gebiet. „Köln, DE“ schon
_ANDERSWO = re.compile(
    # Kürzel der Bundesstaaten und Länder. Ohne „la“, „in“, „ab“ (Paris, La Défense Arena) und
    # ohne die, die auch ein Land im Gebiet bedeuten (SK, MT). „co“ nicht vor „Co-op Live“
    r"\s*[,(–-]\s*(?:(?:a[klrz]|ca|co(?!-)|ct|dc|fl|ga|hi|i[adl]|k[sy]|m[adeinos]|n[cdehjmvy]|o[hkr]|pa|ri|s[cd]|t[nx]|ut"
    r"|v[at]|w[aivy]|on|qc|bc|mb|ns|nb|us|mx|br|ve|pe|ec|au(?! )|nz|za)(?!\w)"
    r"|usa|u\.s|united states|estados unidos|eeuu|ee\.? ?uu|canada|ontario|kanada|mexico|mexiko|venezuela|colombia"
    r"|kolumbien|chile|argentin|peru|ecuador|brasil|brazil|costa rica|nicaragua|honduras|panama|texas|ohio|new (?:york|jersey|hampshire|mexico|south)|connecticut"
    r"|illinois|kentucky|tennessee|alabama|maryland|georgia|australia|india|kosovo|marruecos|morocco)")


def orte_im_text(text):
    """[(Anfang, Ende, Stadt, Land)] der großen Städte im Gebiet. Gleichnamige Orte in Amerika zählen nicht."""
    text = _glatt(text)
    return [(*m.span(), *STAEDTE[m["s"]]) for m in _ORT.finditer(text) if not _ANDERSWO.match(text, m.end())]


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


_AUCH = {"ä": "ae", "ö": "oe", "ü": "ue", "ø": "oe", "æ": "ae", "å": "aa"}  # „Die Ärzte“ -> „DIE AERZTE“


def _buchstabe(c):
    """Regex für ein Zeichen des Namens. Viele Hallen lassen Akzente weg: „Rosalía“ steht dort als „ROSALIA“."""
    formen = dict.fromkeys((c, _glatt(c), _AUCH.get(c, c)))
    return "(?:" + "|".join(map(re.escape, formen)) + ")" if len(formen) > 1 else re.escape(c)


def schreibweisen(name):
    """Ein Künstler heißt in `namen` so, wie er heißt, oder hat dort mehrere Schreibweisen (Tupel)."""
    return (name,) if isinstance(name, str) else tuple(name)


@functools.lru_cache(maxsize=None)
def muster(name):
    """Regex für den Namen als ganzes Wort im normalisierten Text, auch „A.R. Rahman“ oder „AR Rahman“."""
    formen = (r"[\s.-]*".join("".join(map(_buchstabe, teil)) for teil in re.split(r"[\s.-]+", norm(s)))
              for s in schreibweisen(name))
    return re.compile(rf"(?<!\w)(?:{'|'.join(formen)})(?!\w)")


# „Abba, bekannt durch ’Titel’ (feat. X)“ ist kein Konzert von X, „Abba (feat. X)“ schon
_IM_TITEL = re.compile(r"['’‘\"”“»] \((?:feat|ft)\.? [^()]{0,60}\Z")
# Beginnt das Textstück mit dem Titel, heißt die Veranstaltung so: „„Latin Summer“ (feat. X)“
_TITEL_VORN = re.compile(r"[\W\d_]*['’‘\"„“”«»][^()]{1,60}['’‘\"”“»] \((?:feat|ft)\.? [^()]{0,60}")


def auftritte(name, text, stueck=lambda a: (0, 0)):
    """[(Anfang, Ende)] jeder Nennung des Namens, die ein Konzert sein kann."""
    return [m.span() for m in muster(name).finditer(text)
            if not _IM_TITEL.search(text, max(m.start() - 80, 0), m.start())
            or _TITEL_VORN.fullmatch(text, stueck(m.start())[0], m.start())]


def nennt(name, text):
    return bool(auftritte(name, text))


LEER = {"area", "base", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_NACHLADEN = re.compile(r"load-?more|nachlad")  # Klasse eines Knopfs „mehr laden“, der auch als Link geht


class _Seite(HTMLParser):
    """Sichtbarer Text, JSON-LD, Skripte und Links.

    Merkt sich die Verschachtelung, um Name und Datum eines Eintrags zuzuordnen."""

    def __init__(self, tage_lesen=False):
        super().__init__()
        self._tage_lesen = tage_lesen  # „data-date“ als Text behandeln, siehe lies_seite
        self.weiter_im_kopf = ""  # rel="next" aus einem <link>, das kein Besucher sieht
        self.ld, self._stumm, self._ld = [], 0, False
        self.links, self.skripte, self._skript = [], [], False
        self.weiter = ""  # Adresse der nächsten Seite, wenn das Programm sich auf mehrere verteilt
        self.seitenzahl = 0  # aus „data-max_pages“, wenn die Seite nur sagt, wie viele es gibt
        self._stuecke, self._anfang, self._laenge = [], [], 0
        self._tiefe, self._flachste, self._grenzen = 0, 0, []  # _grenzen: flachste Ebene seit dem Stück davor

    def text(self):
        """Der ganze Text, normalisiert."""
        return " ".join(self._stuecke)

    def naehe(self, a, b):
        """Ebene des kleinsten Elements mit beiden Textstellen: je höher, desto eher gehören sie zusammen."""
        i, j = sorted(bisect.bisect(self._anfang, x) - 1 for x in (a, b))
        return min(self._grenzen[i + 1:j + 1], default=float("inf"))

    def stueck(self, a):
        """(Anfang, Ende) des Textstücks an dieser Stelle. Ein Schildchen „Party“ hinter dem Namen ist ein eigenes."""
        i = bisect.bisect(self._anfang, a) - 1
        return self._anfang[i], self._anfang[i] + len(self._stuecke[i])

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "link"):
            self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag, attrs):
        if tag == "br":  # trennt schwächer als ein eigenes Element
            self._flachste = min(self._flachste, self._tiefe - 0.5)
        elif tag not in LEER:
            self._tiefe += 1
        a = dict(attrs)
        if tag == "a":
            self.links.append(a.get("href") or "")
        ziel = a.get("href") or ""
        if norm(ziel).startswith("javascript:"):  # ein Knopf, keine Adresse
            ziel = ""
        if tag in ("a", "link") and "next" in norm(a.get("rel")).split():
            self.weiter = self.weiter or ziel
            if tag == "link":
                self.weiter_im_kopf = self.weiter_im_kopf or ziel
        elif tag == "a" and ziel[:1] != "#" and _NACHLADEN.search(norm(a.get("class"))):
            self.weiter = self.weiter or ziel
        if re.fullmatch(r"[0-9]{1,3}", a.get("data-max_pages") or ""):
            self.seitenzahl = int(a["data-max_pages"])
        naechste = a.get("data-next-page") or ""
        self.weiter = self.weiter or ("" if naechste.isdecimal() else naechste)  # „2“ ist keine Adresse
        if self._tage_lesen and re.match(r"20\d\d-\d\d-\d\d(?!\d)", a.get("data-date") or ""):
            if d := _tag_hier(a["data-date"]):
                self.handle_data(f"{d.day}.{d.month}.{d.year}")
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


# Feiern mit der Musik eines Künstlers heißen oft wie er: „Bad Bunny Party“, „Tribute to Kendrick Lamar“
_FEIER = re.compile(r"(?:party|parties|partys|tribute|tributo|hommage|homenaje|covers?|coverband|night|nacht|karaoke"
                    r"|candlelight|aftershow)\b")
_FEIER_VOR = re.compile(r"(?<!\w)(?:tribute|tributo|hommage|homenaje)(?: \w+){0,2}:? \Z")
_FEIER_NACH = re.compile(rf"(?:['’]s)?[ –|-]{{1,3}}{_FEIER.pattern}")
VIELLEICHT = "vielleicht nur eine Party oder ein Tribute, bitte prüfen"
# Eindeutig ist nur, was den Künstler direkt nennt. „Maluma + Aftershowparty“, „Maluma: Party Tour“ und „Maluma Night 2“
# können Konzerte sein und werden weiter gemeldet, ebenso alles, wo kurz danach „Tour“ steht. In „Maluma Night 8. Juli“
# ist die 8 aber der Tag und keine Nummer („Maluma Night 2 May 8“ schon)
_TAG_DANACH = (rf"(?:\s?[./]\s?(?:0?[1-9]|1[0-2])(?:[./]|\b)|\.?\s*(?:de )?(?:{'|'.join(MONATSWORT)})\b"
               r"(?!\.? \d{1,2}(?![\d:])))")
_NUR_FEIER_NACH = re.compile(rf"(?:['’]s)?[ -](?:(?:tribute|tributo|homenaje|hommage)(?! (?:to|a|al|an|à|für|for)\b)"
                             rf"|(?:party(?!tour)\w*|parties|night|nacht)(?!.{{0,40}}\btour\b| #?\d\b(?!{_TAG_DANACH})"
                             r"| i{1,3}\b)"
                             r"|songs(?!.{0,40}\btour\b)|coverband|karaoke|candlelight)\b")
_NUR_FEIER_VOR = re.compile(r"(?<!\w)(?:(?:tribute|tributo|homenaje|hommage) (?:to|a|al|an|à|für|for)|a night about"
                            r"|candlelight:?)(?: (?:the|best|music|musik|música|songs|of|von|de)){0,4}:? \Z")
_MUSIK_VON = re.compile(r"(?<!\w)(?:songs?|hits?|musik|music|música|sounds?)(?: \w+){0,2} (?:von|of|de|by) \Z")
NUR_FEIER, UNKLAR, NUR_MUSIK, KONZERT = range(4)


def nennung(text, von, bis, stueck=None):
    """Was eine Nennung des Künstlers an dieser Stelle bedeutet. Eindeutig ist nur, was im selben Textstück steht."""
    anfang, ende = stueck or (0, len(text))
    if _NUR_FEIER_NACH.match(text, bis, ende) or _NUR_FEIER_VOR.search(text, max(von - 80, anfang), von):
        return NUR_FEIER
    if _FEIER_NACH.match(text, bis) or _FEIER_VOR.search(text, max(von - 40, 0), von):
        return UNKLAR
    return NUR_MUSIK if _MUSIK_VON.search(text, max(von - 60, 0), von) else KONZERT


def urteil(arten):
    """Gesamturteil über alle Nennungen eines Abends: Eine, die nach Konzert klingt, genügt.

    „Die Hits von Maluma“ in der Beschreibung macht aus einer Party kein Konzert, ohne Party zählt es wie bisher."""
    arten = set(arten)
    if NUR_MUSIK in arten:
        arten = arten - {NUR_MUSIK} or {KONZERT}
    return max(arten, default=KONZERT)


def _tag_ld(s):
    """Tag am Ort. Nur eine Angabe in UTC wird umgerechnet: 22:00 UTC ist im Sommer hier Mitternacht."""
    return _tag_hier(s) if re.search(r"(?:Z|\+00:?00)\Z", str(s or "")) else _tag(s)


def funde_ld(bloecke, namen, quelle, heute):
    """(Funde, Schlüssel verworfener Termine): Absagen und Orte außerhalb dürfen nicht über den Text zurückkommen."""
    raus, verworfen = [], set()
    for roh in bloecke:
        for e in _ld(roh):
            d, bis = _tag_ld(e.get("startDate")), _tag_ld(e.get("endDate"))
            if not d or (bis or d) < heute:
                continue
            ort = next((o for o in _liste(e.get("location")) if isinstance(o, dict)), {})
            adr = next((a for a in _liste(ort.get("address")) if isinstance(a, dict)), {})
            land = land_name(adr.get("addressCountry"))
            weg = land is None or "Cancelled" in str(e.get("eventStatus"))
            wer = norm(" | ".join(str(_name(p) or "") for p in [e, *_liste(e.get("performer"))]))
            try:
                url = urljoin(quelle["url"], e["url"]) if isinstance(e.get("url"), str) else ""
            except ValueError:  # z. B. „https://[“
                url = ""
            for k, name in namen.items():
                if nennt(name, wer):
                    # Jeden Namen für sich ansehen: Steht der Künstler selbst auf der Bühne, bleibt es ein Konzert
                    teile = [norm(_name(p)) for p in [e, *_liste(e.get("performer"))]]
                    nur_feier = urteil(nennung(t, *x) for t in teile for x in auftritte(name, t)) == NUR_FEIER
                    feier = nur_feier or _FEIER.search(teile[0])
                    f = Fund(
                        k, d.isoformat(), sauber(adr.get("addressLocality")) or quelle["stadt"],
                        land or quelle["land"], sauber(ort.get("name")), quelle["name"],
                        saubere_url(url, quelle["url"]),
                        # Ende nach Mitternacht ist kein zweiter Abend
                        bis.isoformat() if bis and (bis - d).days > 1 else "", sicher=not feier,
                        info=VIELLEICHT if feier else "", feier=nur_feier)
                    if weg:
                        verworfen.update(f.schluessel())
                    else:
                        raus.append(f)
    return raus, verworfen - {s for f in raus for s in f.schluessel()}


_VORNE = r"(?<!\d)(?<!\d[:.])(?<![£€$])(?<!strasse des )(?<!str\. des )"  # weder Uhrzeit, Preis noch Adresse
_NTER = r"(?:\.|(?:st|nd|rd|th|er|o)(?!\w))?"  # „12.“, „12th“, „1er“, „1º“ (wird zu „1o“)
_VON = r"(?:(?:del?|of)\s+|d['’])?"  # „12 de junio del 2027“, „12th of June“, „12 d’abril“
_DATUM = re.compile(
    r"(?P<iso>20\d\d-\d\d-\d\d|(?<![\d/])20\d\d/\d\d/\d\d(?![\d/]))"
    # „2027. 03. 09.“ (Ungarn): sonst würde daraus der 3. September. Der Abstand muss gleich sein, denn in
    # „Herbst 2027. 12.06. Maluma“ gehört das Jahr zur Überschrift
    r"|(?<!\d)(?P<j7>20\d\d)\.(?P<leer>\s?)(?P<m7>0?[1-9]|1[0-2])\.(?P=leer)(?P<t7>0?[1-9]|[12]\d|3[01])(?!\d)"
    r"|(?<!\d)(?P<t>\d{1,2})[./]\s?(?P<m>\d{1,2})[./](?P<j>\s?20\d\d|\d\d(?!\d|[:.]\d))"
    r"|(?<![\d-])(?P<t8>\d{1,2})-(?P<m8>\d{1,2})-(?P<j8>20\d\d)(?![\d-])"
    # „2027. március 12.“ (Ungarn)
    rf"|(?<!\d)(?P<j9>20\d\d)\.?\s(?P<m9>{'|'.join(MONATE_HU)})\s(?P<t9>\d{{1,2}})(?![\d:]|\.\d)"
    rf"|{_VORNE}(?P<t2>\d{{1,2}}){_NTER}\s*{_VON}(?P<m2>[^\W\d_]{{3,12}})\.?,?\s+{_VON}"
    r"(?P<j2>20\d\d|['’]\d\d(?!\d))"
    r"|(?P<m3>[^\W\d_]{3,12})\.?\s+(?P<t3>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<j3>20\d\d)"
    r"|(?<!\d)(?P<t4>\d{1,2})\.\s?(?P<m4>\d{1,2})\.(?:(?!\d)|(?=\d{1,2}:\d\d))"
    # „7 March 13, 2028“: die 7 gehört nicht zum Datum
    rf"|{_VORNE}(?P<t5>\d{{1,2}}){_NTER}\s*{_VON}(?P<m5>{'|'.join(MONATSWORT)})(?!\w)"
    r"(?!\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+20\d\d)"
    rf"|(?<!\w)(?P<m6>{'|'.join(MONATSWORT_EN)})\.?\s+(?P<t6>\d{{1,2}})(?!\d|[:.]\d)(?:(?:st|nd|rd|th)(?!\w))?")
_WOCHENTAG = re.compile(r"([^\W\d_]+)\.?,?\s*$")


# „7. und 8. Juli 2027“, „del 26 al 28 de ene.“, „14 - 15 May“: Monat und Jahr stehen nur am letzten Tag.
# Ohne Wort dazwischen nur wenige Tage, sonst würde aus „Saal 2 - 14. Mai“ der 2. Mai
_WTAG = rf"(?:(?:{'|'.join(WOCHENTAGE)})\.?,?\s+)?"
_DAVOR = re.compile(rf"(?<![\d:.,/£€$])(?P<t>\d{{1,2}}){_NTER}\s*(?P<w>-|–|/|&|\+|,|(?<=[\s.])(?:bis|und|to|and|al|y|e|au|et|t/m|en)"
                    rf"(?=\s))\s*{_WTAG}\Z")
# „July 7 - 8, 2027“: nur auf Englisch steht der Monat vorn
_DANACH = re.compile(rf"\s*(?P<w>-|–|&|\+|to\s|and\s)\s*(?P<t>\d{{1,2}})(?:st|nd|rd|th)?(?![\d:.]|\+(?!\s?\d{{1,2}}(?![\d:.]))|\s*(?:[ap]\.?m|uhr|h|years?|yrs?|jahren?)\b"
                     rf"|\s+(?:{'|'.join(MONATSWORT)})\b)(?:,?\s+(?P<j>20\d\d)(?!\d))?")
# „Halle 4 - 8. Juli“: Die 4 ist die Nummer der Halle. „Halle 7. - 8. Juli“ mit Punkt bleibt ein Tag,
# ebenso „Columbia Theater 4 - 6. Juli“ und „Max-Schmeling-Halle 4 - 6. Juli“. „Theater 11“ heißt eine Halle in Zürich
_RAUM = re.compile(r"(?<![\w-])(?:(?:halle|saal|sala|studio|raum|room|bühne|stage) \d+|theater 11)\Z")
_BIS = ("-", "–", "bis", "to", "al", "au", "t/m")


def _tage_davor(text, anfang, grenze, d):
    """(Stelle, [Tage]) vor dem Datum d, die sich Monat und Jahr mit ihm teilen."""
    tage, erster = [], d
    while m := _DAVOR.search(text, max(anfang - 25, grenze), anfang):
        t, wort = int(m["t"]), m["w"]
        if wort == "," and not tage:  # „Halle 7, 8. Juli“ ist keine Aufzählung, „7, 8 y 9 de julio“ schon
            break
        if wort in ("-", "–") and text[m.end("t")] != "." and _RAUM.search(text, max(m.start() - 12, 0), m.end("t")):
            break
        if not 0 < t < erster.day or (erster.day - t > 4 and (wort == "en" or not wort.isalpha())) or erster.day - t > 14:
            break
        neu = erster.replace(day=t)
        tage += _dazwischen(neu, erster, wort)
        erster, anfang = neu, m.start()
    return anfang, sorted(tage)


def _tage_danach(text, pos, d):
    """Weitere Tage nach „July 7“: „- 8“, „+ 8 + 9, 2027“, im Format von daten_im_text. Ein Jahr am Ende gilt für alle."""
    teile, tag, jahr, raus = [], d.day, False, []
    while m := _DANACH.match(text, pos):
        t, wort = int(m["t"]), m["w"].strip()
        # Nach dem ersten nur noch Aufzählungen naher Tage, in „July 7 - 8 - 20 Euro“ ist die 20 keiner
        if not 0 < t - tag <= (4 if teile else 14) or (teile and wort in _BIS):
            break
        teile.append((pos, m.end(), t, wort))
        pos, tag = m.end(), t
        if m["j"]:
            try:
                d, jahr = d.replace(year=int(m["j"])), True
            except ValueError:  # 29. Februar
                return []
            break
    for von, bis, t, wort in teile:
        try:
            neu = d.replace(day=t)
        except ValueError:  # 31. Juni
            break
        raus += [(von, von, x, jahr) for x in _dazwischen(d, neu, wort)[1:]] + [(von, bis, neu, jahr)]
        d = neu
    return raus


def _dazwischen(von, bis, wort):
    """Die Tage ab `von`, ohne `bis`. Lange Zeiträume sind selten Konzerte an jedem Abend, dort zählt nur der erste."""
    n = (bis - von).days
    return [von + timedelta(days=i) for i in range(n if wort in _BIS and n <= 4 else 1)]


# „Januar 2027“ als Überschrift, darunter nur „Freitag 08“: zählt nur, wenn der Wochentag zu Monat und Jahr passt
_RUBRIK = re.compile(rf"(?<![\d.])(?<!\d )(?P<m>{'|'.join(MONATSWORT)}) (?P<j>20\d\d)(?!\d)"
                     rf"|(?<!\w)(?P<w>{'|'.join(WOCHENTAGE)})[.,]? (?P<t>\d{{1,2}})\.?(?![\w.:/-]|\s*(?:uhr|h)\b)")


def _daten_unter_monat(text):
    raus, monat = [], None
    for m in _RUBRIK.finditer(text):
        if m["m"]:
            monat = int(m["j"]), _monat(m["m"])
        elif monat:
            with contextlib.suppress(ValueError):
                d = date(*monat, int(m["t"]))
                if d.weekday() == WOCHENTAGE[m["w"]]:
                    raus.append((*m.span(), d, True))
    return raus


def _monat(wort):
    return int(wort) if wort.isdecimal() else MONATE_GANZ.get(wort) or MONATE.get(wort[:4]) or MONATE[wort[:3]]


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


def _im_naechsten_jahr(d, davor, heute):
    """Liegt `d` ohne Jahr kurz zurück, ist es am Ende eines Jahresprogramms das nächste: „20 Nov …, 19 Dez Maluma“."""
    if not davor or not heute - VORBEI <= d < heute <= davor:
        return d
    spaeter = _tag(f"{d.year + 1}-{d:%m-%d}")
    return spaeter if spaeter and timedelta(0) <= spaeter - davor <= VORBEI else d


def daten_im_text(text, heute):
    """(Anfang, Ende, Datum, Jahr stand da) für jedes Datum im normalisierten Text."""
    raus = []
    rubriken = [(m.end(), int(m["j"]), _monat(m["m"])) for m in _RUBRIK.finditer(text) if m["m"]]
    for m in _DATUM.finditer(text):
        g = m.groupdict()
        try:
            if g["iso"]:
                raus.append((*m.span(), date.fromisoformat(g["iso"].replace("/", "-")), True))
                continue
            n = next(n for n in ("", "2", "3", "4", "5", "6", "7", "8", "9") if g["t" + n])
            monat, tag, jahr = _monat(g["m" + n]), int(g["t" + n]), g.get("j" + n)
            if jahr:
                d = date(2000 + int(jahr[-2:]), monat, tag)
            else:
                i = bisect.bisect(rubriken, (m.start(),)) - 1
                w = _WOCHENTAG.search(text[max(m.start() - 20, 0):m.start()])
                w = w and WOCHENTAGE.get(w[1])
                if i >= 0 and rubriken[i][2] == monat:  # „Dezember 2027“ als Überschrift, darunter „19 Dez.“
                    jahr = rubriken[i][1]
                    d = date(jahr, monat, tag)
                else:
                    d = _mit_jahr(tag, monat, w, heute)
                    if d and w is None:
                        d = _im_naechsten_jahr(d, raus[-1][2] if raus else None, heute)
        except (ValueError, KeyError):
            continue
        if not d:
            continue
        a, b = m.span()
        if g["m6"] or g["m3"]:
            if g["m6"] and (folge := _tage_danach(text, b, d)):
                jahr = folge[-1][3]
                raus += [(a, b, d.replace(year=folge[-1][2].year), jahr), *folge]
                continue
        elif not g["iso"]:
            stelle, davor = _tage_davor(text, a, raus[-1][1] if raus else 0, d)
            raus += [(stelle, stelle, x, bool(jahr)) for x in davor]
        raus.append((a, b, d, bool(jahr)))
    if unter_monat := _daten_unter_monat(text):
        anfaenge = [x[0] for x in raus]
        for x in unter_monat:  # ein volles Datum an derselben Stelle geht vor
            i = bisect.bisect(anfaenge, x[1])
            if not i or max(e for _, e, *_ in raus[max(i - 3, 0):i]) <= x[0]:
                raus.append(x)
        raus.sort()
    return raus


# Zwischen zwei Daten desselben Künstlers: „12.07.2027 20:00 Uhr + Di 13.07.2027“
_DAZWISCHEN = re.compile(rf"(?:[\s\d:.,;+&/|()–—-]|\b(?:{'|'.join(WOCHENTAGE)}|uhr|h|und|and|y|e|et|en|bis|to|al|au|t/m)\b)*")


def _reihe(seite, text, alle, i, naehe):
    """Das Datum alle[i] und alle, die im selben Eintrag direkt davor oder danach stehen: {Tag: Jahr geschätzt}."""
    raus = {alle[i][2]: not alle[i][3]}
    for schritt in (-1, 1):
        j = i
        while 0 <= j + schritt < len(alle):
            links, rechts = sorted((alle[j], alle[j + schritt]))
            if (rechts[0] - links[1] > 30 or not _DAZWISCHEN.fullmatch(text, links[1], rechts[0])
                    or seite.naehe(links[0], rechts[0]) < naehe):
                break
            j += schritt
            d, jahr = alle[j][2:]
            if not jahr and alle[i][3]:  # „12.07. und 13.07.2027“: das Jahr gilt für beide
                nah = [x for n in (-1, 0, 1) if (x := _tag(f"{alle[i][2].year + n}-{d:%m-%d}"))]
                d, jahr = min(nah, key=lambda x: abs(x - alle[i][2]), default=d), True
            raus[d] = raus.get(d, True) and not jahr
    return raus


_ABSAGE = re.compile(r"(?<!nicht )(?<!not )(?<!\w)(?:abgesagt|entfällt|cancell?ed|cancelado|cancelada|annulé|annulée"
                     r"|annullato|geannuleerd|afgelast)(?!\w)")


def _abgesagt(seite, text, alle, anfaenge, von, bis, tage):
    """Steht im Umkreis von 60 Zeichen eine Absage, die zu diesem Eintrag gehört?

    Ist ein Datum eines anderen Eintrags ihr ebenso nah, bleibt es offen: lieber einmal zu viel melden."""
    for m in _ABSAGE.finditer(text, max(von - 60, 0), bis + 60):
        # Nur Daten in der Nähe ansehen (keines ist 100 Zeichen lang), sonst dauert eine lange Seite ewig
        nah = alle[bisect.bisect_left(anfaenge, m.start() - 300):bisect.bisect(anfaenge, m.end() + 200)]
        fremd = (seite.naehe(m.start(), a) for a, b, d, _ in nah
                 if d not in tage and max(a - m.end(), m.start() - b) <= 200)
        if seite.naehe(m.start(), von) > max(fremd, default=float("-inf")):
            return True
    return False


_FUELLWORT = re.compile(rf"(?:[\W\d_]|\b(?:{'|'.join(WOCHENTAGE)}|uhr|h|in|en|at|à)\b)*")
_LAND_DANACH = re.compile(rf"(?P<s>[^\W\d_][^\d,;:|?!()]{{1,30}}), ?(?P<l>{_wort(_LAND_WORT)})(?!\w)")


def _ort_der_zeile(glatt, von, bis):
    """(Stadt, Land) am Anfang einer Zeile der Tourliste, sonst None: „12 julio 2027 madrid, españa movistar arena“.

    Nur direkt hinter dem Datum, sonst würde aus „santiago, chile santander arena“ ein Konzert in Santander."""
    von = _FUELLWORT.match(glatt, von, bis).end()
    if (m := _ORT.match(glatt, von, bis)) and not _ANDERSWO.match(glatt, m.end()):
        return STAEDTE[m["s"]]
    if m := _LAND_DANACH.match(glatt, von, bis):  # kleinere Stadt, das Land steht dabei
        return m["s"].title(), _LAND_WORT[m["l"]]
    return None


def funde_tour(seite, text, alle, k, quelle, heute):
    """Alle Konzerte im Gebiet aus der Tourliste auf der eigenen Seite eines Künstlers: (Funde, Zahl der Termine).

    Der Name steht dort nicht in jeder Zeile, deshalb zählt jede Zeile mit Datum (mit Jahr) und Ort dahinter."""
    funde, kommend, glatt, anfaenge = {}, set(), _glatt(text), [x[0] for x in alle]
    for i, (a, b, d, jahr) in enumerate(alle):
        if not jahr:
            continue
        # „12.07. + 13.07.2027“: Das Jahr gilt für beide
        tage = [x for x in _reihe(seite, text, alle, i, float("-inf")) if heute <= x <= heute + timedelta(days=1100)]
        kommend.update(tage)
        j = i  # „12.07. + 13.07.2027 Madrid“: Der Ort steht hinter dem letzten Tag der Reihe
        while (j + 1 < len(alle) and alle[j + 1][0] - alle[j][1] <= 30
               and _DAZWISCHEN.fullmatch(text, alle[j][1], max(alle[j + 1][0], alle[j][1]))):
            j += 1
        ende = alle[j + 1][0] if j + 1 < len(alle) else len(text)
        ort = _ort_der_zeile(glatt, alle[j][1], min(ende, alle[j][1] + 120))
        if ort and tage and not _abgesagt(seite, text, alle, anfaenge, a, b, {d, *tage}):
            for t in tage:
                funde.setdefault((t, ort[0]), Fund(k, t.isoformat(), *ort, "", quelle["name"], quelle["url"],
                                                   sicher=False, info="aus der Tourliste gelesen, bitte prüfen"))
    return [funde[s] for s in sorted(funde)], len(kommend)


def _ort_zum_datum(seite, alle, i, von, orte):
    """(Stadt, Land) aus demselben Eintrag wie Name und Datum alle[i], für Veranstalter mit Konzerten in vielen Städten.

    Nur bis zum Datum davor und danach. Ist keine Stadt klar am nächsten, bleibt der Ort offen."""
    links = max((x[1] for x in alle[max(i - 5, 0):i] if x[1] <= alle[i][0] and x[2] != alle[i][2]), default=0)
    rechts = min((x[0] for x in alle[i + 1:i + 6] if x[2] != alle[i][2]), default=float("inf"))
    anfang = min(von, alle[i][0])
    # Ist die Stadt nicht näher als ein fremdes Datum, steht sie in dessen Zeile. In Text ohne Gliederung gilt das nicht
    fremd = max((seite.naehe(x[0], anfang) for x in alle[max(i - 5, 0):i + 6] if x[2] != alle[i][2]), default=-1)
    if seite.naehe(von, alle[i][0]) <= fremd:
        fremd = -1
    nah = [(-seite.naehe(a, anfang), max(a - alle[i][1], alle[i][0] - b), stadt, land)
           for a, b, stadt, land in orte[bisect.bisect(orte, (links,)):bisect.bisect(orte, (min(rechts, von + 400),))]
           if max(a - alle[i][1], alle[i][0] - b) <= 150 and seite.naehe(a, anfang) > fremd]
    beste = {x[2:] for x in nah if x[0] == min(nah)[0]}
    return beste.pop() if len(beste) == 1 else ("", "")


def funde_text(seite, text, alle, namen, quelle, heute):
    """Künstlername im Programm einer Halle oder eines Portals: (Funde mit nahem Datum, Namen ohne Datum, Schlüssel
    abgesagter Termine).

    `text` ist seite.text(), `alle` sind die Daten daraus. Im Umkreis von 120 Zeichen zählt das Datum aus demselben
    Eintrag der Seite; stehen dort mehrere, geht eines mit Jahr vor, dann das nächste. Folgen darauf direkt weitere
    Daten („12.07. + 13.07.“), zählen sie mit. Partys und Tributes sind nur dann eindeutig, wenn Name und „Party“ im
    selben Textstück stehen."""
    funde, hinweise, abgesagt, anfaenge = [], [], set(), [x[0] for x in alle]
    orte = [] if quelle["stadt"] else orte_im_text(text)
    for k, name in namen.items():
        stellen = auftritte(name, text, seite.stueck)
        if not stellen:
            continue
        tage, weg, arten, wo = {}, set(), {}, {}
        for von, bis in stellen:
            art = nennung(text, von, bis, seite.stueck(von))
            nah = [(-seite.naehe(alle[i][0], von), not alle[i][3], abstand, alle[i][2], i)
                   for i in range(bisect.bisect_left(anfaenge, von - 200), bisect.bisect(anfaenge, bis + 120))
                   if (abstand := max(alle[i][0] - bis, von - alle[i][1])) <= 120]
            if nah:
                naehe, *_, i = min(nah)
                reihe = _reihe(seite, text, alle, i, -naehe)
                if _abgesagt(seite, text, alle, anfaenge, min(von, alle[i][0]), max(bis, alle[i][1]), reihe):
                    weg.update(reihe)
                    continue
                for d, geschaetzt in reihe.items():
                    if heute <= d <= heute + timedelta(days=1100):
                        tage[d] = tage.get(d, True) and geschaetzt
                        arten.setdefault(d, []).append(art)
                        if orte and not wo.get(d, ("",))[0]:
                            wo[d] = _ort_zum_datum(seite, alle, i, von, orte)
        funde += [Fund(k, d.isoformat(), *wo.get(d, (quelle["stadt"], quelle["land"])), quelle["name"] if quelle["halle"] else "",
                       quelle["name"], quelle["url"], sicher=False, geschaetzt=geschaetzt,
                       info=VIELLEICHT if urteil(arten[d]) < KONZERT else
                       "aus dem Seitentext gelesen, Jahr geschätzt, bitte prüfen" if geschaetzt else "",
                       feier=urteil(arten[d]) == NUR_FEIER)
                  for d, geschaetzt in sorted(tage.items())]
        if not tage:
            hinweise.append(k)
        abgesagt.update(f"{k}|{d}" for d in weg - set(tage))
    return funde, hinweise, abgesagt


# Programme, die erst der Browser anzeigt: Datensätze in Skripten und Adressen wie „/event/name-17-03-2027“
_BEGINN = re.compile(r'[{}]|"(?!\w*sale)(?:start\w*|event_?date\w*)"\s*:\s*"(20\d\d-\d\d-\d\d[^"]{0,30})"', re.I)
_TITEL = re.compile(r'"(?:\w*title|\w*name)"\s*:\s*"', re.I)
_ABGESAGT = re.compile(r'"(?:is_?)?cancell?ed"\s*:\s*true'
                       r'|"(?:event_?)?status"\s*:\s*"(?:[^"]{0,40}[/_ -])?(?:event)?(?:cancell?ed|abgesagt)"', re.I)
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


_TITEL_TEXT = re.compile(r'"(?:\w*title|\w*name)"\s*:\s*"([^"]*)"')


def funde_versteckt(eintraege, namen, quelle, heute):
    funde = []
    for k, name in namen.items():
        arten = {}
        for d, text in eintraege:
            if heute <= d <= heute + timedelta(days=1100) and nennt(name, text):
                # Nennt der Titel den Künstler, zählt der Titel und nicht Beschreibung oder Bildname
                teile = [t for t in _TITEL_TEXT.findall(text) if nennt(name, t)] or [text]
                arten.setdefault(d, []).extend(nennung(t, *x) for t in teile for x in auftritte(name, t))
        for d, a in sorted(arten.items()):
            u = urteil(a)
            funde.append(Fund(k, d.isoformat(), quelle["stadt"], quelle["land"],
                              quelle["name"] if quelle["halle"] else "", quelle["name"], quelle["url"], sicher=False,
                              info=VIELLEICHT if u < KONZERT else "", feier=u == NUR_FEIER))
    return funde


_COPYRIGHT = re.compile(r"(?:©|\(c\)|copyright)\D{0,20}(?:20\d\d\s*[-–]\s*)?20\d\d")
_JAHR = re.compile(r"(?<!\d)20\d\d(?!\d)")
_AUSGABE = re.compile(r"(?<!\w)(?:line[ -]?up|festival|artists|rückblick|review|recap|aftermovie|archiv|archive)"
                      r"\W{1,3}(20\d\d)(?!\d)")


def funde_festival(text, namen, quelle, heute):
    """Künstlername im Line-up eines Festivals: (Funde, Namen aus einem anderen Jahr).

    Das Datum steht in portale.json, neben den Namen fehlt es meist. Nennt die Seite nur andere Jahre oder steht der
    Name unter „Rückblick 2024“, ist es das alte Line-up. Ohne Jahr auf der Seite zählt der Name."""
    if (quelle.get("bis") or quelle["datum"]) < heute.isoformat():
        return [], []
    jahr, funde, hinweise = quelle["datum"][:4], [], []
    jahre = set(_JAHR.findall(_COPYRIGHT.sub(" ", text)))
    jahre |= {str(d.year) for _, _, d, stand_da in daten_im_text(text, heute) if stand_da}
    aktuell = not jahre or jahr in jahre or jahr in quelle["url"]
    for k, name in namen.items():
        stellen = [m.start() for m in muster(name).finditer(text)]
        # Die letzte Überschrift mit Jahr kurz vor dem Namen entscheidet
        davor = [_AUSGABE.findall(text, max(von - 200, 0), von)[-1:] for von in stellen]
        if aktuell and any(j in ([], [jahr]) for j in davor):
            funde.append(Fund(k, quelle["datum"], quelle["stadt"], quelle["land"], quelle["name"], quelle["name"],
                              quelle["url"], quelle.get("bis") or "", sicher=False, festival=True,
                              info="Name steht auf der Festivalseite, bitte prüfen"))
        elif stellen:
            hinweise.append(k)
    return funde, hinweise


def auswerten(html, namen, quelle, heute):
    return lies_seite(html, namen, quelle, heute)[:3]


def ohne_ueberholte_partys(funde, mehr):
    """Klingt derselbe Abend auf einem anderen Weg oder einer weiteren Seite nach Konzert, gilt das."""
    konzert = {s for f in mehr if not f.feier for s in f.schluessel()}
    return [f for f in funde if not f.feier or konzert.isdisjoint(f.schluessel())]


def _ergaenze(funde, mehr, verworfen=frozenset()):
    """`funde` und dazu die aus `mehr`, die noch fehlen. Verworfene Termine kommen nicht zurück."""
    funde = ohne_ueberholte_partys(funde, mehr)
    bekannt = verworfen.union(*(f.schluessel() for f in funde))
    return funde + [f for f in mehr if bekannt.isdisjoint(f.schluessel())]


def inhalt_der_seite(html, adresse):
    """Alles, was eine Seite zeigt oder an Terminen nachlädt, um zwei Seiten zu vergleichen. Ist da nichts, zählt der
    ganze Inhalt. Skripte zählen nicht im Wortlaut, darin stehen oft Zufallswerte."""
    s = _Seite()
    s.feed(html)
    # Auch strukturierte Daten nur nach Titel und Tag: Manche Server füllen sie bei jedem Abruf anders
    ld = [(norm(_name(e)), str(e.get("startDate"))) for b in s.ld for e in _ld(b)]
    teile = s.text(), ld, eintraege_versteckt(s, adresse)
    return teile if any(teile) else html


_SEITENZAHL = re.compile(r"(?P<vor>.*?)/?(?:(?<=/)(?:page|seite)/(?P<n>\d{1,3})/?|[?&](?:page|seite|paged)=(?P<n2>\d{1,3}))")


def naechste_nummer(links, adresse):
    """Adresse der nächsten Seite aus einer Reihe wie „1 2 3 … 9“ ohne eigenen Weiter-Knopf, sonst ""."""
    def teile(url):
        m = _SEITENZAHL.fullmatch(url)
        return (m["vor"].rstrip("/"), int(m["n"] or m["n2"])) if m else (url.split("?")[0].rstrip("/"), 1)
    basis, nummer = teile(adresse)
    for link in links:
        with contextlib.suppress(ValueError):  # z. B. „https://[“
            ziel = urldefrag(urljoin(adresse, link))[0]
            if _SEITENZAHL.fullmatch(ziel) and teile(ziel) == (basis, nummer + 1):
                return ziel
    return ""


def nur_im_kopf(html, adresse, ziel):
    """Steht die nächste Seite nur in einem unsichtbaren <link>? WordPress setzt ihn auch, wo es keine gibt (Mojo Club)."""
    s = _Seite()
    s.feed(html)
    if not s.weiter_im_kopf or urldefrag(urljoin(adresse, s.weiter_im_kopf))[0] != ziel:
        return False
    for link in s.links:
        with contextlib.suppress(ValueError):  # z. B. „https://[“
            if urldefrag(urljoin(adresse, link))[0] == ziel:
                return False
    return True


def naechste_nachgeladene(anzahl, adresse):
    """Adresse der nächsten Seite einer nachgeladenen Liste ohne Links (WordPress, „…&paged=2“), sonst ""."""
    m = re.search(r"(?<=[?&]paged=)[0-9]{1,3}(?=&|$)", adresse)
    return adresse[:m.start()] + str(int(m[0]) + 1) + adresse[m.end():] if m and int(m[0]) < anzahl else ""


def lies_seite(html, namen, quelle, heute, adresse=""):
    """(Funde, Namen ohne Datum, Zahl erkannter kommender Termine beliebiger Künstler,
    letzter erkannter Tag oder None, Adresse der nächsten Seite oder "").

    Die Zahl ist ein Anhaltspunkt, ob das Programm eine Halle oder ein Portal lesen kann: Veranstaltungen aus JSON-LD
    oder verschiedene Tage im Text, in Skripten und Links, der größte Wert.
    Bei Artikeln zählt nur JSON-LD, dort ist 0 normal. Auf Tourseiten zählt dazu die Tourliste."""
    s = _Seite()
    if html.lstrip()[:1] == '"':  # HTML als JSON-Text, so laden manche Hallen ihre Liste nach
        html = json.loads(html)
    if html.lstrip()[:1] in ("{", "["):  # reines JSON
        s.skripte.append(html)
    else:
        s.feed(html)
        if (quelle["portal"] and "data-date=" in html and not any(termine_ld(b, heute) for b in s.ld)
                and all(d < heute for _, _, d, _ in daten_im_text(s.text(), heute))):
            # Kein kommendes Datum zu sehen, höchstens alte aus Meldungen: Der Browser schreibt es erst aus dem
            # Attribut in die Seite (Tottenham Hotspur Stadium)
            s = _Seite(tage_lesen=True)
            s.feed(html)
    if quelle.get("datum"):
        if len(s.text()) < 200:  # sonst sähe ein Umbau der Seite aus wie „kein Künstler dabei“
            raise ValueError("Seite zeigt ohne Browser fast keinen Text")
        funde, hinweise = funde_festival(s.text(), namen, quelle, heute)
        return funde, hinweise, len(funde), None, ""
    funde, verworfen = funde_ld(s.ld, namen, quelle, heute)
    bekannt = verworfen.union(*(f.schluessel() for f in funde))
    hinweise, gesehen, letzter = [], sum(termine_ld(b, heute) for b in s.ld), None
    if quelle.get("tour"):
        text = s.text()
        if not s.ld and len(text) < 200:
            raise ValueError("Seite zeigt ohne Browser fast keinen Text")
        mehr, n = funde_tour(s, text, daten_im_text(text, heute), quelle["tour"], quelle, heute)
        funde += [f for f in mehr if bekannt.isdisjoint(f.schluessel())]
        gesehen = max(gesehen, n)
    if quelle["portal"]:  # Artikel über einen Künstler nennen ihn immer, dort zählt nur das strukturierte Datum
        text = s.text()
        alle = daten_im_text(text, heute)
        aus_text, hinweise, abgesagt = funde_text(s, text, alle, namen, quelle, heute)
        versteckt = eintraege_versteckt(s, quelle["url"])
        versteckt_neu = [f for f in funde_versteckt(versteckt, namen, quelle, heute)
                         if abgesagt.isdisjoint(f.schluessel())]
        # Jeder Weg darf weitere Tage beitragen: eine Seite zeichnet oft nur einen Teil ihrer Termine aus
        for mehr in (aus_text, versteckt_neu):
            funde = _ergaenze(funde, mehr, verworfen)
        bekannt = verworfen.union(*(f.schluessel() for f in funde))
        hinweise = [k for k in hinweise if not any(s.startswith(k + "|") for s in bekannt)
                    and k not in {f.kuenstler for f in funde}]
        tage = {d for _, _, d, _ in alle}, {d for d, _ in versteckt}
        gesehen = max(gesehen, *(sum(d > heute for d in t) for t in tage))
        if not (gesehen or funde or hinweise) and s.skripte and 0 < len(text) < 200:
            # etwa „One moment, please …“: eine Prüfseite statt des Programms, darf nicht als gelesen gelten
            raise ValueError("Seite zeigt ohne Browser fast keinen Text")
        tage_ld = {_tag_ld(e.get("startDate")) for b in s.ld for e in _ld(b)} - {None}
        letzter = max((d for t in (*tage, tage_ld) for d in t if d > heute), default=None)
    adresse = adresse or quelle["url"]
    weiter = s.weiter or naechste_nummer(s.links, adresse) or naechste_nachgeladene(s.seitenzahl, adresse)
    for f in funde:
        if f.url == quelle["url"] != adresse:
            f.gelesen = adresse
    return funde, hinweise, gesehen, letzter, weiter


# --- Abrufen ----------------------------------------------------------------------------------------------------

class NichtErlaubt(Exception):
    """Diese Adresse darf oder soll nicht abgerufen werden; der Text ist der Grund. `code`: Ablehnung des Servers."""

    def __init__(self, text, code=0):
        super().__init__(text)
        self.code = code


class _KeineWeiterleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class _Befristet(io.RawIOBase):
    """Liest vom Server, aber insgesamt nicht länger als GESAMT Sekunden, auch wenn immer wieder ein Byte kommt."""

    def __init__(self, strom):
        self._strom, self._ende = strom, time.monotonic() + GESAMT

    def readable(self):
        return True

    def readinto(self, puffer):
        if time.monotonic() > self._ende:
            raise OSError(f"Seite nach {GESAMT} Sekunden noch nicht fertig geladen")
        return self._strom.readinto(puffer)

    def close(self):
        self._strom.close()
        super().close()


class _Antwort(http_client.HTTPResponse):
    def __init__(self, sock, *a, **k):
        super().__init__(sock, *a, **k)
        self.fp.close()
        self.fp = io.BufferedReader(_Befristet(sock.makefile("rb", buffering=0)))


class _Verbindung(http_client.HTTPSConnection):
    response_class = _Antwort


class _Https(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Verbindung, req)


_oeffner = urllib.request.build_opener(_KeineWeiterleitung, _Https)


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
            for i in range(0, len(inhalt), 4):  # winzige Stücke: 256 Byte können schon über 100 MB ergeben
                raus += d.process(inhalt[i:i + 4])
                if len(raus) > MAX_BYTES:
                    break
            return bytes(raus[:MAX_BYTES])
        return zlib.decompressobj(31).decompress(inhalt, MAX_BYTES)
    except (zlib.error, brotli.error if brotli else zlib.error) as e:
        raise OSError("Seite nicht entpackbar") from e


def _lies_alles(r):
    """Inhalt bis MAX_BYTES. Die Zeit begrenzt _Befristet."""
    raus = bytearray()
    while len(raus) < MAX_BYTES and (stueck := r.read1(min(65536, MAX_BYTES - len(raus)))):
        raus += stueck
    if len(raus) < MAX_BYTES and r.length:  # read1 meldet einen Abbruch nicht selbst
        raise IncompleteRead(bytes(raus), r.length)
    return bytes(raus)


def http(url, kopf=None):
    """Ein GET ohne Weiterleitung: (Code, Kopfzeilen, Inhalt)."""
    url = quote(url, safe="!#$%&'()*+,/:;=?@[]~")  # Umlaute und Leerzeichen kodieren, sonst scheitert der Abruf
    kopf = {"User-Agent": AGENT, "Accept-Encoding": "gzip, br" if brotli else "gzip", **(kopf or {})}
    anfrage = urllib.request.Request(url, headers=kopf)
    try:
        with _oeffner.open(anfrage, timeout=TIMEOUT) as r:
            return r.status, r.headers, entpacken(_lies_alles(r), norm(r.headers.get("Content-Encoding")))
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers, b""
    except HTTPException as e:  # z. B. mitten in der Antwort abgebrochen
        raise OSError(f"Antwort unvollständig ({type(e).__name__})") from e


def sperrgrund(url):
    teile = (urlsplit(url).hostname or "").split(".")[:-1]
    return next((GESPERRT[t] for t in teile if t in GESPERRT), "")


def _pfad(s):
    """Pfad einheitlich kodiert, damit „/köln“ und „/k%C3%B6ln“ gleich sind."""
    return quote(unquote(s), safe="/?=&*$!'(),:;@+~")


def _passt(regel, pfad):
    """robots.txt-Regel mit „*“ (beliebig viel) und „$“ am Ende (Schluss der Adresse)."""
    ganz = regel.endswith("$")
    erstes, *teile = regel[:-1 if ganz else None].split("*")
    if not pfad.startswith(erstes):
        return False
    if not teile:
        return not ganz or pfad == erstes
    pos, letztes = len(erstes), teile.pop() if ganz else ""
    for t in teile:
        pos = pfad.find(t, pos)
        if pos < 0:
            return False
        pos += len(t)
    return len(pfad) - len(letztes) >= pos and pfad.endswith(letztes)


class Regeln:
    """robots.txt nach RFC 9309. Das Modul aus Python versteht in älteren Fassungen weder „*“ noch den Vorrang
    der längsten Regel und ließe so Verbotenes zu."""

    def __init__(self, text=""):
        gruppen, akt, offen = {}, [], False
        for zeile in text.splitlines():
            feld, _, wert = zeile.split("#", 1)[0].partition(":")
            feld, wert = feld.strip().lower(), wert.strip()
            if feld == "user-agent":
                if not offen:
                    akt = []
                akt.append(gruppen.setdefault(wert.lower(), {"regeln": [], "warten": 0}))
                offen = True
            elif feld in ("allow", "disallow", "crawl-delay"):
                offen = False
                for g in akt:
                    if feld == "crawl-delay":
                        g["warten"] = float(wert) if re.fullmatch(r"\d{1,6}(?:\.\d+)?", wert) else g["warten"]
                    elif wert:
                        g["regeln"].append((_pfad(wert), feld == "allow"))
        eigene = [g for name, g in gruppen.items() if name and name != "*" and AGENT.startswith(name)]
        eigene = eigene or [gruppen[n] for n in ("*",) if n in gruppen]
        self.regeln = [r for g in eigene for r in g["regeln"]]
        self.warten = max((g["warten"] for g in eigene), default=0)

    def erlaubt(self, url):
        s = urlsplit(url)
        pfad = _pfad((s.path or "/") + ("?" + s.query if s.query else ""))
        # Die längste passende Regel gilt, bei gleicher Länge die Erlaubnis
        return max(((len(r), ja) for r, ja in self.regeln if _passt(r, pfad)), default=(0, True))[1]


def _weiterleitung(url, kopf):
    """Ziel einer Weiterleitung. Python liest Kopfzeilen als Latin-1, viele Server schicken aber UTF-8."""
    ziel = kopf["Location"]
    with contextlib.suppress(UnicodeError):
        ziel = ziel.encode("latin-1").decode("utf-8")
    return urljoin(url, ziel)


def _lies_robots(server):
    ziel = f"https://{server}/robots.txt"
    for _ in range(4):
        code, kopf, inhalt = http(ziel)
        if code not in (301, 302, 303, 307, 308) or not kopf.get("Location"):
            break
        ziel = _weiterleitung(ziel, kopf)
        if not ziel.startswith("https://") or sperrgrund(ziel):
            raise NichtErlaubt("robots.txt leitet auf eine fremde Seite")
    if code == 200:
        return Regeln(inhalt.decode("utf-8-sig", "replace"))
    if code in (401, 403, 429) or not 400 <= code < 500:
        raise NichtErlaubt(f"robots.txt nicht lesbar (HTTP {code})", code)
    return Regeln()  # keine robots.txt: alles erlaubt


def robots(url, cache):
    """Wartezeit aus robots.txt; wirft NichtErlaubt, wenn sie den Abruf verbietet oder nicht lesbar ist."""
    server = urlsplit(url).netloc
    if server not in cache:
        try:
            cache[server] = _lies_robots(server)
        except NichtErlaubt as e:  # gilt für alle Adressen dort, nicht noch einmal fragen
            cache[server] = e
    regeln = cache[server]
    if isinstance(regeln, NichtErlaubt):
        raise NichtErlaubt(str(regeln), regeln.code)
    if not regeln.erlaubt(url):
        raise NichtErlaubt("robots.txt verbietet den Abruf")
    warten = regeln.warten or SERVER_ABSTAND
    if warten > 60:
        raise NichtErlaubt("robots.txt verlangt sehr lange Pausen")
    return warten


def abrufen(url, cache, kopf, nur=None):
    """Seite holen, jede Weiterleitung neu prüfen: (Code, Kopfzeilen, Inhalt, Wartezeit, Adresse am Ende).

    Mit `nur` (Servername) sind Weiterleitungen auf andere Server verboten."""
    for _ in range(5):
        if not url.startswith("https://"):
            raise NichtErlaubt("leitet auf eine unverschlüsselte Seite")
        if sperrgrund(url):
            raise NichtErlaubt(f"leitet weiter: {sperrgrund(url)}")
        if nur and urlsplit(url).hostname != nur:
            raise NichtErlaubt("leitet auf einen anderen Server")
        warten = robots(url, cache)
        code, k, inhalt = http(url, kopf)
        if code in (301, 302, 303, 307, 308) and k.get("Location"):
            url = _weiterleitung(url, k)
            continue
        return code, k, inhalt, warten, url
    raise NichtErlaubt("zu viele Weiterleitungen")


def als_text(kopf, inhalt):
    try:
        return inhalt.decode(kopf.get_content_charset() or "utf-8", "replace")
    except LookupError:
        return inhalt.decode("utf-8", "replace")


def quellenliste(R, portale):
    """Alle Quellen der Künstler und alle Portale, jede Adresse einmal."""
    raus = {}
    for k, x in R.kuenstler.items():
        for q in x.get("quellen") or []:
            grund = "nicht mehr erreichbar oder leitet weiter" if q.get("link") is False else ""
            raus.setdefault(q.get("url"), {"name": f"{R.name(k)}: {q.get('name')}", "url": q.get("url"), "stadt": "",
                                           "land": "", "halle": False, "portal": False, "grund": grund,
                                           "tour": k if q.get("tourliste") is True else ""})
    for kat in portale.get("portale") or []:
        for e in kat.get("eintraege") or []:
            raus[e.get("url")] = {"name": e.get("name") or "?", "url": e.get("url"), "daten": e.get("daten"),
                                  "stadt": e.get("stadt") or "", "land": e.get("land") or "",
                                  "halle": kat.get("art") == "halle", "portal": kat.get("art") != "festival",
                                  "datum": e.get("datum_iso") if kat.get("art") == "festival" else "",
                                  "bis": e.get("datum_bis") or "",
                                  "grund": UEBERSPRINGEN.get(kat.get("art"), "")}
    for url, q in raus.items():
        q["grund"] = sperrgrund(url or "") or q["grund"]
    return [q for url, q in raus.items() if isinstance(url, str) and url.startswith("https://")]


# Der Kalender „The Events Calendar“ verlinkt auf manchen Seiten „/liste/seite/2/“, obwohl nur „/seite/2/“ geht (FZW)
_LISTE = re.compile(r"/(?:liste|list)/((?:seite|page)/\d+/?)$")


def _weitere_seiten(q, adresse, html, weiter, namen, n, cache, jetzt, warten, schlafen, ende):
    """Die übrigen Seiten eines Programms: ([(Funde, Namen ohne Datum, Zahl, letzter Tag)], Wartezeit).

    `adresse` und `html` gehören zur ersten Seite. Nur beim selben Server. Klappt eine nicht, zählt, was bis dahin gelesen ist; der Grund steht in n["text"]."""
    raus, gesehen, davor, leer = [], set(), inhalt_der_seite(html, adresse), 0
    server = urlsplit(adresse).hostname
    if n["weiter_pause"] > jetzt.isoformat():
        n["text"] = "nur die erste Seite gelesen, der Server lehnt weitere ab"
        return raus, warten
    n["weiter_pause"] = ""
    while weiter:
        try:
            gesehen.add(adresse)
            vorige, adresse = adresse, urldefrag(urljoin(adresse, weiter))[0]
            if urlsplit(adresse).hostname != server or adresse in gesehen:
                break
            if len(gesehen) >= MAX_SEITEN:
                n["text"] = f"nur die ersten {MAX_SEITEN} Seiten gelesen"
                break
            if time.monotonic() >= ende:
                raise OSError("Zeit für diesen Lauf ist um")
            schlafen(warten)
            ziel = adresse
            code, k, inhalt, warten, adresse = abrufen(ziel, cache, {}, server)
            kurz = _LISTE.sub(r"/\1", ziel)
            if code == 404 and kurz != ziel and kurz not in gesehen:
                schlafen(warten)
                code, k, inhalt, warten, adresse = abrufen(kurz, cache, {}, server)
            if code == 404 and nur_im_kopf(html, vorige, ziel):
                break
            if code != 200:
                raise NichtErlaubt(f"HTTP {code}", code)
            html = als_text(k, inhalt)
            *teil, weiter = lies_seite(html, namen, q, jetzt.date(), adresse)
            davor, zuletzt = inhalt_der_seite(html, adresse), davor
            if davor == zuletzt:  # manche Seiten verlinken endlos weiter und zeigen immer dasselbe
                n["text"] = "" if raus else "nur die erste Seite gelesen, die nächste zeigt dasselbe"
                break
            raus.append(teil)
            leer = 0 if teil[2] or teil[0] else leer + 1
            if leer >= LEERE_SEITEN:  # nur noch Vergangenes oder Leeres
                break
        except Exception as e:  # die Funde der ersten Seiten bleiben gültig
            n["text"] = f"nur {anzahl_seiten(len(gesehen))} gelesen ({sauber(e) or type(e).__name__})"
            if getattr(e, "code", 0) in PAUSE:
                n["weiter_pause"] = (jetzt + timedelta(days=PAUSE[e.code])).isoformat()
            break
    return raus, warten


_VERANSTALTUNG = re.compile(r"/(?:events?|veranstaltung(?:en)?|konzerte?)/(?P<name>[^/?#]+)")


def ist_verzeichnis(html):
    """Eine sitemap.xml: Adressen aller Seiten eines Portals, ohne Termine."""
    return "<urlset" in html[:2000]


def _aus_verzeichnis(q, html, namen, n, cache, jetzt, warten, schlafen, ende):
    """Portale mit Hunderten Seiten Programm: Steht ein Künstler in der Adresse einer Veranstaltung, nur diese Seite
    lesen. Gibt dasselbe zurück wie _zusammen und die Wartezeit. Die Zahl zählt hier alle Veranstaltungen im Verzeichnis."""
    ziele = {}  # Veranstaltung -> kürzeste Adresse; einzelne Tage stehen oft noch einmal darunter
    for url in map(unescape, re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", html)):
        if m := _VERANSTALTUNG.search(urlsplit(url).path):
            ziele[m["name"]] = min(ziele.get(m["name"], url), url, key=len)
    server = urlsplit(q["url"]).hostname
    treffer = [url for name, url in ziele.items()
               if any(nennt(x, norm(re.sub(r"[-_+]", " ", unquote(name)))) for x in namen.values())]
    teile = [([], [], len(ziele), None)]
    if len(treffer) > MAX_SEITEN:
        n["text"] = f"nur {MAX_SEITEN} von {len(treffer)} passenden Veranstaltungen gelesen"
    for url in treffer[:MAX_SEITEN]:
        try:
            if time.monotonic() >= ende:
                raise OSError("Zeit für diesen Lauf ist um")
            schlafen(warten)
            code, k, inhalt, warten, adresse = abrufen(url, cache, {}, server)
            if code in (404, 410):  # inzwischen gelöscht
                continue
            if code != 200:
                raise NichtErlaubt(f"HTTP {code}", code)
            funde, hinweise, _, letzter, _ = lies_seite(als_text(k, inhalt), namen, {**q, "url": url}, jetzt.date(), adresse)
            teile.append((funde, hinweise, 0, letzter))
        except Exception as e:  # die übrigen Veranstaltungen trotzdem lesen, außer der Server lehnt ab
            if getattr(e, "code", 0) in PAUSE:
                raise
            n["text"] = f"nicht alle passenden Veranstaltungen gelesen ({sauber(e) or type(e).__name__})"
    funde, hinweise, gesehen, _ = _zusammen(teile)
    return (funde, hinweise, gesehen, None), warten


def anzahl_seiten(n):
    return "die erste Seite" if n == 1 else f"die ersten {n} Seiten"


def _zusammen(seiten):
    """Ein Ergebnis aus denen mehrerer Seiten. Ein Name ohne Datum zählt nur, wenn keine Seite ein Datum dazu hat."""
    funde = []
    for neue, *_ in seiten:
        funde = _ergaenze(funde, neue)
    _, hinweise, gesehen, letzter = zip(*seiten)
    return (funde, sorted(set().union(*hinweise) - {f.kuenstler for f in funde}), sum(gesehen),
            max(filter(None, letzter), default=None))


ZEIT_UM = "nicht geprüft, die Zeit für diesen Lauf war um"


def _pruefe_server(quellen, namen, alt, jetzt, schlafen=time.sleep, ende=float("inf")):
    """Alle Quellen eines Servers nacheinander: {url: Eintrag für den Zwischenspeicher}.

    Lehnt der Server eine Adresse ab, gilt die Pause für alle seine Adressen. Nach `ende` (time.monotonic) beginnt kein
    Abruf mehr; was fehlt, holt der nächste Lauf nach."""
    raus, cache, warten = {}, {}, 0
    wer = sorted("|".join((k, *schreibweisen(name))) for k, name in namen.items())  # neuer Name: alles neu lesen
    # Auch die Pause einer Adresse, die inzwischen ersetzt ist
    server = "https://" + urlsplit(quellen[0]["url"]).netloc + "/"
    pause = max((a for url, a in alt.items() if url.startswith(server) and a.get("pause_bis", "") > jetzt.isoformat()),
                key=lambda a: a["pause_bis"], default=None)
    for q in quellen:
        a = alt.get(q["url"]) or {}
        # Auch diese Angaben stecken im Ergebnis: Ein neues Festivaldatum muss wirken, obwohl die Seite gleich blieb
        angaben = [q.get(f) or "" for f in ("daten", "stadt", "land", "datum", "bis", "tour")]
        gleich = (a.get("kuenstler") == wer and a.get("fassung") == FASSUNG
                  and a.get("angaben") == angaben)
        if a.get("pause_bis", "") > jetzt.isoformat() or (
                gleich and jetzt - datetime.fromisoformat(a["zeit"]) < MIN_ALTER):
            raus[q["url"]] = a
            continue
        n = {"zeit": jetzt.isoformat(), "kuenstler": wer, "ok": False, "text": "", "funde": [],
             "hinweise": [], "termine": 0, "fassung": FASSUNG, "angaben": angaben}
        if pause:
            raus[q["url"]] = {**n, "text": pause["text"], "pause_bis": pause["pause_bis"]}
            continue
        if time.monotonic() >= ende:  # ohne neue „zeit“: gilt nicht als abgerufen
            raus[q["url"]] = {**n, "zeit": a.get("zeit") or (jetzt - MIN_ALTER).isoformat(), "text": ZEIT_UM,
                              "weiter_pause": a.get("weiter_pause", "")}
            continue
        schlafen(warten)
        warten, ablehnung = SERVER_ABSTAND, 0
        # Nichts verändert? Dann schickt der Server keine Seite, das spart beiden Seiten Last
        kopf = {}
        if gleich and "inhalt_ok" in a and a.get("gelesen", "") > (jetzt - NEU_LESEN).isoformat():
            kopf = {h: a[f] for h, f in (("If-None-Match", "etag"), ("If-Modified-Since", "geaendert")) if a.get(f)}
        try:
            code, k, inhalt, warten, adresse = abrufen(q.get("daten") or q["url"], cache, kopf)
            if code == 304:
                n = {**a, "zeit": n["zeit"], "ok": True}
            elif code == 200:
                html = als_text(k, inhalt)
                if ist_verzeichnis(html):
                    (funde, hinweise, gesehen, letzter), warten = _aus_verzeichnis(q, html, namen, n, cache, jetzt, warten,
                                                                                   schlafen, ende)
                    weiter = ""
                    k = {}  # auch bei gleichem Verzeichnis kann sich die Seite einer Veranstaltung ändern
                else:
                    funde, hinweise, gesehen, letzter, weiter = lies_seite(html, namen, q, jetzt.date(), adresse)
                n.update(ok=True, inhalt_ok=True, gelesen=n["zeit"], etag=k.get("ETag") or "",
                         geaendert=k.get("Last-Modified") or "")
                if q["portal"] and weiter:
                    # Die erste Seite sagt nichts darüber, ob sich die übrigen geändert haben: immer ganz lesen
                    n.update(etag="", geaendert="", weiter_pause=a.get("weiter_pause", ""))
                    mehr, warten = _weitere_seiten(q, adresse, html, weiter, namen, n, cache, jetzt, warten,
                                                   schlafen, ende)
                    funde, hinweise, gesehen, letzter = _zusammen([(funde, hinweise, gesehen, letzter), *mehr])
                n.update(funde=[asdict(f) for f in funde], hinweise=hinweise, termine=gesehen,
                         letzter=letzter.isoformat() if letzter else "")
            else:
                n["text"], ablehnung = f"Seite antwortet mit HTTP {code}", code
        except NichtErlaubt as e:
            n["text"], ablehnung = str(e), e.code
        except Exception as e:  # eine kaputte Seite darf die übrigen nicht aufhalten; der Grund steht im Ergebnis
            n["text"] = f"nicht erreichbar ({sauber(getattr(e, 'reason', None) or e) or type(e).__name__})"
        if ablehnung in PAUSE:
            tage = PAUSE[ablehnung]
            n["pause_bis"] = (jetzt + timedelta(days=tage)).isoformat()
            n["text"] += f", Pause {tage} Tag{'e' if tage > 1 else ''}"
            pause = n
        raus[q["url"]] = n
    return raus


def pruefe(quellen, namen, alt, jetzt, melde=lambda fertig, alle: None, raus=None):
    """Alle erlaubten Quellen abrufen, verschiedene Server gleichzeitig. Gibt den neuen Zwischenspeicher zurück.

    Was am längsten nicht geprüft wurde, kommt zuerst dran, damit bei Zeitmangel nicht immer dieselben fehlen.
    `raus` füllt sich mit jedem fertigen Server. So bleibt bei einem Abbruch, was schon da ist."""
    raus = {} if raus is None else raus
    ende, server = time.monotonic() + FRIST, {}

    def zuletzt(q):
        return (alt.get(q["url"]) or {}).get("zeit", "")

    for q in sorted(quellen, key=zuletzt):  # auch innerhalb eines Servers
        if not q["grund"]:
            server.setdefault(urlsplit(q["url"]).hostname, []).append(q)
    reihe = sorted(server.values(), key=lambda qs: zuletzt(qs[0]))

    def einer(qs):
        beginn = time.monotonic()
        teil = _pruefe_server(qs, namen, alt, jetzt, ende=ende)
        dauer = time.monotonic() - beginn
        if dauer >= LANGSAM:
            print(f"{urlsplit(qs[0]['url']).hostname} brauchte {dauer:.0f} Sekunden", file=sys.stderr)
        return teil

    pool = ThreadPoolExecutor(GLEICHZEITIG)
    try:
        for fertig in as_completed([pool.submit(einer, qs) for qs in reihe]):
            raus.update(fertig.result())
            melde(len(raus), sum(map(len, server.values())))
    finally:  # beim Abbruch nicht auf einen hängenden Server warten
        pool.shutdown(wait=False, cancel_futures=True)
    return raus


def ticketmaster(namen, schluessel, jetzt, schlafen=time.sleep):
    """Offizielle Ticketmaster-Schnittstelle (Discovery API) mit eigenem kostenlosen Schlüssel:
    (Funde, {Problem: Namen}, Namen mit mehr Treffern, als sie herausgibt).

    Scheitert ein Künstler, bleiben die Funde der übrigen gültig. Nach TM_FRIST beginnt keine Abfrage mehr."""
    raus, probleme, gekuerzt, ende = [], {}, [], time.monotonic() + TM_FRIST
    for k, name in namen.items():
        try:
            for seite in range(TM_SEITEN):
                if time.monotonic() >= ende:
                    raise OSError("Zeit für diesen Lauf ist um")
                d = _ticketmaster_seite(name, schluessel, seite)
                raus += _ticketmaster_funde(d, k, name, jetzt)
                schlafen(0.5)  # erlaubt sind 5 Anfragen je Sekunde
                if seite + 1 >= ((d.get("page") or {}).get("totalPages") or 1):
                    break
            else:
                gekuerzt.append(name)
        except (OSError, ValueError) as e:
            probleme.setdefault(str(e), []).append(name)
            if str(e) == SCHLUESSEL_UNGUELTIG:  # gilt für alle
                break
        except (AttributeError, LookupError, TypeError):
            probleme.setdefault("Antwort anders aufgebaut als erwartet", []).append(name)
    return raus, probleme, gekuerzt


SCHLUESSEL_UNGUELTIG = "Schlüssel ungültig"
TM_SEITEN = 5  # mehr als 1000 Treffer gibt die Schnittstelle nicht heraus


def _ticketmaster_seite(name, schluessel, seite):
    frage = urlencode({"apikey": schluessel, "keyword": name, "size": 200, "page": seite, "locale": "*",
                       "sort": "date,asc"})
    code, _, inhalt = http("https://app.ticketmaster.com/discovery/v2/events.json?" + frage)
    if code != 200:  # Adresse nie ausgeben, sie enthält den Schlüssel
        raise OSError(SCHLUESSEL_UNGUELTIG if code == 401 else f"HTTP {code}")
    return json.loads(inhalt)


def _ticketmaster_funde(antwort, k, name, jetzt):
    raus = []
    for e in (antwort.get("_embedded") or {}).get("events") or []:
        em, dates = e.get("_embedded") or {}, e.get("dates") or {}
        d = _tag((dates.get("start") or {}).get("localDate"))
        ort = (em.get("venues") or [{}])[0]
        land = LAENDER.get((ort.get("country") or {}).get("countryCode"))
        if (d and d >= jetzt.date() and land and (dates.get("status") or {}).get("code") != "canceled"
                and any(muster(name).fullmatch(norm(a.get("name"))) for a in em.get("attractions") or [])):
            raus.append(Fund(k, d.isoformat(), sauber((ort.get("city") or {}).get("name")), land,
                             sauber(ort.get("name")), "Ticketmaster",
                             saubere_url(e.get("url"), "https://www.ticketmaster.de/")))
    return raus


# --- Push über Discord ------------------------------------------------------------------------------------------

WEBHOOK = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+\Z")


PLATZ = 2000  # Zeichen je Nachricht in Discord
GEKUERZT = "\n… \\(gekürzt\\)"


def nachricht(titel, text, url="", links=()):
    """(Inhalt für Discord, ob alles hineinpasst). Zu langer Text endet nach einer ganzen Zeile mit „gekürzt“.

    `url` steht allein am Ende, `links` sind Paare (Text, Adresse), je eine Zeile davor. Bleibt neben ihnen zu wenig
    Platz für den Text, fallen sie weg: Die Termine sind wichtiger."""
    def roh(s):  # Texte fremder Seiten dürfen in Discord nichts formatieren oder verlinken, auch kein „https://…“
        return re.sub(r"([\\*_~`|<>\[\]()#/])", r"\\\1", s)
    # Lange Adressen (ausgefüllte Formulare) hinter dem Text verstecken, sonst füllen sie am Handy den Bildschirm
    ende = f"\n<{url}>" if url else ""
    zeilen = "".join(f"\n[{roh(name)}](<{ziel}>)" if len(ziel) > 200 else f"\n{roh(name)}: <{ziel}>"
                     for name, ziel in links)
    inhalt = f"**{roh(titel)}**\n{roh(text)}"
    if len(zeilen + ende) + min(len(inhalt), 800) <= PLATZ:
        ende = zeilen + ende
    if len(inhalt + ende) <= PLATZ:
        return inhalt + ende, True
    kopf, inhalt = len(roh(titel)) + 5, inhalt[:PLATZ - len(GEKUERZT + ende)]
    zeile = inhalt.rfind("\n")
    inhalt = inhalt[:zeile] if zeile > kopf else inhalt.rstrip("\\")
    return inhalt + GEKUERZT + ende, False


def push(webhook, titel, text, url="", links=()):
    """Nachricht an einen Discord-Webhook schicken. Wirft OSError, wenn sie nicht angekommen ist."""
    d = {"content": nachricht(titel, text, url, links)[0], "allowed_mentions": {"parse": []}}
    anfrage = urllib.request.Request(webhook, json.dumps(d).encode(),
                                     {"Content-Type": "application/json", "User-Agent": AGENT}, method="POST")
    try:
        with _oeffner.open(anfrage, timeout=TIMEOUT):
            pass  # Discord hat angenommen, der Inhalt der Antwort ist egal
    except HTTPException as e:
        raise OSError(type(e).__name__) from e


def utc_jetzt():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
