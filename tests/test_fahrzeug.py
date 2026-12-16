# -*- coding: utf-8 -*-
"""Tests fuer Fahrzeugzuordnung und km bei mehreren Lkw an einem Tag."""
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


def _zeit(h, m, s=0):
    return datetime(2026, 12, 1, h, m, s, tzinfo=timezone.utc)


class MehrereFahrzeugeTest(unittest.TestCase):
    def test_zusammengefasste_tour_summiert_km_und_kennzeichen(self):
        tour = {
            "start": _zeit(5, 24, 23),
            "end": _zeit(16, 23, 26),
            "km0": 303587,
            "km1": 303645,
        }
        fahrzeuge = [
            ("HB LS701", 13, 303587, 303597,
             _zeit(5, 24, 23), _zeit(5, 50, 49), "FIN1"),
            ("HB LS493", 13, 291240, 291467,
             _zeit(5, 52, 38), _zeit(14, 42, 4), "FIN2"),
            ("HB LS701", 13, 303597, 303645,
             _zeit(15, 21, 19), _zeit(16, 23, 26), "FIN1"),
        ]
        fahrzeug, km = spesen_lib._tour_fahrzeugdaten(tour, fahrzeuge)
        self.assertEqual(fahrzeug, "HB LS493/HB LS701")
        self.assertEqual(km, 285)

    def test_einzelnes_fahrzeug(self):
        tour = {
            "start": _zeit(5, 24, 23),
            "end": _zeit(5, 50, 49),
            "km0": 303587,
            "km1": 303597,
        }
        fahrzeuge = [
            ("HB LS701", 13, 303587, 303597,
             _zeit(5, 24, 23), _zeit(5, 50, 49), "FIN1"),
        ]
        self.assertEqual(spesen_lib._tour_fahrzeugdaten(tour, fahrzeuge),
                         ("HB LS701", 10))

    def test_tageskennzeichen_enthaelt_beide_lkw(self):
        tour = {
            "start": _zeit(5, 24, 23),
            "end": _zeit(16, 23, 26),
            "fahrzeug": "HB LS493/HB LS701",
        }
        self.assertEqual(
            spesen_lib._fahrzeug_fuer_tag(date(2026, 12, 1), [tour]),
            "HB LS493/HB LS701")

    def test_tageskennzeichen_aus_mehreren_touren(self):
        touren = [
            {"start": _zeit(5, 24), "end": _zeit(5, 50),
             "fahrzeug": "HB LS701"},
            {"start": _zeit(5, 52), "end": _zeit(14, 42),
             "fahrzeug": "HB LS493"},
        ]
        self.assertEqual(
            spesen_lib._fahrzeug_fuer_tag(date(2026, 12, 1), touren),
            "HB LS493/HB LS701")


if __name__ == "__main__":
    unittest.main()
