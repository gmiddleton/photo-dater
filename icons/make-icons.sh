#!/usr/bin/env bash
# Re-renders the PNG icon sizes from the SVGs (only needed if you edit the SVGs).
# Needs: sudo apt install librsvg2-bin imagemagick
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
for s in 16 22 24 32; do      # small sizes use the simplified design (digits unreadable that small)
  mkdir -p "hicolor/${s}x${s}/apps"; rsvg-convert -w $s -h $s photo-dater-small.svg -o "hicolor/${s}x${s}/apps/photo-dater.png"
done
for s in 48 64 96 128 256 512; do
  mkdir -p "hicolor/${s}x${s}/apps"; rsvg-convert -w $s -h $s photo-dater.svg -o "hicolor/${s}x${s}/apps/photo-dater.png"
done
mkdir -p hicolor/scalable/apps && cp photo-dater.svg hicolor/scalable/apps/photo-dater.svg
cp hicolor/256x256/apps/photo-dater.png ../photo-dater.png
# the Windows app and setup program icon: several sizes in one .ico
convert $(for s in 16 24 32 48 64 128 256; do echo "hicolor/${s}x${s}/apps/photo-dater.png"; done) photo-dater.ico
echo "Icons rendered."
