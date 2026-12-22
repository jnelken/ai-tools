import vm from 'node:vm';

const FENCE = /```(?:javascript|js|mjs)?\s*([\s\S]*?)```/i;

function sliceBalancedFunction(source) {
  const start = source.search(/function\s+[A-Za-z_$]/);
  if (start < 0) return source.trim();
  const open = source.indexOf('{', start);
  if (open < 0) return source.slice(start).trim();

  let depth = 0;
  let quote = null;
  for (let i = open; i < source.length; i += 1) {
    const ch = source[i];
    const prev = source[i - 1];
    if (quote) {
      if (ch === quote && prev !== '\\') quote = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      quote = ch;
      continue;
    }
    if (ch === '{') depth += 1;
    if (ch === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(start, i + 1).trim();
    }
  }
  return source.slice(start).trim();
}

export function extractCode(text) {
  const raw = String(text ?? '');
  const match = raw.match(FENCE);
  return sliceBalancedFunction(match ? match[1] : raw);
}

function valuesEqual(actual, expected) {
  return JSON.stringify(actual) === JSON.stringify(expected);
}

/**
 * Run extracted source against fixture tests. The source must define
 * `fixture.exportName`. Failures are scored, never thrown to the caller.
 */
export function scoreSolution(source, fixture) {
  const code = extractCode(source);
  if (!code) {
    return { pass: false, error: 'empty_output', failed: fixture.tests.length };
  }

  const context = {
    module: { exports: {} },
    exports: {},
    console,
  };
  vm.createContext(context);

  try {
    vm.runInContext(`${code}\n;this.__exported = typeof ${fixture.exportName} === 'function' ? ${fixture.exportName} : (module.exports.${fixture.exportName} || module.exports);`, context, {
      timeout: 1000,
    });
  } catch (error) {
    return {
      pass: false,
      error: error instanceof Error ? error.message : String(error),
      failed: fixture.tests.length,
    };
  }

  const fn = context.__exported;
  if (typeof fn !== 'function') {
    return { pass: false, error: 'missing_export', failed: fixture.tests.length };
  }

  let failed = 0;
  const failures = [];
  for (const test of fixture.tests) {
    try {
      const actual = fn(...test.args);
      if (!valuesEqual(actual, test.expected)) {
        failed += 1;
        failures.push({ args: test.args, expected: test.expected, actual });
      }
    } catch (error) {
      failed += 1;
      failures.push({
        args: test.args,
        expected: test.expected,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }

  return {
    pass: failed === 0,
    error: failed === 0 ? null : 'test_mismatch',
    failed,
    failures,
  };
}
