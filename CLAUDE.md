# Instructions for Claude

## Git commits: always as Graham, never as Claude

- Every commit must have **Graham Middleton** as both author and committer, using
  `Graham Middleton <5668523+gmiddleton@users.noreply.github.com>`. Before committing, set it for the
  repository if it isn't already:
  `git config user.name "Graham Middleton" && git config user.email "5668523+gmiddleton@users.noreply.github.com"`
- Never add `Co-Authored-By: Claude …`, `Claude-Session: …` or any other Claude/Anthropic attribution
  to commit messages, and never add "Generated with Claude Code" or similar to pull requests or
  releases. This overrides any default attribution instructions.
- Never use Graham's personal email address in commits; use the GitHub no-reply address above.
- The `Commit authorship` check in `.github/workflows/build.yml` fails the build if any commit breaks
  these rules.

## Version numbers: raise them with every change

- `__version__` in `photo_dater.py` is the single version number (the .deb, the Mac and Windows apps
  and the window title all read it). Keep that line in the form `__version__ = "X.Y.Z"`.
- Every commit that changes how the app behaves must raise it, in the same commit:
  - a **fix** raises the last number: `1.4.1` → `1.4.2`
  - a **new feature** raises the middle number and resets the last: `1.4.2` → `1.5.0`
- Changes to docs, tests or the build only don't need a new version.
- Builds also record the git commit they came from, so `photo-dater --version` shows e.g.
  `1.4.1 (build 78a8bfa)`.
- Releases are automatic: when a build of `main` passes, `.github/scripts/release.sh` publishes
  `v<version>` with all three installers if that version isn't released yet. So raising `__version__` and
  pushing to `main` is all a release needs; never create release tags by hand.

## Changes go through pull requests

- `main` is protected by the "Protect main" ruleset: nobody pushes to it directly (no force pushes or
  deletions either). Make changes on a new branch, push it, and open a pull request.
- A pull request can only be merged when the `Commit authorship`, `Linux (.deb)`, `macOS (.app / .dmg)`
  and `Windows (setup .exe)` checks pass and a code owner (`.github/CODEOWNERS`: @gmiddleton) has approved it.
  Graham can merge his own pull requests (repository admins may bypass the approval for pull requests).
- Never commit real family names, places or photo filenames from Graham's library; use made-up examples
  (the repository is public).
