---
name: ascii-fix
description: Visually audit and fix formatting defects in ASCII art, including the self-destruct artwork rotation. Use when Jake asks to check art for misalignment, disconnected strokes, clipping, or similar defects.
---

# Audit and fix ASCII art

Inspect the requested artwork as it is rendered, using a monospaced font and preserving
every space and line. A size check or reading the characters alone does not establish
that the picture looks right. Compare any supplied screenshot with the exact source;
check alignment, connections, clipping and recognizable shapes. Inspect every requested
design at a legible scale; zoom in or render individual designs when a contact sheet is
too small. Do not force symmetry on intentionally asymmetric art.

For the self-destruct rotation, the writable source is `~/code/ai-tools/skills/self-destruct/assets/art/`
on Jake's Macs. To render named contact sheets and PNGs on macOS:

```sh
OUT_DIR=$(mktemp -d)
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/ascii-fix/scripts/render.py" \
  "$HOME/code/ai-tools/skills/self-destruct/assets/art" "$OUT_DIR" --png
```

Open the generated PNGs with a visual inspection tool. For other environments, the
script generates SVGs without `--png`; use an available screenshot or image renderer.
If no visual inspection tool is available, report that limitation rather than claiming
the art passed visual review.

Repair demonstrated defects within the requested scope and inspect the rendered result
again. For self-destruct art, preserve the 21-line, 41-column canvas, the existing
indentation and at least 64 unique designs. From the development checkout, run
`python3 -m unittest discover -s skills/self-destruct/tests -v`. Follow the repository's
commit and deployment instructions. Report what changed and any uncertain designs.
This skill never runs the self-destruct cleanup workflow. If Jake wants a different
image instead of a repair, use `$ascii-replace`.
