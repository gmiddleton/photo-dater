#!/usr/bin/env bash
# Builds photo-dater_<version>_all.deb from this folder.
# Needs only dpkg-deb (always present on Debian/Ubuntu) and python3 (to make icon sizes, optional).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="${1:-$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/photo_dater.py")}"
OUT="${2:-$SRC}"
mkdir -p "$OUT" && OUT="$(cd "$OUT" && pwd)"
BUILD="$(mktemp -d)"
PKG="$BUILD/photo-dater"
trap 'rm -rf "$BUILD"' EXIT

# --- files ---------------------------------------------------------------
install -Dm644 "$SRC/photo_dater.py"     "$PKG/usr/lib/photo-dater/photo_dater.py"
# Record the exact code this package was built from (shown by "photo-dater --version" and the window title)
BUILD_ID="$(git -C "$SRC" describe --always --dirty 2>/dev/null || true)"
printf 'BUILD = "%s"\n' "$BUILD_ID" | install -Dm644 /dev/stdin "$PKG/usr/lib/photo-dater/_build_info.py"
install -Dm644 "$SRC/photo_dater_gui.py" "$PKG/usr/lib/photo-dater/photo_dater_gui.py"
install -Dm644 "$SRC/updater.py"         "$PKG/usr/lib/photo-dater/updater.py"

install -Dm755 /dev/stdin "$PKG/usr/bin/photo-dater" <<'EOF'
#!/bin/sh
# Photo Dater: no arguments opens the app window; 'photo-dater --help' for the command line.
export PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 /usr/lib/photo-dater/photo_dater.py "$@"
EOF

install -Dm644 /dev/stdin "$PKG/usr/share/applications/photo-dater.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Photo Dater
GenericName=Photo date fixer
Comment=Add the "date taken" to photos using the year in their filenames
Exec=photo-dater
Icon=photo-dater
Terminal=false
Categories=Graphics;Photography;
Keywords=photo;exif;date;metadata;year;
StartupWMClass=photo-dater
EOF

# App icon: every standard size plus a scalable SVG (pre-rendered in icons/, so no tools needed here).
# The system's icon cache and menus pick these up automatically via dpkg triggers.
ICONS="$SRC/icons/hicolor"
[ -f "$ICONS/scalable/apps/photo-dater.svg" ] || { echo "Missing $ICONS - icons not found" >&2; exit 1; }
( cd "$ICONS" && find . -type f -name 'photo-dater.*' ) | while read -r f; do
  install -Dm644 "$ICONS/$f" "$PKG/usr/share/icons/hicolor/$f"
done
install -Dm644 "$ICONS/48x48/apps/photo-dater.png" "$PKG/usr/share/pixmaps/photo-dater.png"  # older menus

# Photo Dater's apt repository (see apt/), so "sudo apt upgrade" keeps it up to date. Both are conffiles:
# "apt remove" keeps them (and the repository), "apt purge" deletes them.
install -Dm644 "$SRC/apt/photo-dater.gpg"     "$PKG/etc/apt/keyrings/photo-dater.gpg"
install -Dm644 "$SRC/apt/photo-dater.sources" "$PKG/etc/apt/sources.list.d/photo-dater.sources"

install -Dm644 "$SRC/README.md" "$PKG/usr/share/doc/photo-dater/README.md"
install -Dm644 /dev/stdin "$PKG/usr/share/doc/photo-dater/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: photo-dater

Files: *
Copyright: 2026 Graham Middleton
License: MIT
 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:
 .
 The above copyright notice and this permission notice shall be included in all
 copies or substantial portions of the Software.
 .
 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 SOFTWARE.
EOF

DOC="$PKG/usr/share/doc/photo-dater"
cat > "$DOC/changelog" <<EOF
photo-dater ($VERSION) unstable; urgency=low

  * Release $VERSION: desktop app and command line to date photos from filenames.

 -- Photo Dater <photo-dater@localhost>  $(date -R)
EOF
gzip -9n "$DOC/changelog"

install -Dm644 /dev/stdin "$PKG/usr/share/man/man1/photo-dater.1" <<'EOF'
.TH PHOTO-DATER 1 "" "photo-dater" "User Commands"
.SH NAME
photo-dater \- add the "date taken" to photos using the year in their filenames
.SH SYNOPSIS
.B photo-dater
.RB [ \-\-gui
.RI [ FOLDER ]]
.br
.B photo-dater
.I FOLDER
.RB [ \-\-details ]
.RB [ \-\-preview | \-\-apply ]
.RI [ OPTIONS ]
.SH DESCRIPTION
With no arguments, opens the Photo Dater desktop app (\fB\-\-gui\fR \fIFOLDER\fR opens it on a folder).
.PP
Given a folder, finds the photos that have no date metadata, shows a preview of the date each one
will get, then asks before writing anything. Photos that already have a date are never changed.
.SH OPTIONS
.TP
.B \-\-details
In the preview, show each tag's current value and new value for every file.
.TP
.BR \-\-preview ", " \-\-dry\-run
Only show the preview; never ask and never write.
.TP
.BI \-\-test " [FOLDER]"
Try the changes on copies of one photo of each file type, in FOLDER (default: a new folder in
~/Pictures), then read the copies back and check them. The original photos are not changed.
.TP
.B \-\-apply
Write without asking (for scripts).
.TP
.B \-\-show\-all
List every file in the preview (default: first 100 per group).
.TP
.B \-\-use\-folder\-names
Use the folder name when the filename has no date.
.TP
.BI \-\-default\-month " M" " \-\-default\-day" " D"
Month and day used when only the year is known (default 1 January).
.TP
.B \-\-no\-backup
Do not keep ExifTool's backup copies (name.jpg_original).
.TP
.B \-\-local\-copies
Copy the photos to this computer (in /tmp) to write the dates, then save them back; faster for
photos on a NAS.
.TP
.BI \-\-exclude " FOLDER"
Leave out this folder and everything in it (repeat for more). A path, such as
"Holidays/2019 edits", means that folder, relative to the photos folder; a plain name or
pattern, such as Screenshots or "*edits*", means every folder with that name.
.TP
.B \-\-set\-file\-time
Also set each file's modification time.
.TP
.B \-\-include\-videos
Also process mp4/mov files.
.TP
.BI \-\-report " FILE"
CSV report of every photo and its changes (default photo_dater_report.csv).
.TP
.BI \-\-report\-dir " FOLDER"
Where to save the report (a web page and a spreadsheet) after writing
(default: ~/Documents/Photo Dater reports).
.TP
.B \-\-keep\-mismatched
Leave photos alone even when their existing date doesn't match the date in their name.
By default such dates are corrected from the name.
.TP
.BR \-\-redo\-all " (or " \-\-force )
Also re-date all photos that already have a date.
.SH SEE ALSO
.BR exiftool (1)
EOF
gzip -9n "$PKG/usr/share/man/man1/photo-dater.1"

# --- package metadata ----------------------------------------------------
SIZE_KB=$(du -sk "$PKG/usr" | cut -f1)
install -Dm644 /dev/stdin "$PKG/DEBIAN/control" <<EOF
Package: photo-dater
Version: $VERSION
Section: graphics
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), python3-tk, libimage-exiftool-perl
Recommends: zenity | kdialog
Installed-Size: $SIZE_KB
Maintainer: Photo Dater <photo-dater@localhost>
Description: add the "date taken" to photos using the year in their filenames
 Photo Dater reads the year or date in each photo's filename (for example
 "1998 Christmas.jpg" or "IMG_20150612_143201.jpg") and writes it into the
 photo's EXIF/XMP metadata, so photo apps sort it correctly.
 .
 Photos that already have a date are never changed. Includes a desktop app
 with a preview before anything is written, and a command-line tool.
EOF
printf '%s\n' /etc/apt/keyrings/photo-dater.gpg /etc/apt/sources.list.d/photo-dater.sources \
  | install -Dm644 /dev/stdin "$PKG/DEBIAN/conffiles"

dpkg-deb --root-owner-group --build "$PKG" "$OUT/photo-dater_${VERSION}_all.deb" >/dev/null
echo "Built $OUT/photo-dater_${VERSION}_all.deb"
