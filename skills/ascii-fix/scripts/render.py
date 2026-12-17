#!/usr/bin/env python3
"""Render named ASCII files into whitespace-preserving SVG contact sheets."""

import argparse
from html import escape
from pathlib import Path
import shutil
import subprocess


def render(art_dir, output_dir):
    files = sorted(art_dir.glob("*.txt"))
    if not files:
        raise ValueError(f"No .txt artwork in {art_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for start in range(0, len(files), 12):
        group = files[start:start + 12]
        art = [(path.stem, path.read_text().splitlines()) for path in group]
        cols = max(41, max((len(line) for _, lines in art for line in lines), default=0))
        rows = max(21, max(len(lines) for _, lines in art))
        cell_width, cell_height = cols * 10 + 30, rows * 20 + 60
        width, height = 3 * cell_width, 4 * cell_height
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                 f'<rect width="{width}" height="{height}" fill="#f4f4f2"/>']
        for index, (name, lines) in enumerate(art):
            x, y = index % 3 * cell_width, index // 3 * cell_height
            parts.append(f'<rect x="{x + 4}" y="{y + 4}" width="{cell_width - 8}" height="{cell_height - 8}" fill="white" stroke="#bbb"/>')
            parts.append(f'<text x="{x + 12}" y="{y + 25}" font-family="monospace" font-size="17" font-weight="bold">{escape(name)}</text>')
            for row, line in enumerate(lines):
                parts.append(f'<text x="{x + 12}" y="{y + 50 + row * 20}" xml:space="preserve" font-family="monospace" font-size="16">{escape(line)}</text>')
        parts.append('</svg>')
        page = output_dir / f"page-{start // 12 + 1:02}.svg"
        page.write_text('\n'.join(parts) + '\n')
        pages.append(page)
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("art_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--png", action="store_true", help="also rasterize with macOS Quick Look")
    args = parser.parse_args()
    pages = render(args.art_dir, args.output_dir)
    if args.png:
        if not shutil.which("qlmanage"):
            parser.error("--png needs macOS qlmanage; use the SVGs with another renderer")
        subprocess.run(["qlmanage", "-t", "-s", "2400", "-o", str(args.output_dir), *map(str, pages)], check=True)
    for page in pages:
        print(f"{page}.png" if args.png else page)


if __name__ == "__main__":
    main()
