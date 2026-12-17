---
name: ascii-replace
description: Replace an unwanted image in the self-destruct ASCII art rotation. Use when Jake identifies a design to swap, including by name or description.
---

# Replace self-destruct artwork

Identify the unwanted design in `skills/self-destruct/assets/art/` in the writable
`ai-tools` development checkout (on Jake's Macs, `~/code/ai-tools`). If the design
is ambiguous, show the named gallery and ask which one to replace:

```sh
python3 "${AI_TOOLS_HOME:-$HOME/.ai-tools}/skills/self-destruct/scripts/art-gallery.py"
```

Design or find a distinct replacement that suits Jake's request. Respect the source's
reuse terms if sourcing art. Keep at least 64 distinct designs in the rotation, and
use a descriptive filename so it can be identified in the gallery. Match the existing
canvas: 21 lines, ASCII only, at most 41 columns, and at least 10 leading spaces on
nonblank lines. Run `python3 -m unittest discover -s skills/self-destruct/tests -v`
in the development checkout, and follow that repository's commit and deployment
instructions. Show the replacement and its name. This skill changes the artwork; it
does not close the session or invoke the self-destruct cleanup workflow.
