# -*- coding: utf-8 -*-
"""Kleine, deterministische .ddd-Dateien fuer Integrationstests.

Die Dateien enthalten nur die Blöcke, die CardMaster LS auswertet
(Identifikation EF 0520, Aktivitäten EF 0504, Fahrzeuge EF 0505 und
Tätigkeitsorte EF 0506), im Gen-1-Format.
"""
import struct
from datetime import date, datetime, time, timezone


def _block(ef, typ, chunk):
    return struct.pack(">HBH", ef, typ, len(chunk)) + chunk


def _ts(zeit):
    """Bewusste UTC-Zeit oder naive Zeit als UTC in Sekunden seit 1970."""
    if zeit.tzinfo is None:
        zeit = zeit.replace(tzinfo=timezone.utc)
    return int(zeit.timestamp())


def identifikation(kartennummer="TEST000000000001", vorname="Test",
                   nachname="Fahrer", gueltig_bis=date(2030, 1, 1)):
    chunk = bytearray(143)
    chunk[0] = 13                                    # Deutschland
    nummer = kartennummer.encode("ascii")[:16]
    chunk[1:1 + len(nummer)] = nummer
    chunk[61:65] = _ts(datetime.combine(
        gueltig_bis, time(12, 0), tzinfo=timezone.utc)).to_bytes(4, "big")

    def feld(start, text):
        roh = text.encode("latin-1")[:35]
        chunk[start] = len(roh)
        chunk[start + 1:start + 36] = roh.ljust(35, b" ")

    feld(65, nachname)
    feld(101, vorname)
    return _block(0x0520, 0, bytes(chunk))


def aktivitaet(tage):
    """EF 0504: tage = [(date, km, [(minute_utc, art), ...]), ...]."""
    eintraege = []
    for tag, km, wechsel in tage:
        roh = bytearray()
        for minute, art in wechsel:
            roh.append(((art & 3) << 3) | ((minute >> 8) & 7))
            roh.append(minute & 0xFF)
        rec_len = 12 + len(roh)
        ts = _ts(datetime(tag.year, tag.month, tag.day, 12, 0,
                          tzinfo=timezone.utc))
        rec = (struct.pack(">HHIHH", 0, rec_len, ts, 0, km)
               + bytes(roh))
        eintraege.append(rec)
    ring = b""
    newest = 0
    for rec in eintraege:
        newest = len(ring)
        ring += rec
    chunk = struct.pack(">HH", 0, newest) + ring
    return _block(0x0504, 0, chunk)


def fahrzeuge(nutzungen):
    """EF 0505 (Gen 1): [(kennzeichen, odo_a, odo_b, first_utc, last_utc)]."""
    recs = b""
    for reg, odo_a, odo_b, first, last in nutzungen:
        rec = bytearray(31)
        rec[0:3] = int(odo_a).to_bytes(3, "big")
        rec[3:6] = int(odo_b).to_bytes(3, "big")
        rec[6:10] = _ts(first).to_bytes(4, "big")
        rec[10:14] = _ts(last).to_bytes(4, "big")
        rec[14] = 13                                 # Deutschland
        text = reg.encode("latin-1")[:13].ljust(13, b" ")
        rec[15] = 13
        rec[16:29] = text
        recs += bytes(rec)
    if not recs:
        return b""
    # Zeiger ausserhalb der Anzahl -> chronologisch ab Record 0 lesen.
    return _block(0x0505, 0, bytes([255]) + recs)


def orte(eintraege):
    """EF 0506 (Gen 1): [(zeit_utc, typ, land, km), ...]."""
    recs = b""
    for zeit, typ, land, km in eintraege:
        rec = (_ts(zeit).to_bytes(4, "big") + bytes([typ, land, 0])
               + int(km).to_bytes(3, "big"))
        recs += rec
    if not recs:
        return b""
    return _block(0x0506, 0, bytes([255]) + recs)


def schreibe_ddd(pfad, *, tage=(), nutzungen=(), orts_eintraege=(),
                 kartennummer="TEST000000000001", vorname="Test",
                 nachname="Fahrer"):
    daten = identifikation(kartennummer, vorname, nachname)
    if tage:
        daten += aktivitaet(tage)
    if nutzungen:
        daten += fahrzeuge(nutzungen)
    if orts_eintraege:
        daten += orte(orts_eintraege)
    with open(pfad, "wb") as datei:
        datei.write(daten)
    return pfad


def normaler_tag(pfad):
    """02.12.2026: 05:45–15:15 Ortszeit, 412 km, ein Fahrzeug."""
    from datetime import timedelta
    tag = date(2026, 12, 2)
    beginn = datetime(2026, 12, 2, 4, 45, tzinfo=timezone.utc)
    ende = datetime(2026, 12, 2, 14, 15, tzinfo=timezone.utc)
    return schreibe_ddd(
        pfad,
        tage=[(tag, 412, [(0, 0), (285, 3), (855, 0)])],
        nutzungen=[("HB LS701", 303645, 304057, beginn, ende)],
        orts_eintraege=[(beginn, 0, 13, 303645),
                        (ende, 1, 13, 304057)])


def fahrzeugwechsel_tag(pfad):
    """01.12.2026: 06:10–17:23, 11:13, 285 km, HB LS493/HB LS701."""
    tag = date(2026, 12, 1)
    beginn = datetime(2026, 12, 1, 5, 24, 23, tzinfo=timezone.utc)
    ende = datetime(2026, 12, 1, 16, 23, 26, tzinfo=timezone.utc)
    return schreibe_ddd(
        pfad,
        tage=[(tag, 285, [(0, 0), (310, 3), (983, 0)])],
        nutzungen=[
            ("HB LS701", 303587, 303597,
             datetime(2026, 12, 1, 5, 24, 23, tzinfo=timezone.utc),
             datetime(2026, 12, 1, 5, 50, 49, tzinfo=timezone.utc)),
            ("HB LS493", 291240, 291467,
             datetime(2026, 12, 1, 5, 52, 38, tzinfo=timezone.utc),
             datetime(2026, 12, 1, 14, 42, 4, tzinfo=timezone.utc)),
            ("HB LS701", 303597, 303645,
             datetime(2026, 12, 1, 15, 21, 19, tzinfo=timezone.utc),
             datetime(2026, 12, 1, 16, 23, 26, tzinfo=timezone.utc)),
        ],
        orts_eintraege=[(beginn, 0, 13, 303587),
                        (ende, 1, 13, 303645)])


def sommerzeit_nacht(pfad):
    """Beginn 02:30 Sommerzeit, Ende 03:30 Winterzeit (2:00 echte Dauer)."""
    return schreibe_ddd(
        pfad,
        tage=[(date(2026, 10, 25), 0, [(0, 0), (30, 3), (150, 0)])])


def winterzeit_nacht(pfad):
    """Beginn 01:30 Winterzeit, Ende 04:30 Sommerzeit (2:00 echte Dauer)."""
    return schreibe_ddd(
        pfad,
        tage=[(date(2026, 3, 29), 0, [(0, 0), (30, 3), (150, 0)])])
