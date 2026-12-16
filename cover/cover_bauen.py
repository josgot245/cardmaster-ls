# -*- coding: utf-8 -*-
"""Druckfertige CD-Huellen-Grafiken fuer CardMaster LS.

Erzeugt Frontcover, Rueckseite mit Ruecken und CD-Label als PNG (300 dpi)
sowie eine gemeinsame PDF-Datei. Alle Masse in Millimetern, umgerechnet
auf 300 dpi. Die Logos stammen aus dem Ordner assets. Die Versionsnummer
kommt zentral aus version.py.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

PROJEKT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJEKT))
from version import VERSION  # noqa: E402

DPI = 300
MM = DPI / 25.4  # Pixel pro Millimeter


def mm(wert: float) -> int:
    return int(round(wert * MM))


# ---------------------------------------------------------------- Farben
NAVY = (36, 46, 69)          # #242E45
NAVY_DUNKEL = (24, 32, 49)
NAVY_HELL = (48, 61, 89)
ROT = (156, 16, 6)           # #9C1006
ROT_AKZENT = (185, 29, 33)   # #B91D21
GRUEN = (148, 193, 28)       # #94C11C
WEISS = (246, 247, 249)
GRAU = (198, 204, 214)
GRAU_DUNKEL = (150, 158, 172)

SCHRIFT_ORDNER = Path(r"C:\Windows\Fonts")
BAHNSCHRIFT = SCHRIFT_ORDNER / "bahnschrift.ttf"
SEGOE = SCHRIFT_ORDNER / "segoeui.ttf"
SEGOE_BOLD = SCHRIFT_ORDNER / "segoeuib.ttf"

AUSGABE = Path(__file__).resolve().parent
ASSETS = PROJEKT / "assets"
PRODUKTLOGO = ASSETS / "produktlogo_transparent.png"
FIRMENLOGO = ASSETS / "firmenlogo_transparent.png"


def schrift(pfad: Path, groesse: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(pfad), groesse)


def verlauf(breite: int, hoehe: int, oben, unten) -> Image.Image:
    """Senkrechter Farbverlauf."""
    bild = Image.new("RGB", (breite, hoehe), oben)
    zeichner = ImageDraw.Draw(bild)
    for y in range(hoehe):
        t = y / max(1, hoehe - 1)
        farbe = tuple(int(oben[i] + (unten[i] - oben[i]) * t) for i in range(3))
        zeichner.line([(0, y), (breite, y)], fill=farbe)
    return bild


def text_abstand(zeichner, pos, text, font, fill, abstand=0, anker="ls"):
    """Text mit zusaetzlichem Zeichenabstand zeichnen."""
    breiten = [font.getlength(z) for z in text]
    gesamt = sum(breiten) + abstand * max(0, len(text) - 1)
    x, y = pos
    if anker[0] == "m":
        x -= gesamt / 2
    elif anker[0] == "r":
        x -= gesamt
    for zeichen, breite in zip(text, breiten):
        zeichner.text((x, y), zeichen, font=font, fill=fill)
        x += breite + abstand
    return gesamt


def bogen(zeichner, mitte, radius, start, ende, farbe, breite):
    """Dicken Bogen mit runden Enden zeichnen."""
    schritte = max(24, int(abs(ende - start) / 2))
    punkte = []
    for i in range(schritte + 1):
        winkel = math.radians(start + (ende - start) * i / schritte)
        punkte.append((mitte[0] + radius * math.cos(winkel),
                       mitte[1] + radius * math.sin(winkel)))
    zeichner.line(punkte, fill=farbe, width=breite, joint="curve")
    r = breite / 2
    for punkt in (punkte[0], punkte[-1]):
        zeichner.ellipse([punkt[0] - r, punkt[1] - r,
                          punkt[0] + r, punkt[1] + r], fill=farbe)


def tachoscheibe(zeichner, mitte, radius, farbe_ring, farbe_skala,
                 bogenfarbe=ROT_AKZENT):
    """Stilisierte Tachographenscheibe als Gestaltungselement."""
    cx, cy = mitte
    zeichner.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                     outline=farbe_ring, width=max(2, radius // 220))
    zeichner.ellipse([cx - radius * 0.72, cy - radius * 0.72,
                      cx + radius * 0.72, cy + radius * 0.72],
                     outline=farbe_ring, width=max(1, radius // 340))
    for grad in range(0, 360, 10):
        winkel = math.radians(grad)
        lang = radius * (0.09 if grad % 30 == 0 else 0.05)
        r1 = radius * 0.90
        r2 = r1 - lang
        zeichner.line([(cx + r1 * math.cos(winkel), cy + r1 * math.sin(winkel)),
                       (cx + r2 * math.cos(winkel), cy + r2 * math.sin(winkel))],
                      fill=farbe_skala, width=max(1, radius // 260))
    bogen(zeichner, mitte, radius * 0.81, 135, 330, bogenfarbe,
          max(6, radius // 26))
    # Gruener Positionsmarker
    winkel = math.radians(135)
    mx = cx + radius * 0.81 * math.cos(winkel)
    my = cy + radius * 0.81 * math.sin(winkel)
    k = max(9, radius // 20)
    zeichner.rectangle([mx - k, my - k, mx + k, my + k], fill=GRUEN)
    # Nabe
    zeichner.ellipse([cx - radius * 0.10, cy - radius * 0.10,
                      cx + radius * 0.10, cy + radius * 0.10],
                     fill=farbe_ring)
    zeichner.ellipse([cx - radius * 0.035, cy - radius * 0.035,
                      cx + radius * 0.035, cy + radius * 0.035],
                     fill=NAVY_DUNKEL)


# ------------------------------------------------------------------ Logos
def logo_hell(pfad: Path, breite_mm: float) -> Image.Image:
    """Logo fuer dunklen Grund: graue Teile werden hell, Rot bleibt."""
    bild = Image.open(pfad).convert("RGBA")
    pixel = bild.load()
    for y in range(bild.height):
        for x in range(bild.width):
            r, g, b, a = pixel[x, y]
            if a < 8:
                pixel[x, y] = (0, 0, 0, 0)
            elif r > 85 and r > g * 1.25 and r > b * 1.25:
                pixel[x, y] = (min(255, int(r * 1.10) + 6),
                               int(g * 0.9), int(b * 0.9), a)
            else:
                pixel[x, y] = (246, 247, 249, a)
    ziel_b = mm(breite_mm)
    ziel_h = max(1, round(bild.height * ziel_b / bild.width))
    bild = bild.resize((ziel_b, ziel_h), Image.LANCZOS)
    return bild.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=2))


def logo_original(pfad: Path, breite_mm: float) -> Image.Image:
    bild = Image.open(pfad).convert("RGBA")
    ziel_b = mm(breite_mm)
    ziel_h = max(1, round(bild.height * ziel_b / bild.width))
    bild = bild.resize((ziel_b, ziel_h), Image.LANCZOS)
    return bild.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=2))


# ------------------------------------------------------------- Frontcover
def frontcover() -> Image.Image:
    # 126 x 126 mm inkl. 3 mm Beschnitt, Nutzflaeche 120 x 120 mm
    kante = mm(126)
    bild = verlauf(kante, kante, (34, 44, 66), (20, 27, 42))
    zeichner = ImageDraw.Draw(bild)

    # Dezente Diagonale
    zeichner.polygon([(0, kante * 0.72), (kante, kante * 0.38),
                      (kante, kante * 0.46), (0, kante * 0.80)],
                     fill=(40, 51, 74))

    # Tachoscheibe rechts
    tachoscheibe(zeichner, (mm(94), mm(50)), mm(34),
                 (58, 72, 103), (96, 110, 140))

    # Produktlogo (helle Variante) oben links
    logo = logo_hell(PRODUKTLOGO, 58)
    bild.paste(logo, (mm(9), mm(9)), logo)
    text_abstand(zeichner, (mm(117), mm(9.6)), "INSTALLATIONS-CD",
                 schrift(SEGOE, mm(3.2)), GRAU_DUNKEL, abstand=mm(0.5), anker="rs")

    # Titelblock unten links
    x = mm(9)
    y = mm(79)
    zeichner.rectangle([x, y - mm(4.6), x + mm(16), y - mm(3.8)], fill=GRUEN)
    text_abstand(zeichner, (x, y), "Spesenzettel aus",
                 schrift(BAHNSCHRIFT, mm(9.2)), WEISS, abstand=mm(0.2))
    text_abstand(zeichner, (x, y + mm(11)), "der Fahrerkarte",
                 schrift(BAHNSCHRIFT, mm(9.2)), WEISS, abstand=mm(0.2))

    zeichner.rectangle([x, y + mm(22), x + mm(52), y + mm(23.1)], fill=ROT_AKZENT)

    text_abstand(zeichner, (x, y + mm(25.5)), "VERSION %s" % VERSION,
                 schrift(SEGOE_BOLD, mm(4.2)), WEISS, abstand=mm(0.7))

    # Fusszeile
    text_abstand(zeichner, (mm(9), mm(116.5)), "WINDOWS 10 / 11",
                 schrift(SEGOE, mm(3.1)), GRAU_DUNKEL, abstand=mm(0.5))
    text_abstand(zeichner, (mm(117), mm(116.5)), "2026",
                 schrift(SEGOE, mm(3.1)), GRAU_DUNKEL, abstand=mm(0.5), anker="rs")

    return bild


# -------------------------------------------------- Rueckseite + Ruecken
def rueckseite() -> Image.Image:
    # 162 x 124 mm inkl. Beschnitt; zwei 6-mm-Ruecken
    breite, hoehe = mm(162), mm(124)
    bild = verlauf(breite, hoehe, (30, 39, 58), (21, 28, 44))
    zeichner = ImageDraw.Draw(bild)

    rand = mm(3)
    ruecken = mm(6)
    links_a, links_b = rand, rand + ruecken
    rechts_a, rechts_b = breite - rand - ruecken, breite - rand
    panel_a, panel_b = links_b, rechts_a

    # Ruecken dunkler absetzen
    zeichner.rectangle([links_a, rand, links_b, hoehe - rand], fill=NAVY_DUNKEL)
    zeichner.rectangle([rechts_a, rand, rechts_b, hoehe - rand], fill=NAVY_DUNKEL)
    zeichner.rectangle([links_b - mm(0.4), rand, links_b, hoehe - rand], fill=ROT)
    zeichner.rectangle([rechts_a, rand, rechts_a + mm(0.4), hoehe - rand], fill=ROT)

    # Rueckenbeschriftung (gedreht, mittig)
    def ruecken_text(x_mitte, text, font, farbe, abstand=0):
        breiten = [font.getlength(z) for z in text]
        gesamt = sum(breiten) + abstand * max(0, len(text) - 1)
        probe = Image.new("RGBA", (int(gesamt + mm(4)), mm(10)), (0, 0, 0, 0))
        p = ImageDraw.Draw(probe)
        text_abstand(p, (mm(2), mm(2.5)), text, font, farbe, abstand=abstand)
        gedreht = probe.rotate(90, expand=True)
        bild.paste(gedreht, (int(x_mitte - gedreht.width / 2),
                             int((hoehe - gedreht.height) / 2)), gedreht)

    ruecken_text((links_a + links_b) / 2, "CARDMASTER LS",
                 schrift(SEGOE_BOLD, mm(3.6)), WEISS, mm(0.6))
    ruecken_text((rechts_a + rechts_b) / 2, "VERSION %s" % VERSION,
                 schrift(SEGOE, mm(3.2)), GRAU, mm(0.5))

    # Kopfband mit Produktlogo auf hellem Feld
    kopf_h = mm(24)
    zeichner.rectangle([panel_a, rand, panel_b, rand + kopf_h], fill=ROT)
    feld = [panel_a + mm(7), rand + mm(3.5),
            panel_a + mm(7) + mm(74), rand + mm(3.5) + mm(17)]
    zeichner.rounded_rectangle(feld, radius=mm(1.6), fill=WEISS)
    logo = logo_original(PRODUKTLOGO, 64)
    bild.paste(logo, (int(feld[0] + mm(5)),
                      int(feld[1] + (feld[3] - feld[1] - logo.height) / 2)), logo)
    text_abstand(zeichner, (panel_b - mm(8), rand + mm(6.2)), "INSTALLATIONS-CD",
                 schrift(SEGOE, mm(3.0)), (255, 225, 222), abstand=mm(0.4), anker="rs")
    text_abstand(zeichner, (panel_b - mm(8), rand + mm(12.4)),
                 "VERSION %s" % VERSION,
                 schrift(SEGOE_BOLD, mm(3.4)), WEISS, abstand=mm(0.5), anker="rs")

    # Spalten
    spalte_links = panel_a + mm(9)
    spalte_rechts = panel_a + (panel_b - panel_a) * 0.52
    y0 = rand + kopf_h + mm(11)

    text_abstand(zeichner, (spalte_links, y0), "FUNKTIONEN",
                 schrift(SEGOE_BOLD, mm(3.4)), GRUEN, abstand=mm(0.9))

    funktionen = [
        "Fahrerkarte auslesen und prüfen",
        "Spesenzettel automatisch befüllen",
        "Korrekturblatt mit Vergleich alt/neu",
        "Plausibilitätsprüfung vor dem Export",
        "Tagesdetail und Fahrzeugabschnitte",
        "Offline-Ortssuche und Nächte-Dialog",
        "Diagnose und dauerhaftes Protokoll",
    ]
    y = y0 + mm(7.5)
    for eintrag in funktionen:
        zeichner.rectangle([spalte_links, y + mm(1.5),
                            spalte_links + mm(1.8), y + mm(3.3)], fill=GRUEN)
        zeichner.text((spalte_links + mm(4.2), y), eintrag,
                      font=schrift(SEGOE, mm(3.35)), fill=WEISS)
        y += mm(6.5)

    text_abstand(zeichner, (spalte_rechts, y0), "SYSTEM",
                 schrift(SEGOE_BOLD, mm(3.4)), GRUEN, abstand=mm(0.9))
    system = [
        "Windows 10 oder 11",
        "USB-Kartenleser (PC/SC)",
        "Keine Internetverbindung nötig",
        "Offline-Ortsdatenbank inklusive",
    ]
    y = y0 + mm(8)
    for eintrag in system:
        zeichner.rectangle([spalte_rechts, y + mm(1.5),
                            spalte_rechts + mm(1.8), y + mm(3.3)], fill=GRUEN)
        zeichner.text((spalte_rechts + mm(4.2), y), eintrag,
                      font=schrift(SEGOE, mm(3.35)), fill=WEISS)
        y += mm(7.4)

    # Kleine Tachoscheibe als Akzent im freien Feld rechts unten
    tachoscheibe(zeichner, (panel_b - mm(26), rand + mm(88)), mm(11),
                 (56, 70, 100), (88, 102, 132))

    # Fusszeile mit Firmenlogo
    fuss_y = hoehe - rand - mm(16)
    zeichner.line([panel_a + mm(9), fuss_y, panel_b - mm(9), fuss_y],
                  fill=(62, 75, 101), width=mm(0.3))
    text_abstand(zeichner, (panel_a + mm(9), fuss_y + mm(3.2)),
                 "VERSION %s" % VERSION,
                 schrift(SEGOE_BOLD, mm(3.3)), WEISS, abstand=mm(0.5))
    text_abstand(zeichner, (panel_a + mm(9), fuss_y + mm(8.2)),
                 "© 2026 LS Logistik  •  Nur für den internen Gebrauch",
                 schrift(SEGOE, mm(2.6)), GRAU_DUNKEL, abstand=mm(0.15))
    firma = logo_hell(FIRMENLOGO, 30)
    bild.paste(firma, (int(panel_b - mm(9) - firma.width),
                       int(fuss_y + mm(4.5))), firma)

    return bild


# -------------------------------------------------------------- CD-Label
def cd_label() -> Image.Image:
    kante = mm(126)
    bild = Image.new("RGB", (kante, kante), (250, 250, 250))
    zeichner = ImageDraw.Draw(bild)
    mitte = (kante / 2, kante / 2)
    radius = mm(60)  # 120 mm Durchmesser

    zeichner.ellipse([mitte[0] - radius, mitte[1] - radius,
                      mitte[0] + radius, mitte[1] + radius], fill=NAVY)
    zeichner.ellipse([mitte[0] - radius, mitte[1] - radius,
                      mitte[0] + radius, mitte[1] + radius],
                     outline=ROT, width=mm(1.2))
    zeichner.ellipse([mitte[0] - radius + mm(2.2), mitte[1] - radius + mm(2.2),
                      mitte[0] + radius - mm(2.2), mitte[1] + radius - mm(2.2)],
                     outline=(64, 78, 105), width=mm(0.4))

    # Tachobogen im oberen Bereich
    bogen(zeichner, mitte, radius * 0.70, 205, 335, ROT_AKZENT, mm(2.4))
    for grad in range(0, 360, 15):
        winkel = math.radians(grad)
        r1, r2 = radius * 0.80, radius * 0.75
        zeichner.line([(mitte[0] + r1 * math.cos(winkel), mitte[1] + r1 * math.sin(winkel)),
                       (mitte[0] + r2 * math.cos(winkel), mitte[1] + r2 * math.sin(winkel))],
                      fill=(88, 102, 132), width=mm(0.3))

    # Produktlogo (helle Variante)
    logo = logo_hell(PRODUKTLOGO, 56)
    bild.paste(logo, (int(mitte[0] - logo.width / 2),
                      int(mitte[1] - mm(30))), logo)

    text_abstand(zeichner, (mitte[0], mitte[1] + mm(10)), "SPESENZETTEL AUS DER FAHRERKARTE",
                 schrift(SEGOE, mm(3.4)), GRAU, abstand=mm(0.3), anker="ms")

    zeichner.rectangle([mitte[0] - mm(15), mitte[1] + mm(16),
                        mitte[0] + mm(15), mitte[1] + mm(17)], fill=ROT_AKZENT)
    text_abstand(zeichner, (mitte[0], mitte[1] + mm(19.5)),
                 "VERSION %s" % VERSION,
                 schrift(SEGOE_BOLD, mm(4.2)), WEISS, abstand=mm(0.7), anker="ms")
    text_abstand(zeichner, (mitte[0], mitte[1] + mm(29)), "LS LOGISTIK  •  2026",
                 schrift(SEGOE, mm(3.0)), GRAU_DUNKEL, abstand=mm(0.5), anker="ms")

    # Innenloch
    loch = mm(7.5)
    zeichner.ellipse([mitte[0] - loch, mitte[1] - loch,
                      mitte[0] + loch, mitte[1] + loch], fill=(250, 250, 250))
    zeichner.ellipse([mitte[0] - loch, mitte[1] - loch,
                      mitte[0] + loch, mitte[1] + loch],
                     outline=(180, 184, 192), width=mm(0.3))
    return bild


def main():
    AUSGABE.mkdir(parents=True, exist_ok=True)
    seiten = [
        ("cardmaster_front.png", frontcover()),
        ("cardmaster_rueckseite.png", rueckseite()),
        ("cardmaster_label.png", cd_label()),
    ]
    for name, bild in seiten:
        bild.save(AUSGABE / name, dpi=(DPI, DPI))
        print("%-28s %4d x %4d px" % (name, bild.width, bild.height))

    pdf_pfad = AUSGABE / ("CardMaster-LS-%s-CD-Cover.pdf" % VERSION)
    seiten[0][1].save(pdf_pfad, "PDF", resolution=DPI,
                      save_all=True,
                      append_images=[seiten[1][1], seiten[2][1]])
    print("PDF:", pdf_pfad)


if __name__ == "__main__":
    main()
