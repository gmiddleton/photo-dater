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
