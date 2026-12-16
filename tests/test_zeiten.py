# -*- coding: utf-8 -*-
"""Tests fuer die Umrechnung der Aktivitaetszeiten (EF 0504, UTC) in Ortszeit."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


class AktivitaetsZeitenTest(unittest.TestCase):
    def test_winterzeit(self):
        # November: Mitteleuropaeische Zeit = UTC+1
        self.assertEqual(spesen_lib._lokal_versatz_minuten(date(2026, 11, 16)),
                         60)

    def test_sommerzeit(self):
        # Oktober vor der Zeitumstellung: UTC+2
        self.assertEqual(spesen_lib._lokal_versatz_minuten(date(2026, 10, 21)),
                         120)

    def test_umstellung(self):
        # Letzter Sonntag im Oktober 2026: 25.10.2026
        self.assertEqual(spesen_lib._lokal_versatz_minuten(date(2026, 10, 24)),
                         120)
        self.assertEqual(spesen_lib._lokal_versatz_minuten(date(2026, 10, 26)),
                         60)


if __name__ == "__main__":
    unittest.main()
