# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for Friday desktop app (macOS & Windows)."""

from pathlib import Path
import sys

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"

datas = [
    (str(SRC / "friday" / "core" / "reminders" / "tips_data.json"), "friday/core/reminders"),
    (str(ROOT / "config" / "default.toml"), "config"),
]

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtCharts",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "tkinter",
]

icon_file = None
if sys.platform == "darwin" and (ROOT / "assets" / "friday.icns").is_file():
    icon_file = str(ROOT / "assets" / "friday.icns")
elif sys.platform == "win32" and (ROOT / "assets" / "friday.ico").is_file():
    icon_file = str(ROOT / "assets" / "friday.ico")

a = Analysis(
    [str(SRC / "friday" / "desktop_entry.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "friday.plugins.llm.ollama_backend",
        "friday.plugins.search.ddg_provider",
        "friday.plugins.memory.sqlite_store",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Friday",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Friday",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Friday.app",
        icon=icon_file,
        bundle_identifier="com.friday.assistant",
        info_plist={
            "CFBundleName": "Friday",
            "CFBundleDisplayName": "Friday",
            "CFBundleShortVersionString": "0.1.0",
            "CFBundleVersion": "0.1.0",
            "LSMinimumSystemVersion": "12.0",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        },
    )
