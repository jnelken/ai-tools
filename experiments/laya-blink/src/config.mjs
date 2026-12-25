/**
 * Frozen benchmark protocol for Blink (DEV-356). Committed with the questions
 * before either method ran; changing anything here invalidates results/.
 */

export const BENCH_REPOS = {
  'ai-tools': '5ca889ac266963289c2d0a847326c21330ddcff1',
  'tailwind-quiz': '7b8a46c12c6429b69a6339b21b71f32321d631c0',
};

/** Files both methods ignore. Binary content (a NUL byte) is ignored too. */
export const EXCLUDED_FILE_PATTERN =
  /(\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|mp3|mp4|wav|woff2?|ttf|sqlite3?|db|lock)|(^|\/)(package-lock\.json|pnpm-lock\.yaml))$/i;

/** Both methods return at most this many files. */
export const FILE_BUDGET = 5;

/** Routing: directories expanded per depth, and the deepest path segment scored. */
export const BEAM_WIDTH = 3;
export const DEPTH_LIMIT = 5;

/** Longest summary shown to Laya, in characters. */
export const SUMMARY_CHARS = 80;

/** Children per Laya call. */
export const NOUL_BATCH_SIZE = 16;
export const CHOICE_MAX_OPTIONS = 8;
export const CHOICE_WINNERS_PER_BATCH = 2;

/** Closed vocabulary for why a kept entry was followed. */
export const REASON_CRITERIA = {
  name: 'the entry name matches the question',
  summary: 'the summary describes what the question asks about',
  convention: 'a usual place for this kind of thing',
  weak: 'no clear match, only the best of a poor set',
};

export const GREP_STOPWORDS = new Set(
  (
    'the and for are was were has have had does did how what where which who whom why when ' +
    'that this these those with from into onto over under after before about than then them they ' +
    'their there here its can could should would will shall may might must not but any all ' +
    'each every some one two own out off get gets got make makes made file files code ' +
    'script scripts module logic implemented defined find show shows use uses used being been'
  ).split(' '),
);

/**
 * Recommendation rule, fixed before the run and applied to the better Blink arm.
 * go: hit@5 beats grep by GO_MARGIN questions, costs no more tokens, and median
 * latency is at most GO_MAX_MEDIAN_MS. revisit: within REVISIT_DEFICIT questions
 * of grep, or finds at least REVISIT_RESCUES questions grep misses. Else no-go.
 */
export const GO_MARGIN = 2;
export const GO_MAX_MEDIAN_MS = 5_000;
export const REVISIT_DEFICIT = 2;
export const REVISIT_RESCUES = 3;
