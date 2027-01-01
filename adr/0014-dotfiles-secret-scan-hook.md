# 0014. dotfiles blocks token commits with its own pre-commit hook

- **Status:** Accepted
- **Decision date:** 2026-12-31

## Context

An automatic dotfiles commit on 2026-12-26 included a hardcoded Claude OAuth token in `zsh/zshrc`, and it
was pushed to the (private) GitHub repo. Nothing checked commits for secrets.

## Decision

- `.githooks/pre-commit` in dotfiles blocks added lines that match common token prefixes or a private key
  header. It prints file and line, never the value.
- `install.sh` sets `core.hooksPath` to `.githooks`, once per clone.
- It needs only bash, git, awk and grep, so it runs on macOS, WSL and Git Bash.

## Alternatives considered

- **gitleaks:** catches more, but must be installed on every machine, and without it the hook would have
  to either block every commit or silently pass.
- **GitHub push protection:** for a private repo it is a paid feature, and it acts after the commit exists.

## Consequences

- A secret without a recognizable prefix gets through.
- A clone is unprotected until `install.sh` (or the `git config` line) has run on it.
- `core.hooksPath` replaces `.git/hooks` for this repo, so any new hook goes in `.githooks`.
- `git commit --no-verify` skips the check.

## References

- `dotfiles/.githooks/pre-commit`, `dotfiles/tests/commit-scan-hook.test.sh`
