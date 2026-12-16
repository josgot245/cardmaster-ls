# -*- coding: utf-8 -*-
"""Versionsnummer zentral pflegen und abgeleitete Dateien pruefen.

Aufruf:
    py installer\\version_verwalten.py            # Dateien auf version.py bringen
    py installer\\version_verwalten.py --pruefen # nur pruefen (CI)

Die eigentliche Quelle ist ``version.py`` im Projektordner. Dieses Skript
aktualisiert daraus:
  * installer/version.txt (FileVersion/ProductVersion)
  * installer/cardmaster.iss (#define AppVersion)
  * README.md, ANLEITUNG CardMaster LS.txt, cover/README.txt und
    cover/vorschau.html (aktuelle Version + Setup-/Covername)
  * installer_bauen.bat und installer/checksumme.py (Setupname)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJEKT = Path(__file__).resolve().parent.parent
VERSION_DATEI = PROJEKT / "version.py"
VERSION_TXT = PROJEKT / "installer" / "version.txt"
ISS = PROJEKT / "installer" / "cardmaster.iss"
README = PROJEKT / "README.md"
ANLEITUNG = PROJEKT / "ANLEITUNG CardMaster LS.txt"
BAT = PROJEKT / "installer_bauen.bat"
CHECKSUMME = PROJEKT / "installer" / "checksumme.py"
COVER_README = PROJEKT / "cover" / "README.txt"
COVER_VORSCHAU = PROJEKT / "cover" / "vorschau.html"

SETUP_RE = re.compile(r"CardMaster-Setup-\d+\.\d+\.\d+\.exe")
COVER_PDF_RE = re.compile(r"CardMaster-LS-\d+\.\d+\.\d+-CD-Cover\.pdf")
VERSION_RE = re.compile(r'^VERSION\s*=\s*"([^"]+)"', re.MULTILINE)


def lies_version():
    text = VERSION_DATEI.read_text(encoding="utf-8")
    treffer = VERSION_RE.search(text)
    if not treffer:
        raise SystemExit("version.py enthaelt keine VERSION-Zeile.")
    return treffer.group(1)


def _teile(version):
    zahlen = [int(x) for x in version.split(".")]
    while len(zahlen) < 4:
        zahlen.append(0)
    return tuple(zahlen[:4])


def _ersetze(pfad, alt, neu, anzahl=0):
    text = pfad.read_text(encoding="utf-8")
    if anzahl:
        neu_text = text.replace(alt, neu, anzahl)
    else:
        neu_text = text.replace(alt, neu)
    if neu_text != text:
        pfad.write_text(neu_text, encoding="utf-8", newline="")
        return True
    return False


def aktualisiere(version):
    geaendert = []
    teile = _teile(version)
    setup = "CardMaster-Setup-%s.exe" % version

    # installer/version.txt
    text = VERSION_TXT.read_text(encoding="utf-8")
    text = re.sub(r"filevers=\([^)]*\)", "filevers=%r" % (teile,), text)
    text = re.sub(r"prodvers=\([^)]*\)", "prodvers=%r" % (teile,), text)
    text = re.sub(r"StringStruct\('FileVersion', '[^']*'\)",
                  "StringStruct('FileVersion', '%s')" % version, text)
    text = re.sub(r"StringStruct\('ProductVersion', '[^']*'\)",
                  "StringStruct('ProductVersion', '%s')" % version, text)
    if VERSION_TXT.read_text(encoding="utf-8") != text:
        VERSION_TXT.write_text(text, encoding="utf-8", newline="")
        geaendert.append(VERSION_TXT.name)

    # Inno Setup
    if _ersetze(ISS, re.search(r'#define AppVersion "[^"]*"',
                               ISS.read_text(encoding="utf-8")).group(0),
                '#define AppVersion "%s"' % version):
        geaendert.append(ISS.name)
    if _ersetze(ISS, re.search(r'Baut:  installer\\Ausgabe\\CardMaster-Setup-[^.\s]+(?:\.[^.\s]+)*\.exe',
                               ISS.read_text(encoding="utf-8")).group(0),
                'Baut:  installer\\Ausgabe\\%s' % setup):
        if ISS.name not in geaendert:
            geaendert.append(ISS.name)

    # README: aktuelle Version und Setupnamen
    text = README.read_text(encoding="utf-8")
    text = re.sub(r"Aktuelle Version: \*\*[^*]+\*\*",
                  "Aktuelle Version: **%s**" % version, text)
    text = SETUP_RE.sub(setup, text)
    if README.read_text(encoding="utf-8") != text:
        README.write_text(text, encoding="utf-8", newline="")
        geaendert.append(README.name)

    # Anleitung: nur die aktuelle Versionszeile und den Setupnamen
    text = ANLEITUNG.read_text(encoding="utf-8")
    text = re.sub(r"CardMaster LS \(Version [^)]+\)",
                  "CardMaster LS (Version %s)" % version, text, count=1)
    text = SETUP_RE.sub(setup, text)
    if ANLEITUNG.read_text(encoding="utf-8") != text:
        ANLEITUNG.write_text(text, encoding="utf-8", newline="")
        geaendert.append(ANLEITUNG.name)

    # Cover-Beschreibungen: Version und PDF-Dateiname
    cover_pdf = "CardMaster-LS-%s-CD-Cover.pdf" % version
    for pfad in (COVER_README, COVER_VORSCHAU):
        text = pfad.read_text(encoding="utf-8")
        text = re.sub(r"CardMaster LS \d+\.\d+\.\d+([ –-]+CD-)",
                      "CardMaster LS %s\\1" % version, text)
        text = COVER_PDF_RE.sub(cover_pdf, text)
        if pfad.read_text(encoding="utf-8") != text:
            pfad.write_text(text, encoding="utf-8", newline="")
            geaendert.append(pfad.name)

    # Build-Hinweise
    for pfad in (BAT, CHECKSUMME):
        if _ersetze(pfad, SETUP_RE.search(pfad.read_text(encoding="utf-8")).group(0),
                    setup):
            geaendert.append(pfad.name)

    return geaendert


def pruefe(version):
    teile = _teile(version)
    setup = "CardMaster-Setup-%s.exe" % version
    fehler = []

    text = VERSION_TXT.read_text(encoding="utf-8")
    if "filevers=%r" % (teile,) not in text:
        fehler.append("version.txt: filevers/prodvers")
    if "StringStruct('FileVersion', '%s')" % version not in text:
        fehler.append("version.txt: FileVersion")
    if "StringStruct('ProductVersion', '%s')" % version not in text:
        fehler.append("version.txt: ProductVersion")

    iss_text = ISS.read_text(encoding="utf-8")
    if '#define AppVersion "%s"' % version not in iss_text:
        fehler.append("cardmaster.iss: AppVersion")
    if "Baut:  installer\\Ausgabe\\%s" % setup not in iss_text:
        fehler.append("cardmaster.iss: Build-Hinweis")

    if "Aktuelle Version: **%s**" % version not in README.read_text(encoding="utf-8"):
        fehler.append("README.md: aktuelle Version")
    if setup not in README.read_text(encoding="utf-8"):
        fehler.append("README.md: Setupname")

    if "CardMaster LS (Version %s)" % version not in ANLEITUNG.read_text(
            encoding="utf-8"):
        fehler.append("Anleitung: Versionszeile")
    if setup not in ANLEITUNG.read_text(encoding="utf-8"):
        fehler.append("Anleitung: Setupname")

    cover_pdf = "CardMaster-LS-%s-CD-Cover.pdf" % version
    for pfad in (COVER_README, COVER_VORSCHAU):
        inhalt = pfad.read_text(encoding="utf-8")
        if not re.search(r"CardMaster LS %s([ –-]+CD-)" % re.escape(version),
                         inhalt):
            fehler.append("%s: Version" % pfad.name)
        if cover_pdf not in inhalt:
            fehler.append("%s: Covername" % pfad.name)

    for pfad in (BAT, CHECKSUMME):
        if setup not in pfad.read_text(encoding="utf-8"):
            fehler.append("%s: Setupname" % pfad.name)
    return fehler


def main():
    version = lies_version()
    if "--pruefen" in sys.argv:
        fehler = pruefe(version)
        if fehler:
            print("Versionsangaben sind nicht einheitlich (%s):" % version)
            for eintrag in fehler:
                print("  - %s" % eintrag)
            print("Bitte 'py installer\\version_verwalten.py' ausfuehren.")
            return 1
        print("Versionsangaben einheitlich: %s" % version)
        return 0

    geaendert = aktualisiere(version)
    if geaendert:
        print("Version %s uebernommen in: %s" % (version, ", ".join(geaendert)))
    else:
        print("Alle abgeleiteten Dateien sind bereits auf %s." % version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
