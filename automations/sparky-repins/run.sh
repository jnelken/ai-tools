#!/bin/sh
# Stable entry point for hand runs: `run.sh --dry-run`, `run.sh --force`.
# The plist runs the same thing through script-automation.
exec "$HOME/.ai-tools/bin/script-automation" sparky-repins dispatch.py "$@"
