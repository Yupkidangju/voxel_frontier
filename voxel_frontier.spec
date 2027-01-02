# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir build spec for Voxel Frontier (Windows desktop app).

Usage:
    pyinstaller --noconfirm --clean voxel_frontier.spec

Set VF_BUILD_CONSOLE=1 to build with a console window for startup debugging.
"""

from __future__ import annotations

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules


ROOT = Path(SPECPATH).resolve()
SRC_DIR = ROOT / "src"
ENTRY_SCRIPT = ROOT / "packaging" / "pyinstaller_entry.py"
ICON_PATH = ROOT / "packaging" / "icon.ico"
CONSOLE_MODE = os.environ.get("VF_BUILD_CONSOLE", "0") == "1"

datas = [
    (str(SRC_DIR / "voxel_frontier" / "data" / "i18n"), "voxel_frontier/data/i18n"),
    (str(SRC_DIR / "voxel_frontier" / "data" / "models"), "voxel_frontier/data/models"),
    (str(SRC_DIR / "voxel_frontier" / "data" / "icons"), "voxel_frontier/data/icons"),
]
binaries = []
hiddenimports = [
    "PIL.Image",
    "PIL.ImageDraw",
    "pyperclip",
    "screeninfo",
]

for pkg in ("ursina", "panda3d", "gltf"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("direct")

a = Analysis(
    [str(ENTRY_SCRIPT)],
    pathex=[str(SRC_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "numpy", "matplotlib", "scipy", "tkinter"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoxelFrontier",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=CONSOLE_MODE,
    disable_windowed_traceback=False,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VoxelFrontier",
)
