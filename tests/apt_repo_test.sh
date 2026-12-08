#!/usr/bin/env bash
# End-to-end test of the apt repository: builds the repository files for a .deb with a throwaway key,
# serves them the way GitHub serves release assets (".../releases/latest/download/X" redirects to
# ".../releases/download/vN/X"), then follows the README: adds the repository, "apt-get install
# photo-dater", remove, purge. Needs root (sudo) on a Debian/Ubuntu system; changes the installed
# photo-dater package.
#
#   sudo tests/apt_repo_test.sh path/to/photo-dater_X_all.deb
set -euo pipefail
DEB="$(realpath "${1:?the .deb to test}")"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(dpkg-deb -f "$DEB" Version)"
T="$(mktemp -d)"; chmod 755 "$T"
SERVER=""
cleanup() { [ -z "$SERVER" ] || kill "$SERVER" 2>/dev/null || true; gpgconf --kill gpg-agent 2>/dev/null || true; rm -rf "$T"; }
trap cleanup EXIT
FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
export DEBIAN_FRONTEND=noninteractive

# A throwaway signing key (the real one is a GitHub secret)
export GNUPGHOME="$T/gnupg"; mkdir -m 700 "$GNUPGHOME"
gpg --batch --quiet --passphrase '' --quick-gen-key "Photo Dater test" rsa2048 sign never 2>/dev/null
gpg --batch --export > "$T/test-key.gpg"
APT_SIGNING_KEY="$(gpg --batch --armor --export-secret-keys)"
export APT_SIGNING_KEY APT_KEYRING="$T/test-key.gpg"

# The release, laid out like GitHub's downloads
REL="$T/www/releases/download/v$VERSION"
mkdir -p "$REL"
cp "$DEB" "$REL/"
"$ROOT/.github/scripts/apt-repo.sh" "$DEB" "$REL" >/dev/null
check "repository files made" '[ -s "$REL/InRelease" ] && [ -s "$REL/Release.gpg" ] && [ -s "$REL/Packages.gz" ]'
check "InRelease is signed by the key" 'gpgv --keyring "$T/test-key.gpg" "$REL/InRelease" 2>/dev/null'
check "the signing key must match the trusted key" \
      '! APT_KEYRING="$ROOT/apt/photo-dater.gpg" "$ROOT/.github/scripts/apt-repo.sh" "$DEB" "$T/x" 2>/dev/null'
# As in a real release, the key offered for download is the one the package installs. (apt is told below
# to trust the throwaway key instead, as these files are signed with that.)
check "the repository offers the public key the package installs" 'cmp -s "$REL/photo-dater.gpg" "$T/test-key.gpg"'
cp "$ROOT/apt/photo-dater.gpg" "$REL/photo-dater.gpg"
chmod -R a+rX "$T/www"

PORT=8765
python3 - "$T/www" "$VERSION" "$PORT" <<'PY' &
import http.server, sys, functools
root, version, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        prefix = "/releases/latest/download/"
        if self.path.startswith(prefix):   # like GitHub: "latest" redirects to the newest release
            self.send_response(302)
            self.send_header("Location", f"/releases/download/v{version}/" + self.path[len(prefix):])
            self.end_headers()
            return
        super().do_GET()
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(H, directory=root)).serve_forever()
PY
SERVER=$!
sleep 1
BASE="http://127.0.0.1:$PORT/releases/latest/download"

# Start without photo-dater, then do the README's "add the repository" steps (they download the same
# two files the package installs)
apt-get purge -y -q photo-dater >/dev/null 2>&1 || true
curl -fsSLo /etc/apt/keyrings/photo-dater.gpg --create-dirs "$BASE/photo-dater.gpg"
curl -fsSLo /etc/apt/sources.list.d/photo-dater.sources "$BASE/photo-dater.sources"
check "the downloadable source file and key are the ones in the package" \
      'cmp -s /etc/apt/sources.list.d/photo-dater.sources "$ROOT/apt/photo-dater.sources" && cmp -s /etc/apt/keyrings/photo-dater.gpg "$ROOT/apt/photo-dater.gpg"'

# apt reads only a copy of that source pointing at the local server (the real one points at GitHub)
mkdir -p "$T/sources.d"
sed "s|^URIs: .*|URIs: $BASE|; s|^Signed-By: .*|Signed-By: $T/test-key.gpg|" "$ROOT/apt/photo-dater.sources" > "$T/sources.d/photo-dater.sources"
APT=(-o Dir::Etc::sourcelist=/dev/null -o "Dir::Etc::sourceparts=$T/sources.d" -o Dir::State::lists="$T/lists")
mkdir -p "$T/lists/partial"
OUT="$(apt-get "${APT[@]}" update 2>&1)" && RC=0 || RC=$?
echo "$OUT" | sed 's/^/    /'
check "apt-get update reads the signed repository with no warnings" '[ $RC = 0 ] && ! grep -q "^[WE]:" <<<"$OUT"'
POLICY="$(apt-cache "${APT[@]}" policy photo-dater)"; echo "$POLICY" | sed "s/^/    /"
check "apt sees version $VERSION" 'grep -q "Candidate: $VERSION" <<<"$POLICY"'

OUT="$(apt-get "${APT[@]}" install -y photo-dater 2>&1)" && RC=0 || RC=$?
echo "$OUT" | tail -5 | sed 's/^/    /'
check "apt-get install photo-dater installs it" '[ $RC = 0 ] && [ "$(dpkg-query -W -f "\${Version}" photo-dater)" = "$VERSION" ]'
check "no question about the repository files it already had" '! grep -qi "configuration file" <<<"$OUT"'
check "photo-dater runs" 'photo-dater --version | grep -q "$VERSION"'
check "the package owns the repository files" 'dpkg -S /etc/apt/sources.list.d/photo-dater.sources >/dev/null'

apt-get remove -y -q photo-dater >/dev/null
check "apt remove keeps the repository (so it can be installed again)" \
      '[ -f /etc/apt/sources.list.d/photo-dater.sources ] && [ -f /etc/apt/keyrings/photo-dater.gpg ]'
apt-get purge -y -q photo-dater >/dev/null
check "apt purge removes the repository" \
      '[ ! -e /etc/apt/sources.list.d/photo-dater.sources ] && [ ! -e /etc/apt/keyrings/photo-dater.gpg ]'

# A tampered index must be refused
sed -i 's/^Description: Photo Dater/Description: Not Photo Dater/' "$REL/InRelease"
rm -rf "$T/lists"; mkdir -p "$T/lists/partial"
OUT="$(apt-get "${APT[@]}" update 2>&1)" || true
check "a tampered repository is refused" 'grep -qiE "signature|NO_PUBKEY|not signed|BADSIG" <<<"$OUT"'

echo
[ "$FAILED" = 0 ] && echo "ALL PASSED" || echo "SOME FAILED"
exit "$FAILED"
