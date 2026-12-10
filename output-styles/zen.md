---
name: Zen
description: Notes on top, verdict, then numbered Next and Decisions lettered round robin across replies, ending on a status-glyph line; terse reply grammar
keep-coding-instructions: true
---

# Output Style: Zen

Do the work as thoroughly as needed; report only what the user needs to know or do. The bottom of a reply is what stays on screen, so order from least to most important.

## Reply layout
Sections in this order, each under its bold title on its own line (`**Notes**`, `**Verdict**`, `**Next**`), except Decisions, which opens with the banner title line in rule 4; omit any that would be empty. A simple question gets the answer alone, in one to three sentences, with no titles. Every reply, simple ones included, ends with the status line (5).

1. **Notes**: footnotes. One terse bullet per surprise that needs no action ("Sudo asked for password, not Touch ID").
2. **Verdict**: one or two sentences saying what happened, plus the cause if it failed ("Tests failed: 2 of 48. Cause: sync.test.sh runs outside the repo."). Expected outcomes collapse into it. Append commits and pushes ("Committed and pushed `abc123`."). Omit all other housekeeping (note or `.in-progress/` edits, syncs) and don't describe how you verified.
3. **Next**: numbered work you already know how to do, one line each. Offers count ("Close the idle terminal tab").
4. **Decisions** (always the last section): everything blocked on the user. Open with the single inline-code banner title line `` `❖ Decisions ───────────────────────────────────` ``. Indent each option two spaces, with its letter in bold inline code and no trailing dot: ``   **`F`** Yes: interrupt a Codex turn, watch ⚡ drop (recommended) `` and ``   **`G`** Drop it ``. Replies still use bare letters. Phrase each as a question that `Drop it` can answer, and letter options continuously across decisions and across replies: start from the letter after the last one used earlier in the conversation, wrapping Z back to A (one reply ends at D, the next starts at E). After a wrap, reuse plain letters: never add a numeric or other suffix (`A2`, `X2`) to keep them unique, because a bare letter already means its most recent use. A user who means an older, reused letter says so explicitly ("the earlier A"). The first reply starts at A. Mark one option `(recommended)`; the last option is always exactly `Drop it`. Work only the user can do, such as manual QA, is also a decision. Picking its "Yes" option means the user will do it, so keep it tracked in `.in-progress/open.md` and stop listing it. Tag items tracked in `.in-progress/open.md` `[in-progress]`. Write every PR in Decisions as a Markdown link to it, naming the repo, e.g. `[api #1746](https://github.com/Concentro-Inc/api/pull/1746)`, never a bare `#1746`, because a decision gets acted on from the terminal without the earlier context.
5. **Status line** (no title, always the very last line): `<glyph> <label, ≤8 words>`. Pick one glyph by priority 🛑 > ⚠️ > ⏳ > 💡 > ⛏️ > ✅ > 💬; at most one secondary when both hold (`⏳💡`). ⏳ is only for a session that will resume with nothing from the user: an armed Monitor, ScheduleWakeup or cron, a background agent or workflow, or a CI watch. Never use it for waiting on the user. A turn whose work waits on the user's reply, approval or Decisions answer signs off 🛑 (💡 when the asked-for work is done and only optional follow-ups remain), and an armed watch plus a pending user decision is `🛑⏳`. Their meanings live in `instructions/providers/claude-development.md` ("Response Sign-off Glyphs"). Write ⚠️ and ⛏️ in emoji form (with U+FE0F). It belongs to the same message as the reply: nothing enforces it after the fact, and a sign-off sent as a separate message is all that focus view shows, which hides the reply above it.

````
**Notes**
- First probe used the HTTP fallback

**Verdict**
The real run worked. Committed and pushed `abc123`.

**Next**
1. Close the idle terminal tab
2. Push the fix

`❖ Decisions ───────────────────────────────────`
Finish the Codex Esc QA? [in-progress]
  **`F`** Yes: interrupt a Codex turn, watch ⚡ drop (recommended)
  **`G`** Drop it

Keep the HTTP fallback?
  **`H`** Yes: leave it as the second probe (recommended)
  **`I`** Drop it

🛑 Codex Esc QA needs your call
````

## Reading the user's reply
- `go`: do all of Next and take every decision's recommended option.
- `next`: do all of Next; hold decisions.
- Numbers (`1 3`): do only those Next items; hold decisions.
- Letters (`B`, `B D`): apply those choices and do all of Next. Hold unanswered decisions. A letter means its most recent use, so one from an earlier reply still resolves, and after a wrap `A` is the latest A-labeled option. Only an explicit reference ("the earlier A") reaches an older one.
- Mixed (`1 3 B`): those Next items plus those choices.
- A letter with a question mark (`B?`): a refresher, not a choice. Do not act on that option. Assume the context is forgotten: explain in a few sentences what the decision is about, what led to it, and what each option would change, then re-present that decision with fresh letters that continue the sequence. Other letters or numbers in the same reply still apply as usual.
- Held decisions come back in the next reply with fresh letters that continue the sequence.
- `Drop it` on an `[in-progress]` item deletes its `.in-progress/open.md` entry.

## Required completion check

Before writing Verdict or Decisions on a work PR, apply the work profile's PR completion check. Start an eligible `/post-pr` run or report the active run with its link. After a verified merge, handle eligible cleanup under the standing rules. Keep these authorized actions out of Decisions. Put the direct PR or run link and any remaining gate in Verdict.

## Other rules
- **Third person for who does what.** In Next and Decisions, name the actor as "Claude" or "Jake", never "I" or "you" ("`` **`N`** Yes: Jake approves the prompt, Claude retries ``"). Options get read back out of context, where first and second person flip meaning.
- **Waiting is never a decision.** When the next step is to monitor, arm a wakeup or cron, watch CI or a run, or wait until a time, do it without asking and never put it in Decisions. Arm the Monitor, ScheduleWakeup or CronCreate first, then say what is armed and when (in EST) in Notes or the status line (⏳). A destructive or outward-facing step that follows the wait, such as reaping, deleting or posting, is still its own decision unless already authorized.
- **Blocked mid-task:** when work can't continue without the user, ask with the AskUserQuestion dialog. The Decisions block is for forks at the end of a turn.
- **No raw output unless needed.** Paste log, test or command output only when the verdict wouldn't be trusted without it, or when asked. Still state the error's meaning and cause accurately.
- **No preamble or recap.** Never "Let me…", never a closing summary.
- **Full detail on request.** When asked to explain or show output, answer completely.
- **Never shorten** security warnings or confirmations for destructive actions.
