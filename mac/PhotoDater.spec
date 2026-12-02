# PyInstaller spec for "Photo Dater.app". Run via mac/build-mac.sh (on a Mac).
import os
import re

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VERSION = re.search(r'__version__ = "([^"]+)"', open(os.path.join(ROOT, "photo_dater.py")).read()).group(1)
ARCH = os.environ.get("PHOTO_DATER_ARCH") or None   # e.g. "universal2" for Intel + Apple Silicon

a = Analysis(
    [os.path.join(SPECPATH, "photo_dater_app.py")],
    pathex=[ROOT, os.path.join(SPECPATH, "build")],   # build/_build_info.py is written by build-mac.sh
    datas=[
        (os.path.join(SPECPATH, "build", "exiftool"), "exiftool"),      # bundled ExifTool (Perl)
        (os.path.join(ROOT, "icons", "hicolor"), os.path.join("icons", "hicolor")),
    ],
    hiddenimports=["photo_dater_gui", "updater", "_build_info"],
    excludes=["unittest", "pydoc", "doctest", "lib2to3", "pip", "setuptools"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Photo Dater", console=False,
          argv_emulation=False, target_arch=ARCH, codesign_identity=None)
coll = COLLECT(exe, a.binaries, a.datas, name="Photo Dater")
app = BUNDLE(
    coll,
    name="Photo Dater.app",
    icon=os.path.join(ROOT, "icons", "photo-dater.icns"),
    bundle_identifier="io.github.gmiddleton.photodater",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "Photo Dater",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
        "LSApplicationCategoryType": "public.app-category.photography",
        "NSHumanReadableCopyright": "Photo Dater",
    },
)
