# PyInstaller spec: build with `uv run pyinstaller packaging/flare-mi-manager.spec`
import os

ROOT = os.path.dirname(SPECPATH)  # spec lives in packaging/, project root is its parent

a = Analysis(
    [os.path.join(ROOT, "src", "flare_manager", "cli.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=[(os.path.join(ROOT, "assets", "flare-mi-manager.png"), "assets")],
    hiddenimports=["PySide6.QtWidgets", "PySide6.QtGui", "PySide6.QtCore"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="flare-mi-manager",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="flare-mi-manager",
)
