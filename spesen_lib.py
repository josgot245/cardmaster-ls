# -*- coding: utf-8 -*-
"""Gemeinsame Logik fuer den Spesenzettel-Generator (CardMaster LS).

Aufgaben:
  * .ddd-Datei auswerten (Fahrer, Karte, Reisen aus EF 0506 / Fahrzeuge 0505;
    bei Karten der 2. Generation mit GNSS-Orten)
  * GNSS-Koordinaten in Ortsnamen uebersetzen (OpenStreetMap/Nominatim,
    Ergebnisse dauerhaft im Datenordner gespeichert)
  * Abrechnungszeitraeume bilden: jeweils 16. eines Monats bis 15. des
    Folgemonats (so wie der Arbeitgeber die Spesenzettel fuehrt)
  * je Fahrerkarte merken, bis zu welchem Tag bereits abgerechnet wurde
    (spesen_state.json) und nur die noch offenen Fahrten ausgeben.
    Jede Karte (jeder Fahrer) hat ihren eigenen Stand.
  * Spesenzettel-PDF erzeugen: Text-Overlay auf dem gescannten
    Originalformular (Spesen.pdf). Nur Datum, Uhrzeiten, Reiseweg
    (Ort -> Ort, Fahrzeug, km) und die exakte Dauer werden eingetragen,
    keine Kostenspalten.
"""
import io
import json
import logging
import math
import os
import platform
import re
import shutil
import ssl
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

try:
    import certifi                      # aktuelles CA-Bundle (Pfad im Bundle)
    _CERTIFI_DATEI = certifi.where()
    if not Path(_CERTIFI_DATEI).is_file():
        # Im PyInstaller-Bundle liegt cacert.pem unter certifi/.
        _basis = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
        _kandidat = _basis / "certifi" / "cacert.pem"
        _CERTIFI_DATEI = str(_kandidat) if _kandidat.is_file() else None
except (ImportError, AttributeError):
    _CERTIFI_DATEI = None

from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

import spesen_daten
from version import VERSION

# Laendercodes der Fahrerkarte (NationNumeric, 1 Byte) -> Kfz-Kuerzel.
# Quelle: Tachographen-Spezifikation (Annex 1C, DD 2.101).
NATIONEN = {
    1: "A", 2: "AL", 3: "AND", 4: "ARM", 5: "AZ", 6: "B", 7: "BG",
    8: "BIH", 9: "BY", 10: "CH", 11: "CY", 12: "CZ", 13: "D",
    14: "DK", 15: "E", 16: "EST", 17: "F", 18: "FIN", 19: "FL",
    20: "FO", 21: "UK", 22: "GE", 23: "GR", 24: "H", 25: "HR",
    26: "I", 27: "IRL", 28: "IS", 29: "KZ", 30: "L", 31: "LT",
    32: "LV", 33: "M", 34: "MC", 35: "MD", 36: "MK", 37: "N",
    38: "NL", 39: "P", 40: "PL", 41: "RO", 42: "RSM", 43: "RUS",
    44: "S", 45: "SK", 46: "SLO", 47: "TM", 48: "TR", 49: "UA",
    50: "V", 53: "SRB", 54: "MNE", 56: "KG", 253: "EC", 254: "WLD",
}


def _land_kuerzel(code):
    """NationNumeric (1 Byte) -> 'D', 'NL', ... oder None."""
    return NATIONEN.get(code)


def _lokal_naiv(zeit):
    if zeit.tzinfo is not None:
        return zeit.astimezone(spesen_daten.BERLIN).replace(tzinfo=None)
    return zeit


def laender_fuer_zeitraum(von, bis, grenzen=(), plaetze=()):
    """Laender, die in einem Zeitraum (Zeile) vorkommen – in Reihenfolge.

    Grenzübertritte liefern verlassenes und betretenes Land, die
    Tätigkeitsorte (EF 0506) ihr Land. Doppelte Laender werden entfernt.
    """
    von = _lokal_naiv(von)
    bis = _lokal_naiv(bis)
    if bis < von:
        von, bis = bis, von
    ereignisse = []
    for g in grenzen:
        t = _lokal_naiv(g["zeit"])
        for code in (g.get("von"), g.get("nach")):
            land = _land_kuerzel(code)
            if land:
                ereignisse.append((t, land))
    for p in plaetze:
        land = _land_kuerzel(p.get("land"))
        if land:
            ereignisse.append((_lokal_naiv(p["zeit"]), land))
    if not ereignisse:
        return []
    ereignisse.sort(key=lambda e: e[0])

    # Land zu Beginn der Zeile: letztes bekanntes Ereignis davor.
    davor = [e for e in ereignisse
             if von - timedelta(hours=24) <= e[0] <= von]
    auswahl = [davor[-1][1]] if davor else []
    auswahl.extend(land for t, land in ereignisse if von <= t <= bis)

    laender = []
    for land in auswahl:
        if land not in laender:
            laender.append(land)
    return laender


def dienstfahrt_text(zeile):
    """"Dienstfahrt (D)" bzw. "Dienstfahrt (D,NL)" fuer eine Zeile."""
    laender = zeile.get("laender") or ["D"]
    return "Dienstfahrt (%s)" % ",".join(laender)


# ------------------------------------------------------------------ Ordner
# BASE     : Quellordner der Skripte (nur bei Ausfuehrung ueber Python)
# APP_DIR  : Ordner der Anwendung; bei eingefrorener .exe (PyInstaller) liegt
#            dort das mitgelieferte Blanko-Formular Spesen.pdf
# DATA_DIR : Ordner fuer Ausgabedateien. Als .exe installiert:
#            Dokumente\CardMaster LS  (bleibt bei Deinstallation erhalten)


def _app_dir():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None)
        return Path(base) if base else Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _migriere(quelle, ziel):
    """Dateien aus dem Datenordner der Version 1.0 (Dokumente\\Spesenzettel)
    einmalig in den neuen Ordner uebernehmen. Bestehende Dateien im Ziel
    werden nicht ueberschrieben."""
    try:
        eintraege = list(quelle.iterdir())
    except OSError:
        return
    for p in eintraege:
        if p.is_dir():
            continue
        z = ziel / p.name
        if z.exists():
            continue
        try:
            shutil.copy2(p, z)
        except OSError:
            pass


def _daten_ordner():
    if getattr(sys, "frozen", False):
        docs = Path.home() / "Documents"
        alt = docs / "Spesenzettel"
        ordner = docs / "CardMaster LS"
        try:
            ordner.mkdir(parents=True, exist_ok=True)
            if alt.is_dir():
                _migriere(alt, ordner)
            probe = ordner / ".schreibtest"
            probe.touch()
            probe.unlink()
            return ordner
        except OSError:
            return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE = Path(__file__).resolve().parent
APP_DIR = _app_dir()
DATA_DIR = _daten_ordner()

FORMULAR = APP_DIR / "Spesen.pdf"           # gescanntes Blanko-Formular
STATE_DATEI = DATA_DIR / "spesen_state.json"  # Abrechnungsstand je Karte
ORTSCACHE_DATEI = DATA_DIR / "ortscache.json"  # Ortsnamen je Koordinate
EINSTELLUNGEN_DATEI = DATA_DIR / "einstellungen.json"  # Speicherorte
LOG_DATEI = DATA_DIR / "cardmaster.log"     # dauerhaftes Protokoll
ORTE_DATEI = APP_DIR / "orte_de.json"       # mitgelieferte Ortsdatenbank


# ------------------------------------------------------------- Protokoll
# Das Fensterprotokoll geht beim Schliessen verloren. Fuer die Fehlersuche
# wird zusaetzlich in eine rotierende Datei geschrieben (1 MB, 3 Staende).

_PROTOKOLL = logging.getLogger("cardmaster")
_PROTOKOLL.setLevel(logging.INFO)
_PROTOKOLL.propagate = False


def _protokoll_einrichten():
    """Dateihandler einmalig anlegen (Fehler duerfen nie stoeren)."""
    if _PROTOKOLL.handlers:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            LOG_DATEI, maxBytes=1024 * 1024, backupCount=3,
            encoding="utf-8", delay=True)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(message)s",
            "%Y-%m-%d %H:%M:%S"))
        _PROTOKOLL.addHandler(handler)
    except Exception:
        pass


def protokoll(text):
    """Eine Zeile dauerhaft ins Protokoll schreiben.

    Die Stufe wird wie im Fensterprotokoll aus dem Textanfang abgeleitet.
    """
    _protokoll_einrichten()
    oben = str(text).lstrip().upper()
    try:
        if oben.startswith("FEHLER") or "TRACEBACK" in oben:
            _PROTOKOLL.error("%s", text)
        elif oben.startswith("WARN") or oben.startswith("ACHTUNG"):
            _PROTOKOLL.warning("%s", text)
        else:
            _PROTOKOLL.info("%s", text)
    except Exception:
        pass


def protokoll_ausnahme(text):
    """Fehler samt Traceback ins Protokoll schreiben."""
    _protokoll_einrichten()
    try:
        _PROTOKOLL.error("%s\n%s", text, __import__("traceback").format_exc())
    except Exception:
        pass


def protokoll_lesen(anzahl=40):
    """Die letzten Zeilen der Logdatei (alt -> neu) als Liste."""
    try:
        zeilen = LOG_DATEI.read_text(encoding="utf-8",
                                     errors="replace").splitlines()
    except OSError:
        return []
    return zeilen[-anzahl:]


# --------------------------------------------------------------- Diagnose
# Ein Bericht fuer die Fehlersuche: System, Pfade, Zertifikate, Proxy,
# Offline-Datenbank und die letzten Protokollzeilen. Der Netzwerktest
# wird getrennt gestartet, damit der Bericht sofort da ist.

def diagnose_bericht(zusatz=None):
    """System-, Netz- und Konfigurationsdaten als Text (ohne Netzaufrufe)."""
    zeilen = []

    def z(text=""):
        zeilen.append(text)

    z("CardMaster LS – Diagnosebericht")
    z("Erstellt : %s" % datetime.now().strftime("%d.%m.%Y %H:%M:%S"))
    z("Version  : %s" % VERSION)
    z("Python   : %s" % sys.version.replace("\n", " "))
    z("System   : %s" % platform.platform())
    z("Rechner  : %s / %s" % (platform.machine(), platform.node()))
    z("Gefroren : %s" % bool(getattr(sys, "frozen", False)))
    try:
        wv = sys.getwindowsversion()
        z("Windows  : %d.%d Build %d" % (wv.major, wv.minor, wv.build))
    except Exception:
        pass
    z()
    z("Pfade")
    z("  Programm : %s" % APP_DIR)
    z("  Daten    : %s" % DATA_DIR)
    z("  Protokoll: %s" % LOG_DATEI)
    z("  Ortscache: %s" % ORTSCACHE_DATEI)
    z()
    z("Zertifikate")
    z("  CA-Bundle: %s" % (_CERTIFI_DATEI or "nicht gefunden"))
    if _CERTIFI_DATEI:
        try:
            z("  Groesse  : %d Byte" % Path(_CERTIFI_DATEI).stat().st_size)
        except OSError:
            pass
    try:
        speicher = ssl.create_default_context().cert_store_stats()
        z("  Windows  : %s Zertifikate, davon %s CA"
          % (speicher.get("x509", "?"), speicher.get("x509_ca", "?")))
    except Exception as e:
        z("  Windows  : nicht lesbar (%s)" % e)
    z()
    z("Proxy")
    try:
        proxys = urllib.request.getproxies()
    except Exception:
        proxys = {}
    if proxys:
        for schluessel, wert in sorted(proxys.items()):
            z("  %s = %s" % (schluessel, wert))
    else:
        z("  keiner eingetragen")
    z()
    z("Offline-Ortsdatenbank")
    daten = _orte_daten()
    if daten:
        z("  %s vorhanden" % ORTE_DATEI.name)
        z("  %d Postleitzahlen, %d Ortsnamen, %d Punkte"
          % (len(daten.get("plz") or {}), len(daten.get("orte") or {}),
             len(daten.get("punkte") or [])))
    else:
        z("  FEHLT (%s)" % ORTE_DATEI)
    if zusatz:
        z()
        z("Netzwerktest (Suchbegriff „Bremen“)")
        for eintrag in zusatz:
            z("  " + eintrag)
    z()
    z("Letzte Protokollzeilen")
    eintraege = protokoll_lesen(30)
    if eintraege:
        for eintrag in eintraege:
            z("  " + eintrag)
    else:
        z("  (noch keine)")
    return "\n".join(zeilen)


def diagnose_netz(timeout=8.0):
    """Alle Suchdienste einmal mit kurzem Timeout testen."""
    ergebnisse = []
    for name, suche in (
            ("Offline", lambda: _offline_suche("Bremen")),
            ("Nominatim", lambda: _nominatim_suche("Bremen", timeout=timeout)),
            ("Photon", lambda: _photon_suche("Bremen", timeout=timeout)),
            ("Open-Meteo", lambda: _openmeteo_suche("Bremen", timeout=timeout))):
        start = time.monotonic()
        try:
            treffer = suche()
            dauer = time.monotonic() - start
            if treffer:
                ergebnisse.append("%s: OK %.4f, %.4f (%.1f s)"
                                  % (name, treffer[0], treffer[1], dauer))
            else:
                ergebnisse.append("%s: kein Treffer (%.1f s)" % (name, dauer))
        except Exception as e:
            dauer = time.monotonic() - start
            ergebnisse.append("%s: FEHLER %s (%.1f s)" % (name, e, dauer))
    return ergebnisse


# ------------------------------------------------------------------ Version
# Programmversion (bei jedem Release anheben) und das öffentliche
# GitHub-Repository, in dem die Releases samt Setup liegen. Die Startseite
# vergleicht diese Version mit dem neuesten Release und weist auf eine
# neuere Fassung hin.
GITHUB_REPO = "josgot245/cardmaster-ls"
RELEASES_SEITE = "https://github.com/%s/releases" % GITHUB_REPO


# --------------------------------------------------------- Speicherorte
# Standard ist der Datenordner (Dokumente\CardMaster LS). Abweichende
# Ordner fuer .ddd-Downloads und Spesenzettel-PDFs werden in
# einstellungen.json gemerkt. Abrechnungsstand, Ortscache und
# Einstellungen selbst bleiben immer im Datenordner.

def _atomar_schreiben(pfad, text):
    """Text atomar schreiben und die vorherige Fassung als .bak sichern.

    Zuerst wird in eine .tmp-Datei geschrieben und diese auf den Datentraeger
    gespuelt; erst danach ersetzt sie die bisherige Datei. Die vorherige
    Fassung bleibt als .bak erhalten, sofern sie lesbares JSON war. Ein
    Absturz oder Stromausfall mitten im Schreiben kann so keine halbe Datei
    hinterlassen; _json_laden greift notfalls auf die .bak-Fassung zurueck.
    """
    pfad = Path(pfad)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    temp = pfad.with_name(pfad.name + ".tmp")
    try:
        with open(temp, "w", encoding="utf-8", newline="") as datei:
            datei.write(text)
            datei.flush()
            try:
                os.fsync(datei.fileno())
            except OSError:
                pass
        if pfad.exists():
            try:
                bisher = json.loads(pfad.read_text(encoding="utf-8"))
                gueltig = isinstance(bisher, dict)
            except (OSError, ValueError):
                gueltig = False
            if gueltig:
                try:
                    shutil.copy2(pfad, pfad.with_name(pfad.name + ".bak"))
                except OSError:
                    pass
        os.replace(temp, pfad)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _json_laden(pfad):
    """JSON laden; bei Defekt automatisch die .bak-Fassung versuchen."""
    pfad = Path(pfad)
    for kandidat in (pfad, pfad.with_name(pfad.name + ".bak")):
        try:
            daten = json.loads(kandidat.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(daten, dict):
            return daten
    return {}


def lade_einstellungen():
    """Gespeicherte Einstellungen als dict (leer, wenn keine Datei)."""
    return _json_laden(EINSTELLUNGEN_DATEI)


def speichere_einstellungen(werte):
    """Einstellungen in den Datenordner schreiben."""
    try:
        _atomar_schreiben(
            EINSTELLUNGEN_DATEI,
            json.dumps(werte, ensure_ascii=False, indent=2) + "\n")
    except OSError as e:
        raise OSError("Einstellungen konnten nicht gespeichert werden: %s" % e)


def _ordner(schluessel, standard):
    """Ordner aus den Einstellungen; bei Fehlern der Standardordner."""
    wert = str(lade_einstellungen().get(schluessel) or "").strip()
    if not wert:
        return standard
    pfad = Path(wert).expanduser()
    try:
        pfad.mkdir(parents=True, exist_ok=True)
        probe = pfad / ".schreibtest"
        probe.touch()
        probe.unlink()
        return pfad
    except OSError:
        return standard


def ddd_ordner():
    """Ordner fuer die .ddd-Downloads der Fahrerkarte."""
    return _ordner("ddd_ordner", DATA_DIR)


def pdf_ordner():
    """Ordner fuer die erzeugten Spesenzettel-PDFs."""
    return _ordner("pdf_ordner", DATA_DIR)


def setze_ordner(schluessel, pfad):
    """Speicherort dauerhaft aendern; leerer Pfad = Standardordner."""
    if schluessel not in ("ddd_ordner", "pdf_ordner"):
        raise ValueError("Unbekannter Speicherort: %s" % schluessel)
    werte = lade_einstellungen()
    if pfad:
        ziel = Path(pfad).expanduser()
        try:
            ziel.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise OSError("Ordner kann nicht angelegt werden: %s" % e)
        werte[schluessel] = str(ziel.resolve())
    else:
        werte.pop(schluessel, None)
    speichere_einstellungen(werte)
    return ddd_ordner() if schluessel == "ddd_ordner" else pdf_ordner()


def formular_offset():
    """Kalibrierung des Formular-Overlays als (x, y) in Pixeln.

    Positiv = nach rechts/unten. Wird in den Einstellungen gespeichert
    (formular_offset) und beim Zeichnen auf das gescannte Formular addiert.
    """
    werte = lade_einstellungen().get("formular_offset")
    if not isinstance(werte, dict):
        return 0.0, 0.0
    try:
        x = float(werte.get("x", 0.0))
        y = float(werte.get("y", 0.0))
    except (TypeError, ValueError):
        return 0.0, 0.0
    if not (math.isfinite(x) and math.isfinite(y)):
        return 0.0, 0.0
    return (max(-200.0, min(200.0, x)), max(-200.0, min(200.0, y)))


def setze_formular_offset(x, y):
    """Kalibrierung des Formular-Overlays speichern (0, 0 = Standard)."""
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        raise ValueError("X- und Y-Offset müssen Zahlen sein.")
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("X- und Y-Offset müssen endliche Zahlen sein.")
    if not (-200.0 <= x <= 200.0 and -200.0 <= y <= 200.0):
        raise ValueError("X- und Y-Offset müssen zwischen -200 und 200 "
                         "Pixeln liegen.")
    werte = lade_einstellungen()
    if x == 0 and y == 0:
        werte.pop("formular_offset", None)
    else:
        werte["formular_offset"] = {"x": x, "y": y}
    speichere_einstellungen(werte)
    return (0.0, 0.0) if (x == 0 and y == 0) else (x, y)


# --------------------------------------------------------- Kartenleser
# Bei mehreren angeschlossenen Lesern kann ein bestimmter gemerkt werden.
# Leerer Wert bedeutet: automatisch den ersten Leser mit Karte verwenden.

def kartenleser_name():
    """Gemerkter Kartenleser (Name) oder '' für automatische Wahl."""
    return str(lade_einstellungen().get("kartenleser") or "").strip()


def setze_kartenleser(name):
    """Kartenleser dauerhaft merken; leerer Name = automatische Wahl."""
    werte = lade_einstellungen()
    if name:
        werte["kartenleser"] = str(name)
    else:
        werte.pop("kartenleser", None)
    speichere_einstellungen(werte)
    return kartenleser_name()


# --------------------------------------------------------- Update-Prüfung

def _versions_teile(text):
    """Versionsnummer in Zahlen umwandeln: 'v1.4.5' -> (1, 4, 5)."""
    zahlen = re.findall(r"\d+", text or "")
    return tuple(int(z) for z in zahlen[:4]) or (0,)


def update_verfuegbar(neu, alt=VERSION):
    """True, wenn 'neu' eine höhere Version als 'alt' ist."""
    return _versions_teile(neu) > _versions_teile(alt)


def _datum_anzeigen(iso):
    """ISO-Zeitstempel ('2026-11-16T20:51:47Z') als '16.11.2026'."""
    if not iso:
        return ""
    try:
        text = str(iso).replace("Z", "+00:00")
        return datetime.fromisoformat(text).astimezone().strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        return ""


def _groesse_anzeigen(bytes_):
    """Byte-Groesse als lesbaren Text: 27914289 -> '26,6 MB'."""
    try:
        wert = float(bytes_)
    except (TypeError, ValueError):
        return ""
    if wert <= 0:
        return ""
    if wert >= 1024 * 1024:
        return ("%.1f MB" % (wert / (1024 * 1024))).replace(".", ",")
    return ("%.0f KB" % (wert / 1024)).replace(".", ",")


def hole_neueste_version(timeout=6.0):
    """Neueste Veröffentlichung des GitHub-Repositories abfragen.

    Rückgabe: dict mit 'version' (z. B. 'v1.4.6'), 'seite' (Webadresse der
    Veröffentlichung), 'datum' (Veröffentlichungsdatum, ISO) und 'dateien'
    (Namen der Anhänge). Zusätzlich 'setup' mit Name, Groesse (Byte) und
    'groesse_text' des Setup-Anhangs, sofern vorhanden. Wirft bei
    Verbindungsfehlern eine Ausnahme.
    """
    url = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
    daten = _url_json(url, timeout, kopf={
        "User-Agent": "CardMaster LS %s" % VERSION,
        "Accept": "application/vnd.github+json"})
    version = str(daten.get("tag_name") or daten.get("name") or "").strip()
    anhaenge = daten.get("assets") or []
    setup = None
    for a in anhaenge:
        name = a.get("name") or ""
        if name.lower().endswith(".exe"):
            setup = {
                "name": name,
                "groesse": a.get("size") or 0,
                "groesse_text": _groesse_anzeigen(a.get("size")),
            }
            break
    if setup is None and anhaenge:
        a = anhaenge[0]
        setup = {
            "name": a.get("name") or "",
            "groesse": a.get("size") or 0,
            "groesse_text": _groesse_anzeigen(a.get("size")),
        }
    return {
        "version": version,
        "seite": daten.get("html_url") or RELEASES_SEITE,
        "datum": daten.get("published_at") or daten.get("created_at") or "",
        "dateien": [a.get("name", "") for a in anhaenge],
        "setup": setup,
    }


def pruefe_update(timeout=6.0):
    """Update prüfen.

    Rückgabe: (info, fehler). Ist eine neuere Version vorhanden, steht in
    info ein dict (siehe hole_neueste_version); sonst ist info None.
    Schlägt die Abfrage fehl (z. B. keine Internetverbindung), steht in
    fehler ein Text.
    """
    try:
        info = hole_neueste_version(timeout=timeout)
    except Exception as e:
        return None, str(e)
    if info and update_verfuegbar(info["version"]):
        return info, None
    return None, None


def update_pruefen_aktiv():
    """Einstellung: beim Start nach Updates suchen (Standard: ja)."""
    return bool(lade_einstellungen().get("update_pruefen", True))


def setze_update_pruefen(aktiv):
    """Automatische Update-Prüfung ein- oder ausschalten."""
    werte = lade_einstellungen()
    werte["update_pruefen"] = bool(aktiv)
    speichere_einstellungen(werte)


# ----------------------------------------------------------- Formulargeometrie
# Der Scan wurde mit scale=3 analysiert: 3 Pixel = 1 Punkt (PDF 595 x 842).
PX = 3.0
PAGE_W, PAGE_H = 595.0, 842.0

# y-Positionen der 27 Tabellenlinien -> 26 Zeilen pro Blatt
LINES = [251, 317, 383, 449, 514, 581, 647, 713, 779, 845, 911, 978,
         1043, 1110, 1176, 1242, 1308, 1374, 1440, 1506, 1573, 1638,
         1704, 1772, 1836, 1903, 1970]
ZEILEN_PRO_BLATT = len(LINES) - 1

X_DATUM_C = 150.0    # Mitte der Datumsspalte
X_UHR_C = 224.5       # Mitte der Uhrspalte
X_ANLASS = 275.0      # linker Rand "Reiseanlass und Reiseweg"
X_STD_R = 832.0       # rechter Rand der Spalte "Std."
# "Reiseanlass und Reiseweg" reicht bis ca. Pixel 748 (Spaltenlinie im Scan);
# laengere Texte werden automatisch verkleinert statt ueber die Linie zu laufen
MAX_ANLASS_BREITE = 465.0

FONT = "Helvetica"
FONT_GROSS = 8.0
FONT_KLEIN = 7.0


# ------------------------------------------------------------------ Hilfsfunktionen

def _fmt(d):
    return d.strftime("%d.%m.%Y")


def dauer_exakt(start, end):
    """Exakte Dauer 'h:mm' (Sekunden bleiben unberuecksichtigt)."""
    minuten = int((end - start).total_seconds() // 60)
    return "%d:%02d" % (minuten // 60, minuten % 60)


def abrechnungsperiode(tag):
    """Abrechnungszeitraum (16. des Vormonats - 15. des Monats) zu einem Tag."""
    if tag.day >= 16:
        start = date(tag.year, tag.month, 16)
        jahr, monat = (tag.year + 1, 1) if tag.month == 12 else (tag.year, tag.month + 1)
        ende = date(jahr, monat, 15)
    else:
        ende = date(tag.year, tag.month, 15)
        jahr, monat = (tag.year - 1, 12) if tag.month == 1 else (tag.year, tag.month - 1)
        start = date(jahr, monat, 16)
    return start, ende


# ------------------------------------------------------------------ Ortsnamen
# GNSS-Koordinaten der Karte werden ueber OpenStreetMap (Nominatim) in
# Ortsnamen uebersetzt. Jede Koordinate wird nur einmal erfragt und das
# Ergebnis dauerhaft in ortscache.json gespeichert (leere Ergebnisse werden
# ebenfalls gespeichert, Netzwerkfehler nicht). Ohne Internet werden
# ersatzweise die Koordinaten angezeigt.

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"
PHOTON_SEARCH = "https://photon.komoot.io/api/"   # zweiter Suchdienst
OPENMETEO_SEARCH = "https://geocoding-api.open-meteo.com/v1/search"  # dritter

# Groesseres Timeout: bei langsamen Verbindungen/FirmenProxy braucht der
# TLS-Handshake laenger als die frueheren 12 Sekunden.
SUCH_TIMEOUT = 20.0

_ORT_LOCK = threading.Lock()      # schuetzt Cache-Datei vor Parallelzugriff


def _ssl_kontext():
    """SSL-Kontext: Windows-Zertifikatsspeicher + aktuelles CA-Bundle.

    Der Browser vertraut Zertifikate über den Windows-Speicher. Python
    bringt im PyInstaller-Bundle keinen eigenen Speicher mit; hier werden
    deshalb beide Quellen kombiniert. Das löst „unable to get local issuer
    certificate“ auf Geräten mit FirmenProxy/fehlenden Root-Zertifikaten.
    """
    kontext = ssl.create_default_context()
    try:
        kontext.load_default_certs()      # Windows: CA/ROOT/STORE
    except Exception:
        pass
    if _CERTIFI_DATEI:
        try:
            kontext.load_verify_locations(cafile=_CERTIFI_DATEI)
        except Exception:
            pass
    return kontext


def _url_json(url, timeout, kopf=None):
    """JSON von einer HTTPS-URL holen (mit robustem SSL-Kontext).

    ``kopf`` erlaubt zusätzliche/abweichende Header (z. B. den User-Agent
    der GitHub-API). Der SSL-Kontext ist für alle HTTPS-Aufrufe identisch.
    """
    header = {
        "User-Agent": "CardMasterLS/1.1 (Spesenzettel aus der Fahrerkarte)"}
    if kopf:
        header.update(kopf)
    anfrage = urllib.request.Request(url, headers=header)
    with urllib.request.urlopen(
            anfrage, timeout=timeout, context=_ssl_kontext()) as antwort:
        return json.loads(antwort.read().decode("utf-8"))


# ------------------------------------------------ Ortsdatenbank (offline)
# Mitgelieferte Daten deutscher Orte und Postleitzahlen (Quelle: GeoNames,
# CC BY 4.0). Sie loest den Heimatort auch ohne Internet, ohne Zertifikate
# und ohne Proxy auf. Erst wenn dort nichts passt, werden die Online-
# Dienste gefragt.
# Aufbau: {"plz": {"27624": [lat, lon]},
#          "orte": {"bexhoevede": [lat, lon, "Bexhövede"]},
#          "punkte": [[lat, lon, "Bexhövede"], ...]}

_ORTE_CACHE = None
_ORTE_LOCK = threading.Lock()
_PUNKTE_CACHE = None


def _orte_daten():
    """Offline-Ortsdatenbank einmalig laden (None, wenn sie fehlt)."""
    global _ORTE_CACHE
    if _ORTE_CACHE is not None:
        return _ORTE_CACHE or None
    with _ORTE_LOCK:
        if _ORTE_CACHE is not None:
            return _ORTE_CACHE or None
        daten = {}
        try:
            daten = json.loads(ORTE_DATEI.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            daten = {}
        _ORTE_CACHE = daten if isinstance(daten, dict) else {}
    return _ORTE_CACHE or None


def _normalisiere_ort(text):
    """Ortsnamen vergleichbar machen (Kleinschreibung, Umlaute, Zeichen)."""
    text = (text or "").strip().casefold()
    text = (text.replace("ä", "ae").replace("ö", "oe")
                .replace("ü", "ue").replace("ß", "ss"))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(z for z in text if not unicodedata.combining(z))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _offline_suche(text, timeout=None):
    """Ort/PLZ ohne Netz in Koordinaten uebersetzen.

    Reihenfolge: fuenfstellige PLZ, ganzer Text, dann einzelne Woerter
    (laengste zuerst). Liefert (lat, lon) oder None. ``timeout`` wird nur
    aus Kompatibilitaet zu den Online-Diensten angenommen.
    """
    daten = _orte_daten()
    if not daten:
        return None
    roh = (text or "").strip()
    treffer = re.search(r"\b(\d{5})\b", roh)
    if treffer:
        eintrag = (daten.get("plz") or {}).get(treffer.group(1))
        if eintrag:
            return float(eintrag[0]), float(eintrag[1])
    orte = daten.get("orte") or {}
    normal = _normalisiere_ort(roh)
    if normal in orte:
        eintrag = orte[normal]
        return float(eintrag[0]), float(eintrag[1])
    woerter = sorted((w for w in normal.split() if len(w) >= 3),
                     key=len, reverse=True)
    for wort in woerter:
        if wort in orte:
            eintrag = orte[wort]
            return float(eintrag[0]), float(eintrag[1])
    return None


def _offline_punkte():
    """Alle bekannten Punkte (lat, lon, Name) fuer die Rueckwaertssuche."""
    global _PUNKTE_CACHE
    if _PUNKTE_CACHE is not None:
        return _PUNKTE_CACHE or None
    # Erst die Daten laden (eigene Sperre), dann den Punkte-Cache bauen.
    # Nicht _orte_daten() innerhalb der Sperre aufrufen: threading.Lock
    # ist nicht wiedereintrittsfaehig und wuerde blockieren.
    daten = _orte_daten() or {}
    with _ORTE_LOCK:
        if _PUNKTE_CACHE is not None:
            return _PUNKTE_CACHE or None
        punkte = []
        for eintrag in daten.get("punkte") or []:
            try:
                lat, lon = float(eintrag[0]), float(eintrag[1])
                name = str(eintrag[2])
            except (IndexError, TypeError, ValueError):
                continue
            punkte.append((lat, lon, name))
        _PUNKTE_CACHE = punkte
    return _PUNKTE_CACHE or None


def _offline_reverse(lat, lon, max_km=25.0):
    """Naechsten bekannten Ort zu einer Koordinate aus der Offline-Datenbank."""
    punkte = _offline_punkte()
    if not punkte:
        return None
    bester, beste_km = None, None
    for plat, plon, name in punkte:
        km = _km_abstand(lat, lon, plat, plon)
        if beste_km is None or km < beste_km:
            bester, beste_km = name, km
            if km < 0.5:      # praktisch identisch, frueher abbrechen
                break
    if bester is None or beste_km > max_km:
        return None
    return bester


def _lade_ortscache():
    return _json_laden(ORTSCACHE_DATEI)


def _speichere_ortscache(cache):
    try:
        _atomar_schreiben(
            ORTSCACHE_DATEI,
            json.dumps(cache, indent=1, sort_keys=True, ensure_ascii=False))
    except OSError:
        pass


def _nominatim(lat, lon, timeout=SUCH_TIMEOUT):
    """Eine Anfrage an Nominatim. Rueckgabe: Ortsname oder None (nicht
    gefunden). Erhaelt Netzwerkfehler als Ausnahme."""
    url = NOMINATIM_URL + "?" + urllib.parse.urlencode({
        "format": "jsonv2", "lat": "%.5f" % lat, "lon": "%.5f" % lon,
        "zoom": 10, "accept-language": "de"})
    ergebnis = _url_json(url, timeout)
    if not isinstance(ergebnis, dict):
        return None
    adresse = ergebnis.get("address")
    if not isinstance(adresse, dict):
        adresse = {}
    name = None
    for feld in ("city", "town", "village", "municipality", "county",
                 "state", "name"):
        wert = adresse.get(feld) or ergebnis.get(feld)
        if isinstance(wert, str) and wert.strip():
            name = wert.strip()
            break
    cc = adresse.get("country_code") or ergebnis.get("country_code") or ""
    if name and cc and cc.upper() != "DE":
        name = "%s (%s)" % (name, cc.upper())
    return name


def _nominatim_suche(text, timeout=SUCH_TIMEOUT):
    """Ort/PLZ über die Nominatim-Suche in Koordinaten übersetzen."""
    url = NOMINATIM_SEARCH + "?" + urllib.parse.urlencode({
        "q": text, "format": "jsonv2", "limit": 1,
        "addressdetails": 1, "zoom": 10, "accept-language": "de"})
    ergebnis = _url_json(url, timeout)
    if not isinstance(ergebnis, list) or not ergebnis:
        return None
    treffer = ergebnis[0]
    if not isinstance(treffer, dict):
        return None
    try:
        return float(treffer["lat"]), float(treffer["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def _photon_suche(text, timeout=SUCH_TIMEOUT):
    """Zweiter Suchdienst (Photon/Komoot) als Fallback.

    Liefert GeoJSON; die Koordinaten stehen als [lon, lat] in ``features``.
    """
    url = PHOTON_SEARCH + "?" + urllib.parse.urlencode({
        "q": text, "limit": 1, "lang": "de"})
    ergebnis = _url_json(url, timeout)
    if not isinstance(ergebnis, dict):
        return None
    merkmale = ergebnis.get("features")
    if not isinstance(merkmale, list) or not merkmale:
        return None
    geometrie = (merkmale[0] or {}).get("geometry") or {}
    koordinaten = geometrie.get("coordinates")
    if not isinstance(koordinaten, list) or len(koordinaten) < 2:
        return None
    try:
        return float(koordinaten[1]), float(koordinaten[0])
    except (TypeError, ValueError):
        return None


def _openmeteo_suche(text, timeout=SUCH_TIMEOUT):
    """Dritter Suchdienst (Open-Meteo) als weiterer Fallback.

    Die Antwort enthält ``results`` mit ``latitude`` und ``longitude``.
    Benötigt keinen API-Schlüssel.
    """
    url = OPENMETEO_SEARCH + "?" + urllib.parse.urlencode({
        "name": text, "count": 1, "language": "de", "format": "json"})
    ergebnis = _url_json(url, timeout)
    if not isinstance(ergebnis, dict):
        return None
    treffer = ergebnis.get("results")
    if not isinstance(treffer, list) or not treffer:
        return None
    eintrag = treffer[0] or {}
    try:
        return float(eintrag["latitude"]), float(eintrag["longitude"])
    except (KeyError, TypeError, ValueError):
        return None


def heimatort_aufloesen(text, log=None):
    """Heimatort/Wohnort (Text oder 'lat, lon') -> (lat, lon).

    Typische Eingaben sind ein Ortsname („Bexhövede“), eine PLZ mit Ort
    („27612 Bexhövede“) oder direkt Koordinaten. Das Ergebnis wird
    dauerhaft in ortscache.json gespeichert (Schlüssel „heim:…“), damit
    die Suche nur einmal nötig ist. Ohne Treffer/ohne Netz: None.
    """
    text = (text or "").strip()
    if not text:
        return None

    m = re.fullmatch(
        r"(-?\d{1,2}[.,]\d+)\s*[,;]\s*(-?\d{1,3}[.,]\d+)", text)
    if m:
        try:
            return (float(m.group(1).replace(",", ".")),
                    float(m.group(2).replace(",", ".")))
        except ValueError:
            pass

    key = "heim:" + text.lower()
    with _ORT_LOCK:
        cache = _lade_ortscache()
        if key in cache:
            wert = cache[key]
            if not wert:
                return None
            try:
                lat, lon = wert.split(",")
                return float(lat), float(lon)
            except (ValueError, TypeError):
                return None
        treffer = None
        fehler = None
        # Zuerst die mitgelieferte Offline-Datenbank (funktioniert immer),
        # danach drei unabhaengige Online-Dienste. Bei Netzwerkfehlern
        # (z. B. Handshake-Timeout) wird der naechste Dienst versucht.
        for name, suche in (("Offline", _offline_suche),
                            ("Nominatim", _nominatim_suche),
                            ("Photon", _photon_suche),
                            ("Open-Meteo", _openmeteo_suche)):
            try:
                treffer = suche(text)
                fehler = None
                if treffer is not None:
                    break
            except Exception as e:
                fehler = e
                if log:
                    log("%s für „%s“ nicht erreichbar (%s)"
                        % (name, text, e))
            if treffer is None and log and fehler is None:
                log("%s fand „%s“ nicht." % (name, text))
        if fehler is not None:
            # Alle Dienste mit Netzwerkfehler -> nichts cachen, damit ein
            # spaeterer Versuch (z. B. nach Proxy-Korrektur) wieder läuft.
            raise fehler
        if treffer is None:
            cache[key] = ""
            _speichere_ortscache(cache)
            if log:
                log("Heimatort „%s“ wurde nicht gefunden." % text)
            return None
        cache[key] = "%.6f,%.6f" % treffer
        _speichere_ortscache(cache)
    if log:
        log("Heimatort: %s -> %.4f, %.4f" % (text, treffer[0], treffer[1]))
    return treffer


def heimat_anzeigename(text, heim=None, log=None):
    """Kurzen Ortsnamen für das Formular aus der Heimatort-Eingabe.

    „Dorfstraße-Ost 6, 27624 Geestland“ -> „Geestland“.
    „27624 Geestland“ -> „Geestland“. „Bexhövede“ bleibt „Bexhövede“.
    Bei reinen Koordinaten wird der Ort rückwärts gesucht.
    """
    text = (text or "").strip()
    if not text:
        return ""
    m = re.search(r"\b\d{5}\s+([^,;]+)", text)
    if m:
        return m.group(1).strip()
    if re.fullmatch(
            r"-?\d{1,2}[.,]\d+\s*[,;]\s*-?\d{1,3}[.,]\d+", text):
        if heim is not None:
            # Erst offline suchen; nur wenn dort nichts in der Nähe liegt,
            # den Online-Dienst fragen.
            name = _offline_reverse(heim[0], heim[1], max_km=10.0)
            if name is None:
                try:
                    name = _nominatim(heim[0], heim[1])
                except Exception as e:
                    if log:
                        log("Ortsname für den Heimatort nicht ermittelbar (%s)"
                            % e)
                    name = None
            if name:
                return name
        return "%.2f, %.2f" % (heim if heim else (0.0, 0.0))
    if "," in text:
        teile = [t.strip() for t in text.split(",") if t.strip()]
        for teil in reversed(teile):
            if not re.search(r"\d", teil):
                return teil
        return teile[-1]
    return text


def orte_aufloesen(touren, log=None, nur_cache=False):
    """Ortsnamen fuer alle Start-/Ziel-Orte der Fahrten ermitteln.

    Traegt 'start_ort' und 'end_ort' in jede Fahrt ein (Name oder None).
    Bereits bekannte Koordinaten kommen aus dem Cache; fuer fehlende wird
    hoechstens eine Anfrage pro 1,1 s gestellt (Nutzungsbedingungen von
    Nominatim). Netzwerkfehler werden still ignoriert.

    nur_cache=True fuellt nur die bereits bekannten Namen ein und stellt
    keine Netzwerkanfragen (fuer die schnelle Tabellenanzeige).

    Die Funktion ist gegen gleichzeitige Aufrufe (Hintergrundsuche der
    Fenster-Oberflaeche + PDF-Erstellung) gesperrt.
    """
    with _ORT_LOCK:
        cache = _lade_ortscache()
        anfragen = {}      # Koordinate -> (lat, lon), in Reihenfolge
        for t in touren:
            for seite in ("start", "end"):
                lat = t.get(seite + "_lat")
                lon = t.get(seite + "_lon")
                if lat is None:
                    t[seite + "_ort"] = None
                    continue
                key = "%.3f,%.3f" % (lat, lon)
                if key in cache:
                    t[seite + "_ort"] = cache[key] or None
                else:
                    t[seite + "_ort"] = None
                    anfragen.setdefault(key, (lat, lon))
        if not anfragen or nur_cache:
            return
        for key, (lat, lon) in anfragen.items():
            # Ganz nah an einem bekannten Ort (< 3 km): offline reicht.
            name = _offline_reverse(lat, lon, max_km=3.0)
            quelle = "Offline"
            if name is None:
                try:
                    time.sleep(1.1)      # Nutzungsbedingungen von Nominatim
                    name = _nominatim(lat, lon)
                    quelle = "Nominatim"
                except Exception as e:
                    # Netzwerk-/Zertifikatsfehler: naechsten Ort offline
                    # suchen, damit der Spesenzettel trotzdem entsteht.
                    name = _offline_reverse(lat, lon, max_km=30.0)
                    quelle = "Offline (Ersatz)"
                    if name is None:
                        if log:
                            log("Ortsname für %s nicht ermittelbar (%s)"
                                % (key, e))
                        continue   # spaeter erneut versuchen
            if log and name:
                log("Ort ermittelt: %s (%s, %s)" % (name, key, quelle))
            cache[key] = name or ""
            for t in touren:
                for seite in ("start", "end"):
                    if t.get(seite + "_lat") is None:
                        continue
                    if "%.3f,%.3f" % (t[seite + "_lat"],
                                      t[seite + "_lon"]) == key:
                        t[seite + "_ort"] = name
        _speichere_ortscache(cache)


def ortstext(tour, seite):
    """Anzeigetext fuer 'start' oder 'end' einer Fahrt: Ortsname,
    sonst die Koordinaten, sonst leer."""
    name = tour.get(seite + "_ort")
    if name:
        return name
    lat = tour.get(seite + "_lat")
    if lat is None:
        return ""
    return "%.2f, %.2f" % (lat, tour.get(seite + "_lon", 0.0))


def _fahrzeug_fuer_tour(tour, fahrzeuge):
    """Kennzeichen ueber die Nutzungszeitraeume der EF 0505 ermitteln.

    Eine Fahrt beginnt mit dem Einstecken der Karte — dieser Zeitpunkt
    liegt im Nutzungszeitraum genau des damals genutzten Fahrzeugs.
    Ergibt das keinen Treffer, werden ersatzweise die Odometer-Bereiche
    verglichen.
    """
    treffer = set()
    for reg, _nation, _odo_a, _odo_e, first, last, _fin in fahrzeuge:
        if reg and (first <= tour["start"] <= last
                    or first <= tour["end"] <= last):
            treffer.add(reg)
    if len(treffer) == 1:
        return treffer.pop()
    if treffer:
        return "/".join(sorted(treffer))

    treffer = set()
    for reg, _nation, odo_a, odo_e, _first, _last, _fin in fahrzeuge:
        if reg and odo_a <= tour["km1"] and odo_e >= tour["km0"]:
            treffer.add(reg)
    if len(treffer) == 1:
        return treffer.pop()
    if not treffer:
        return ""
    return "/".join(sorted(treffer))


def _tour_fahrzeugdaten(tour, fahrzeuge):
    """Kennzeichen und km einer Tour aus den Nutzungszeitraeumen (EF 0505).

    Wird die Karte am selben Tag fuer mehrere Fahrzeuge genutzt und sind die
    Luecken klein, fasst build_tours die Fahrten zu einer Tour zusammen.
    Dann zaehlen alle ueberlappenden Nutzungszeitraeume: Kennzeichen
    kombiniert (z. B. 'HB LS493/HB LS701') und km als Summe der
    Odometer-Differenzen. Ohne passende Nutzung bleibt es beim bisherigen
    Verfahren ueber Start/Ende bzw. Odometerbereiche.
    """
    treffer = [f for f in fahrzeuge
               if f[0] and f[4] <= tour["end"] and f[5] >= tour["start"]]
    if not treffer:
        return (_fahrzeug_fuer_tour(tour, fahrzeuge),
                max(0, tour["km1"] - tour["km0"]))
    regs = sorted({f[0] for f in treffer})
    km = sum(max(0, f[3] - f[2]) for f in treffer)
    return "/".join(regs), km


def lade_ddd(pfad):
    """.ddd-Download auswerten. Rueckgabe: dict mit Karten- und Fahrtdaten."""
    pfad = Path(pfad)
    daten = pfad.read_bytes()
    kartennummer = vorname = nachname = None
    gueltig_bis = letzter_download = None
    hat_g2 = False

    for ef, typ, chunk in spesen_daten.blocks(daten):
        if ef == 0x0520 and kartennummer is None:
            if typ not in (0, 2):
                continue
            kartennummer = chunk[1:17].decode("ascii", "replace").strip()
            vorname = spesen_daten.as_text(chunk[101:137])
            nachname = spesen_daten.as_text(chunk[65:101])
            try:
                gueltig_bis = datetime.fromtimestamp(
                    int.from_bytes(chunk[61:65], "big"), tz=timezone.utc).date()
            except (ValueError, OSError, OverflowError):
                gueltig_bis = None
        elif ef == 0x050E and letzter_download is None:
            if typ not in (0, 2):
                continue
            try:
                letzter_download = datetime.fromtimestamp(
                    int.from_bytes(chunk, "big"), tz=timezone.utc)
            except (ValueError, OSError, OverflowError):
                pass
        if typ == 2:
            hat_g2 = True

    if not kartennummer:
        raise ValueError(
            "In %s wurde keine Fahrerkarten-Identifikation (EF 0520) "
            "gefunden. Ist das ein Fahrerkarten-Download (.ddd)?" % pfad.name)

    fahrzeuge = spesen_daten.read_vehicles(pfad)
    places = spesen_daten.read_places(pfad)
    grenzen = spesen_daten.read_border_crossings(pfad)
    touren = spesen_daten.build_tours(places)
    for t in touren:
        s = t["start"].astimezone(spesen_daten.BERLIN)
        e = t["end"].astimezone(spesen_daten.BERLIN)
        t["tag"] = s.date()
        t["beginn"] = s.strftime("%H:%M")
        t["ende"] = e.strftime("%H:%M")
        t["fahrzeug"], t["km"] = _tour_fahrzeugdaten(t, fahrzeuge)
        t["dauer"] = dauer_exakt(t["start"], t["end"])
        t["start_ort"] = t["end_ort"] = None
        t["laender"] = laender_fuer_zeitraum(
            t["start"], t["end"], grenzen, places)

    name = ("%s %s" % (vorname, nachname)).strip()
    return {
        "pfad": pfad,
        "kartennummer": kartennummer,
        "vorname": vorname or "",
        "nachname": nachname or "",
        "name": name,
        "gueltig_bis": gueltig_bis,
        "letzter_download": letzter_download,
        "gen2": hat_g2,
        "touren": touren,
        "grenzen": grenzen,
        "aktivitaet": spesen_daten.read_activity(pfad),
        "ereignisse": spesen_daten.read_events(pfad),
        "stoerungen": spesen_daten.read_faults(pfad),
        "fahrzeuge": sorted({f[0] for f in fahrzeuge if f[0]}),
        "fahrzeugnutzungen": fahrzeuge,
    }


def neue_fahrten(touren, letzte_zeile_iso):
    """Fahrten nach dem bereits abgerechneten Tag."""
    if not letzte_zeile_iso:
        return list(touren)
    grenze = date.fromisoformat(letzte_zeile_iso)
    return [t for t in touren if t["tag"] > grenze]


def gruppiere_nach_periode(touren):
    """Fahrten chronologisch nach Abrechnungsperiode gruppieren."""
    gruppen = {}
    for t in touren:
        von, bis = abrechnungsperiode(t["tag"])
        gruppen.setdefault((von, bis), []).append(t)
    return sorted(gruppen.items())


# ------------------------------------------------------------------ Fernverkehr

ART_FAHRT = 3          # EF 0504: 0=Ruhe, 1=Bereitschaft, 2=Arbeit, 3=Fahrt


def _km_abstand(lat1, lon1, lat2, lon2):
    """Entfernung zweier Koordinaten in km (Haversine)."""
    p = math.pi / 180.0
    a = (math.sin((lat2 - lat1) * p / 2.0) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p)
         * math.sin((lon2 - lon1) * p / 2.0) ** 2)
    return 2.0 * 6371.0 * math.asin(math.sqrt(a))


def _lokal_versatz_minuten(tag):
    """UTC-Offset (Minuten) fuer einen Kalendertag in Europe/Berlin.

    Die Aktivitaetswechsel (EF 0504) speichern die Minuten seit
    Mitternacht in UTC. Fuer die Anzeige im Formular muessen sie auf
    Ortszeit umgerechnet werden (Sommerzeit +120, Winterzeit +60).
    """
    mittag = datetime.combine(tag, dtime(12, 0),
                              tzinfo=spesen_daten.BERLIN)
    versatz = mittag.utcoffset()
    return int(versatz.total_seconds() // 60)


def _arbeitsfenster(wechsel, ende_max=None):
    """Anwesenheitsfenster eines Tages aus den EF-0504-Wechseln.

    Rückgabe (beginn, ende) in Minuten (0..1440) oder None.
      beginn = erste Phase, die nicht Ruhe ist
      ende   = Beginn der abschließenden Ruhephase; läuft die Tätigkeit
               über Mitternacht, ist ende = 1440.
    Ein Tag mit nur einem Eintrag ist ein Fortschreibungs-/Füllwert ohne
    echte Aktivität und liefert None.

    ende_max begrenzt das Ende, wenn der letzte Zustand keine
    abschließende Ruhephase hat (typisch: Karte wird während der Arbeit
    gezogen). Dann ist der letzte Wechsel keine gemessene Endzeit; die
    Karte wurde aber zu diesem Zeitpunkt entnommen.
    """
    if not wechsel or len(wechsel) == 1:
        return None

    beginn = None
    for minute, art in wechsel:
        if art != 0:
            beginn = minute
            break
    if beginn is None:
        return None

    j = len(wechsel) - 1
    while j >= 0 and wechsel[j][1] == 0:
        j -= 1
    if j < 0:
        return None
    if j == len(wechsel) - 1:
        ende = 1440
    else:
        ende = wechsel[j + 1][0]
    if ende_max is not None and ende_max > beginn:
        ende = min(ende, ende_max)
    if ende <= beginn:
        return None
    return beginn, ende


def _wechsel_utc(tag, wechsel):
    """EF-0504-Minuten (UTC) in echte UTC-Zeitpunkte umrechnen."""
    basis = datetime.combine(tag, dtime(0, 0), tzinfo=timezone.utc)
    return [(basis + timedelta(minutes=minute), art)
            for minute, art in wechsel]


def _arbeitsfenster_utc(wechsel, ende_max=None):
    """Wie _arbeitsfenster, aber mit echten Zeitpunkten (DST-sicher).

    wechsel: Liste (datetime in UTC, Art), ende_max: optionaler UTC-Zeitpunkt.
    Rueckgabe (beginn, ende) als UTC-Zeitpunkte oder None.
    """
    if not wechsel or len(wechsel) == 1:
        return None
    beginn = None
    for zeit, art in wechsel:
        if art != 0:
            beginn = zeit
            break
    if beginn is None:
        return None
    j = len(wechsel) - 1
    while j >= 0 and wechsel[j][1] == 0:
        j -= 1
    if j < 0:
        return None
    basis = wechsel[0][0].replace(hour=0, minute=0, second=0, microsecond=0)
    tagesende = basis + timedelta(days=1)
    if j == len(wechsel) - 1:
        ende = tagesende
    else:
        ende = wechsel[j + 1][0]
    if ende_max is not None and ende_max > beginn:
        ende = min(ende, ende_max)
    if ende <= beginn:
        return None
    return beginn, ende


def _entnahme_zeiten(plaetze):
    """Zeitpunkt der letzten Kartenentnahme je Kalendertag (Ortszeit).

    Die EF-0506-Records (Typ 1 = entnommen) belegen, wann die Karte aus
    dem Tachographen kam. Der letzte Aktivitätswechsel eines Tages ist
    dagegen nur der letzte Zustandswechsel, keine Endzeit.
    """
    zeiten = {}
    for p in plaetze:
        if p.get("typ") != 1:
            continue
        lokal = p["zeit"].astimezone(spesen_daten.BERLIN)
        tag = lokal.date()
        if tag not in zeiten or lokal > zeiten[tag]:
            zeiten[tag] = lokal
    return zeiten


def _position_nahe(positionen, zeit, max_stunden=8.0):
    """Position, deren Zeitpunkt 'zeit' am nächsten liegt (oder None)."""
    if not positionen:
        return None
    p = min(positionen, key=lambda x: abs((x["zeit"] - zeit).total_seconds()))
    if abs((p["zeit"] - zeit).total_seconds()) > max_stunden * 3600:
        return None
    return p


def _position_standort(positionen, zeit, max_stunden=24.0):
    """Standort zu einem Zeitpunkt: letzte bekannte Position davor.

    Die Positionen werden nur bei Ereignissen (0506) und alle paar
    Stunden (0524) gespeichert. Der zuletzt gemeldete Punkt ist der
    Standort, an dem der Lkw zu 'zeit' steht. Ist er älter als
    max_stunden (z. B. nach einem Wochenende), wird ersatzweise die
    nächstgelegene Position verwendet.
    """
    if not positionen:
        return None
    davor = [p for p in positionen if p["zeit"] <= zeit]
    if davor:
        p = max(davor, key=lambda x: x["zeit"])
        if (zeit - p["zeit"]).total_seconds() <= max_stunden * 3600:
            return p
    return _position_nahe(positionen, zeit)


def _nacht_zuhause(von, bis, positionen, heim, radius_km, basis=None,
                   nacht_basis=None, log=None, befund=None):
    """Stand der Lkw in der Nacht am Heimatort?

    von/bis begrenzen die Nacht (Ende des Vortags, Beginn des Folgetags).
    Bevorzugt werden Steck-/Ziehpositionen (0506), sonst 3h-Positionen
    (0524). Rückgabe: True (zuhause), False (nicht zuhause), None
    (keine Position bekannt).

    Als „zuhause“ gilt die Nacht, wenn die Position zu einem dieser drei
    Bezüge passt:
      heim        – geokodierte Heimatadresse (kann bei kompletter Adresse
                    oder eingeschränktem System ungenau sein),
      basis       – häufigste Steck-/Ziehposition (Betriebshof),
      nacht_basis – häufigste Position in den Nachtstunden der ganzen Karte.
                    Das ist der verlässlichste Bezug: Dort steht der Lkw
                    regelmäßig abends/morgens, also zuhause bzw. auf Hof.
    """
    if heim is None:
        return None
    if bis < von:
        von, bis = bis, von
    mitte = von + (bis - von) / 2
    nah = [p for p in positionen
           if von - timedelta(hours=3) <= p["zeit"] <= bis + timedelta(hours=3)]
    if nah:
        steck = [p for p in nah if p.get("quelle") == "0506"]
        auswahl = steck or nah
        p = min(auswahl,
                key=lambda x: abs((x["zeit"] - mitte).total_seconds()))
    else:
        p = _position_nahe(positionen, mitte, max_stunden=36.0)
        if p is None:
            return None

    abstand_heim = _km_abstand(heim[0], heim[1], p["lat"], p["lon"])

    def merken(art):
        if befund is not None:
            befund.update({"lat": p["lat"], "lon": p["lon"],
                           "km": abstand_heim, "art": art})

    if abstand_heim <= radius_km:
        merken("Heimatort")
        return True
    for name, ref in (("Betriebshof", basis), ("Nachtstandort", nacht_basis)):
        if ref is not None and \
                _km_abstand(ref[0], ref[1], p["lat"], p["lon"]) <= radius_km:
            merken(name)
            return True
    merken("entfernt")
    if log:
        log("Nacht %s: Lkw bei %.3f, %.3f — %.1f km vom Heimatort "
            "(%.1f km Betriebshof, %.1f km Nachtstandort)"
            % (_fmt(von.date()), p["lat"], p["lon"], abstand_heim,
               _km_abstand(basis[0], basis[1], p["lat"], p["lon"])
               if basis else -1,
               _km_abstand(nacht_basis[0], nacht_basis[1], p["lat"], p["lon"])
               if nacht_basis else -1))
    return False


def _basis_position(plaetze):
    """Häufigste Steck-/Ziehposition (Betriebshof/Abstellplatz)."""
    zaehler = {}
    for p in plaetze:
        lat, lon = p.get("lat"), p.get("lon")
        if lat is None or lon is None:
            continue
        key = (round(lat, 2), round(lon, 2))
        zaehler[key] = zaehler.get(key, 0) + 1
    if not zaehler:
        return None
    return max(zaehler, key=zaehler.get)


def _nacht_basis_position(positionen, mindestens=2):
    """Häufigste Position in den Nachtstunden (18–6 Uhr) der ganzen Karte.

    Der Lkw steht abends und morgens regelmäßig am selben Ort – beim
    Fahrer zuhause oder auf dem Betriebshof. Dieser Bezug ist unabhängig
    von der Geokodierung der Heimatadresse und damit auch dann brauchbar,
    wenn die Adresssuche ungenaue Koordinaten liefert.
    """
    zaehler = {}
    for p in positionen:
        if p["zeit"].hour >= 18 or p["zeit"].hour < 6:
            lat, lon = p.get("lat"), p.get("lon")
            if lat is None or lon is None:
                continue
            key = (round(lat, 2), round(lon, 2))
            zaehler[key] = zaehler.get(key, 0) + 1
    if not zaehler:
        return None
    key, anzahl = max(zaehler.items(), key=lambda x: x[1])
    return key if anzahl >= mindestens else None


def _wochenend_luecken(zeilen):
    """Bewegungsfreie Samstage/Sonntage als leere Zeilen einfügen.

    So sind die Arbeitswochen im Formular optisch getrennt. Nur Wochenenden
    zwischen zwei Arbeitstagen werden eingefügt (nicht am Rand).
    """
    echt = {z["tag"]: z for z in zeilen if not z.get("leer")}
    if len(echt) < 2:
        return zeilen
    erster, letzter = min(echt), max(echt)
    neu, tag = [], erster
    while tag <= letzter:
        if tag in echt:
            neu.append(echt[tag])
        elif tag.weekday() >= 5 and erster < tag < letzter:
            neu.append({
                "tag": tag, "leer": True, "beginn": "", "ende": "",
                "dauer": "", "km": 0, "fahrzeug": "",
                "start_lat": None, "start_lon": None,
                "end_lat": None, "end_lon": None,
                "start_ort": None, "end_ort": None,
                "heimat_ort": None, "nur_weg": True,
            })
        tag += timedelta(days=1)
    return neu


def leere_raender_entfernen(zeilen):
    """Führende/abschließende Leerzeilen entfernen (z. B. bei Ergänzungen)."""
    start, ende = 0, len(zeilen)
    while start < ende and zeilen[start].get("leer"):
        start += 1
    while ende > start and zeilen[ende - 1].get("leer"):
        ende -= 1
    return zeilen[start:ende]


def _fahrzeug_fuer_tag(tag, touren):
    """Kennzeichen des/der Fahrzeuge, die an diesem Kalendertag genutzt wurden."""
    platten = []
    for t in touren:
        s = t["start"].astimezone(spesen_daten.BERLIN).date()
        e = t["end"].astimezone(spesen_daten.BERLIN).date()
        if s <= tag <= e and t.get("fahrzeug"):
            for reg in str(t["fahrzeug"]).split("/"):
                reg = reg.strip()
                if reg and reg not in platten:
                    platten.append(reg)
    if platten:
        return "/".join(sorted(platten))
    if not touren:
        return ""
    t = min(touren, key=lambda x: min(
        abs((x["start"].astimezone(spesen_daten.BERLIN).date() - tag).days),
        abs((x["end"].astimezone(spesen_daten.BERLIN).date() - tag).days)))
    return t.get("fahrzeug", "")


def _sauberes_kennzeichen(text):
    """Steuerzeichen aus einem Kennzeichen entfernen (nur fuer Anzeige)."""
    return re.sub(r"[\x00-\x1f\x7f]+", "", str(text or "")).strip()


def fahrzeug_abschnitte(tag, fahrzeuge):
    """Nutzungsabschnitte der EF 0505 an einem Kalendertag (Ortszeit).

    Liefert eine chronologische Liste von dicts mit:
      beginn, ende (HH:MM, Tagesende als 24:00), fahrzeug, fin, km,
      ganzer_zeitraum (True, wenn die Nutzung komplett an diesem Tag liegt),
      start/ende (datetime mit Zeitzone).
    Nutzungen, die ueber Mitternacht laufen, werden auf den Tag begrenzt.
    """
    if not fahrzeuge:
        return []
    tag_start = datetime.combine(tag, dtime(0, 0), tzinfo=spesen_daten.BERLIN)
    tag_ende = datetime.combine(tag + timedelta(days=1), dtime(0, 0),
                                tzinfo=spesen_daten.BERLIN)
    abschnitte = []
    for eintrag in fahrzeuge:
        if len(eintrag) < 7:
            continue
        reg, _nation, odo_a, odo_b, first, last, fin = eintrag[:7]
        reg = _sauberes_kennzeichen(reg)
        if not reg:
            continue
        try:
            von = first.astimezone(spesen_daten.BERLIN)
            bis = last.astimezone(spesen_daten.BERLIN)
        except (ValueError, OverflowError, AttributeError):
            continue
        if bis < von:
            continue
        if von.date() > tag or bis.date() < tag:
            continue
        beginn = max(von, tag_start)
        ende = min(bis, tag_ende)
        if ende <= beginn:
            continue
        ende_text = ("24:00" if ende == tag_ende
                     else ende.strftime("%H:%M"))
        abschnitte.append({
            "beginn": beginn.strftime("%H:%M"),
            "ende": ende_text,
            "fahrzeug": reg,
            "fin": (fin or "").strip(),
            "km": max(0, int(odo_b) - int(odo_a)),
            "ganzer_zeitraum": von.date() == tag and bis.date() == tag,
            "start": beginn,
            "ende_zeit": ende,
            "start_utc": beginn.astimezone(timezone.utc),
            "ende_utc": ende.astimezone(timezone.utc),
        })
    abschnitte.sort(key=lambda a: (a["start"], a["fahrzeug"]))
    for a in abschnitte:
        a["dauer"] = dauer_exakt(a["start_utc"], a["ende_utc"])
    return abschnitte


def tages_detail(info, tag, zeile=None, fahrzeuge=None):
    """Tagesdetail mit den einzelnen Fahrzeugabschnitten (EF 0505).

    Liefert ein dict mit tag, zeile (Tageszeile, falls uebergeben), km,
    fahrzeug, abschnitte (Liste aus fahrzeug_abschnitte) und
    km_abschnitte (Summe der Tagesabschnitte).
    """
    if fahrzeuge is None:
        fahrzeuge = info.get("fahrzeugnutzungen")
    if fahrzeuge is None:
        try:
            fahrzeuge = spesen_daten.read_vehicles(info["pfad"])
        except Exception:
            fahrzeuge = []
    abschnitte = fahrzeug_abschnitte(tag, fahrzeuge)
    z = zeile or {}
    km = z.get("km")
    if km is None:
        km = sum(a["km"] for a in abschnitte if a.get("ganzer_zeitraum"))
    return {
        "tag": tag,
        "zeile": z,
        "beginn": z.get("beginn", ""),
        "ende": z.get("ende", ""),
        "dauer": z.get("dauer", ""),
        "km": int(km or 0),
        "fahrzeug": z.get("fahrzeug", "")
                    or "/".join(sorted({a["fahrzeug"] for a in abschnitte})),
        "abschnitte": abschnitte,
        "km_abschnitte": sum(a["km"] for a in abschnitte),
        "mehrere_fahrzeuge": len({a["fahrzeug"] for a in abschnitte}) > 1,
    }


def tagesnachweis_text(info, tag, zeile=None, fahrzeuge=None):
    """Tagesnachweis als Text (für Anzeige und optionale Textdatei)."""
    detail = tages_detail(info, tag, zeile=zeile, fahrzeuge=fahrzeuge)
    z = detail["zeile"] or {}
    zeilen = [
        "Tagesnachweis %s" % _fmt(tag),
        "Fahrer: %s   Karte: %s" % (info.get("name", ""),
                                    info.get("kartennummer", "")),
        "",
    ]
    if detail["beginn"] or detail["ende"]:
        zeilen.append("Tag: %s – %s  (Dauer %s), %d km, Fahrzeug: %s"
                      % (detail["beginn"] or "?", detail["ende"] or "?",
                         detail["dauer"] or "?", detail["km"],
                         detail["fahrzeug"] or "—"))
    else:
        zeilen.append("Tag: %d km, Fahrzeug: %s"
                      % (detail["km"], detail["fahrzeug"] or "—"))
    if z.get("nur_weg"):
        ort = (z.get("heimat_ort") or "").strip()
        zwischen = ortstext(z, "start")
        if ort and zwischen and zwischen != ort:
            zeilen.append("Reiseweg: %s – %s – %s" % (ort, zwischen, ort))
        elif ort:
            zeilen.append("Reiseweg: %s" % ort)
    elif z:
        start, ziel = ortstext(z, "start"), ortstext(z, "ziel")
        if start or ziel:
            zeilen.append("Reiseweg: %s – %s" % (start or "?", ziel or "?"))
    zeilen.append("")
    if detail["abschnitte"]:
        zeilen.append("Fahrzeugabschnitte laut Karte (EF 0505):")
        zeilen.append("  von       bis       Dauer   Fahrzeug"
                      "            FIN                km")
        for a in detail["abschnitte"]:
            hinweis = ""
            if not a.get("ganzer_zeitraum"):
                hinweis = "  (Nutzung erstreckt sich über mehrere Tage)"
            zeilen.append("  %-9s %-9s %-7s %-19s %-18s %4d km%s"
                          % (a["beginn"], a["ende"], a["dauer"],
                             a["fahrzeug"], a["fin"] or "—", a["km"],
                             hinweis))
        zeilen.append("  Summe der Abschnitte: %d km" % detail["km_abschnitte"])
        if detail["mehrere_fahrzeuge"]:
            zeilen.append("  Hinweis: An diesem Tag wurden mehrere Fahrzeuge "
                          "genutzt.")
    else:
        zeilen.append("Für diesen Tag sind keine Fahrzeugnutzungen (EF 0505) "
                      "gespeichert.")
    return "\n".join(zeilen)


def fernverkehr_zeilen(info, heim, radius_km=8.0, log=None,
                       heimat_text=None, nacht_im_lkw=None,
                       nacht_sammeln=None):
    """Tageszeilen für den Fernverkehr erzeugen.

    Eine Zeile je Kalendertag mit Anwesenheit (EF 0504). Folge von
    Anwesenheitstagen = ein Lauf, solange die Lücke kleiner als 24 h ist;
    größere Lücken (Wochenende, freier Tag) beenden den Lauf.

    Übernachtet der Fahrer nicht am Heimatort (Lkw-Nachtposition weiter
    als radius_km vom Wohnort entfernt), wird der Tag um 00:00 geteilt:
    Ende 00:00, Folgetag Beginn 00:00. Übernachtet er zuhause, bleiben die
    echten Zeiten stehen. Beide Fälle können gemischt auftreten.

    radius_km=8 km: Steht der Lkw über Nacht im Umkreis des Wohnorts bzw.
    auf dem Betriebshof (häufigste Steck-/Ziehposition), gilt das als
    „zuhause“. Der genaue Abstellplatz des Lkw wird nicht benötigt.

    heimat_text ist der Anzeigename im Formular (z. B. „Geestland“).
    Die Reiseweg-Zeile lautet damit „Geestland – Oelsnitz – Geestland“.
    Bewegungsfreie Wochenendtage zwischen zwei Arbeitswochen bleiben als
    leere Zeilen stehen.

    nacht_im_lkw: None bedeutet Fernverkehr — steht der Lkw nachts nicht
    am Heimatort, wird der Tag automatisch um 00:00 geteilt. Ist ein dict
    {(vortag, folgetag): True/False} übergeben (Nahverkehr), wird je Nacht
    nach dieser Angabe geteilt oder nicht; fehlt ein Schlüssel, wird die
    Nacht in nacht_sammeln gemeldet (für die Rückfrage) und vorläufig
    geteilt.
    nacht_sammeln: optionale Liste, die offene Nächte aufnimmt.

    Rückgabe: Liste von Tageszeilen wie bei den Fahrten (tag, beginn,
    ende, dauer, km, start_ort/end_ort, start_lat/…, fahrzeug).
    """
    log = log or (lambda text: None)
    tag_daten = spesen_daten.read_activity(info["pfad"])
    if not tag_daten:
        raise ValueError(
            "Diese Karte enthält keine Tagesaktivitäten (EF 0504). "
            "Der Fernverkehr-Modus ist damit nicht möglich.")

    positionen = []
    plaetze = spesen_daten.read_places(info["pfad"])
    basis_pos = _basis_position(plaetze)
    entnahme = _entnahme_zeiten(plaetze)
    for p in plaetze:
        if p.get("lat") is not None:
            positionen.append({
                "zeit": p["zeit"].astimezone(spesen_daten.BERLIN)
                              .replace(tzinfo=None),
                "lat": p["lat"], "lon": p["lon"], "quelle": "0506"})
    for p in spesen_daten.read_gnss(info["pfad"]):
        positionen.append({
            "zeit": p["zeit"].replace(tzinfo=None),
            "lat": p["lat"], "lon": p["lon"], "quelle": "0524"})
    positionen.sort(key=lambda p: p["zeit"])
    nacht_basis = _nacht_basis_position(positionen)
    if heim is not None and nacht_basis is not None:
        abweichung = _km_abstand(heim[0], heim[1],
                                 nacht_basis[0], nacht_basis[1])
        if abweichung > radius_km:
            log("Hinweis: Der geokodierte Heimatort liegt %.1f km vom "
                "häufigsten Nachtstandort entfernt. Die Nachtprüfung "
                "verwendet deshalb auch den Nachtstandort als Zuhause."
                % abweichung)
    grenzen = info.get("grenzen")
    if grenzen is None:
        grenzen = spesen_daten.read_border_crossings(info["pfad"])

    tage = []
    for d in tag_daten:
        # EF 0504 speichert Minuten in UTC. Jeden Wechsel als echten
        # Zeitpunkt umrechnen, damit auch die Zeitumstellung stimmt.
        wechsel_utc = _wechsel_utc(d["tag"], d["wechsel"])
        ende_max = entnahme.get(d["tag"])
        ende_max_utc = (ende_max.astimezone(timezone.utc)
                        if ende_max is not None else None)
        fenster = _arbeitsfenster_utc(wechsel_utc, ende_max_utc)
        if not fenster:
            continue
        hat_fahrt = any(art == ART_FAHRT for _minute, art in d["wechsel"])
        if not (hat_fahrt or d["km"] > 0 or len(d["wechsel"]) >= 3):
            continue          # reiner Fülltag ohne echte Anwesenheit
        beginn_utc, ende_utc = fenster
        beginn = beginn_utc.astimezone(spesen_daten.BERLIN).replace(tzinfo=None)
        ende = ende_utc.astimezone(spesen_daten.BERLIN).replace(tzinfo=None)
        tage.append({
            "tag": d["tag"],
            "km": d["km"],
            "real_start": beginn,
            "real_ende": ende,
            "start": beginn,
            "ende": ende,
            "start_utc": beginn_utc,
            "end_utc": ende_utc,
        })

    # Nachtschichten: 00:00-Schnitt, wenn die Nacht nicht zuhause war.
    # Fernverkehr (nacht_im_lkw ist None): automatisch teilen.
    # Nahverkehr (dict): je Nacht nach Rückfrage teilen; offene Nächte
    # werden gesammelt und vorläufig geteilt.
    for i in range(1, len(tage)):
        vor, akt = tage[i - 1], tage[i]
        luecke = (akt["real_start"] - vor["real_ende"]).total_seconds()
        if luecke >= 24 * 3600:
            continue          # Wochenende/freier Tag beendet den Lauf
        befund = {}
        zuhause = _nacht_zuhause(vor["real_ende"], akt["real_start"],
                                 positionen, heim, radius_km, basis_pos,
                                 nacht_basis, log=log, befund=befund)
        if zuhause is None:
            log("Nacht %s -> %s: keine Position gefunden, echte Zeiten "
                "werden verwendet." % (_fmt(vor["tag"]), _fmt(akt["tag"])))
            continue
        if zuhause is True:
            continue          # Lkw stand am Heimatort — nichts zu teilen
        # Lkw stand nicht am Heimatort: im Nahverkehr nachfragen.
        teilen = True
        if nacht_im_lkw is not None:
            schluessel = (vor["tag"].isoformat(), akt["tag"].isoformat())
            if schluessel in nacht_im_lkw:
                teilen = bool(nacht_im_lkw[schluessel])
            elif nacht_sammeln is not None:
                nacht_sammeln.append({
                    "vor": vor["tag"], "nach": akt["tag"],
                    "von": vor["real_ende"], "bis": akt["real_start"],
                    "km": befund.get("km"),
                    "lat": befund.get("lat"), "lon": befund.get("lon"),
                    "art": befund.get("art")})
        if teilen:
            mitternacht_vor = datetime.combine(
                vor["tag"] + timedelta(days=1), dtime(0, 0),
                tzinfo=spesen_daten.BERLIN)
            vor["ende"] = mitternacht_vor.replace(tzinfo=None)
            vor["end_utc"] = mitternacht_vor.astimezone(timezone.utc)
            mitternacht_akt = datetime.combine(
                akt["tag"], dtime(0, 0), tzinfo=spesen_daten.BERLIN)
            akt["start"] = mitternacht_akt.replace(tzinfo=None)
            akt["start_utc"] = mitternacht_akt.astimezone(timezone.utc)

    touren = info.get("touren", [])
    heim_name = (heimat_text or "").strip()
    zeilen = []
    for d in tage:
        # Reiseweg: ein Ort aus der Schicht (am weitesten vom Standort zu
        # Beginn entfernt) — nicht der Abstellplatz. So steht bei
        # Wochenanfängen nicht immer der Hof/Heimatort im Formular.
        p_start = _position_standort(positionen, d["start"])
        p_weg = _ort_aus_schicht(positionen, d, p_start)
        if p_weg is not None and p_start is not None \
                and _km_abstand(p_start["lat"], p_start["lon"],
                                p_weg["lat"], p_weg["lon"]) < radius_km:
            p_weg = None          # kein echter Zwischenort (nur Hof)
        zeilen.append({
            "tag": d["tag"],
            "beginn": d["start"].strftime("%H:%M"),
            "ende": d["ende"].strftime("%H:%M"),
            "dauer": dauer_exakt(d["start_utc"], d["end_utc"]),
            "km": d["km"],
            "fahrzeug": _fahrzeug_fuer_tag(d["tag"], touren),
            "laender": laender_fuer_zeitraum(
                d["start"], d["ende"], grenzen, plaetze),
            "start_lat": p_weg["lat"] if p_weg else None,
            "start_lon": p_weg["lon"] if p_weg else None,
            "end_lat": None,
            "end_lon": None,
            "nur_weg": True,
            "heimat_ort": heim_name or None,
            "start_ort": None,
            "end_ort": None,
            "start_utc": d["start_utc"],
            "end_utc": d["end_utc"],
        })
    return _wochenend_luecken(zeilen)


def naechte_ausser_heimat(info, heim, radius_km=8.0, log=None):
    """Nächte, in denen der Lkw nicht am Heimatort stand.

    Für die Rückfrage im Nahverkehr: Rückgabe ist eine Liste von dicts mit
    'vor'/'nach' (Datum) und 'von'/'bis' (echte Zeiten) je Nacht.
    """
    sammeln = []
    fernverkehr_zeilen(info, heim, radius_km=radius_km, log=log,
                       nacht_im_lkw={}, nacht_sammeln=sammeln)
    return sammeln


def _ort_aus_schicht(positionen, tag, p_start):
    """Einen Ort aus der Schicht wählen (für die Reiseweg-Spalte).

    Genommen wird der Punkt innerhalb der Arbeitszeit, der am weitesten
    vom Standort zu Beginn entfernt liegt. Das ist in der Regel das
    eigentliche Tagesziel und nicht der Abstellplatz. Tage ohne Fahrten
    (km = 0) liefern None, damit kein Hof/keine Wohnadresse erscheint.
    """
    if not positionen or tag["km"] <= 0:
        return None
    im_fenster = [p for p in positionen
                  if tag["real_start"] <= p["zeit"] <= tag["real_ende"]]
    if not im_fenster:
        return None
    basis = p_start or im_fenster[0]

    def abstand(p):
        return _km_abstand(basis["lat"], basis["lon"], p["lat"], p["lon"])

    # Ein einzelner fehlerhafter GNSS-Punkt kann nicht weiter entfernt
    # sein als die an diesem Tag gefahrene Strecke.
    grenze = tag["km"] + 20.0
    kandidaten = [p for p in im_fenster if abstand(p) <= grenze]
    if not kandidaten:
        return None
    return max(kandidaten, key=abstand)


# ------------------------------------------------------------------ Plausibilitaet

def _parse_uhrzeit(text):
    """'HH:MM' (auch '24:00') in Minuten seit 00:00 oder None."""
    treffer = re.fullmatch(r"(\d{1,2}):(\d{2})", str(text or "").strip())
    if not treffer:
        return None
    stunde, minute = int(treffer.group(1)), int(treffer.group(2))
    if minute > 59 or stunde > 24 or (stunde == 24 and minute != 0):
        return None
    return stunde * 60 + minute


def _parse_dauer(text):
    """Dauer 'h:mm' (auch > 24 Stunden) in Minuten oder None."""
    treffer = re.fullmatch(r"(\d+):([0-5]\d)", str(text or "").strip())
    if not treffer:
        return None
    return int(treffer.group(1)) * 60 + int(treffer.group(2))


def pruefe_plausibilitaet(info, zeilen=None, fahrzeugnutzungen=None):
    """Automatische Plausibilitaetspruefung vor dem PDF-Export.

    Geprueft werden:
      * Tages-km (EF 0504) gegen die Summe der Fahrzeugnutzungen (EF 0505)
      * Tage mit mehreren Fahrzeugen (Hinweis)
      * Odometer-Rueckschritte/-Spruenge und ueberlappende Nutzungszeiten
      * Beginn/Ende gegen die eingetragene Dauer der Tabellenzeilen

    Rueckgabe: Liste von dicts mit stufe ('warnung'/'hinweis'), code, tag
    (date oder None) und text (deutsche Meldung).
    """
    from collections import defaultdict
    befunde = []

    def melde(stufe, code, text, tag=None):
        befunde.append({"stufe": stufe, "code": code,
                        "tag": tag, "text": text})

    aktivitaet = info.get("aktivitaet")
    if aktivitaet is None:
        try:
            aktivitaet = spesen_daten.read_activity(info["pfad"])
        except Exception:
            aktivitaet = []
    tag_daten = {d["tag"]: d for d in aktivitaet if d.get("tag")}

    if fahrzeugnutzungen is None:
        fahrzeugnutzungen = info.get("fahrzeugnutzungen")
    if fahrzeugnutzungen is None:
        try:
            fahrzeugnutzungen = spesen_daten.read_vehicles(info["pfad"])
        except Exception:
            fahrzeugnutzungen = []

    nutzungen = []
    for eintrag in fahrzeugnutzungen or []:
        if len(eintrag) < 7:
            continue
        reg = _sauberes_kennzeichen(eintrag[0])
        if not reg:
            continue
        odo_a = int(eintrag[2] or 0)
        odo_b = int(eintrag[3] or 0)
        first, last = eintrag[4], eintrag[5]
        nutzungen.append((reg, odo_a, odo_b, first, last, eintrag[6] or ""))

    def _datum(zeit):
        try:
            return zeit.astimezone(spesen_daten.BERLIN).date()
        except (AttributeError, ValueError, OverflowError):
            return None

    # Odometer und Nutzungszeitraeume je Fahrzeug
    je_fahrzeug = defaultdict(list)
    km_pro_tag = defaultdict(int)
    fahrzeuge_pro_tag = defaultdict(set)
    mehrtages_tage = set()
    mehrtages_anzahl = 0
    for reg, odo_a, odo_b, first, last, _fin in nutzungen:
        tag_a, tag_b = _datum(first), _datum(last)
        if odo_b < odo_a:
            melde("warnung", "odometer_rueckwaerts",
                  "Fahrzeug %s: Odometer-Endstand %d liegt unter dem "
                  "Anfangsstand %d." % (reg, odo_b, odo_a), tag_a)
        if last < first:
            melde("warnung", "nutzungszeitraum",
                  "Fahrzeug %s: Nutzungszeitraum endet vor dem Beginn "
                  "(angezeigt als %s bis %s)."
                  % (reg, _fmt(tag_a) if tag_a else "?",
                     _fmt(tag_b) if tag_b else "?"), tag_a)
        elif tag_a is not None and tag_b is not None:
            if tag_a == tag_b:
                km_pro_tag[tag_a] += max(0, odo_b - odo_a)
                fahrzeuge_pro_tag[tag_a].add(reg)
            else:
                mehrtages_anzahl += 1
                d = tag_a
                while d <= tag_b:
                    mehrtages_tage.add(d)
                    d += timedelta(days=1)
        je_fahrzeug[reg].append((first, last, odo_a, odo_b))

    for reg, eintraege in sorted(je_fahrzeug.items()):
        eintraege.sort(key=lambda e: e[0])
        vorher = None
        for first, last, odo_a, odo_b in eintraege:
            if vorher is not None:
                p_first, p_last, p_a, p_b = vorher
                tag = _datum(first)
                if first < p_last:
                    melde("warnung", "nutzung_ueberlappung",
                          "Fahrzeug %s: Nutzungszeitraeume ueberlappen sich "
                          "(vorher bis %s, jetzt ab %s)."
                          % (reg, p_last.astimezone(spesen_daten.BERLIN)
                             .strftime("%d.%m.%Y %H:%M"),
                             first.astimezone(spesen_daten.BERLIN)
                             .strftime("%d.%m.%Y %H:%M")), tag)
                elif odo_a < p_b:
                    melde("warnung", "odometer_sprung",
                          "Fahrzeug %s: Odometer springt zwischen zwei "
                          "Nutzungen zurueck (%d -> %d)."
                          % (reg, p_b, odo_a), tag)
            if last >= first:
                vorher = (first, last, odo_a, odo_b)

    # Tage mit mehreren Fahrzeugen
    for tag, regs in sorted(fahrzeuge_pro_tag.items()):
        if len(regs) > 1:
            melde("hinweis", "mehrfahrzeug",
                  "Mehrere Fahrzeuge an einem Tag: %s."
                  % "/".join(sorted(regs)), tag)
    if mehrtages_anzahl:
        melde("hinweis", "mehrtagesnutzung",
              "%d Fahrzeugnutzung(en) erstrecken sich ueber mehrere Tage; "
              "die Tages-km werden fuer diese Tage nicht automatisch "
              "abgeglichen." % mehrtages_anzahl)

    # Tages-km EF 0504 gegen EF 0505
    if tag_daten and not nutzungen:
        if any(d.get("km", 0) > 0 for d in tag_daten.values()):
            melde("warnung", "keine_fahrzeugnutzungen",
                  "Die Karte enthaelt keine Fahrzeugnutzungen (EF 0505); "
                  "die Tages-km koennen nicht abgeglichen werden.")
    elif tag_daten:
        alle_tage = sorted(set(tag_daten) | set(km_pro_tag))
        for tag in alle_tage:
            if tag in mehrtages_tage:
                continue
            d_km = int(tag_daten.get(tag, {}).get("km", 0) or 0)
            f_km = int(km_pro_tag.get(tag, 0) or 0)
            if d_km != f_km:
                melde("warnung", "km_abweichung",
                      "Tages-km weichen ab: Fahrerkarte (EF 0504) %d km, "
                      "Fahrzeuge (EF 0505) %d km." % (d_km, f_km), tag)

    # Beginn/Ende gegen Dauer der Tabellenzeilen
    for z in zeilen or []:
        if z.get("leer"):
            continue
        tag = z.get("tag")
        beginn = _parse_uhrzeit(z.get("beginn"))
        ende = _parse_uhrzeit(z.get("ende"))
        dauer = _parse_dauer(z.get("dauer"))
        if beginn is None or ende is None or dauer is None:
            melde("warnung", "zeitangabe",
                  "Ungueltige Zeit- oder Dauerangabe (%s–%s, %s)."
                  % (z.get("beginn", "?"), z.get("ende", "?"),
                     z.get("dauer", "?")), tag)
            try:
                if int(z.get("km", 0)) < 0:
                    melde("warnung", "km_negativ",
                          "Negative Kilometerzahl in der Tabellenzeile.", tag)
            except (TypeError, ValueError):
                melde("warnung", "km_ungueltig",
                      "Ungueltige Kilometerzahl in der Tabellenzeile.", tag)
            continue
        erwartet = None
        exakt = False
        start_dt = z.get("start_utc")
        end_dt = z.get("end_utc")
        if not (isinstance(start_dt, datetime)
                and isinstance(end_dt, datetime)):
            start_dt = z.get("start") if isinstance(z.get("start"), datetime) else None
            end_dt = z.get("end") if isinstance(z.get("end"), datetime) else None
        if isinstance(start_dt, datetime) and isinstance(end_dt, datetime):
            try:
                erwartet = int((end_dt - start_dt).total_seconds() // 60)
                exakt = True
            except TypeError:
                erwartet = None
        if erwartet is None:
            if ende == beginn:
                erwartet = 24 * 60 if dauer >= 24 * 60 else 0
            elif (isinstance(tag, date) and not isinstance(tag, datetime)):
                # Ortszeit in Europe/Berlin beruecksichtigt die
                # Sommer-/Winterzeit (z. B. 22:00 Sommerzeit bis 06:00
                # Winterzeit = 9:00 echte Stunden).
                ende_tag = (tag + timedelta(days=1)
                            if ende < beginn else tag)
                try:
                    start_l = datetime.combine(
                        tag, dtime(beginn // 60, beginn % 60),
                        tzinfo=spesen_daten.BERLIN)
                    end_l = datetime.combine(
                        ende_tag, dtime(ende // 60, ende % 60),
                        tzinfo=spesen_daten.BERLIN)
                    erwartet = int(
                        (end_l.astimezone(timezone.utc)
                         - start_l.astimezone(timezone.utc))
                        .total_seconds() // 60)
                except (ValueError, OverflowError):
                    erwartet = (24 * 60 - beginn + ende
                                if ende < beginn else ende - beginn)
            elif ende < beginn:
                erwartet = 24 * 60 - beginn + ende
            else:
                erwartet = ende - beginn
        if abs(erwartet - dauer) > (0 if exakt else 1):
            melde("warnung", "dauer_abweichung",
                  "Dauer passt nicht zu Beginn/Ende: %s–%s ergibt %d:%02d, "
                  "eingetragen ist %s."
                  % (z.get("beginn"), z.get("ende"),
                     erwartet // 60, erwartet % 60, z.get("dauer")), tag)
        try:
            if int(z.get("km", 0)) < 0:
                melde("warnung", "km_negativ",
                      "Negative Kilometerzahl in der Tabellenzeile.", tag)
        except (TypeError, ValueError):
            melde("warnung", "km_ungueltig",
                  "Ungueltige Kilometerzahl in der Tabellenzeile.", tag)

    # Wichtige Warnungen zuerst, dann Hinweise.
    befunde.sort(key=lambda b: 0 if b["stufe"] == "warnung" else 1)
    if len(befunde) > 80:
        rest = len(befunde) - 80
        befunde = befunde[:80]
        befunde.append({"stufe": "hinweis", "code": "weitere", "tag": None,
                        "text": "... %d weitere Hinweise." % rest})
    return befunde


def plausibilitaet_text(befunde):
    """Befunde als mehrzeiligen Text fuer Protokoll und Dialog."""
    zeilen = []
    for b in befunde:
        stufe = "Warnung" if b.get("stufe") == "warnung" else "Hinweis"
        tag = (" %s" % _fmt(b["tag"])) if b.get("tag") else ""
        zeilen.append("%s%s: %s" % (stufe, tag, b.get("text", "")))
    return "\n".join(zeilen)


# ------------------------------------------------------------------ Abrechnungsstand

def load_state():
    st = _json_laden(STATE_DATEI)
    if isinstance(st.get("karten"), dict):
        return st
    return {"karten": {}}


def save_state(st):
    _atomar_schreiben(
        STATE_DATEI,
        json.dumps(st, indent=2, ensure_ascii=False))


def kartenstand(st, kartennummer):
    return st.setdefault("karten", {}).setdefault(kartennummer, {})


def speichere_heimat(kartennummer, text, heim):
    """Heimatort (Wohnort) je Karte merken (oder entfernen)."""
    st = load_state()
    ks = kartenstand(st, kartennummer)
    if heim is None:
        ks.pop("heimat", None)
    else:
        ks["heimat"] = {"text": (text or "").strip(),
                        "lat": heim[0], "lon": heim[1]}
    save_state(st)


def speichere_kartenwert(kartennummer, schluessel, wert):
    """Beliebigen Wert je Karte merken (None entfernt ihn)."""
    st = load_state()
    ks = kartenstand(st, kartennummer)
    if wert is None:
        ks.pop(schluessel, None)
    else:
        ks[schluessel] = wert
    save_state(st)


# ------------------------------------------------------------------ PDF-Erzeugung

def _text(c, x_px, baseline_px, text, size=FONT_KLEIN, align="left",
          max_px=None, offset=(0.0, 0.0), farbe=None):
    """Text zeichnen. Bei max_px wird die Schriftgroesse soweit verkleinert,
    dass der Text in die angegebene Breite (Pixel) passt; reicht das nicht,
    wird der Text gekuerzt. offset=(dx, dy) verschiebt das Overlay
    (Formular-Kalibrierung, in Pixeln)."""
    if max_px and text:
        while size > 4.5 and stringWidth(text, FONT, size) * PX > max_px:
            size -= 0.25
        if stringWidth(text, FONT, size) * PX > max_px:
            while text and stringWidth(text + "…", FONT, size) * PX > max_px:
                text = text[:-1]
            text += "…"
    c.setFont(FONT, size)
    if farbe:
        c.setFillColorRGB(*farbe)
    else:
        c.setFillColorRGB(0, 0, 0)
    x = (x_px + offset[0]) / PX
    y = PAGE_H - (baseline_px + offset[1]) / PX
    if align == "center":
        c.drawCentredString(x, y, text)
    elif align == "right":
        c.drawRightString(x, y, text)
    else:
        c.drawString(x, y, text)


def _reise_weg(t, kompakt=False):
    """Zweite Zeile der Tabelle: 'Ort – Ort – Ort, Fzg. X, N km'.

    Bei Tageszeilen (nur_weg) stehen Heimatort, Zwischenort und
    Heimatort; ohne Heimatort bleibt der eine Ort aus der Schicht.
    Der Pfeil wird bewusst nicht verwendet.
    kompakt=True schreibt das Kennzeichen ohne das Wort 'Fzg. ' davor
    (fuer sehr lange Zeilen).
    """
    teile = []
    if t.get("nur_weg"):
        heim = (t.get("heimat_ort") or "").strip()
        zwischen = ortstext(t, "start")
        if heim:
            if zwischen and zwischen != heim:
                teile.append("%s – %s – %s" % (heim, zwischen, heim))
            else:
                teile.append(heim)
        elif zwischen:
            teile.append(zwischen)
    else:
        start = ortstext(t, "start")
        ziel = ortstext(t, "end")
        if start and ziel:
            teile.append("%s – %s" % (start, ziel))
        elif start:
            teile.append("%s – ?" % start)
        elif ziel:
            teile.append("? – %s" % ziel)
    if t.get("fahrzeug"):
        teile.append((t["fahrzeug"] if kompakt
                      else "Fzg. %s" % t["fahrzeug"]))
    teile.append("%d km" % t["km"])
    return ", ".join(teile)


def _weg_zeile(t):
    """Reiseweg-Zeile; sehr lange Zeilen werden kompakter geschrieben,
    damit sie ohne extreme Verkleinerung in die Spalte passen."""
    weg = _reise_weg(t)
    if (t.get("fahrzeug")
            and stringWidth(weg, FONT, 6.0) * PX > MAX_ANLASS_BREITE):
        weg = _reise_weg(t, kompakt=True)
    return weg


def _overlay_seite(c, zeilen, von_s, bis_s, name, abteilung, personal_nr,
                   offset=(0.0, 0.0), korrektur_text=None):
    """Eine Formularseite (Kopf + bis zu 26 Tabellenzeilen) befuellen."""
    if personal_nr:
        _text(c, 795, 95, personal_nr, FONT_GROSS,
              offset=offset)                             # Nr.
    _text(c, 995, 96, von_s, FONT_GROSS, offset=offset)  # vom
    _text(c, 1230, 97, bis_s, FONT_GROSS, offset=offset) # bis
    if name:
        _text(c, 188, 156, name, FONT_GROSS, offset=offset)  # Name
    if abteilung:
        _text(c, 1052, 159, abteilung, FONT_GROSS,
              offset=offset)                             # Abteilung
    if korrektur_text:
        _text(c, 188, 198, korrektur_text, FONT_GROSS, offset=offset,
              farbe=(0.72, 0.11, 0.13))                  # Korrekturhinweis

    for i, t in enumerate(zeilen):
        if t.get("leer"):
            continue              # Wochenendtrennung: Zeile bleibt frei
        top = LINES[i]
        bottom = LINES[i + 1]
        mid = (top + bottom) / 2.0
        hoehe = 1.05 * FONT_KLEIN

        _text(c, X_DATUM_C, mid + hoehe, t["tag"].strftime("%d.%m."),
              align="center", offset=offset)
        _text(c, X_UHR_C, (top + mid) / 2 + hoehe, t["beginn"],
              align="center", offset=offset)
        _text(c, X_UHR_C, (mid + bottom) / 2 + hoehe, t["ende"],
              align="center", offset=offset)
        _text(c, X_ANLASS, (top + mid) / 2 + hoehe, dienstfahrt_text(t),
              offset=offset)
        _text(c, X_ANLASS, (mid + bottom) / 2 + hoehe, _weg_zeile(t),
              max_px=MAX_ANLASS_BREITE, offset=offset)
        _text(c, X_STD_R, mid + hoehe, t["dauer"], align="right",
              offset=offset)


def _overlay_puffer(zeilen, von, bis, name, abteilung, personal_nr,
                    offset=None, korrektur_text=None):
    if offset is None:
        offset = formular_offset()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H))
    von_s, bis_s = _fmt(von), _fmt(bis)
    for i in range(0, len(zeilen), ZEILEN_PRO_BLATT):
        teil = zeilen[i:i + ZEILEN_PRO_BLATT]
        _overlay_seite(c, teil, von_s, bis_s, name, abteilung, personal_nr,
                       offset=offset, korrektur_text=korrektur_text)
        c.showPage()
    c.save()
    buf.seek(0)
    return buf


def _schreibe_blatt(pfad, zeilen, von, bis, name, abteilung, personal_nr,
                    korrektur_text=None):
    if not FORMULAR.is_file():
        raise FileNotFoundError(
            "Das Blanko-Formular Spesen.pdf wurde nicht gefunden "
            "(erwartet unter %s). Die Installation ist unvollständig."
            % FORMULAR)
    overlay = PdfReader(_overlay_puffer(
        zeilen, von, bis, name, abteilung, personal_nr,
        korrektur_text=korrektur_text))
    writer = PdfWriter()
    for i in range(len(overlay.pages)):
        writer.append(str(FORMULAR), pages=(0, 1))
        writer.pages[-1].merge_page(overlay.pages[i])
    with open(pfad, "wb") as f:
        writer.write(f)


def _neuer_pfad(nachname, von, bis, zusatz=None):
    sicher = re.sub(r"[^A-Za-z0-9_-]+", "_", (nachname or "Fahrer").strip())
    sicher = sicher.strip("_") or "Fahrer"
    basis = "Reisekostenabrechnung_%s_%s_bis_%s" % (
        sicher, von.isoformat(), bis.isoformat())
    if zusatz:
        basis += "_" + re.sub(r"[^A-Za-z0-9_-]+", "_", zusatz.strip())
    ordner = pdf_ordner()
    pfad = ordner / (basis + ".pdf")
    n = 2
    while pfad.exists():
        pfad = ordner / ("%s_%d.pdf" % (basis, n))
        n += 1
    return pfad


def _blatt_details(gruppe):
    """Tabellenzeilen eines Blattes kompakt fuer den Abrechnungsstand."""
    details = []
    for z in gruppe:
        if z.get("leer"):
            continue
        tag = z.get("tag")
        details.append({
            "tag": tag.isoformat() if hasattr(tag, "isoformat") else str(tag),
            "beginn": z.get("beginn", "") or "",
            "ende": z.get("ende", "") or "",
            "dauer": z.get("dauer", "") or "",
            "km": int(z.get("km", 0) or 0),
            "fahrzeug": z.get("fahrzeug", "") or "",
            "weg": _weg_zeile(z) if z.get("tag") else "",
        })
    return details


def lese_blatt_pdf(pfad, von=None, bis=None):
    """Tabellenzeilen aus einem mit CardMaster LS erzeugten PDF lesen.

    Dient als Rueckfall fuer aeltere Blätter, die noch ohne gespeicherte
    Zeilendetails im Abrechnungsstand stehen. Rueckgabe: Liste von dicts
    (tag, beginn, ende, dauer, km, fahrzeug, weg).
    """
    try:
        reader = PdfReader(str(pfad))
        text = "\n".join((seite.extract_text() or "") for seite in reader.pages)
    except Exception:
        return []
    zeilen = [z.strip() for z in text.splitlines()]
    details = []
    uhr = re.compile(r"^\d{1,2}:\d{2}$")
    datum = re.compile(r"^(\d{2})\.(\d{2})\.$")
    dauer = re.compile(r"^\d+:[0-5]\d$")
    i = 0
    while i + 5 < len(zeilen):
        m = datum.match(zeilen[i])
        if not m:
            i += 1
            continue
        tag_text, beginn, ende = zeilen[i], zeilen[i + 1], zeilen[i + 2]
        if not (uhr.match(beginn) and uhr.match(ende)
                and zeilen[i + 3].startswith("Dienstfahrt")):
            i += 1
            continue
        weg = zeilen[i + 4]
        dauer_text = zeilen[i + 5]
        if not dauer.match(dauer_text):
            i += 1
            continue
        tag = None
        if von is not None and bis is not None:
            monat, tageszahl = int(m.group(2)), int(m.group(1))
            for jahr in (von.year, bis.year, von.year + 1):
                try:
                    kandidat = date(jahr, monat, tageszahl)
                except ValueError:
                    continue
                if von <= kandidat <= bis:
                    tag = kandidat
                    break
        km_treffer = re.search(r"([\d.]+)\s*km\s*$", weg)
        km = 0
        if km_treffer:
            try:
                km = int(km_treffer.group(1).replace(".", ""))
            except ValueError:
                km = 0
        fahrzeug = ""
        teile = [t.strip() for t in weg.split(",")]
        if len(teile) >= 3:
            fahrzeug = teile[-2]
            if fahrzeug.startswith("Fzg. "):
                fahrzeug = fahrzeug[5:].strip()
        details.append({
            "tag": tag.isoformat() if tag else None,
            "beginn": beginn,
            "ende": ende,
            "dauer": dauer_text,
            "km": km,
            "fahrzeug": fahrzeug,
            "weg": weg,
        })
        i += 6
    details.sort(key=lambda d: d.get("tag") or "")
    return details


def blatt_details(ks, von, bis):
    """Zeilen des bisherigen Blattes fuer einen Abrechnungszeitraum.

    Bevorzugt die im Abrechnungsstand gespeicherten Details, sonst werden
    sie aus dem bisherigen PDF gelesen. Rueckgabe: dict mit details, datei,
    erstellt, quelle oder None.
    """
    eintraege = [b for b in (ks or {}).get("blaetter", [])
                 if b.get("von") == von.isoformat()
                 and b.get("bis") == bis.isoformat()]
    if not eintraege:
        return None
    for b in reversed(eintraege):
        if isinstance(b.get("details"), list) and b["details"]:
            return {"details": list(b["details"]),
                    "datei": b.get("datei", ""),
                    "erstellt": b.get("erstellt", ""),
                    "quelle": "Abrechnungsstand"}
    for b in reversed(eintraege):
        datei = b.get("datei") or ""
        if not datei:
            continue
        pfad = pdf_ordner() / datei
        if pfad.is_file():
            details = lese_blatt_pdf(pfad, von, bis)
            if details:
                return {"details": details, "datei": datei,
                        "erstellt": b.get("erstellt", ""),
                        "quelle": "PDF gelesen"}
    return None


def vergleiche_blatt(alt_details, neu_details):
    """Bisherige und neu berechnete Blattzeilen gegenueberstellen."""
    alt_map = {d.get("tag"): d for d in (alt_details or []) if d.get("tag")}
    neu_map = {d.get("tag"): d for d in (neu_details or []) if d.get("tag")}
    eintraege = []
    # Der Reiseweg-Text hängt von der (ggf. noch laufenden) Ortsnamen-
    # Auflösung ab; verglichen werden die harten Werte der Zeile.
    felder = ("beginn", "ende", "dauer", "km", "fahrzeug")
    for tag in sorted(set(alt_map) | set(neu_map)):
        alt = alt_map.get(tag)
        neu = neu_map.get(tag)
        if alt is None:
            eintraege.append({"tag": tag, "art": "neu", "alt": None,
                              "neu": neu, "felder": list(felder)})
        elif neu is None:
            eintraege.append({"tag": tag, "art": "entfernt", "alt": alt,
                              "neu": None, "felder": list(felder)})
        else:
            geaendert = [f for f in felder if alt.get(f) != neu.get(f)]
            if geaendert:
                eintraege.append({"tag": tag, "art": "geaendert", "alt": alt,
                                  "neu": neu, "felder": geaendert})
    details_alt = [d for d in (alt_details or []) if d.get("tag")]
    details_neu = [d for d in (neu_details or []) if d.get("tag")]
    return {
        "eintraege": eintraege,
        "geaendert": sum(1 for e in eintraege if e["art"] == "geaendert"),
        "neu": sum(1 for e in eintraege if e["art"] == "neu"),
        "entfernt": sum(1 for e in eintraege if e["art"] == "entfernt"),
        "gleich": len(set(alt_map) & set(neu_map)) - sum(
            1 for e in eintraege if e["art"] == "geaendert"),
        "km_alt": sum(int(d.get("km", 0) or 0) for d in details_alt),
        "km_neu": sum(int(d.get("km", 0) or 0) for d in details_neu),
    }


def erstelle_spesenzettel(info, name, abteilung, personal_nr,
                          force=False, log=print, heimat=None, zeitraum=None,
                          nacht_im_lkw=None, korrektur=False):
    """Spesenzettel fuer alle noch offenen Einträge dieser Karte erstellen.

    Ist ein Heimatort (Wohnort des Fahrers, z. B. Bexhövede) angegeben,
    werden Tageszeilen erzeugt und Nächte außerhalb des Heimatorts
    automatisch um 00:00 geteilt (Fernverkehr). Ohne Heimatort bleiben die
    Touren unverändert (Nahverkehr).

    zeitraum=(von, bis) beschränkt die Erstellung auf genau diesen
    Abrechnungszeitraum (16. bis 15. des Folgemonats). Dann wird der
    Abrechnungsstand für die Auswahl nicht berücksichtigt — bereits
    abgerechnete Zeiträume entstehen als Ergänzungsblatt (…_2.pdf).

    nacht_im_lkw: Nur im Nahverkehr gesetzt. dict
    {(vortag, folgetag): True/False} — welche Nächte im Lkw verbracht
    wurden. None bedeutet Fernverkehr (automatischer 00:00-Schnitt).

    korrektur=True erzeugt ein als „KORREKTURBLATT“ gekennzeichnetes Blatt
    für genau den angegebenen Zeitraum (…_Korrektur.pdf). Bisherige PDFs
    bleiben unverändert; der Abrechnungsstand (letzte Zeile) wird nicht
    zurückgesetzt.

    Rueckgabe: Liste der erzeugten PDF-Dateien (Path).
    Der Abrechnungsstand wird in spesen_state.json aktualisiert.
    """
    if korrektur and zeitraum is None:
        raise ValueError(
            "Ein Korrekturblatt benötigt einen ausgewählten Zeitraum.")
    st = load_state()
    ks = kartenstand(st, info["kartennummer"])
    letzte = ks.get("letzte_zeile")

    heimat = (heimat or "").strip()
    heim = None
    heim_name = ""
    if heimat:
        heim = heimatort_aufloesen(heimat, log=log)
        if heim is None:
            raise ValueError(
                "Der Heimatort „%s“ wurde nicht gefunden. Bitte den Ort "
                "oder die PLZ genauer angeben." % heimat)
        heim_name = heimat_anzeigename(heimat, heim, log=log)
        ks["heimat"] = {"text": heimat, "name": heim_name,
                        "lat": heim[0], "lon": heim[1]}

    if heim is not None:
        zeilen = fernverkehr_zeilen(info, heim, log=log,
                                    heimat_text=heim_name,
                                    nacht_im_lkw=nacht_im_lkw)
        log("Abrechnungsart: Tageszeilen mit Heimatort %s (%d Tage)"
            % (heim_name or heimat, len(zeilen)))
    else:
        zeilen = list(info["touren"])

    if zeitraum is not None:
        von_z, bis_z = zeitraum
        zeilen = [z for z in zeilen
                  if abrechnungsperiode(z["tag"]) == (von_z, bis_z)]
        zeilen = leere_raender_entfernen(zeilen)
        log("Gewählter Zeitraum: %s – %s (%d Einträge)"
            % (_fmt(von_z), _fmt(bis_z), len(zeilen)))
    elif not force and letzte:
        zeilen = neue_fahrten(zeilen, letzte)
        zeilen = leere_raender_entfernen(zeilen)

    if not zeilen:
        if zeitraum is not None:
            log("Im Zeitraum %s – %s sind keine Einträge vorhanden."
                % (_fmt(zeitraum[0]), _fmt(zeitraum[1])))
        elif letzte:
            log("Keine neuen Einträge seit dem %s – kein Spesenzettel nötig."
                % _fmt(date.fromisoformat(letzte)))
        else:
            log("Auf der Karte sind keine Fahrten gespeichert.")
        return []

    # Ortsnamen ermitteln (Cache im Datenordner, sonst online)
    orte_aufloesen(zeilen, log=log)

    # Kopfdaten dauerhaft je Karte merken
    ks["name"] = name
    ks["personal_nr"] = personal_nr
    ks["abteilung"] = abteilung

    bekannt = {(b.get("von"), b.get("bis")) for b in ks.get("blaetter", [])}
    erstellt = []
    max_tag = date.fromisoformat(letzte) if letzte else None

    for (von, bis), gruppe in gruppiere_nach_periode(zeilen):
        if korrektur:
            ergaenzung = True
            zusatz = "Korrektur"
            hinweis = ("KORREKTURBLATT – neu berechnet am %s"
                       % _fmt(date.today()))
            pfad = _neuer_pfad(info["nachname"], von, bis, zusatz=zusatz)
            _schreibe_blatt(pfad, gruppe, von, bis, name, abteilung,
                            personal_nr, korrektur_text=hinweis)
        else:
            ergaenzung = (von.isoformat(), bis.isoformat()) in bekannt
            pfad = _neuer_pfad(info["nachname"], von, bis)
            _schreibe_blatt(pfad, gruppe, von, bis, name, abteilung,
                            personal_nr)
        eintrag = {
            "datei": pfad.name,
            "von": von.isoformat(),
            "bis": bis.isoformat(),
            "zeilen": len(gruppe),
            "ergaenzung": ergaenzung,
            "details": _blatt_details(gruppe),
            "erstellt": datetime.now().isoformat(timespec="seconds"),
        }
        if korrektur:
            eintrag["korrektur"] = True
        ks.setdefault("blaetter", []).append(eintrag)
        log("Spesenzettel erstellt: %s" % pfad.name)
        if korrektur:
            log("   Korrekturblatt für %s – %s, %d Einträge"
                % (_fmt(von), _fmt(bis), len(gruppe)))
        else:
            log("   Zeitraum %s – %s, %d Einträge%s"
                % (_fmt(von), _fmt(bis), len(gruppe),
                   ", Ergänzung zu bereits erstelltem Blatt" if ergaenzung
                   else ""))
        erstellt.append(pfad)
        echte = [z for z in gruppe if not z.get("leer")]
        letzter_tag = (echte or gruppe)[-1]["tag"]
        if max_tag is None or letzter_tag > max_tag:
            max_tag = letzter_tag

    if korrektur:
        if letzte:
            ks["letzte_zeile"] = letzte
        elif max_tag is not None:
            ks["letzte_zeile"] = max_tag.isoformat()
    else:
        ks["letzte_zeile"] = max_tag.isoformat()
    save_state(st)
    if korrektur and letzte:
        log("Abrechnungsstand unverändert: abgerechnet bis %s"
            % _fmt(date.fromisoformat(letzte)))
    else:
        log("Abrechnungsstand gespeichert: abgerechnet bis %s"
            % _fmt(max_tag))
    return erstellt
