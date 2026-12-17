#!/usr/bin/env python3
"""Print the current self-destruct artwork as a named Markdown gallery."""

from pathlib import Path


def main():
    art_dir = Path(__file__).resolve().parent.parent / "assets" / "art"
    print("# Self-destruct artwork\n")
    print("To replace a design, invoke `$ascii-replace` with its name.\n")
    for path in sorted(art_dir.glob("*.txt")):
        print(f"## {path.stem}\n\n```text")
        print(path.read_text(), end="")
        print("```\n")


if __name__ == "__main__":
    main()
