#!/usr/bin/env python3
"""Tests für tools/check.py, tools/feed.py, tools/fmt.py, tools/kuenstler.py, tools/plan.py und
tools/abhaken.py.

Aufruf im Repo-Ordner: python3 -m unittest discover -s tools -p "test_*.py"
Nur Standardbibliothek. Jeder Test baut sich kleine Daten selbst, die echten Dateien bleiben unberührt.
"""
import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.dom.minidom
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import abhaken  # noqa: E402
import check  # noqa: E402
import feed  # noqa: E402
import fmt  # noqa: E402
import kuenstler  # noqa: E402
import plan  # noqa: E402

A = {"maluma": {"name": "Maluma"}}
BELEGE = {
    "lv": {"name": "Live Nation", "url": "https://www.livenation.de/x"},
    "seo": {"name": "SEO-Seite", "url": "https://example.org/x", "schwach": True},
}


def termin(**felder):
    e = {"kuenstler": "maluma", "stadt": "Berlin", "land": "Deutschland", "halle": "Uber Arena",
         "status": "best", "datum_iso": "2027-05-01", "seit": "2026-12-01", "belege": ["lv"]}
    e.update(felder)
    return e


class Basis(unittest.TestCase):
    def setUp(self):
        self.setze_zurueck()

    def setze_zurueck(self):
        check.fehler.clear()
        check.warnungen.clear()

    def termine(self, *e):
        check.pruefe_termine({"belege": BELEGE, "termine": list(e)}, A, "2026-12-21")
        return check.fehler, check.warnungen


class Termine(Basis):
    def test_gueltiger_termin(self):
        f, w = self.termine(termin())
        self.assertEqual(f, [])

    def test_ohne_beleg(self):
        for belege in ([], None, "lv"):
            check.fehler.clear()
            f, _ = self.termine(termin(belege=belege))
            self.assertEqual(len([x for x in f if "ohne Beleg" in x]), 1, f)

    def test_unbekannter_beleg(self):
        f, _ = self.termine(termin(belege=["gibtsnicht"]))
        self.assertTrue(any("gibt es nicht" in x for x in f))

    def test_bestaetigt_nur_mit_schwacher_quelle(self):
        f, _ = self.termine(termin(belege=["seo"]))
        self.assertTrue(any("schwachen Quellen" in x for x in f))

    def test_geruecht_mit_schwacher_quelle_erlaubt(self):
        f, _ = self.termine(termin(belege=["seo"], status="ger", halle="Halle noch nicht bekannt"))
        self.assertEqual(f, [])

    def test_bestaetigt_braucht_halle(self):
        f, _ = self.termine(termin(halle="Halle noch nicht bekannt"))
        self.assertTrue(any("bekannte Halle" in x for x in f))

    def test_unbekannter_status(self):
        f, _ = self.termine(termin(status="vielleicht"))
        self.assertTrue(any("unbekannter Status" in x for x in f))

    def test_falsches_datum(self):
        f, _ = self.termine(termin(datum_iso="2027-02-30"))
        self.assertTrue(any("kein gültiges Datum" in x for x in f))

    def test_beleg_ohne_https_zaehlt_nicht(self):
        belege = {"alt": {"name": "Alt", "url": "http://alt.de/"}}
        check.pruefe_termine({"belege": belege, "termine": [termin(belege=["alt"])]}, A, "2026-12-21")
        self.assertTrue(any("kein Beleg mit gültiger https-Adresse" in x for x in check.fehler))

    def test_doppelter_termin_und_unbenutzter_beleg(self):
        f, w = self.termine(termin(), termin())
        self.assertEqual(f, [])
        self.assertEqual(sum("früherer Eintrag" in x for x in w), 1)
        self.assertEqual([x for x in w if "keinem Termin" in x], ["Beleg seo: wird von keinem Termin benutzt"])


    def test_jede_regel_meldet_genau_ihren_fehler(self):
        wv = {"name": "viagogo", "url": "https://www.viagogo.de/x"}
        for felder, text in (
                ({"kuenstler": "fremd"}, "steht nicht in kuenstler.json"),
                ({"stadt": ""}, "stadt fehlt"),
                ({"land": ""}, "land fehlt"),
                ({"datum_iso": "", "datum_bis": "2027-05-02", "status": "unb"}, "datum_bis ohne datum_iso"),
                ({"datum_bis": "2027-04-30"}, "datum_bis liegt vor"),
                ({"zeit": "25:00"}, "keine Uhrzeit"),
                ({"seit": ""}, "seit fehlt"),
                ({"status": "versch"}, "verschoben_von fehlt"),
                ({"datum_iso": "", "datum": "2027"}, "braucht datum_iso"),
                ({"halle": ""}, "bekannte Halle"),
                ({"halle": "Uber Arena (vermutet)"}, "bekannte Halle"),
                ({"datum_iso": 20270501}, "kein Datum"),
                ({"tickets": [{"url": "https://h.de/"}]}, "name fehlt"),
                ({"tickets": [wv]}, "Wiederverkauf ohne"),
                ({"status": "vvk", "tickets": [{**wv, "wiederverkauf": True}]}, "beim Erstverkäufer"),
                ({"tickets": [{"name": "Halle", "url": "http://halle.de/"}]}, "nicht mit https://"),
                ({"verkauf": [{"start": "2027-01-05"}]}, "kein Zeitpunkt"),
                ({"entfernung": "ca. 5 km ab Potsdam"}, "ab Berlin")):
            with self.subTest(felder):
                check.fehler.clear()
                f, _ = self.termine(termin(**felder))
                self.assertEqual(len(f), 1, f)
                self.assertIn(text, f[0])

    def test_warnungen_blockieren_nicht(self):
        for felder, text in (
                ({"land": "Norwegen"}, "außerhalb des Gebiets"),
                ({"seit": "2026-12-22"}, "nach dem Stand"),
                ({"status": "ang", "belege": ["seo"]}, "schwachen Quellen"),
                ({"status": "unb", "datum_iso": ""}, "das Jahr nennen"),
                ({"status": "unb", "tickets": [{"name": "H", "url": "https://h.de/"}]}, "läuft der Verkauf")):
            with self.subTest(felder):
                self.setUp()
                f, w = self.termine(termin(**felder))
                self.assertEqual(f, [])
                self.assertTrue(any(text in x for x in w), w)

    def test_beleg_ohne_namen(self):
        for beleg in ("https://lv.de/", {"url": "https://lv.de/"}):
            check.fehler.clear()
            check.pruefe_belegliste({"lv": beleg})
            self.assertEqual(check.fehler, ["Beleg lv: name fehlt"])

    def test_gleicher_tag_in_anderer_halle_ist_kein_doppel(self):
        for felder in ({"halle": "Velodrom"}, {"datum_iso": "2027-05-02"}, {"stadt": "Köln"}):
            check.warnungen.clear()
            _, w = self.termine(termin(), termin(**felder))
            self.assertFalse([x for x in w if "früherer Eintrag" in x], felder)

    def test_eintrag_der_kein_objekt_ist(self):
        f, _ = self.termine("Berlin", termin(stadt=""))
        self.assertEqual(f, ["Termin 1: Eintrag muss ein Objekt sein", "Termin 2 (maluma, ): stadt fehlt"])

    def test_kaputte_adresse_ist_ein_fehler_kein_absturz(self):
        f, _ = self.termine(termin(tickets=[{"name": "Halle", "url": "https://[x.de/"}]))
        self.assertEqual(len(f), 1)
        self.assertIn("https://[x.de/", f[0])


class Ordner(Basis):
    """Repo-Ordner zum Wegwerfen, für Funktionen, die Dateien lesen oder schreiben."""

    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        os.mkdir(os.path.join(self.root, "data"))
        for modul in (check, feed, fmt, kuenstler):
            p = mock.patch.object(modul, "ROOT", self.root)
            p.start()
            self.addCleanup(p.stop)

    def schreibe(self, name, text):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def lies(self, name):
        with open(os.path.join(self.root, name), encoding="utf-8") as f:
            return f.read()


class Verschwunden(Ordner):
    """Ein Konzert, das aus termine.json fällt, darf nicht unbemerkt von der Seite verschwinden."""

    def verlust(self, alt, neu):
        check.warnungen.clear()
        check.pruefe_verschwunden({"termine": alt}, {"termine": neu}, "2026-12-26")
        return check.warnungen

    def test_geloeschter_termin_warnt(self):
        w = self.verlust([termin(), termin(datum_iso="2027-05-02"), termin(stadt="Köln")], [termin()])
        self.assertEqual(len(w), 2, w)
        self.assertIn("1 Termin(e) von maluma in Berlin", w[0])
        self.assertIn("Köln", w[1])

    def test_ohne_datum_und_mehrtaegig_zaehlen_als_kommend(self):
        self.assertEqual(len(self.verlust([termin(datum_iso=""), termin(datum_iso="2026-12-24", datum_bis="2026-12-26")], [])), 1)
        self.assertIn("2 Termin(e)", check.warnungen[0])

    def test_kein_verlust(self):
        for alt, neu in (([termin()], [termin(datum_iso="2027-06-01", halle="Olympiastadion", status="versch")]),
                         ([termin()], [termin(status="abg")]),
                         ([termin(datum_iso="2026-12-25")], []),
                         ([], [termin()])):
            with self.subTest(neu):
                self.assertEqual(self.verlust(alt, neu), [])

    def test_vergleicht_mit_dem_letzten_commit(self):
        self.assertIsNone(check.letzter_commit("termine.json"))  # kein Git-Ordner
        check.pruefe_verschwunden(None, {"termine": []}, "2026-12-26")
        self.schreibe("data/termine.json", json.dumps({"termine": [termin()]}))
        for befehl in (["init", "-q"], ["add", "."],
                       ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                        "commit", "-qm", "x"]):
            subprocess.run(["git", *befehl], cwd=self.root, check=True)
        self.schreibe("data/termine.json", "{}")
        self.assertEqual(check.letzter_commit("termine.json"), {"termine": [termin()]})
        self.assertIsNone(check.letzter_commit("neu.json"))


class Portale(Basis):
    def portale(self, *kats):
        check.pruefe_portale({"portale": list(kats)})
        return check.fehler, check.warnungen

    def test_gueltig(self):
        f, w = self.portale({"kategorie": "Hallen", "art": "halle", "eintraege": [
            {"name": "Tempodrom", "url": "https://www.tempodrom.de/", "stadt": "Berlin", "land": "Deutschland",
             "geprueft": "2026-12-20", "ergebnis": "kein Termin"}]})
        self.assertEqual((f, w), ([], []))

    def test_unbekannte_art(self):
        f, _ = self.portale({"kategorie": "X", "art": "kiosk", "eintraege": []})
        self.assertTrue(any("art unbekannt" in x for x in f))

    def test_festival_braucht_ort_und_datum(self):
        e = {"name": "Fest", "url": "https://f.de/", "stadt": "Köln", "land": "Deutschland"}
        f, _ = self.portale({"kategorie": "F", "art": "festival", "eintraege": [e]})
        self.assertTrue(any("datum_iso" in x for x in f))
        check.fehler.clear()
        f, w = self.portale({"kategorie": "F", "art": "festival", "eintraege": [
            {**e, "datum_iso": "2027-07-08", "datum_bis": "2027-07-10"}]})
        self.assertEqual((f, w), ([], []))
        f, _ = self.portale({"kategorie": "F", "art": "festival", "eintraege": [
            {**e, "datum_iso": "2027-07-08", "datum_bis": "2027-07-01"}]})
        self.assertEqual(len(f), 1)

    def test_halle_ohne_land(self):
        f, _ = self.portale({"kategorie": "Hallen", "art": "halle", "eintraege": [
            {"name": "Halle", "url": "https://example.org/", "stadt": "Berlin"}]})
        self.assertTrue(any("land" in x for x in f))

    def test_nur_https(self):
        f, _ = self.portale({"kategorie": "X", "art": "club", "eintraege": [{"name": "Y", "url": "http://y.de/"}]})
        self.assertEqual(len(f), 1)

    def test_daten_nur_vom_selben_server(self):
        for daten, fehler in (("https://y.de/d.json", 0), ("https://z.de/d.json", 1)):
            f, _ = self.portale({"kategorie": "X", "art": "club", "eintraege": [
                {"name": "Y", "url": "https://y.de/", "daten": daten}]})
            self.assertEqual(len(f), fehler, daten)

    def test_unvollstaendige_eintraege(self):
        e = {"name": "Y", "url": "https://y.de/", "land": "Deutschland"}
        for art, felder, text in (
                ("halle", {}, "stadt fehlt"),
                ("club", {"name": ""}, "name fehlt"),
                ("club", {"versucht": "gestern"}, "versucht ist kein Datum"),
                ("club", {"geprueft": "2026-12-20"}, "geprueft ohne ergebnis")):
            with self.subTest(text):
                self.setUp()
                f, w = self.portale({"kategorie": "X", "art": art, "eintraege": [{**e, **felder}]})
                self.assertEqual(len(f + w), 1, f + w)
                self.assertIn(text, (f + w)[0])

    def test_vergangenes_festival_warnt(self):
        e = {"name": "F", "url": "https://f.de/", "stadt": "Köln", "land": "Deutschland", "datum_iso": "2026-07-01"}
        check.pruefe_portale({"portale": [{"kategorie": "F", "art": "festival", "eintraege": [e]}]}, "2026-12-21")
        self.assertTrue(any("Festival ist vorbei" in x for x in check.warnungen))
        for stand in ("2026-07-02", ""):  # läuft noch bis heute, oder der Stand fehlt
            check.warnungen.clear()
            e["datum_bis"] = "2026-07-02"
            check.pruefe_portale({"portale": [{"kategorie": "F", "art": "festival", "eintraege": [e]}]}, stand)
            self.assertEqual(check.warnungen, [])

    def test_gruppe_ohne_namen_und_doppelter_eintrag(self):
        e = {"name": "Y", "url": "https://y.de/"}
        f, w = self.portale({"art": "club", "eintraege": [e]}, {"kategorie": "X", "art": "shop", "eintraege": [e]})
        self.assertEqual(f, ["Ticketportale, 1: kategorie fehlt"])
        self.assertEqual(w, ["Ticketportale, X, Y: steht doppelt in den Ticketportalen"])

    def test_falsches_pruefdatum(self):
        f, _ = self.portale({"kategorie": "X", "art": "club", "eintraege": [
            {"name": "Y", "url": "https://y.de/", "geprueft": "20.12.2026", "ergebnis": "ok"}]})
        self.assertTrue(any("geprueft" in x for x in f))


class DoppelteSchluessel(Ordner):
    """JSON behält bei gleichen Schlüsseln nur den letzten: Der erste Künstler oder Beleg wäre still weg."""
    DOPPELT = '{"belege": {"lv": {"name": "Erster"}, "lv": {"name": "Zweiter"}}}'

    def test_fmt_schreibt_nicht_und_verliert_nichts(self):
        self.schreibe("data/termine.json", self.DOPPELT)
        with self.assertRaisesRegex(ValueError, "lv"):
            fmt.main([])
        self.assertEqual(self.lies("data/termine.json"), self.DOPPELT)

    def test_check_meldet_fehler(self):
        self.schreibe("data/termine.json", self.DOPPELT)
        check.lade("termine.json")
        self.assertEqual(len(check.fehler), 1)
        self.assertIn("lv", check.fehler[0])


class Kuenstler(Ordner):
    def kuenstler(self, **felder):
        check.fehler.clear()
        check.pruefe_kuenstler({"kuenstler": {"maluma": {"name": "Maluma", "farbe": "#d33", **felder}}})
        return check.fehler

    def test_jede_regel_meldet_genau_ihren_fehler(self):
        self.assertEqual(self.kuenstler(), [])
        for felder, text in (
                ({"name": ""}, "name fehlt"),
                ({"farbe": "red"}, "keine #hex-Farbe"),
                ({"axs": "http://axs.com/"}, "https://"),
                ({"quellen": [{"name": "Q", "url": "", "ergebnis": "x"}]}, "Adresse fehlt"),
                ({"quellen": [{"name": "Q", "url": "https://q.de/", "ergebnis": "x", "geprueft": "heute"}]}, "geprueft"),
                ({"quellen": [{"name": "Q", "url": "https://q.de/", "ergebnis": "x", "tourliste": "ja"}]}, "tourliste"),
                ({"vorverkauf": {"wege": [{"url": "http://x.de/", "quelle": "X"}]}}, "https://"),
                ({"social": {"x": "@maluma"}}, "nur der Handle")):
            with self.subTest(felder):
                f = self.kuenstler(**felder)
                self.assertEqual(len(f), 1, f)
                self.assertIn(text, f[0])

    def test_quelle_ohne_ergebnis_und_tipp_ohne_beleg_warnen(self):
        self.kuenstler(websuche={}, quellen=[{"name": "Q", "url": "https://q.de/"}],
                       vorverkauf={"wege": [{"url": "https://x.de/"}]})
        self.assertEqual(len(check.warnungen), 2, check.warnungen)
        self.assertIn("ergebnis fehlt", check.warnungen[0])
        self.assertIn("ohne Quelle", check.warnungen[1])

    def test_foto_nur_lokal_und_mit_bildnachweis(self):
        os.mkdir(os.path.join(self.root, "img"))
        self.schreibe("img/maluma.webp", "")
        foto = {"datei": "img/maluma.webp", "urheber": "U", "lizenz": "CC0", "quelle": "https://c.org/",
                "lizenz_url": "https://l.org/"}
        self.assertEqual(self.kuenstler(foto=foto), [])
        for felder, text in (
                ({"datei": "https://fremd.de/a.webp"}, "unter img/"),
                ({"datei": "img/fehlt.webp"}, "Datei fehlt"),
                ({"urheber": ""}, "Bildnachweis"),
                ({"lizenz": ""}, "Bildnachweis"),
                ({"quelle": ""}, "(quelle)"),
                ({"lizenz_url": ""}, "(lizenz_url)")):
            with self.subTest(felder):
                f = self.kuenstler(foto={**foto, **felder})
                self.assertEqual(len(f), 1, f)
                self.assertIn(text, f[0])


class NeuerKuenstler(Ordner):
    """Der Ablauf aus CLAUDE.md mit einem erfundenen Künstler, in einer Kopie der echten Dateien."""
    ECHT = check.ROOT
    NEU = {"name": "Zoë & die 7 Prüfsteine", "farbe": "#112233", "status": "Keine Termine gefunden", "text": "Erfunden.",
           "suchbegriff": "Zoë", "songkick": "https://s.example/zoe", "bandsintown": "https://b.example/zoe",
           "social": {"instagram": "zoe"}, "offen": {"axs": "Keine Künstlerseite gefunden.", "foto": "Kein freies Foto."},
           "websuche": {"namen": ["Zoë"], "sprachen": ["de"], "medien": ["laut.de"]},
           "vorverkauf": {"wege": [{"aktion": "Alarm setzen", "url": "https://e.example/", "quelle": "E"}]},
           "quellen": [{"name": f"Q{i}", "url": f"https://q{i}.example/", "ergebnis": "Kein Termin."} for i in range(3)]}

    def setUp(self):
        super().setUp()
        for name in ("data", "img", ".github"):
            shutil.copytree(os.path.join(self.ECHT, name), os.path.join(self.root, name), dirs_exist_ok=True)
        for name in ("index.html", "app.js", "version.json", "README.md", "CLAUDE.md", "manifest.webmanifest"):
            shutil.copy(os.path.join(self.ECHT, name), self.root)
        self.daten = json.loads(self.lies("data/kuenstler.json"))
        self.K = self.daten["kuenstler"]

    def still(self, funktion, *args):
        with mock.patch("builtins.print"):
            return funktion(*args)

    def aufnehmen(self, **felder):
        self.K["zoe"] = {**json.loads(json.dumps(self.NEU)), **felder}
        self.speichern()

    def speichern(self):
        self.schreibe("data/kuenstler.json", fmt.kanonisch(self.daten))
        feed.main()

    def pruefe(self):
        check.fehler.clear()
        check.warnungen.clear()
        self.still(check.main)
        return check.fehler

    def test_ablauf_von_anfang_bis_ende(self):
        self.aufnehmen()
        self.assertEqual({f.split(":")[0] for f in self.pruefe()}, set(kuenstler.STELLEN))
        self.assertEqual(self.still(kuenstler.main, ["--listen"]), 0)
        self.assertEqual(self.pruefe(), [])
        self.assertIn("Zoë &amp; die 7 Prüfsteine in Deutschland", self.lies("index.html"))
        self.assertIn("Zoë & die 7 Prüfsteine in", json.loads(self.lies("manifest.webmanifest"))["description"])
        self.assertIn('        - "Zoë & die 7 Prüfsteine"\n    validations:', self.lies(".github/ISSUE_TEMPLATE/quelle.yml"))
        # und wieder heraus: Nichts bleibt zurück
        del self.K["zoe"]
        self.speichern()
        self.still(kuenstler.main, ["--listen"])
        self.assertEqual(self.pruefe(), [])
        for name in kuenstler.STELLEN:
            with open(os.path.join(self.ECHT, name), encoding="utf-8") as f:
                self.assertEqual(self.lies(name), f.read())

    def test_jede_luecke_faellt_auf(self):
        self.aufnehmen()
        self.still(kuenstler.main, ["--listen"])
        offen, foto = self.NEU["offen"], self.K["maluma"]["foto"]
        for felder, bereich, text in (
                ({"text": " "}, "Angaben", "text fehlt"),
                ({"status": "", "suchbegriff": ""}, "Angaben", "status, suchbegriff fehlt"),
                ({"schreibweisen": "Zoe"}, "Angaben", "Liste von Namen"),
                ({"schreibweisen": ["Paris"]}, "Name in cli/", "falsche Meldungen"),
                ({"farbe": "#fff"}, "Farbe", "sechsstellige"),
                ({"farbe": self.K["maluma"]["farbe"]}, "Farbe", "zu ähnlich wie Maluma"),
                ({"websuche": {"namen": ["Zoë"], "sprachen": ["de"]}}, "Websuche", "medien fehlt"),
                ({"songkick": ""}, "songkick", "Grund"),
                ({"bandsintown": ""}, "bandsintown", "Grund"),
                ({"social": {}}, "instagram", "Grund"),
                ({"vorverkauf": {"kurz": "x"}}, "vorverkauf", "Grund"),
                ({"quellen": self.NEU["quellen"][:2]}, "quellen", "weniger als 3"),
                ({"offen": {"axs": offen["axs"]}}, "foto", "Grund"),
                ({"offen": {"foto": offen["foto"]}}, "axs", "Grund"),
                ({"offen": {**offen, "axs": ""}}, "offen", "Grund fehlt"),
                ({"offen": {**offen, "tidal": "x"}}, "offen", "unbekannte Angabe"),
                ({"offen": {**offen, "songkick": "x"}}, "offen", "Grund löschen"),
                ({"offen": "nichts"}, "offen", "Objekt"),
                ({"foto": foto, "offen": {"axs": "x"}}, "foto", "img/zoe.webp heißen")):
            with self.subTest(felder):
                self.aufnehmen(**felder)
                self.assertTrue(any(f.startswith(f"Künstler zoe, {bereich}: ") and text in f for f in self.pruefe()),
                                check.fehler)

    def test_name_der_falsche_meldungen_gibt(self):
        orte = kuenstler.ortsnamen([{"eintraege": [{"name": "Astra Kulturhaus"}]}])
        for name, text in (("Paris", "Namen „paris“"), ("Astra", "Astra Kulturhaus"), ("Ocean", "Künstler „Danny Ocean“"),
                           ("Zoë", "")):
            with self.subTest(name):
                A = {**self.K, "neu": {**self.NEU, "name": name}}
                mangel = dict(kuenstler.pruefliste("neu", A, orte))["Name in cli/"]
                self.assertEqual(len(mangel), bool(text), mangel)
                self.assertIn(text, "".join(mangel))

    def test_foto_groesse_format_und_lizenz(self):
        def webp(art, rest):
            return b"RIFF\0\0\0\0WEBP" + art + b"\0\0\0\0" + rest + bytes(20)
        pfad = os.path.join(self.root, "img", "zoe.webp")
        foto = {**self.K["maluma"]["foto"], "datei": "img/zoe.webp"}

        def mangel(inhalt, **felder):
            with open(pfad, "wb") as f:
                f.write(inhalt)
            return dict(kuenstler.pruefliste("zoe", {"zoe": {**self.NEU, "foto": {**foto, **felder}}}))["foto"]
        n = (319 | 319 << 14).to_bytes(4, "little")
        for art, rest, ok in ((b"VP8 ", bytes(6) + b"\x40\x01\x40\x01", True), (b"VP8 ", bytes(6) + b"\x40\x01\x41\x01", False),
                              (b"VP8L", b"\x2f" + n, True), (b"VP8X", bytes(4) + b"\x3f\x01\0\x3f\x01\0", True)):
            self.assertEqual(not mangel(webp(art, rest)), ok, (art, ok))
        self.assertIn("320 x 320", mangel(b"\x89PNG")[0])
        gut = webp(b"VP8L", b"\x2f" + n)
        for lizenz, ok in (("CC0", True), ("CC BY-SA 3.0 DE", True), ("CC BY-NC 4.0", False), ("CC BY-ND 2.0", False),
                           ("Alle Rechte vorbehalten", False)):
            self.assertEqual(not mangel(gut, lizenz=lizenz), ok, lizenz)

    def test_status_passt_zu_den_terminen(self):
        for felder, n in (({}, 1), ({"datum_iso": ""}, 1), ({"datum_iso": "2026-12-01"}, 0), ({"status": "abg"}, 0),
                          ({"datum_iso": "2026-12-01", "datum_bis": "2026-12-22"}, 1), ({"kuenstler": "maluma"}, 0)):
            check.warnungen.clear()
            check.pruefe_status({"zoe": self.NEU}, {"termine": [termin(**{"kuenstler": "zoe", **felder})]}, "2026-12-21")
            self.assertEqual(len(check.warnungen), n, felder)

    def test_fehlende_datei_ist_ein_fehler_kein_absturz(self):
        os.remove(os.path.join(self.root, "README.md"))
        self.assertIn("README.md: Stelle mit den Künstlernamen nicht gefunden", "\n".join(self.pruefe()))

    def test_uebriges_foto_faellt_auf(self):
        self.schreibe("img/weg.webp", "")
        self.assertEqual(kuenstler.pruefe_listen(self.K), [("img/weg.webp", "gehört zu keinem Künstler")])

    def test_formular_namen_die_yaml_anders_liest(self):
        for name, soll in (("A. R. Rahman", "A. R. Rahman"), ("1975", '"1975"'), ("No", '"No"'), ("X: Y", '"X: Y"')):
            self.assertEqual(kuenstler._yaml(name), soll)


class Aenderungen(Basis):
    def test_regeln(self):
        gut = {"datum": "2026-12-20", "kuenstler": "maluma", "text": "Neu"}
        for eintraege, stand, fehler, warnung in (
                ([gut], "2026-12-22", "", ""),
                ([gut], "", "stand fehlt", ""),
                ([gut], "2026-12-01", "erster_stand liegt nach", "nach dem Stand"),
                ([{**gut, "text": ""}], "2026-12-22", "text fehlt", ""),
                ([{**gut, "kuenstler": "fremd"}], "2026-12-22", "steht nicht in", ""),
                ([{**gut, "url": "http://x.de/"}], "2026-12-22", "https://", ""),
                ([gut, {**gut, "datum": "2026-12-21"}], "2026-12-22", "", "neueste zuerst")):
            with self.subTest(fehler=fehler, warnung=warnung):
                self.setUp()
                check.pruefe_aenderungen({"stand": stand, "erster_stand": "2026-12-19", "aenderungen": eintraege}, A)
                for liste, text in ((check.fehler, fehler), (check.warnungen, warnung)):
                    self.assertEqual(len(liste), 1 if text else 0, liste)
                    self.assertIn(text, "".join(liste))


class Seite(Ordner):
    """Sicherheitsregeln der Seite: Jede Aufweichung der index.html muss die Veröffentlichung stoppen."""
    CSP = "default-src 'none'; script-src 'self'; connect-src 'self'"

    def seite(self, csp=CSP, zusatz="", version='{"version": "1.2.3", "commit": ""}'):
        check.fehler.clear()
        self.schreibe("index.html", f'<meta http-equiv="Content-Security-Policy" content="{csp}">\n'
                                    f'<a href="https://example.org/">Link</a>{zusatz}\n<script src="app.js"></script>')
        self.schreibe("app.js", "")
        self.schreibe("version.json", version)
        check.pruefe_seite()
        return check.fehler

    def test_gueltige_seite(self):
        self.assertEqual(self.seite(), [])

    def test_fehlende_csp(self):
        self.seite()
        self.schreibe("index.html", '<script src="app.js"></script>')
        check.fehler.clear()
        check.pruefe_seite()
        self.assertEqual(check.fehler, ["index.html: Content-Security-Policy fehlt"])

    def test_aufgeweichte_csp(self):
        for csp in ("script-src 'self'", "default-src 'none'; script-src 'self' 'unsafe-inline'",
                    self.CSP + " https://fremd.de"):
            with self.subTest(csp):
                self.assertEqual(len(self.seite(csp=csp)), 1)

    def test_skript_und_fremde_inhalte(self):
        for zusatz, text in (("<script>alert(1)</script>", "Skript im HTML"),
                             ('<script src="fremd.js"></script>', "Skript im HTML"),
                             ('<b onclick="x()">x</b>', "Inline-Ereignis"),
                             ('<img src="https://fremd.de/a.png">', "fremden Server"),
                             ('<link rel="stylesheet" href="https://fonts.googleapis.com/x">', "fremden Server")):
            with self.subTest(zusatz):
                f = self.seite(zusatz=zusatz)
                self.assertEqual(len(f), 1, f)
                self.assertIn(text, f[0])

    def test_app_js_fehlt(self):
        self.seite()
        os.remove(os.path.join(self.root, "app.js"))
        check.pruefe_seite()
        self.assertEqual(check.fehler, ["app.js: fehlt"])

    def test_version(self):
        for version in ('{"version": "1.2"}', '{"version": "1.2.3", "commit": "main"}', "kaputt"):
            with self.subTest(version):
                self.assertEqual(len(self.seite(version=version)), 1)


class GanzeDateien(Ordner):
    def test_fehlende_listen_sind_fehler(self):
        """Ein leerer oder umbenannter Bereich darf nicht als „alles in Ordnung“ durchgehen."""
        for pruefe, text in ((lambda: check.pruefe_kuenstler({}), "„kuenstler“ fehlt"),
                             (lambda: check.pruefe_kuenstler({"kuenstler": []}), "„kuenstler“ fehlt"),
                             (lambda: check.pruefe_kuenstler({"kuenstler": {}}), "„kuenstler“ fehlt"),
                             (lambda: check.pruefe_portale({}), "portale fehlt"),
                             (lambda: check.pruefe_portale({"portale": []}), "portale fehlt"),
                             (lambda: check.pruefe_portale({"portale": {"a": 1}}), "portale fehlt"),
                             (lambda: check.pruefe_termine({"belege": {}}, A, ""), "„termine“ fehlt"),
                             (lambda: check.pruefe_termine({"termine": []}, A, ""), "„belege“ fehlt"),
                             (lambda: check.pruefe_aenderungen({"stand": "2026-12-22", "erster_stand": "2026-12-19"},
                                                               A), "„aenderungen“ fehlt")):
            with self.subTest(text):
                check.fehler.clear()
                pruefe()
                self.assertEqual(len(check.fehler), 1, check.fehler)
                self.assertIn(text, check.fehler[0])

    def test_format_abweichung_ist_ein_fehler(self):
        self.schreibe("data/x.json", '{"a":1}')
        check.pruefe_format()
        self.assertEqual(len(check.fehler), 1)
        fmt.main([])
        check.fehler.clear()
        check.pruefe_format()
        self.assertEqual(check.fehler, [])


class GanzerLauf(Ordner):
    """tools/check.py von vorn bis hinten mit vollständigen Daten: Nur ein Fehler darf die Veröffentlichung stoppen."""

    def setUp(self):
        super().setUp()
        Seite.seite(self, csp=Seite.CSP, zusatz="kommender Konzerte von Maluma in Deutschland")
        os.makedirs(os.path.join(self.root, ".github", "ISSUE_TEMPLATE"))
        self.schreibe(".github/ISSUE_TEMPLATE/quelle.yml", "        - allgemein\n        - Maluma\n")
        self.schreibe("CLAUDE.md", "- **Nur diese Künstler:** Maluma. Neue Künstler")
        for name in ("README.md", "manifest.webmanifest"):
            self.schreibe(name, "Kommende Konzerte von Maluma in Deutschland")
        halle = {"name": "Tempodrom", "url": "https://t.de/p", "daten": "https://t.de/d.json", "stadt": "Berlin",
                 "land": "Deutschland", "geprueft": "2026-12-20", "versucht": "2026-12-21", "ergebnis": "kein Termin"}
        self.daten = {
            "kuenstler": {"kuenstler": {"maluma": {
                "name": "Maluma", "farbe": "#dd3333", "status": "Tour", "text": "x", "suchbegriff": "Maluma",
                "axs": "https://axs.com/m", "songkick": "https://s.de/m", "bandsintown": "https://b.de/m",
                "offen": {"foto": "Kein freies Foto."},
                "quellen": [{"name": "Q", "url": "https://q.de/", "ergebnis": "x", "geprueft": "2026-12-20",
                             "versucht": "2026-12-21", "tourliste": True},
                            *({"name": n, "url": f"https://{n}.de/", "ergebnis": "x"} for n in ("r", "s"))],
                "websuche": {"namen": ["Maluma"], "sprachen": ["es"], "medien": ["laut.de"]},
                "vorverkauf": {"wege": [{"url": "https://x.de/", "quelle": "X"}, {"beleg": "https://y.de/"}]},
                "social": {"instagram": "maluma", "x": "maluma", "tiktok": ""}}}},
            "portale": {"portale": [{"kategorie": "Hallen", "art": "halle", "eintraege": [halle]}]},
            "aenderungen": {"stand": "2026-12-21", "erster_stand": "2026-12-19", "aenderungen": [
                {"datum": "2026-12-20", "kuenstler": "maluma", "text": "Neu", "url": "https://x.de/"},
                {"datum": "2026-12-19", "text": "Start"}]},
            "termine": {"belege": BELEGE, "termine": [
                termin(status="vvk", datum_bis="2027-05-02", zeit="20:00", entfernung="in Berlin", geaendert="2026-12-20",
                       tickets=[{"name": "Eventim", "url": "https://www.eventim.de/x"},
                                {"name": "viagogo", "url": "https://www.viagogo.de/x", "wiederverkauf": True}],
                       verkauf=[{"start": "2027-01-05T10:00", "url": "https://x.de/"}]),
                termin(stadt="Köln", status="ger", datum_iso="", datum="2027", halle="", belege=["seo"],
                       entfernung="ca. 480 km ab Berlin", tickets=[
                           {"name": "viagogo", "url": "https://www.viagogo.de/x", "wiederverkauf": True}])]}}

    def lauf(self):
        """Schreibt die Daten samt Feed und gibt (Rückgabecode, Ausgabe) von check.py."""
        self.setze_zurueck()
        for name, inhalt in self.daten.items():
            self.schreibe(f"data/{name}.json", fmt.kanonisch(inhalt))
        try:
            feed.main()
        except (KeyError, ValueError, AttributeError):
            pass  # aus kaputten Daten wird kein Feed
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            code = check.main()
        return code, aus.getvalue()

    def test_vollstaendige_daten_ohne_jede_meldung(self):
        self.assertEqual(self.lauf(), (0, "2 Termine, 1 Künstler geprüft: 0 Fehler, 0 Warnungen.\n"))

    def test_warnung_blockiert_nicht_fehler_schon(self):
        t = self.daten["termine"]["termine"][0]
        t["land"] = "Norwegen"
        code, aus = self.lauf()
        self.assertEqual((code, aus.count("WARNUNG")), (0, 1), aus)
        t["land"] = ""
        code, aus = self.lauf()
        self.assertEqual((code, aus.count("FEHLER")), (1, 1), aus)

    def test_jede_datei_wird_geprueft(self):
        for name, aendere, text in (
                ("kuenstler", lambda d: d["kuenstler"]["maluma"].update(farbe="rot"), "#hex-Farbe"),
                ("termine", lambda d: d["termine"][0].update(belege=[]), "ohne Beleg"),
                ("portale", lambda d: d["portale"][0].update(art="kiosk"), "art unbekannt"),
                ("aenderungen", lambda d: d.update(stand=""), "stand fehlt")):
            with self.subTest(name):
                heil = copy.deepcopy(self.daten[name])
                aendere(self.daten[name])
                code, aus = self.lauf()
                self.daten[name] = heil
                self.assertEqual(code, 1)
                self.assertIn(text, aus)

    def test_kaputte_oder_leere_datei(self):
        for inhalt, text in (("[]", "muss ein Objekt sein"), ("{", "kein gültiges JSON"), ("{}", "fehlt")):
            for name in self.daten:
                with self.subTest(name=name, inhalt=inhalt):
                    self.lauf()
                    self.schreibe(f"data/{name}.json", inhalt)
                    self.setze_zurueck()
                    aus = io.StringIO()
                    with contextlib.redirect_stdout(aus):
                        self.assertEqual(check.main(), 1)
                    self.assertIn(text, aus.getvalue())


class Feed(Ordner):
    def test_eintrag(self):
        d = self.feed({"datum": "2026-12-20", "kuenstler": "maluma", "text": "Köln & <Bonn>", "url": "https://b.de/?a=1&b=2"},
                      {"datum": "2026-12-19", "text": "Ohne Beleg", "url": "javascript:x"})
        a, b = d.getElementsByTagName("item")

        def feld(item, name):
            return item.getElementsByTagName(name)[0].firstChild.data
        self.assertEqual(feld(a, "title"), "Maluma: Köln & <Bonn>")
        self.assertEqual(feld(a, "link"), "https://b.de/?a=1&b=2")
        self.assertEqual(feld(a, "pubDate"), "Sun, 20 Dec 2026 07:00:00 +0000")
        self.assertEqual(feld(b, "title"), "Ohne Beleg")
        self.assertEqual(feld(b, "link"), feed.SEITE + "#neu-h")

    def feed(self, *aenderungen, kuenstler=None):
        self.schreibe("data/kuenstler.json", json.dumps({"kuenstler": kuenstler or {"maluma": {"name": "Maluma"}}}))
        self.schreibe("data/aenderungen.json", json.dumps({"stand": "2026-12-22", "aenderungen": list(aenderungen)}))
        feed.main()
        return xml.dom.minidom.parse(os.path.join(self.root, "feed.xml"))

    def test_check_meldet_veralteten_feed(self):
        self.feed({"datum": "2026-12-20", "text": "Alt"})
        check.pruefe_feed()
        self.assertEqual(check.fehler, [])
        self.schreibe("data/aenderungen.json", json.dumps({"stand": "2026-12-22", "aenderungen": [
            {"datum": "2026-12-22", "text": "Neu"}, {"datum": "2026-12-20", "text": "Alt"}]}))
        check.pruefe_feed()
        self.assertEqual(len(check.fehler), 1)
        self.assertIn("tools/feed.py", check.fehler[0])

    def test_check_meldet_fehlenden_feed(self):
        check.pruefe_feed()
        self.assertEqual(len(check.fehler), 1)
        self.assertIn("nicht lesbar", check.fehler[0])

    def test_beschreibung_nennt_die_kuenstler_aus_den_daten(self):
        d = self.feed(kuenstler={"a": {"name": "Neue Künstlerin"}, "b": {"name": "Zweiter"}, "c": {"name": "Dritte"}})
        text = d.getElementsByTagName("description")[0].firstChild.data
        self.assertIn("von Neue Künstlerin, Zweiter und Dritte in", text)
        self.assertNotIn("Maluma", text)


class Format(unittest.TestCase):
    def test_kanonisch(self):
        self.assertEqual(fmt.kanonisch({"a": ["ü", 1]}), '{\n "a": [\n  "ü",\n  1\n ]\n}\n')

    def test_echte_dateien_im_format(self):
        self.assertEqual(fmt.abweichend(), [])


class Plan(unittest.TestCase):
    def setUp(self):
        self.KATS = [{"art": "halle", "eintraege": [
                {"name": "Tempodrom", "url": "https://t.de/", "stadt": "Berlin", "land": "Deutschland"},
                {"name": "Zénith", "url": "https://z.fr/", "stadt": "Paris", "land": "Frankreich",
                 "geprueft": "2026-12-20"}]},
            {"art": "wiederverkauf", "eintraege": [{"name": "viagogo", "url": "https://v.de/"}]}]

    def quelle(self, name, **rest):
        return {"name": name, "url": f"https://{name.lower()}.de/", **rest}

    def test_faellig_je_gruppe(self):
        tag = date(2026, 12, 30)
        A = {"maluma": {"name": "Maluma", "quellen": [
            self.quelle("Heiss", treffer=True, geprueft="2026-12-28"),
            self.quelle("Kalt", geprueft="2026-12-23"),
            self.quelle("Alt", geprueft="2026-12-22"),
            self.quelle("Kaputt", geprueft="2026-12-01", versucht="2026-12-29"),
            self.quelle("Umgeleitet", link=False)]}}
        urls = [u for _, u in plan.faellig(A, self.KATS, tag)]
        # nie geprüft zuerst; Zénith (vor 10 Tagen), Kalt (7 Tage) und Kaputt (gestern versucht) sind nicht dran
        self.assertEqual(urls, ["https://t.de/", "https://heiss.de/", "https://alt.de/"])

    def test_was_die_cli_nicht_abruft_kommt_zuerst(self):
        self.KATS[0]["eintraege"].append({"name": "Eventim", "url": "https://www.eventim.de/", "geprueft": "2026-12-10"})
        urls = [u for _, u in plan.faellig({}, self.KATS, date(2026, 12, 30))]
        self.assertEqual(urls, ["https://www.eventim.de/", "https://t.de/"])  # t.de wurde nie geprüft

    def test_wiederverkauf_nie_im_plan(self):
        self.assertNotIn("viagogo", plan.plan(date(2026, 12, 24), {}, self.KATS))

    def test_ein_lauf_bleibt_klein_und_alles_kommt_dran(self):
        """Mit den echten Daten drei Wochen durchspielen: jede Seite kommt dran, kein Lauf wird zu groß."""
        A = plan.lade("kuenstler.json")["kuenstler"]
        P = plan.lade("portale.json")["portale"]
        # Am Tag nach der letzten Prüfung beginnen: Mit festem Datum scheitert der Test, sobald danach geprüft wurde.
        # Drei Wochen, weil ein Portal erst nach zwei wieder fällig ist und dann noch warten kann
        letzte = max(e.get(f) or "" for _, e in abhaken.eintraege(A, P) for f in ("geprueft", "versucht"))
        start, gesehen = date.fromisoformat(letzte) + timedelta(days=1), set()
        alle = {u for _, u in plan.faellig(A, P, date(2030, 1, 1))}
        for n in range(42):
            tag, abend = start + timedelta(days=n // 2), bool(n % 2)
            text = plan.plan(tag, A, P, abend)
            self.assertLessEqual(text.split("## 2.")[0].count("](https://"), plan.MAX_SEITEN + 6)
            self.assertLessEqual(text.count(": `"), 60)
            offen = {u for _, u in plan.faellig(A, P, tag)[:plan.MAX_SEITEN]}
            gesehen |= offen
            for _, e in abhaken.eintraege(A, P):
                if e.get("url") in offen:
                    e["geprueft"] = tag.isoformat()
        self.assertEqual(alle - gesehen, set())

    def test_websuche_reihum_vollstaendig(self):
        x = {"name": "Chefket", "websuche": {"namen": ["Chefket"], "sprachen": ["de"], "medien": ["laut.de"]}}
        tag, gesehen = date(2026, 12, 24), set()
        for n in range(plan.RUNDEN):
            q = plan.anfragen_heute(x, 3, tag + timedelta(days=n // 2), n % 2)
            self.assertEqual([z for z, _ in q[:2]], ["Portale", "Portale"])
            gesehen |= set(q)
        self.assertEqual(gesehen, set(plan.suchanfragen(x, tag)))
        x["quellen"] = [{"treffer": True}]
        self.assertEqual(plan.anfragen_heute(x, 3, tag, False), plan.suchanfragen(x, tag))

    def test_abhaken(self):
        A = {"pritam": {"quellen": [self.quelle("Ovo", versucht="2026-12-20"), self.quelle("Weg", geprueft="2026-12-01")]},
             "rahman": {"quellen": [self.quelle("Ovo")]}}
        zeilen = ["https://ovo.de/ | Kein Termin. | pritam", "https://weg.de/ | ! Server lehnt ab (403)",
                  "https://t.de/ | Im Programm stand kein Termin.", "https://fremd.de/ | nichts", ""]
        self.assertEqual(abhaken.abhaken(zeilen, A, self.KATS, "2026-12-24"), (2, 1, ["https://fremd.de/"], []))
        ovo, weg = A["pritam"]["quellen"]
        self.assertEqual((ovo["geprueft"], ovo["ergebnis"], "versucht" in ovo), ("2026-12-24", "Kein Termin.", False))
        self.assertEqual((weg["geprueft"], weg["versucht"]), ("2026-12-01", "2026-12-24"))
        self.assertNotIn("geprueft", A["rahman"]["quellen"][0])
        self.assertEqual(self.KATS[0]["eintraege"][0]["geprueft"], "2026-12-24")

    def test_abhaken_portal_mit_gleicher_adresse(self):
        url = self.KATS[0]["eintraege"][0]["url"]
        A = {"pritam": {"quellen": [{"name": "P", "url": url}]}, "rahman": {"quellen": [{"name": "R", "url": url}]}}
        self.assertEqual(abhaken.abhaken([f"{url} | Kein Termin. | -"], A, self.KATS, "2026-12-24"), (1, 0, [], []))
        self.assertEqual(self.KATS[0]["eintraege"][0]["ergebnis"], "Kein Termin.")
        self.assertNotIn("geprueft", A["pritam"]["quellen"][0])
        self.assertNotIn("geprueft", A["rahman"]["quellen"][0])

    def test_abhaken_schreibt_bei_fehlern_nichts(self):
        A = {"pritam": {"quellen": [self.quelle("Ovo")]}, "rahman": {"quellen": [self.quelle("Ovo")]}}
        zeilen = ["https://t.de/ | Kein Termin.", "https://ovo.de/ | Kein Termin.", "https://ovo.de/", "https://ovo.de/ | x | y"]
        self.assertEqual(len(abhaken.abhaken(zeilen, A, self.KATS, "2026-12-24")[3]), 3)
        self.assertNotIn("geprueft", self.KATS[0]["eintraege"][0])

    def test_websuche_sprachen_und_vorverkauf(self):
        x = {"name": "Maluma", "websuche": {"namen": ["Maluma", "Loco x Volver"], "sprachen": ["es", "de"],
                                            "medien": ["laganzua.net"]}}
        q = dict((z, a) for z, a in plan.suchanfragen(x, date(2026, 12, 22)))
        self.assertIn("gira 2026 2027", q["Tour (es)"])
        self.assertNotIn("Tour (en)", q)
        self.assertIn('"Loco x Volver"', q["Anderer Name"])
        self.assertIn("site:laganzua.net", q["Medien"])
        self.assertIn("Uhr", q["Vorverkauf (de)"])

    def test_websuche_ohne_feld(self):
        q = [z for z, _ in plan.suchanfragen({"name": "Chefket"}, date(2027, 3, 1))]
        self.assertIn("Tour (en)", q)
        self.assertIn("Tour (de)", q)
        self.assertEqual(plan.tourjahr(date(2027, 3, 1)), "2027")

    def test_check_websuche(self):
        check.fehler.clear()
        check.pruefe_websuche("K", {"sprachen": ["fr"], "medien": ["https://x.de/a"]})
        self.assertEqual(len(check.fehler), 2)
        check.fehler.clear()
        for kaputt in (5, [{}], [5]):  # ein Fehler, kein Absturz
            check.pruefe_websuche("K", {"sprachen": kaputt})
            self.assertEqual(len(check.fehler), 1, kaputt)
            check.fehler.clear()
        check.pruefe_websuche("K", {"namen": ["A"], "sprachen": ["es"], "medien": ["laut.de"]})
        self.assertEqual(check.fehler, [])


if __name__ == "__main__":
    unittest.main()
