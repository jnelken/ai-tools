import { isDeepStrictEqual } from 'node:util';
import vm from 'node:vm';
import { extractCode } from './extract-code.mjs';

function hostClone(value) {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return Array.from(value, hostClone);
  const out = {};
  for (const key of Object.keys(value)) out[key] = hostClone(value[key]);
  return out;
}

function valuesEqual(actual, expected) {
  return isDeepStrictEqual(hostClone(actual), expected);
}

const LOAD_TIMEOUT_MS = 1000;
const CALL_TIMEOUT_MS = 1000;

/**
 * In-process scorer. Only `score-worker.mjs` may import this module.
 * Invariant: model-generated code gets no host capabilities.
 * `vm.createContext(vm.constants.DONT_CONTEXTIFY)` keeps the VM realm off the
 * host global, and the worker is spawned with
 * `--disallow-code-generation-from-strings` so a leaked host Function
 * (including one reached through a dynamic-import rejection) cannot run.
 * Model code runs with no host objects: no console, process, require, or fetch.
 */
export async function evaluateSolution(source, fixture) {
  const code = extractCode(source);
  if (!code) {
    return { pass: false, error: 'empty_output', failed: fixture.tests.length };
  }

  const context = vm.createContext(vm.constants.DONT_CONTEXTIFY);

  try {
    vm.runInContext('this.console = undefined; delete this.console;', context, {
      timeout: LOAD_TIMEOUT_MS,
    });
    vm.runInContext('this.module = { exports: {} }; this.exports = this.module.exports;', context, {
      timeout: LOAD_TIMEOUT_MS,
    });
    vm.runInContext(
      `${code}\n;this.__exported = typeof ${fixture.exportName} === 'function' ? ${fixture.exportName} : (module.exports.${fixture.exportName} || module.exports);`,
      context,
      { timeout: LOAD_TIMEOUT_MS },
    );
  } catch (error) {
    return {
      pass: false,
      error: error instanceof Error ? error.message : String(error),
      failed: fixture.tests.length,
    };
  }

  // Dynamic import rejections settle on a later turn. Wait so a host leak
  // through that path can affect the scored return value.
  await new Promise((resolve) => {
    setImmediate(resolve);
  });

  if (typeof context.__exported !== 'function') {
    return { pass: false, error: 'missing_export', failed: fixture.tests.length };
  }

  let failed = 0;
  const failures = [];
  for (const test of fixture.tests) {
    try {
      const argsLiteral = JSON.stringify(JSON.stringify(test.args));
      vm.runInContext(
        `this.__actual = this.__exported(...JSON.parse(${argsLiteral}));`,
        context,
        { timeout: CALL_TIMEOUT_MS },
      );
      const actual = context.__actual;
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
