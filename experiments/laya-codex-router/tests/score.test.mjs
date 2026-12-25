import assert from 'node:assert/strict';
import test from 'node:test';
import { extractCode, scoreSolution } from '../src/score.mjs';
import { FIXTURES } from '../src/fixtures.mjs';

test('extractCode reads a fenced block', () => {
  assert.equal(extractCode('```js\nfunction x() { return 1; }\n```'), 'function x() { return 1; }');
});

test('extractCode keeps braces inside comments, regex, and templates', () => {
  const comment =
    'function reverseString(s) { /* } */ return s.split("").reverse().join(""); }';
  const regex =
    'function reverseString(s) { return /}/.test(s) ? s : s.split("").reverse().join(""); }';
  const template =
    'function reverseString(s) { return `${s.split("").reverse().join("")}`; }';
  assert.equal(extractCode(comment), comment);
  assert.equal(extractCode(regex), regex);
  assert.equal(extractCode(template), template);
});

test('scoreSolution accepts functions whose braces sit in comments, regex, or templates', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  for (const source of [
    'function reverseString(s) { /* } */ return s.split("").reverse().join(""); }',
    'function reverseString(s) { return /}/.test("nope") ? "" : s.split("").reverse().join(""); }',
    'function reverseString(s) { return `${s.split("").reverse().join("")}`; }',
  ]) {
    const result = await scoreSolution(source, fixture);
    assert.equal(result.pass, true, source);
  }
});

test('scoreSolution accepts array results from the VM', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'merge-intervals');
  const result = await scoreSolution(
    `function mergeIntervals(intervals) {
      const sorted = intervals.map(([s,e]) => [s,e]).sort((a,b) => a[0]-b[0]);
      const merged = [];
      for (const [s,e] of sorted) {
        const last = merged[merged.length-1];
        if (last && s <= last[1]) last[1] = Math.max(last[1], e);
        else merged.push([s,e]);
      }
      return merged;
    }`,
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution accepts a correct reverseString', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }',
    fixture,
  );
  assert.equal(result.pass, true);
});

test('scoreSolution fails a wrong reverseString', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution('function reverseString(s) { return s; }', fixture);
  assert.equal(result.pass, false);
});

test('scoreSolution does not treat NaN as null', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'parse-bool');
  const result = await scoreSolution(
    'function parseBool(value) { if (String(value).trim().toLowerCase() === "maybe") return NaN; if (["true","yes","1"].includes(String(value).trim().toLowerCase())) return true; if (["false","no","0"].includes(String(value).trim().toLowerCase())) return false; return null; }',
    fixture,
  );
  assert.equal(result.pass, false);
});

test('extractCode drops trailing status text after the function', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { return s.split("").reverse().join(""); }\n🏁 Done',
    fixture,
  );
  assert.equal(result.pass, true);
});

test('the VM call timeout stops a function that never returns', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const result = await scoreSolution(
    'function reverseString(s) { while (true) {} }',
    fixture,
    15_000,
  );
  assert.equal(result.pass, false);
  assert.match(result.failures?.[0]?.error ?? result.error, /Script execution timed out/);
});

test('the parent watchdog kills a scorer that never answers', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const worker = new URL('./stubs/hang-worker.mjs', import.meta.url).pathname;
  const result = await scoreSolution('function reverseString(s) {}', fixture, 300, worker);
  assert.deepEqual([result.pass, result.error], [false, 'score_timeout']);
});

test('extractCode keeps unfenced source that contains triple backticks', () => {
  const source = 'function f(s) { return s.replace("```", "").replace("```", ""); }';
  assert.equal(extractCode(source), source);
});

test('extractCode prefers a response that already parses over a quoted fence', () => {
  const source = [
    '/*',
    '```js',
    'function f() { return 0; }',
    '```',
    '*/',
    'function f() { return 1; }',
  ].join('\n');
  assert.equal(extractCode(source), source);
});

test('topoSort fixture rejects an ordering that ignores dependencies', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'topo-sort');
  const result = await scoreSolution(
    `function topoSort(nodes, edges) {
      if (edges.some(([a, b]) => edges.some(([c, d]) => a === d && b === c))) return null;
      return [...nodes].sort();
    }`,
    fixture,
  );
  assert.equal(result.error, 'test_mismatch');
  const forced = result.failures.find((item) => item.expected?.join() === 'b,c,a');
  assert.deepEqual(forced?.actual, ['a', 'b', 'c']);
});

test('extractCode keeps exported source that quotes a fence', () => {
  const source = [
    'module.exports = function f() {',
    '/*',
    '```js',
    'quoted',
    '```',
    '*/',
    '  return 1;',
    '};',
  ].join('\n');
  assert.equal(extractCode(source), source);
});

test('extractCode skips a quoted fence even with trailing status text', () => {
  const source = [
    '/*',
    '```js',
    'function f() { return 0; }',
    '```',
    '*/',
    'function f() { return 1; }',
  ].join('\n');
  assert.equal(extractCode(`${source}\n🏁 Done`), source);
});

test('mergeIntervals fixture rejects merging in input order', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'merge-intervals');
  const result = await scoreSolution(
    `function mergeIntervals(intervals) {
      const out = [];
      for (const [a, b] of intervals) {
        const last = out.at(-1);
        if (last && a <= last[1] && b >= last[0]) last[1] = Math.max(last[1], b);
        else out.push([a, b]);
      }
      return out;
    }`,
    fixture,
  );
  assert.equal(result.error, 'test_mismatch');
  assert.equal(result.failures.length, 1);
  assert.deepEqual(result.failures[0].expected, [[1, 6], [8, 10]]);
});

test('extractCode keeps a top-level helper when a status line follows', () => {
  const source = 'const double = (n) => n * 2;\nfunction f(n) { return double(n); }';
  assert.equal(extractCode(`${source}\n🏁 Done`), source);
});

const PLAUSIBLE_BUGS = [
  ['count-vowels', 'function countVowels(s) { return (s.match(/[aeiou]/g) ?? []).length; }'],
  ['parse-bool', `function parseBool(v) { const s = v.trim().toLowerCase();
    return s === 'yes' ? true : s === '0' ? false : null; }`],
  ['deep-get', `function deepGet(o, p) { let c = o;
    for (const k of p.split('.')) { c = c?.[k]; if (!c) return undefined; } return c; }`],
  ['topo-sort', `function topoSort(nodes, edges) { let left = [...nodes]; const out = [];
    while (left.length) {
      const ready = left.filter((n) => !edges.some(([a, b]) => b === n && left.includes(a))).sort();
      if (!ready.length) return null;
      out.push(...ready); left = left.filter((n) => !ready.includes(n));
    } return out; }`],
  ['eval-expr', `function evalExpr(s) { return Math.trunc(Function('return ' + s)()); }`],
  ['lru-get', `function runLru(cap, ops) { const m = new Map(); const out = [];
    for (const [op, k, v] of ops) {
      if (op === 'get') {
        if (!m.has(k)) { out.push(-1); continue; }
        const x = m.get(k); m.delete(k); m.set(k, x); out.push(x);
      } else { m.set(k, v); if (m.size > cap) m.delete(m.keys().next().value); }
    } return out; }`],
];

test('fixtures reject plausible wrong solutions', async () => {
  for (const [id, source] of PLAUSIBLE_BUGS) {
    const fixture = FIXTURES.find((item) => item.id === id);
    const result = await scoreSolution(source, fixture);
    assert.equal(result.error, 'test_mismatch', id);
  }
});

test('a CommonJS method-shorthand answer survives a trailing status line', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  const source = 'module.exports = { reverseString(s) { return s.split("").reverse().join(""); } };';
  assert.equal(extractCode(`${source}\n🏁 Done`), source);
  assert.equal((await scoreSolution(`${source}\n🏁 Done`, fixture)).pass, true);
});

const REVERSE = 's.split("").reverse().join("")';
const ESM_CASES = [
  [
    'helper then export function',
    `const h = (s) => s.split("").reverse().join("");\nexport function reverseString(s) { return h(s); }`,
  ],
  [
    'export default function',
    `export default function reverseString(s) { return ${REVERSE}; }`,
  ],
  [
    'trailing export list',
    `function reverseString(s) { return ${REVERSE}; }\nexport { reverseString };`,
  ],
  [
    'export default name',
    `function reverseString(s) { return ${REVERSE}; }\nexport default reverseString;`,
  ],
  [
    'ESM answer then status line',
    `const h = (s) => s.split("").reverse().join("");\nexport function reverseString(s) { return h(s); }\n🏁 Done`,
  ],
  [
    'template literal line starting with export',
    `function reverseString(s) {\n  const t = \`\nexport function nope() {}\n\`;\n  return ${REVERSE};\n}`,
    true,
  ],
  [
    'quoted fence then export function',
    [
      '/*',
      '```js',
      'function reverseString(s) { return "wrong"; }',
      '```',
      '*/',
      `export function reverseString(s) { return ${REVERSE}; }`,
    ].join('\n'),
  ],
];

test('extractCode keeps the requested function in ESM-style answers', async () => {
  const fixture = FIXTURES.find((item) => item.id === 'reverse-string');
  for (const [name, source, unchanged] of ESM_CASES) {
    if (unchanged) {
      assert.equal(extractCode(source), source, name);
    }
    const result = await scoreSolution(source, fixture);
    assert.equal(result.pass, true, name);
  }
});
