# PyInstaller spec for the Windows app. Run via windows/build-windows.sh (on Windows).
# Makes one folder holding two programs that share everything else:
#   "Photo Dater.exe"  the app (no console window)
#   "photo-dater.exe"  the command line (photo-dater.exe FOLDER --preview ...)
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.path.join(ROOT, "icons", "photo-dater.ico")

a = Analysis(
    [os.path.join(ROOT, "mac", "photo_dater_app.py")],   # the same small entry point as the Mac app
    pathex=[ROOT, os.path.join(SPECPATH, "build")],        # build/_build_info.py is written by build-windows.sh
    datas=[
        (os.path.join(SPECPATH, "build", "exiftool"), "exiftool"),   # bundled ExifTool (exiftool.exe + exiftool_files)
        (os.path.join(ROOT, "icons", "hicolor"), os.path.join("icons", "hicolor")),
    ],
    hiddenimports=["photo_dater_gui", "updater", "_build_info"],
    excludes=["unittest", "pydoc", "doctest", "lib2to3", "pip", "setuptools"],
)
pyz = PYZ(a.pure)
app = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Photo Dater", console=False, icon=ICON)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="photo-dater", console=True, icon=ICON)
coll = COLLECT(app, cli, a.binaries, a.datas, name="Photo Dater")
