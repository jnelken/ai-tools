# 0013. Spoken session status through a Stop hook and local Voicebox

- **Status:** Accepted
- **Decision date:** 2026-12-29

## Context

Jake wants to hear from the desk which Claude Code session stopped and why, without watching Superset
notifications (DEV-221, Phase 1 of the voice session loop). Later phases (agent numbers, a keypad router,
a reader model) will build on whatever this phase fixes in place: the trigger, the on/off switch and the
directory for voice state.

## Decision

- A `Stop` hook, `hooks/voice-announce.sh`, reads the sign-off line of `last_assistant_message` and posts
  `<label>. <glyph word>. <status text>` to Voicebox's REST API on `127.0.0.1:17493`, client id
  `claude-code`. No model is involved and only the status line is sent.
- `~/.claude/voice/` holds this machine's voice state. The flag file `enabled` turns speech on; it is
  absent by default.
- Requests are serialized by a kernel `flock` on `speak.lock`, taken through Perl (macOS ships no
  `flock(1)`) and inherited by `curl`, waiting at most 30 seconds. Anything else that speaks takes the
  same lock.
- The hook parses the line itself. `status-glyph-check.sh` no longer enforces the sign-off, so there is no
  shared parser to call, and a turn without a glyph is simply silent.
- It speaks the current sign-offs and also the retired glyphs DEV-221 was written against (🛑 💡 ✅), which
  older sessions still emit. The ticket's list alone would have left only ⚠️ and ⛏️ audible after the
  2026-12-10 sign-off change.
- Registration stays in the machine's `~/.claude/settings.json`, like the other opt-in hooks.

## Alternatives considered

- **A `mkdir` mutex**, as DEV-221 sketched. A killed holder leaves the directory behind, and reclaiming
  it by age lets two waiters remove each other's lock (found in review).
- **Voicebox's MCP server.** The agent would spend tokens deciding to speak, and could forget to.
- **Speaking from the Superset notify hook.** That script is Superset's own and is overwritten by it.
- **Importing the tab-title hook's parser.** It maps retired glyphs onto current ones, losing the ticket's
  separate wording for them, and it returns only the glyph, not the status text.

## Consequences

- A new or renamed sign-off glyph needs an edit here as well as in `superset-tab-title.py`.
- The lock orders requests, not audio: `/speak` returns with `status="generating"`, so two announcements
  can overlap. Preventing that needs a playback queue,
  or a signal from the player that audio has finished; generation status only reports synthesis.
- The request names no voice. Voicebox resolves it from the client binding, then its default, and
  rejects the request when neither exists.
- Sessions outside Superset are named by repository, so two in one repository sound alike until Phase 2
  numbers them.

## References

- [`docs/plans/voice-session-loop.md`](../docs/plans/voice-session-loop.md)
- [`hooks/README.md`](../hooks/README.md#voice-announcesh)
- DEV-221
