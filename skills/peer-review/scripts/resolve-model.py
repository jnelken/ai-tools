#!/usr/bin/env python3
"""Compatibility entry point for the shared Codex model router."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from codex_model_router import main

if __name__ == "__main__":
    sys.exit(main())
