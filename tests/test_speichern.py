# -*- coding: utf-8 -*-
"""Tests fuer atomares Speichern, .bak-Sicherung und Rueckfall."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


class AtomarSpeichernTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ordner = Path(self._tmp.name)
        self._alt = {}
        for name in ("STATE_DATEI", "EINSTELLUNGEN_DATEI", "ORTSCACHE_DATEI"):
            self._alt[name] = getattr(spesen_lib, name)
            setattr(spesen_lib, name, self.ordner / (
                name.lower().replace("_datei", "") + ".json"))

    def tearDown(self):
        for name, wert in self._alt.items():
            setattr(spesen_lib, name, wert)
        self._tmp.cleanup()

    def test_atomar_schreiben_ohne_tmp_rest(self):
        pfad = self.ordner / "daten.json"
        spesen_lib._atomar_schreiben(pfad, '{"a": 1}')
        self.assertEqual(json.loads(pfad.read_text(encoding="utf-8")),
                         {"a": 1})
        self.assertFalse(pfad.with_name(pfad.name + ".tmp").exists())
        self.assertFalse(pfad.with_name(pfad.name + ".bak").exists())

    def test_bak_enthaelt_vorherige_fassung(self):
        pfad = self.ordner / "daten.json"
        spesen_lib._atomar_schreiben(pfad, '{"a": 1}')
        spesen_lib._atomar_schreiben(pfad, '{"a": 2}')
        bak = pfad.with_name(pfad.name + ".bak")
        self.assertTrue(bak.is_file())
        self.assertEqual(json.loads(bak.read_text(encoding="utf-8")),
                         {"a": 1})
        self.assertEqual(json.loads(pfad.read_text(encoding="utf-8")),
                         {"a": 2})

    def test_defekte_primaerdatei_ueberschreibt_gute_bak_nicht(self):
        pfad = self.ordner / "daten.json"
        spesen_lib._atomar_schreiben(pfad, '{"a": 1}')
        spesen_lib._atomar_schreiben(pfad, '{"a": 2}')
        # Primaerdatei wird beschaedigt; die .bak ist noch heil.
        pfad.write_text('{"a": ', encoding="utf-8")
        spesen_lib._atomar_schreiben(pfad, '{"a": 3}')
        bak = pfad.with_name(pfad.name + ".bak")
        self.assertEqual(json.loads(bak.read_text(encoding="utf-8")),
                         {"a": 1})
        self.assertEqual(json.loads(pfad.read_text(encoding="utf-8")),
                         {"a": 3})

    def test_json_laden_nutzt_bak_bei_defekt(self):
        pfad = self.ordner / "daten.json"
        spesen_lib._atomar_schreiben(pfad, '{"a": 1}')
        spesen_lib._atomar_schreiben(pfad, '{"a": 2}')
        pfad.write_text("kein json", encoding="utf-8")
        self.assertEqual(spesen_lib._json_laden(pfad), {"a": 1})

    def test_json_laden_ohne_dateien(self):
        self.assertEqual(
            spesen_lib._json_laden(self.ordner / "fehlt.json"), {})

    def test_abrechnungsstand_roundtrip_und_rueckfall(self):
        st = {"karten": {"K1": {"letzte_zeile": "2026-12-15"}}}
        spesen_lib.save_state(st)
        self.assertEqual(spesen_lib.load_state(), st)
        st2 = {"karten": {"K1": {"letzte_zeile": "2026-12-31"}}}
        spesen_lib.save_state(st2)
        self.assertEqual(spesen_lib.load_state(), st2)
        spesen_lib.STATE_DATEI.write_text("{kaputt", encoding="utf-8")
        self.assertEqual(spesen_lib.load_state(), st)

    def test_einstellungen_roundtrip_und_rueckfall(self):
        spesen_lib.speichere_einstellungen({"pdf_ordner": "C:/Test"})
        self.assertEqual(spesen_lib.lade_einstellungen(),
                         {"pdf_ordner": "C:/Test"})
        spesen_lib.speichere_einstellungen({"pdf_ordner": "C:/Neu"})
        self.assertEqual(spesen_lib.lade_einstellungen(),
                         {"pdf_ordner": "C:/Neu"})
        spesen_lib.EINSTELLUNGEN_DATEI.write_text("[]", encoding="utf-8")
        self.assertEqual(spesen_lib.lade_einstellungen(),
                         {"pdf_ordner": "C:/Test"})

    def test_ortscache_roundtrip_und_rueckfall(self):
        spesen_lib._speichere_ortscache({"53.000,8.000": "Bremen"})
        self.assertEqual(spesen_lib._lade_ortscache(),
                         {"53.000,8.000": "Bremen"})
        spesen_lib._speichere_ortscache({"53.000,8.000": "Hamburg"})
        spesen_lib.ORTSCACHE_DATEI.write_text("???", encoding="utf-8")
        self.assertEqual(spesen_lib._lade_ortscache(),
                         {"53.000,8.000": "Bremen"})

    def test_formular_kalibrierung(self):
        self.assertEqual(spesen_lib.formular_offset(), (0.0, 0.0))
        self.assertEqual(spesen_lib.setze_formular_offset(12.5, -3.0),
                         (12.5, -3.0))
        self.assertEqual(spesen_lib.formular_offset(), (12.5, -3.0))
        self.assertEqual(spesen_lib.setze_formular_offset(0, 0),
                         (0.0, 0.0))
        self.assertEqual(spesen_lib.formular_offset(), (0.0, 0.0))
        with self.assertRaises(ValueError):
            spesen_lib.setze_formular_offset(500, 0)
        with self.assertRaises(ValueError):
            spesen_lib.setze_formular_offset("abc", 0)


if __name__ == "__main__":
    unittest.main()
