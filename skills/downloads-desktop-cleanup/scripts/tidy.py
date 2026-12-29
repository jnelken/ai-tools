#!/usr/bin/env python3
"""List and move top-level files in ~/Downloads and ~/Desktop. Never deletes or overwrites.

    tidy.py list                     number every movable file (D.. Downloads, K.. Desktop)
    tidy.py move <Folder> <id>...    move those files into <Folder> inside their own location

While <state>/dry-run exists, `move` only prints what it would do.
"""
import json
import os
import sys
import time
from pathlib import Path

HOME = Path.home()
LOCATIONS = {"D": HOME / "Downloads", "K": HOME / "Desktop"}
STATE = HOME / ".claude/automations/downloads-desktop-cleanup/state"
MANIFEST = STATE / "manifest.json"
PARTIAL = (".crdownload", ".part", ".download")


def list_files():
    manifest = {}
    for prefix, root in LOCATIONS.items():
        # An unreadable folder raises here, so it can never pass as "nothing to move".
        entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
        files = [
            e for e in entries
            if e.is_file(follow_symlinks=False)
            and not e.name.startswith(".")
            and e.name != "Icon\r"  # Finder's custom folder icon
            and not e.name.lower().endswith(PARTIAL)
        ]
        folders = [e.name for e in entries if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
        print(f"== {root.name}: {len(files)} files; folders: {', '.join(folders) or 'none'}")
        for number, entry in enumerate(files, 1):
            key = f"{prefix}{number}"
            manifest[key] = entry.path
            old = " old" if time.time() - entry.stat().st_mtime > 7 * 86400 else ""
            print(f"{key}{old}\t{entry.name!r}")
    STATE.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest))


def free_path(folder, name):
    target = folder / name
    stem, suffix = os.path.splitext(name)
    number = 2
    while os.path.lexists(target):
        target = folder / f"{stem} ({number}){suffix}"
        number += 1
    return target


def move(folder_name, ids):
    if not folder_name.strip() or "/" in folder_name or folder_name.startswith("."):
        sys.exit(f"bad folder name: {folder_name!r}")
    manifest = json.loads(MANIFEST.read_text())
    dry = (STATE / "dry-run").exists()
    moved = 0
    failed = False
    for key in ids:
        source = Path(manifest.get(key, ""))
        if key not in manifest or source.is_symlink() or not source.is_file():
            print(f"skipped {key}: not a listed file")
            continue
        folder = source.parent / folder_name
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            sys.exit(f"{folder} is not a folder")
        if dry:
            print(f"would move {key} {source.name!r} -> {source.parent.name}/{folder_name}")
            continue
        try:
            folder.mkdir(exist_ok=True)
            source.rename(free_path(folder, source.name))
            moved += 1
        except OSError as error:
            failed = True
            print(f"failed {key} {source.name!r}: {error}")
    print(f"{'dry run: ' if dry else ''}moved {moved} into {folder_name}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["list"]:
        list_files()
    elif len(args) >= 3 and args[0] == "move":
        move(args[1], args[2:])
    else:
        sys.exit(__doc__)
