import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { extractCode } from './extract-code.mjs';

export { extractCode };

const here = path.dirname(fileURLToPath(import.meta.url));
const experimentRoot = path.join(here, '..');
const WORKER = path.join(here, 'score-worker.mjs');
const SCORE_TIMEOUT_MS = 4000;

/**
 * Invariant: model-generated code gets no host capabilities.
 * Owner: `scoreSolution()`. Code is executed on one path only:
 * `scoreSolution()` -> `score-worker.mjs` -> `evaluateSolution()`.
 * Two mechanisms enforce the invariant: this spawn passes
 * `--disallow-code-generation-from-strings`, and `evaluateSolution()`
 * creates the VM with `vm.constants.DONT_CONTEXTIFY`.
 * Callers must not import `score-eval.mjs`.
 */
export function scoreSolution(
  source,
  fixture,
  timeoutMs = SCORE_TIMEOUT_MS,
  worker = WORKER,
) {
  return new Promise((resolve) => {
    const child = spawn(
      process.execPath,
      [
        '--disallow-code-generation-from-strings',
        '--permission',
        `--allow-fs-read=${experimentRoot}`,
        worker,
      ],
      {
        cwd: experimentRoot,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: { PATH: process.env.PATH ?? '' },
      },
    );

    let stdout = '';
    let stderr = '';
    let settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      finish({
        pass: false,
        error: 'score_timeout',
        failed: fixture.tests.length,
      });
    }, timeoutMs);

    child.stdout.on('data', (chunk) => {
      stdout += chunk;
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk;
    });
    child.on('error', (error) => {
      clearTimeout(timer);
      finish({
        pass: false,
        error: error instanceof Error ? error.message : String(error),
        failed: fixture.tests.length,
      });
    });
    child.on('close', (code) => {
      clearTimeout(timer);
      if (settled) return;
      if (code !== 0) {
        finish({
          pass: false,
          error: stderr.trim() || `score_worker_exit_${code}`,
          failed: fixture.tests.length,
        });
        return;
      }
      try {
        finish(JSON.parse(stdout));
      } catch {
        finish({
          pass: false,
          error: 'score_worker_invalid_json',
          failed: fixture.tests.length,
        });
      }
    });

    // A worker that exits before reading its input breaks the pipe.
    child.stdin.on('error', (error) => {
      clearTimeout(timer);
      finish({
        pass: false,
        error: error instanceof Error ? error.message : String(error),
        failed: fixture.tests.length,
      });
    });

    child.stdin.end(JSON.stringify({ source, fixture }));
  });
}
