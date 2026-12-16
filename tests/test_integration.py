# -*- coding: utf-8 -*-
"""Integrationstests: .ddd einlesen, Tageszeilen, PDF und Korrekturblatt."""
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pypdf import PdfReader

import spesen_lib
import ddd_fixtures

PROJEKT = Path(__file__).resolve().parents[1]
SAMPLE = PROJEKT / "sampledata" / (
    "C_20200312_1009_T_Fahrer 007_DFCoTest007000.DDD")


class IntegrationsBasis(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ordner = Path(self._tmp.name)
        self._alt = {}
        for name, ziel in (
                ("DATA_DIR", self.ordner),
                ("STATE_DATEI", self.ordner / "spesen_state.json"),
                ("EINSTELLUNGEN_DATEI", self.ordner / "einstellungen.json"),
                ("ORTSCACHE_DATEI", self.ordner / "ortscache.json"),
                ("LOG_DATEI", self.ordner / "cardmaster.log")):
            self._alt[name] = getattr(spesen_lib, name)
            setattr(spesen_lib, name, ziel)

    def tearDown(self):
        for name, wert in self._alt.items():
            setattr(spesen_lib, name, wert)
        self._tmp.cleanup()


class SampleDateiTest(IntegrationsBasis):
    @unittest.skipUnless(SAMPLE.is_file(), "Beispieldatei fehlt")
    def test_beispieldatei_vollstaendig_einlesen(self):
        info = spesen_lib.lade_ddd(SAMPLE)
        self.assertEqual(info["kartennummer"], "DFCoTest00700000")
        self.assertEqual(info["name"], "Test Fahrer 007")
        self.assertTrue(info["gen2"])
        self.assertEqual(info["fahrzeuge"], ["R CO 660"])
        self.assertEqual(len(info["touren"]), 7)
        self.assertEqual(len(info["aktivitaet"]), 157)
        self.assertEqual(len(info["fahrzeugnutzungen"]), 24)
        erste = info["touren"][0]
        self.assertEqual(erste["tag"], date(2019, 9, 26))
        self.assertEqual(erste["beginn"], "17:22")
        self.assertEqual(erste["ende"], "10:58")
        self.assertEqual(erste["km"], 157)
        self.assertEqual(erste["fahrzeug"], "R CO 660")


class TageszeilenTest(IntegrationsBasis):
    def test_normaler_tag(self):
        pfad = ddd_fixtures.normaler_tag(str(self.ordner / "normal.DDD"))
        info = spesen_lib.lade_ddd(pfad)
        zeilen = spesen_lib.fernverkehr_zeilen(
            info, None, log=lambda t: None, heimat_text="Geestland")
        self.assertEqual(len(zeilen), 1)
        z = zeilen[0]
        self.assertEqual(z["tag"], date(2026, 12, 2))
        self.assertEqual((z["beginn"], z["ende"]), ("05:45", "15:15"))
        self.assertEqual(z["dauer"], "9:30")
        self.assertEqual(z["km"], 412)
        self.assertEqual(z["fahrzeug"], "HB LS701")
        self.assertEqual(z["heimat_ort"], "Geestland")
        self.assertEqual(spesen_lib.pruefe_plausibilitaet(info, zeilen), [])

    def test_fahrzeugwechsel_tag(self):
        pfad = ddd_fixtures.fahrzeugwechsel_tag(
            str(self.ordner / "wechsel.DDD"))
        info = spesen_lib.lade_ddd(pfad)
        zeilen = spesen_lib.fernverkehr_zeilen(
            info, None, log=lambda t: None, heimat_text="Geestland")
        self.assertEqual(len(zeilen), 1)
        z = zeilen[0]
        self.assertEqual(z["tag"], date(2026, 12, 1))
        self.assertEqual((z["beginn"], z["ende"]), ("06:10", "17:23"))
        self.assertEqual(z["dauer"], "11:13")
        self.assertEqual(z["km"], 285)
        self.assertEqual(z["fahrzeug"], "HB LS493/HB LS701")
        befunde = spesen_lib.pruefe_plausibilitaet(info, zeilen)
        self.assertEqual([b["code"] for b in befunde], ["mehrfahrzeug"])

    def test_zeitumstellung_nachts (self):
        for baue, tag, beginn, ende in (
                (ddd_fixtures.sommerzeit_nacht, date(2026, 10, 25),
                 "02:30", "03:30"),
                (ddd_fixtures.winterzeit_nacht, date(2026, 3, 29),
                 "01:30", "04:30")):
            pfad = baue(str(self.ordner / ("dst_%s.DDD" % tag.isoformat())))
            info = spesen_lib.lade_ddd(pfad)
            zeilen = spesen_lib.fernverkehr_zeilen(
                info, None, log=lambda t: None, heimat_text="Geestland")
            self.assertEqual(len(zeilen), 1)
            z = zeilen[0]
            self.assertEqual(z["tag"], tag)
            self.assertEqual((z["beginn"], z["ende"]), (beginn, ende))
            self.assertEqual(z["dauer"], "2:00")


class PdfUndKorrekturTest(IntegrationsBasis):
    def _export(self, pfad, heimat="27624 Geestland", zeitraum=None,
                korrektur=False):
        info = spesen_lib.lade_ddd(pfad)
        von, bis = spesen_lib.abrechnungsperiode(date(2026, 12, 1))
        return info, spesen_lib.erstelle_spesenzettel(
            info, "Test Fahrer", "11", "00753", log=lambda t: None,
            heimat=heimat, zeitraum=zeitraum or (von, bis),
            korrektur=korrektur)

    def test_pdf_enthaelt_tageswerte_und_details(self):
        pfad = ddd_fixtures.fahrzeugwechsel_tag(
            str(self.ordner / "wechsel.DDD"))
        info, dateien = self._export(pfad)
        self.assertEqual(len(dateien), 1)
        pdf = dateien[0]
        self.assertTrue(pdf.is_file())
        self.assertEqual(
            pdf.name,
            "Reisekostenabrechnung_Fahrer_2026-11-16_bis_2026-12-15.pdf")
        text = PdfReader(str(pdf)).pages[0].extract_text()
        for erwartet in ("00753", "16.11.2026", "15.12.2026",
                         "Test Fahrer", "11", "01.12.", "06:10", "17:23",
                         "Dienstfahrt (D)", "11:13",
                         "Geestland, Fzg. HB LS493/HB LS701, 285 km"):
            self.assertIn(erwartet, text)
        ks = spesen_lib.load_state()["karten"][info["kartennummer"]]
        self.assertEqual(ks["letzte_zeile"], "2026-12-01")
        self.assertEqual(len(ks["blaetter"]), 1)
        blatt = ks["blaetter"][0]
        self.assertEqual(blatt["details"][0]["beginn"], "06:10")
        self.assertEqual(blatt["details"][0]["km"], 285)

    def test_pdf_rueckfall_ohne_gespeicherte_details(self):
        pfad = ddd_fixtures.normaler_tag(str(self.ordner / "normal.DDD"))
        info, dateien = self._export(pfad)
        st = spesen_lib.load_state()
        ks = st["karten"][info["kartennummer"]]
        ks["blaetter"][0].pop("details")
        spesen_lib.save_state(st)
        von, bis = spesen_lib.abrechnungsperiode(date(2026, 12, 2))
        alt = spesen_lib.blatt_details(ks, von, bis)
        self.assertIsNotNone(alt)
        self.assertEqual(alt["quelle"], "PDF gelesen")
        det = alt["details"][0]
        self.assertEqual(det["tag"], "2026-12-02")
        self.assertEqual(det["beginn"], "05:45")
        self.assertEqual(det["ende"], "15:15")
        self.assertEqual(det["dauer"], "9:30")
        self.assertEqual(det["km"], 412)
        self.assertEqual(det["fahrzeug"], "HB LS701")

    def test_korrekturblatt_laesst_altes_pdf_und_stand_unveraendert(self):
        pfad = ddd_fixtures.normaler_tag(str(self.ordner / "normal.DDD"))
        info, dateien = self._export(pfad)
        alt_pdf = dateien[0]
        alt_inhalt = alt_pdf.read_bytes()
        von, bis = spesen_lib.abrechnungsperiode(date(2026, 12, 2))

        # Geaenderte Karte: 03.12.2026 statt 02.12.2026, 380 km, 06:00-15:00.
        neu_pfad = self.ordner / "normal_neu.DDD"
        beginn = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
        ende = datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)
        ddd_fixtures.schreibe_ddd(
            str(neu_pfad),
            tage=[(date(2026, 12, 3), 380,
                   [(0, 0), (300, 3), (840, 0)])],
            nutzungen=[("HB LS701", 304057, 304437, beginn, ende)],
            orts_eintraege=[(beginn, 0, 13, 304057),
                            (ende, 1, 13, 304437)])

        info_neu = spesen_lib.lade_ddd(neu_pfad)
        zeilen_neu = spesen_lib.fernverkehr_zeilen(
            info_neu, None, log=lambda t: None, heimat_text="Geestland")
        zeilen_neu = [z for z in zeilen_neu
                      if spesen_lib.abrechnungsperiode(z["tag"]) == (von, bis)]
        st = spesen_lib.load_state()
        ks = st["karten"][info["kartennummer"]]
        alt = spesen_lib.blatt_details(ks, von, bis)
        vergleich = spesen_lib.vergleiche_blatt(
            alt["details"], spesen_lib._blatt_details(zeilen_neu))
        self.assertEqual(vergleich["geaendert"], 0)
        self.assertEqual(vergleich["neu"], 1)
        self.assertEqual(vergleich["entfernt"], 1)
        self.assertEqual(vergleich["km_alt"], 412)
        self.assertEqual(vergleich["km_neu"], 380)
        geaendert = {e["tag"]: e for e in vergleich["eintraege"]}
        self.assertIn("2026-12-02", geaendert)
        self.assertEqual(geaendert["2026-12-02"]["art"], "entfernt")
        self.assertIn("2026-12-03", geaendert)
        self.assertEqual(geaendert["2026-12-03"]["art"], "neu")

        kdateien = spesen_lib.erstelle_spesenzettel(
            info_neu, "Test Fahrer", "11", "00753", log=lambda t: None,
            heimat="27624 Geestland", zeitraum=(von, bis), korrektur=True)
        self.assertEqual(len(kdateien), 1)
        kpdf = kdateien[0]
        self.assertIn("_Korrektur.pdf", kpdf.name)
        self.assertNotEqual(kpdf, alt_pdf)
        self.assertEqual(alt_pdf.read_bytes(), alt_inhalt)
        self.assertTrue(alt_pdf.is_file())
        ktext = PdfReader(str(kpdf)).pages[0].extract_text()
        self.assertIn("KORREKTURBLATT", ktext)
        self.assertIn("03.12.", ktext)
        self.assertIn("06:00", ktext)

        st_neu = spesen_lib.load_state()
        ks_neu = st_neu["karten"][info["kartennummer"]]
        self.assertEqual(ks_neu["letzte_zeile"], "2026-12-02")
        self.assertEqual(len(ks_neu["blaetter"]), 2)
        self.assertTrue(ks_neu["blaetter"][-1].get("korrektur"))

        # Zweites Korrekturblatt ueberschreibt das erste nicht.
        kdateien2 = spesen_lib.erstelle_spesenzettel(
            info_neu, "Test Fahrer", "11", "00753", log=lambda t: None,
            heimat="27624 Geestland", zeitraum=(von, bis), korrektur=True)
        self.assertIn("_Korrektur_2.pdf", kdateien2[0].name)
        self.assertTrue(kpdf.is_file())

    def test_korrektur_braucht_zeitraum(self):
        pfad = ddd_fixtures.normaler_tag(str(self.ordner / "normal.DDD"))
        info = spesen_lib.lade_ddd(pfad)
        with self.assertRaises(ValueError):
            spesen_lib.erstelle_spesenzettel(
                info, "Test Fahrer", "11", "00753", log=lambda t: None,
                heimat="27624 Geestland", korrektur=True)

    def test_vergleich_erkennt_geaenderte_zeiten_und_km(self):
        alt = [{"tag": "2026-12-01", "beginn": "05:42", "ende": "00:00",
                "dauer": "18:18", "km": 285, "fahrzeug": "HB LS701",
                "weg": "Geestland, Fzg. HB LS701, 285 km"}]
        neu = [{"tag": "2026-12-01", "beginn": "06:10", "ende": "17:23",
                "dauer": "11:13", "km": 285,
                "fahrzeug": "HB LS493/HB LS701",
                "weg": "Geestland, Fzg. HB LS493/HB LS701, 285 km"}]
        vergleich = spesen_lib.vergleiche_blatt(alt, neu)
        self.assertEqual(vergleich["geaendert"], 1)
        e = vergleich["eintraege"][0]
        self.assertEqual(e["art"], "geaendert")
        for feld in ("beginn", "ende", "dauer", "fahrzeug"):
            self.assertIn(feld, e["felder"])
        self.assertNotIn("km", e["felder"])
        self.assertNotIn("weg", e["felder"])
        self.assertEqual(vergleich["km_alt"], vergleich["km_neu"])


if __name__ == "__main__":
    unittest.main()
