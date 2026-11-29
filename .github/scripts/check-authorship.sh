#!/usr/bin/env bash
# Fails if any commit in the given range (default: all history) was authored or committed as
# Claude/Anthropic, or carries Claude attribution in its message. See CLAUDE.md.
set -euo pipefail
RANGE="${1:-HEAD}"
bad=0
while IFS= read -r sha; do
  who=$(git log -1 --format='%an <%ae> / %cn <%ce>' "$sha")
  msg=$(git log -1 --format='%B' "$sha")
  if grep -qiE 'claude|anthropic' <<<"$who"; then
    echo "::error::Commit ${sha:0:7} has Claude as author/committer: $who"; bad=1
  fi
  if grep -qiE '^(Co-Authored-By:.*(claude|anthropic)|Claude-Session:)|Generated with \[?Claude' <<<"$msg"; then
    echo "::error::Commit ${sha:0:7} has Claude attribution in its message: $(git log -1 --format=%s "$sha")"; bad=1
  fi
done < <(git rev-list "$RANGE")
if [ "$bad" = 0 ]; then echo "All $(git rev-list --count "$RANGE") commits are authored by people, with no Claude attribution."; fi
exit "$bad"
