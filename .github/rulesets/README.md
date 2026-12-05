# Repository rulesets

These are the rulesets set up on GitHub for this repository, kept here as a record and so they can be
re-created: **Settings → Rules → Rulesets → New ruleset → Import a ruleset**, then choose the file.

- `protect-main.json`: no direct pushes, force pushes or deletion of `main`. Changes need a pull request
  with passing checks (Commit authorship, Linux, macOS, Windows) and approval from a code owner
  (`.github/CODEOWNERS`). Repository admins may merge their own pull requests ("bypass: pull requests
  only"), because GitHub doesn't let you approve your own pull request.
- `protect-release-tags.json`: release tags (`v*`) can't be moved or deleted. The build can still create
  new ones. Admins can bypass it if a release ever needs removing.
