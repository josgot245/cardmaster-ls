# -*- mode: python ; coding: utf-8 -*-
import certifi
from pathlib import Path

# Projektordner (eine Ebene ueber diesem installer-Ordner)
ROOT = Path(SPECPATH).resolve().parent

# Aktuelles CA-Bundle mit ins Programm packen, damit die Ortssuche auch
# auf Geraeten mit fehlenden/veralteten Windows-Root-Zertifikaten läuft.
_CA_BUNDLE = (certifi.where(), 'certifi')


a = Analysis(
    [str(ROOT / 'spesenzettel_gui.py')],
    pathex=[],
    binaries=[],
    datas=[(str(ROOT / 'Spesen.pdf'), '.'), (str(ROOT / 'installer' / 'cardmaster.ico'), '.'), (str(ROOT / 'assets'), 'assets'), (str(ROOT / 'ANLEITUNG CardMaster LS.txt'), '.'), (str(ROOT / 'orte_de.json'), '.'), (str(ROOT / 'ORTE-QUELLE.txt'), '.'), _CA_BUNDLE],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CardMaster LS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(ROOT / 'installer' / 'version.txt'),
    icon=[str(ROOT / 'installer' / 'cardmaster.ico')],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='CardMaster LS',
)
