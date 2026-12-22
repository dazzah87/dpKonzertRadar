#!/usr/bin/env python3
"""Tests für cli/konzertradar.py: python3 -m unittest discover -s cli -p "test_*.py" (nur Standardbibliothek)."""
import contextlib
import gzip
import io
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from email.message import Message
from unittest import mock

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
        self.seiten, self.gesendet, self.abrufe = {}, [], []
        for p in (mock.patch.object(live, "http", side_effect=self.http),
                  mock.patch.object(live, "push", side_effect=lambda *a: self.gesendet.append(a)),
                  mock.patch.object(live.time, "sleep"),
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

    def lauf(self, termine, *argv, log=()):
        """Echter Aufruf über main() mit eigenen Daten: (Code, stdout, stderr)."""
        for name, d in (("kuenstler", K), ("termine", {"belege": BELEGE, "termine": termine}),
                        ("aenderungen", {"stand": "2027-05-01", "aenderungen": list(log)}),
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
            self.assertEqual((f.datum, f.sicher, h), ("2027-07-12", False, []), t)

    def test_text_ohne_jahr_nimmt_das_naechste(self):
        for t, d in (("12.07.", "2027-07-12"), ("Sa 12. Juli", "2027-07-12"), ("Jul 12", "2027-07-12"),
                     ("12.07. 20:00", "2027-07-12"), ("3 avril", "2028-04-03"), ("16Jan.", "2028-01-16"), ("12 mrt", "2028-03-12")):
            (f,), _ = self.funde(f"<li>{t}</li><li>Maluma, 20.00 Uhr</li>")
            self.assertEqual(f.datum, d, t)
            self.assertIn("Jahr geschätzt", f.info)
        for t in ("20.00 Uhr", "12 Marktplatz", "Version 3.12", "31.02."):
            self.assertEqual(self.funde(f"{t} Maluma"), ([], ["maluma"]), t)

    def test_datum_mit_jahr_geht_vor(self):
        self.assertEqual([f.datum for f in self.funde("03.06. Maluma 12.07.2027")[0]], ["2027-07-12"])

    def test_zahl_erkannter_termine(self):
        def n(html):
            return live.auswerten(html, self.NAMEN, self.Q, JETZT.date())[2]
        self.assertEqual(n("<p>1.6.2027 Abba</p><p>2.6.2027 Queen</p><p>1.1.2020 alt</p>"), 2)
        self.assertEqual(n(ld(name="Andere", land="US")), 1)
        self.assertEqual(n("<div id=app></div>"), 0)

    def test_text_ohne_datum_ist_nur_hinweis(self):
        self.assertEqual(self.funde("<p>Maluma kommt</p>"), ([], ["maluma"]))
        self.assertEqual(self.funde("<script>var a='Maluma'</script>"), ([], []))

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

    def test_neue_auswertung_holt_seite_neu(self):
        self.seiten[HALLE["url"]] = (200, {"ETag": "a"}, "leer")
        self.lauf([])
        with mock.patch.object(live, "FASSUNG", live.FASSUNG + 1):
            self.lauf([])
        self.assertEqual(self.abrufe.count(HALLE["url"]), 2)

    def test_quellen_zeigt_ob_termine_lesbar_sind(self):
        self.seiten[HALLE["url"]] = "1.6.2027 Abba"
        self.lauf([])
        self.assertIn("Termine erkannt: 1\n  Halle X: 1 Termin", self.aufruf("quellen")[1])
        self.jetzt = datetime(2027, 5, 2)
        self.seiten[HALLE["url"]] = "<div id=app></div>"
        self.lauf([])
        self.assertIn("keine kommenden Termine erkannt: 1\n  Halle X", self.aufruf("quellen")[1])

    def test_ticketmaster(self):
        def e(land="DE", wer="Maluma", status="onsale"):
            ort = {"name": "A", "city": {"name": "Berlin"}, "country": {"countryCode": land}}
            wann = {"start": {"localDate": "2027-07-01"}, "status": {"code": status}}
            return {"url": "https://t.de/1", "dates": wann,
                    "_embedded": {"venues": [ort], "attractions": [{"name": wer}]}}
        events = [e(), e(land="US"), e(wer="Maluma Tribute"), e(status="canceled")]
        antwort = json.dumps({"_embedded": {"events": events}})
        with mock.patch.object(live, "http", return_value=(200, {}, antwort.encode())):
            self.assertEqual(len(live.ticketmaster({"maluma": "Maluma"}, "k", JETZT)), 1)
        with mock.patch.object(live, "http", return_value=(429, {}, b"")), self.assertRaises(OSError) as c:
            live.ticketmaster({"maluma": "Maluma"}, "geheim", JETZT)
        self.assertNotIn("geheim", str(c.exception))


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


class Wache(Basis):
    def setUp(self):
        super().setUp()
        with open(self.pfad("config.ini"), "w") as f:
            f.write("[konzertradar]\ndiscord_webhook = https://discord.com/api/webhooks/1/abc\n")
        self.seiten[HALLE["url"]] = "leer"

    def tag(self, n):
        self.jetzt = datetime(2027, 5, n)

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

    def test_stoerung_einmal_melden(self):
        self.lauf([], "wache")
        for _ in range(6):
            self.assertEqual(self.aufruf("wache", "--daten", self.pfad("nix"))[0], 1)
        self.assertEqual([g[1] for g in self.gesendet[1:]], ["Konzert-Radar gestört"])

    def test_kaputter_status_meldet_nicht_alles_neu(self):
        self.lauf([], "wache")
        with open(kr.status_pfad(), "w") as f:
            f.write("{")
        self.assertEqual(self.lauf([termin()], "wache")[0], 1)
        self.assertEqual(len(self.gesendet), 1)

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
