# PyInstaller spec (onedir). Build with: pyinstaller packaging/dj_tango.spec --clean --noconfirm
import os
import re
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"

hiddenimports = (
    collect_submodules("dj_tango")          # includes alembic versions/*.py
    + collect_submodules("uvicorn")
    + collect_submodules("alembic")
    + ["sqlalchemy.dialects.sqlite"]
)
datas = [
    (str(SRC / "dj_tango" / "db" / "migrations"), "dj_tango/db/migrations"),
    (str(SRC / "dj_tango" / "ui" / "resources"), "dj_tango/ui/resources"),
]
datas += collect_data_files("librosa")
datas += collect_data_files("soundfile")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TangoMilongaManager",
    console=False,
    target_arch=os.environ.get("TARGET_ARCH") or None,  # arm64 | x86_64 | universal2 (macOS)
    icon=str(ROOT / "packaging" / "assets" / ("dj-tango.ico" if sys.platform == "win32" else "dj-tango.png"))
    if sys.platform != "darwin" else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TangoMilongaManager")
if sys.platform == "darwin":
    _version = re.search(r'version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text()).group(1)
    app = BUNDLE(
        coll,
        name="TangoMilongaManager.app",
        icon=str(ROOT / "packaging" / "assets" / "dj-tango.icns"),
        bundle_identifier="org.djtango.manager",
        version=_version,
        info_plist={
            "CFBundleName": "Tango Milonga Manager",
            "CFBundleDisplayName": "Tango Milonga Manager",
            "CFBundleShortVersionString": _version,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "NSMicrophoneUsageDescription": "Audio playback and analysis.",
            "LSApplicationCategoryType": "public.app-category.music",
        },
    )
