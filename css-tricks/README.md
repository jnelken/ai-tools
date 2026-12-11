# CSS tricks

A small book of modern CSS tricks worth remembering. One folder per trick, each with:

- `demo.html`: a self-contained live demo (open it in a browser, no build step)
- `README.md`: what it does, why it works, the code, and browser support

## Tricks

| Trick | Technique | Support |
|---|---|---|
| [Checkbox notch card](checkbox-notch-card) | `border-shape` + `polygon(round …)` cut that scales with the text | Chromium only (fallback included) |

## Adding a trick

1. Copy a trick folder to `css-tricks/<kebab-name>/`.
2. Keep `demo.html` self-contained: inline CSS, no dependencies.
3. In the README, lead with one sentence on what it does, then the code, then how it works and support.
4. Add a row to the table above.
