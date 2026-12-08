#!/usr/bin/env bash
# Publishes a GitHub release for the version in photo_dater.py, with the installers attached,
# unless that version has already been released. Run by the build after all checks pass.
# The release also carries the apt repository files (see apt-repo.sh): the latest release IS the apt
# repository, so a release without them would break "apt update" for everyone using it.
#
#   .github/scripts/release.sh INSTALLERS_DIR
#
# Needs: gh (with GH_TOKEN), GITHUB_REPOSITORY, GITHUB_SHA, APT_SIGNING_KEY, and a checkout with history
# and tags. DRY_RUN=1 prints what it would do instead of publishing (APT_SIGNING_KEY optional then).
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

DEB=$(printf '%s\n' "${FILES[@]}" | grep '_all\.deb$')
APT_DIR="$(mktemp -d)"
APT_FILES=()
if [ "${DRY_RUN:-}" = 1 ] && [ -z "${APT_SIGNING_KEY:-}" ]; then
  echo "(APT_SIGNING_KEY isn't set, so this dry run makes no apt repository files)"
else
  .github/scripts/apt-repo.sh "$DEB" "$APT_DIR"
  mapfile -t APT_FILES < <(find "$APT_DIR" -type f | sort)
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
  echo "This also adds Photo Dater's apt repository, so \`sudo apt upgrade\` keeps it up to date. To install"
  echo "it with \`apt-get\` instead, add the repository first:"
  echo
  echo '```bash'
  echo "sudo curl -fsSLo /etc/apt/keyrings/photo-dater.gpg --create-dirs https://github.com/$REPO/releases/latest/download/photo-dater.gpg"
  echo "sudo curl -fsSLo /etc/apt/sources.list.d/photo-dater.sources https://github.com/$REPO/releases/latest/download/photo-dater.sources"
  echo "sudo apt-get update && sudo apt-get install photo-dater"
  echo '```'
  echo
  echo "## Changes $SINCE"
  echo
  git log --no-merges --format='- %s' "$RANGE" -- . ':!*.md' | grep -v -i -E 'claude|anthropic' || echo "- First release"
} > "$NOTES"

if [ "${DRY_RUN:-}" = 1 ]; then
  echo "DRY RUN - would publish release $TAG at ${SHA:0:7} with: ${FILES[*]##*/} ${APT_FILES[*]##*/}"
  echo "----- release notes -----"; cat "$NOTES"
  exit 0
fi
# Upload everything to a draft first, and only then publish it, so nobody (and no apt) ever sees a
# "latest" release with files missing. A draft left by an earlier run that stopped half-way is replaced.
drafts() { gh api "repos/$REPO/releases?per_page=100" --jq ".[] | select(.draft and .tag_name == \"$TAG\") | .id"; }
for id in $(drafts); do gh api -X DELETE "repos/$REPO/releases/$id" >/dev/null; done
gh release create "$TAG" "${FILES[@]}" "${APT_FILES[@]}" --repo "$REPO" --target "$SHA" \
  --title "Photo Dater $TAG" --notes-file "$NOTES" --draft >/dev/null
ID=$(drafts | head -1)
[ -n "$ID" ] || { echo "Couldn't find the draft release $TAG just created" >&2; exit 1; }
gh api -X PATCH "repos/$REPO/releases/$ID" -F draft=false -f make_latest=true >/dev/null
echo "Published release $TAG"
