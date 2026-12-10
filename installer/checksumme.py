# -*- coding: utf-8 -*-
"""SHA-256-Prüfsumme zu einer Datei erzeugen.

Aufruf:
    py installer\\checksumme.py installer\\Ausgabe\\CardMaster-Setup-1.5.0.exe

Erzeugt daneben die Datei ``…exe.sha256``. Sie enthält den Hash und den
Dateinamen (Format wie bei „sha256sum“) und wird zusammen mit dem Setup
im Release veröffentlicht.
"""
import hashlib
import sys
from pathlib import Path


def sha256(pfad):
    """SHA-256 einer Datei blockweise berechnen (auch für große Setups)."""
    wert = hashlib.sha256()
    with open(pfad, "rb") as datei:
        for block in iter(lambda: datei.read(1024 * 1024), b""):
            wert.update(block)
    return wert.hexdigest()


def main():
    if len(sys.argv) != 2:
        print("Aufruf: py installer\\checksumme.py <Setup-Datei>")
        return 2
    datei = Path(sys.argv[1])
    if not datei.is_file():
        print("Datei nicht gefunden: %s" % datei)
        return 1

    wert = sha256(datei)
    ziel = datei.with_name(datei.name + ".sha256")
    ziel.write_text("%s *%s\n" % (wert, datei.name), encoding="ascii")

    print("SHA-256: %s" % wert)
    print("Datei  : %s" % ziel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
