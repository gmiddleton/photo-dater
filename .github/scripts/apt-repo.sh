#!/usr/bin/env bash
# Makes Photo Dater's apt repository files for one .deb, signed with the repository's key:
# Packages, Packages.gz, Release, InRelease and Release.gpg, plus the public key (photo-dater.gpg) and
# source definition (photo-dater.sources) that the install instructions download.
#
#   .github/scripts/apt-repo.sh DEB OUT_DIR
#
# The files are attached to each GitHub release next to the .deb, so the release that GitHub calls
# "latest" is the repository: apt reads https://github.com/<repo>/releases/latest/download/InRelease etc.
# (a "flat" repository; see apt/photo-dater.sources).
#
# Needs: APT_SIGNING_KEY, the private key (ASCII-armoured, no passphrase). It must be the key whose public
# half is apt/photo-dater.gpg; tests can point APT_KEYRING at another public key.
set -euo pipefail
DEB="${1:?the .deb}"
OUT="${2:?output folder}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
KEYRING="${APT_KEYRING:-$ROOT/apt/photo-dater.gpg}"
[ -n "${APT_SIGNING_KEY:-}" ] || {
  echo "APT_SIGNING_KEY isn't set: add the apt repository's private key as a secret of that name" \
       "(GitHub: Settings > Secrets and variables > Actions)." >&2; exit 1; }
mkdir -p "$OUT"

export GNUPGHOME; GNUPGHOME="$(mktemp -d)"
trap 'gpgconf --kill gpg-agent >/dev/null 2>&1 || true; rm -rf "$GNUPGHOME"' EXIT
printf '%s\n' "$APT_SIGNING_KEY" | gpg --batch --quiet --import 2>/dev/null
KEY=$(gpg --batch --list-secret-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')
WANT=$(gpg --batch --show-keys --with-colons "$KEYRING" | awk -F: '/^fpr/ {print $10; exit}')
[ -n "$KEY" ] || { echo "APT_SIGNING_KEY doesn't contain a private key" >&2; exit 1; }
[ "$KEY" = "$WANT" ] || {
  echo "APT_SIGNING_KEY is key $KEY, but people's computers trust $WANT ($KEYRING)." >&2; exit 1; }

NAME="$(basename "$DEB")"
{
  dpkg-deb -f "$DEB"
  echo "Filename: $NAME"
  echo "Size: $(stat -c %s "$DEB")"
  echo "MD5sum: $(md5sum < "$DEB" | cut -d' ' -f1)"
  echo "SHA1: $(sha1sum < "$DEB" | cut -d' ' -f1)"
  echo "SHA256: $(sha256sum < "$DEB" | cut -d' ' -f1)"
} > "$OUT/Packages"
gzip -9nc "$OUT/Packages" > "$OUT/Packages.gz"

{
  echo "Origin: Photo Dater"
  echo "Label: Photo Dater"
  echo "Date: $(LC_ALL=C date -u '+%a, %d %b %Y %H:%M:%S UTC')"
  echo "Description: Photo Dater - adds the date taken to photos from their filenames"
  echo "SHA256:"
  for f in Packages Packages.gz; do
    echo " $(sha256sum < "$OUT/$f" | cut -d' ' -f1) $(stat -c %s "$OUT/$f") $f"
  done
} > "$OUT/Release"
gpg --batch --yes --quiet --local-user "$KEY" --clearsign -o "$OUT/InRelease" "$OUT/Release"
gpg --batch --yes --quiet --local-user "$KEY" --armor --detach-sign -o "$OUT/Release.gpg" "$OUT/Release"

cp "$KEYRING" "$OUT/photo-dater.gpg"
cp "$ROOT/apt/photo-dater.sources" "$OUT/photo-dater.sources"
echo "apt repository files for $NAME (signed with $KEY) in $OUT"
