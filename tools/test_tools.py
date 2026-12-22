#!/usr/bin/env python3
"""Tests für tools/check.py, tools/fmt.py und tools/plan.py.

Aufruf im Repo-Ordner: python3 -m unittest discover -s tools -p "test_*.py"
Nur Standardbibliothek. Jeder Test baut sich kleine Daten selbst, die echten Dateien bleiben unberührt.
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402
import fmt  # noqa: E402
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
        f, _ = self.termine(termin(belege=[]))
        self.assertTrue(any("ohne Beleg" in x for x in f))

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
        self.assertTrue(any("datum_iso" in x for x in f))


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

    def test_falsches_pruefdatum(self):
        f, _ = self.portale({"kategorie": "X", "art": "club", "eintraege": [
            {"name": "Y", "url": "https://y.de/", "geprueft": "20.12.2026", "ergebnis": "ok"}]})
        self.assertTrue(any("geprueft" in x for x in f))


class Format(unittest.TestCase):
    def test_kanonisch(self):
        self.assertEqual(fmt.kanonisch({"a": ["ü", 1]}), '{\n "a": [\n  "ü",\n  1\n ]\n}\n')

    def test_echte_dateien_im_format(self):
        self.assertEqual(fmt.abweichend(), [])


class Plan(unittest.TestCase):
    KATS = [{"art": "halle", "eintraege": [
                {"name": "Tempodrom", "url": "https://t.de/", "stadt": "Berlin", "land": "Deutschland"},
                {"name": "Zénith", "url": "https://z.fr/", "stadt": "Paris", "land": "Frankreich",
                 "geprueft": "2026-12-20"}]},
            {"art": "wiederverkauf", "eintraege": [{"name": "viagogo", "url": "https://v.de/"}]}]

    def test_faellig(self):
        tag = date(2026, 12, 30)
        self.assertTrue(plan.faellig({}, tag))
        self.assertTrue(plan.faellig({"geprueft": "2026-12-20"}, tag))
        self.assertFalse(plan.faellig({"geprueft": "2026-12-25"}, tag))

    def test_hallen_nach_land(self):
        self.assertEqual(plan.art_key(self.KATS[0], self.KATS[0]["eintraege"][0]), "halle:de")
        self.assertEqual(plan.art_key(self.KATS[0], self.KATS[0]["eintraege"][1]), "halle:ausland")

    def test_donnerstag_deutsche_hallen(self):
        text = plan.plan(date(2026, 12, 24), {}, self.KATS)  # Donnerstag
        wechsel = text.split("## Heute im Wechsel")[1].split("## Überfällig")[0]
        self.assertIn("Tempodrom", wechsel)
        self.assertNotIn("Zénith", wechsel)

    def test_wiederverkauf_nie_ueberfaellig(self):
        self.assertNotIn("viagogo", plan.plan(date(2026, 12, 24), {}, self.KATS))

    def test_jeder_tag_hat_rotation(self):
        self.assertEqual(sorted(plan.ROTATION), list(range(7)))
        arten = set().union(*plan.ROTATION.values())
        self.assertTrue({a.split(":")[0] for a in arten} <= check.ARTEN)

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
