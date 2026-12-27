---
name: song-idea-notation
description: Use when Jake writes or shares a song idea in his text notation (x/o drum grids, scale-degree melodies, chords), including Tana notes tagged song-idea.
---

# Jake's song-idea notation

Read the idea back as a grid, then say what is unclear. Never guess silently.

## Bars and timing
- `|` separates bars, `:|` repeats.
- The number of characters in a bar sets the note size, and it can change bar to bar. `53..` is quarters, `.53.....` is 8ths, 16 characters is 16ths.
- 4/4 is the default. 3/4 bars are tagged `3/4`.
- In 4/4, 3 / 6 / 12 characters are half / quarter / 8th-note triplets.
- Swing is written out as triplets (`5-35-35-35-3`). No swing tag.
- `.` rests (drums and melody). `-` holds.

## Drums
- `x` kick, `o` snare.
- Capital hits are loud, lowercase are soft ghost hits (`X..x....`). A line with only lowercase `x`, like a plain kick line, is normal kicks. `O`/`o` work the same for snare.

## Melody
- Digits are scale degrees (`5-1.|....`).
- `8` is degree 1 an octave up, `9` is degree 2 an octave up. One note only.
- `^` moves up an octave, `v` down. It sticks for every later note until reversed, across bars. `^` and `v` don't count toward a bar's characters.

## Chords
- Either every voice is written out, or Roman numerals sit below each bar. Uppercase major, lowercase minor.
- `.` and `-` are usually left out unless needed.
- The instrument label sets the hold: `pad` rings until the next chord, `stab` is short, `arp` rolls the notes until the next chord. The performer has freedom in how chords are played.

## Vocals
- Lyrics under a drum line are a separate rhythm. Don't assume each `x` is a syllable.
- Parenthesised words like `(thank you)` can be ad-libs that overlap the main line. Ask where they start.

## Keeping this current
When an idea uses something not covered here, or Jake corrects a reading, ask, then update this skill
in the `ai-tools` dev checkout (never the deploy clone). Jake also keeps a copy in his claude.ai
skills; tell him it needs the same change.
