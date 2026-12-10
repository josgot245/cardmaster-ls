# -*- coding: utf-8 -*-
"""Tests fuer die mitgelieferte Offline-Ortsdatenbank."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


@unittest.skipUnless(spesen_lib.ORTE_DATEI.is_file(),
                     "Offline-Ortsdatenbank fehlt")
class OfflineSucheTest(unittest.TestCase):
    def test_normalisierung(self):
        self.assertEqual(spesen_lib._normalisiere_ort("Bexhövede"),
                         "bexhoevede")
        self.assertEqual(spesen_lib._normalisiere_ort("Bad  Bederkesa"),
                         "bad bederkesa")
        self.assertEqual(spesen_lib._normalisiere_ort("Straße"), "strasse")

    def test_plz_und_ort(self):
        lat, lon = spesen_lib._offline_suche("27624 Geestland")
        self.assertAlmostEqual(lat, 53.59726, places=3)
        self.assertAlmostEqual(lon, 8.8196, places=3)
        lat, lon = spesen_lib._offline_suche("Bexhövede")
        self.assertAlmostEqual(lat, 53.4851, places=3)
        self.assertAlmostEqual(lon, 8.6903, places=3)

    def test_komplette_adresse(self):
        treffer = spesen_lib._offline_suche(
            "Dorfstraße-Ost 6, 27624 Geestland")
        self.assertIsNotNone(treffer)
        self.assertAlmostEqual(treffer[0], 53.59726, places=3)

    def test_gemeinde_ohne_plz(self):
        lat, lon = spesen_lib._offline_suche("Geestland")
        self.assertAlmostEqual(lat, 53.6081, places=3)
        self.assertAlmostEqual(lon, 8.5943, places=3)

    def test_unbekannt(self):
        self.assertIsNone(spesen_lib._offline_suche("Xyzzyhausen 99999"))

    def test_rueckwaerts(self):
        self.assertEqual(spesen_lib._offline_reverse(53.0889, 8.7906),
                         "Bremen")


class HeimatortTest(unittest.TestCase):
    def setUp(self):
        self._lade = spesen_lib._lade_ortscache
        self._speichere = spesen_lib._speichere_ortscache
        spesen_lib._lade_ortscache = lambda: {}
        spesen_lib._speichere_ortscache = lambda cache: None

    def tearDown(self):
        spesen_lib._lade_ortscache = self._lade
        spesen_lib._speichere_ortscache = self._speichere

    def test_koordinaten(self):
        self.assertEqual(spesen_lib.heimatort_aufloesen("53,55; 8,58"),
                         (53.55, 8.58))

    @unittest.skipUnless(spesen_lib.ORTE_DATEI.is_file(),
                         "Offline-Ortsdatenbank fehlt")
    def test_offline_ohne_netz(self):
        # Der erste Dienst ist offline; ein Treffer kommt ohne Netz.
        lat, lon = spesen_lib.heimatort_aufloesen("Bexhövede")
        self.assertAlmostEqual(lat, 53.4851, places=3)
        self.assertAlmostEqual(lon, 8.6903, places=3)

    def test_anzeigename_adresse(self):
        self.assertEqual(
            spesen_lib.heimat_anzeigename(
                "Dorfstraße-Ost 6, 27624 Geestland"),
            "Geestland")

    def test_anzeigename_ort(self):
        self.assertEqual(spesen_lib.heimat_anzeigename("Bexhövede"),
                         "Bexhövede")


if __name__ == "__main__":
    unittest.main()
