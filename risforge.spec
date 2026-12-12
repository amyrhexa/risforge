# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for RisForge.
Bundles PySide6 dependencies, excludes unused Qt modules, and suppresses the console.
"""

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# 1. Modules to exclude to reduce build time and bundle size
excludes = [
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
]

_exclude_set = set(excludes)

# 2. Collect only the submodules that are not in the exclude list
hidden_imports = [
    mod for mod in collect_submodules("PySide6") if mod not in _exclude_set
]

# Add application runtime dependencies
hidden_imports += [
    "requests",
    "requests_cache",
    "urllib3",
    "certifi",
    "charset_normalizer",
    "sqlite3",
    "rispy",
    "openpyxl",
]

# 3. Collect datas (certificates + application resources)
datas = collect_data_files("certifi")
datas += collect_data_files("risforge", subdir="resources/icons")

_APP_ICON = "risforge/resources/icons/risforge.ico"

a = Analysis(
    ["risforge/gui_app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Risforge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_APP_ICON if os.path.exists(_APP_ICON) else None,
)
