# -*- coding: utf-8 -*-
"""Tests fuer die Umrechnung der Aktivitaetszeiten (EF 0504, UTC) in Ortszeit."""
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spesen_lib
import spesen_daten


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

    def test_wechsel_utc_normale_tage(self):
        wechsel = spesen_lib._wechsel_utc(
            date(2026, 3, 29), [(30, 0), (60, 3)])
        self.assertEqual(wechsel[0][0], datetime(2026, 3, 29, 0, 30,
                                                 tzinfo=timezone.utc))
        self.assertEqual(wechsel[1][0], datetime(2026, 3, 29, 1, 0,
                                                 tzinfo=timezone.utc))

    def test_arbeitsfenster_utc_fruehjahr(self):
        # 29.03.2026: Umstellung 02:00 Winterzeit -> 03:00 Sommerzeit.
        # 00:30 UTC = 01:30 MEZ, 02:30 UTC = 04:30 MESZ: echte Dauer 2:00 h,
        # auf der Uhr stehen aber 3:00 h Differenz.
        wechsel = spesen_lib._wechsel_utc(
            date(2026, 3, 29), [(0, 0), (30, 3), (150, 0)])
        beginn, ende = spesen_lib._arbeitsfenster_utc(wechsel)
        self.assertEqual(beginn, datetime(2026, 3, 29, 0, 30,
                                          tzinfo=timezone.utc))
        self.assertEqual(ende, datetime(2026, 3, 29, 2, 30,
                                        tzinfo=timezone.utc))
        beginn_lokal = beginn.astimezone(spesen_daten.BERLIN)
        ende_lokal = ende.astimezone(spesen_daten.BERLIN)
        self.assertEqual(beginn_lokal.strftime("%H:%M"), "01:30")
        self.assertEqual(ende_lokal.strftime("%H:%M"), "04:30")
        self.assertEqual(beginn_lokal.strftime("%z"), "+0100")
        self.assertEqual(ende_lokal.strftime("%z"), "+0200")
        self.assertEqual(
            spesen_lib.dauer_exakt(beginn, ende), "2:00")

    def test_arbeitsfenster_utc_herbst(self):
        # 25.10.2026: Umstellung 03:00 Sommerzeit -> 02:00 Winterzeit.
        # 00:30 UTC = 02:30 MESZ, 02:30 UTC = 03:30 MEZ: echte Dauer 2:00 h,
        # auf der Uhr stehen 1:00 h Differenz.
        wechsel = spesen_lib._wechsel_utc(
            date(2026, 10, 25), [(0, 0), (30, 3), (150, 0)])
        beginn, ende = spesen_lib._arbeitsfenster_utc(wechsel)
        beginn_lokal = beginn.astimezone(spesen_daten.BERLIN)
        ende_lokal = ende.astimezone(spesen_daten.BERLIN)
        self.assertEqual(beginn_lokal.strftime("%H:%M"), "02:30")
        self.assertEqual(ende_lokal.strftime("%H:%M"), "03:30")
        self.assertEqual(beginn_lokal.strftime("%z"), "+0200")
        self.assertEqual(ende_lokal.strftime("%z"), "+0100")
        self.assertEqual(spesen_lib.dauer_exakt(beginn, ende), "2:00")

    def test_nachtschicht_ueber_herbstumstellung(self):
        # 24.10.2026 22:00 MESZ bis 25.10.2026 06:00 MEZ = 9 echte Stunden.
        start = datetime(2026, 10, 24, 22, 0,
                         tzinfo=spesen_daten.BERLIN).astimezone(timezone.utc)
        ende = datetime(2026, 10, 25, 6, 0,
                        tzinfo=spesen_daten.BERLIN).astimezone(timezone.utc)
        self.assertEqual(spesen_lib.dauer_exakt(start, ende), "9:00")
        # EF-0504-Minuten fuer den 24.10. (UTC): ab 20:00 UTC (1200) Fahrt,
        # Karte wird am 25.10. um 05:00 UTC entnommen.
        wechsel = spesen_lib._wechsel_utc(
            date(2026, 10, 24), [(0, 0), (1200, 3)])
        fenster = spesen_lib._arbeitsfenster_utc(
            wechsel, ende_max=datetime(2026, 10, 25, 5, 0,
                                       tzinfo=timezone.utc))
        self.assertIsNotNone(fenster)
        beginn_utc, ende_utc = fenster
        # Die Tagesgrenze (24:00 UTC = 01:00 MEZ) begrenzt das Fenster; die
        # Entnahme am Folgetag liegt danach.
        self.assertEqual(spesen_lib.dauer_exakt(beginn_utc, ende_utc),
                         "4:00")
        self.assertNotEqual(spesen_lib.dauer_exakt(start, ende), "4:00")
        self.assertEqual(beginn_utc.astimezone(spesen_daten.BERLIN)
                         .strftime("%d.%m. %H:%M"), "24.10. 22:00")
        self.assertEqual(ende_utc.astimezone(spesen_daten.BERLIN)
                         .strftime("%d.%m. %H:%M"), "25.10. 02:00")

    def test_nachtschicht_ueber_fruehjahrsumstellung(self):
        # 28.03.2026 22:00 MEZ bis 29.03.2026 06:00 MESZ = 7 echte Stunden.
        start = datetime(2026, 3, 28, 22, 0,
                         tzinfo=spesen_daten.BERLIN).astimezone(timezone.utc)
        ende = datetime(2026, 3, 29, 6, 0,
                        tzinfo=spesen_daten.BERLIN).astimezone(timezone.utc)
        self.assertEqual(spesen_lib.dauer_exakt(start, ende), "7:00")
        # Erster Teil der Schicht am 29.03.: 01:00 MEZ (00:00 UTC) bis
        # 06:00 MESZ (04:00 UTC) sind 4 echte Stunden, auf der Uhr aber 5.
        wechsel = spesen_lib._wechsel_utc(
            date(2026, 3, 29), [(0, 3), (240, 0)])
        beginn, ende_fenster = spesen_lib._arbeitsfenster_utc(wechsel)
        self.assertEqual(beginn, datetime(2026, 3, 29, 0, 0,
                                          tzinfo=timezone.utc))
        self.assertEqual(ende_fenster, datetime(2026, 3, 29, 4, 0,
                                                tzinfo=timezone.utc))
        self.assertEqual(spesen_lib.dauer_exakt(beginn, ende_fenster),
                         "4:00")
        self.assertEqual(beginn.astimezone(spesen_daten.BERLIN)
                         .strftime("%H:%M"), "01:00")
        self.assertEqual(ende_fenster.astimezone(spesen_daten.BERLIN)
                         .strftime("%H:%M"), "06:00")


if __name__ == "__main__":
    unittest.main()
