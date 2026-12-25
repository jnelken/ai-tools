# Laya Codex Router spike (DEV-354)

Offline evaluation of Laya as a difficulty judge in front of Codex. Laya only
chooses `gpt-6-luna` or `gpt-6-sol`. It never writes production routing.

```sh
npm install
npm test
npm run confirm
npm run laya
npm run eval
```

Pins: `@receptron/laya@0.2.0`, model `receptron/laya-onnx` revision
`d42786bdff8a7550316339c5fbf8f46caa83ea1b`. First load uses the cache in
`~/.cache/receptron-laya`. `decideRoute()` is the only routing owner: load
errors, invalid answers, `answer_confidence` below 0.60, and a packed prompt
that Laya's tokenizer cannot confirm fits the 512-token state all go to the
capable model.

Measured results land in `results/`. The recommendation is recorded on DEV-354
and in [`docs/plans/archive/laya-codex-router-spike.md`](../../docs/plans/archive/laya-codex-router-spike.md).
