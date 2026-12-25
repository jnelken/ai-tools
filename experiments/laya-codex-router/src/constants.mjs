/** Pinned evaluation identity. Changing any of these invalidates committed results. */

export const LAYA_PACKAGE_NAME = '@receptron/laya';
export const LAYA_PACKAGE_VERSION = '0.2.0';
export const LAYA_MODEL_REPO = 'receptron/laya-onnx';
export const LAYA_MODEL_REVISION = 'd42786bdff8a7550316339c5fbf8f46caa83ea1b';

export const CHEAP_MODEL = 'gpt-6-luna';
export const CAPABLE_MODEL = 'gpt-6-sol';
export const CHEAP_EFFORT = 'low';
export const CAPABLE_EFFORT = 'high';

/** Public API list prices, USD per million tokens, recorded 2026-12-22. */
export const PRICE_PER_MILLION = {
  [CHEAP_MODEL]: { input: 0.1, output: 0.5, cachedInput: 0.01 },
  [CAPABLE_MODEL]: { input: 2.0, output: 10.0, cachedInput: 0.2 },
};

/**
 * Gate on Laya `answer_confidence` (`max(p)`). A cheap route is allowed only
 * when the route answer is `cheap` and confidence is at least this value.
 */
export const ANSWER_CONFIDENCE_THRESHOLD = 0.6;

export const STATE_TOKEN_BUDGET = 512;
export const CODEX_TIMEOUT_MS = 180_000;
export const CODEX_HARD_KILL_MS = 5_000;
