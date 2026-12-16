# -*- coding: utf-8 -*-
"""Tests fuer Tagesdetail und Tagesnachweis bei Fahrzeugwechsel."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import spesen_lib
import ddd_fixtures


class TagesdetailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ordner = Path(self._tmp.name)
        self.pfad = ddd_fixtures.fahrzeugwechsel_tag(
            str(self.ordner / "wechsel.DDD"))
        self.info = spesen_lib.lade_ddd(self.pfad)

    def tearDown(self):
        self._tmp.cleanup()

    def test_abschnitte_am_wechseltag(self):
        abschnitte = spesen_lib.fahrzeug_abschnitte(
            date(2026, 12, 1), self.info["fahrzeugnutzungen"])
        self.assertEqual(len(abschnitte), 3)
        daten = [(a["beginn"], a["ende"], a["fahrzeug"], a["km"])
                 for a in abschnitte]
        self.assertEqual(daten, [
            ("06:24", "06:50", "HB LS701", 10),
            ("06:52", "15:42", "HB LS493", 227),
            ("16:21", "17:23", "HB LS701", 48),
        ])
        self.assertEqual([a["dauer"] for a in abschnitte],
                         ["0:26", "8:49", "1:02"])
        self.assertTrue(all(a["ganzer_zeitraum"] for a in abschnitte))
        self.assertTrue(all("fin" in a for a in abschnitte))

    def test_tages_detail_und_nachweis(self):
        tag = date(2026, 12, 1)
        zeile = {
            "tag": tag, "beginn": "06:10", "ende": "17:23",
            "dauer": "11:13", "km": 285, "fahrzeug": "HB LS493/HB LS701",
            "nur_weg": True, "heimat_ort": "Geestland",
        }
        detail = spesen_lib.tages_detail(
            self.info, tag, zeile=zeile)
        self.assertTrue(detail["mehrere_fahrzeuge"])
        self.assertEqual(detail["km"], 285)
        self.assertEqual(len(detail["abschnitte"]), 3)
        text = spesen_lib.tagesnachweis_text(
            self.info, tag, zeile=zeile)
        self.assertIn("Tagesnachweis 01.12.2026", text)
        self.assertIn("06:10 – 17:23", text)
        self.assertIn("HB LS701", text)
        self.assertIn("HB LS493", text)
        self.assertIn("227 km", text)
        self.assertIn("Summe der Abschnitte: 285 km", text)
        self.assertIn("mehrere Fahrzeuge", text)

    def test_tag_ohne_fahrzeuge(self):
        tag = date(2026, 12, 2)
        detail = spesen_lib.tages_detail(self.info, tag,
                                         zeile={"tag": tag, "km": 0})
        self.assertEqual(detail["abschnitte"], [])
        text = spesen_lib.tagesnachweis_text(
            self.info, tag, zeile={"tag": tag, "km": 0})
        self.assertIn("keine Fahrzeugnutzungen", text)


if __name__ == "__main__":
    unittest.main()
