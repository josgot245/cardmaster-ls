# -*- coding: utf-8 -*-
"""Erstellt eine ISO-Image-Datei (.iso) der CardMaster LS Installations-CD.

Aufruf:
    py cover\\iso_erstellen.py

Der Aufruf erwartet das fertige Setup in installer\\Ausgabe
(CardMaster-Setup-<Version>.exe und .sha256). Inhalt der CD:
  * Setup und SHA-256-Pruefsumme
  * Anleitung und README
  * Cover-Dateien (PDF, PNG, README) im Ordner COVER
  * AUTORUN.INF fuer den Windows-Autostart

Die ISO nutzt ISO-9660 (kurze Namen), Joliet und Rock Ridge (lange Namen).
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pycdlib

PROJEKT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJEKT))
from version import VERSION  # noqa: E402

QUELLE = PROJEKT / "iso_inhalt"
AUSGABE = PROJEKT / "installer" / "Ausgabe"
ISO_PFAD = AUSGABE / ("CardMaster-LS-%s-CD.iso" % VERSION)
SETUP_QUELLE = AUSGABE / ("CardMaster-Setup-%s.exe" % VERSION)
SHA_QUELLE = AUSGABE / ("CardMaster-Setup-%s.exe.sha256" % VERSION)

# Dateien im Wurzelverzeichnis: Name in iso_inhalt -> ISO-9660-Name.
WURZEL_DATEIEN = (
    "SETUP.EXE",
    "SETUP.SHA",
    "ANLEITUNG.TXT",
    "README.MD",
    "AUTORUN.INF",
)

# Cover-Dateien: Originalname -> ISO-9660-Kurzname (8.3).
COVER_DATEIEN = {
    "CardMaster-LS-%s-CD-Cover.pdf" % VERSION: "COVER.PDF",
    "cardmaster_front.png": "FRONT.PNG",
    "cardmaster_rueckseite.png": "BACK.PNG",
    "cardmaster_label.png": "LABEL.PNG",
    "README.txt": "README.TXT",
}


def vorbereiten():
    """Sammelt den CD-Inhalt in iso_inhalt/ und prueft die Quellen."""
    if not SETUP_QUELLE.is_file():
        raise SystemExit(
            "Setup fehlt: %s\nBitte zuerst bauen (installer_bauen.bat und "
            "installer\\cardmaster.iss)." % SETUP_QUELLE)
    if not SHA_QUELLE.is_file():
        raise SystemExit(
            "Pruefsumme fehlt: %s\nBitte zuerst erzeugen: py installer\\"
            "checksumme.py \"%s\"" % (SHA_QUELLE, SETUP_QUELLE))

    if QUELLE.exists():
        shutil.rmtree(QUELLE)
    QUELLE.mkdir(parents=True, exist_ok=True)

    # 1. Setup und Pruefsumme
    shutil.copy2(SETUP_QUELLE, QUELLE / "SETUP.EXE")
    shutil.copy2(SHA_QUELLE, QUELLE / "SETUP.SHA")

    # 2. Cover-Dateien
    cover_quelle = PROJEKT / "cover"
    cover_ziel = QUELLE / "COVER"
    cover_ziel.mkdir()
    for name in COVER_DATEIEN:
        quelle = cover_quelle / name
        if not quelle.is_file():
            raise SystemExit(
                "Cover-Datei fehlt: %s\nBitte zuerst erzeugen: "
                "py cover\\cover_bauen.py" % quelle)
        shutil.copy2(quelle, cover_ziel / name)

    # 3. Anleitung und README
    for quelle, ziel in (
            (PROJEKT / "ANLEITUNG CardMaster LS.txt", QUELLE / "ANLEITUNG.TXT"),
            (PROJEKT / "README.md", QUELLE / "README.MD")):
        if not quelle.is_file():
            raise SystemExit("Datei fehlt: %s" % quelle)
        shutil.copy2(quelle, ziel)

    # 4. Autorun.inf fuer den Windows-CD-Autostart
    autorun = (
        "[autorun]\n"
        "open=SETUP.EXE\n"
        "icon=SETUP.EXE\n"
        "label=CardMaster LS %s\n" % VERSION
    )
    (QUELLE / "AUTORUN.INF").write_text(
        autorun, encoding="ascii", newline="\r\n")
    print("Inhalt fuer CardMaster LS %s vorbereitet." % VERSION)


def _iso_pfad(rel):
    """ISO-9660-Pfad (ohne Versionszusatz) zu einem Pfad in iso_inhalt."""
    rel = Path(rel)
    if len(rel.parts) == 1:
        return "/" + rel.name
    if rel.parts[0] == "COVER":
        return "/COVER/" + COVER_DATEIEN[rel.name]
    raise ValueError("Unerwarteter Pfad: %s" % rel)


def _dateien_sammeln():
    """Alle einzufuegenden Dateien als (Quelle, ISO-Pfad, Joliet, Rock Ridge)."""
    eintraege = []
    for name in WURZEL_DATEIEN:
        eintraege.append((
            QUELLE / name,
            "/" + name,
            "/" + name,
            name.lower(),
        ))
    for original, kurz in COVER_DATEIEN.items():
        eintraege.append((
            QUELLE / "COVER" / original,
            "/COVER/" + kurz,
            "/COVER/" + original,
            original.lower(),
        ))
    return eintraege


def pruefe_iso(pfad):
    """Prueft, ob alle erwarteten Dateien mit richtiger Groesse im ISO sind."""
    erwartet = {}
    for quelle, iso_pfad, _joliet, _rr in _dateien_sammeln():
        erwartet[iso_pfad.upper()] = quelle.stat().st_size

    iso = pycdlib.PyCdlib()
    iso.open(str(pfad))
    gefunden = {}

    def sammle(pfad_im_iso):
        for kind in iso.list_children(iso_path=pfad_im_iso):
            name = kind.file_identifier().decode("ascii", "replace")
            if name in (".", ".."):
                continue
            name = name.split(";", 1)[0]
            basis = pfad_im_iso.rstrip("/")
            voll = basis + "/" + name
            if kind.is_dir():
                sammle(voll)
            else:
                gefunden[voll.upper()] = kind.get_data_length()

    try:
        sammle("/")
    finally:
        iso.close()

    fehlend = sorted(set(erwartet) - set(gefunden))
    if fehlend:
        raise SystemExit("ISO unvollstaendig, es fehlen: %s" % ", ".join(fehlend))
    for name, groesse in sorted(erwartet.items()):
        if gefunden[name] != groesse:
            raise SystemExit(
                "ISO-Datei %s hat %d statt %d Byte."
                % (name, gefunden[name], groesse))
    return erwartet


def main():
    vorbereiten()
    print("Erstelle ISO-Image mit pycdlib ...")
    iso = pycdlib.PyCdlib()
    try:
        # interchange_level=3 erlaubt laengere ISO-Namen; Joliet=3 und
        # Rock Ridge liefern zusaetzlich die langen Originalnamen.
        iso.new(vol_ident="CARDMASTER_LS", joliet=3,
                rock_ridge="1.09", interchange_level=3)
        iso.add_directory(iso_path="/COVER", joliet_path="/COVER",
                          rr_name="cover")
        for quelle, iso_pfad, joliet_pfad, rr_name in _dateien_sammeln():
            print("  + %s -> %s" % (quelle.relative_to(QUELLE), iso_pfad))
            iso.add_file(str(quelle), iso_path=iso_pfad,
                         joliet_path=joliet_pfad, rr_name=rr_name)

        AUSGABE.mkdir(parents=True, exist_ok=True)
        if ISO_PFAD.exists():
            ISO_PFAD.unlink()
        iso.write(str(ISO_PFAD))
    finally:
        try:
            iso.close()
        except Exception:
            pass

    dateien = pruefe_iso(ISO_PFAD)
    print("\nISO erfolgreich erstellt und geprueft: %s (%s Byte, %d Dateien)"
          % (ISO_PFAD, format(ISO_PFAD.stat().st_size, ","), len(dateien)))


if __name__ == "__main__":
    main()
