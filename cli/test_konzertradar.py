#!/usr/bin/env python3
"""Tests für cli/konzertradar.py: python3 -m unittest discover -s cli -p "test_*.py" (nur Standardbibliothek)."""
import contextlib
import gzip
import io
import json
import os
import re
import signal
import socket
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.message import Message
from http.client import IncompleteRead
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HIER, os.path.join(os.path.dirname(HIER), "tools")]
import check  # noqa: E402
import konzertradar as kr  # noqa: E402
import konzertradar_live as live  # noqa: E402

JETZT = datetime(2027, 5, 1, 12, 0)
K = {"kuenstler": {
    "maluma": {"name": "Maluma", "status": "Tour", "vorverkauf": {"wege": [
        {"aktion": "Alarm setzen", "text": "Lief 2025 so.", "url": "https://e.de/", "quelle": "Presse"}]}},
    "rahman": {"name": "A. R. Rahman", "status": "Nichts geplant"}}}
BELEGE = {"lv": {"name": "Live Nation", "url": "https://lv.de/"},
          "seo": {"name": "SEO", "url": "https://seo.de/", "schwach": True}}


def termin(**felder):
    return {"kuenstler": "maluma", "stadt": "Berlin", "land": "Deutschland", "halle": "Uber Arena",
            "status": "best", "datum_iso": "2027-07-01", "belege": ["lv"], **felder}


VIEL = "<p>" + "mehr text " * 30 + "</p>"  # Festivalseiten fast ohne Text gelten als unlesbar
HALLE = {"name": "Halle X", "url": "https://halle.de/programm", "stadt": "Berlin", "land": "Deutschland"}


def ld(name="Maluma", datum="2027-07-01T20:00", land="DE", **felder):
    e = {"@type": "MusicEvent", "name": name, "startDate": datum, "location": {
        "name": "Arena", "address": {"addressLocality": "Köln", "addressCountry": land}}, **felder}
    return f'<script type="application/ld+json">{json.dumps({"@graph": [e]})}</script>'


class Basis(unittest.TestCase):
    jetzt = JETZT
    portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE]}]

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        # Kein Test darf ins Netz oder an echte Einstellungen
        self.seiten, self.gesendet, self.abrufe, self.push_echt = {}, [], [], live.push
        for p in (mock.patch.object(live, "http", side_effect=self.http),
                  mock.patch.object(live, "push", side_effect=lambda *a: self.gesendet.append(a)),
                  mock.patch.object(live.time, "sleep"),
                  # Der Vorgabewert zeigt schon auf das echte sleep: Sonst wartet jede weitere Seite 3 Sekunden
                  mock.patch.object(live._pruefe_server, "__defaults__", (lambda s: None, float("inf"))),
                  mock.patch.dict(os.environ, {"STATE_DIRECTORY": self.pfad("status"),
                                               "KONZERTRADAR_CONFIG": self.pfad("config.ini")})):
            p.start()
            self.addCleanup(p.stop)

    def http(self, url, kopf=None):
        """Nachgebautes Netz: self.seiten[url] = Text oder (Code, Kopfzeilen, Text); sonst 404."""
        self.abrufe.append(url)
        a = self.seiten.get(url, (404, {}, ""))
        code, k, text = a if isinstance(a, tuple) else (200, {}, a)
        m = Message()
        for x, y in k.items():
            m[x] = y
        return code, m, text.encode()

    def pfad(self, name):
        return os.path.join(self.ordner.name, name)

    def lauf(self, termine, *argv, log=(), stand="2027-05-01"):
        """Echter Aufruf über main() mit eigenen Daten: (Code, stdout, stderr)."""
        for name, d in (("kuenstler", K), ("termine", {"belege": BELEGE, "termine": termine}),
                        ("aenderungen", {"stand": stand, "aenderungen": list(log)}),
                        ("portale", {"portale": self.portale})):
            with open(self.pfad(name + ".json"), "w", encoding="utf-8") as f:
                json.dump(d, f)
        return self.aufruf(*argv, "--daten", self.ordner.name)

    def aufruf(self, *argv):
        raus, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kr, "jetzt_berlin", return_value=JETZT), \
                mock.patch.object(live, "utc_jetzt", return_value=self.jetzt), \
                contextlib.redirect_stdout(raus), contextlib.redirect_stderr(err):
            try:
                code = kr.main(argv)
            except SystemExit as e:
                code = e.code
        return code, raus.getvalue(), err.getvalue()


class Termine(Basis):
    def test_ohne_befehl_zeigt_termine(self):
        code, raus, _ = self.lauf([termin()])
        self.assertEqual(code, 0)
        self.assertRegex(raus, r"Do 1\.7\.2027 +Berlin, Deutschland +Uber Arena +Bestätigt")

    def test_ohne_beleg_ausgeblendet_und_gemeldet(self):
        _, raus, err = self.lauf([termin(belege=["fehlt"])])
        self.assertNotIn("Berlin", raus)
        self.assertIn("ohne Beleg", err)

    def test_auf_dem_server_ohne_sudo_keine_eigenen_abrufe(self):
        """Das Gedächtnis des Dienstes mit seinen Sperrpausen kann nur root lesen."""
        with mock.patch.dict(os.environ, {"KONZERTRADAR_OHNE_ABRUF": "1"}):
            code, raus, err = self.lauf([termin()])
        self.assertEqual((code, self.abrufe), (0, []))
        self.assertIn("Berlin", raus)
        self.assertIn("sudo konzertradar", err)

    def test_vergangene_nur_mit_vorbei(self):
        L = [termin(stadt="Köln", datum_iso="2027-04-29", datum_bis="2027-04-30"),
             termin(stadt="Hamburg", datum_iso="2027-04-30", datum_bis="2027-05-01")]
        raus = self.lauf(L)[1]
        self.assertNotIn("Köln", raus)
        self.assertIn("Hamburg", raus)  # letzter Tag ist heute
        raus = self.lauf(L, "--vorbei")[1]
        self.assertIn("Köln", raus)
        self.assertNotIn("Hamburg", raus)

    def test_absage_ohne_datum_nach_30_tagen_weg(self):
        def L(g):
            return [termin(status="abg", datum_iso="", datum="2027", geaendert=g)]
        self.assertIn("Abgesagt", self.lauf(L("2027-04-15"))[1])
        self.assertNotIn("Abgesagt", self.lauf(L("2027-03-01"))[1])

    def test_filter(self):
        L = [termin(), termin(kuenstler="rahman", stadt="London", land="Großbritannien", status="unb")]
        for argv in (["-k", "ar rahman"], ["-l", "großbritannien"], ["-s", "unb"]):
            raus = self.lauf(L, *argv)[1]
            self.assertIn("London", raus, argv)
            self.assertNotIn("Berlin", raus, argv)

    def test_schwache_quelle_markiert(self):
        self.assertIn("Unbestätigt *", self.lauf([termin(status="unb", belege=["seo"])])[1])
        self.assertNotIn("*", self.lauf([termin(belege=["seo", "lv"])])[1])

    def test_json(self):
        d = json.loads(self.lauf([termin()], "--json")[1])
        self.assertEqual(d["stand"], "2027-05-01")
        self.assertEqual(d["termine"][0]["belege"][0]["url"], "https://lv.de/")

    def test_json_filtert_auch_live_funde(self):
        self.seiten[HALLE["url"]] = ld() + "<p>A.R. Rahman kommt</p>"
        for k, funde, hinweise in (("maluma", 1, 0), ("rahman", 0, 1)):
            d = json.loads(self.lauf([], "-k", k, "--json")[1])
            self.assertEqual((len(d["live"]), len(d["hinweise"])), (funde, hinweise), k)

    def test_details_nur_https_und_wiederverkauf(self):
        L = [termin(tickets=[{"name": "viagogo", "url": "https://v.de/", "wiederverkauf": True},
                             {"name": "Böse", "url": "javascript:x"}])]
        raus = self.lauf(L, "--details")[1]
        self.assertIn("viagogo (Wiederverkauf): https://v.de/", raus)
        self.assertNotIn("javascript", raus)

    def test_steuerzeichen_entfernt(self):
        self.assertNotIn("\x1b", self.lauf([termin(stadt="Ber\x1b[2Jlin")])[1])


class AndereBefehle(Basis):
    def test_vorverkauf_nur_kommende_sortiert(self):
        v = [{"art": "Vorverkauf", "start": "2027-05-04T10:00"}, {"art": "Presale", "start": "2027-05-02T10:00"},
             {"art": "Frühbucher", "start": "2027-04-01T10:00"}]
        raus = self.lauf([termin(verkauf=v)], "vorverkauf")[1]
        self.assertLess(raus.index("Presale"), raus.index("Vorverkauf"))
        self.assertNotIn("Frühbucher", raus)

    def test_neu_zeitraum(self):
        log = [{"datum": "2027-04-30", "kuenstler": "maluma", "text": "frisch"},
               {"datum": "2027-04-01", "kuenstler": "", "text": "alt"}]
        raus = self.lauf([], "neu", log=log)[1]
        self.assertIn("frisch", raus)
        self.assertNotIn("alt", raus.split("Stand")[0])
        self.assertIn("alt", self.lauf([], "neu", "--tage", "60", log=log)[1])

    def test_tipps(self):
        raus = self.lauf([], "tipps", "-k", "maluma")[1]
        self.assertIn("Alarm setzen", raus)
        self.assertNotIn("Rahman", raus)


class Auswerten(unittest.TestCase):
    Q = {**HALLE, "halle": True, "portal": True}
    NAMEN = {"maluma": "Maluma", "pritam": "Pritam"}

    def funde(self, html, **q):
        return live.auswerten(html, self.NAMEN, {**self.Q, **q}, JETZT.date())[:2]

    def test_namen_ohne_akzente_und_in_anderen_schreibweisen(self):
        for name, texte in (
                ("Rosalía", ("Rosalía", "ROSALÍA", "ROSALIA", "Rosali\u0301a")), ("Die Ärzte", ("DIE AERZTE", "Die Arzte")),
                ("Jay-Z", ("JAY Z", "Jay-Z", "JayZ")), ("MØ", ("MO", "MØ", "Moe")),
                ("A. R. Rahman", ("AR Rahman", "A.R. RAHMAN", "A R Rahman")), ("Anderson .Paak", ("Anderson Paak",)),
                (("Guitarricadelafuente", "Guitarrica de la Fuente"), ("Guitarricadelafuente", "GUITARRICA DE LA FUENTE"))):
            for t in texte:
                funde, *_ = live.auswerten(f"<li>12.07.2027 {t}</li>", {"x": name}, self.Q, JETZT.date())
                self.assertEqual([f.datum for f in funde], ["2027-07-12"], (name, t))
        for name, t in (("Rosalía", "Rosaliana"), ("Rosalía", "Rosalie"), ("Jay-Z", "Jay Zed")):
            self.assertFalse(live.nennt(name, live.norm(t)), (name, t))

    MONATE = {
        "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
        "de kurz": "Jan. Feb. Mrz. Apr. Mai Jun. Jul. Aug. Sep. Okt. Nov. Dez.",
        "at": "Jänner Feber März April Mai Juni Juli August September Oktober November Dezember",
        "en": "January February March April May June July August September October November December",
        "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
        "ca": "gener febrer març abril maig juny juliol agost setembre octubre novembre desembre",
        "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
        "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
        "nl": "januari februari maart april mei juni juli augustus september oktober november december",
        "pt": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
        "pl": "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia",
        "cs": "ledna února března dubna května června července srpna září října listopadu prosince",
        "hu": "január február március április május június július augusztus szeptember október november december",
        "da": "januar februar marts april maj juni juli august september oktober november december",
        "sv": "januari februari mars april maj juni juli augusti september oktober november december"}

    def test_jeder_monat_in_jeder_sprache(self):
        """Eine Schreibweise, die hier fehlt, lässt Konzerte still verschwinden: Die Seite gilt als gelesen."""
        def st(t):
            return {1: "st", 2: "nd", 3: "rd"}.get(t % 10 if t not in (11, 12, 13) else 0, "th")
        for sprache, monate in self.MONATE.items():
            self.assertEqual(len(monate.split()), 12, sprache)
            for m, wort in enumerate(monate.split(), 1):
                for t in (1, 12, 23, 28):
                    formen = [f"{t}. {wort} 2027", f"{t:02} {wort.upper()} 2027", f"{t} de {wort} de 2027",
                              f"{t} de {wort} del 2027", f"{t} {wort} '27"]
                    if sprache == "en":
                        formen += [f"{wort} {t}, 2027", f"{wort} {t}{st(t)} 2027", f"{t}{st(t)} {wort} 2027",
                                   f"{t}{st(t)} of {wort} 2027"]
                    if sprache == "fr":
                        formen += [f"{t}er {wort} 2027"]
                    if sprache == "ca":
                        formen += [f"{t} d’{wort} de 2027"]
                    if sprache == "hu":
                        formen += [f"2027. {wort} {t}.", f"2027 {wort} {t}"]
                    for f in formen:
                        self.assertEqual([x[2] for x in live.daten_im_text(live.norm(f"Maluma {f} 20:00"), date(2026, 12, 26))],
                                         [date(2027, m, t)], f)

    def test_ohne_jahr_in_jeder_sprache(self):
        for sprache, monate in self.MONATE.items():
            for m, wort in enumerate(monate.split(), 1):
                for f in (f"28 {wort}", f"28. {wort}", f"28th {wort}"):
                    if m < 9:  # ab September läge das Datum am 26.12. nur kurz zurück
                        self.assertEqual([x[2] for x in live.daten_im_text(live.norm(f"Maluma {f} Halle"), date(2026, 12, 26))],
                                         [date(2027, m, 28)], (sprache, f))

    def test_datum_aus_zahlen(self):
        for f in ("28.03.2027", "28.3.2027", "28. 3. 2027", "28/03/2027", "28-03-2027", "28-3-2027", "28.03.27", "28.03.",
                  "2027-03-28", "2027/03/28", "2027.03.28.", "2027. 03. 28."):
            self.assertEqual([x[2] for x in live.daten_im_text(f"maluma {f} halle", date(2026, 12, 26))],
                             [date(2027, 3, 28)], f)
        for f in ("tel. 0211-28-03-2027", "28-03-20271", "1-28-03-2027", "28-13-2027", "1/2027/03/28", "2027/03/281"):
            self.assertEqual(live.daten_im_text(f, date(2026, 12, 26)), [], f)

    def test_mehrere_tage_mit_englischer_endung(self):
        for f in ("12th & 13th June 2027", "12th - 13th June 2027", "12th and 13th of June 2027", "June 12th & 13th, 2027"):
            self.assertEqual({x[2] for x in live.daten_im_text(live.norm(f), date(2026, 12, 26))},
                             {date(2027, 6, 12), date(2027, 6, 13)}, f)

    def test_was_im_fund_steht(self):
        """Fehlt auf der Seite etwas, kommt es aus portale.json, und umgekehrt geht die Seite vor."""
        def ort(html, **q):
            (f,), _ = self.funde(html, **q)
            return f.stadt, f.land, f.halle
        self.assertEqual(ort("<li>12.07.2027 Maluma</li>"), ("Berlin", "Deutschland", "Halle X"))
        self.assertEqual(ort("<li>12.07.2027 Maluma</li>", halle=False), ("Berlin", "Deutschland", ""))
        skript = '<script>{"title": "Maluma", "startDate": "2027-07-12"}</script>'
        self.assertEqual(ort(skript), ("Berlin", "Deutschland", "Halle X"))
        self.assertEqual(ort(skript, halle=False), ("Berlin", "Deutschland", ""))
        for land in ("DE", "de", "Germany", "Deutschland", {"name": "Germany"}, None, ""):
            self.assertEqual(ort(ld(land=land)), ("Köln", "Deutschland", "Arena"), land)
        self.assertEqual(ort(ld(land="United Kingdom")), ("Köln", "Großbritannien", "Arena"))
        for location in (None, "Arena", [None, "Arena"], {"name": "", "address": "Berlin"}, {"address": ["x", None]}):
            self.assertEqual(ort(ld(location=location))[:2], ("Berlin", "Deutschland"), location)

    def test_strukturierte_daten_in_allen_formen(self):
        for felder in ({"@type": "Festival"}, {"@type": ["Event", "Product"]}, {"@type": [None, "TheaterEvent"]},
                       {"name": "Latin Summer", "performer": {"name": "Maluma"}},
                       {"name": "Latin Summer", "performer": ["Abba", "Maluma"]},
                       {"name": None, "performer": [{"name": "Maluma"}, None]},
                       {"startDate": "2027-04-30", "endDate": "2027-05-01"}):  # läuft noch bis heute
            self.assertEqual([f.kuenstler for f in self.funde(ld(**felder))[0]], ["maluma"], felder)
        for felder in ({"@type": "Article"}, {"startDate": None}, {"startDate": "bald", "endDate": "2027-07-01"},
                       {"startDate": "2027-04-29", "endDate": "2027-04-30"}):
            self.assertEqual(self.funde(ld(**felder))[0], [], felder)
        for ende, bis in (("2027-07-02T01:00", ""), ("2027-07-03", "2027-07-03"), (None, "")):
            self.assertEqual(self.funde(ld(endDate=ende))[0][0].bis, bis, ende)

    def test_party_mit_dem_namen_dahinter_ist_unklar(self):
        for html in ("<li>9.7.2027 Tribute Maluma</li>", ld(name="Tribute Maluma"),
                     '<script>{"title": "Tribute Maluma", "startDate": "2027-07-09"}</script>'):
            (f,), _ = self.funde(html)
            self.assertEqual((f.info, f.feier), (live.VIELLEICHT, False), html)

    def test_abstand_entscheidet_was_zusammengehoert(self):
        for html, tage in (
                ("Maluma 12.07.2027" + " " + "20:00 " * 6 + "13.07.2027", ["2027-07-12"]),  # zu weit weg für eine Reihe
                ("Maluma 3 - 9 et 12 juillet 2027", ["2027-07-09", "2027-07-12"]),
                ("Maluma 2 en 12 juli 2027", ["2027-07-12"]),
                ("Maluma 1 to 20 July 2027", ["2027-07-20"])):
            with self.subTest(html):
                self.assertEqual([f.datum for f in self.funde(html)[0]], tage)

    def test_strukturierte_daten(self):
        (f,), _ = self.funde(ld())
        self.assertEqual((f.kuenstler, f.datum, f.stadt, f.land, f.sicher),
                         ("maluma", "2027-07-01", "Köln", "Deutschland", True))

    def test_nur_gebiet_zukunft_und_nicht_abgesagt(self):
        for html in (ld(land="CO"), ld(land={"name": "Mexico"}), ld(datum="2027-04-01"), ld(name="Malumania"),
                     ld(eventStatus="https://schema.org/EventCancelled")):
            self.assertEqual(self.funde(html), ([], []), html)

    def test_kaputtes_json_stoert_nicht(self):
        self.assertEqual(len(self.funde('<script type="application/ld+json">{kaputt</script>' + ld())[0]), 1)

    def test_fremde_adresse_kann_nichts_steuern(self):
        for u, soll in (("/e?a=1&b=%20#x", "https://halle.de/e?a=1&b=%20#x"), ("/köln", "https://halle.de/k%C3%B6ln"),
                        ("/e\x1b[2J\x9b", "https://halle.de/e%1B[2J%C2%9B"),
                        ("/e> [x](https://b.de)", "https://halle.de/e%3E%20[x](https://b.de)"),
                        ("/" + "a" * 3000, HALLE["url"]), ("http://a.de/", HALLE["url"]),
                        ("javascript:1", HALLE["url"]), ("https://[", HALLE["url"]), (None, HALLE["url"])):
            (f,), _ = self.funde(ld(url=u))
            self.assertEqual(f.url, soll)

    def test_text_mit_datum(self):
        for t in ("12.07.2027", "12. Juli 2027", "July 12, 2027", "12 de julio de 2027", "12 juillet 2027",
                  "2027-07-12", "12.07.27", "12/07/2027", "Fr., 12. Juli '27 20:15 Uhr", "Sa, 12. Jul. 2027 | 20:00 Uhr"):
            (f,), h = self.funde(f"<li><b>{t}</b> <a>MALUMA</a></li>")
            self.assertEqual((f.datum, f.sicher, f.info, h), ("2027-07-12", False, "", []), t)

    def test_text_ohne_jahr(self):
        for t, d in (("12.07.", "2027-07-12"), ("Sa 12. Juli", "2027-07-12"), ("Jul 12", "2027-07-12"),
                     ("01.05.", "2027-05-01"), ("12.07. 20:00", "2027-07-12"), ("12.07.20:00", "2027-07-12"),
                     ("16Jan.", "2028-01-16"), ("29.02.", "2028-02-29")):
            (f,), _ = self.funde(f"<li>{t} Maluma, 20.00 Uhr</li>")
            self.assertEqual((f.datum, f.geschaetzt), (d, True), t)
            self.assertIn("Jahr geschätzt", f.info)

    def test_gerade_vorbei_wird_nicht_naechstes_jahr(self):
        for t in ("30.04.", "3 avril", "12 mrt"):
            self.assertEqual(self.funde(f"<li>{t} Maluma</li>"), ([], ["maluma"]), t)
        # auch über den Jahreswechsel: am 2. Januar ist der 28.12. vorbei
        self.assertEqual(live.auswerten("28.12. Maluma", self.NAMEN, self.Q, date(2027, 1, 2))[0], [])

    def test_wochentag_legt_das_jahr_fest(self):
        for t, d in (("Mo 03.04.", "2028-04-03"), ("Monday 3 April", "2028-04-03")):
            self.assertEqual([f.datum for f in self.funde(t + " Maluma")[0]], [d], t)
        for t in ("Sa 02.01.", "Fr., 30.10."):  # 2.1.2027 und 30.10.2026
            self.assertEqual(self.funde(t + " Maluma"), ([], ["maluma"]), t)

    def test_kein_datum(self):
        for t in ("20.00 Uhr", "12 Marktplatz", "Version 3.12", "31.02.", "Straße des 17. Juni 135,", "DJ Set 22:00",
                  "Set 2", "Mai 20 Uhr", "Juli 27", "Jul 12:30"):
            self.assertEqual(self.funde(f"{t} Maluma"), ([], ["maluma"]), t)

    def test_zahl_vor_englischem_datum(self):
        for t in ("From £35 March 13, 2028", "19:30 Mar 13, 2028", "Doors 7 March 13, 2028"):
            self.assertEqual([f.datum for f in self.funde(t + " Maluma")[0]], ["2028-03-13"], t)
        self.assertEqual([f.datum for f in self.funde("19:30 Jul 13 Maluma")[0]], ["2027-07-13"])

    def test_datum_vom_eigenen_eintrag(self):
        for t in ("<li>12.07. 20:00 Uhr Maluma</li><li>13.07. 20:00 Uhr Abba</li>",
                  "<li>12.07.2027 20:00 Uhr Maluma<li>13.07.2027 20:00 Uhr Abba",
                  "<li>12.07. Maluma</li><li>14.08.2027 Abba</li>",
                  "<li>Jul 11, 2027 Abba 19:30</li><li>Jul 12, 2027 Maluma 19:30</li>",
                  "<div><div><i>12.07.</i><img><p>Einlass 19 Uhr</p><h3>Maluma</h3></div>"
                  "<div><i>13.07.2027</i><h3>Abba</h3></div></div>",
                  "<div><h3>Abba</h3><b>11.07.</b></div><div><h3>Maluma</h3><p>Pop, Reggaeton</p><b>12.07.</b></div>",
                  "<p>12.07. 20:00 <b>Maluma</b><br>13.07. 20:00 <b>Abba</b></p>",
                  "<p>Stand: 01.04.2027</p><p>12.07. Maluma</p>"):
            self.assertEqual([f.datum for f in self.funde(t)[0]], ["2027-07-12"], t)

    def test_mehrere_tage_mit_einem_monat(self):
        for t in ("7. und 8. Juli 2027", "7. bis 8. Juli 2027", "del 7 al 8 de jul. 2027", "7 y 8 de julio de 2027",
                  "7 - 8 Jul 2027", "07./08.07.2027", "07.-08.07.2027", "7 & 8 July 2027", "7 et 8 juillet 2027",
                  "July 7 - 8, 2027", "Mi 7. + Do 8. Juli 2027", "del 7 al 8 de jul. 21:00h", "July 7-8", "7 en 8 juli 2027"):
            for html in (f"<li>{t} <b>Maluma</b></li>", f"<li><b>Maluma</b> {t}</li>"):
                self.assertEqual([f.datum for f in self.funde(html)[0]], ["2027-07-07", "2027-07-08"], html)
        for t, tage in (("del 26 al 28 de julio 2027", "26 27 28"), ("7, 8 y 9 de julio 2027", "07 08 09"),
                        ("7 y 14 de julio 2027", "07 14"), ("1. bis 14. Juli 2027", "01 14")):
            self.assertEqual([f.datum[8:] for f in self.funde(f"<li>Maluma {t}</li>")[0]], tage.split(), t)

    def test_zahl_vor_dem_datum_ist_kein_tag(self):
        for t in ("Saal 2 - 14. Juli 2027", "Halle 7, 14. Juli 2027", "20:00 - 14. Juli 2027", "£7 - 14 July 2027",
                  "19 - 14. Juli 2027", "14 July 2027 - 20 Uhr", "July 14 - 8pm", "July 14 - 18:00"):
            self.assertEqual([f.datum for f in self.funde(f"<li>Maluma {t}</li>")[0]], ["2027-07-14"], t)

    def test_mehrere_tage_bleiben_beim_eigenen_eintrag(self):
        html = "<li>del 5 al 6 de jul. 2027 Abba</li><li>del 7 al 8 de jul. 2027 Maluma</li><li>9 y 10 jul 2027 Queen</li>"
        self.assertEqual([f.datum for f in self.funde(html)[0]], ["2027-07-07", "2027-07-08"])
        self.assertEqual(self.funde("<li>del 7 al 8 de jul. 2027 Maluma, abgesagt</li>")[0], [])

    def test_party_und_feature_im_text(self):
        for t, feier in (("¡Wepa! A Tribute to Maluma Party", True), ("Maluma Night", True), ("Maluma – Party", True),
                         ("Maluma 20:00 Uhr Abba Party", False), ("Abba (feat. Maluma)", False), ("Maluma", False)):
            (f,), *_ = self.funde(f"<li>9.7.2027 {t}</li>")
            self.assertEqual("Party" in f.info, feier, t)
        (f,), *_ = self.funde("<li>9.7.2027 Maluma, danach Maluma Party</li>")
        self.assertEqual(f.info, "")
        for t in ("Abba, bekannt durch ’Hawái’ (feat. Maluma & Queen)", "Abba mit 'Hawái' (ft. Queen, Maluma)"):
            self.assertEqual(self.funde(f"<li>9.7.2027 {t}</li>")[:2], ([], []), t)

        for html in ("<li>9.7.2027 <h3>„Latin Summer“ (feat. Maluma)</h3></li>", '<li>9.7.2027 "Latin" (ft. Maluma)</li>',
                     ld(name='"Latin Summer" (feat. Maluma)', datum="2027-07-09")):
            self.assertEqual([f.datum for f in self.funde(html)[0]], ["2027-07-09"], html)
        self.assertEqual(self.funde("<li>9.7.2027 Abba, bekannt durch <em>’Hawái’</em> (feat. Maluma)</li>")[0], [])

    def test_zahlen_neben_dem_datum_sind_keine_abende(self):
        for t, tage in (("Maluma Jul 9 - 18+", [9]), ("Maluma July 9 - 16 years and over", [9]),
                        ("Maluma Halle 4 - 8. Juli 2027", [8]), ("Maluma, Theater 11 – 12. Juli 2027", [12]),
                        ("Maluma Halle 7. - 8. Juli 2027", [7, 8]), ("Maluma Jul 9 - 10", [9, 10]),
                        ("Maluma Halle 7 und 8. Juli 2027", [7, 8]), ("Maluma July 7+8+9, 2027", [7, 8, 9]),
                        ("Maluma July 7 + 8 + 9, 2027", [7, 8, 9]), ("Maluma July 7 - 8 - 20 Euro", [7, 8]), ("Maluma February 29 + 30, 2027", [29]),
                        ("Maluma Jul 9 - 18+ 20:00", [9]), ("Maluma June 29 + 30 + 31", [29, 30]),
                        ("Maluma Columbia Theater 4 - 6. Juli 2027", [4, 5, 6]),
                        ("Maluma Max-Schmeling-Halle 4 - 6. Juli 2027", [4, 5, 6])):
            self.assertEqual([int(f.datum[-2:]) for f in self.funde(f"<li>{t}</li>")[0]], tage, t)

    # Schreibweisen von den Programmseiten der Clubs, der Name jeweils ersetzt
    PARTYS = ("A Tribute to Maluma Party", "Maluma Songs & Coded Artists", "Maluma Party", "Maluma-Party 2027", "Maluma Tribute UK", "Maluma Night",
              "Die grosse Maluma Tribute Party", "The Big 80s & Maluma Party", "Maluma Partynacht",
              "Hommage an Maluma", "One Step Closer – A Tribute to Maluma", "A Night about Adele & Maluma Night",
              "A Night About Maluma", "Candlelight: The Best of Maluma", "Homenaje a Maluma", "Maluma's Night",
              "Maluma Coverband", "Eine Party mit Hits von Maluma. Maluma Party")
    KONZERTE = ("Maluma", "Maluma + Aftershowparty", "Maluma – Party Tour 2027", "Maluma Party Tour", "Maluma Night 2",
                "Maluma Night Shift Tour", "Maluma: Eine Nacht", "Maluma – Nacht", "One Night with Maluma",
                "Maluma & Party", "Maluma: A Tribute to Queen", "Maluma Tribute to Queen", "Maluma, danach Maluma Party",
                "Tribute Maluma", "Die Hits von Maluma", "Maluma Party-Tour 2027", "Maluma Partytour", "Maluma Night - Tour 2027",
                "Maluma Night-Tour", "Maluma Night II", "Maluma Night #2", "Maluma Tribute for Shakira")

    def test_nur_eindeutige_partys_sind_still(self):
        for titel, still in [(t, True) for t in self.PARTYS] + [(t, False) for t in self.KONZERTE]:
            skript = json.dumps({"title": titel, "startDate": "2027-07-09T20:00", "description": "Maluma, Maluma!"})
            for html in (f"<li><p>9.7.2027</p><h3>{titel}</h3></li>", ld(name=titel, datum="2027-07-09T20:00"),
                         f"<script>{skript}</script>"):
                (f,), *_ = self.funde(html)
                self.assertEqual((f.datum, f.feier), ("2027-07-09", still), html)

    def test_tag_nach_party_ist_keine_nummer(self):
        for t, still in (("Night 8. Juli 2027", True), ("Party 9.7.2027", True), ("Night 8 July 2027", True),
                         ("Night 2 18.7.2027", False), ("Night 2, 8. Juli 2027", False), ("Night 2 May 8, 2027", False),
                         ("Night: World Tour 18.7.2027", False), ("Night (World Tour) 18.7.2027", False),
                         ("Night of the Stars Tour 18.7.2027", False)):
            (f,), *_ = self.funde(f"<li>Maluma {t}</li>")
            self.assertEqual(f.feier, still, t)

    def test_schild_neben_dem_namen_macht_keine_party(self):
        for html in ("<li>9.7.2027 <h3>Maluma</h3><span>Party</span></li>",
                     "<li><span>Tribute to</span><h3>Maluma</h3> 9.7.2027</li>",
                     "<li>9.7.2027 <h3>Maluma</h3></li><li>Party 10.7.2027</li>"):
            self.assertFalse(self.funde(html)[0][0].feier, html)
        # Umgekehrt gehört „Tour“ aus dem nächsten Eintrag nicht zur Party
        (f,), *_ = self.funde("<li>9.7.2027 <h3>Maluma Party</h3></li><li>Europa Tour, Abba 10.7.2027</li>")
        self.assertTrue(f.feier)

    def test_konzert_geht_vor_party_am_selben_abend(self):
        party = "<li>9.7.2027 <h3>Maluma Party</h3></li>"
        for mehr in ("<li>9.7.2027 <h3>Maluma</h3></li>", ld(datum="2027-07-09T20:00"),
                     '<script>{"title": "Maluma live", "startDate": "2027-07-09T20:00"}</script>'):
            (f,), *_ = self.funde(party + mehr)
            self.assertFalse(f.feier, mehr)
        (f,), *_ = self.funde(ld(name="Maluma Party", datum="2027-07-09T20:00", performer={"name": "Maluma"}))
        self.assertFalse(f.feier)

    def test_monat_als_ueberschrift(self):
        html = ("<h2>Juni 2027</h2><p>Freitag 11</p><p>Abba 20:00 Uhr</p><h2>Juli 2027</h2><div><p>Freitag 09</p>"
                "<p>Maluma 20:00 Uhr</p></div><div><p>Sa 10</p><p>Queen</p></div>")
        self.assertEqual([(f.datum, f.geschaetzt) for f in self.funde(html)[0]], [("2027-07-09", False)])
        for t in ("Montag 09", "Freitag 09 Uhr", "Freitag 09:00", "Freitag 32"):  # Wochentag falsch oder kein Tag
            self.assertEqual(self.funde(f"<h2>Juli 2027</h2><li>{t} Maluma</li>")[0], [], t)
        html = "<h2>Juli 2027</h2><li>Fr 09.07.2027 Maluma</li><li>Fr 16. Juli Maluma</li>"
        self.assertEqual([f.datum for f in self.funde(html)[0]], ["2027-07-09", "2027-07-16"])

    def test_programm_in_skripten(self):
        def satz(titel, tag, **mehr):
            return {"id": 1, "start_time": tag, "presale_date": "2027-06-01T10:00", "title": titel,
                    "genres": [{"name": "Pop"}], **mehr}
        saetze = [satz("Abba", "2027-07-11T19:00"), satz('MALUMA "live"', "2027-07-12T19:00:00+00:00"),
                  satz("Abba", "2027-07-13T19:00")]
        roh = json.dumps({"events": saetze})
        for skript in (roh, f"push([1,{json.dumps(roh)}])"):
            (f,), hinweise = self.funde(f"<script>{skript}</script>")
            self.assertEqual((f.datum, f.sicher, hinweise), ("2027-07-12", False, []), skript)
        (f,), _ = self.funde(f"<script>{json.dumps(satz('Maluma', '2027-07-11T22:00:00.000Z'))}</script>")
        self.assertEqual(f.datum, "2027-07-12")  # Mitternacht in Deutschland
        for s in (satz("Maluma", "2027-07-12", cancelled=True), satz("Maluma", "2027-04-12"),
                  {"title": "Maluma", "presale_start": "2027-07-12"}, {"title": "Maluma", "startSale": "2027-07-12"}):
            self.assertEqual(self.funde(f"<script>{json.dumps(s)}</script>"), ([], []), s)

    def test_reines_json(self):
        roh = json.dumps({"dates": [
            {"title": t, "date": {"opening_time": None, "starting_time": f"2027-07-{n}T20:00:00.000Z"}}
            for t, n in (("ABBA", 11), ("MALUMA", 12), ("Queen", 13))]})
        funde, _, gesehen = live.auswerten(roh, self.NAMEN, self.Q, JETZT.date())
        self.assertEqual(([f.datum for f in funde], gesehen), (["2027-07-12"], 3))

    def test_html_als_json_text(self):
        (f,), _ = self.funde(json.dumps("<div><h3>Maluma</h3><p>12. Juli 2027</p></div>"))
        self.assertEqual(f.datum, "2027-07-12")

    def test_programm_in_links(self):
        for ziel in ("/event/maluma-live-12-07-2027", "/event/maluma-2027-12-07-2027",
                     self.Q["url"] + "/maluma-2027-07-12/?a=1"):
            self.assertEqual([f.datum for f in self.funde(f'<a href="{ziel}">Maluma</a>')[0]], ["2027-07-12"], ziel)
        self.assertEqual(self.funde('<a href="/abba-12-07-2027">Tickets</a><a href="/maluma">x</a>'), ([], []))
        self.assertEqual(self.funde('<a href="https://andere-halle.de/maluma-12-07-2027">x</a>'), ([], []))
        self.assertEqual(self.funde('<a href="/maluma-31-02-2027">x</a>'), ([], []))

    def test_nur_datum_in_der_naehe(self):
        self.assertEqual(self.funde("Maluma " + "x " * 100 + "12.07.2027"), ([], ["maluma"]))
        self.assertEqual(len(self.funde("Maluma " + "x " * 40 + "12.07.2027")[0]), 1)

    def test_tief_verschachtelte_seite(self):
        self.assertEqual(len(self.funde("<div>" * 50000 + "12.07.2027 Maluma" + "</b>" * 50000)[0]), 1)

    def test_datum_mit_jahr_geht_vor(self):
        self.assertEqual([f.datum for f in self.funde("03.06. Maluma 12.07.2027")[0]], ["2027-07-12"])

    def test_zahl_erkannter_termine(self):
        def n(html):
            return live.auswerten(html, self.NAMEN, self.Q, JETZT.date())[2]
        self.assertEqual(n("<p>1.6.2027 Abba</p><p>2.6.2027 Queen</p><p>1.1.2020 alt</p>"), 2)
        self.assertEqual(n(ld(name="Andere", land="US")), 1)
        self.assertEqual(n("<div id=app></div>"), 0)
        self.assertEqual(n("<div id=app></div>Aktuelles vom 28. April"), 0)
        self.assertEqual(n("1.6.2027 Abba 1.6.2027 Queen"), 1)
        self.assertEqual(n(ld(datum="2020-01-01")), 0)
        self.assertEqual(n(ld(datum="2027-04-30", endDate="2027-05-02")), 1)
        self.assertEqual(n(ld() + "<p>1.6.2027 A</p><p>2.6.2027 B</p>"), 2)

    def test_mehrere_termine_eines_kuenstlers(self):
        tage = ["2027-07-12", "2027-07-13"]
        for t in ("Maluma 12.07.2027 + 13.07.2027 Zusatzkonzert", "Maluma 12.07. und 13.07.2027",
                  "Mo 12.07.2027, 20:00 Uhr | Di 13.07.2027, 20:00 Uhr Maluma",
                  "Maluma <time>12.07.2027</time> <time>13.07.2027</time>",
                  ld(datum="2027-07-12") + "Maluma 12.07.2027, 13.07.2027"):
            self.assertEqual([f.datum for f in self.funde(f"<li>{t}</li><li>14.07.2027 Abba</li>")[0]], tage, t)
        # Nur der ausgezeichnete Termin stand bisher da, der zweite Eintrag ging verloren
        funde, _ = self.funde(ld(datum="2027-07-12") + "<li>Maluma 12.07.2027</li><li>Maluma 13.07.2027</li>")
        self.assertEqual([(f.datum, f.sicher) for f in funde], [(tage[0], True), (tage[1], False)])
        funde, _ = self.funde('<li>Maluma 12.07.2027</li><a href="/maluma-13-07-2027">x</a>')
        self.assertEqual([f.datum for f in funde], tage)

    def test_jahr_der_reihe_ueber_silvester(self):
        self.assertEqual([f.datum for f in self.funde("Maluma 30.12. und 02.01.2028")[0]], ["2027-12-30", "2028-01-02"])

    def test_verworfenes_kommt_nicht_ueber_den_text(self):
        for html in (ld(land="CO"), ld(eventStatus="https://schema.org/EventCancelled")):
            self.assertEqual(self.funde(html + "<li>Maluma 01.07.2027</li>"), ([], []), html)

    def test_absage_im_text(self):
        liste = "<ul><li><b>Maluma</b> 01.07.2027{}</li><li><b>Pritam</b> 02.07.2027{}</li></ul>"
        for wort in (" ABGESAGT", "<div>Cancelled</div>", "<span>entfällt</span>"):
            funde, hinweise = self.funde(liste.format(wort, ""))
            self.assertEqual(([f.kuenstler for f in funde], hinweise), (["pritam"], ["maluma"]), wort)
            self.assertEqual([f.kuenstler for f in self.funde(liste.format("", wort))[0]], ["maluma"], wort)
        # Über einen Link kommt das abgesagte Konzert nicht zurück
        self.assertEqual(self.funde("<li>Maluma 01.07.2027 abgesagt <a href='/e/maluma-01-07-2027'>mehr</a></li>")[0], [])
        # Gehört die Absage nicht klar dazu, wird lieber gemeldet
        for html in ("Maluma 01.07.2027 abgesagt Pritam 02.07.2027", "<li>Maluma 01.07.2027, nicht abgesagt</li>",
                     "<li>Maluma 01.07.2027 abgesagte Termine siehe unten</li>"):
            self.assertIn("maluma", [f.kuenstler for f in self.funde(html)[0]], html)

    def test_viele_absagen_bremsen_nicht(self):
        class Zaehler(list):
            gelesen = 0

            def __iter__(self):
                for x in super().__iter__():
                    self.gelesen += 1
                    yield x

            def __getitem__(self, i):
                x = super().__getitem__(i)
                self.gelesen += len(x) if isinstance(i, slice) else 1
                return x

        s = live._Seite()
        s.feed("Maluma abgesagt 01.07.2027 " * 500)
        alle = Zaehler(live.daten_im_text(s.text(), JETZT.date()))
        live.funde_text(s, s.text(), alle, self.NAMEN, self.Q, JETZT.date())
        self.assertLess(alle.gelesen, 500 * 150)  # je Absage nur die Daten in der Nähe, nicht alle der Seite

    def test_absage_in_skripten(self):
        for feld, n in (('"status":"cancelled"', 0), ('"eventStatus":"https://schema.org/EventCancelled"', 0),
                        ('"isCanceled":true', 0), ('"status":"onsale"', 1), ('"status":"not cancelled yet"', 1)):
            html = '<script>x={"title":"Maluma","startDate":"2027-07-01T20:00",%s}</script>' % feld
            self.assertEqual(len(self.funde(html)[0]), n, feld)

    def test_mitternacht_in_utc(self):
        for d, soll in (("2027-06-30T22:00:00Z", "2027-07-01"), ("2027-07-01T20:00:00+01:00", "2027-07-01"),
                        ("2027-07-01", "2027-07-01")):
            self.assertEqual([f.datum for f in self.funde(ld(datum=d))[0]], [soll], d)

    def test_party_ist_nicht_sicher(self):
        for name, sicher in (("Maluma Party – Reggaeton", False), ("Tribute to Maluma", False),
                             ("Maluma-Partynacht", False), ("Maluma: Loco X Volver World Tour", True)):
            (f,), _ = self.funde(ld(name=name))
            self.assertEqual((f.sicher, "bitte prüfen" in f.info), (sicher, not sicher), name)

    def test_datum_mit_jahr_vorne(self):
        # Ungarische Schreibweise: weder der 3. September noch das Datum des Eintrags davor
        funde, _, n = live.auswerten("<li>zene 2027. 05. 03. péntek Nox</li><li>zene 2027. 09. 03. kedd Maluma</li>",
                                     {"maluma": "Maluma"}, self.Q, JETZT.date())
        self.assertEqual([(f.datum, f.geschaetzt) for f in funde], [("2027-09-03", False)])
        self.assertEqual(n, 2)

    def test_festival_name_im_line_up_reicht(self):
        fest = {**self.Q, "halle": False, "name": "Fest", "datum": "2027-07-08", "bis": "2027-07-10"}
        namen = {"maluma": "Maluma", "bunny": "Bad Bunny"}
        funde, hinweise, _ = live.auswerten("<p>Seit 12.05.2027: Maluma</p><p>08.-10.07.2027</p>" + VIEL, namen, fest,
                                            JETZT.date())
        self.assertEqual([(f.kuenstler, f.datum, f.bis, f.sicher) for f in funde],
                         [("maluma", "2027-07-08", "2027-07-10", False)])
        self.assertEqual(hinweise, [])
        # Nach dem Festival steht das alte Line-up oft noch monatelang da
        self.assertEqual(live.auswerten("<p>Maluma</p>" + VIEL, namen, fest, date(2027, 7, 11))[0], [])

    def test_festival_nur_das_richtige_jahr(self):
        fest = {**self.Q, "halle": False, "name": "Fest", "datum": "2027-07-08", "bis": "2027-07-10"}
        for html, gefunden in (
                ("Line-up 2027: Maluma", True), ("Maluma © 2026 Fest", True), ("Maluma, 8.7.27", True),
                ("Line-up 2026: Maluma", False), ("Maluma, 9.7.26", False), ("Maluma © 2027 Fest, Juli 2026", False),
                ("Line-up 2027 folgt. Rückblick 2024: Drake, Maluma", False),
                ("Rückblick 2024: Maluma. Line-up 2027: Maluma", True),
                ("Fest 2027. News 15.12.2026: Maluma kommt", True)):
            funde, hinweise, _ = live.auswerten(f"<p>{html}</p>{VIEL}", {"maluma": "Maluma"}, fest, JETZT.date())
            self.assertEqual((len(funde), hinweise), (1, []) if gefunden else (0, ["maluma"]), html)

    def test_festival_ohne_text_ist_ein_fehler(self):
        with self.assertRaises(ValueError):
            live.auswerten("<div id=app></div>", {"maluma": "Maluma"}, {**self.Q, "datum": "2027-07-08"}, JETZT.date())

    def test_jahr_der_ueberschrift_gehoert_nicht_zum_tag(self):
        for tag, soll in (("12.06.", "2027-06-12"), ("30.06.", "2027-06-30")):
            funde, _ = self.funde(f"<h2>Programm Herbst 2027.</h2><ul><li>{tag} Maluma</li></ul>")
            self.assertEqual([f.datum for f in funde], [soll], tag)

    def test_festival_aus_der_quellenliste(self):
        kat = {"art": "festival", "eintraege": [{"name": "Fest", "url": "https://fest.de/", "stadt": "Köln",
               "land": "Deutschland", "datum_iso": "2027-07-08", "datum_bis": "2027-07-10"}]}
        q = live.quellenliste(mock.Mock(kuenstler={}), {"portale": [kat]})[0]
        self.assertEqual((q["datum"], q["bis"], q["halle"]), ("2027-07-08", "2027-07-10", False))

    def test_text_ohne_datum_ist_nur_hinweis(self):
        self.assertEqual(self.funde("<p>Maluma kommt</p>"), ([], ["maluma"]))
        self.assertEqual(self.funde("<script>var a='Maluma'</script>"), ([], []))

    def test_ueberschrift_mit_monat_gibt_das_jahr(self):
        # JETZT ist im Mai 2027: Ohne die Überschrift wäre der 19. April gerade erst vorbei
        html = "<h2>April 2028</h2><div><p>19 Apr.</p><p>Maluma</p></div>"
        self.assertEqual([(f.datum, f.geschaetzt) for f in self.funde(html)[0]], [("2028-04-19", False)])
        self.assertEqual(self.funde("<h2>April 2027</h2><div><p>19 Apr.</p><p>Maluma</p></div>")[0], [])
        self.assertEqual(self.funde("<h2>März 2028</h2><div><p>19 Apr.</p><p>Maluma</p></div>")[0], [])

    def test_reihenfolge_gibt_das_jahr(self):
        html = "<li>28 Jan Abba</li><li>19 Apr Maluma</li>"  # Januar liegt schon im nächsten Jahr
        self.assertEqual([(f.datum, f.geschaetzt) for f in self.funde(html)[0]], [("2028-04-19", True)])
        self.assertEqual(self.funde("<li>19 Apr Maluma</li><li>20 Juni Abba</li>")[0], [])  # steht nur noch da
        self.assertEqual(self.funde("<li>20 Juni Abba</li><li>19 Apr Maluma</li>")[0], [])  # zu weit auseinander

    def tour(self, html):
        return [(f.datum, f.stadt, f.land) for f in self.funde(VIEL + html, portal=False, halle=False, stadt="", land="",
                                                               tour="maluma")[0]]

    def test_tourliste(self):
        html = """<table><tr><td>22 abril 2028</td><td>Santiago, Chile</td><td>Santander Arena</td></tr>
            <tr><td>? ??</td><td>Berlín, Alemania</td></tr><tr><td>12 julio 2027</td><td>Madrid, España</td></tr>
            <tr><td>Sa. 17.07.2027</td><td>Zürich</td><td>Hallenstadion</td></tr>
            <tr><td>20.07.2027</td><td>Trier, Deutschland</td></tr><tr><td>21.07.2027</td><td>Valencia, Venezuela</td></tr>
            <tr><td>22.07.2027</td><td>Birmingham, AL</td></tr><tr><td>1.4.2027</td><td>Wien</td></tr>
            <tr><td>24.07.2027</td><td>Paris</td><td>abgesagt</td></tr></table>"""
        self.assertEqual(self.tour(html), [("2027-07-12", "Madrid", "Spanien"), ("2027-07-17", "Zürich", "Schweiz"),
                                           ("2027-07-20", "Trier", "Deutschland")])
        self.assertEqual(self.tour("<li>12.07. + 13.07.2027 Köln</li>"),
                         [("2027-07-12", "Köln", "Deutschland"), ("2027-07-13", "Köln", "Deutschland")])
        self.assertEqual(self.tour("<li>12. Juli Madrid</li>"), [])  # ohne Jahr kann es eine alte Tour sein
        with self.assertRaises(ValueError):
            self.funde("<p>Loading</p>", portal=False, tour="maluma")

    def test_orte_neben_hallen_und_kuerzeln(self):
        def orte(text):
            return [o[2] for o in live.orte_im_text(live.norm(text))]
        for text in ("Paris, La Défense Arena", "Manchester - Co-op Live", "Berlin, im Tempodrom", "Köln, DE",
                     "London, Newham", "Bratislava, SK", "Valletta, MT", "Berlin – ab 20 Uhr",
                     "Hamburg, in der Barclays Arena"):
            self.assertEqual(len(orte(text)), 1, text)
        for text in ("Birmingham, AL", "Paris, TX", "London, ON", "Manchester, NH", "Valencia, Venezuela",
                     "Newcastle, AU", "Rochester – London, New York"):
            self.assertEqual(orte(text), [], text)

    def test_tourliste_nur_mit_kennzeichen(self):
        class R:
            kuenstler = {"maluma": {"quellen": [{"name": "Tour", "url": "https://m.de/tour", "tourliste": True},
                                                {"name": "Presse", "url": "https://p.de/a"}]}}
            name = staticmethod(str)
        self.assertEqual([q["tour"] for q in live.quellenliste(R, {})], ["maluma", ""])

    def test_stadt_bei_veranstaltern(self):
        html = """<table><tr><td>23.07.27</td><td>Maluma</td><td>Leipzig</td><td>DE</td></tr>
            <tr><td>24.07.27</td><td>Abba</td><td>Hamburg</td></tr><tr><td>25.07.27</td><td>Maluma</td><td>Wien</td></tr>
            <tr><td>26.07.27</td><td>Maluma</td><td>Kleinstadt</td></tr></table>"""
        orte = [(f.datum, f.stadt, f.land) for f in self.funde(html, stadt="", land="", halle=False)[0]]
        self.assertEqual(orte, [("2027-07-23", "Leipzig", "Deutschland"), ("2027-07-25", "Wien", "Österreich"),
                                ("2027-07-26", "", "")])
        self.assertEqual({f.stadt for f in self.funde(html)[0]}, {HALLE["stadt"]})  # eine Halle steht fest

    def test_artikel_zaehlt_text_nicht(self):
        self.assertEqual(self.funde("Maluma 12.07.2027 Bogotá", portal=False), ([], []))


class Abrufen(Basis):
    def test_gesperrte_seiten(self):
        for u in ("https://www.songkick.com/x", "https://www.axs.com/uk", "https://help.ticketmaster.co.uk/",
                  "https://www.eventim.de/", "https://ra.co/", "https://x.com/a"):
            self.assertTrue(live.sperrgrund(u), u)
        for u in ("https://www.uber-arena.de/", "https://www.eventimapollo.com/", "https://www.theo2.co.uk/"):
            self.assertEqual(live.sperrgrund(u), "", u)

    def grund(self):
        with self.assertRaises(live.NichtErlaubt) as c:
            live.abrufen(HALLE["url"], {}, {})
        return str(c.exception)

    def test_robots_gilt(self):
        self.seiten["https://halle.de/robots.txt"] = "User-agent: *\nDisallow: /programm"
        self.assertIn("robots.txt", self.grund())
        self.assertNotIn(HALLE["url"], self.abrufe)
        self.seiten["https://halle.de/robots.txt"] = (503, {}, "")
        self.assertIn("nicht lesbar", self.grund())

    def test_robots_regeln(self):
        for text, pfad, erlaubt in (
                ("User-agent: *\nDisallow: /*/events", "/de/events", False),
                ("User-agent: *\nDisallow: /*/events", "/events", True),
                ("User-agent: *\nDisallow: /*?q=", "/x?a=1&q=2", True),
                ("User-agent: *\nDisallow: /*?q=", "/x?q=2", False),
                ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf", False),
                ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf?x", True),
                ("User-agent: *\nDisallow: /$", "/", False),
                ("User-agent: *\nDisallow: /$", "/a", True),
                ("User-agent: *\nAllow: /\nDisallow: /de/", "/de/x", False),
                ("User-agent: *\nDisallow: /de/\nAllow: /de/x", "/de/x", True),
                ("User-agent: *\nDisallow: /a\nAllow: /a", "/a", True),
                ("User-agent: *\nDisallow: /köln", "/k%C3%B6ln", False),
                ("User-agent: *\nDisallow:", "/x", True),
                ("User-agent: a\nUser-agent: *\n\nDisallow: / # alles", "/x", False),
                ("User-agent: googlebot\nDisallow: /", "/x", True),
                ("User-agent: *\nDisallow: /\nUser-agent: Konzertradar-CLI\nAllow: /", "/x", True),
                ("", "/x", True)):
            self.assertIs(live.Regeln(text).erlaubt("https://halle.de" + pfad), erlaubt, (text, pfad))
        self.assertEqual(live.Regeln("User-agent: *\nCrawl-delay: 10").warten, 10)
        self.seiten["https://halle.de/robots.txt"] = "\ufeffUser-agent: *\nDisallow: /"
        self.assertIn("verbietet", self.grund())

    def pruefe_drei(self, alt, jetzt=JETZT):
        self.abrufe.clear()
        quellen = [{**HALLE, "url": f"https://halle.de/{i}", "halle": True, "portal": True} for i in range(3)]
        return live._pruefe_server(quellen, {"maluma": "Maluma"}, alt, jetzt, lambda s: None)

    def test_auch_fehler_nur_einmal_je_stunde(self):
        alt = self.pruefe_drei({})  # überall 404
        self.assertEqual(len(self.abrufe), 4)
        self.pruefe_drei(alt, JETZT.replace(minute=59))
        self.assertEqual(self.abrufe, [])
        self.pruefe_drei(alt, JETZT.replace(hour=13))
        self.assertEqual(len(self.abrufe), 4)

    def test_ablehnung_gilt_fuer_den_ganzen_server(self):
        for adresse, abrufe in (("https://halle.de/0", 2), ("https://halle.de/robots.txt", 1)):
            self.seiten = {adresse: (403, {}, "")}
            alt = self.pruefe_drei({})
            self.assertEqual(len(self.abrufe), abrufe, adresse)
            self.assertTrue(all("Pause 7 Tage" in a["text"] for a in alt.values()))
            alt.pop("https://halle.de/2")  # neue Quelle beim selben Server
            self.pruefe_drei(alt, datetime(2027, 5, 7))
            self.assertEqual(self.abrufe, [])
            self.pruefe_drei(alt, datetime(2027, 5, 9))
            self.assertTrue(self.abrufe)

    def test_weiterleitung_auf_gesperrte_seite(self):
        self.seiten[HALLE["url"]] = (302, {"Location": "https://www.eventim.de/x"}, "")
        self.assertIn("leitet weiter", self.grund())
        self.assertNotIn("https://www.eventim.de/x", self.abrufe)

    def test_hoechstens_einmal_je_stunde(self):
        self.seiten[HALLE["url"]] = ld()
        self.lauf([])
        self.lauf([])
        self.assertEqual(self.abrufe.count(HALLE["url"]), 1)
        self.jetzt = JETZT + live.MIN_ALTER
        self.assertIn("Köln", self.lauf([])[1])
        self.assertEqual(self.abrufe.count(HALLE["url"]), 2)

    def test_eigene_adresse_fuer_daten(self):
        q = {"name": "Halle", "url": HALLE["url"], "daten": "https://halle.de/d.json", "stadt": "Köln", "land": "",
             "halle": True, "portal": True, "grund": ""}
        self.seiten[q["daten"]] = json.dumps({"title": "Maluma", "start": "2027-07-12"})
        (a,) = live.pruefe([q], {"maluma": "Maluma"}, {}, JETZT).values()
        self.assertEqual((a["funde"][0]["datum"], a["funde"][0]["url"]), ("2027-07-12", HALLE["url"]))
        self.assertNotIn(HALLE["url"], self.abrufe)

    def verzeichnis(self, *pfade, namen=None):
        q = {"name": "Portal", "url": "https://halle.de/konzerte/", "daten": "https://halle.de/sitemap.xml", "stadt": "",
             "land": "", "halle": False, "portal": True, "grund": ""}
        self.seiten[q["daten"]] = (200, {"ETag": "a"}, '<?xml version="1.0"?><urlset>' + "".join(
            f"<url><loc>https://halle.de{p}</loc><lastmod>2027-07-01</lastmod></url>" for p in pfade) + "</urlset>")
        (a,) = live.pruefe([q], namen or {"maluma": "Maluma", "rahman": "A. R. Rahman"}, {}, JETZT).values()
        return a

    def test_verzeichnis_liest_nur_passende_veranstaltungen(self):
        self.seiten["https://halle.de/event/maluma-live-1/"] = ld()
        self.seiten["https://halle.de/event/a-r-rahman-2/7/"] = "<h1>A. R. Rahman</h1><p>9.8.2027</p>"
        a = self.verzeichnis("/event/maluma-live-1/12/", "/event/maluma-live-1/", "/event/a-r-rahman-2/7/", "/event/abba-3/",
                             "/kuenstler/maluma/", "/event/malumania-4/", "/event/maluma-geloescht-5/")
        self.assertEqual([(f["kuenstler"], f["datum"], f["url"]) for f in a["funde"]],
                         [("maluma", "2027-07-01", "https://halle.de/event/maluma-live-1/"),
                          ("rahman", "2027-08-09", "https://halle.de/event/a-r-rahman-2/7/")])
        self.assertEqual((a["ok"], a["termine"], a["text"], a["etag"]), (True, 5, "", ""))
        self.assertEqual(sorted(x for x in self.abrufe if "/event/" in x or "kuenstler" in x),
                         ["https://halle.de/event/" + x for x in ("a-r-rahman-2/7/", "maluma-geloescht-5/", "maluma-live-1/")])

    def test_verzeichnis_mit_fehlern(self):
        self.seiten["https://halle.de/event/maluma-1/"] = (500, {}, "")
        self.seiten["https://halle.de/event/maluma-2/"] = ld()
        a = self.verzeichnis("/event/maluma-1/", "/event/maluma-2/")
        self.assertEqual((a["ok"], len(a["funde"])), (True, 1))
        self.assertIn("nicht alle passenden Veranstaltungen gelesen (HTTP 500)", a["text"])
        self.seiten["https://halle.de/event/maluma-1/"] = (403, {}, "")
        a = self.verzeichnis("/event/maluma-1/", "/event/maluma-2/")
        self.assertEqual((a["ok"], a["text"]), (False, "HTTP 403, Pause 7 Tage"))
        self.assertFalse(self.verzeichnis("/event/abba-1/")["funde"])

    def mehrseitig(self, zwei):
        weiter = '<link rel="next" href="/programm/2" />'
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, weiter + "<p>1.8.2027 Abba</p>")
        self.seiten[HALLE["url"] + "/2"] = zwei
        self.seiten[HALLE["url"] + "/3"] = "<p>3.9.2027 Queen</p>"

    def test_programm_auf_mehreren_seiten(self):
        self.mehrseitig('<div data-next-page="https://halle.de/programm/3"><p>2.8.2027 Maluma</p></div>')
        self.assertIn("2.8.2027", self.lauf([])[1])
        self.assertIn("3 kommende Termine\n", self.aufruf("quellen")[1])
        self.assertEqual([u for u in self.abrufe if "programm" in u], [HALLE["url"] + x for x in ("", "/2", "/3")])

    def lies(self, *seiten, start=HALLE["url"]):
        """Eine Halle mit den Seiten /programm, /programm/2 …: (Tage der Funde, sind es Partys, Text)."""
        for i, s in enumerate(seiten, 1):
            self.seiten[start + (f"/{i}" if i > 1 else "")] = s
        q = {**HALLE, "halle": True, "portal": True, "grund": ""}
        (a,) = live.pruefe([q], {"maluma": "Maluma"}, {}, JETZT).values()
        return [f["datum"] for f in a["funde"]], [f["feier"] for f in a["funde"]], a["text"]

    ZWEI, DREI = ('<a rel="next" href="/programm/%d">x</a>' % i for i in (2, 3))

    def test_konzert_auf_spaeterer_seite_geht_vor_party(self):
        party, konzert = "<li>9.7.2027 <h3>Maluma Party</h3></li>", "<li>9.7.2027 <h3>Maluma</h3></li>"
        for seiten in ((self.ZWEI + party, konzert), (self.ZWEI + konzert, party)):
            self.assertEqual(self.lies(*seiten), (["2027-07-09"], [False], ""))

    def test_verschiedene_seiten_mit_gleicher_zahl(self):
        fest = "<p>Highlight 31.12.2027</p>"
        self.assertEqual(self.lies(self.ZWEI + fest + "<p>1.8.2027 Abba</p>", self.DREI + fest + "<p>2.8.2027 Abba</p>",
                                   fest + "<p>9.7.2027 Maluma</p>")[0], ["2027-07-09"])

    def test_zeichensatz_der_weiteren_seite(self):
        self.lies(self.ZWEI + "<p>1.8.2027 Abba</p>")
        k = Message()
        k["Content-Type"] = "text/html; charset=iso-8859-1"
        zwei = (200, k, "<p>12. März 2028 Maluma</p>".encode("latin-1"))
        echt = live.http.side_effect
        live.http.side_effect = lambda url, kopf=None: zwei if url.endswith("/2") else echt(url, kopf)
        self.assertEqual(self.lies(self.ZWEI + "<p>1.8.2027 Abba</p>")[0], ["2028-03-12"])

    def test_weitere_seiten_nach_weiterleitung(self):
        www = "https://www.halle.de/programm"
        self.lies(self.ZWEI + "<p>1.8.2027 Abba</p>", "<p>9.7.2027 Maluma</p>", start=www)
        self.assertEqual(self.lies((301, {"Location": www}, ""))[0], ["2027-07-09"])

    def test_weitere_seite_leitet_auf_fremden_server(self):
        self.seiten["https://andere.de/x"] = "<p>9.7.2027 Maluma</p>"
        tage, _, text = self.lies(self.ZWEI + "<p>1.8.2027 Abba</p>", (302, {"Location": "https://andere.de/x"}, ""))
        self.assertEqual((tage, text), ([], "nur die erste Seite gelesen (leitet auf einen anderen Server)"))
        self.assertNotIn("https://andere.de/x", self.abrufe)

    def test_javascript_knopf_verdeckt_naechste_seite_nicht(self):
        knopf = '<a class="load-more" href="javascript:void(0)">x</a>'
        self.assertEqual(self.lies(knopf + self.ZWEI + "<p>1.8.2027 Abba</p>", "<p>9.7.2027 Maluma</p>")[0], ["2027-07-09"])

    def test_mehr_laden_als_link(self):
        self.seiten[HALLE["url"]] = ('<ol data-next-page="2"></ol><a class="load-more" href="#">x</a>'
                                     '<a class="js-nachlader" href="/programm?skip=2">mehr</a><p>1.8.2027 Abba</p>')
        self.seiten[HALLE["url"] + "?skip=2"] = "<p>2.8.2027 Maluma</p>"
        self.assertIn("2.8.2027", self.lauf([])[1])

    def test_seitenzahlen_ohne_weiter_knopf(self):
        for form in ("?page=%d", "/page/%d/"):
            zahlen = "".join(f'<a href="/programm{form % i}">{i}</a>' for i in (3, 1, 2))
            self.abrufe.clear()
            for i, tag in ((1, "1.8.2027 Abba"), (2, "2.8.2027 Queen"), (3, "3.8.2027 Maluma")):
                self.seiten[HALLE["url"] + (form % i if i > 1 else "")] = f"{zahlen}<p>{tag}</p>"
            self.assertEqual(self.lies(self.seiten[HALLE["url"]])[0], ["2027-08-03"], form)
        self.assertEqual(live.naechste_nummer(["/anderes?page=2", "https://[", "/programm?page=5"], HALLE["url"]), "")

    def test_nachgeladene_liste_nennt_nur_die_zahl_der_seiten(self):
        start = HALLE["url"] + "?action=events_filter&paged="
        for i, tag in ((1, "1.8.2027 Abba"), (2, "2.8.2027 Queen"), (3, "3.8.2027 Maluma")):
            # So das Hallenstadion Zürich: „data-paged“ bleibt immer 1, es zählt die Adresse
            self.seiten[start + str(i)] = f'<div data-paged="1" data-max_pages="3"><p>{tag}</p></div>'
        q = {**HALLE, "daten": start + "1", "halle": True, "portal": True, "grund": ""}
        (a,) = live.pruefe([q], {"maluma": "Maluma"}, {}, JETZT).values()
        self.assertEqual(([f["datum"] for f in a["funde"]], a["termine"], a["text"]), (["2027-08-03"], 3, ""))
        self.assertNotIn(start + "4", self.abrufe)

    def test_seitenzahl_ohne_nummer_in_der_adresse(self):
        self.assertEqual(self.lies('<div data-max_pages="3"><p>1.8.2027 Maluma</p></div>')[0], ["2027-08-01"])
        self.assertEqual([x for x in self.abrufe if "halle" in x and "robots" not in x], [HALLE["url"]])

    def test_naechste_seite_fehlt(self):
        abba = "<p>1.8.2027 Abba</p>"
        kopf = '<link rel="next" href="/programm/2" />'
        # Nur im unsichtbaren Kopf genannt: Es gibt keine. Kann der Besucher sie anklicken, fehlt etwas
        self.assertEqual(self.lies(kopf + abba)[2], "")
        for sichtbar in (self.ZWEI, kopf + '<a href="/programm/2">weiter</a>', '<div data-next-page="/programm/2"></div>'):
            self.assertEqual(self.lies(sichtbar + abba)[2], "nur die erste Seite gelesen (HTTP 404)", sichtbar)

    def test_falscher_link_auf_die_naechste_seite(self):
        self.seiten[HALLE["url"] + "/seite/2/"] = "<p>9.7.2028 Maluma</p>"
        weiter = '<a rel="next" href="/programm/liste/seite/2/">x</a><p>1.8.2027 Abba</p>'
        self.assertEqual(self.lies(weiter), (["2028-07-09"], [False], ""))

    def test_datum_nur_im_attribut(self):
        seite = ('<article><a href="/e/1"><div data-date="2027-07-09T18:00:00Z"><span></span></div><h3>%s</h3></a></article>'
                 '<article><a href="/e/2"><div data-date="2027-08-01T18:00:00Z"><span></span></div><h3>%s</h3></a></article>')
        self.assertEqual(self.lies(seite % ("Maluma", "Abba"))[0], ["2027-07-09"])
        self.assertEqual(self.lies(seite % ("Abba", "Maluma"))[0], ["2027-08-01"])
        # Daten alter Meldungen und strukturierte Daten ohne Termine stören nicht
        alt = '<script type="application/ld+json">{"@type": "WebPage"}</script><p>Rückblick 9.4.2027</p>'
        self.assertEqual(self.lies(alt + seite % ("Maluma", "Abba"))[0], ["2027-07-09"])
        # Steht schon ein kommendes Datum im Text, zählt nur das
        self.assertEqual(self.lies(seite % ("Queen", "Abba") + "<p>3.9.2027 Maluma</p>")[0], ["2027-09-03"])

    def test_leere_seiten_beenden_das_lesen(self):
        for i in range(2, 9):
            self.seiten[HALLE["url"] + f"/{i}"] = f'<a rel="next" href="/programm/{i + 1}">x</a><p>Rückblick {i}</p>'
        self.assertEqual(self.lies(self.ZWEI + "<p>1.8.2027 Maluma</p>"), (["2027-08-01"], [False], ""))
        self.assertIn(HALLE["url"] + "/3", self.abrufe)
        self.assertNotIn(HALLE["url"] + "/4", self.abrufe)

    def test_weitere_seite_zeigt_dasselbe(self):
        for x in ("", "/2", "/3"):
            self.seiten[HALLE["url"] + x] = f'<link rel="next" href="/programm/{int(x[1:] or 1) + 1}" /><p>1.8.2027 Abba</p>'
        self.lauf([])
        self.assertIn("1 kommendes Datum, bis 1.8.2027, nur die erste Seite gelesen, die nächste", self.aufruf("quellen")[1])
        self.assertNotIn(HALLE["url"] + "/3", self.abrufe)

    def test_weitere_seiten_enden(self):
        for ziel in ("https://andere.de/2", "/programm", "#", ""):
            self.seiten[HALLE["url"]] = f'<a rel="next" href="{ziel}">x</a><p>1.8.2027 Maluma</p>'
            self.abrufe.clear()
            q = {**HALLE, "halle": True, "portal": True, "grund": ""}
            (a,) = live.pruefe([q], {"maluma": "Maluma"}, {}, JETZT).values()
            self.assertEqual((a["ok"], a["text"], self.abrufe.count(HALLE["url"]), len(self.abrufe)), (True, "", 1, 2))

    def test_quellen_zeigt_nur_zum_teil_gelesene(self):
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, "1.6.2027 Abba 2.6.2027 Queen 3.6.2027 Kiss")
        self.lauf([])
        soll = "können fehlen: 1\n  Halle X: 3 kommende Termine, bis 3.6.2027\n"
        self.assertIn(soll, self.aufruf("quellen")[1])
        self.jetzt = datetime(2027, 5, 2)
        self.seiten[HALLE["url"]] = (304, {}, "")
        self.lauf([])
        self.assertIn(soll, self.aufruf("quellen")[1])

    def test_weitere_seite_abgelehnt(self):
        self.mehrseitig((403, {}, ""))
        self.lauf([])
        self.assertRegex(self.aufruf("quellen")[1], r"Nur zum Teil.*: 1\n  Halle X.*nur die erste Seite gelesen")
        self.jetzt = datetime(2027, 5, 7)  # die Ablehnung gilt, die erste Seite wird weiter gelesen
        self.lauf([])
        self.assertEqual([self.abrufe.count(HALLE["url"] + x) for x in ("", "/2")], [2, 1])
        self.jetzt = datetime(2027, 5, 9)
        self.lauf([])
        self.assertEqual(self.abrufe.count(HALLE["url"] + "/2"), 2)

    def test_pruefseite_gilt_nicht_als_gelesen(self):
        self.seiten[HALLE["url"]] = "<script>setTimeout(1)</script><title>One moment, please...</title>"
        self.assertIn("fehlgeschlagen: 1", self.lauf([])[1])

    def test_pause_nach_ablehnung(self):
        self.seiten[HALLE["url"]] = (403, {}, "")
        self.assertIn("fehlgeschlagen: 1", self.lauf([])[1])
        self.jetzt = datetime(2027, 5, 7)
        self.lauf([])
        self.assertEqual(self.abrufe.count(HALLE["url"]), 1)
        self.assertIn("HTTP 403", self.aufruf("quellen")[1])

    def test_unveraendert_behaelt_funde(self):
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, ld())
        self.lauf([])
        self.seiten[HALLE["url"]] = (304, {}, "")
        self.jetzt = datetime(2027, 5, 2)
        self.assertIn("Köln", self.lauf([])[1])

    def test_neue_schreibweise_holt_seite_neu(self):
        """Sonst bliebe der Fund bis zu sieben Tage aus, solange sich die Seite selbst nicht ändert."""
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, "<li>12.07.2027 Juan Luis Londoño</li>")
        self.assertNotIn("Halle X", self.lauf([])[1])
        with mock.patch.dict(K["kuenstler"]["maluma"], {"schreibweisen": ["Juan Luis Londoño"]}):
            self.assertIn("Halle X", self.lauf([])[1])

    def test_neue_auswertung_holt_seite_neu(self):
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, "leer")
        self.lauf([])
        with mock.patch.object(live, "FASSUNG", "andere"):
            self.lauf([])
        self.assertEqual(self.abrufe.count(HALLE["url"]), 2)

    def test_quellen_zeigt_ob_termine_lesbar_sind(self):
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, "1.6.2027 Abba 2.6.2027 Queen 3.9.2027 Kiss")
        self.lauf([])
        self.assertIn("Termine erkannt: 1\n  Halle X: 3 kommende", self.aufruf("quellen")[1])
        self.jetzt = datetime(2027, 5, 2)
        self.seiten[HALLE["url"]] = (304, {}, "")
        self.lauf([])
        self.assertIn("Halle X: 3 kommende", self.aufruf("quellen")[1])
        for tag, text, soll in ((3, "<div id=app></div>", "Halle X\n"), (4, "1.6.2027 News", "Halle X: 1 kommendes")):
            self.jetzt = datetime(2027, 5, tag)
            self.seiten[HALLE["url"]] = text
            self.lauf([])
            self.assertIn("kaum oder keine kommenden Termine erkannt: 1\n  " + soll, self.aufruf("quellen")[1])

    def test_quellen_artikel_ohne_termin_sind_normal(self):
        with mock.patch.dict(K["kuenstler"]["maluma"], {"quellen": [{"name": "Presse", "url": "https://p.de/a"}]}):
            self.seiten["https://p.de/a"] = "Maluma 1.6.2027"
            self.lauf([])
        self.assertIn("ohne Treffer (normal): 1\n  Maluma: Presse", self.aufruf("quellen")[1])

    def test_quellen_zeigt_ticketmaster(self):
        with open(self.pfad("config.ini"), "w") as f:
            f.write("[konzertradar]\nticketmaster_key = k\n")
        for funde in ([], [live.Fund("maluma", "2027-07-01", "", "", "", "Ticketmaster", "https://t.de/")]):
            with mock.patch.object(live, "ticketmaster", return_value=(funde, {}, [])):
                self.lauf([])
            self.assertRegex(self.aufruf("quellen")[1],
                             rf"Termine erkannt: 1\n  Ticketmaster.*: {len(funde)} Termine? der festen Künstler")

    def test_ticketmaster(self):
        def e(land="DE", wer="Maluma", status="onsale"):
            ort = {"name": "A", "city": {"name": "Berlin"}, "country": {"countryCode": land}}
            wann = {"start": {"localDate": "2027-07-01"}, "status": {"code": status}}
            return {"url": "https://t.de/1", "dates": wann,
                    "_embedded": {"venues": [ort], "attractions": [{"name": wer}]}}
        events = [e(), e(land="US"), e(wer="Maluma Tribute"), e(status="canceled")]
        antwort = json.dumps({"_embedded": {"events": events}})
        with mock.patch.object(live, "http", return_value=(200, {}, antwort.encode())):
            self.assertEqual(len(live.ticketmaster({"maluma": "Maluma"}, "k", JETZT)[0]), 1)
        antwort = json.dumps({"_embedded": {"events": [e(wer="A.R. Rahman"), e(wer="AR Rahman Tribute")]}})
        with mock.patch.object(live, "http", return_value=(200, {}, antwort.encode())):
            self.assertEqual(len(live.ticketmaster({"rahman": "A. R. Rahman"}, "k", JETZT, lambda s: None)[0]), 1)
        with mock.patch.object(live, "http", return_value=(429, {}, b"")):
            self.assertEqual(live.ticketmaster({"maluma": "Maluma"}, "geheim", JETZT), ([], {"HTTP 429": ["Maluma"]}, []))

    def test_ticketmaster_teilweise_und_mehrere_seiten(self):
        e = {"dates": {"start": {"localDate": "2027-07-01"}}, "_embedded": {
            "venues": [{"country": {"countryCode": "DE"}}], "attractions": [{"name": "Maluma"}]}}
        namen, abrufe = {"rahman": "A. R. Rahman", "maluma": "Maluma"}, []

        def http(url, kopf=None, seiten=2, code=429):
            abrufe.append(url)
            if "Rahman" in url:
                return code, {}, b""
            return 200, {}, json.dumps({"page": {"totalPages": seiten}, "_embedded": {
                "events": [e] if "&page=1&" in url else []}}).encode()
        with mock.patch.object(live, "http", side_effect=http):
            funde, probleme, gekuerzt = live.ticketmaster(namen, "k", JETZT, schlafen=lambda s: None)
        self.assertEqual((len(funde), probleme, gekuerzt), (1, {"HTTP 429": ["A. R. Rahman"]}, []))
        self.assertEqual(len(abrufe), 3)
        with mock.patch.object(live, "http", side_effect=lambda u, k=None: http(u, k, seiten=9)):
            self.assertEqual(live.ticketmaster({"maluma": "Maluma"}, "k", JETZT, schlafen=lambda s: None)[2], ["Maluma"])
        abrufe.clear()
        with mock.patch.object(live, "http", side_effect=lambda u, k=None: http(u, k, code=401)):
            live.ticketmaster(namen, "k", JETZT, schlafen=lambda s: None)
        self.assertEqual(len(abrufe), 1)  # ungültiger Schlüssel: nicht weiterfragen

    def test_ticketmaster_ausfall_wird_gemeldet(self):
        with open(self.pfad("config.ini"), "w") as f:
            f.write("[konzertradar]\ndiscord_webhook = https://discord.com/api/webhooks/1/abc\nticketmaster_key = k\n")
        self.seiten[HALLE["url"]] = "leer"
        for tag in (1, 2, 3, 4):
            self.jetzt = datetime(2027, 5, tag)
            self.lauf([], "wache")
        self.assertEqual([g[1] for g in self.gesendet], ["Konzert-Radar läuft", "Eine Quelle liefert nichts mehr"])
        self.assertIn("Ticketmaster (offizielle Schnittstelle): HTTP 404", self.gesendet[1][2])

    def test_ticketmaster_unerwartete_antwort(self):
        with open(self.pfad("config.ini"), "w") as f:
            f.write("[konzertradar]\nticketmaster_key = k\n")
        for events in ([{"_embedded": {"venues": [None]}}], ["x"], {"a": 1}):
            antwort = json.dumps({"_embedded": {"events": events}}).encode()
            with mock.patch.object(live, "http", return_value=(200, Message(), antwort)):
                self.assertEqual(self.lauf([])[0], 0)
            self.assertIn("Ticketmaster (offizielle Schnittstelle): Antwort anders", self.aufruf("quellen")[1])


class Netzfehler(unittest.TestCase):
    def test_jeder_fehler_wird_oserror(self):
        for fehler in (URLError("weg"), IncompleteRead(b""), TimeoutError()):
            with mock.patch.object(live, "_oeffner") as o:
                o.open.side_effect = fehler
                for aufruf in (lambda: live.http("https://halle.de/"),
                               lambda: live.push("https://discord.com/api/webhooks/1/a", "T", "x")):
                    self.assertRaises(OSError, aufruf)
            with mock.patch.object(kr.urllib.request, "urlopen", side_effect=fehler):
                self.assertRaises(kr.Fehler, kr._lies, "https://halle.de", "x.json")


class Lesen(unittest.TestCase):
    class Antwort:
        def __init__(self, stuecke, fehlt=0):
            self.stuecke, self.length = list(stuecke), fehlt

        def read1(self, n):
            return self.stuecke.pop(0)[:n] if self.stuecke else b""

    def abruf(self, *stuecke):
        """live.http gegen einen echten Socket, dessen Gegenseite die Stücke einzeln schickt."""
        hier, dort = socket.socketpair()
        self.addCleanup(hier.close)

        def server():
            with contextlib.suppress(OSError), dort:
                for x in stuecke:
                    dort.sendall(x)
                    time.sleep(0.02)

        def connect(verbindung):
            verbindung.sock = hier
        faden = threading.Thread(target=server)
        with mock.patch.object(live.http_client.HTTPSConnection, "connect", connect):
            faden.start()
            self.addCleanup(faden.join)
            return live.http("https://halle.de/")

    def test_troepfelnder_server(self):
        kopf = b"HTTP/1.1 200 OK\r\n"
        self.assertEqual(self.abruf(kopf, b"Content-Length: 3\r\n\r\n", b"ab", b"c")[2], b"abc")
        with mock.patch.object(live, "GESAMT", 0.2):
            for stuecke in ([kopf] + [b"X-%d: a\r\n" % i for i in range(60)],
                            [kopf, b"Content-Length: 99\r\n\r\n"] + [b"x"] * 60):
                with self.assertRaisesRegex(OSError, "noch nicht fertig"):
                    self.abruf(*stuecke)

    def test_umlaute_in_adressen(self):
        anfragen = []

        def oeffnen(anfrage, timeout):
            anfragen.append(anfrage.full_url)
            raise OSError("reicht")
        with mock.patch.object(live, "_oeffner") as o:
            o.open.side_effect = oeffnen
            for url in ("https://halle.de/köln?ort=zürich", "https://halle.de/k%C3%B6ln?a=1&b=2"):
                self.assertRaises(OSError, live.http, url)
        self.assertEqual(anfragen, ["https://halle.de/k%C3%B6ln?ort=z%C3%BCrich", "https://halle.de/k%C3%B6ln?a=1&b=2"])

    def test_weiterleitung_mit_umlaut(self):
        """Python liest Kopfzeilen als Latin-1, Server schicken UTF-8 oder wirklich Latin-1."""
        for roh in ("/köln".encode(), "/köln".encode("latin-1")):
            ziele = []

            def http(url, kopf=None):
                ziele.append(url)
                return (302, {"Location": roh.decode("latin-1")}, b"") if url.endswith("/alt") else (200, {}, b"")
            with mock.patch.object(live, "http", side_effect=http):
                live.abrufen("https://halle.de/alt", {"halle.de": live.Regeln()}, {})
            self.assertEqual(ziele[-1], "https://halle.de/köln")

    def test_abgebrochen_und_zu_gross(self):
        with self.assertRaises(IncompleteRead):
            live._lies_alles(self.Antwort([b"ab"], fehlt=5))
        self.assertEqual(len(live._lies_alles(self.Antwort([bytes(65536)] * 100, fehlt=9))), live.MAX_BYTES)


class Packen(unittest.TestCase):
    def test_gepackte_seiten(self):
        self.assertEqual(live.entpacken(b"hallo", ""), b"hallo")
        self.assertEqual(live.entpacken(gzip.compress(b"hallo"), "gzip"), b"hallo")
        self.assertEqual(len(live.entpacken(gzip.compress(bytes(live.MAX_BYTES * 2)), "gzip")), live.MAX_BYTES)
        for inhalt, art in ((b"kaputt", "gzip"), (b"x", "zstd")):
            with self.assertRaises(OSError):
                live.entpacken(inhalt, art)

    def test_ohne_brotli_klare_meldung(self):
        with mock.patch.object(live, "brotli", None), self.assertRaisesRegex(OSError, "python3-brotli"):
            live.entpacken(b"x", "br")

    @unittest.skipUnless(live.brotli, "brotli nicht installiert")
    def test_brotli(self):
        self.assertEqual(live.entpacken(live.brotli.compress(b"hallo"), "br"), b"hallo")
        self.assertEqual(len(live.entpacken(live.brotli.compress(bytes(live.MAX_BYTES * 2)), "br")), live.MAX_BYTES)
        with self.assertRaises(OSError):
            live.entpacken(b"kaputt", "br")


    def test_packbombe_faellt_frueh_auf(self):
        groessen = []

        class Decompressor:
            def process(self, stueck):
                groessen.append(len(stueck))
                return bytes(live.MAX_BYTES + 1)
        with mock.patch.object(live, "brotli", mock.Mock(Decompressor=Decompressor, error=ValueError)):
            self.assertEqual(len(live.entpacken(bytes(999), "br")), live.MAX_BYTES)
        self.assertEqual(groessen, [4])


class MitPush(Basis):
    def setUp(self):
        super().setUp()
        with open(self.pfad("config.ini"), "w") as f:
            f.write("[konzertradar]\ndiscord_webhook = https://discord.com/api/webhooks/1/abc\n")
        self.seiten[HALLE["url"]] = "leer"

    def tag(self, n):
        self.jetzt = datetime(2027, 5, n)


class Wache(MitPush):
    def test_meldet_nur_neues(self):
        self.assertEqual(self.lauf([termin()], "wache")[0], 0)
        self.assertEqual(len(self.gesendet), 1)  # Startmeldung mit Bekanntem
        self.assertIn("Berlin", self.gesendet[0][2])
        self.tag(2)
        self.lauf([termin()], "wache")
        self.assertEqual(len(self.gesendet), 1)
        self.tag(3)
        self.seiten[HALLE["url"]] = ld(datum="2027-08-01")
        self.lauf([termin()], "wache")
        self.assertEqual(self.gesendet[1][1], "Neues Tourdatum: Maluma")
        self.assertIn("Köln", self.gesendet[1][2])
        self.tag(4)  # steht jetzt auch auf der Webseite: dasselbe Konzert, keine zweite Nachricht
        self.lauf([termin(), termin(datum_iso="2027-08-01", stadt="Köln")], "wache")
        self.assertEqual(len(self.gesendet), 2)

    def test_vergangenes_konzert_ohne_jahr_meldet_nicht(self):
        self.seiten[HALLE["url"]] = "<li>10.05. Maluma</li>"
        self.lauf([], "wache")
        for jetzt in (datetime(2027, 5, 10), datetime(2027, 5, 11), datetime(2027, 9, 1), datetime(2028, 1, 2)):
            self.jetzt = jetzt
            self.assertEqual(self.lauf([], "wache")[0], 0)
            self.assertEqual(len(self.gesendet), 1, jetzt)

    def festival(self, **felder):
        e = {"name": "Fest", "url": "https://fest.de/", "stadt": "Köln", "land": "Deutschland",
             "datum_iso": "2027-07-08", "datum_bis": "2027-07-10", **felder}
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE]},
                        {"kategorie": "Festivals", "art": "festival", "eintraege": [e]}]

    def test_neues_festivaldatum_wirkt_trotz_unveraenderter_seite(self):
        self.festival(datum_iso="2026-07-09", datum_bis="2026-07-11")
        self.seiten["https://fest.de/"] = (200, {"ETag": "v1"}, "Line-up 2027: Maluma" + VIEL)
        self.lauf([], "wache")
        echt = self.http
        live.http.side_effect = lambda url, kopf=None: (
            (304, Message(), b"") if (kopf or {}).get("If-None-Match") else echt(url, kopf))
        self.tag(2)
        self.lauf([], "wache")
        self.assertEqual(len(self.gesendet), 1)
        self.festival()
        self.tag(3)
        self.lauf([], "wache")
        self.assertEqual(self.gesendet[1][1], "Neues Tourdatum: Maluma")
        self.tag(4)
        self.lauf([], "wache")
        self.assertEqual(len(self.gesendet), 2)

    def test_festival_auf_der_webseite_ist_bekannt(self):
        self.festival()
        self.seiten["https://fest.de/"] = "leer" + VIEL
        for ort, meldungen in (({"stadt": "Köln"}, 0), ({"stadt": "Anderswo", "festival": "Fest!"}, 0),
                               ({"stadt": "Anderswo", "festival": "fest 2027"}, 0), ({"stadt": "Hamburg"}, 1)):
            with self.subTest(ort):
                self.gesendet.clear()
                if os.path.exists(kr.status_pfad()):
                    os.remove(kr.status_pfad())
                L = [termin(datum_iso="2027-07-09", **ort)]
                self.seiten["https://fest.de/"] = "leer" + VIEL
                self.tag(1)
                self.lauf(L, "wache")
                self.seiten["https://fest.de/"] = "Maluma" + VIEL
                self.tag(2)
                self.lauf(L, "wache")
                self.assertEqual(len(self.gesendet) - 1, meldungen)

    def test_konzert_am_ersten_tag_verdeckt_festival_nicht(self):
        self.festival()
        self.lauf([], "wache")
        self.seiten["https://fest.de/"] = "Maluma" + VIEL
        self.seiten[HALLE["url"]] = ld(datum="2027-07-08")  # Köln, also der Auftritt beim Festival selbst
        self.tag(2)
        self.lauf([], "wache")
        self.assertIn("Neues Tourdatum", self.gesendet[1][1])
        self.seiten[HALLE["url"]] = "<li>Maluma 08.07.2027</li>"  # Berlin
        self.festival(stadt="Bonn")
        self.gesendet.clear()
        os.remove(kr.status_pfad())
        self.lauf([], "wache")
        self.assertIn("Berlin", self.gesendet[0][2])
        self.assertIn("Bonn", self.gesendet[0][2])
        self.seiten[HALLE["url"]] = ld(datum="2027-07-08")
        os.remove(kr.status_pfad())
        self.lauf([], "wache")
        self.assertIn("Köln", self.gesendet[1][2])
        self.assertIn("Bonn", self.gesendet[1][2])

    def test_unlesbare_festivalseite_wird_gemeldet(self):
        self.festival()
        self.seiten["https://fest.de/"] = "leer" + VIEL
        self.lauf([], "wache")
        for n, seite, meldungen in ((2, "<div></div>", 0), (3, "leer" + VIEL, 0), (4, (404, {}, ""), 0),
                                    (6, (404, {}, ""), 1), (7, (404, {}, ""), 1)):
            self.seiten["https://fest.de/"] = seite
            self.tag(n)
            self.lauf([], "wache")
            self.assertEqual(sum("liefert nichts" in g[1] for g in self.gesendet), meldungen, n)

    def test_lange_tour_nennt_jeden_termin(self):
        """Passt eine Tour nicht in eine Nachricht, kommen mehrere. Gemerkt wird nur, was wirklich drinstand."""
        self.lauf([], "wache")
        self.tag(2)
        self.seiten[HALLE["url"]] = "".join(f"<li>Maluma {t:02}.10.</li>" for t in range(1, 21))
        inhalte = []
        with mock.patch.object(live, "push", self.push_echt), mock.patch.object(live, "_oeffner") as o:
            o.open.side_effect = lambda r, timeout: inhalte.append(json.loads(r.data)["content"]) or mock.MagicMock()
            self.assertEqual(self.lauf([], "wache")[0], 0)
        text = "\n".join(inhalte)
        for t in range(1, 21):
            self.assertRegex(text, rf"(?m)^\w\w {t}\.10\.2027: Berlin.*bitte prüfen\\\)$")
        self.assertGreater(len(inhalte), 1)
        for x in inhalte:
            self.assertLessEqual(len(x), 2000)
            self.assertIn("An die Webseite melden", x)
            self.assertIn("Quelle: Halle X", x)

    def test_lange_tour_nach_push_fehler_ohne_doppelte(self):
        self.lauf([], "wache")
        self.tag(2)
        self.seiten[HALLE["url"]] = "".join(f"<li>Maluma {t:02}.10.</li>" for t in range(1, 21))
        zugestellt = []

        def push(*a):
            if len(zugestellt) == 1:
                raise OSError("weg")
            zugestellt.append(a)
        with mock.patch.object(live, "push", side_effect=push):
            self.assertEqual(self.lauf([], "wache")[0], 1)
        self.gesendet.clear()
        self.assertEqual(self.lauf([], "wache")[0], 0)
        tage = re.findall(r"\d+\.10\.2027", "".join(g[2] for g in zugestellt + self.gesendet))
        self.assertEqual(sorted(tage), sorted(f"{t}.10.2027" for t in range(1, 21)))

    def test_aussetzer_der_webseite_kostet_keinen_lauf(self):
        antworten = [URLError("weg"), io.BytesIO(b"<html>"), io.BytesIO(b"{}")]
        with mock.patch.object(kr.urllib.request, "urlopen", side_effect=antworten), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(kr._lies("https://halle.de", "x.json", kr.GEDULD), {})
        with mock.patch.object(kr, "lade", side_effect=kr.Fehler("weg")) as lade:
            self.aufruf("wache")
        self.assertEqual(lade.call_args[0][1:], (kr.GEDULD,))

    @unittest.skipIf(os.name == "nt", "kein SIGTERM unter Windows")
    def test_abbruch_durch_systemd_zaehlt_und_behaelt_fertiges(self):
        """Nach 30 Minuten beendet systemd den Dienst mit SIGTERM, auch wenn noch ein Server hängt."""
        zweite = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.portale = [{"kategorie": "H", "art": "halle", "eintraege": [HALLE, zweite]}]
        self.seiten[zweite["url"]] = "leer"
        self.lauf([], "wache")
        self.jetzt = datetime(2027, 5, 2)
        kind = os.fork()
        if not kind:
            warten = threading.Event()

            def server(qs, *a, **k):
                if qs[0]["name"] == "Y":
                    warten.wait(30)
                return {qs[0]["url"]: {"zeit": "fertig"}}

            def melde(*a):
                os.kill(os.getpid(), signal.SIGTERM)
            echt = live.pruefe
            with mock.patch.object(live, "_pruefe_server", side_effect=server), \
                    mock.patch.object(live, "pruefe", lambda q, n, a, j, m, *r: echt(q, n, a, j, melde, *r)):
                self.lauf([], "wache")
            os._exit(0)
        self.assertEqual(os.WTERMSIG(os.waitpid(kind, 0)[1]), signal.SIGTERM)
        status = kr.lies_status()
        self.assertEqual(status["woche"]["schlecht"], 1)
        self.assertEqual(status["abruf"][HALLE["url"]], {"zeit": "fertig"})
        self.assertTrue(status["abruf"][zweite["url"]]["ok"])  # der alte Stand bleibt

    def test_sperrpause_gilt_auch_nach_neuer_adresse(self):
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        neu = {**HALLE, "url": "https://halle.de/neu"}
        self.seiten = {HALLE["url"]: (403, {}, ""), gut["url"]: "leer", neu["url"]: "leer"}
        self.portale = [{"kategorie": "H", "art": "halle", "eintraege": [HALLE, gut]}]
        self.lauf([], "wache")
        self.portale = [{"kategorie": "H", "art": "halle", "eintraege": [neu, gut]}]
        for tag, abgerufen in ((2, False), (3, False), (9, True)):
            self.tag(tag)
            self.lauf([], "wache")
            self.assertEqual(neu["url"] in self.abrufe, abgerufen, tag)

    def test_geruecht_meldet_nicht(self):
        self.lauf([], "wache")
        self.lauf([termin(status="ger")], "wache")
        self.assertEqual(len(self.gesendet), 1)

    def test_push_fehler_wird_nachgeholt(self):
        self.lauf([], "wache")
        with mock.patch.object(live, "push", side_effect=OSError("weg")):
            self.assertEqual(self.lauf([termin()], "wache")[0], 1)
        self.assertEqual(self.lauf([termin()], "wache")[0], 0)
        self.assertEqual(len(self.gesendet), 2)

    def test_push_fehler_vergisst_abrufpause_nicht(self):
        self.seiten[HALLE["url"]] = (403, {}, "")
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.seiten[gut["url"]] = "leer"
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE, gut]}]
        with mock.patch.object(live, "push", side_effect=OSError("weg")):
            for n in (1, 2, 3):
                self.tag(n)
                self.assertEqual(self.lauf([termin()], "wache")[0], 1)
        self.assertEqual(self.abrufe.count(HALLE["url"]), 1)
        self.lauf([termin()], "wache")  # der erste gelungene Lauf schickt weiter die Startmeldung
        self.assertEqual([g[1] for g in self.gesendet], ["Konzert-Radar läuft"])

    def test_party_verdeckt_konzert_nicht(self):
        party = "<li>Maluma Party 01.07.2027</li>"
        oly = {**HALLE, "name": "Oly", "url": "https://oly.de/", "stadt": "Hamburg"}
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE, oly]}]
        for konzert in (ld(), "<li>Maluma 01.07.2027</li>"):
            with self.subTest(konzert):
                self.gesendet.clear()
                if os.path.exists(kr.status_pfad()):
                    os.remove(kr.status_pfad())
                self.seiten.update({HALLE["url"]: "leer", oly["url"]: "leer"})
                self.tag(1)
                self.lauf([], "wache")
                self.seiten[HALLE["url"]] = party
                self.tag(2)
                self.lauf([], "wache")
                self.assertEqual(len(self.gesendet), 1)  # nur die Begrüßung, die Party löst nichts aus
                self.seiten[oly["url"]] = konzert
                for n in (3, 4):  # einmal melden, dann Ruhe
                    self.tag(n)
                    self.lauf([], "wache")
                    self.assertEqual(len(self.gesendet), 2)
                self.assertRegex(self.gesendet[1][2], "Köln|Hamburg")

    def test_party_wird_in_derselben_halle_zum_konzert(self):
        self.seiten[HALLE["url"]] = "leer"
        self.lauf([], "wache")
        for n, html, meldungen in ((2, "<li>Maluma Party 01.07.2027</li>", 1), (3, "<li>Maluma 01.07.2027</li>", 2)):
            self.seiten[HALLE["url"]] = html
            self.tag(n)
            self.lauf([], "wache")
            self.assertEqual(len(self.gesendet), meldungen, html)

    def test_party_bleibt_in_der_ausgabe_sichtbar(self):
        self.seiten[HALLE["url"]] = "<li>Maluma Party 01.07.2027</li><li>Maluma 02.07.2027</li>"
        raus = self.lauf([])[1]
        konzert, party = raus.split(kr.NUR_PARTY)
        self.assertIn("2.7.2027", konzert)
        self.assertNotIn("1.7.2027", konzert)
        self.assertIn("1.7.2027", party)

    def test_partys_an_allen_clubs_still_konzerte_nicht(self):
        with open(os.path.join(os.path.dirname(HIER), "data", "portale.json"), encoding="utf-8") as f:
            gruppen = [g for g in json.load(f)["portale"] if g["art"] in ("halle", "veranstalter")]
        self.portale = gruppen
        leer = mock.Mock(kuenstler={})
        quellen = [q for q in live.quellenliste(leer, {"portale": gruppen}) if not q["grund"]]
        self.assertGreater(len(quellen), 80)
        self.assertLessEqual({"Zoom Frankfurt", "Privatclub", "Lido", "Trinity Music"}, {q["name"] for q in quellen})
        for q in quellen:
            for titel, still in (("A Tribute to Maluma Party", True), ("Maluma + Aftershowparty", False)):
                (f,), *_ = live.auswerten(f"<li>9.7.2027 <h3>{titel}</h3></li>", {"maluma": "Maluma"}, q, JETZT.date())
                self.assertEqual(f.feier, still, (q["name"], titel))

    def test_selbe_stadt_meldet_nur_einmal(self):
        self.lauf([], "wache")
        self.tag(2)
        self.seiten[HALLE["url"]] = "<li>Maluma 01.07.2027</li>"
        self.lauf([], "wache")
        self.tag(3)
        self.lauf([termin()], "wache")  # jetzt bestätigt, gleiche Stadt
        self.assertEqual(len(self.gesendet), 2)

    def test_discord_aussetzer_wird_sofort_wiederholt(self):
        self.lauf([], "wache")
        for code, warten, versuche, ergebnis in ((503, "", 4, 0), (429, "12", 4, 0), (404, "", 1, 1)):
            with self.subTest(code):
                kopf = Message()
                if warten:
                    kopf["Retry-After"] = warten
                aus = HTTPError("https://discord.com/", code, "x", kopf, None)
                with mock.patch.object(live, "push", side_effect=[aus, aus, None, None]) as push, \
                        mock.patch.object(kr.time, "sleep") as schlaf:
                    self.assertEqual(self.aufruf("push-test")[0], ergebnis)
                self.assertEqual(push.call_count, versuche)
                if warten:
                    schlaf.assert_called_with(12.5)

    def test_gescheiterte_nachricht_haelt_andere_nicht_auf(self):
        self.lauf([], "wache")
        L = [termin(), termin(kuenstler="rahman", datum_iso="2027-07-02")]

        def push(webhook, titel, *a):
            if "Maluma" in titel:
                raise OSError("weg")
            self.gesendet.append((webhook, titel, *a))
        with mock.patch.object(live, "push", side_effect=push):
            self.assertEqual(self.lauf(L, "wache")[0], 1)
        self.assertEqual(self.lauf(L, "wache")[0], 0)
        self.assertEqual([g[1] for g in self.gesendet[1:]],
                         ["Neues Tourdatum: A. R. Rahman", "Neues Tourdatum: Maluma"])

    def test_absturz_zaehlt_als_fehlgeschlagen(self):
        self.lauf([], "wache")
        with mock.patch.object(live, "pruefe", side_effect=TypeError("Programmfehler")), self.assertRaises(TypeError):
            self.lauf([], "wache")
        self.assertEqual(kr.lies_status()["woche"]["schlecht"], 1)

    def test_platte_voll_laesst_keine_dateien_liegen(self):
        self.lauf([], "wache")
        vorher = sorted(os.listdir(self.pfad("status")))
        with mock.patch.object(kr.json, "dump", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(kr.Fehler):
            kr.schreibe_status({})
        self.assertEqual(sorted(os.listdir(self.pfad("status"))), vorher)

    def test_kaputter_status_meldet_nicht_alles_neu(self):
        self.lauf([], "wache")
        with open(kr.status_pfad()) as f:
            gut = f.read()
        for inhalt, code, nachrichten in (("{", 1, 2), ("{", 1, 2), (gut, 0, 2), ("{", 1, 3)):
            with open(kr.status_pfad(), "w") as f:
                f.write(inhalt)
            self.assertEqual(self.lauf([], "wache")[0], code)
            self.assertEqual(len(self.gesendet), nachrichten)
        self.assertEqual(self.gesendet[1][1], "Konzert-Radar gestört")

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "nur als root")
    def test_root_nimmt_dem_dienst_den_status_nicht_weg(self):
        os.makedirs(self.pfad("status"))
        os.chown(self.pfad("status"), 65534, 65534)
        self.lauf([], "wache")
        for name in ("status.json", "status.json.lock"):
            self.assertEqual(os.stat(os.path.join(self.pfad("status"), name)).st_uid, 65534, name)

    def test_einrichten(self):
        os.remove(self.pfad("config.ini"))
        for url, code in (("https://boese.de/", 1), ("https://discord.com/api/webhooks/12/a-B_c", 0)):
            with mock.patch.object(sys, "stdin", io.StringIO(url + "\n")):
                c, raus, err = self.aufruf("einrichten")
            self.assertEqual(c, code, err)
            self.assertNotIn(url, raus + err)
        with open(self.pfad("config.ini")) as f:
            self.assertIn("/12/a-B_c", f.read())
        self.assertEqual(os.stat(self.pfad("config.ini")).st_mode & 0o777, 0o600)
        self.assertEqual(len(self.gesendet), 1)

    def test_kaputte_einstellungen_verraten_webhook_nicht(self):
        geheim = "discord_webhook = https://discord.com/api/webhooks/1/GEHEIM\n"
        for text in (geheim, "[konzertradar]\n" + geheim * 2, "[konzertradar\n" + geheim):
            with open(self.pfad("config.ini"), "w") as f:
                f.write(text)
            c, raus, err = self.aufruf("push-test")
            self.assertEqual(c, 1)
            self.assertNotIn("GEHEIM", raus + err)


class Erinnern(MitPush):
    """Vorverkaufs-Alarm. JETZT im Test ist Sa 1.5.2027, 12 Uhr deutsche Zeit."""
    START = "2027-05-05T10:00"

    def erinnern(self, zeit, *termine, daten=None):
        with mock.patch(__name__ + ".JETZT", datetime.fromisoformat(zeit)):
            if daten:
                return self.aufruf("erinnern", "--daten", daten)
            return self.lauf(termine, "erinnern")

    def shows(self, **mehr):
        v = [{"art": "Presale", "start": self.START, "weg": "Code aus der Mail", "url": "https://tickets.de/a_b"}]
        return [termin(verkauf=v, **mehr), termin(verkauf=v, stadt="Köln", datum_iso="2027-07-03")]

    def test_vortag_und_kurz_vorher_je_einmal(self):
        for zeit, n in (("2027-05-04T11:55", 0), ("2027-05-04T12:00", 1), ("2027-05-04T18:00", 1),
                        ("2027-05-05T09:35", 1), ("2027-05-05T09:40", 2), ("2027-05-05T10:05", 2)):
            code, raus, _ = self.erinnern(zeit, *self.shows())
            self.assertEqual((code, len(self.gesendet)), (0, n), zeit)
        _, titel, text, _, links = self.gesendet[0]
        self.assertEqual(titel, "Morgen: Presale für Maluma")
        self.assertRegex(text, r"(?s)Mi 5\.5\.2027, 10:00 Uhr.*Berlin.*Köln.*Code aus der Mail")
        self.assertEqual(links, [("Tickets", "https://tickets.de/a_b"), ("Tipp: Alarm setzen", "https://e.de/")])
        self.assertEqual(self.gesendet[1][1], "Gleich: Presale für Maluma")
        self.assertEqual(raus, "")

    def test_spaet_bekannt(self):
        for zeit, titel in (("2027-05-05T03:00", None), ("2027-05-05T08:00", "Heute: Presale für Maluma"),
                            ("2027-05-05T10:30", "Läuft: Presale für Maluma"), ("2027-05-05T11:00", None)):
            with self.subTest(zeit):
                self.gesendet.clear()
                with contextlib.suppress(FileNotFoundError):
                    os.remove(self.pfad("status/verkauf.json"))
                self.erinnern(zeit, *self.shows())
                self.assertEqual([g[1] for g in self.gesendet], [titel] if titel else [])

    def test_verschobener_start_erinnert_neu_abgesagtes_nie(self):
        self.erinnern("2027-05-04T12:00", *self.shows())
        self.START = "2027-05-06T10:00"
        self.erinnern("2027-05-05T12:00", *self.shows())
        self.assertEqual(len(self.gesendet), 2)
        self.erinnern("2027-05-06T09:45", *(dict(t, status="abg") for t in self.shows()))
        self.assertEqual(len(self.gesendet), 2)

    def test_push_fehler_wird_beim_verkauf_nachgeholt(self):
        with mock.patch.object(live, "push", side_effect=OSError("weg")):
            self.assertEqual(self.erinnern("2027-05-04T12:00", *self.shows())[0], 1)
        self.erinnern("2027-05-04T12:05", *self.shows())
        self.assertEqual(len(self.gesendet), 1)

    def test_webseite_weg_nutzt_gespeicherte_daten(self):
        self.erinnern("2027-05-03T12:00", *self.shows())
        code, _, err = self.erinnern("2027-05-03T17:00", daten=self.pfad("nix"))
        self.assertEqual(code, 0)
        self.assertIn("Nutze die Daten vom Mo 3.5.2027, 12:00 Uhr", err)
        # Nach sechs Stunden gilt es als Störung, erinnert wird trotzdem
        self.assertEqual(self.erinnern("2027-05-05T09:45", daten=self.pfad("nix"))[0], 1)
        self.assertEqual([g[1] for g in self.gesendet], ["Gleich: Presale für Maluma"])

    def test_alarm_braucht_die_platte_nicht(self):
        with open(self.pfad("status"), "w"):  # eine Datei statt des Ordners: dort lässt sich nichts speichern
            pass
        os.mkdir(self.pfad("run"))
        with mock.patch.dict(os.environ, {"RUNTIME_DIRECTORY": self.pfad("run")}):
            for zeit in ("2027-05-05T09:45", "2027-05-05T09:50"):
                self.assertEqual(self.erinnern(zeit, *self.shows())[0], 0)
        self.assertEqual(len(self.gesendet), 1)

    def test_kein_wiederverkauf_als_ticketlink(self):
        t = termin(verkauf=[{"start": self.START}], tickets=[
            {"name": "viagogo", "url": "https://v.de/", "wiederverkauf": True}, {"name": "E", "url": "https://e.de/x"}])
        self.erinnern("2027-05-05T09:45", t)
        self.assertEqual(self.gesendet[0][4], [("Tickets", "https://e.de/x")])


class Stoerung(MitPush):
    def fehlschlag(self, dienst, minuten, **umgebung):
        self.jetzt += timedelta(minutes=minuten)
        with mock.patch.dict(os.environ, umgebung):
            return self.aufruf("stoerung", dienst)[0]

    def test_einzelne_aussetzer_des_alarms_zaehlen_nicht(self):
        for _ in range(12):  # jeder zweite Lauf scheitert
            self.fehlschlag("konzertradar-erinnern", 10)
        self.assertEqual(self.gesendet, [])

    def test_einmal_je_ausfall(self):
        for dienst, ab, takt in (("konzertradar", 4, 380), ("konzertradar-erinnern", 6, 5)):
            with self.subTest(dienst):
                self.gesendet.clear()
                for n in range(1, 12):
                    self.assertEqual(self.fehlschlag(dienst, takt), 0)
                    self.assertEqual(len(self.gesendet), n >= ab, n)
                self.assertIn(f"journalctl -u {dienst} ", self.gesendet[0][2])
                self.fehlschlag(dienst, takt * 3)  # dazwischen lief es wieder: neuer Ausfall
                self.assertEqual(len(self.gesendet), 1)
                for _ in range(ab - 1):
                    self.fehlschlag(dienst, takt)
                self.assertEqual(len(self.gesendet), 2)

    def test_push_fehler_wird_nachgeholt(self):
        with mock.patch.object(live, "push", side_effect=OSError("weg")):
            self.assertEqual([self.fehlschlag("konzertradar", 360) for _ in range(5)], [0, 0, 0, 1, 1])
        self.fehlschlag("konzertradar", 360, MONITOR_SERVICE_RESULT="timeout")
        self.assertIn("6-mal in Folge fehlgeschlagen (Zeitüberschreitung)", self.gesendet[0][2])

    def test_dienste_melden_ausfaelle(self):
        for dienst in kr.DIENSTE:
            with open(os.path.join(HIER, "seedbox", dienst + ".service"), encoding="utf-8") as f:
                self.assertIn("\nOnFailure=konzertradar-stoerung@%p.service\n", f.read())


class Rueckweg(MitPush):
    """Vom Programm zurück zur Webseite (Melde-Link) und Absagen von dort."""

    def formular(self, nachricht):
        (name, url), = nachricht[4]
        self.assertEqual(name, "An die Webseite melden")
        self.assertTrue(url.startswith(kr.MELDUNG + "?"))
        self.assertNotIn("webhook", url)
        return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}

    def test_fund_bekommt_melde_link(self):
        self.lauf([], "wache")
        self.tag(2)
        self.seiten[HALLE["url"]] = "<li>Maluma & Gäste 01.08.2027</li>"
        self.lauf([], "wache")
        f = self.formular(self.gesendet[1])
        self.assertEqual((f["template"], f["title"], f["kuenstler"], f["url"]),
                         ("quelle.yml", "Fund: Maluma, Berlin", "Maluma", HALLE["url"]))
        self.assertIn("So 1.8.2027: Berlin", f["notiz"])
        self.assertIn("bitte prüfen", f["notiz"])

    def test_termin_der_webseite_ohne_melde_link(self):
        self.lauf([], "wache")
        self.lauf([termin()], "wache")
        self.assertEqual(self.gesendet[1][1], "Neues Tourdatum: Maluma")
        self.assertFalse(self.gesendet[1][4])

    def test_ausfall_bekommt_melde_link(self):
        for tag, n in ((1, 20), (2, 0), (4, 0)):
            self.seiten[HALLE["url"]] = "".join(f"<li>{i + 1:02}.09.2027 Abba</li>" for i in range(n)) or "leer"
            self.tag(tag)
            self.lauf([], "wache")
        f = self.formular(self.gesendet[1])
        self.assertEqual((f["title"], f["url"], f["kuenstler"]), ("Ausfall: Halle X", HALLE["url"], "allgemein"))
        self.assertIn("vorher 20", f["notiz"])

    def test_ausfall_der_webseite_ohne_melde_link(self):
        self.lauf([], "wache")
        self.lauf([], "wache", stand="2027-04-20")
        self.assertIn("Webseite: zuletzt", self.gesendet[1][2])
        self.assertFalse(self.gesendet[1][4])

    def test_beispiele_sind_als_test_erkennbar(self):
        self.assertEqual(self.aufruf("push-test")[0], 0)
        (_, fund, text, _, links), (_, absage, _, _, ohne) = self.gesendet
        self.assertEqual((fund, absage), ("TEST, Neues Tourdatum: Beispielkünstler", "TEST, Abgesagt: Beispielkünstler"))
        self.assertTrue(all("kein echtes Konzert" in x[2] for x in self.gesendet))
        self.assertIn("Beispielhalle", text)
        ((name, ziel),) = links
        self.assertEqual((name, len(ohne)), ("An die Webseite melden", 0))
        self.assertIn("title=Test%3A+bitte+nicht+abschicken", ziel)
        self.assertNotIn("Fund", ziel)
        self.assertFalse(os.path.exists(kr.status_pfad()))

    def test_absage_einmal(self):
        self.lauf([termin()], "wache")
        weg = termin(status="abg", hinweis="Geld kommt automatisch zurück.")
        with mock.patch.object(live, "push", side_effect=OSError("weg")):
            self.assertEqual(self.lauf([weg], "wache")[0], 1)
        for _ in range(2):
            self.assertEqual(self.lauf([weg], "wache")[0], 0)
        self.assertEqual([g[1] for g in self.gesendet[1:]], ["Abgesagt: Maluma"])
        self.assertEqual(self.gesendet[1][2], "Do 1.7.2027: Berlin, Uber Arena\nGeld kommt automatisch zurück.\n"
                                              "Die Quellen stehen auf der Webseite.")
        self.assertEqual(self.gesendet[1][3], kr.SEITE)

    def test_abgesagtes_ist_kein_neues_tourdatum(self):
        self.lauf([], "wache")
        self.tag(2)
        self.seiten[HALLE["url"]] = "<li>Maluma 01.07.2027</li><li>Maluma 03.07.2027</li>"
        self.lauf([termin(status="abg")], "wache")
        self.assertEqual([g[1] for g in self.gesendet[1:]], ["Neues Tourdatum: Maluma", "Abgesagt: Maluma"])
        self.assertIn("3.7.2027", self.gesendet[1][2])
        self.assertNotIn("1.7.2027", self.formular(self.gesendet[1])["notiz"])

    def fund(self, tag=1, stadt="Berlin", url="https://a.de/", **felder):
        return live.Fund("maluma", f"2027-07-{tag:02}", stadt, "Deutschland", "", "Q", url, **felder)

    def notiz(self, funde):
        return self.formular((None,) * 4 + (kr.melde_fund("Maluma", funde),))["notiz"]

    def test_melde_link_nennt_alle_termine_einer_tour(self):
        notiz = self.notiz([self.fund(i, "Frankfurt") for i in range(1, 13)])
        self.assertEqual(notiz.count("Frankfurt"), 12)

    def test_melde_link_sagt_was_fehlt(self):
        notiz = self.notiz([self.fund(i % 28 + 1, "Saarbrücken") for i in range(50)])
        self.assertIn(f"und {50 - notiz.count('Saarbrücken')} weitere", notiz)

    def test_melde_link_nennt_jede_adresse(self):
        notiz = self.notiz([self.fund(), self.fund(2, "Paris", "https://b.fr/"),
                            self.fund(3, "Köln", gelesen="https://a.de/liste?page=2")])
        self.assertIn("Auf https://b.fr/ steht Fr 2.7.2027: Paris", notiz)
        self.assertIn("Auf https://a.de/liste?page=2 steht Sa 3.7.2027: Köln", notiz)
        self.assertEqual(kr.melde_fund("Maluma", [self.fund(url="https://a.de/" + "%CE%B1" * 80)]), [])

    def test_fund_merkt_sich_die_gelesene_adresse(self):
        self.lauf([], "wache")
        self.tag(2)
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [
            {**HALLE, "daten": HALLE["url"] + "liste"}]}]
        self.seiten[HALLE["url"] + "liste"] = "<li>Maluma 01.08.2027</li>"
        self.lauf([], "wache")
        f = self.formular(self.gesendet[1])
        self.assertEqual(f["url"], HALLE["url"])
        self.assertIn(f"Auf {HALLE['url']}liste steht", f["notiz"])

    def test_alte_absage_ist_keine_nachricht(self):
        weg = [termin(status="abg")]
        self.lauf(weg, "wache")  # neu eingerichtet
        with open(kr.status_pfad(), encoding="utf-8") as f:
            d = json.load(f)
        del d["abgesagt"]  # so sieht das Gedächtnis von Version 1.9 aus
        with open(kr.status_pfad(), "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.lauf(weg, "wache")
        self.assertEqual(len(self.gesendet), 1)
        self.lauf(weg + [termin(status="abg", stadt="Köln", datum_iso="2027-07-03")], "wache")
        self.assertIn("Köln", self.gesendet[1][2])
        self.assertNotIn("Berlin", self.gesendet[1][2])


class Dauerbetrieb(MitPush):
    def programm(self, n):
        self.seiten[HALLE["url"]] = "".join(f"<li>{i + 1:02}.09.2027 Abba</li>" for i in range(n)) or "leer"

    def woche(self, zeit, *argv, **kw):
        """Ein Lauf, bei dem auch die deutsche Zeit weiterläuft."""
        self.jetzt = datetime.fromisoformat(zeit)
        with mock.patch(__name__ + ".JETZT", self.jetzt):
            return self.lauf(*argv, "wache", **kw)

    def titel(self):
        return [g[1] for g in self.gesendet[1:]]

    def test_stiller_ausfall_einmal_je_ausfall(self):
        self.programm(20)
        self.lauf([], "wache")
        for n, tag, meldungen in ((0, 2, 0), (0, 3, 0), (0, 4, 1), (0, 5, 1), (20, 6, 1), (2, 7, 1), (2, 9, 2)):
            self.programm(n)
            self.tag(tag)
            self.lauf([], "wache")
            self.assertEqual(len(self.titel()), meldungen, tag)
        self.assertIn("Halle X: keine Termine mehr erkannt, vorher 20", self.gesendet[1][2])
        self.assertIn("nur noch 2 statt 20", self.gesendet[2][2])

    def test_langsamer_rueckgang_und_immer_leer_warnen_nicht(self):
        for tag, n in enumerate((0, 0, 20, 12, 5, 3, 2, 2, 2), 1):
            self.programm(n)
            self.tag(tag * 2)
            self.lauf([], "wache")
        self.assertEqual(self.titel(), [])

    def test_ausfall_in_mehreren_schritten(self):
        self.programm(30)
        self.lauf([], "wache")
        for n, zeit in ((10, "2027-05-01T18:00"), (3, "2027-05-02T00:00"), (1, "2027-05-02T06:00"),
                        (1, "2027-05-04T12:00")):
            self.programm(n)
            self.jetzt = datetime.fromisoformat(zeit)
            self.lauf([], "wache")
        self.assertEqual(self.titel(), ["Eine Quelle liefert nichts mehr"])
        self.assertIn("nur noch 1 statt 30", self.gesendet[1][2])

    def test_nie_lesbares_portal_meldet_sich_einmal(self):
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE, gut]}]
        self.seiten = {gut["url"]: "leer"}  # HALLE antwortet von Anfang an mit 404
        for zeit, meldungen in (("2027-05-01", 0), ("2027-05-02", 0), ("2027-05-03", 1), ("2027-05-04", 1),
                                ("2027-06-20", 1), ("2027-06-25", 1)):
            self.woche(zeit + "T09:00", [], stand=zeit)
            self.assertEqual(sum("nicht lesbar" in t for t in self.titel()), meldungen, zeit)
        self.assertIn("Halle X: bisher nicht lesbar: Seite antwortet mit HTTP 404",
                      next(g[2] for g in self.gesendet if "nicht lesbar" in g[1]))
        self.assertIn("Wochenbericht: alles läuft", self.titel())
        self.assertFalse([t for t in self.titel() if "gestört" in t])

    def test_langer_ausfall_kommt_nicht_noch_einmal(self):
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE, gut]}]
        self.programm(20)
        self.seiten[gut["url"]] = "leer"
        self.woche("2027-05-01T09:00", [])
        del self.seiten[HALLE["url"]]
        for zeit in ("2027-05-02", "2027-05-05", "2027-06-10", "2027-06-11", "2027-06-15"):
            self.woche(zeit + "T09:00", [], stand=zeit)
        self.assertEqual(sum("Quelle" in t and "Wochen" not in t for t in self.titel()), 1, self.titel())
        self.programm(20)  # geht wieder und fällt danach neu aus
        self.woche("2027-06-16T09:00", [], stand="2027-06-16")
        self.programm(0)
        for zeit in ("2027-06-17", "2027-06-20"):
            self.woche(zeit + "T09:00", [], stand=zeit)
        self.assertEqual(sum("nichts mehr" in t for t in self.titel()), 2, self.titel())

    def test_abgelehnte_quelle_warnt(self):
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.portale = [{"kategorie": "Hallen", "art": "halle", "eintraege": [HALLE, gut]}]
        self.programm(20)
        self.seiten[gut["url"]] = "leer"
        self.lauf([], "wache")
        self.seiten[HALLE["url"]] = (403, {}, "")
        for tag in (2, 3, 4, 5):
            self.tag(tag)
            self.lauf([], "wache")
        self.assertEqual(self.titel(), ["Eine Quelle liefert nichts mehr"])
        self.assertIn("HTTP 403", self.gesendet[1][2])

    def test_kuenstlerquelle_faellt_aus(self):
        quelle, nie = ({"name": n, "url": f"https://{n}.de/"} for n in ("offiziell", "nie"))
        daten = {"kuenstler": {**K["kuenstler"], "maluma": {**K["kuenstler"]["maluma"], "quellen": [quelle, nie]}}}
        self.seiten[quelle["url"]] = "Artikel ohne Termin"
        with mock.patch(__name__ + ".K", daten):
            for tag, seite, meldungen in ((1, "Artikel", 0), (4, "Artikel", 0), (5, (404, {}, ""), 0),
                                          (6, (404, {}, ""), 0), (7, (404, {}, ""), 1), (8, (404, {}, ""), 1)):
                self.seiten[quelle["url"]] = seite
                self.tag(tag)
                self.lauf([], "wache", stand=f"2027-05-{tag:02}")
                self.assertEqual(len(self.titel()), meldungen, tag)
        self.assertIn("Maluma: offiziell: Seite antwortet mit HTTP 404", self.gesendet[1][2])
        self.assertNotIn("nie", self.gesendet[1][2])  # ging noch nie, also kein Ausfall

    def test_wochenbericht_zaehlt_nur_hallen_und_portale(self):
        daten = {"kuenstler": {"maluma": {"name": "Maluma", "quellen": [{"name": "O", "url": "https://o.de/"}]}}}
        self.seiten["https://o.de/"] = "Artikel"
        self.programm(20)
        with mock.patch(__name__ + ".K", daten):
            self.woche("2027-05-01T09:00", [])
            self.woche("2027-05-02T14:00", [])
        self.assertIn("1 Halle oder Portal mit Terminen", self.gesendet[-1][2])

    def test_eingefrorene_seite_faellt_auf(self):
        """Der Server meldet immer „unverändert“, die Termine darauf sind aber längst vorbei."""
        self.programm(20)
        alt = self.seiten[HALLE["url"]]

        def http(url, kopf=None):
            self.seiten[HALLE["url"]] = (304, {}, "") if kopf else (200, {"ETag": "a"}, alt)
            return self.http(url, kopf)
        with mock.patch.object(live, "http", side_effect=http):
            for zeit in ("2027-09-01T09:00", "2027-10-01T09:00", "2027-10-04T09:00"):
                self.woche(zeit, [], stand=zeit[:10])
        self.assertIn("Halle X: keine Termine mehr erkannt, vorher 19", self.gesendet[-1][2] + self.gesendet[-2][2])

    def test_festival_wird_zur_halle(self):
        fest = {**HALLE, "datum_iso": "2027-07-01"}
        gut = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.seiten = {gut["url"]: "leer"}
        self.portale = [{"kategorie": "F", "art": "festival", "eintraege": [fest]},
                        {"kategorie": "H", "art": "halle", "eintraege": [gut]}]
        self.lauf([], "wache")
        self.portale = [{"kategorie": "H", "art": "halle", "eintraege": [HALLE, gut]}]
        self.tag(2)
        self.assertEqual(self.lauf([], "wache")[0], 0)

    def test_zeit_um_behaelt_das_uebrige(self):
        zweite = {**HALLE, "name": "Y", "url": "https://y.de/"}
        self.portale = [{"kategorie": "H", "art": "halle", "eintraege": [HALLE, zweite]}]
        self.seiten = {HALLE["url"]: "leer", zweite["url"]: "leer"}
        uhr = [0]

        def http(url, kopf=None):
            uhr[0] += live.FRIST  # der erste Server braucht die ganze Zeit
            return self.http(url, kopf)
        with mock.patch.object(live, "http", side_effect=http), \
                mock.patch.object(live, "ThreadPoolExecutor", lambda n: ThreadPoolExecutor(1)), \
                mock.patch.object(live.time, "monotonic", side_effect=lambda: uhr[0]):
            code, _, err = self.lauf([], "wache")
        self.assertEqual(code, 0)
        self.assertIn("Zeit um, nicht geprüft: Y", err)
        self.assertIn("halle.de brauchte", err)
        self.assertNotIn(zweite["url"], self.abrufe)
        self.abrufe.clear()  # gleich danach: Y ist dran, die erste Halle hat noch Pause
        self.lauf([], "wache")
        self.assertIn(zweite["url"], self.abrufe)
        self.assertNotIn(HALLE["url"], self.abrufe)

    def test_lange_nicht_geprueftes_zuerst(self):
        quellen = [{"name": n, "url": f"https://{n}.de/", "grund": ""} for n in "abc"]
        alt = {"https://a.de/": {"zeit": "2027-05-01T10:00:00"}, "https://b.de/": {"zeit": "2027-05-01T04:00:00"}}
        folge = []
        with mock.patch.object(live, "_pruefe_server", side_effect=lambda qs, *a, **k: folge.append(qs[0]["name"]) or {}), \
                mock.patch.object(live, "ThreadPoolExecutor", lambda n: ThreadPoolExecutor(1)):
            live.pruefe(quellen, {}, alt, JETZT)
        self.assertEqual(folge, ["c", "b", "a"])

    def test_viele_server_gleichzeitig(self):
        """Ein langsamer Server darf die übrigen nicht aufhalten, auch nicht die Anzeige."""
        quellen = [{"name": str(i), "url": f"https://s{i}.de/", "grund": ""} for i in range(live.GLEICHZEITIG)]
        alle_da, rest_fertig, stand = threading.Barrier(live.GLEICHZEITIG), threading.Event(), []

        def server(qs, *a, **k):
            alle_da.wait(10)  # scheitert, wenn weniger Server gleichzeitig laufen
            if qs[0]["name"] == "0":
                self.assertTrue(rest_fertig.wait(10))
            return {qs[0]["url"]: {}}

        def melde(fertig, alle):
            stand.append((fertig, alle))
            if fertig == alle - 1:
                rest_fertig.set()
        with mock.patch.object(live, "_pruefe_server", side_effect=server):
            self.assertEqual(len(live.pruefe(quellen, {}, {}, JETZT, melde)), live.GLEICHZEITIG)
        self.assertEqual(stand[-1], (live.GLEICHZEITIG, live.GLEICHZEITIG))

    def test_lange_nicht_geprueftes_zuerst_auf_einem_server(self):
        quellen = [{"name": n, "url": f"https://a.de/{n}", "grund": ""} for n in "abc"]
        alt = {"https://a.de/a": {"zeit": "2027-05-01T10:00:00"}, "https://a.de/b": {"zeit": "2027-05-01T04:00:00"}}
        with mock.patch.object(live, "_pruefe_server", return_value={}) as p:
            live.pruefe(quellen, {}, alt, JETZT)
        self.assertEqual([q["name"] for q in p.call_args[0][0]], ["c", "b", "a"])

    def test_ticketmaster_hat_ein_zeitlimit(self):
        uhr = [0]

        def http(url, kopf=None):
            uhr[0] += live.TM_FRIST
            return 200, {}, b"{}"
        with mock.patch.object(live, "http", side_effect=http), \
                mock.patch.object(live.time, "monotonic", side_effect=lambda: uhr[0]):
            _, probleme, _ = live.ticketmaster({"maluma": "Maluma", "danny": "Danny Ocean"}, "k", JETZT)
        self.assertEqual(probleme, {"Zeit für diesen Lauf ist um": ["Danny Ocean"]})

    def test_weitere_seite_nur_im_skript_anders(self):
        def seite(titel, tag, weiter=""):
            return (f"<h1>Programm</h1>{weiter}<script>" + json.dumps({"title": titel, "startDate": tag})
                    + "</script>")
        self.seiten = {HALLE["url"]: seite("Abba", "2027-07-01", '<link rel="next" href="/s2">'),
                       live.urljoin(HALLE["url"], "/s2"): seite("Maluma", "2027-07-10")}
        self.lauf([], "wache")
        with open(self.pfad("status/status.json"), encoding="utf-8") as f:
            self.assertIn("2027-07-10", f.read())

    def test_webseite_nicht_mehr_geprueft(self):  # Stand der Testdaten: 1.5.2027
        for tag, n in (("01", 0), ("03", 0), ("04", 1), ("05", 1)):
            self.woche(f"2027-05-{tag}T09:00", [])
            self.assertEqual(sum("Quelle liefert" in t for t in self.titel()), n, tag)

    def test_wochenbericht(self):
        self.woche("2027-05-01T15:00", [])  # Samstag
        self.woche("2027-05-02T09:00", [])
        self.assertEqual(self.titel(), [])
        v = [{"art": "Presale", "start": "2027-05-05T10:00"}]
        self.woche("2027-05-02T15:00", [termin(verkauf=v)])
        self.assertEqual(self.titel(), ["Neues Tourdatum: Maluma", "Wochenbericht: alles läuft"])
        text = self.gesendet[-1][2]
        for x in ("3 Prüfungen geklappt, 0 fehlgeschlagen", "Neue Tourdaten:\nMaluma, Do 1.7.2027: Berlin",
                  "Mi 5.5.2027, 10:00 Uhr: Presale Maluma, Berlin", "Nächste Konzerte:"):
            self.assertIn(x, text)
        self.woche("2027-05-02T21:00", [termin()])
        self.assertEqual(len(self.titel()), 2)
        self.woche("2027-05-11T09:00", [termin()])  # Sonntag war der Server aus: Bericht kommt nach
        self.assertEqual(self.titel()[-1], "Wochenbericht: 1 Quelle gestört")
        self.assertIn("Keine neuen Tourdaten.", self.gesendet[-1][2])

    def test_wochenbericht_nennt_jede_party_einmal(self):
        self.woche("2027-05-01T15:00", [])
        self.seiten[HALLE["url"]] = "<li>Maluma Party 01.07.2027</li>"
        self.woche("2027-05-02T15:00", [])
        text = self.gesendet[-1][2]
        self.assertIn("Keine neuen Tourdaten.", text)
        self.assertIn(f"{kr.NUR_PARTY}:\nMaluma, Do 1.7.2027: Berlin", text)
        self.assertNotIn("Nächste Konzerte", text)
        self.woche("2027-05-09T15:00", [])
        self.assertIn("Wochenbericht", self.titel()[-1])
        self.assertNotIn(kr.NUR_PARTY, self.gesendet[-1][2])

    def test_wochenbericht_nennt_auch_die_sechste_party(self):
        self.woche("2027-05-01T15:00", [])
        self.seiten[HALLE["url"]] = "".join(f"<li>Maluma Party {t:02}.07.2027</li>" for t in range(1, 8))
        self.woche("2027-05-02T15:00", [])
        self.assertIn("5.7.2027: Berlin", self.gesendet[-1][2])
        self.assertIn("… und 2 weitere, im nächsten Bericht", self.gesendet[-1][2])
        self.woche("2027-05-09T15:00", [])
        self.assertIn("7.7.2027: Berlin", self.gesendet[-1][2])
        self.assertNotIn("5.7.2027: Berlin", self.gesendet[-1][2])

    def test_neue_version_einmal(self):
        self.seiten[kr.VERSIONEN] = "# X\n\nText\n\n## 99.10.0\n\n- Neu\n\n## 99.9.0\n\n- Auch\n\n## 0.1.0\n\n- Alt\n"
        self.lauf([], "wache")
        for tag in (2, 3):
            self.tag(tag)
            self.lauf([], "wache")
        self.assertEqual(self.titel(), ["Neue Version 99.10.0"])
        self.assertIn("- Neu\n- Auch\n", self.gesendet[1][2])
        self.assertNotIn("Alt", self.gesendet[1][2])
        self.assertIn("sudo konzertradar update", self.gesendet[1][2])

    def test_neue_version_kurz_und_lesbar(self):
        lang = "Wort " * 60
        self.seiten[kr.VERSIONEN] = (
            "## 99.2.0\n\n- Steht jetzt in „quellen“. Bisher nicht.\n- Aus „4 - 8. Juli“ wird, z. B. Berlin,\n  ein Abend.\n"
            f"\n## 99.1.0\n\n- {lang}\n- Vier\n- Fünf\n- Sechs\n- Sieben\n")
        self.lauf([], "wache")
        self.tag(2)
        self.lauf([], "wache")
        zeilen = self.gesendet[-1][2].split("\n")
        self.assertEqual(zeilen[:2], ["- Steht jetzt in „quellen“.",
                                      "- Aus „4 - 8. Juli“ wird, z. B. Berlin, ein Abend."])
        self.assertTrue(zeilen[2].endswith("Wort …"))
        self.assertLessEqual(len(zeilen[2]), 202)
        self.assertEqual(zeilen[3:], ["- Vier", "- Fünf", "… und 2 weitere", "", "Einspielen: sudo konzertradar update"])
        self.assertEqual(self.gesendet[-1][4], [("Alle Änderungen", kr.VERSIONEN_SEITE)])

    def test_protokoll_beginnt_mit_dieser_version(self):
        with open(os.path.join(HIER, "CHANGELOG.md"), encoding="utf-8") as f:
            self.assertEqual(re.search(r"^## (.+)$", f.read(), re.M)[1], kr.__version__)


class Discord(unittest.TestCase):
    def test_nachricht(self):
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T", "@everyone [x](https://b.de) " * 200,
                      "https://a.de/")
        d = json.loads(o.open.call_args[0][0].data)
        self.assertLessEqual(len(d["content"]), 2000)
        self.assertTrue(d["content"].endswith("<https://a.de/>"))
        self.assertEqual(d["allowed_mentions"], {"parse": []})
        self.assertNotIn("[x](", d["content"])

    def test_zu_lang_wird_sichtbar_gekuerzt(self):
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T", "\n".join(f"Zeile {i} (x)" for i in range(400)),
                      "https://a.de/")
        d = json.loads(o.open.call_args[0][0].data)["content"]
        self.assertLessEqual(len(d), 2000)
        self.assertRegex(d, r"\nZeile \d+ \\\(x\\\)\n… \\\(gekürzt\\\)\n<https://a\.de/>\Z")

    def test_adressen_in_fremden_texten_nicht_anklickbar(self):
        # Discord macht jedes „https://…“ im Text zum Link, auch ohne Klammern
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T https://boese.de", "Halle: https://boese.de/x",
                      "https://a.de/", [("Tipp https://boese.de", "https://b.de/")])
        text = json.loads(o.open.call_args[0][0].data)["content"]
        self.assertEqual(re.findall(r"\w+://[^\s>]+", text), ["https://b.de/", "https://a.de/"])

    def test_lange_adresse_steht_hinter_dem_text(self):
        ziel = "https://a.de/?x=" + "b" * 200
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T", "x", links=[("Melden", ziel)])
        self.assertTrue(json.loads(o.open.call_args[0][0].data)["content"].endswith(f"\n[Melden](<{ziel}>)"))

    def test_langer_link_verdraengt_den_text_nicht(self):
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T", "x" * 900, "https://a.de/",
                      [("Melden", "https://a.de/?x=" + "b" * 2100)])
        text = json.loads(o.open.call_args[0][0].data)["content"]
        self.assertLessEqual(len(text), 2000)
        self.assertIn("x" * 900, text)
        self.assertTrue(text.endswith("<https://a.de/>"))

    def test_links_bleiben_ganz(self):
        with mock.patch.object(live, "_oeffner") as o:
            live.push("https://discord.com/api/webhooks/1/a", "T", "x" * 3000, links=[("Tickets", "https://a.de/b_c")])
        text = json.loads(o.open.call_args[0][0].data)["content"]
        self.assertTrue(text.endswith("\nTickets: <https://a.de/b_c>"))
        self.assertLessEqual(len(text), 2000)


class Kalender(Basis):
    def ics(self, L):
        ziel = self.pfad("k.ics")
        code, _, err = self.lauf(L, "kalender", "--datei", ziel, "--ueberschreiben")
        self.assertEqual(code, 0, err)
        with open(ziel, "rb") as f:
            return f.read()

    def test_ortszeit_wird_utc(self):
        for land, datum, utc in (("Deutschland", "2027-07-01", "20270701T180000Z"),
                                 ("Deutschland", "2027-12-01", "20271201T190000Z"),
                                 ("Großbritannien", "2027-07-01", "20270701T190000Z"),
                                 ("Finnland", "2027-12-01", "20271201T180000Z")):
            t = self.ics([termin(land=land, datum_iso=datum, zeit="20:00")])
            self.assertIn(f"DTSTART:{utc}".encode(), t, (land, datum))

    def test_ein_eintrag_je_abend(self):
        t = self.ics([termin(datum_bis="2027-07-03", zeit="20:00")])
        self.assertEqual(t.count(b"BEGIN:VEVENT"), 3)
        self.assertEqual(len(set(re.findall(rb"UID:.*", t))), 3)

    def test_ganztaegig_ende_ist_folgetag(self):
        self.assertIn(b"DTEND;VALUE=DATE:20270702", self.ics([termin()]))

    def test_zeilen_hoechstens_75_byte(self):
        t = self.ics([termin(hinweis="Ä, ö; ü " * 40)])
        self.assertTrue(all(len(z) <= 75 for z in t.split(b"\r\n")))
        self.assertIn("Ä\\, ö\\; ü", t.replace(b"\r\n ", b"").decode())

    def test_ueberschreibt_nicht_ungefragt(self):
        ziel = self.pfad("k.ics")
        with open(ziel, "w") as f:
            f.write("wichtig")
        code, _, err = self.lauf([termin()], "kalender", "--datei", ziel)
        self.assertEqual(code, 1)
        self.assertIn("gibt es schon", err)
        with open(ziel) as f:
            self.assertEqual(f.read(), "wichtig")

    def test_ohne_datum_keine_datei(self):
        ziel = self.pfad("k.ics")
        self.assertEqual(self.lauf([termin(datum_iso="", datum="2027")], "kalender", "--datei", ziel)[0], 0)
        self.assertFalse(os.path.exists(ziel))


class Aufruf(Basis):
    def test_falsche_eingaben(self):
        for argv in (["-k", "Shakira"], ["quatsch"], ["neu", "--tage", "0"], ["-s", "x"]):
            code, raus, err = self.lauf([termin()], *argv)
            self.assertEqual((code, raus), (2, ""), argv)
            self.assertIn("Fehler:", err)

    def test_daten_fehlen(self):
        code, _, err = self.aufruf("--gespeichert", "--daten", self.pfad("nix"))
        self.assertEqual(code, 1)
        self.assertIn("nicht lesbar", err)

    def test_zeitumstellung(self):
        self.assertEqual(kr.nach_utc(datetime(2027, 3, 28, 1, 59)), datetime(2027, 3, 28, 0, 59))
        self.assertEqual(kr.nach_utc(datetime(2027, 3, 28, 3, 0)), datetime(2027, 3, 28, 1, 0))
        self.assertEqual(kr.nach_utc(datetime(2027, 10, 31, 4, 0)), datetime(2027, 10, 31, 3, 0))


class EchteDaten(Basis):
    def test_status_wie_in_check(self):
        self.assertEqual(set(kr.STATUS), check.STATUS)

    def test_gebiet_wie_in_check(self):
        self.assertEqual(set(live.LAENDER.values()), check.GEBIET)

    def app_tabelle(self, name):
        """Inhalt von „const NAME = {…};“ aus app.js. Seite und Kommandozeile führen dieselben Tabellen."""
        with open(os.path.join(os.path.dirname(HIER), "app.js"), encoding="utf-8") as f:
            m = re.search(rf"^ *const {name} = \{{\n(.*?)^ *\}};", f.read(), re.S | re.M)
        self.assertIsNotNone(m, f"{name} in app.js nicht gefunden")
        return m[1]

    def test_status_wie_in_app_js(self):
        app = {}
        for zeile in self.app_tabelle("SL").splitlines():
            schluessel, name, stufe = re.fullmatch(r" *(\w+): \['([^']*)', .*, '(\w+)'\],?", zeile).groups()
            app[schluessel] = name, stufe
        self.assertEqual(app, {k: v[:2] for k, v in kr.STATUS.items()})

    def test_zeitzonen_wie_in_app_js(self):
        zonen = {m[1]: int(m[2]) for m in re.finditer(r"'(Europe/\w+)': \['([+-]\d\d)00'", self.app_tabelle("TZ"))}
        laender = {(a or b): zonen[z] for a, b, z in
                   re.findall(r"^ *(?:'([^']+)'|(\w+)): '(Europe/\w+)'", self.app_tabelle("LTZ"), re.M)}
        # app.js kennt dazu andere Schreibweisen wie „England“; das Gebiet nennt nur die hier
        self.assertEqual({k: v for k, v in laender.items() if k in check.GEBIET}, kr.UTC_WINTER)

    def test_alle_befehle_laufen(self):
        daten = os.path.join(os.path.dirname(HIER), "data")
        for b in set(kr.BEFEHLE) - kr.OHNE_DATEN:
            extra = ["--datei", self.pfad("echt.ics")] if b == "kalender" else []
            code, raus, err = self.aufruf(b, *extra, "--daten", daten)
            self.assertEqual((code, err), (0, ""), b)
            self.assertTrue(raus.strip(), b)
        self.assertTrue(self.abrufe)
        self.assertFalse([u for u in self.abrufe if live.sperrgrund(u)])


if __name__ == "__main__":
    unittest.main()
