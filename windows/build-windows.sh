#!/usr/bin/env bash
# Builds the Windows app ("Photo Dater.exe" and "photo-dater.exe") and its setup program,
# PhotoDater-<version>-windows-setup.exe. Must run on Windows, in Git Bash (the GitHub Actions
# workflow does this automatically). Needs: Python 3 from python.org (it includes Tkinter),
# Inno Setup 6 (https://jrsoftware.org/isinfo.php, or `choco install innosetup`), curl, and an
# internet connection to fetch ExifTool and PyInstaller.
#
#   windows/build-windows.sh
#   PYTHON=/c/Python312/python.exe windows/build-windows.sh    # a particular Python
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PY="${PYTHON:-python}"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' ../photo_dater.py)

"$PY" -c 'import tkinter' 2>/dev/null || {
  echo "This Python has no Tkinter. Install Python from https://www.python.org/downloads/windows/" >&2; exit 1; }
ISCC="${ISCC:-$(command -v iscc || command -v ISCC || echo "/c/Program Files (x86)/Inno Setup 6/ISCC.exe")}"
[ -x "$ISCC" ] || { echo "Inno Setup 6 is needed (ISCC.exe not found): https://jrsoftware.org/isinfo.php" >&2; exit 1; }

rm -rf build dist && mkdir -p build/exiftool

echo "==> Fetching ExifTool (Windows version)"
ET_VER="${EXIFTOOL_VERSION:-$(curl -fsSL https://exiftool.org/ver.txt)}"
ZIP="exiftool-${ET_VER}_64.zip"
curl -fsSL -o build/exiftool.zip "https://sourceforge.net/projects/exiftool/files/${ZIP}/download" ||
  curl -fsSL -o build/exiftool.zip "https://exiftool.org/${ZIP}"
# check the download against the fingerprint exiftool.org publishes
WANT=$(curl -fsSL "https://exiftool.org/checksums-${ET_VER}.txt" | sed -n "s/^SHA2-256(${ZIP//./\\.})= *//p" | tr -d '\r')
GOT=$(sha256sum build/exiftool.zip | cut -d' ' -f1)
[ -n "$WANT" ] && [ "$GOT" = "$WANT" ] || { echo "ExifTool download fingerprint mismatch (got $GOT, want $WANT)" >&2; exit 1; }
"$PY" -m zipfile -e build/exiftool.zip build/exiftool-zip
EXE=$(find build/exiftool-zip -name 'exiftool*.exe' | head -n 1)
[ -n "$EXE" ] && [ -d "$(dirname "$EXE")/exiftool_files" ] || { echo "Unexpected ExifTool download layout" >&2; exit 1; }
cp "$EXE" build/exiftool/exiftool.exe          # ships as "exiftool(-k).exe"; the (-k) makes it wait for a key
cp -R "$(dirname "$EXE")/exiftool_files" build/exiftool/
build/exiftool/exiftool.exe -ver

printf 'BUILD = "%s"\n' "$(git -C .. describe --always --dirty 2>/dev/null || true)" > build/_build_info.py

echo "==> Building the app with PyInstaller"
"$PY" -m venv build/venv
VPY=build/venv/Scripts/python.exe
"$VPY" -m pip install -q --upgrade pip
"$VPY" -m pip install -q -r ../mac/requirements-build.txt     # the same PyInstaller as the Mac app
"$VPY" -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller PhotoDater.spec
"dist/Photo Dater/photo-dater.exe" --version

echo "==> Making the setup program"
# MSYS2_ARG_CONV_EXCL: keep Git Bash from turning /Q and /D... into file paths
MSYS2_ARG_CONV_EXCL='*' "$ISCC" /Q "/DAppVersion=$VERSION" PhotoDater.iss
echo "Built: windows/dist/Photo Dater/ and windows/dist/PhotoDater-${VERSION}-windows-setup.exe"
