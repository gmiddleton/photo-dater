#!/usr/bin/env bash
# Builds "Photo Dater.app" and a .dmg installer. Must run on a Mac (the GitHub Actions
# workflow does this automatically). Needs: python3 with Tkinter (the python.org installer
# has it), curl, and an internet connection to fetch ExifTool and PyInstaller.
#
#   mac/build-mac.sh                       # app for this Mac's processor
#   PHOTO_DATER_ARCH=universal2 mac/build-mac.sh   # Intel + Apple Silicon (needs python.org Python)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PY="${PYTHON:-python3}"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' ../photo_dater.py)

"$PY" -c 'import tkinter' 2>/dev/null || {
  echo "This Python has no Tkinter. Install Python from https://www.python.org/downloads/macos/" >&2; exit 1; }

rm -rf build dist && mkdir -p build/exiftool

echo "==> Fetching ExifTool"
ET_VER="${EXIFTOOL_VERSION:-$(curl -fsSL https://exiftool.org/ver.txt)}"
curl -fsSL -o build/exiftool.tgz "https://exiftool.org/Image-ExifTool-${ET_VER}.tar.gz" ||
  curl -fsSL -o build/exiftool.tgz "https://sourceforge.net/projects/exiftool/files/Image-ExifTool-${ET_VER}.tar.gz/download"
tar xzf build/exiftool.tgz -C build
cp "build/Image-ExifTool-${ET_VER}/exiftool" build/exiftool/
cp -R "build/Image-ExifTool-${ET_VER}/lib" build/exiftool/
/usr/bin/perl build/exiftool/exiftool -ver

printf 'BUILD = "%s"\n' "$(git -C .. describe --always --dirty 2>/dev/null || true)" > build/_build_info.py

echo "==> Building the app with PyInstaller"
"$PY" -m venv build/venv
build/venv/bin/pip install -q --upgrade pip
build/venv/bin/pip install -q -r requirements-build.txt
build/venv/bin/pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller PhotoDater.spec

APP="dist/Photo Dater.app"
"$APP/Contents/MacOS/Photo Dater" --version

echo "==> Making the .dmg"
mkdir -p build/dmg
cp -R "$APP" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -quiet -volname "Photo Dater" -srcfolder build/dmg -ov -format UDZO "dist/PhotoDater-${VERSION}-mac.dmg"
echo "Built: mac/$APP and mac/dist/PhotoDater-${VERSION}-mac.dmg"
