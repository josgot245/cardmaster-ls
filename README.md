# CardMaster LS

CardMaster LS liest die digitale **Fahrerkarte** (Tachographenkarte) über einen
USB-Kartenleser aus, erzeugt daraus einen `.ddd`-Download (z. B. für TachoPlus)
und befüllt automatisch den **Spesenzettel „Reisekostenabrechnung"** auf dem
gescannten Originalformular. Zusätzlich werden die Kartendaten des gewählten
Tages mit Tagesgrafik, Kreisdiagramm sowie **Verstößen und Ereignissen** nach
VO (EG) 561/2006, FPersV und ArbZG angezeigt.

Die Oberfläche erscheint in den Firmenfarben (Navy `#242E45`, Rot `#9C1006`,
Grün `#94C11C`) auf hellen Flächen.

> Aktuelle Version: **1.6.0**

## Funktionen

- **Karte auslesen** über PC/SC-Kartenleser, inkl. Gen-2-Karten mit GNSS-Positionen
- **`.ddd`-Download** erzeugen und alternativ vorhandene `.ddd`-Dateien öffnen
  (auch per Drag & Drop ins Fenster); Warnung bei älterer, doppelter oder
  bereits geladener Karte
- **Spesenzettel (PDF)** automatisch auf das gescannte Formular drucken
  (Datum, Zeiten in Ortszeit inkl. Sommer-/Winterzeit, Reiseweg, Fahrzeug(e),
  km, exakte Dauer — ohne Rundung)
- **Plausibilitätsprüfung** vor dem Export: Tages-km gegen Fahrzeugnutzungen,
  Odometer-/Nutzungszeitraum-Auffälligkeiten und Dauer gegen Beginn/Ende;
  Warnhinweise mit Bestätigungsdialog und Protokolleintrag
- **Korrekturmodus**: Vorschau alt/neu (Zeiten, Dauer, km, Fahrzeug) je Tag und
  „Zeitraum als Korrekturblatt neu berechnen“ — erzeugt ein neues PDF mit
  Kennzeichnung „KORREKTURBLATT“, ohne ältere PDFs oder den Abrechnungsstand
  zu überschreiben
- **Tagesdetail / Fahrzeugabschnitte**: je Tag alle Fahrzeuge mit Zeitraum,
  Dauer, FIN und km (optional als Tagesnachweis speicherbar)
- **Tageszeilen je Kalendertag** bei gesetztem Heimatort; Nächte außerhalb des
  Wohnorts (ca. 8 km) werden um 00:00 geteilt
- **Heimatort-Suche offline**: mitgelieferte Orts-/PLZ-Datenbank (GeoNames,
  CC BY 4.0); Online-Dienste (Nominatim, Photon, Open-Meteo) nur als Ergänzung
- **Ortsnamen** automatisch über OpenStreetMap (Nominatim) oder offline,
  dauerhaft gecacht (`ortscache.json`)
- **Abrechnungsstand je Fahrerkarte** (`spesen_state.json`, atomar mit
  `.bak`-Sicherung geschrieben), Ergänzungsblätter als `…_2.pdf`
- **Datenverwaltung**: `.ddd`- und PDF-Dateien ansehen, exportieren oder löschen
- **Formular-Kalibrierung**: Overlay auf gescannten Formularen in X/Y-Pixeln
  verschieben (Einstellungen)
- **Kartendaten ansehen**: 24-Stunden-Zeitstrahl, Kreisdiagramm, Verstöße/Events
- **Rechtsgrundlagen**: Kennzahlen und Vorschriften (Lenk-, Ruhe-, Arbeitszeit)
- **Diagnose**: Bericht kopieren, Netzwerktest, dauerhaftes Protokoll
  (`cardmaster.log`)
- **Installer** (Inno Setup) mit wählbarem Installationsordner sowie
  Desktop- und Startmenü-Verknüpfung; zentrale Version in `version.py`,
  automatischer Release-Build per GitHub-Action bei Tag `v*`

## Installation

Fertiges Setup starten:

```
installer\Ausgabe\CardMaster-Setup-1.6.0.exe
```

Keine Administratorrechte nötig. Die Installation enthält alles Erforderliche
(inkl. Python). Nur der USB-Kartenleser mit Fahrerkarte wird zum Auslesen
benötigt.

Standardmäßig liegen Abrechnungsstand, Ortscache und Einstellungen im Ordner
`Dokumente\CardMaster LS`. `.ddd`-Downloads und fertige PDFs können dort bleiben
oder im Programm unter **Speicherorte** getrennt geändert werden. Der
Datenordner bleibt bei einer Deinstallation erhalten.

Die ausführliche **Anleitung** steht in
[`ANLEITUNG CardMaster LS.txt`](ANLEITUNG%20CardMaster%20LS.txt).

## Bedienung (Kurz)

1. Fahrerkarte einstecken und **„Karte auslesen (USB-Kartenleser)"** klicken —
   `.ddd`-Download wird erzeugt und ausgewertet. Vorhandene `.ddd`-Dateien
   lassen sich auch per Drag & Drop ablegen.
2. Kopfdaten prüfen; optional **Heimatort** eintragen und **„Prüfen"** wählen
   (wird je Fahrerkarte gespeichert).
3. **„Spesenzettel erstellen (PDF)"** befüllt das Formular `Spesen.pdf`.
   Pro Abrechnungszeitraum (16. bis 15. des Folgemonats) entsteht ein Blatt.
   Vor dem Export erscheint bei Auffälligkeiten die **Plausibilitätsprüfung**.
4. Für einen bereits abgerechneten Zeitraum: Zeitraum auswählen und
   **„Korrekturblatt …“** öffnen — die Vorschau stellt alte und neue Zeiten/km
   gegenüber, **„Zeitraum als Korrekturblatt neu berechnen"** erzeugt ein
   gekennzeichnetes Korrektur-PDF, ohne ältere Dateien zu überschreiben.
5. **„Tagesdetail / Fahrzeugabschnitte …"** (oder Doppelklick auf eine Zeile)
   zeigt die einzelnen Fahrzeuge des Tages und speichert auf Wunsch einen
   Tagesnachweis als Textdatei.
6. Über **„Kartendaten ansehen"** die Tagesauswertung unabhängig vom
   Spesenzettel öffnen.

## Starten ohne Installation (Entwicklung)

```
py spesenzettel_gui.py
```

oder `CardMaster LS starten.bat`. Kommandozeile:
`py spesenzettel.py [datei.ddd] [--alle]`.

## Selbst bauen

1. Einmalig die Abhängigkeiten installieren:
   `py -m pip install -r requirements.txt pyinstaller pillow`
2. Version prüfen (zentrale Quelle `version.py`):
   `py installer\version_verwalten.py --pruefen`
3. `installer_bauen.bat` starten (erzeugt `CardMaster LS.exe` via PyInstaller,
   inkl. Icon und Setup-Grafiken aus `assets`).
4. Setup kompilieren:

   ```
   "C:\Users\USER\AppData\Local\Programs\Inno Setup 6\ISCC.exe" installer\cardmaster.iss
   ```
5. Prüfsumme erzeugen:
   `py installer\checksumme.py installer\Ausgabe\CardMaster-Setup-1.6.0.exe`

Ein Release wird per Tag `v1.6.0` ausgelöst: Die GitHub-Action prüft Version,
Syntax und Tests, baut die `.exe`, kompiliert das Setup, erzeugt die
`.sha256`-Datei und veröffentlicht beides im GitHub-Release. Die Setup-Datei
ist nicht code-signiert; Windows SmartScreen kann deshalb beim ersten Start
einen Hinweis anzeigen (Code-Signatur nur mit eigenem Zertifikat möglich).

## Projektstruktur

| Datei | Zweck |
| --- | --- |
| `spesenzettel_gui.py` | Fenster-Oberfläche (Programmeinstieg) |
| `kartendaten_gui.py` | „Kartendaten ansehen" und „Rechtsgrundlagen" |
| `kartendaten.py` | Tagesauswertung, Verstoßprüfungen, Kennzahlen |
| `spesen_lib.py` | gemeinsame Logik (Auswertung, Zeiträume, Orte, PDF) |
| `spesen_daten.py` | Rohdaten aus der `.ddd` (EF 0506/0505, Gen-2/GNSS) |
| `fahrerkarte.py` | Karten-Download über USB (eigenständig nutzbar) |
| `stil.py` | zentrale Farben, Schriftfamilien, Größen, ttk-Stile |
| `assets.py`, `assets/` | Grafiken (Firmen-/Produktlogo, Symbole) |
| `Spesen.pdf` | gescanntes Blanko-Formular (Vorlage) |
| `spesenzettel.py` | Kommandozeilen-Einstieg |
| `version.py` | zentrale Versionsquelle (`VERSION`) |
| `installer/` | Inno-Setup-Skript, Icon-/Grafik-Generatoren, Version/Prüfsumme |
| `installer/version_verwalten.py` | Versionsabgleich der abgeleiteten Dateien |
| `installer_bauen.bat` | eigenständige `CardMaster LS.exe` bauen |
| `orte_de.json` | Offline-Ortsdatenbank (PLZ/Orte, GeoNames CC BY 4.0) |
| `tests/` | Unit-/Integrationstests (`py -m unittest discover -s tests -v`) |
| `.github/workflows/` | GitHub-Action: Versionsprüfung, Tests, Build/Release |
| `sampledata/` | Beispiel-`.ddd`-Dateien zum Testen |

## Hinweis

Die Verstoßprüfungen sind eine **Kontrollhilfe** und ersetzen keine rechtliche
Bewertung. Keine Steuerberatung — Verpflegungspauschalen und Beträge bitte
selbst prüfen bzw. mit dem Arbeitgeber abstimmen.

## Entwicklungshinweise

- Python 3.14, PyInstaller, Inno Setup 6 (per winget).
- Tests: `py -m unittest discover -s tests -v` (Unit- und Integrationstests
  inkl. `.ddd`-Fixtures, PDF-Prüfung mit `pypdf`, Zeitumstellung, atomarem
  Speichern und Korrekturblatt); die GitHub-Action führt zusätzlich
  `py_compile` und `py installer\version_verwalten.py --pruefen` aus.
- Neue Version: `VERSION` in `version.py` erhöhen, `py installer\version_verwalten.py`
  ausführen, Tag `v<Version>` pushen — die Action baut und veröffentlicht Setup
  und Prüfsumme automatisch. Ein Code-Signaturzertifikat ist nicht eingerichtet
  (Setup ggf. mit SmartScreen-Hinweis).
- Release-Prüfsumme: `py installer\checksumme.py
  installer\Ausgabe\CardMaster-Setup-1.6.0.exe` erzeugt die Datei
  `CardMaster-Setup-1.6.0.exe.sha256` für den Download.
- Persönliche Fahrerkarten-Daten (`.DDD`), Caches (`ortscache.json`,
  `spesen_state.json`), das Laufzeitprotokoll (`cardmaster.log`) und
  Build-Artefakte sind per `.gitignore` ausgeschlossen.
