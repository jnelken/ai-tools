# Blink: a Laya semantic navigator for codebases (DEV-356)

> **Status:** Implemented before 2026-12-25; archived by advance-roadmap. Evidence: `experiments/laya-blink/` (`src/search.mjs`, `results/bench.json`), merged in PR #58 (`d9187d7`); every open thread is checked and the recommendation is revisit.

> **Suggested execution:** Sonnet with medium reasoning — a follow-up is a bounded change to an offline harness with measured acceptance. Step up to Opus to design a different retrieval shape (Laya as a re-ranker); step down to Haiku for README-only edits.

> **Machines:** personal — the Laya weights and the second benchmark repo live on personal machines.

## Status

Spike complete on 2026-12-25. Recommendation: **revisit**. Do not wire Blink into any hook, skill or agent.

## Decisions

- Repo is `ai-tools`; the prototype is [`experiments/laya-blink/`](../../../experiments/laya-blink/). It reuses the pins, loader and tokenizer fit check from `experiments/laya-codex-router/`, unchanged.
- Benchmark repos are public only, because results are committed here: `ai-tools@5ca889a` (810 files) and `tailwind-quiz@7b8a46c` (24 files).
- 24 questions and their answer paths, the protocol and the go / no-go rule were committed before any method ran (`802b650`). Three separate dev questions were used for tuning.
- Each method returns at most 5 files. A caller reads them in order and stops at the first answer, or reads all five on a miss.
- Blink: beam of 3 directories per level, depth limit 5, path score is the geometric mean of the per-level probabilities. Two arms: one `noul` question per child, and `choice` batches of up to 8 whose winners meet again.
- Summaries are deterministic: frontmatter description, heading or first comment for a file; `SKILL.md` / `README.md` line plus child names for a folder.
- `search()` in `src/search.mjs` is the one owner of the fallback: load failure, thrown error, invalid answer and prompt overflow all answer with plain grep, labeled `grep-fallback`.

## Findings

Raw rows: [`results/bench.json`](../../../experiments/laya-blink/results/bench.json). Node v26.15.0, darwin/arm64, 24 GB RAM, `@receptron/laya@0.2.0`, model revision `d42786b`. Weights were already cached; load took about 1 s and is not in the latencies.

| Method | Hits (of 24) | ai-tools (18) | tailwind-quiz (6) | Keyword (10) | Paraphrase (14) | Files read | Tokens | Median latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| grep (frozen baseline) | 9 | 6 | 3 | 7 | 2 | 88 | 876,859 | 0.2 s |
| Blink `noul` | 10 | 5 | 5 | 5 | 5 | 101 | 265,963 | 4.3 s |
| Blink `choice` | 1 | 0 | 1 | 1 | 0 | 111 | 132,162 | 2.2 s |
| BM25 grep (**after the fact**) | 13 | 9 | 4 | 8 | 5 | 90 | 331,478 | 0.02 s |

- **Tokens** are counted with Laya's tokenizer: the returned list plus the files read. The frozen grep baseline favors large files, which is most of its cost. An agent printing `grep -c` for every term would see another 301,691 tokens, not counted above.
- **Misroutes.** `noul`: 11 wrong-branch misses and 3 ranking misses. `choice`: 20 and 3. Every wrong-branch miss, in both arms, happened at the first level: the right top-level folder was dropped.
- **What Laya adds.** `noul` answered 4 questions that both grep versions missed (a02, a04, t02, t06). Two of them are in the 24-file repo, where returning 5 files is an easy target.
- **`choice` does not work here.** Its option labels are bare names, and it picked wrong folders with high probability (0.9 for `apps/` on a question about a decision record). Each batch was checked to fit both token windows, so this is not truncation.
- **Reasons.** `noul` hops were labeled `weak` 114 times, `name` 109 and `convention` 58. These are Laya's own labels and their accuracy was not checked.
- **Laya's local cost** (`noul`): 233 calls, 183,091 input tokens, and 1,534 file reads to build summaries (about 64 per question).
- **Fallback.** No benchmark row fell back. The path is covered by five unit tests and by one run with an unusable weights cache, where every Blink row came back `grep-fallback`.

### Routing fix after the first run

The first run (`ee66f67`) let a folder with a single child raise the scores below it, because a level Laya never judged counted as certain. Review found it, `e4e350d` fixed it, and every number here comes from the rerun. Hits did not change in any arm; `noul` tokens rose from 206,204 to 265,963.

### After-the-fact check

The frozen baseline does not adjust for file length, so `src/sensitivity.mjs` reruns the same terms and file budget with BM25. It was written after seeing the results and is not part of the pre-registered rule. It beats Blink by 3 hits, mostly on `ai-tools` (9 against 5), in about 20 ms. Results: [`results/sensitivity.json`](../../../experiments/laya-blink/results/sensitivity.json).

### Limits

- 24 questions, one run each, written by the agent that built the harness.
- Both greps are a single pass. An agent that refines its search would do better.
- Latencies are not like for like. The frozen grep starts `git grep` once per term, while BM25 and Blink work from files already in memory. Building that snapshot took 0.1 s for both repos and is in neither one's latency.
- The better Blink arm was chosen after seeing results, which favors Blink.
- Tokens assume the caller recognizes the answer as soon as it reads it.

## Recommendation

**Revisit.** The pre-registered rule gives this: Blink (`noul`) is within 2 hits of the frozen grep (10 against 9), short of the +2 needed for go, and about 20 times slower. It saves tokens against that baseline, but most of the saving comes from the baseline reading large files, and BM25 finds more answers with no model at all.

A revisit is worth it only with a different shape, neither of which was measured here:

1. Laya as a re-ranker over BM25's top 20–50 files, which removes the tree walk where every wrong branch happened.
2. Failing that, better top-level folder descriptions or a wider beam at the root.

## Open threads

- [x] Choose the repo, record it on DEV-356, confirm Laya installs and loads.
- [x] Pick and freeze a benchmark.
- [x] Define the routing step, reasons and depth limit.
- [x] Measure grep against Laya-routed search.
- [x] Define and test the fallback.
- [x] Measure misroutes.
- [x] Record the revisit recommendation on DEV-356. No follow-up work is planned.

## Approach

1. Snapshot each repo at its pinned commit, never the working tree.
2. Run grep and both Blink arms on every question.
3. Apply the frozen rule in `src/config.mjs`, then check the baseline's strength.
