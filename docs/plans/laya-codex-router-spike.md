# Laya Codex Router spike (DEV-354)

> **Suggested execution:** Sonnet with medium reasoning — the spike is a bounded local evaluation harness plus a measured write-up, not production routing. Step up to Opus if Laya's difficulty answers disagree with labeled fixtures in a way that needs a new rubric; step down to Haiku for README-only edits.

> **Machines:** personal — Laya weights and Codex CLI live on personal machines.

## Status

Evaluation complete on `roadmap/dev-354-laya-codex-router`. Recommendation: **revisit**. Production model routing was not changed.

## Decisions

- Repo is `ai-tools`; findings stay in this plan, `experiments/laya-codex-router/`, and DEV-354.
- Pin `@receptron/laya@0.2.0` and ONNX revision `d42786bdff8a7550316339c5fbf8f46caa83ea1b`.
- Cheap model: Codex `gpt-6-luna` at low reasoning. Capable model: Codex `gpt-6-sol` at high reasoning.
- Route owner: `decideRoute()` in `experiments/laya-codex-router/src/router.mjs`. Load errors, missing answers, low `answer_confidence`, and a packed prompt that Laya's tokenizer cannot confirm fits the 512-token state all fall back to the capable model.
- Scoring owner: `scoreSolution()` in `experiments/laya-codex-router/src/score.mjs`. Model-generated code runs only in a permission-restricted child process, with per-call timeouts.
- Confidence gate: `answer_confidence >= 0.60` before a cheap route is allowed.
- Cost uses public API list prices recorded 2026-12-22: Luna $0.10 / $0.50 and Sol $2.00 / $10.00 per million input/output tokens. Codex CLI usage is the token source; this is a list-price proxy, not a subscription invoice.
- This spike does not change production routing, skills, or automations.

## Findings

### Load

- Node `v24.15.0` on darwin/arm64, 24 GB RAM.
- `@receptron/laya@0.2.0` installed in the experiment package. Weights were already cached at `~/.cache/receptron-laya/receptron--laya-onnx/d42786bdff8a7550316339c5fbf8f46caa83ea1b`.
- Warm `Laya.load()` took 1.1–3.6 s. A four-question judge call took about 270–580 ms.

### Difficulty signal

Laya sees a list state of recent context plus the coding request, truncated toward the newest 512 tokens. Questions:

- `choice` route: `cheap` vs `capable`
- `score` difficulty: trivial / easy / moderate / hard / expert
- `noul` needs-capable
- `choice` reason: mechanical, local_bugfix, multi_rule, algorithm, debugging, design, incomplete_context

On 10 labeled fixtures, route+gate agreement with the human label was 6/10. Most answers sat near 0.50–0.63 `answer_confidence`. The 0.60 gate therefore sent 8/10 turns to Sol. `eval-expr` (labeled capable) was routed cheap at 0.622 and Luna still passed it. Difficulty scores did not separate easy helpers from hard parsers.

### Measured Codex comparison

Ten secret-free fixtures, each scored by unit tests. Numbers from `experiments/laya-codex-router/results/latest.json`. Laya-routed latency includes the recorded 1,484 ms model load plus per-turn judging:

| Policy | Quality | Cost (USD) | Latency (ms) | Retries |
| --- | --- | --- | --- | --- |
| Always Sol | 10/10 | 0.2395 | 83,739 | 0 |
| Always Luna | 9/10 | 0.02087 | 65,703 | 0 |
| Luna, retry Sol on test fail | 10/10 | 0.02996 | 72,278 | 1 |
| Laya-routed, retry Sol on Luna fail | 10/10 | 0.144944 | 82,621 | 0 |

Luna's only miss was `lastN`: `arr.slice(-n)` returns the whole array when `n = 0`. The gate kept that turn on Sol because Laya's cheap answer was only 0.568 confident. Misrouting retry cost on the Laya policy was therefore $0 on this set. The measured retry cost of the one Luna miss, if it had been sent cheap, is $0.009091 plus the failed Luna call.

Codex CLI input is ~23k tokens per turn because of the agent system prompt, so list-price cost is dominated by that overhead rather than the short fixture text.

### Fallback

If Laya cannot load, throws, returns an unusable answer, or the packed prompt cannot be confirmed to fit the 512-token state with Laya's tokenizer, `decideRoute()` returns `capable`. Unit tests cover that policy and the eval/live entry `routeTurn()`.

## Recommendation

**Revisit.** Do not put Laya in front of production coding turns yet.

The gated router matched always-Sol quality on this set and cost less ($0.145 vs $0.240), but most of that quality came from the confidence gate refusing uncertain cheap answers, not from Laya ranking difficulty. Luna already solved 9/10 fixtures. A later revisit needs a larger labeled set of real coding turns, a rubric that separates those turns more sharply than ~0.5 confidence, and a check on multi-file agent work rather than single-function katas.

## Open threads

- [x] Confirm Laya installs and loads (Node, weights, RAM, load latency).
- [x] Freeze the difficulty rubric and run Laya on the fixture set.
- [x] Measure always-capable vs Laya-routed quality, latency, cost, and retry cost.
- [x] Write the revisit recommendation on DEV-354.

## Approach

1. Build a secret-free fixture set of coding turns with executable tests.
2. Ask Laya the four difficulty questions above.
3. Run both Codex models on every fixture, then replay Laya routes with capable retry after cheap failure.
4. Record measured numbers and a recommendation. Do not wire the router into any live agent.
