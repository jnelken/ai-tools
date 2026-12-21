# Checkbox notch card

A selectable card that cuts a rounded notch out of its own corner around the checkbox. Every value comes from the check size and the gap, so the notch scales with `font-size`.

[Live demo](demo.html) (open locally in Chrome)

## The code

```css
.card {
  --check: 1.5em;                          /* checkbox diameter */
  --gap: 0.25em;                           /* space between check and card edge */
  --r: calc(var(--check) / 2 + var(--gap)); /* notch radius */
  --c: calc(var(--r) * sqrt(2));           /* notch center, from the corner */

  border-shape: polygon(round var(--r),
    0 var(--c), var(--c) calc(var(--c) * 2),
    calc(var(--c) * 2) var(--c), var(--c) 0,
    100% 0, 100% 100%, 0 100%);
}

.card .check {
  position: absolute;
  inset: calc(var(--c) - var(--check) / 2) auto auto calc(var(--c) - var(--check) / 2);
  width: var(--check);
  aspect-ratio: 1;
}
```

## How it works

- The polygon traces the card, but at the top-left corner it detours through a diamond: `(0, c) → (c, 2c) → (2c, c) → (c, 0)`. That diamond is centered on `(c, c)`, and its edges sit `c / √2 = r` from the center.
- `round var(--r)` rounds every vertex with radius `r`. On the diamond that turns the notch into a near-circle of radius `r` hugging the check, and it also rounds the card's outer corners for free.
- The check is centered at `(c, c)` with diameter `--check`, so the notch leaves exactly `--gap` of space around it.
- Because `--check` and `--gap` are in `em`, changing `font-size` scales the whole thing. No magic numbers.
- `border-shape` draws the border, background and outline along the shape, unlike `clip-path`, which would slice the border off.

## Support and fallback

`border-shape` and `polygon(round …)` are Chromium-only and new (see [MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/border-shape), [caniuse](https://caniuse.com/mdn-css_properties_border-shape)). The demo wraps the shape in `@supports`, so other browsers get a plain `border-radius` card with the check tucked inside the padding:

```css
.card { border-radius: var(--r); }

@supports (border-shape: polygon(round 1px, 0 0, 100% 0, 100% 100%)) {
  .card { border-shape: polygon(round var(--r), /* … */); }
}
```
