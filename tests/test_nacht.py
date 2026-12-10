# -*- coding: utf-8 -*-
"""Tests fuer die Nacht-Erkennung im Nahverkehr."""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


def positionen_zu_hause(tage=8):
    """Abends und morgens steht der Lkw am selben Ort (53.54, 8.88)."""
    return [
        {"zeit": datetime(2026, 11, tag, stunde),
         "lat": 53.54, "lon": 8.88, "quelle": "0506"}
        for tag in range(1, tage + 1) for stunde in (22, 6)
    ]


class NachtBasisTest(unittest.TestCase):
    def test_haeufigster_nachtstandort(self):
        positionen = positionen_zu_hause()
        positionen.append({"zeit": datetime(2026, 11, 5, 23),
                           "lat": 52.49, "lon": 8.07, "quelle": "0524"})
        self.assertEqual(spesen_lib._nacht_basis_position(positionen),
                         (53.54, 8.88))

    def test_zu_wenig_daten(self):
        positionen = [{"zeit": datetime(2026, 11, 5, 23),
                       "lat": 53.54, "lon": 8.88, "quelle": "0506"}]
        self.assertIsNone(spesen_lib._nacht_basis_position(positionen))

    def test_falscher_heimatort_trotzdem_zuhause(self):
        positionen = positionen_zu_hause()
        nacht_basis = spesen_lib._nacht_basis_position(positionen)
        befund = {}
        zuhause = spesen_lib._nacht_zuhause(
            datetime(2026, 11, 5, 17), datetime(2026, 11, 6, 6),
            positionen, (54.5, 9.5), 8.0,
            basis=(53.54, 8.88), nacht_basis=nacht_basis, befund=befund)
        self.assertTrue(zuhause)
        self.assertEqual(befund["art"], "Betriebshof")
        self.assertGreater(befund["km"], 100)   # Abstand zur falschen Adresse

    def test_echte_nacht_im_lkw(self):
        positionen = [{"zeit": datetime(2026, 11, 6, 2),
                       "lat": 52.49, "lon": 8.07, "quelle": "0524"}]
        zuhause = spesen_lib._nacht_zuhause(
            datetime(2026, 11, 5, 17), datetime(2026, 11, 6, 6),
            positionen, (53.54, 8.88), 8.0,
            basis=(53.54, 8.88), nacht_basis=(53.54, 8.88))
        self.assertFalse(zuhause)

    def test_ohne_heimatort_keine_aussage(self):
        self.assertIsNone(spesen_lib._nacht_zuhause(
            datetime(2026, 11, 5, 17), datetime(2026, 11, 6, 6),
            positionen_zu_hause(), None, 8.0))


if __name__ == "__main__":
    unittest.main()
