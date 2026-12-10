# -*- coding: utf-8 -*-
"""Tests fuer das dauerhafte Protokoll und den Diagnosebericht."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib


class ProtokollTest(unittest.TestCase):
    def setUp(self):
        self._alt_datei = spesen_lib.LOG_DATEI
        self._tmp = tempfile.TemporaryDirectory()
        spesen_lib.LOG_DATEI = Path(self._tmp.name) / "test.log"
        self._handler_entfernen()

    def tearDown(self):
        self._handler_entfernen()
        spesen_lib.LOG_DATEI = self._alt_datei
        self._tmp.cleanup()

    @staticmethod
    def _handler_entfernen():
        for handler in list(spesen_lib._PROTOKOLL.handlers):
            spesen_lib._PROTOKOLL.removeHandler(handler)
            handler.close()

    def test_schreiben_und_lesen(self):
        spesen_lib.protokoll("Testzeile eins")
        spesen_lib.protokoll("FEHLER Testzeile zwei")
        zeilen = spesen_lib.protokoll_lesen(10)
        self.assertTrue(any("Testzeile eins" in z for z in zeilen))
        self.assertTrue(any("FEHLER" in z and "Testzeile zwei" in z
                            for z in zeilen))

    def test_diagnose_bericht(self):
        text = spesen_lib.diagnose_bericht()
        self.assertIn("CardMaster LS", text)
        self.assertIn("Version", text)
        self.assertIn("Offline-Ortsdatenbank", text)
        self.assertIn(spesen_lib.VERSION, text)


if __name__ == "__main__":
    unittest.main()
