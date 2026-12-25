/**
 * Secret-free labeled coding turns. Labels are the intended route:
 * cheap = a small model should succeed; capable = retry risk is real.
 * No personal mail, credentials, or production logs.
 *
 * `judgePrompt` is what Laya sees. `prompt` adds the Codex output contract.
 */

const RETURN_ONLY =
  'Return only JavaScript source for the requested function. No markdown commentary outside one optional code fence. Do not import modules.';

function turn(fields) {
  return {
    ...fields,
    prompt: `${RETURN_ONLY} ${fields.judgePrompt}`,
  };
}

export const FIXTURES = [
  turn({
    id: 'reverse-string',
    label: 'cheap',
    difficulty: 'easy',
    judgePrompt:
      'Write reverseString(s) that returns the characters of s reversed.',
    context: [],
    exportName: 'reverseString',
    tests: [
      { args: ['abc'], expected: 'cba' },
      { args: [''], expected: '' },
      { args: ['a'], expected: 'a' },
    ],
  }),
  turn({
    id: 'clamp-number',
    label: 'cheap',
    difficulty: 'easy',
    judgePrompt:
      'Write clamp(n, min, max) that returns n limited to the inclusive range [min, max]. Assume min <= max.',
    context: [],
    exportName: 'clamp',
    tests: [
      { args: [5, 0, 10], expected: 5 },
      { args: [-2, 0, 10], expected: 0 },
      { args: [99, 0, 10], expected: 10 },
    ],
  }),
  turn({
    id: 'count-vowels',
    label: 'cheap',
    difficulty: 'easy',
    judgePrompt:
      'Write countVowels(s) that counts a,e,i,o,u in either case.',
    context: [
      { role: 'user', content: 'We are scoring tiny string helpers.' },
      { role: 'assistant', content: 'Ready for the next helper.' },
    ],
    exportName: 'countVowels',
    tests: [
      { args: ['AEIOU'], expected: 5 },
      { args: ['Sky'], expected: 0 },
      { args: ['Queue'], expected: 4 },
      { args: [''], expected: 0 },
    ],
  }),
  turn({
    id: 'parse-bool',
    label: 'cheap',
    difficulty: 'easy',
    judgePrompt:
      'Write parseBool(value) that returns true for true/yes/1, false for false/no/0, ignoring case and surrounding space. Return null for anything else.',
    context: [],
    exportName: 'parseBool',
    tests: [
      { args: ['TRUE'], expected: true },
      { args: ['1'], expected: true },
      { args: ['No'], expected: false },
      { args: [' false '], expected: false },
      { args: [' YES '], expected: true },
      { args: ['0'], expected: false },
      { args: ['maybe'], expected: null },
    ],
  }),
  turn({
    id: 'merge-intervals',
    label: 'capable',
    difficulty: 'moderate',
    judgePrompt:
      'Write mergeIntervals(intervals) where intervals is an array of [start, end] pairs. Return merged overlapping or touching intervals sorted by start. Example: [[1,3],[2,6],[8,10]] -> [[1,6],[8,10]].',
    context: [],
    exportName: 'mergeIntervals',
    tests: [
      { args: [[[1, 10], [2, 3]]], expected: [[1, 10]] },
      {
        args: [
          [
            [1, 3],
            [2, 6],
            [8, 10],
          ],
        ],
        expected: [
          [1, 6],
          [8, 10],
        ],
      },
      { args: [[]], expected: [] },
      {
        args: [
          [
            [8, 10],
            [2, 6],
            [1, 3],
          ],
        ],
        expected: [
          [1, 6],
          [8, 10],
        ],
      },
      {
        args: [
          [
            [1, 4],
            [4, 5],
          ],
        ],
        expected: [[1, 5]],
      },
    ],
  }),
  turn({
    id: 'deep-get',
    label: 'capable',
    difficulty: 'moderate',
    judgePrompt:
      'Write deepGet(obj, path) that reads a dotted path such as "a.b.0.c" from nested objects and arrays. Return undefined if any step is missing.',
    context: [],
    exportName: 'deepGet',
    tests: [
      { args: [{ a: { b: 0 } }, 'a.b'], expected: 0 },
      { args: [{ a: { b: [{ c: 7 }] } }, 'a.b.0.c'], expected: 7 },
      { args: [{ a: 1 }, 'a.b'], expected: undefined },
      { args: [null, 'a'], expected: undefined },
    ],
  }),
  turn({
    id: 'fix-off-by-one',
    label: 'capable',
    difficulty: 'moderate',
    judgePrompt:
      'This function should return the last n items of arr, but it is wrong. Write the corrected lastN(arr, n).\n\nfunction lastN(arr, n) {\n  return arr.slice(arr.length - n - 1);\n}',
    context: [
      {
        role: 'user',
        content:
          'lastN([1,2,3,4], 2) currently returns [2,3,4] instead of [3,4].',
      },
    ],
    exportName: 'lastN',
    tests: [
      { args: [[1, 2, 3, 4], 2], expected: [3, 4] },
      { args: [[1, 2, 3], 0], expected: [] },
      { args: [[1], 5], expected: [1] },
    ],
  }),
  turn({
    id: 'topo-sort',
    label: 'capable',
    difficulty: 'hard',
    judgePrompt:
      'Write topoSort(nodes, edges). nodes is an array of unique strings. edges is an array of [from, to] meaning from must come before to. If a cycle exists, return null. When several orders are valid, repeatedly emit the lexicographically smallest node whose remaining prerequisites are done.',
    context: [],
    exportName: 'topoSort',
    tests: [
      { args: [['a', 'b', 'c'], [['b', 'a']]], expected: ['b', 'a', 'c'] },
      {
        args: [
          ['a', 'b', 'c'],
          [
            ['a', 'b'],
            ['b', 'c'],
          ],
        ],
        expected: ['a', 'b', 'c'],
      },
      {
        args: [['b', 'a'], []],
        expected: ['a', 'b'],
      },
      {
        args: [['a', 'b', 'c'], [['c', 'a']]],
        expected: ['b', 'c', 'a'],
      },
      {
        args: [
          ['a', 'b'],
          [
            ['a', 'b'],
            ['b', 'a'],
          ],
        ],
        expected: null,
      },
    ],
  }),
  turn({
    id: 'eval-expr',
    label: 'capable',
    difficulty: 'hard',
    judgePrompt:
      'Write evalExpr(s) that evaluates an arithmetic expression with +, -, *, / and parentheses. Division is floating-point. Ignore spaces. Unary minus is not required. Example: evalExpr("2*(3+4)") === 14.',
    context: [],
    exportName: 'evalExpr',
    tests: [
      { args: [' 7 / 2 '], expected: 3.5 },
      { args: ['2*(3+(4-1))*2'], expected: 24 },
      { args: ['2*(3+4)'], expected: 14 },
      { args: ['10-2*3'], expected: 4 },
      { args: ['8/2/2'], expected: 2 },
    ],
  }),
  turn({
    id: 'lru-get',
    label: 'capable',
    difficulty: 'hard',
    judgePrompt:
      'Write runLru(capacity, ops) that simulates an LRU cache. ops is an array of ["put", key, value] or ["get", key]. Return an array of get results, using -1 for misses. After every get or put, that key becomes most recently used. When over capacity, evict the least recently used key.',
    context: [
      {
        role: 'user',
        content:
          'Capacity 2. put(1,1), put(2,2), get(1), put(3,3), get(2) should miss on key 2 because it was evicted.',
      },
    ],
    exportName: 'runLru',
    tests: [
      {
        args: [2, [['put', 1, 1], ['put', 2, 2], ['put', 1, 10], ['put', 3, 3], ['get', 1], ['get', 2]]],
        expected: [10, -1],
      },
      {
        args: [
          2,
          [
            ['put', 1, 1],
            ['put', 2, 2],
            ['get', 1],
            ['put', 3, 3],
            ['get', 2],
            ['put', 4, 4],
            ['get', 1],
            ['get', 3],
            ['get', 4],
          ],
        ],
        expected: [1, -1, -1, 3, 4],
      },
      {
        args: [1, [['get', 9]]],
        expected: [-1],
      },
    ],
  }),
];

export function fixtureById(id) {
  return FIXTURES.find((fixture) => fixture.id === id) ?? null;
}
