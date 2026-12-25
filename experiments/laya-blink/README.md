# Blink spike (DEV-356)

Laya routes a codebase question down the directory tree; a grep baseline answers
the same questions. Offline only: nothing here is wired into hooks or skills.

```sh
npm --prefix ../laya-codex-router ci   # Laya and its tokenizer live there
npm test
npm run bench                          # writes results/bench.json
```

- `bench/` — frozen questions and known answer paths (`dev-questions.json` is
  the only set used for tuning).
- `src/config.mjs` — frozen protocol, repo SHAs and the go / no-go rule.
- `src/search.mjs` — the one owner of the plain-grep fallback.
- `results/bench.json` — raw rows from the run.

`npm run bench` needs `jnelken/tailwind-quiz` cloned in the personal code dir (or
in `BLINK_REPOS_DIR`). The pins come from `../laya-codex-router/src/constants.mjs`.

Measured results and the recommendation are in
[`docs/plans/archive/laya-blink-spike.md`](../../docs/plans/archive/laya-blink-spike.md).
