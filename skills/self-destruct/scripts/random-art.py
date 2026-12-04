#!/usr/bin/env python3
"""Choose one of the self-destruct sign-off illustrations."""

from pathlib import Path
from secrets import choice


def main():
    art_dir = Path(__file__).resolve().parent.parent / "assets" / "art"
    print(choice(sorted(art_dir.glob("*.txt"))).read_text(), end="")


if __name__ == "__main__":
    main()
