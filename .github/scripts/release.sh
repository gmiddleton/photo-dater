#!/usr/bin/env bash
# Publishes a GitHub release for the version in photo_dater.py, with the installers attached,
# unless that version has already been released. Run by the build after all checks pass.
#
#   .github/scripts/release.sh INSTALLERS_DIR
#
# Needs: gh (with GH_TOKEN), GITHUB_REPOSITORY, GITHUB_SHA, and a checkout with history and tags.
# DRY_RUN=1 prints what it would do instead of publishing.
set -euo pipefail
DIR="${1:?installers folder}"
REPO="${GITHUB_REPOSITORY:?}"
SHA="${GITHUB_SHA:-$(git rev-parse HEAD)}"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' photo_dater.py)
[ -n "$VERSION" ] || { echo "Couldn't read __version__ from photo_dater.py" >&2; exit 1; }
TAG="v$VERSION"
mapfile -t FILES < <(find "$DIR" -type f \( -name "*_${VERSION}_all.deb" -o -name "*-${VERSION}-mac.dmg" \
                                            -o -name "*-${VERSION}-windows-setup.exe" \) | sort)
[ "${#FILES[@]}" -eq 3 ] || { echo "Expected the $VERSION .deb, .dmg and Windows setup .exe in $DIR, found: ${FILES[*]:-nothing}" >&2; exit 1; }

if gh api "repos/$REPO/releases/tags/$TAG" >/dev/null 2>&1; then
  echo "Release $TAG already exists - nothing to publish. (Raise __version__ to publish a new release.)"
  exit 0
fi

PREV=$(gh api "repos/$REPO/releases/latest" --jq '.tag_name' 2>/dev/null || true)   # empty if none yet
if [ -n "$PREV" ] && git rev-parse -q --verify "refs/tags/$PREV" >/dev/null; then
  RANGE="$PREV..$SHA"; SINCE="since $PREV"
else
  RANGE="$SHA"; SINCE="so far"
fi

NOTES=$(mktemp)
{
  echo "Photo Dater adds the \"date taken\" to photos using the year or date in their filenames. It previews every"
  echo "change, can test on copies first, keeps backups so you can undo, and saves a report when it's done."
  echo
  echo "## Downloads"
  echo
  echo "- **Mac** (Apple Silicon and Intel, macOS 11 or later): \`PhotoDater-$VERSION-mac.dmg\`"
  echo "- **Windows** (10 and 11, 64-bit): \`PhotoDater-$VERSION-windows-setup.exe\`"
  echo "- **Debian / Ubuntu / Mint:** \`photo-dater_${VERSION}_all.deb\`"
  echo
  echo "## Installing"
  echo
  echo "**Mac:** open the \`.dmg\` and drag **Photo Dater** to **Applications**. The first time you open it, macOS"
  echo "says it can't verify the app: click **Done**, then go to **System Settings → Privacy & Security** and"
  echo "click **Open Anyway**. ExifTool is built in."
  echo
  echo "**Windows:** run the setup program. It installs for you only, so it doesn't ask for an administrator"
  echo "password. Windows may say it \"protected your PC\" because the program isn't from a known publisher:"
  echo "click **More info**, then **Run anyway**. ExifTool is built in."
  echo
  echo "**Linux:** \`sudo apt install ./photo-dater_${VERSION}_all.deb\` (installs ExifTool and everything else it needs)."
  echo
  echo "## Changes $SINCE"
  echo
  git log --no-merges --format='- %s' "$RANGE" -- . ':!*.md' | grep -v -i -E 'claude|anthropic' || echo "- First release"
} > "$NOTES"

if [ "${DRY_RUN:-}" = 1 ]; then
  echo "DRY RUN - would publish release $TAG at ${SHA:0:7} with: ${FILES[*]##*/}"
  echo "----- release notes -----"; cat "$NOTES"
  exit 0
fi
gh release create "$TAG" "${FILES[@]}" --repo "$REPO" --target "$SHA" \
  --title "Photo Dater $TAG" --notes-file "$NOTES" --latest
echo "Published release $TAG"
