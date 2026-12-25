import { evaluateSolution } from './score-eval.mjs';

// Invariant: model-generated code gets no host capabilities.
// This worker is the only caller of evaluateSolution(). The parent spawn
// passes `--disallow-code-generation-from-strings`; evaluateSolution()
// creates the VM with `vm.constants.DONT_CONTEXTIFY`.

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const result = await evaluateSolution(payload.source, payload.fixture);
process.stdout.write(`${JSON.stringify(result)}\n`);
