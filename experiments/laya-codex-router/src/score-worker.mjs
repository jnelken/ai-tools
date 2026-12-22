import { evaluateSolution } from './score-eval.mjs';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const result = evaluateSolution(payload.source, payload.fixture);
process.stdout.write(`${JSON.stringify(result)}\n`);
