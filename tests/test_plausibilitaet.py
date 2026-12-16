# -*- coding: utf-8 -*-
"""Tests fuer die automatische Plausibilitaetspruefung vor dem Export."""
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


def _utc(monat, tag, stunde, minute=0):
    return datetime(2026, monat, tag, stunde, minute, tzinfo=timezone.utc)


TAG = date(2026, 12, 1)


def _nutzung(reg, odo_a, odo_b, von, bis):
    return (reg, 13, odo_a, odo_b, von, bis, "FIN")


class PlausibilitaetTest(unittest.TestCase):
    def test_plausibler_tag_ohne_befund(self):
        info = {
            "aktivitaet": [{"tag": TAG, "km": 100, "wechsel": []}],
            "fahrzeugnutzungen": [_nutzung(
                "HB LS701", 1000, 1100, _utc(12, 1, 5), _utc(12, 1, 16))],
        }
        zeilen = [{
            "tag": TAG, "beginn": "06:00", "ende": "17:00",
            "dauer": "11:00", "km": 100, "fahrzeug": "HB LS701",
        }]
        self.assertEqual(spesen_lib.pruefe_plausibilitaet(info, zeilen), [])

    def test_km_abweichung(self):
        info = {
            "aktivitaet": [{"tag": TAG, "km": 120, "wechsel": []}],
            "fahrzeugnutzungen": [_nutzung(
                "HB LS701", 1000, 1100, _utc(12, 1, 5), _utc(12, 1, 16))],
        }
        befunde = spesen_lib.pruefe_plausibilitaet(info, [])
        self.assertEqual(len(befunde), 1)
        self.assertEqual(befunde[0]["code"], "km_abweichung")
        self.assertEqual(befunde[0]["stufe"], "warnung")
        self.assertEqual(befunde[0]["tag"], TAG)
        self.assertIn("120 km", befunde[0]["text"])
        self.assertIn("100 km", befunde[0]["text"])

    def test_dauer_weicht_von_beginn_und_ende_ab(self):
        info = {"aktivitaet": [], "fahrzeugnutzungen": []}
        zeilen = [{
            "tag": TAG, "beginn": "06:00", "ende": "17:00",
            "dauer": "10:00", "km": 0, "fahrzeug": "",
        }]
        befunde = spesen_lib.pruefe_plausibilitaet(info, zeilen)
        self.assertEqual([b["code"] for b in befunde], ["dauer_abweichung"])
        self.assertIn("11:00", befunde[0]["text"])
        self.assertIn("10:00", befunde[0]["text"])

    def test_dauer_ueber_mitternacht_und_zeitumstellung(self):
        info = {"aktivitaet": [], "fahrzeugnutzungen": []}
        # 24.10.2026 22:00 Sommerzeit (20:00 UTC) bis 25.10. 06:00 Winterzeit
        # (05:00 UTC) sind echte 9:00 Stunden.
        zeilen = [{
            "tag": date(2026, 10, 24), "beginn": "22:00", "ende": "06:00",
            "dauer": "9:00", "km": 0, "fahrzeug": "",
        }]
        self.assertEqual(spesen_lib.pruefe_plausibilitaet(info, zeilen), [])
        zeilen[0]["dauer"] = "8:00"
        befunde = spesen_lib.pruefe_plausibilitaet(info, zeilen)
        self.assertEqual(befunde[0]["code"], "dauer_abweichung")
        self.assertIn("9:00", befunde[0]["text"])

    def test_dauer_mit_exakten_utc_zeiten(self):
        info = {"aktivitaet": [], "fahrzeugnutzungen": []}
        zeilen = [{
            "tag": date(2026, 10, 25), "beginn": "02:30", "ende": "03:30",
            "dauer": "2:00", "km": 0, "fahrzeug": "",
            "start_utc": _utc(10, 25, 0, 30),
            "end_utc": _utc(10, 25, 2, 30),
        }]
        self.assertEqual(spesen_lib.pruefe_plausibilitaet(info, zeilen), [])

    def test_odometer_rueckwaerts_springt_und_ueberlappt(self):
        info = {
            "aktivitaet": [],
            "fahrzeugnutzungen": [
                _nutzung("HB LS701", 2000, 1900,
                         _utc(12, 1, 5), _utc(12, 1, 8)),
                _nutzung("HB LS701", 1850, 1950,
                         _utc(12, 1, 7), _utc(12, 1, 9)),
                _nutzung("HB LS701", 1940, 2000,
                         _utc(12, 1, 10), _utc(12, 1, 12)),
            ],
        }
        codes = [b["code"] for b in
                 spesen_lib.pruefe_plausibilitaet(info, [])]
        self.assertIn("odometer_rueckwaerts", codes)
        self.assertIn("nutzung_ueberlappung", codes)
        self.assertIn("odometer_sprung", codes)

    def test_nutzungszeitraum_verkehrt(self):
        info = {
            "aktivitaet": [],
            "fahrzeugnutzungen": [
                _nutzung("HB LS701", 1000, 1100,
                         _utc(12, 1, 16), _utc(12, 1, 5)),
            ],
        }
        codes = [b["code"] for b in
                 spesen_lib.pruefe_plausibilitaet(info, [])]
        self.assertIn("nutzungszeitraum", codes)

    def test_mehrere_fahrzeuge_als_hinweis(self):
        info = {
            "aktivitaet": [{"tag": TAG, "km": 185, "wechsel": []}],
            "fahrzeugnutzungen": [
                _nutzung("HB LS701", 100, 110, _utc(12, 1, 5),
                         _utc(12, 1, 6)),
                _nutzung("HB LS493", 200, 375, _utc(12, 1, 6),
                         _utc(12, 1, 16)),
            ],
        }
        befunde = spesen_lib.pruefe_plausibilitaet(info, [])
        self.assertEqual([b["code"] for b in befunde], ["mehrfahrzeug"])
        self.assertEqual(befunde[0]["stufe"], "hinweis")
        self.assertIn("HB LS493/HB LS701", befunde[0]["text"])

    def test_keine_fahrzeugnutzungen_bei_km(self):
        info = {
            "aktivitaet": [{"tag": TAG, "km": 50, "wechsel": []}],
            "fahrzeugnutzungen": [],
        }
        befunde = spesen_lib.pruefe_plausibilitaet(info, [])
        self.assertEqual([b["code"] for b in befunde],
                         ["keine_fahrzeugnutzungen"])

    def test_ungueltige_angaben_und_negativer_km(self):
        info = {"aktivitaet": [], "fahrzeugnutzungen": []}
        zeilen = [{
            "tag": TAG, "beginn": "25:99", "ende": "17:00",
            "dauer": "x", "km": -5, "fahrzeug": "",
        }]
        codes = {b["code"] for b in spesen_lib.pruefe_plausibilitaet(info, zeilen)}
        self.assertIn("zeitangabe", codes)
        self.assertIn("km_negativ", codes)

    def test_mehrtagesnutzung_wird_nicht_falsch_abgeglichen(self):
        info = {
            "aktivitaet": [
                {"tag": date(2026, 12, 1), "km": 100, "wechsel": []},
                {"tag": date(2026, 12, 2), "km": 200, "wechsel": []},
            ],
            "fahrzeugnutzungen": [
                _nutzung("HB LS701", 1000, 1300,
                         _utc(12, 1, 5), _utc(12, 2, 16)),
            ],
        }
        befunde = spesen_lib.pruefe_plausibilitaet(info, [])
        self.assertNotIn("km_abweichung", [b["code"] for b in befunde])
        self.assertIn("mehrtagesnutzung", [b["code"] for b in befunde])

    def test_textausgabe(self):
        text = spesen_lib.plausibilitaet_text([
            {"stufe": "warnung", "code": "x", "tag": TAG,
             "text": "Etwas stimmt nicht."},
            {"stufe": "hinweis", "code": "y", "tag": None,
             "text": "Nur ein Hinweis."},
        ])
        self.assertIn("Warnung 01.12.2026: Etwas stimmt nicht.", text)
        self.assertIn("Hinweis: Nur ein Hinweis.", text)


if __name__ == "__main__":
    unittest.main()
