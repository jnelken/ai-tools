---
name: validate
description: Review a PR, exercise changed UI through a Codex browser integration, and save screenshots and validation notes.
---

Read `${AI_TOOLS_HOME:-$HOME/.ai-tools}/commands/validate.md` for the review rubric, preview discovery, UI checks, and report structure. Use the supplied PR number or preview URL, otherwise resolve the current branch's PR. If a preview URL is supplied, resolve the PR separately and ask for its number only if the URL and current branch cannot identify it.

For the browser steps, use the available Codex browser integration and its instructions. Use its signed-in session when available. If login is needed, check that the configured credential is available without printing it, then use the integration's supported credential entry. Never echo the password or copy it into logs. Verify the requested branch is serving the preview, exercise the changed paths, and save before and after screenshots under `/tmp/validate-pr<PR number>/` where meaningful. Report any gaps if there is no suitable preview, browser integration, or session.

Use the shared report format. Return the report in the conversation unless the user explicitly authorizes posting it to the PR. When authorized, use a temporary Markdown body file with `gh pr comment --body-file` and return the comment link.
