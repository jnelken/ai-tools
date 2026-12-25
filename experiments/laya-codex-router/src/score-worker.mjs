import { evaluateSolution } from './score-eval.mjs';

// Scoring isolation is documented on `scoreSolution()` in score.mjs.
// This worker is the only caller of evaluateSolution().

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const result = await evaluateSolution(payload.source, payload.fixture);
process.stdout.write(`${JSON.stringify(result)}\n`);
