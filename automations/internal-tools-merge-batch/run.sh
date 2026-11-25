#!/bin/sh
# Stable entry point for enqueue, ticks, --dry-run, --now and --status.
exec "$HOME/.ai-tools/bin/script-automation" internal-tools-merge-batch merge_batch.py "$@"
